"""
뚝딱이형 공식 티스토리(chef-choice.tistory.com) 레시피 글 크롤러.

사용법:
    python data_pipeline/tistory_blog_scraper.py
    python data_pipeline/tistory_blog_scraper.py --limit 20
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "raw_data" / "tistory_blog"
MANIFEST_PATH = OUTPUT_DIR / "manifest.json"

BLOG_BASE = "https://chef-choice.tistory.com"
SITEMAP_URL = f"{BLOG_BASE}/sitemap.xml"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

POST_URL_RE = re.compile(r"^https://chef-choice\.tistory\.com/(\d+)$")
REQUEST_SLEEP_SEC = 1.0


def fetch_post_urls(session: requests.Session) -> list[str]:
    response = session.get(SITEMAP_URL, headers=HTTP_HEADERS, timeout=30)
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls: list[str] = []
    for loc in root.findall(".//sm:loc", ns):
        if loc.text:
            urls.append(loc.text.strip())
    # fallback without namespace
    if not urls:
        for loc in root.iter():
            if loc.tag.endswith("loc") and loc.text:
                urls.append(loc.text.strip())

    post_urls = [u for u in urls if POST_URL_RE.match(u)]
    post_urls.sort(key=lambda u: int(POST_URL_RE.match(u).group(1)), reverse=True)
    return post_urls


def scrape_post_body(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    og = soup.find("meta", property="og:title")
    title = og["content"].strip() if og and og.get("content") else ""
    if not title:
        h = soup.select_one(".title_post, .tit_post, h2.tit_post")
        if h:
            title = h.get_text(strip=True)

    article = soup.select_one(
        ".tt_article_useless_p_margin, .article_view, .entry-content"
    )
    if article:
        body = article.get_text(separator="\n", strip=True)
    elif soup.body:
        body = soup.body.get_text(separator="\n", strip=True)[:8000]
    else:
        body = ""

    return title, body


def crawl_posts(
    *,
    limit: int | None = None,
    resume: bool = True,
    sleep_sec: float = REQUEST_SLEEP_SEC,
) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()

    print("=" * 60)
    print("  뚝딱이형 티스토리 블로그 크롤러")
    print("=" * 60)

    print("\n[1/2] sitemap에서 글 URL 수집...")
    post_urls = fetch_post_urls(session)
    if limit is not None:
        post_urls = post_urls[:limit]
    print(f"      대상 글: {len(post_urls)}개")

    ok = skip = fail = 0
    errors: list[dict[str, str]] = []

    print("\n[2/2] 본문 크롤링...")
    for idx, url in enumerate(post_urls, start=1):
        post_id = POST_URL_RE.match(url).group(1)
        out_path = OUTPUT_DIR / f"{post_id}.json"

        if resume and out_path.exists():
            try:
                existing = json.loads(out_path.read_text(encoding="utf-8"))
                if existing.get("body", "").strip():
                    skip += 1
                    if idx % 50 == 0 or idx == len(post_urls):
                        print(f"  [{idx}/{len(post_urls)}] skip (cached) post_id={post_id}")
                    continue
            except json.JSONDecodeError:
                pass

        print(f"  [{idx}/{len(post_urls)}] {post_id} ...", end=" ", flush=True)
        try:
            response = session.get(url, headers=HTTP_HEADERS, timeout=15)
            response.raise_for_status()
            response.encoding = response.apparent_encoding or "utf-8"
            title, body = scrape_post_body(response.text)
            if not body.strip():
                raise ValueError("본문이 비어 있음")

            record = {
                "post_id": post_id,
                "url": url,
                "title": title,
                "body": body,
                "body_len": len(body),
                "scraped_at": datetime.now(timezone.utc).isoformat(),
            }
            out_path.write_text(
                json.dumps(record, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            ok += 1
            print(f"OK ({len(body)}자)")
        except Exception as exc:
            fail += 1
            errors.append({"post_id": post_id, "url": url, "error": str(exc)})
            print(f"FAIL ({exc})")

        if idx < len(post_urls):
            time.sleep(sleep_sec)

    manifest = {
        "blog": BLOG_BASE,
        "crawled_at": datetime.now(timezone.utc).isoformat(),
        "total_targets": len(post_urls),
        "success": ok,
        "skipped": skip,
        "failed": fail,
        "output_dir": str(OUTPUT_DIR),
        "errors": errors[:50],
    }
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n" + "=" * 60)
    print(f"[DONE] 신규 {ok} | 스킵 {skip} | 실패 {fail} | 저장 {OUTPUT_DIR}")
    print(f"[PATH] manifest: {MANIFEST_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="뚝딱이형 티스토리 블로그 크롤러")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="크롤할 최대 글 수 (테스트용)",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="이미 저장된 글도 다시 크롤",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=REQUEST_SLEEP_SEC,
        help="요청 간 대기(초)",
    )
    args = parser.parse_args()
    crawl_posts(
        limit=args.limit,
        resume=not args.no_resume,
        sleep_sec=args.sleep,
    )


if __name__ == "__main__":
    main()
