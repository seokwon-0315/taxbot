"""하이브리드 검색: BM25(키워드) + 벡터(의미) → RRF 융합.

요구사항 #4 — 키워드 기반과 의미 기반 탐색을 모두 지원.
"""
import json
import re
from functools import lru_cache

import numpy as np

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import RAW_DIR, VEC_PATH, TOP_K, CANDIDATE_K, RRF_K, MAX_CHUNKS_PER_DOC
from rag.embedder import get_embedder

_TOKEN = re.compile(r"[가-힣]+|[A-Za-z]+|\d+")


def _tokenize(text: str) -> list[str]:
    """단어 토큰 + 한글 문자 바이그램(부분일치 보강)."""
    toks = []
    for w in _TOKEN.findall(text):
        toks.append(w)
        if re.fullmatch(r"[가-힣]+", w) and len(w) > 2:
            toks += [w[i:i + 2] for i in range(len(w) - 1)]
    return toks


@lru_cache(maxsize=1)
def _load():
    from rank_bm25 import BM25Okapi

    records, seen = [], set()
    for path in sorted(RAW_DIR.glob("records*.jsonl")):
        for l in path.open(encoding="utf-8"):
            r = json.loads(l)
            if r["id"] in seen:          # 파일 간 id 중복 제거
                continue
            seen.add(r["id"])
            records.append(r)
    by_id = {r["id"]: r for r in records}
    bm25 = BM25Okapi([_tokenize(r["text"]) for r in records])
    ids = [r["id"] for r in records]

    store = np.load(VEC_PATH, allow_pickle=True)
    emb = store["embeddings"]          # 정규화된 (N, dim)
    vec_ids = list(store["ids"])
    return records, by_id, bm25, ids, emb, vec_ids


def parent_key(r: dict) -> str:
    """청크가 속한 '원문 문서'의 키. 같은 키 = 같은 사건/문서."""
    dt = r.get("doc_type")
    m = r.get("meta", {})
    if dt in ("법령", "집행기준"):          # 조문·집행기준 항목은 그 자체가 완결 단위
        return r["id"]
    if dt == "부칙":
        lid, no = m.get("법령ID"), m.get("공포번호")
        return f"buchik-{lid}-{no}" if lid and no else r["id"]
    seq = m.get("일련번호")                  # 판례·심판례·질의회신·해석례·행정규칙
    return f"{dt}-{seq}" if seq else r["id"]


@lru_cache(maxsize=1)
def _parent_index() -> dict:
    """parent_key → 해당 문서의 모든 청크(코퍼스 등장 순서 = 논리 순서)."""
    records = _load()[0]
    idx: dict[str, list] = {}
    for r in records:
        idx.setdefault(parent_key(r), []).append(r)
    return idx


def merge_siblings(ctxs: list[dict], max_chars: int = 6000) -> list[dict]:
    """검색된 청크를 같은 문서의 형제 청크와 병합해 '문서 단위' 근거로 만든다.

    한 사건이 여러 청크(요지/주문/이유…)로 쪼개져 있어도 전체 맥락을 LLM에 전달.
    """
    pidx = _parent_index()
    seen, out = set(), []
    for c in ctxs:
        pk = parent_key(c)
        if pk in seen:
            continue
        seen.add(pk)
        sibs = pidx.get(pk, [c])
        if len(sibs) <= 1:
            out.append(c)
            continue
        merged = "\n".join(s["text"] for s in sibs)[:max_chars]
        out.append({**sibs[0], "id": pk, "text": merged,
                    "score": c.get("score")})
    return out


def _rrf(rank_lists: list[list[str]]) -> dict[str, float]:
    """Reciprocal Rank Fusion: 여러 순위 목록을 하나의 점수로 결합."""
    scores: dict[str, float] = {}
    for ranks in rank_lists:
        for pos, doc_id in enumerate(ranks):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (RRF_K + pos + 1)
    return scores


def search(query: str, top_k: int = TOP_K) -> list[dict]:
    records, by_id, bm25, ids, emb, vec_ids = _load()

    # 1) 키워드(BM25)
    bm_scores = bm25.get_scores(_tokenize(query))
    bm_top = [ids[i] for i in sorted(range(len(ids)),
              key=lambda i: bm_scores[i], reverse=True)[:CANDIDATE_K]]

    # 2) 의미(벡터) — 정규화 임베딩이므로 내적 = 코사인 유사도
    qvec = np.asarray(get_embedder().encode([query], kind="query")[0], dtype=np.float32)
    sims = emb @ qvec
    top_idx = np.argsort(sims)[::-1][:CANDIDATE_K]
    vec_top = [vec_ids[i] for i in top_idx]

    # 3) RRF 융합
    fused = _rrf([bm_top, vec_top])
    ranked = sorted(fused, key=lambda d: fused[d], reverse=True)

    # 4) 문서당 청크 수 제한(다양성 확보): 한 사건/조문이 상위를 독점하지 않도록
    out, per_doc = [], {}
    for doc_id in ranked:
        r = by_id.get(doc_id)
        if not r:
            continue
        key = (r["doc_type"], r["title"], r["ref"])
        if per_doc.get(key, 0) >= MAX_CHUNKS_PER_DOC:
            continue
        per_doc[key] = per_doc.get(key, 0) + 1
        out.append({**r, "score": round(fused[doc_id], 4)})
        if len(out) >= top_k:
            break
    return out


@lru_cache(maxsize=1)
def _law_names() -> list[str]:
    """코퍼스에 존재하는 법령명 목록(긴 이름 우선 → '소득세법 시행령'이 '소득세법'보다 먼저 매칭)."""
    records = _load()[0]
    names = {r["title"] for r in records
             if r.get("doc_type") == "법령" and r.get("title")}
    return sorted(names, key=len, reverse=True)


_ART_RE = re.compile(r"제?\s*(\d+)\s*조(?:\s*의\s*(\d+))?")


@lru_cache(maxsize=1)
def _article_index() -> dict:
    """(법령명, '제N조'|'제N조의M') → 레코드. 정확 조문 조회용."""
    records = _load()[0]
    idx: dict = {}
    for r in records:
        if r.get("doc_type") != "법령":
            continue
        ref = r.get("ref") or ""
        m = re.match(r"^제(\d+)조(?:의(\d+))?", ref)
        if not m:
            continue
        key = (r["title"], f"제{m.group(1)}조" + (f"의{m.group(2)}" if m.group(2) else ""))
        idx.setdefault(key, r)        # 동일 키 첫 레코드(보통 유일)
    return idx


def find_article(law: str, art: str, sub: str | None = None) -> dict | None:
    """(법령명, 조번호[, 가지번호]) → 조문 레코드. 없으면 None."""
    ref_key = f"제{art}조" + (f"의{sub}" if sub else "")
    r = _article_index().get((law, ref_key))
    return {**r, "score": 1.0} if r else None


def exact_article_lookup(query: str) -> list[dict]:
    """질의에 '<법령명> 제N조[의M]' 형태의 정확한 인용이 있으면 그 조문을 직접 조회.

    하이브리드 검색은 법령명+조번호 조합을 잘 못 집어내므로(같은 조번호의 다른 법령,
    본법 vs 시행령 혼동), 명시적 인용은 결정적으로 매칭해 누락을 막는다.
    """
    m = _ART_RE.search(query)
    if not m:
        return []
    law = next((n for n in _law_names() if n in query), None)
    if not law:
        return []
    r = find_article(law, m.group(1), m.group(2))
    return [r] if r else []


if __name__ == "__main__":  # 간단한 수동 테스트
    import sys as _s
    q = _s.argv[1] if len(_s.argv) > 1 else "근로소득 원천징수 세율"
    for r in search(q):
        print(f"[{r['score']}] {r['doc_type']} | {r['title']} {r['ref']}")
