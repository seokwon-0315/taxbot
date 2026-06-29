"""문서 간 인용관계(cross-reference) 확장.

검색된 근거가 다른 법령을 인용하면 그 조문을 함께 끌어와 LLM에 제공한다.
- 집행기준: 항목번호 'A-B-C' = 법 제A조 + 시행령 제B조(B≠0). 세목으로 본법 결정.
- 조세심판례: meta['관련법령']의 「법명」 제N조 (구조화돼 있어 고정밀).
- 판례·질의회신·해석례·행정규칙: 본문의 「법명」 제N조 인용 추출.
- 법령·부칙: 본문에 '시행령 제N조' 등 명시 인용이 있으면 연결.
"""
import re

from rag.retriever import find_article, _law_names

# 세목 → 본법(집행기준 번호 해석용). 양도·종합소득세는 소득세법.
_SEMOK_LAW = {
    "양도소득세": "소득세법", "종합소득세": "소득세법", "원천세": "소득세법",
    "법인세": "법인세법", "법인": "법인세법",
    "부가가치세": "부가가치세법",
    "상속증여세": "상속세 및 증여세법", "상속세": "상속세 및 증여세법",
    "증여세": "상속세 및 증여세법",
    "종합부동산세": "종합부동산세법", "조세특례": "조세특례제한법",
    "국세기본": "국세기본법", "국세징수": "국세징수법",
    "국제조세": "국제조세조정에 관한 법률", "소비세": "개별소비세법", "주세": "주세법",
}

# 「법명」 제N조[의M], 또는 법명 제N조[의M] (법명은 코퍼스에 실재하는 것만 매칭)
_CITE_RE = re.compile(r"「?\s*([가-힣\s·]+?법(?:\s*시행령|\s*시행규칙)?)\s*」?\s*제(\d+)조(?:의(\d+))?")


def _refs_from_text(text: str) -> list[tuple]:
    """본문에서 (법령명, 조, 가지) 인용 추출 — 코퍼스에 있는 법령명만."""
    known = _law_names()
    out = []
    for m in _CITE_RE.finditer(text or ""):
        raw = re.sub(r"\s+", " ", m.group(1)).strip()
        law = next((n for n in known if n == raw or raw.endswith(n) or n.endswith(raw)), None)
        if law:
            out.append((law, m.group(2), m.group(3)))
    return out


def related_refs(r: dict) -> list[tuple]:
    """레코드가 인용·연관하는 (법령명, 조, 가지) 목록(중복 제거)."""
    dt = r.get("doc_type")
    m = r.get("meta", {}) or {}
    refs: list[tuple] = []

    if dt == "집행기준":
        base = _SEMOK_LAW.get(m.get("세목", ""))
        parts = str(m.get("항목번호", "")).split("-")
        if base and len(parts) == 3:
            law_no, dec_no, _ = parts
            if law_no.isdigit():
                refs.append((base, law_no, None))
            if dec_no.isdigit() and dec_no != "0":
                refs.append((f"{base} 시행령", dec_no, None))
    elif dt == "조세심판례":
        refs += _refs_from_text(m.get("관련법령", ""))
    elif dt in ("판례", "질의회신", "해석례", "행정규칙"):
        refs += _refs_from_text(r.get("text", ""))
    elif dt in ("법령", "부칙"):
        refs += _refs_from_text(r.get("text", ""))

    seen, uniq = set(), []
    for t in refs:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


def expand_related(ctxs: list[dict], max_related: int = 5) -> list[dict]:
    """검색결과가 인용하는 조문을 찾아 뒤에 덧붙인다(중복·자기참조 제외, 상한 적용).

    반환: 원본 ctxs + 신규 관련 조문(각 dict에 related_to=인용한 근거의 1-based 번호).
    """
    have = {c["id"] for c in ctxs}
    added: list[dict] = []
    for i, c in enumerate(ctxs, 1):
        if len(added) >= max_related:
            break
        for (law, art, sub) in related_refs(c):
            doc = find_article(law, art, sub)
            if not doc or doc["id"] in have:
                continue
            have.add(doc["id"])
            added.append({**doc, "related_to": i})
            if len(added) >= max_related:
                break
    return ctxs + added
