"""15건 샘플 파싱 후 추출 품질을 간단 검증한다."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data_pipeline.llm_parser import (  # noqa: E402
    BATCH_SLEEP_SEC,
    RAW_DATA_DIR,
    build_context,
    call_llm,
    load_video_data,
)

SAMPLE_SIZE = 15
OUTPUT = Path(__file__).resolve().parent.parent / "processed_data" / "sample_validate_15.jsonl"


def pick_sample_paths() -> list[Path]:
    """전체 목록에서 균등 간격으로 SAMPLE_SIZE개 선택 (대용량 JSON 선로드 없음)."""
    all_paths: list[Path] = []
    for info_path in sorted(RAW_DATA_DIR.glob("*.info.json")):
        stem = info_path.name.replace(".info.json", "")
        if (RAW_DATA_DIR / f"{stem}.ko.vtt").exists():
            all_paths.append(info_path)

    if not all_paths:
        return []
    if len(all_paths) <= SAMPLE_SIZE:
        return all_paths

    step = len(all_paths) / SAMPLE_SIZE
    return [all_paths[int(i * step)] for i in range(SAMPLE_SIZE)]


def validate_record(data: dict, recipe: dict) -> dict:
    ings = recipe.get("ingredients", [])
    issues: list[str] = []

    if not ings:
        issues.append("재료 0개")

    quantified = 0
    for i, ing in enumerate(ings):
        if not ing.get("name", "").strip():
            issues.append(f"#{i+1} name 비어있음")
        if not ing.get("amount_raw", "").strip():
            issues.append(f"#{i+1} amount_raw 비어있음")
        amt, unit = ing.get("amount"), ing.get("unit")
        if amt is not None and unit is None:
            issues.append(f"#{i+1} amount만 있고 unit 없음: {ing.get('name')}")
        if amt is None and unit is not None:
            issues.append(f"#{i+1} unit만 있고 amount 없음: {ing.get('name')}")
        if amt is not None and unit:
            quantified += 1

    desc = data["description"]
    desc_hits = sum(1 for ing in ings if ing.get("name") and ing["name"] in desc)

    return {
        "ingredient_count": len(ings),
        "quantified_count": quantified,
        "desc_ingredient_name_hits": desc_hits,
        "issues": issues,
    }


def main() -> None:
    paths = pick_sample_paths()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    print(f"[SAMPLE] {len(paths)}건 검증 시작\n")
    summary = []

    with OUTPUT.open("w", encoding="utf-8") as out_f:
        for idx, info_path in enumerate(paths, 1):
            data = load_video_data(info_path)
            print(f"[{idx}/{len(paths)}] {data['title'][:40]}...")
            print(f"  설명 {len(data['description'])}자 | 자막 {len(data['transcript'])}자")

            try:
                recipe, model = call_llm(build_context(data), verbose=False)
                rec = recipe.model_dump()
                val = validate_record(data, rec)
                row = {
                    "video_id": data["video_id"],
                    "title": data["title"],
                    "description_len": len(data["description"]),
                    "description_preview": data["description"][:400],
                    "model": model,
                    "recipe": rec,
                    "validation": val,
                }
                out_f.write(json.dumps(row, ensure_ascii=False) + "\n")
                out_f.flush()
                summary.append(row)
                print(
                    f"  -> 재료 {val['ingredient_count']}개 | "
                    f"정량화 {val['quantified_count']}개 | "
                    f"설명란명칭일치 {val['desc_ingredient_name_hits']}개"
                )
                if val["issues"]:
                    print(f"  -> 이슈: {', '.join(val['issues'][:3])}")
            except Exception as exc:
                print(f"  -> FAIL: {exc}")

            if idx < len(paths):
                time.sleep(BATCH_SLEEP_SEC)

    # 집계
    ok = [r for r in summary if not r["validation"]["issues"]]
    avg_ing = sum(r["validation"]["ingredient_count"] for r in summary) / max(len(summary), 1)
    avg_q = sum(r["validation"]["quantified_count"] for r in summary) / max(len(summary), 1)

    print("\n" + "=" * 60)
    print(f"[RESULT] 성공 {len(summary)}/{len(paths)} | 이슈 없음 {len(ok)}건")
    print(f"[RESULT] 평균 재료 {avg_ing:.1f}개 | 평균 정량화 {avg_q:.1f}개")
    print(f"[RESULT] 저장: {OUTPUT}")

    print("\n--- 샘플 3건 미리보기 ---")
    for row in summary[:3]:
        print(f"\n■ {row['title']}")
        for ing in row["recipe"]["ingredients"][:8]:
            q = (
                f"{ing['amount']}{ing['unit']}"
                if ing.get("amount") is not None and ing.get("unit")
                else "(정성)"
            )
            print(f"  - {ing['name']}: [{ing['amount_raw']}] -> {q}")


if __name__ == "__main__":
    main()
