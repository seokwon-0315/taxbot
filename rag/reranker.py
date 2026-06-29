"""LLM 기반 리랭커.

하이브리드 검색의 후보 풀을 LLM이 질문 관련도로 재정렬한다.
느린 CPU에서 무거운 cross-encoder를 띄우는 대신, 이미 쓰는 LLM을 활용한다.
"""
import json
import re

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rag.llm import chat

RERANK_SYS = """너는 한국 세법 검색 결과 재정렬기다.
질문에 답하는 데 '직접적이고 핵심적인 근거'가 되는 후보를 고른다.
관련성이 높은 순서대로 후보 번호만 JSON 배열로 출력하라(예: [3,0,7,1]).
무관하거나 약한 후보는 제외한다. 설명 없이 배열만 출력."""


def rerank(query: str, candidates: list[dict], top_k: int = 8) -> list[dict]:
    """candidates를 질문 관련도로 재정렬해 상위 top_k 반환. 실패 시 원순서 유지."""
    if len(candidates) <= 1:
        return candidates[:top_k]

    lines = [f"[{i}] ({c['doc_type']}) {c.get('title','')} {c.get('ref','')}\n{c['text'][:280]}"
             for i, c in enumerate(candidates)]
    prompt = f"[질문]\n{query}\n\n[후보]\n" + "\n\n".join(lines)
    try:
        raw = chat([{"role": "system", "content": RERANK_SYS},
                    {"role": "user", "content": prompt}], max_tokens=2500, reasoning="low")
        order = json.loads(re.search(r"\[[\d,\s]*\]", raw).group(0))
    except Exception:  # noqa: BLE001
        return candidates[:top_k]

    seen, ranked = set(), []
    for i in order:
        if isinstance(i, int) and 0 <= i < len(candidates) and i not in seen:
            seen.add(i)
            ranked.append(candidates[i])
    # LLM이 빠뜨린 후보는 원래 순서로 뒤에 보충(top_k 채우기)
    for i, c in enumerate(candidates):
        if i not in seen:
            ranked.append(c)
    return ranked[:top_k]
