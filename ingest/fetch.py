"""수집 오케스트레이션: 검색 → 본문조회 → 정규화 → data/raw/records.jsonl 저장.

실행:  python -m ingest.fetch
"""
import json
import time
from urllib.parse import urlparse, parse_qs

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import RAW_DIR
from ingest import lawgo_client as api
from ingest import nts_client as nts
from ingest import chunk

# ── 수집 대상 (프로토타입 시드: 원천세 중심) ─────────────────
SEED_LAWS = [
    "소득세법", "소득세법 시행령", "소득세법 시행규칙",
    "국세기본법",
    "법인세법", "법인세법 시행령", "법인세법 시행규칙",
    "부가가치세법", "부가가치세법 시행령", "부가가치세법 시행규칙",
    "상속세 및 증여세법", "상속세 및 증여세법 시행령", "상속세 및 증여세법 시행규칙",
    "조세특례제한법", "조세특례제한법 시행령", "조세특례제한법 시행규칙",
    "국세징수법", "국세징수법 시행령", "국세징수법 시행규칙",
    "종합부동산세법", "종합부동산세법 시행령", "종합부동산세법 시행규칙",
    "국제조세조정에 관한 법률", "국제조세조정에 관한 법률 시행령",
    "개별소비세법", "개별소비세법 시행령", "개별소비세법 시행규칙",
    "주세법", "주세법 시행령", "주세법 시행규칙",
]
SEED_KEYWORDS = [
    # 원천세
    "원천징수", "원천징수의무자", "근로소득 원천징수", "사업소득 원천징수",
    "기타소득 원천징수", "비거주자 원천징수", "지급명세서", "연말정산",
    # 양도소득세
    "양도소득세", "양도가액", "취득가액", "필요경비", "1세대 1주택 비과세",
    "양도소득세 부담",
    # 종합소득·공통
    "종합소득세", "가산세",
]
PREC_PER_KW = 5      # 키워드당 판례 수
EXPC_PER_KW = 5      # 키워드당 해석례 수
ADMRUL_PER_KW = 5    # 키워드당 행정규칙(예규·고시·지침) 수
TT_PER_KW = 5        # 키워드당 조세심판원 결정례 수
NTS_PER_KW = 8       # 키워드당 국세청 질의회신 수(목록만이라 넉넉히)


def _id_from_link(link: str) -> str | None:
    try:
        q = parse_qs(urlparse(link).query)
        return (q.get("ID") or q.get("MST") or [None])[0]
    except Exception:  # noqa: BLE001
        return None


def fetch_laws() -> list[dict]:
    recs = []
    for name in SEED_LAWS:
        hits = api.search("law", name, display=3)
        # 법령명이 정확히 일치하는 첫 결과
        hit = next((h for h in hits if h.get("법령명한글") == name), hits[0] if hits else None)
        if not hit:
            print(f"  [법령] '{name}' 검색 결과 없음")
            continue
        law_id = hit.get("법령ID")
        detail = api.get_detail("law", doc_id=law_id)
        arts = chunk.law_to_records(detail)
        bylaws = chunk.law_bylaws_to_records(detail)
        print(f"  [법령] {name}: 조문 {len(arts)}건, 부칙 {len(bylaws)}청크")
        recs += arts + bylaws
        time.sleep(0.4)
    return recs


def fetch_admrul() -> list[dict]:
    """행정규칙(예규·고시·지침) 수집."""
    recs, seen = [], set()
    for kw in SEED_KEYWORDS:
        for h in api.search("admrul", kw, display=ADMRUL_PER_KW):
            seq = h.get("행정규칙일련번호") or _id_from_link(h.get("행정규칙상세링크", ""))
            if not seq or seq in seen:
                continue
            seen.add(seq)
            detail = api.get_detail("admrul", doc_id=seq)
            recs += chunk.admrul_to_records(detail, seq)
            time.sleep(0.3)
    print(f"  [행정규칙] {len(seen)}건 → 청크 {len(recs)}개")
    return recs


def fetch_cases() -> list[dict]:
    recs, seen = [], set()
    for kw in SEED_KEYWORDS:
        for h in api.search("prec", kw, display=PREC_PER_KW):
            seq = h.get("판례일련번호")
            if not seq or seq in seen:
                continue
            seen.add(seq)
            detail = api.get_detail("prec", doc_id=seq)
            root = next(iter(detail.values()), {})
            case_name = root.get("사건명", "") if isinstance(root, dict) else ""
            recs += chunk.prec_to_records(detail, seq, h.get("사건번호", ""),
                                          case_name or h.get("사건명", ""))
            time.sleep(0.3)
    print(f"  [판례] {len(seen)}건 → 청크 {len(recs)}개")
    return recs


def fetch_interpretations() -> list[dict]:
    recs, seen = [], set()
    for kw in SEED_KEYWORDS:
        for h in api.search("expc", kw, display=EXPC_PER_KW):
            seq = _id_from_link(h.get("법령해석례상세링크", ""))
            if not seq or seq in seen:
                continue
            seen.add(seq)
            detail = api.get_detail("expc", doc_id=seq)
            recs += chunk.expc_to_records(detail, seq, h.get("안건명", ""))
            time.sleep(0.3)
    print(f"  [해석례] {len(seen)}건 → 청크 {len(recs)}개")
    return recs


def fetch_tax_tribunal() -> list[dict]:
    """조세심판원 결정례(전문) 수집 — target=ttSpecialDecc."""
    recs, seen = [], set()
    for kw in SEED_KEYWORDS:
        data = api._get("lawSearch.do", {"target": "ttSpecialDecc", "query": kw,
                                         "display": TT_PER_KW})
        items = next(iter(data.values()), {}).get("decc", []) if isinstance(data, dict) else []
        items = items if isinstance(items, list) else [items]
        for h in items:
            seq = h.get("특별행정심판재결례일련번호")
            if not seq or seq in seen:
                continue
            seen.add(seq)
            detail = api.get_detail("ttSpecialDecc", doc_id=seq)
            recs += chunk.tax_tribunal_to_records(detail, seq, h.get("청구번호", ""),
                                                  h.get("사건명", ""))
            time.sleep(0.3)
    print(f"  [조세심판례] {len(seen)}건 → 청크 {len(recs)}개")
    return recs


def fetch_nts_inquiries() -> list[dict]:
    """국세청 질의회신 수집 — 목록(law.go.kr ntsCgmExpc) + 본문(NTS action.do)."""
    recs, seen = [], set()
    for kw in SEED_KEYWORDS:
        data = api._get("lawSearch.do", {"target": "ntsCgmExpc", "query": kw,
                                         "display": NTS_PER_KW})
        items = next(iter(data.values()), {}).get("cgmExpc", []) if isinstance(data, dict) else []
        items = items if isinstance(items, list) else [items]
        for h in items:
            seq = h.get("법령해석일련번호")
            if not seq or seq in seen:
                continue
            seen.add(seq)
            dcm_id = nts.dcmid_from_link(h.get("법령해석상세링크", ""))
            body = nts.get_inquiry_body(dcm_id) if dcm_id else None
            recs += chunk.nts_inquiry_to_records(h, body)
            time.sleep(0.2)
    print(f"  [질의회신] {len(seen)}건 → 청크 {len(recs)}개")
    return recs


def main():
    print("법령 수집 중...")
    records = fetch_laws()
    print("판례 수집 중...")
    records += fetch_cases()
    print("해석례 수집 중...")
    records += fetch_interpretations()
    print("행정규칙(예규·고시·지침) 수집 중...")
    records += fetch_admrul()
    print("조세심판원 결정례 수집 중...")
    records += fetch_tax_tribunal()
    print("국세청 질의회신 수집 중...")
    records += fetch_nts_inquiries()

    out = RAW_DIR / "records.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n총 {len(records)}개 레코드 저장 → {out}")


if __name__ == "__main__":
    main()
