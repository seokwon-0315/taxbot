"""검색 품질 평가: gold.jsonl 기준 recall@k · MRR.

사용:
  python -m eval.run_eval          # 기본(하이브리드만)
  python -m eval.run_eval rerank   # 리랭커 적용 후 비교
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rag.retriever import search

GOLD = Path(__file__).resolve().parent / "gold.jsonl"


def first_hit_rank(results: list[dict], expect: list[str]) -> int:
    """기대 출처가 처음 등장하는 순위(1-base). 없으면 0."""
    for i, r in enumerate(results, 1):
        hay = (r.get("ref", "") + " " + r.get("title", ""))
        if any(e in hay for e in expect):
            return i
    return 0


def retrieve(q: str, mode: str, top_k: int = 8) -> list[dict]:
    if mode == "rerank":
        from rag.reranker import rerank
        cands = search(q, top_k=25)
        return rerank(q, cands, top_k=top_k)
    return search(q, top_k=top_k)


def main(mode: str = "base", top_k: int = 8):
    gold = [json.loads(l) for l in GOLD.open(encoding="utf-8")]
    hits, rr, lines = 0, 0.0, []
    for g in gold:
        res = retrieve(g["q"], mode, top_k)
        rank = first_hit_rank(res, g["expect"])
        if rank:
            hits += 1
            rr += 1.0 / rank
        lines.append(f"  {'✓' if rank else '✗'} rank={rank or '-':>2}  {g['q'][:40]}")
    n = len(gold)
    print(f"=== mode={mode} | recall@{top_k}={hits}/{n}={hits/n:.0%} | MRR={rr/n:.3f} ===")
    print("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "base")
