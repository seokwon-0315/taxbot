"""API 본문 JSON → 검색·인용 단위 레코드로 정규화.

레코드 스키마:
{
  "id":        고유 ID,
  "doc_type":  "법령" | "판례" | "해석례",
  "title":     법령명 또는 사건명,
  "ref":       조문 라벨 또는 사건번호,
  "text":      임베딩·BM25 대상 본문,
  "source_url": 원문 확인 링크,
  "meta":      부가정보(날짜/법원 등),
}
"""
import re
import html
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import LAWGO_OC as _OC


def _clean(s) -> str:
    """HTML 태그/엔티티 제거 (판례·해석례 본문용)."""
    s = str(s or "")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def _as_list(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def _flatten(x) -> list[str]:
    """중첩 리스트/문자열을 문자열 리스트로 평탄화 (부칙·행정규칙 본문용)."""
    if x is None:
        return []
    if isinstance(x, str):
        return [x]
    if isinstance(x, list):
        out = []
        for e in x:
            out += _flatten(e)
        return out
    return [str(x)]


def _collect_text(unit: dict) -> str:
    """조문단위에서 조문내용 + 항/호 본문을 모두 모아 한 문자열로."""
    parts = [str(unit.get("조문내용", "")).strip()]
    for hang in _as_list(unit.get("항")):
        if not isinstance(hang, dict):
            continue
        parts.append(str(hang.get("항내용", "")).strip())
        for ho in _as_list(hang.get("호")):
            if isinstance(ho, dict):
                parts.append(str(ho.get("호내용", "")).strip())
    return "\n".join(p for p in parts if p)


def law_to_records(law_json: dict) -> list[dict]:
    """법령 본문 JSON을 조문 단위 레코드 리스트로."""
    law = law_json.get("법령", {})
    info = law.get("기본정보", {})
    name = info.get("법령명_한글", "").strip()
    law_id = info.get("법령ID", "")
    eff = info.get("시행일자", "")
    units = _as_list(law.get("조문", {}).get("조문단위"))

    records = []
    for u in units:
        if u.get("조문여부") != "조문":   # 장/절/관 제목(전문) 제외
            continue
        num = str(u.get("조문번호", "")).strip()
        branch = str(u.get("조문가지번호", "") or "").strip()
        label = f"제{num}조" + (f"의{branch}" if branch else "")
        title = (u.get("조문제목") or "").strip()
        ref = f"{label}({title})" if title else label
        text = _collect_text(u)
        if not text:
            continue
        # 사람이 읽기 좋은 원문 링크 (한글 경로 지원)
        url = f"https://www.law.go.kr/법령/{quote(name)}/{quote(label)}"
        records.append({
            "id": f"law-{law_id}-{num}-{branch or '0'}",
            "doc_type": "법령",
            "title": name,
            "ref": ref,
            "text": f"[{name} {ref}]\n{text}",
            "source_url": url,
            "meta": {"시행일자": eff, "법령ID": law_id},
        })
    return records


def law_bylaws_to_records(law_json: dict) -> list[dict]:
    """법령 본문 JSON의 부칙단위를 레코드로."""
    law = law_json.get("법령", {})
    info = law.get("기본정보", {})
    name = info.get("법령명_한글", "").strip()
    law_id = info.get("법령ID", "")
    units = _as_list(law.get("부칙", {}).get("부칙단위"))
    url = f"https://www.law.go.kr/법령/{quote(name)}"

    records = []
    for u in units:
        no = str(u.get("부칙공포번호", "")).strip()
        date = str(u.get("부칙공포일자", "")).strip()
        text = "\n".join(_flatten(u.get("부칙내용"))).strip()
        if not text:
            continue
        ref = f"부칙 <제{no}호, {date}>"
        for i, w in enumerate(_window(text, size=1400)):
            records.append({
                "id": f"buchik-{law_id}-{no}-{i}",
                "doc_type": "부칙",
                "title": name,
                "ref": ref,
                "text": f"[{name} {ref}]\n{w}",
                "source_url": url,
                "meta": {"공포번호": no, "공포일자": date, "법령ID": law_id},
            })
    return records


def admrul_to_records(detail: dict, seq: str) -> list[dict]:
    """행정규칙(예규·고시·지침) 본문 JSON을 레코드로."""
    r = next(iter(detail.values()), {}) if isinstance(detail, dict) else {}
    if not isinstance(r, dict):
        return []
    info = r.get("행정규칙기본정보", {})
    name = info.get("행정규칙명", "").strip()
    kind = info.get("행정규칙종류", "").strip()        # 행정예규/고시/지침 등
    dept = info.get("소관부처명", "")
    date = info.get("시행일자", "")
    body = _clean("\n".join(_flatten(r.get("조문내용"))))
    if not body:
        return []
    url = f"https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq={seq}"
    base = {"doc_type": "행정규칙", "title": name, "ref": kind,
            "source_url": url,
            "meta": {"종류": kind, "소관부처": dept, "시행일자": date, "일련번호": seq}}
    return [{**base, "id": f"admrul-{seq}-{i}", "text": f"[{name} ({kind})]\n{w}"}
            for i, w in enumerate(_window(body, size=1400))]


def tax_tribunal_to_records(detail: dict, seq: str, case_no: str, case_name: str) -> list[dict]:
    """조세심판원 결정례(target=ttSpecialDecc) 본문을 레코드로."""
    r = next(iter(detail.values()), {}) if isinstance(detail, dict) else {}
    if not isinstance(r, dict):
        return []
    organ = r.get("재결청", "조세심판원")
    date = r.get("의결일자", "")
    tax = r.get("세목", "")
    laws = _clean(r.get("관련법령", ""))
    title = case_name or r.get("사건명", "") or case_no
    url = f"https://www.law.go.kr/DRF/lawService.do?OC={_OC}&target=ttSpecialDecc&ID={seq}&type=HTML"
    base = {"doc_type": "조세심판례", "title": title, "ref": case_no,
            "source_url": url,
            "meta": {"재결청": organ, "의결일자": date, "세목": tax,
                     "관련법령": laws[:200], "일련번호": seq}}

    records = []
    head = f"[조세심판 {case_no} ({tax})]"
    for field in ("재결요지", "주문", "청구취지"):
        val = _clean(r.get(field, ""))
        if val:
            records.append({**base, "id": f"tt-{seq}-{field}",
                            "text": f"{head} {field}\n{val}"})
    for i, w in enumerate(_window(_clean(r.get("이유", "")), size=1400)):
        records.append({**base, "id": f"tt-{seq}-이유-{i}",
                        "text": f"{head} 이유\n{w}"})
    return records


def nts_inquiry_to_records(item: dict, body: dict | None = None) -> list[dict]:
    """국세청 질의회신(target=ntsCgmExpc) 레코드.

    body(NTS에서 조회한 {title,gist,content})가 있으면 요지·회신 본문까지 색인한다.
    """
    seq = str(item.get("법령해석일련번호", "")).strip()
    title = (item.get("안건명") or (body or {}).get("title") or "").strip()
    if not title:
        return []
    case_no = (item.get("안건번호") or "").strip()
    organ = item.get("해석기관명", "국세청")
    date = item.get("해석일자", "")
    link = (item.get("법령해석상세링크") or "").strip()
    if link.startswith("http"):
        url = link
    elif "taxlaw" in link or "ntstDcmId" in link:
        url = "https://taxlaw.nts.go.kr" + link
    else:
        url = "https://www.law.go.kr" + link if link.startswith("/") else link

    parts = [f"[국세청 질의회신 {case_no}] ({organ}, {date})", title]
    has_body = False
    if body:
        gist = _clean(body.get("gist"))
        content = _clean(body.get("content"))
        if gist:
            parts.append(f"[요지]\n{gist}")
            has_body = True
        if content:
            parts.append(f"[회신]\n{content}")
            has_body = True
    text = "\n".join(parts)

    recs = []
    for i, w in enumerate(_window(text, size=1600)):
        recs.append({
            "id": f"nts-{seq}" if i == 0 else f"nts-{seq}-{i}",
            "doc_type": "질의회신",
            "title": title,
            "ref": case_no or seq,
            "text": w,
            "source_url": url,
            "meta": {"해석기관": organ, "해석일자": date, "일련번호": seq,
                     "본문": "수집" if has_body else "NTS링크참조"},
        })
    return recs


def nts_doc_to_records(doc_id: str, semok: str, body: dict | None) -> list[dict]:
    """NTS 해석 통합목록(DOC_ID) + 본문 → 질의회신 레코드. (대량 수집용)"""
    if not body:
        return []
    title = (body.get("title") or "").strip()
    gist = _clean(body.get("gist"))
    content = _clean(body.get("content"))
    docno = (body.get("docno") or "").strip() or doc_id
    date = (body.get("date") or "")[:8]
    if not (title or gist or content):
        return []
    url = f"https://taxlaw.nts.go.kr/qt/USEQTA002P.do?ntstDcmId={doc_id}"
    parts = [f"[국세청 해석 {docno}] ({semok}, {date})", title]
    if gist:
        parts.append(f"[요지]\n{gist}")
    if content:
        parts.append(f"[회신]\n{content}")
    text = "\n".join(p for p in parts if p)
    recs = []
    for i, w in enumerate(_window(text, size=1600)):
        recs.append({
            "id": f"nts-{doc_id}" if i == 0 else f"nts-{doc_id}-{i}",
            "doc_type": "질의회신",
            "title": title or docno,
            "ref": docno,
            "text": w,
            "source_url": url,
            "meta": {"세목": semok, "등록일": date, "문서번호": docno,
                     "일련번호": doc_id, "본문": "수집"},
        })
    return recs


def detc_to_records(detail: dict, seq: str, item: dict) -> list[dict]:
    """헌재결정례(target=detc) 레코드. 본문 구조가 단순치 않아 알려진 필드를 폭넓게 수집."""
    root = next(iter(detail.values()), {}) if isinstance(detail, dict) else {}
    case_no = item.get("사건번호", "") or (root.get("사건번호", "") if isinstance(root, dict) else "")
    title = item.get("사건명", "") or (root.get("사건명", "") if isinstance(root, dict) else "") or case_no
    url = f"https://www.law.go.kr/DRF/lawService.do?OC={_OC}&target=detc&ID={seq}&type=HTML"
    base = {"doc_type": "헌재결정례", "title": title, "ref": case_no or seq,
            "source_url": url, "meta": {"일련번호": seq}}
    sections = []
    if isinstance(root, dict):
        for f in ("판시사항", "결정요지", "전문", "헌재결정례내용", "이유"):
            v = _clean(root.get(f, ""))
            if v:
                sections.append(f"[{f}]\n{v}")
    body = "\n\n".join(sections) or title
    return [{**base, "id": f"detc-{seq}-{i}", "text": f"[{title} {case_no}]\n{w}"}
            for i, w in enumerate(_window(body, size=1400))]


def _window(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    out, start = [], 0
    while start < len(text):
        out.append(text[start:start + size])
        start += size - overlap
    return out


def prec_to_records(prec_json: dict, seq: str, case_no: str, case_name: str) -> list[dict]:
    """판례 본문 JSON을 레코드로. 판시사항/판결요지/본문을 분리해 저장."""
    root = next(iter(prec_json.values()), {}) if isinstance(prec_json, dict) else {}
    if not isinstance(root, dict):
        return []
    court = root.get("법원명", "")
    date = root.get("선고일자", "")
    url = f"https://www.law.go.kr/LSW/precInfoP.do?precSeq={seq}"
    base = {"doc_type": "판례", "title": case_name or case_no, "ref": case_no,
            "source_url": url, "meta": {"법원": court, "선고일자": date, "일련번호": seq}}

    records = []
    for field, tag in (("판시사항", "판시사항"), ("판결요지", "판결요지")):
        val = _clean(root.get(field, ""))
        if val:
            records.append({**base, "id": f"prec-{seq}-{field}",
                            "text": f"[{case_no} {court} {tag}]\n{val}"})
    body = _clean(root.get("판례내용", ""))
    for i, w in enumerate(_window(body)):
        records.append({**base, "id": f"prec-{seq}-body-{i}",
                        "text": f"[{case_no} {court} 판례내용]\n{w}"})
    return records


def expc_to_records(expc_json: dict, seq: str, title: str) -> list[dict]:
    """법령해석례(예규성) 본문 JSON을 레코드로."""
    root = next(iter(expc_json.values()), {}) if isinstance(expc_json, dict) else {}
    if not isinstance(root, dict):
        return []
    org = root.get("회신기관명", "")
    date = root.get("회신일자", "") or root.get("해석일자", "")
    url = f"https://www.law.go.kr/LSW/expcInfoP.do?expcSeq={seq}"
    base = {"doc_type": "해석례", "title": title, "ref": root.get("안건번호", "") or title,
            "source_url": url, "meta": {"회신기관": org, "회신일자": date, "일련번호": seq}}

    # 질의요지 + 회답 + 이유를 합쳐 본문 구성
    sections = []
    for f in ("질의요지", "회답", "이유", "해석례내용"):
        v = _clean(root.get(f, ""))
        if v:
            sections.append(f"[{f}]\n{v}")
    body = "\n\n".join(sections) or title
    records = []
    for i, w in enumerate(_window(body, size=1400)):
        records.append({**base, "id": f"expc-{seq}-{i}",
                        "text": f"[{title}]\n{w}"})
    return records
