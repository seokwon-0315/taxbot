"""예규·판례 대량(최신순) 수집 → data/raw/records_bulk.jsonl

- 국세청 해석(질의회신·사전답변 등): NTS action.do 최신순 페이지네이션 + 본문
- 판례 / 조세심판례 / 헌재결정례: law.go.kr lawSearch.do (sort=ddes) + 본문

실행:  python -m ingest.bulk
records*.jsonl 을 색인기가 모두 읽으므로, 이어서 `python -m ingest.index` 만 돌리면 됨.
"""
import json
import time
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import RAW_DIR
from ingest import lawgo_client as api
from ingest import nts_client as nts
from ingest import chunk

# ── 유형별 목표 건수(최신순) — 주말 대량 수집용 상향 ─────────
NTS_LIMIT = 12000    # 국세청 해석(질의회신·사전답변·기준자문 등)
PREC_LIMIT = 1200    # 판례
TT_LIMIT = 2500      # 조세심판례
DETC_LIMIT = 600     # 헌재결정례

# law.go.kr 대량 수집용 폭넓은 질의(최신순 누적). 세목 전반을 덮도록.
BULK_QUERIES = ["소득", "법인", "부가가치", "상속", "증여", "양도",
                "원천징수", "가산세", "세액공제", "감면", "과세표준", "필요경비"]


def bulk_nts(limit: int = NTS_LIMIT) -> list[dict]:
    recs, seen, start, view = [], set(), 0, 100
    while len(seen) < limit:
        d = nts._action("ASIPDI002PR01", {
            "collectionName": "question,question_gr",
            "dcmClCdCtl": ["001_01", "001_02", "001_03", "001_04", "002_01"],
            "schDtBase": "FRS_RGT_DTM", "sortField": "DCM_RGT_DTM/DESC",
            "startCount": start, "viewCount": view, "nowCnt": start})
        body = (d.get("data", {}).get("ASIPDI002PR01", {}) or {}).get("body", [])
        if not body:
            break
        for it in body:
            if len(seen) >= limit:
                break
            dcm = it.get("dcm") or {}
            did = dcm.get("DOC_ID")
            if not did or did in seen:
                continue
            seen.add(did)
            b = nts.get_inquiry_body(did)
            recs += chunk.nts_doc_to_records(did, dcm.get("NTST_TLAW_CL_NM", ""), b)
            time.sleep(0.1)
        start += view
        print(f"  [국세청해석] {len(seen)}건 수집 → 청크 {len(recs)}", flush=True)
    return recs


# 판례는 세무 특화 키워드라야 본문이 잘 나옴(broad 질의는 본문 없는 최신분 다수)
PREC_QUERIES = ["원천징수", "양도소득세", "종합소득세", "법인세", "부가가치세",
                "상속세", "증여세", "필요경비", "가산세", "비과세", "세액공제",
                "경정청구", "양도가액", "취득가액", "과세표준"]


def _bulk_law(target: str, key: str, seq_field: str, limit: int, build,
              sort: str | None = "ddes", queries: list[str] = None) -> list[dict]:
    """성공(본문 확보) 건수 기준으로 limit까지. 본문 없는 최신분이 목표치를 깎지 않게."""
    recs, seen, got, attempts = [], set(), 0, 0
    max_attempts = limit * 4          # 본문조회 실패 누적 상한(무한루프 방지)
    for q in (queries or BULK_QUERIES):
        page, q_attempts = 1, 0
        while got < limit and attempts < max_attempts and q_attempts < 200:
            params = {"target": target, "query": q, "display": 100, "page": page}
            if sort:
                params["sort"] = sort
            data = api._get("lawSearch.do", params)
            root = next(iter(data.values()), {}) if isinstance(data, dict) else {}
            items = root.get(key)
            items = items if isinstance(items, list) else [items] if items else []
            if not items:
                break
            for it in items:
                if got >= limit or attempts >= max_attempts:
                    break
                seq = it.get(seq_field)
                if not seq or seq in seen:
                    continue
                seen.add(seq)
                attempts += 1
                q_attempts += 1
                r = build(api.get_detail(target, doc_id=seq), seq, it)
                if r:
                    recs += r
                    got += 1
                time.sleep(0.1)
            page += 1
            if len(items) < 100:
                break
        print(f"  [{target}] 본문확보 {got}/{limit} (시도 {attempts}) → 청크 {len(recs)}", flush=True)
        if got >= limit or attempts >= max_attempts:
            break
    return recs


def bulk_prec(limit: int = PREC_LIMIT) -> list[dict]:
    def build(detail, seq, it):
        root = next(iter(detail.values()), {}) if isinstance(detail, dict) else {}
        name = root.get("사건명", "") if isinstance(root, dict) else ""
        return chunk.prec_to_records(detail, seq, it.get("사건번호", ""), name or it.get("사건명", ""))
    # 판례는 최신분 본문이 law.go.kr에 없어 ddes 대신 기본정렬 + 세무 특화 키워드
    return _bulk_law("prec", "prec", "판례일련번호", limit, build, sort=None, queries=PREC_QUERIES)


def bulk_tt(limit: int = TT_LIMIT) -> list[dict]:
    def build(detail, seq, it):
        return chunk.tax_tribunal_to_records(detail, seq, it.get("청구번호", ""), it.get("사건명", ""))
    return _bulk_law("ttSpecialDecc", "decc", "특별행정심판재결례일련번호", limit, build)


def bulk_detc(limit: int = DETC_LIMIT) -> list[dict]:
    def build(detail, seq, it):
        return chunk.detc_to_records(detail, seq, it)
    return _bulk_law("detc", "Detc", "헌재결정례일련번호", limit, build)


# 실무 빈출·평가 쟁점 타깃 키워드(국세청 해석 예규 보강용)
KW_QUERIES = [
    "비상장주식 평가", "순손익액", "순자산가치", "출자전환", "전환사채", "신주인수권",
    "출자전환 순손익액", "비상장주식 출자전환", "채무 출자전환 평가", "유상증자 순손익액",
    "유상증자 평가", "의제배당", "부당행위계산부인", "특수관계인 거래", "저가양수 고가양도",
    "명의신탁 증여의제", "일감몰아주기", "일감떼어주기", "이익소각", "초과배당",
    "가업상속공제", "가업승계 증여세과세특례", "영업권 평가", "감자", "증자",
    "이월결손금", "접대비", "기업업무추진비", "대손금", "지급이자 손금불산입",
    "인정상여", "퇴직소득", "원천징수", "지급명세서", "양도소득세 이월과세",
    "1세대1주택 비과세", "조정대상지역", "취득세 중과", "간주취득",
    # 소득·법인 전반
    "근로소득", "사업소득", "기타소득", "금융소득 종합과세", "비과세 근로소득",
    "연구인력개발비 세액공제", "통합투자세액공제", "중소기업 특별세액감면",
    "결손금 소급공제", "감가상각", "업무무관 가지급금", "부당행위계산 시가",
    "법인 청산소득", "합병 분할 과세특례", "주식의 포괄적 교환", "현물출자",
    # 부가가치세
    "부가가치세 면세", "영세율", "매입세액 불공제", "세금계산서", "대손세액공제",
    "간주공급", "공통매입세액 안분", "수정세금계산서",
    # 상속·증여
    "상속공제", "배우자 상속공제", "금융재산 상속공제", "증여재산공제",
    "저가양도 증여", "특수관계인 증여", "재산 평가", "보충적 평가방법",
    "신탁 증여", "보험금 상속", "사인증여",
    # 양도
    "1세대 1주택 거주요건", "다주택자 중과", "장기보유특별공제", "양도가액 취득가액",
    "비사업용토지", "대토보상", "교환 양도", "부담부증여",
    # 절차·국기
    "경정청구", "수정신고", "기한후신고", "가산세 감면", "수정신고 가산세",
    "제2차 납세의무", "물납", "연부연납", "납세담보",
]


def bulk_nts_keywords(keywords=None, per_kw: int = 30) -> list[dict]:
    """국세청 해석(ntsCgmExpc)을 키워드별로 수집(본문 포함). 평가·실무 쟁점 보강."""
    keywords = keywords or KW_QUERIES
    recs, seen = [], set()
    for kw in keywords:
        data = api._get("lawSearch.do", {"target": "ntsCgmExpc", "query": kw, "display": per_kw})
        items = next(iter(data.values()), {}).get("cgmExpc")
        items = items if isinstance(items, list) else [items] if items else []
        for it in items:
            did = nts.dcmid_from_link(it.get("법령해석상세링크", ""))
            if not did or did in seen:
                continue
            seen.add(did)
            recs += chunk.nts_doc_to_records(did, "", nts.get_inquiry_body(did))
            time.sleep(0.1)
        print(f"  [예규:{kw}] 누적 {len(seen)}건 → 청크 {len(recs)}", flush=True)
    return recs


def main_keywords():
    recs = bulk_nts_keywords()
    out = RAW_DIR / "records_kw.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n총 {len(recs)}개 예규 레코드 저장 → {out}", flush=True)


def _save(records, out):
    with out.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    out = RAW_DIR / "records_bulk.jsonl"
    records = []
    # 각 단계가 끝날 때마다 저장(장시간 실행 중 크래시에도 진행분 보존)
    for name, fn in (("국세청 해석", bulk_nts), ("판례", bulk_prec),
                     ("조세심판례", bulk_tt), ("헌재결정례", bulk_detc)):
        print(f"{name} 대량 수집...", flush=True)
        try:
            records += fn()
        except Exception as e:  # noqa: BLE001
            print(f"  [{name}] 중단: {str(e)[:120]} — 진행분 저장 후 계속", flush=True)
        _save(records, out)
        print(f"  누적 저장 {len(records)}건 → {out}", flush=True)
    print(f"\n총 {len(records)}개 레코드 저장 완료 → {out}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "kw":
        main_keywords()       # 키워드 타깃 예규 보강만
    else:
        main()
