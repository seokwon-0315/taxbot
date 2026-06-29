"""세법 집행기준 PDF → 항목별 레코드.

집행기준 본문은 NTS에서 PDF(elevisor DRM)로만 제공되어 일반 요청으로 받기 어렵다.
따라서 PDF를 data/jhg_pdf/ 에 모아두고(브라우저로 1회 저장, README 참조) 여기서 파싱한다.

파일명 규칙:  jhg_<세목>_<연도>.pdf   예) jhg_양도소득세_2024.pdf

실행:  python -m ingest.jhg_pdf
"""
import re

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DATA_DIR, RAW_DIR
import json

PDF_DIR = DATA_DIR / "jhg_pdf"

# 세목명 → NTS 집행기준 상세 ntstBscId (원문 링크용). 필요시 추가.
NTST_BSC_ID = {
    "양도소득세": "200000000000001565",
    "종합소득세": "100000000000001565",
}

_MARKER = re.compile(r"집행기준\s*(\d{1,3}-\d{1,3}(?:의\d+)?-\d{1,3})")
_TOC_TITLE = re.compile(r"(\d{1,3}-\d{1,3}(?:의\d+)?-\d{1,3})\s*【([^】]+)】")


def _read_pdf(path: Path) -> str:
    import pypdf
    r = pypdf.PdfReader(str(path))
    return "\n".join((p.extract_text() or "") for p in r.pages)


def _clean(s: str) -> str:
    s = re.sub(r"(?:[·∙･]\s*){2,}", " ", s)   # 목차 점선(공백 포함) 제거
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def parse_pdf(path: Path) -> list[dict]:
    parts = path.stem.split("_")            # jhg_양도소득세_2024
    semok = parts[1] if len(parts) > 1 else path.stem
    year = parts[2] if len(parts) > 2 else ""
    bsc = NTST_BSC_ID.get(semok)
    url = (f"https://taxlaw.nts.go.kr/st/USESTE001M.do?ntstBscId={bsc}"
           if bsc else "https://taxlaw.nts.go.kr/st/USESTE002M.do")

    raw = _read_pdf(path)
    title_map = {n: t.strip() for n, t in _TOC_TITLE.findall(raw)}

    # 마커 기준으로 분할 → 번호별 가장 긴(=본문) 세그먼트 선택
    matches = list(_MARKER.finditer(raw))
    segs: dict[str, str] = {}
    for i, m in enumerate(matches):
        no = m.group(1)
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        body = _clean(raw[m.end():end])
        # 본문 앞쪽 제목 텍스트 제거(있으면)
        t = title_map.get(no)
        if t and body.startswith(t):
            body = body[len(t):].strip()
        if len(body) > len(segs.get(no, "")):
            segs[no] = body

    records = []
    for no, body in segs.items():
        if len(body) < 40:                  # 목차 잔여물 제외
            continue
        title = title_map.get(no, "")
        ref = f"{semok} 집행기준 {no}" + (f" {title}" if title else "")
        records.append({
            "id": f"jhg-{semok}-{no}",
            "doc_type": "집행기준",
            "title": f"{semok} 집행기준",
            "ref": f"{no}" + (f"【{title}】" if title else ""),
            "text": f"[{ref}]\n{body[:1800]}",
            "source_url": url,
            "meta": {"세목": semok, "연도": year, "항목번호": no, "제목": title},
        })
    return records


def collect() -> list[dict]:
    pdfs = sorted(PDF_DIR.glob("*.pdf"))
    recs = []
    for p in pdfs:
        r = parse_pdf(p)
        print(f"  [집행기준] {p.name}: {len(r)}개 항목")
        recs += r
    return recs


if __name__ == "__main__":
    recs = collect()
    out = RAW_DIR / "records_jhg.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"총 {len(recs)}개 집행기준 레코드 저장 → {out}")
