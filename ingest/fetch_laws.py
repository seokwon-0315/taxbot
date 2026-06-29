"""추가 세목 법령만 수집 → data/raw/records_laws.jsonl

기존 records.jsonl/주말 수집을 건드리지 않고, 새로 추가한 세목 법령(국세징수·
종합부동산세·국제조세·개별소비세·주세 등)만 별도 파일로 받는다. 색인기가
records*.jsonl 을 모두 읽으므로, 끝나면 `python -m ingest.index` 만 다시 돌리면 됨.

실행:  python -m ingest.fetch_laws
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import RAW_DIR
from ingest import lawgo_client as api
from ingest import chunk

# 기존 records.jsonl 에 이미 들어있는 법령은 제외(중복 색인 방지)
EXISTING = {
    "소득세법", "소득세법 시행령", "소득세법 시행규칙", "국세기본법",
    "법인세법", "법인세법 시행령", "법인세법 시행규칙",
    "부가가치세법", "부가가치세법 시행령", "부가가치세법 시행규칙",
    "상속세 및 증여세법", "상속세 및 증여세법 시행령", "상속세 및 증여세법 시행규칙",
    "조세특례제한법", "조세특례제한법 시행령", "조세특례제한법 시행규칙",
}


def main():
    from ingest.fetch import SEED_LAWS
    new_laws = [n for n in SEED_LAWS if n not in EXISTING]
    print(f"추가 법령 {len(new_laws)}건 수집: {new_laws}", flush=True)
    recs = []
    for name in new_laws:
        hits = api.search("law", name, display=3)
        hit = next((h for h in hits if h.get("법령명한글") == name),
                   hits[0] if hits else None)
        if not hit:
            print(f"  [법령] '{name}' 검색 결과 없음", flush=True)
            continue
        detail = api.get_detail("law", doc_id=hit.get("법령ID"))
        arts = chunk.law_to_records(detail)
        bylaws = chunk.law_bylaws_to_records(detail)
        print(f"  [법령] {name}: 조문 {len(arts)} + 부칙 {len(bylaws)}", flush=True)
        recs += arts + bylaws
        time.sleep(0.4)
    out = RAW_DIR / "records_laws.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n총 {len(recs)}개 레코드 저장 → {out}", flush=True)


if __name__ == "__main__":
    main()
