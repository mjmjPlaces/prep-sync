"""
data_pipeline/llm_parser.py

유튜브 원시 데이터(info.json + VTT 자막)를 읽어
Google Gemini Flash 모델을 통해 정형화된 레시피 JSON으로 변환하는 파이프라인.

사용법:
    python data_pipeline/llm_parser.py              # 단일 샘플 테스트
    python data_pipeline/llm_parser.py batch        # 전체 배치 파싱
    python data_pipeline/llm_parser.py redirect-demo  # 단축 URL -> 티스토리 추적 테스트
    python data_pipeline/llm_parser.py blog-batch       # 티스토리 블로그 raw -> Gemini JSONL
    python data_pipeline/llm_parser.py blog-batch-rules # 블로그 raw -> 규칙 기반 추출(전체)
    python data_pipeline/llm_parser.py blog-batch-fill   # 재료 없는 글만 규칙+Gemini 보완
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import urljoin, urlparse

import google.generativeai as genai
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from backend.services.ingredient_cleanup import clean_ingredient_list

# ─────────────────────────────────────────────
# 프로젝트 루트 기준 경로 설정
# ─────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
RAW_DATA_DIR = PROJECT_ROOT / "raw_data" / "youtube_recipes"
BLOG_RAW_DIR = PROJECT_ROOT / "raw_data" / "tistory_blog"
OUTPUT_DIR = PROJECT_ROOT / "processed_data"
OUTPUT_JSONL = OUTPUT_DIR / "parsed_recipes.jsonl"
BLOG_OUTPUT_JSONL = OUTPUT_DIR / "parsed_blog_recipes.jsonl"
BLOG_SUMMARY_JSON = OUTPUT_DIR / "parsed_blog_recipes_summary.json"
ERROR_LOG = OUTPUT_DIR / "parse_errors.log"
BLOG_ERROR_LOG = OUTPUT_DIR / "parse_blog_errors.log"

BATCH_SLEEP_SEC = 5  # Gemini 무료 티어 15 RPM 이하 유지

load_dotenv(PROJECT_ROOT / ".env")

# 무료 티어에서 사용 가능한 Flash 모델 (환경에 따라 자동 폴백)
GEMINI_MODEL_CANDIDATES = (
    "gemini-2.5-flash",
    "gemini-2.0-flash-lite",
)


# ─────────────────────────────────────────────
# Pydantic 스키마
# ─────────────────────────────────────────────
class Ingredient(BaseModel):
    name: str = Field(..., description="재료명 (예: 대패삼겹살)")
    amount_raw: str = Field(
        ...,
        description='원문 분량 표현 그대로 (예: "1~2큰술", "반 개", "약간", "한 바퀴")',
    )
    amount: float | None = Field(
        default=None,
        description="수치화 가능한 경우 float (예: 1.5, 0.5). 정량화 불가면 null",
    )
    unit: str | None = Field(
        default=None,
        description="표준 단위: g, ml, 개, T, t, 컵 등. 없으면 null",
    )


class Recipe(BaseModel):
    title: str = Field(..., description="레시피 제목")
    servings: int | None = Field(default=None, description="인분 수. 없으면 null")
    ingredients: list[Ingredient] = Field(default_factory=list)


# Gemini response_schema (default 필드 미지원 -> 별도 dict 스키마)
RECIPE_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "servings": {"type": "integer", "nullable": True},
        "ingredients": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "amount_raw": {"type": "string"},
                    "amount": {"type": "number", "nullable": True},
                    "unit": {"type": "string", "nullable": True},
                },
                "required": ["name", "amount_raw"],
            },
        },
    },
    "required": ["title", "ingredients"],
}


# ─────────────────────────────────────────────
# 1. 데이터 준비 헬퍼
# ─────────────────────────────────────────────
def _clean_vtt(raw: str) -> str:
    """WebVTT 파일에서 순수 텍스트만 추출한다."""
    raw = re.sub(r"WEBVTT.*?\n\n", "", raw, flags=re.DOTALL)
    raw = re.sub(r"\d{2}:\d{2}:\d{2}\.\d{3} --> .+\n", "", raw)
    raw = re.sub(r"<\d{2}:\d{2}:\d{2}\.\d{3}>", "", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = raw.replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")
    raw = re.sub(r"align:\S+\s+position:\S+", "", raw)

    seen: set[str] = set()
    lines: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if line not in seen:
            seen.add(line)
            lines.append(line)

    return " ".join(lines)


HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

TISTORY_POST_RE = re.compile(r"https?://[a-zA-Z0-9-]+\.tistory\.com/\d+")
DESC_URL_RE = re.compile(r"https?://[^\s\)\]>\"]+")
MAX_REDIRECT_HOPS = 10

SHORT_LINK_HOSTS = (
    "litt.ly",
    "bit.ly",
    "bitly.ws",
    "naver.me",
    "t.co",
    "reurl.kr",
    "vo.la",
    "me2.do",
    "gg.gg",
    "han.gl",
)

SKIP_LINK_HOSTS = (
    "youtube.com",
    "youtu.be",
    "instagram.com",
    "facebook.com",
    "tiktok.com",
    "coupang.com",
    "smartstore.naver.com",
    "brand.naver.com",
    "mkt.shopping.naver.com",
    "upbit",
    "forms.gle",
    "form.naver.com",
)

# 프로필 허브 등 개별 글로 리다이렉트되지 않는 단축 URL
SKIP_REDIRECT_URLS = frozenset(
    {
        "https://litt.ly/1mincook",
        "http://litt.ly/1mincook",
    }
)

_RESOLVE_CACHE: dict[str, str | None] = {}


def _normalize_url(url: str) -> str:
    return url.rstrip(".,)")


def _extract_description_urls(text: str) -> list[str]:
    seen: set[str] = set()
    urls: list[str] = []
    for raw in DESC_URL_RE.findall(text):
        url = _normalize_url(raw)
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def _find_tistory_urls(*sources: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for src in sources:
        for match in TISTORY_POST_RE.findall(src):
            if match not in seen:
                seen.add(match)
                found.append(match)
    return found


def _meta_refresh_url(html: str, base_url: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    meta = soup.find("meta", attrs={"http-equiv": re.compile(r"refresh", re.I)})
    if not meta or not meta.get("content"):
        return None
    match = re.search(r"url=(.+)$", meta["content"], flags=re.I)
    if not match:
        return None
    target = match.group(1).strip().strip("'\"")
    return urljoin(base_url, target)


def _resolve_tistory_url(
    start_url: str,
    session: requests.Session | None = None,
) -> str | None:
    """HTTP 리다이렉트·meta refresh·HTML 내 링크를 따라 티스토리 글 URL을 찾는다."""
    normalized = _normalize_url(start_url)
    if normalized in SKIP_REDIRECT_URLS:
        return None
    if normalized in _RESOLVE_CACHE:
        return _RESOLVE_CACHE[normalized]

    sess = session or requests.Session()
    visited: set[str] = set()
    queue: list[str] = [normalized]
    result: str | None = None

    while queue and len(visited) < MAX_REDIRECT_HOPS:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)

        direct = _find_tistory_urls(url)
        if direct:
            result = direct[0]
            break

        try:
            response = sess.get(
                url,
                headers=HTTP_HEADERS,
                timeout=10,
                allow_redirects=True,
            )
            response.raise_for_status()
            response.encoding = response.apparent_encoding or "utf-8"
        except Exception:
            continue

        redirect_chain = [hop.url for hop in response.history] + [response.url]
        for hop_url in redirect_chain:
            hits = _find_tistory_urls(hop_url)
            if hits:
                result = hits[0]
                break
        if result:
            break

        hits = _find_tistory_urls(response.text)
        if hits:
            result = hits[0]
            break

        for anchor in BeautifulSoup(response.text, "html.parser").find_all("a", href=True):
            href = urljoin(response.url, anchor["href"])
            if href in visited:
                continue
            if TISTORY_POST_RE.search(href):
                result = TISTORY_POST_RE.search(href).group(0)
                break
        if result:
            break

        next_url = _meta_refresh_url(response.text, response.url)
        if next_url and next_url not in visited:
            queue.append(next_url)

    _RESOLVE_CACHE[normalized] = result
    return result


def _pick_candidate_urls(text: str) -> list[str]:
    """직접 티스토리 URL -> 단축 URL -> 기타 URL 순으로 후보를 정렬한다."""
    urls = _extract_description_urls(text)
    direct = [u for u in urls if TISTORY_POST_RE.search(u)]
    short: list[str] = []
    other: list[str] = []

    for url in urls:
        if url in direct:
            continue
        if _normalize_url(url) in SKIP_REDIRECT_URLS:
            continue
        host = urlparse(url).netloc.lower()
        if any(skip in host for skip in SKIP_LINK_HOSTS):
            continue
        if any(short_host in host for short_host in SHORT_LINK_HOSTS):
            short.append(url)
        else:
            other.append(url)

    return direct + short + other


def _scrape_tistory_page(url: str, session: requests.Session | None = None) -> str:
    sess = session or requests.Session()
    try:
        response = sess.get(url, headers=HTTP_HEADERS, timeout=10)
        response.raise_for_status()
        response.encoding = response.apparent_encoding or "utf-8"

        soup = BeautifulSoup(response.text, "html.parser")
        article = soup.select_one(
            ".tt_article_useless_p_margin, .article_view, .entry-content"
        )

        if article:
            text = article.get_text(separator="\n", strip=True)
        elif soup.body:
            text = soup.body.get_text(separator="\n", strip=True)[:3000]
        else:
            text = ""

        if not text:
            return ""

        return (
            "\n\n--- [티스토리 블로그 원문 (★★★★★ 최우선 신뢰)] ---\n"
            f"{text}\n"
        )
    except Exception as exc:
        print(f"  -> [WARN] 블로그 크롤링 실패 ({url}): {exc}")
        return ""


def fetch_tistory_recipe(text: str) -> str:
    """설명란 URL에서 티스토리 글을 찾고, 필요 시 리다이렉트를 추적해 본문을 긁어온다."""
    session = requests.Session()
    for candidate in _pick_candidate_urls(text):
        if TISTORY_POST_RE.search(candidate):
            tistory_url = TISTORY_POST_RE.search(candidate).group(0)
            source = candidate
        else:
            tistory_url = _resolve_tistory_url(candidate, session=session)
            source = candidate

        if not tistory_url:
            continue

        content = _scrape_tistory_page(tistory_url, session=session)
        if content:
            if source != tistory_url:
                print(f"  -> [INFO] 리다이렉트 추적: {source} -> {tistory_url}")
            return content

    return ""


def load_video_data(info_path: Path) -> dict:
    """단일 .info.json + .ko.vtt 쌍을 로드한다."""
    stem = info_path.name.replace(".info.json", "")
        vtt_path = info_path.parent / f"{stem}.ko.vtt"
        if not vtt_path.exists():
        raise FileNotFoundError(f"VTT 없음: {vtt_path}")

        with info_path.open(encoding="utf-8") as f:
            info = json.load(f)

        title = info.get("title", "").strip()
        description = info.get("description", "").strip()

        with vtt_path.open(encoding="utf-8") as f:
            transcript = _clean_vtt(f.read())

        return {
            "title": title,
            "description": description,
            "transcript": transcript,
            "video_id": stem,
        "youtube_id": info.get("id", ""),
    }


def iter_all_videos(video_dir: Path = RAW_DATA_DIR) -> Iterator[dict]:
    """VTT가 있는 모든 영상 데이터를 순회한다."""
    for info_path in sorted(video_dir.glob("*.info.json")):
        stem = info_path.name.replace(".info.json", "")
        vtt_path = info_path.parent / f"{stem}.ko.vtt"
        if not vtt_path.exists():
            continue
        yield load_video_data(info_path)


def _description_has_recipe_link(description: str) -> bool:
    """티스토리 직링크 또는 단축 URL 후보가 있는지 빠르게 판별한다."""
    if TISTORY_POST_RE.search(description):
        return True
    return any(host in description for host in SHORT_LINK_HOSTS)


def load_sample_video(video_dir: Path = RAW_DATA_DIR) -> dict:
    """티스토리(직접·리다이렉트) 연동 가능한 영상 우선, 없으면 첫 번째 영상."""
    fallback: dict | None = None
    redirect_candidates: list[dict] = []

    for data in iter_all_videos(video_dir):
        if fallback is None:
            fallback = data
        if TISTORY_POST_RE.search(data["description"]):
            return data
        if _description_has_recipe_link(data["description"]):
            redirect_candidates.append(data)

    for data in redirect_candidates:
        if fetch_tistory_recipe(data["description"]):
            return data

    if fallback:
        return fallback
    raise FileNotFoundError("VTT 쌍이 있는 영상을 찾지 못했습니다.")


def load_blog_post(json_path: Path) -> dict:
    with json_path.open(encoding="utf-8") as f:
        row = json.load(f)
    return {
        "post_id": str(row["post_id"]),
        "title": row.get("title", "").strip(),
        "body": row.get("body", "").strip(),
        "url": row.get("url", ""),
    }


def iter_blog_posts(blog_dir: Path = BLOG_RAW_DIR) -> Iterator[dict]:
    for json_path in sorted(blog_dir.glob("*.json")):
        if json_path.name == "manifest.json":
            continue
        try:
            data = load_blog_post(json_path)
        except (json.JSONDecodeError, KeyError):
            continue
        if data["body"]:
            yield data


def build_blog_context(data: dict) -> str:
    """티스토리 블로그 크롤 raw(JSON) 전용 컨텍스트."""
    return "\n".join(
        [
            f"--- [레시피 제목] ---\n{data['title']}",
            "\n=========================================",
            "\n--- [티스토리 블로그 원문 (★★★★★ 최우선 신뢰)] ---\n"
            f"{data['body']}",
            "=========================================",
        ]
    )


def build_context(data: dict) -> str:
    """
    자막을 먼저 배치하고, 더보기 설명란·티스토리 블로그를 맨 마지막에 배치한다.
    (Recency Bias: LLM이 설명란/블로그 원문을 최우선으로 인식)
    """
    blog_content = fetch_tistory_recipe(data["description"])

    parts = [
        f"--- [영상 제목] ---\n{data['title']}",
        f"\n--- [자막 전문 (참고용)] ---\n{data['transcript']}",
        "\n=========================================",
        f"--- [더보기 설명란] ---\n{data['description']}",
        blog_content,
        "=========================================",
    ]
    return "\n".join(parts)


# ─────────────────────────────────────────────
# 2. LLM 연동 (Gemini 네이티브 구조화 출력)
# ─────────────────────────────────────────────
SYSTEM_PROMPT = """당신은 한국 요리 레시피 데이터 정규화(Data Normalization) 전문가입니다.
유튜브 영상의 [더보기 설명란], [티스토리 블로그 원문], [자막 전문]을 분석하여 식재료와 정량 데이터를 추출하십시오.

### 🚨 [중요] 데이터 우선순위 (Attention Guide)
1. **[티스토리 블로그 원문]**이 있으면 무조건 최우선 신뢰. g/ml/숟가락 단위가 정리된 재료표를 그대로 따르십시오.
2. **[더보기 설명란]**이 두 번째. 자막보다 우선합니다.
3. **자막**은 위 두 소스에 없는 누락 정보를 보완할 때만 사용하세요.

### 📝 추출 및 변환 룰 (Two-Step Process)
모든 식재료에 대해 다음 두 단계를 거칩니다.
* Step 1. `amount_raw` (원문 추출): 블로그/설명란/자막에 적힌 표현을 날것 그대로 적습니다.
* Step 2. `amount` & `unit` (정규화): 컴퓨터가 계산할 수 있도록 수치(float)와 단위(string)로 쪼갭니다. 정량화할 수 없는 추상적 표현이면 둘 다 null로 둡니다.

### 💡 정규화 예시 (이 패턴을 엄격히 따르십시오)
- "물 500ml" -> amount_raw: "500ml", amount: 500.0, unit: "ml"
- "간장 2스푼" -> amount_raw: "2스푼", amount: 2.0, unit: "T" (스푼, 큰술, 밥숟가락 = T)
- "참기름 1작은술" -> amount_raw: "1작은술", amount: 1.0, unit: "t" (작은술, 티스푼 = t)
- "양파 반 개" -> amount_raw: "반 개", amount: 0.5, unit: "개" (반 = 0.5)
- "대파 1/2대" -> amount_raw: "1/2대", amount: 0.5, unit: "대"
- "소금 약간" -> amount_raw: "약간", amount: null, unit: null
- "후추 톡톡" -> amount_raw: "톡톡", amount: null, unit: null
- "돼지고기 6,000원 어치" -> amount_raw: "6,000원 어치", amount: 6000.0, unit: "원어치"
- "물 적당량" -> amount_raw: "적당량", amount: null, unit: null
- "설탕 1~2큰술" -> amount_raw: "1~2큰술", amount: 1.5, unit: "T" (범위는 평균값)
- "식용유 한 바퀴" -> amount_raw: "한 바퀴", amount: 1.0, unit: "T"

### servings
- "2인분", "3~4인분" 등 명시된 경우만 정수(범위는 평균 반올림). 없으면 null.
"""


def _invoke_gemini(context: str, api_key: str) -> tuple[Recipe, str]:
    """Gemini를 호출하고 (Recipe, model_name)을 반환한다."""
    last_error: Exception | None = None
    for model_name in GEMINI_MODEL_CANDIDATES:
        try:
            model = genai.GenerativeModel(
                model_name=model_name,
                system_instruction=SYSTEM_PROMPT,
            )
            response = model.generate_content(
                "아래 영상 정보를 Two-Step으로 분석하세요. "
                "모든 식재료에 amount_raw를 채우고, 가능하면 amount/unit으로 정규화하세요.\n\n"
                + context,
                generation_config=genai.GenerationConfig(
                    response_mime_type="application/json",
                    response_schema=RECIPE_RESPONSE_SCHEMA,
                    temperature=0.0,  # 환각 방지 및 결정론적 파싱을 위해 0.0 강제
                ),
            )
            parsed = json.loads(response.text.strip())
            return Recipe.model_validate(parsed), model_name
        except Exception as exc:
            print(f"      [WARN] {model_name} 실패: {type(exc).__name__}")
            last_error = exc
            time.sleep(2)
            continue

    raise RuntimeError("사용 가능한 Gemini 모델을 찾지 못했습니다.") from last_error


def call_llm(
    context: str,
    api_key: Optional[str] = None,
    *,
    verbose: bool = True,
) -> tuple[Recipe, str]:
    """
    Google Gemini Flash 모델을 호출해 완벽한 구조의 Recipe 객체를 반환한다.
    """
    resolved_key = api_key or os.environ.get("GEMINI_API_KEY")
    if not resolved_key:
        raise ValueError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")

    genai.configure(api_key=resolved_key)

    recipe, model_name = _invoke_gemini(context, resolved_key)
    if verbose:
        print(f"      사용 모델: {model_name} (Two-Step, 재료 {len(recipe.ingredients)}개)")
    return recipe, model_name


def _count_video_pairs(video_dir: Path = RAW_DATA_DIR) -> int:
    count = 0
    for info_path in video_dir.glob("*.info.json"):
        stem = info_path.name.replace(".info.json", "")
        if (video_dir / f"{stem}.ko.vtt").exists():
            count += 1
    return count


def _iter_pending_info_paths(
    video_dir: Path = RAW_DATA_DIR,
    completed: set[str] | None = None,
) -> Iterator[Path]:
    """VTT가 있고 아직 파싱되지 않은 info.json 경로만 순회 (메모리 절약)."""
    done = completed or set()
    for info_path in sorted(video_dir.glob("*.info.json")):
        stem = info_path.name.replace(".info.json", "")
        if not (video_dir / f"{stem}.ko.vtt").exists():
            continue
        if stem in done:
            continue
        yield info_path


def _load_completed_ids() -> set[str]:
    """이미 파싱 완료된 video_id 집합."""
    completed: set[str] = set()
    if not OUTPUT_JSONL.exists():
        return completed
    with OUTPUT_JSONL.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            completed.add(row["video_id"])
    return completed


COLON_INGREDIENT_RE = re.compile(r"^(.+?)\s*:\s*(.+)$")
SPACE_INGREDIENT_RE = re.compile(
    r"^([가-힣A-Za-z][가-힣A-Za-z0-9\s\(\)]*?)\s+([\d./~,\-]+.*)$"
)
INGREDIENT_STEP_RE = re.compile(r"^\d+[\.\)]\s*")
NAME_ONLY_INGREDIENT_RE = re.compile(r"^[가-힣A-Za-z][가-힣A-Za-z0-9\s]{1,28}$")
SKIP_INGREDIENT_MARKERS = ("반응형", "728x90", "완성", "광고", "이미지")
SKIP_NAME_ONLY = (
    "재료",
    "[재료]",
    "레시피",
    "영상",
    "반응형",
)


def _guess_unit(rest: str) -> str | None:
    rest = rest.strip().strip("()").split(",")[0].split("(")[0].strip()
    if not rest:
        return None
    unit_aliases = {
        "g": "g",
        "kg": "kg",
        "ml": "ml",
        "l": "l",
        "숟가락": "T",
        "스푼": "T",
        "큰술": "T",
        "밥숟가락": "T",
        "작은술": "t",
        "티스푼": "t",
        "개": "개",
        "대": "대",
        "장": "장",
        "모": "모",
        "컵": "컵",
        "포기": "포기",
        "줄": "줄",
        "마리": "마리",
        "봉": "봉",
    }
    for key, unit in unit_aliases.items():
        if key in rest:
            return unit
    if len(rest) <= 4 and rest.isascii() is False:
        return rest
    return None


def _normalize_amount_unit(amount_raw: str) -> tuple[float | None, str | None]:
    s = amount_raw.strip()
    vague = ("약간", "조금", "적당", "넉넉", "톡톡", "한 줌", "조금씩")
    if any(v in s for v in vague):
        return None, None

    m = re.search(r"([\d,]+)\s*원", s)
    if m:
        return float(m.group(1).replace(",", "")), "원어치"

    m = re.match(r"(\d+)\s*/\s*(\d+)\s*(.*)", s)
    if m:
        val = int(m.group(1)) / int(m.group(2))
        unit = _guess_unit(m.group(3)) or "개"
        return val, unit

    m = re.match(r"([\d.]+)\s*~\s*([\d.]+)\s*(.*)", s)
    if m:
        val = (float(m.group(1)) + float(m.group(2))) / 2
        return val, _guess_unit(m.group(3))

    m = re.match(r"^([\d.,]+)\s*(.*)$", s)
    if m:
        try:
            val = float(m.group(1).replace(",", ""))
        except ValueError:
            return None, None
        return val, _guess_unit(m.group(2))

    return None, None


def _parse_servings_from_text(text: str) -> int | None:
    m = re.search(r"(\d+)\s*~\s*(\d+)\s*인분", text)
    if m:
        return round((int(m.group(1)) + int(m.group(2))) / 2)
    m = re.search(r"(\d+)\s*인분", text)
    if m:
        return int(m.group(1))
    return None


def _is_fragmented_body(body: str) -> bool:
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if len(lines) < 10:
        return False
    colon_only = sum(1 for ln in lines if ln == ":")
    short_lines = sum(1 for ln in lines if len(ln) <= 2)
    return colon_only >= 3 or (short_lines / len(lines)) > 0.35


def _rejoin_fragmented_body(body: str) -> str:
    """티스토리 본문이 '이름\\n:\\n분량' 형태로 쪼개진 경우 한 줄로 복원한다."""
    parts = [p.strip().strip(",.") for p in body.splitlines() if p.strip().strip(",.")]
    lines: list[str] = []
    i = 0
    while i < len(parts):
        part = parts[i]
        if i + 1 < len(parts) and parts[i + 1] == ":":
            name = part
            i += 2
            amount_parts: list[str] = []
            while i < len(parts):
                nxt = parts[i]
                if nxt == ":":
                    break
                if i + 1 < len(parts) and parts[i + 1] == ":":
                    break
                if re.match(r"^\d+\.?$", nxt):
                    break
                if nxt.startswith("<") and nxt.endswith(">"):
                    break
                amount_parts.append(nxt)
                i += 1
            lines.append(f"{name}: {' '.join(amount_parts)}")
            continue
        lines.append(part)
        i += 1
    return "\n".join(lines)


def _extract_triplet_ingredients(lines: list[str]) -> list[tuple[str, str]]:
    """'식용유\\n4\\n숟가락'처럼 이름·수량·단위가 줄바꿈으로 나뉜 패턴."""
    pairs: list[tuple[str, str]] = []
    i = 0
    while i < len(lines) - 2:
        name, amount, unit = lines[i], lines[i + 1], lines[i + 2]
        if (
            len(name) >= 2
            and re.match(r"^[\d./~,\-]+$", amount)
            and unit
            and not INGREDIENT_STEP_RE.match(name)
            and name not in ("재료", "[재료]")
        ):
            pairs.append((name, f"{amount} {unit}"))
            i += 3
            continue
        i += 1
    return pairs


def _extract_compact_colon_pairs(body: str) -> list[tuple[str, str]]:
    compact = re.sub(r"\s+", " ", body.replace("\n", " ")).strip()
    pattern = re.compile(
        r"([가-힣A-Za-z][가-힣A-Za-z0-9\s]{1,22}?)\s*:\s*"
        r"([^:<>]+?)(?=\s+[가-힣A-Za-z][가-힣A-Za-z0-9\s]{1,20}?\s*:|(?:\d+[\.\),])|<|$)"
    )
    pairs: list[tuple[str, str]] = []
    for name, amount in pattern.findall(compact):
        name = name.strip()
        amount = amount.strip().strip(",.")
        if len(name) >= 2 and amount and name not in ("계량", "재료"):
            pairs.append((name, amount))
    return pairs


def _extract_ingredient_lines(body: str) -> list[tuple[str, str]]:
    if _is_fragmented_body(body):
        body = _rejoin_fragmented_body(body)

    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add_pair(name: str, amount: str) -> None:
        from backend.services.ingredient_name_parser import parse_ingredient_display_name

        name = name.strip()
        amount = amount.strip()
        if "<" in amount:
            amount = amount.split("<", 1)[0].strip()
        clean, embedded = parse_ingredient_display_name(name)
        if not clean:
            return
        name = clean
        if embedded and not amount:
            amount = embedded
        elif embedded and amount:
            amount = f"{embedded} ({amount})"
        if len(name) < 2 or not amount:
            return
        if name in ("계량", "재료", "[재료]"):
            return
        if any(marker in name or marker in amount for marker in SKIP_INGREDIENT_MARKERS):
            return
        if INGREDIENT_STEP_RE.match(name):
            return
        key = (name, amount)
        if key not in seen:
            seen.add(key)
            pairs.append(key)

    section_starts = [
        i
        for i, line in enumerate(lines)
        if line in ("재료", "[재료]") or re.fullmatch(r"\[?재료\]?", line)
    ]
    for start in section_starts:
        section_lines = lines[start + 1 :]
        for line in section_lines:
            if INGREDIENT_STEP_RE.match(line) and pairs:
                break
            if line.startswith("<") and line.endswith(">"):
                continue
            colon = COLON_INGREDIENT_RE.match(line)
            if colon:
                add_pair(colon.group(1), colon.group(2))
                continue
            space = SPACE_INGREDIENT_RE.match(line)
            if space:
                add_pair(space.group(1), space.group(2))
        for name, amount in _extract_triplet_ingredients(section_lines):
            add_pair(name, amount)
        for line in section_lines:
            if INGREDIENT_STEP_RE.match(line):
                if pairs:
                    break
                continue
            if line.startswith("<") or line.startswith("["):
                continue
            if (
                NAME_ONLY_INGREDIENT_RE.fullmatch(line)
                and line not in SKIP_NAME_ONLY
                and not re.search(r"\d", line)
            ):
                add_pair(line, "적당량")

    if not pairs:
        for line in lines[:120]:
            if INGREDIENT_STEP_RE.match(line):
                break
            colon = COLON_INGREDIENT_RE.match(line)
            if colon:
                add_pair(colon.group(1), colon.group(2))
        for name, amount in _extract_triplet_ingredients(lines[:120]):
            add_pair(name, amount)

    if len(pairs) < 3:
        for name, amount in _extract_compact_colon_pairs(body):
            add_pair(name, amount)

    return pairs


def parse_blog_recipe_rules(body: str, title: str) -> Recipe:
    """티스토리 블로그 본문에서 재료표를 규칙 기반으로 추출한다."""
    raw_rows: list[dict] = []
    for name, amount_raw in _extract_ingredient_lines(body):
        amount, unit = _normalize_amount_unit(amount_raw)
        raw_rows.append(
            {
                "name": name,
                "amount_raw": amount_raw,
                "amount": amount,
                "unit": unit,
            }
        )
    ingredients = [Ingredient(**row) for row in clean_ingredient_list(raw_rows)]
    return Recipe(
        title=title,
        servings=_parse_servings_from_text(body),
        ingredients=ingredients,
    )


def _load_completed_post_ids(jsonl_path: Path, id_field: str = "video_id") -> set[str]:
    completed: set[str] = set()
    if not jsonl_path.exists():
        return completed
    with jsonl_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            completed.add(str(row[id_field]))
    return completed


def _write_blog_summary() -> None:
    """parsed_blog_recipes.jsonl -> 요약 JSON 배열."""
    if not BLOG_OUTPUT_JSONL.exists():
        return
    recipes: list[dict] = []
    with BLOG_OUTPUT_JSONL.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            recipes.append(
                {
                    "post_id": row["post_id"],
                    "title": row.get("source_title") or row["recipe"].get("title"),
                    "url": row.get("source_url", ""),
                    "servings": row["recipe"].get("servings"),
                    "ingredient_count": len(row["recipe"].get("ingredients", [])),
                    "ingredients": row["recipe"].get("ingredients", []),
                }
            )
    BLOG_SUMMARY_JSON.write_text(
        json.dumps(recipes, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run_batch_parse_blog_rules() -> None:
    """raw_data/tistory_blog 전체를 규칙 기반으로 파싱해 JSONL/요약 JSON을 생성한다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    all_posts = list(iter_blog_posts())
    if not all_posts:
        raise FileNotFoundError(
            f"블로그 raw 데이터가 없습니다. 먼저 tistory_blog_scraper.py 를 실행하세요: {BLOG_RAW_DIR}"
        )

    llm_by_id: dict[str, dict] = {}
    llm_partial = OUTPUT_DIR / "parsed_blog_recipes_llm_partial.jsonl"
    if BLOG_OUTPUT_JSONL.exists():
        llm_partial.write_bytes(BLOG_OUTPUT_JSONL.read_bytes())
        with BLOG_OUTPUT_JSONL.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    row = json.loads(line)
                    if row.get("model", "").startswith("gemini"):
                        llm_by_id[str(row["post_id"])] = row

    print("=" * 60)
    print("  규칙 기반 레시피 파서 - 티스토리 블로그 배치")
    print("=" * 60)
    print(f"[INFO] 대상 글: {len(all_posts)}개 | Gemini 기존: {len(llm_by_id)}개")

    empty = 0
    records: list[dict] = []

    for data in all_posts:
        pid = data["post_id"]
        if pid in llm_by_id and llm_by_id[pid]["recipe"].get("ingredients"):
            records.append(llm_by_id[pid])
            continue

        recipe = parse_blog_recipe_rules(data["body"], data["title"])
        if not recipe.ingredients:
            empty += 1
        records.append(
            {
                "post_id": pid,
                "source": "tistory_blog",
                "source_url": data.get("url", ""),
                "source_title": data["title"],
                "body_len": len(data["body"]),
                "model": "rule-based",
                "recipe": recipe.model_dump(),
            }
        )

    with BLOG_OUTPUT_JSONL.open("w", encoding="utf-8") as out_f:
        for record in records:
            out_f.write(json.dumps(record, ensure_ascii=False) + "\n")

    _write_blog_summary()
    with_ing = sum(1 for r in records if r["recipe"].get("ingredients"))
    print(f"[DONE] 저장 {len(records)}건 | 재료 있음 {with_ing}건 | 재료 없음 {empty}건")
    print(f"[PATH] {BLOG_OUTPUT_JSONL}")
    print(f"[PATH] {BLOG_SUMMARY_JSON}")


def _load_blog_records() -> dict[str, dict]:
    records: dict[str, dict] = {}
    if not BLOG_OUTPUT_JSONL.exists():
        return records
    with BLOG_OUTPUT_JSONL.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                row = json.loads(line)
                records[str(row["post_id"])] = row
    return records


def run_batch_parse_blog_fill() -> None:
    """재료가 비어 있는 글만 규칙 파서 재시도 후, 남으면 Gemini로 보완한다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    records = _load_blog_records()
    posts = {p["post_id"]: p for p in iter_blog_posts()}
    empty_ids = [
        pid
        for pid, row in records.items()
        if not row.get("recipe", {}).get("ingredients")
    ]
    for pid, post in posts.items():
        if pid not in records:
            empty_ids.append(pid)

    empty_ids = sorted(set(empty_ids), key=int, reverse=True)

    print("=" * 60)
    print("  블로그 레시피 보완 (규칙 -> Gemini)")
    print("=" * 60)
    print(f"[INFO] 재료 없음 {len(empty_ids)}건")

    if not empty_ids:
        print("[DONE] 보완할 글이 없습니다.")
        _write_blog_summary()
        return

    rule_fixed = 0
    for pid in empty_ids:
        post = posts.get(pid)
        if not post:
            continue
        recipe = parse_blog_recipe_rules(post["body"], post["title"])
        if recipe.ingredients:
            records[pid] = {
                "post_id": pid,
                "source": "tistory_blog",
                "source_url": post.get("url", ""),
                "source_title": post["title"],
                "body_len": len(post["body"]),
                "model": "rule-based-v2",
                "recipe": recipe.model_dump(),
            }
            rule_fixed += 1

    still_empty = [
        pid for pid in empty_ids if not records.get(pid, {}).get("recipe", {}).get("ingredients")
    ]
    print(f"[RULE] 규칙 보완 {rule_fixed}건 | 남음 {len(still_empty)}건")

    gemini_fixed = 0
    if still_empty:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            print("[WARN] GEMINI_API_KEY 없음 - Gemini 보완 생략")
        else:
            genai.configure(api_key=api_key)
            consecutive_quota_errors = 0
            for idx, pid in enumerate(still_empty, start=1):
                post = posts[pid]
                print(f"\n[{idx}/{len(still_empty)}] Gemini post_id={pid}")
                try:
                    context = build_blog_context(post)
                    recipe, model_name = call_llm(context, api_key, verbose=False)
                    if recipe.ingredients:
                        records[pid] = {
                            "post_id": pid,
                            "source": "tistory_blog",
                            "source_url": post.get("url", ""),
                            "source_title": post["title"],
                            "body_len": len(post["body"]),
                            "model": model_name,
                            "recipe": recipe.model_dump(),
                        }
                        gemini_fixed += 1
                        consecutive_quota_errors = 0
                        print(f"  -> OK ({len(recipe.ingredients)}개)")
                    else:
                        print("  -> SKIP (재료 0개)")
                except Exception as exc:
                    print(f"  -> FAIL ({exc})")
                    if "ResourceExhausted" in type(exc).__name__ or "ResourceExhausted" in str(exc):
                        consecutive_quota_errors += 1
                        if consecutive_quota_errors >= 3:
                            print("[WARN] 할당량 초과 - Gemini 보완 중단")
                            break
                    else:
                        consecutive_quota_errors = 0
                if idx < len(still_empty):
                    time.sleep(BATCH_SLEEP_SEC)

    # posts never in records
    for pid, post in posts.items():
        if pid not in records:
            recipe = parse_blog_recipe_rules(post["body"], post["title"])
            records[pid] = {
                "post_id": pid,
                "source": "tistory_blog",
                "source_url": post.get("url", ""),
                "source_title": post["title"],
                "body_len": len(post["body"]),
                "model": "rule-based-v2" if recipe.ingredients else "rule-based",
                "recipe": recipe.model_dump(),
            }

    ordered = [records[pid] for pid in sorted(records.keys(), key=int, reverse=True)]
    with BLOG_OUTPUT_JSONL.open("w", encoding="utf-8") as out_f:
        for record in ordered:
            out_f.write(json.dumps(record, ensure_ascii=False) + "\n")

    _write_blog_summary()
    with_ing = sum(1 for r in ordered if r["recipe"].get("ingredients"))
    print("\n" + "=" * 60)
    print(
        f"[DONE] 전체 {len(ordered)}건 | 재료 있음 {with_ing}건 | "
        f"규칙보완 +{rule_fixed} | Gemini +{gemini_fixed}"
    )
    print(f"[PATH] {BLOG_OUTPUT_JSONL}")


def run_batch_parse_blog() -> None:
    """raw_data/tistory_blog JSON 전체를 Gemini로 파싱한다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    completed = _load_completed_post_ids(BLOG_OUTPUT_JSONL, id_field="post_id")
    all_posts = list(iter_blog_posts())
    pending = [p for p in all_posts if p["post_id"] not in completed]

    print("=" * 60)
    print("  Gemini 레시피 파서 - 티스토리 블로그 배치")
    print("=" * 60)
    print(
        f"[INFO] 전체 글: {len(all_posts)}개 | 완료: {len(completed)}개 | "
        f"남음: {len(pending)}개"
    )
    print(f"[PATH] 출력: {BLOG_OUTPUT_JSONL}")

    if not pending:
        print("[DONE] 이미 모든 블로그 글 파싱이 완료되었습니다.")
        _write_blog_summary()
        return

    if not all_posts:
        raise FileNotFoundError(
            f"블로그 raw 데이터가 없습니다. 먼저 tistory_blog_scraper.py 를 실행하세요: {BLOG_RAW_DIR}"
        )

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")
    genai.configure(api_key=api_key)

    success = 0
    failed = 0
    consecutive_quota_errors = 0

    with BLOG_OUTPUT_JSONL.open("a", encoding="utf-8") as out_f:
        for idx, data in enumerate(pending, start=1):
            pid = data["post_id"]
            print(
                f"\n[{idx}/{len(pending)}] post_id={pid} | "
                f"{data['title'][:40]}... | 본문 {len(data['body'])}자"
            )
            try:
                context = build_blog_context(data)
                recipe, model_name = call_llm(context, api_key, verbose=False)
                record = {
                    "post_id": pid,
                    "source": "tistory_blog",
                    "source_url": data.get("url", ""),
                    "source_title": data["title"],
                    "body_len": len(data["body"]),
                    "model": model_name,
                    "recipe": recipe.model_dump(),
                }
                out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
                out_f.flush()
                success += 1
                consecutive_quota_errors = 0
                print(f"  -> OK (재료 {len(recipe.ingredients)}개)")
            except Exception as exc:
                failed += 1
                with BLOG_ERROR_LOG.open("a", encoding="utf-8") as err_f:
                    err_f.write(f"{pid}\t{type(exc).__name__}\t{exc}\n")
                print(f"  -> FAIL ({exc})")
                if "ResourceExhausted" in type(exc).__name__ or "ResourceExhausted" in str(exc):
                    consecutive_quota_errors += 1
                    if consecutive_quota_errors >= 3:
                        print(
                            "\n[WARN] Gemini 할당량 초과로 중단합니다. "
                            "blog-batch-rules 로 나머지를 처리하세요."
                        )
                        break
                else:
                    consecutive_quota_errors = 0

            if idx < len(pending):
                time.sleep(BATCH_SLEEP_SEC)

    _write_blog_summary()
    print("\n" + "=" * 60)
    print(
        f"[DONE] 배치 완료 | 성공 {success} | 실패 {failed} | "
        f"누적 {len(completed) + success}/{len(all_posts)}"
    )
    print(f"[PATH] 요약: {BLOG_SUMMARY_JSON}")


def run_batch_parse() -> None:
    """raw_data/youtube_recipes 전체를 Gemini로 파싱해 JSONL에 저장한다."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    completed = _load_completed_ids()
    total = _count_video_pairs()
    pending_paths = list(_iter_pending_info_paths(completed=completed))
    pending_count = len(pending_paths)

    print("=" * 60)
    print("  Gemini 레시피 파서 - 전체 배치")
    print("=" * 60)
    print(f"[INFO] 전체 영상: {total}개 | 완료: {len(completed)}개 | 남음: {pending_count}개")
    print(f"[PATH] 출력: {OUTPUT_JSONL}")

    if pending_count == 0:
        print("[DONE] 이미 모든 영상 파싱이 완료되었습니다.")
        return

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")
    genai.configure(api_key=api_key)

    success = 0
    failed = 0

    with OUTPUT_JSONL.open("a", encoding="utf-8") as out_f:
        for idx, info_path in enumerate(pending_paths, start=1):
            data = load_video_data(info_path)
            vid = data["video_id"]
            print(
                f"\n[{idx}/{pending_count}] {vid} | "
                f"설명 {len(data['description'])}자 | 자막 {len(data['transcript'])}자"
            )

            try:
                context = build_context(data)
                has_blog = "티스토리 블로그 원문" in context
                if has_blog:
                    print("  -> 티스토리 블로그 본문 연동됨")
                recipe, model_name = call_llm(context, api_key, verbose=False)
                record = {
                    "video_id": vid,
                    "youtube_id": data.get("youtube_id", ""),
                    "source_title": data["title"],
                    "description_len": len(data["description"]),
                    "transcript_len": len(data["transcript"]),
                    "model": model_name,
                    "recipe": recipe.model_dump(),
                }
                out_f.write(json.dumps(record, ensure_ascii=False) + "\n")
                out_f.flush()
                success += 1
                print(f"  -> OK (재료 {len(recipe.ingredients)}개, 모델 {model_name})")
            except Exception as exc:
                failed += 1
                err_msg = f"{vid}\t{type(exc).__name__}\t{exc}\n"
                with ERROR_LOG.open("a", encoding="utf-8") as err_f:
                    err_f.write(err_msg)
                print(f"  -> FAIL ({exc})")

            if idx < pending_count:
                time.sleep(BATCH_SLEEP_SEC)

    print("\n" + "=" * 60)
    print(
        f"[DONE] 배치 완료 | 성공 {success} | 실패 {failed} | "
        f"누적 {len(completed) + success}/{total}"
    )


# ─────────────────────────────────────────────
# 3. 테스트: 단일 샘플 파싱
# ─────────────────────────────────────────────
def test_parse_single_recipe() -> None:
    """
    raw_data/youtube_recipes/ 에서 VTT가 있는 첫 번째 영상 1개를 골라
    LLM으로 파싱한 결과를 콘솔에 출력한다.
    """
    print("=" * 60)
    print("  Gemini 레시피 파서 - 단일 샘플 테스트")
    print("=" * 60)

    print("\n[1/3] 원시 데이터 로딩 중...")
    data = load_sample_video()
    print(f"      영상 ID  : {data['video_id']}")
    print(f"      제목     : {data['title']}")
    print(f"      설명 길이: {len(data['description'])}자")
    print(f"      자막 길이: {len(data['transcript'])}자")
    blog_preview = fetch_tistory_recipe(data["description"])
    if blog_preview:
        print(f"      티스토리 블로그: 연동됨 ({len(blog_preview)}자)")
    else:
        print("      티스토리 블로그: 없음")

    context = build_context(data)

    print("\n[2/3] Gemini API 호출 중...")
    recipe, model_name = call_llm(context)

    print("\n[3/3] 파싱 결과")
    print("-" * 60)
    print(json.dumps(recipe.model_dump(), ensure_ascii=False, indent=2))
    print("-" * 60)
    print(f"\n[DONE] 완료! 재료 {len(recipe.ingredients)}개 추출됨.")
    for ing in recipe.ingredients:
        qty = f"{ing.amount}{ing.unit}" if ing.amount is not None and ing.unit else "(정량화 없음)"
        print(f"  - {ing.name}: [{ing.amount_raw}] -> {qty}")


def test_redirect_demo() -> None:
    """설명란·단축 URL에서 티스토리 글 URL 추적 여부를 확인한다."""
    print("=" * 60)
    print("  리다이렉트 추적 데모")
    print("=" * 60)

    samples = [
        ("직접 티스토리", "https://chef-choice.tistory.com/698"),
        ("litt.ly 허브", "https://litt.ly/1mincook"),
    ]
    for label, url in samples:
        resolved = _resolve_tistory_url(url)
        print(f"\n[{label}] {url}")
        print(f"  resolved: {resolved or '(없음)'}")

    print("\n[크롤 데이터] 티스토리 직링크 영상 탐색...")
    hit = 0
    for data in iter_all_videos():
        if not TISTORY_POST_RE.search(data["description"]):
            continue
        blog = fetch_tistory_recipe(data["description"])
        if blog:
            hit += 1
            print(f"  OK {data['video_id'][:40]}... ({len(blog)}자)")
    print(f"\n[DONE] 직링크 연동 {hit}개")


def test_tistory_demo() -> None:
    """뚝딱이형 제육볶음 티스토리 URL로 블로그 연동 파싱을 검증한다."""
    demo_url = "https://chef-choice.tistory.com/698"
    print("=" * 60)
    print("  티스토리 블로그 연동 데모 (제육볶음)")
    print("=" * 60)

    blog_text = fetch_tistory_recipe(demo_url)
    if not blog_text:
        print("[FAIL] 블로그 본문을 가져오지 못했습니다.")
        return
    print(f"[OK] 블로그 본문 {len(blog_text)}자 수집")

    data = load_sample_video()
    data["description"] = f"{data['description']}\n{demo_url}"
    data["title"] = "뚝딱이형 제육볶음 (티스토리 연동 테스트)"

    context = build_context(data)
    print("\n[Gemini] 파싱 중...")
    recipe, model_name = call_llm(context)

    print("\n[결과]")
    print(json.dumps(recipe.model_dump(), ensure_ascii=False, indent=2))
    print(f"\n[DONE] 재료 {len(recipe.ingredients)}개 | 모델 {model_name}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "batch":
        run_batch_parse()
    elif len(sys.argv) > 1 and sys.argv[1] == "tistory-demo":
        test_tistory_demo()
    elif len(sys.argv) > 1 and sys.argv[1] == "redirect-demo":
        test_redirect_demo()
    elif len(sys.argv) > 1 and sys.argv[1] == "blog-batch":
        run_batch_parse_blog()
    elif len(sys.argv) > 1 and sys.argv[1] == "blog-batch-rules":
        run_batch_parse_blog_rules()
    elif len(sys.argv) > 1 and sys.argv[1] == "blog-batch-fill":
        run_batch_parse_blog_fill()
    else:
    test_parse_single_recipe()