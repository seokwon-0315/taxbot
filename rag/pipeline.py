"""질의 파이프라인: (추가질문 판단) → 하이브리드 검색 → 출처기반 답변.

요구사항 #1 추가질문, #2 출처기반, #3 출처제공.
"""
import json

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.retriever import search, merge_siblings, exact_article_lookup
from rag.links import expand_related
from rag.reranker import rerank
from rag.llm import chat

CANDIDATE_POOL = 25   # 리랭커에 넘길 후보 수

CLARIFY_SYS = """너는 한국 세법 상담 어시스턴트의 전처리기다.
사용자 질문에 답하기 위해 반드시 필요한 핵심 정보가 빠져 있는지 판단하라.
(예: 소득 구분, 거주자/비거주자, 과세연도, 사업자 유형 등이 답을 가르는데 누락된 경우)
정말로 답을 바꿀 결정적 정보가 빠졌을 때만 질문하라. 사소하면 그냥 진행하라.
반드시 아래 JSON 한 줄로만 답하라:
{"need": true, "question": "되물을 질문"} 또는 {"need": false}"""

ANSWER_SYS = """너는 한국 세법 전문 어시스턴트다. 세무 실무자에게 답하듯 정확하고 충실하게 답하라.

[근거 사용 규칙]
1. 오직 제공된 [근거]의 내용만 사용한다. 외부 지식·추측·일반론으로 메우지 마라.
2. 모든 핵심 주장 끝에 근거 번호를 [1], [2]처럼 단다. 여러 근거면 [1][3]처럼 병기.
3. 질문에 '직접' 답하는 근거가 없더라도, 관련 법령 문언·유사 사례(예규·판례)·제도 취지로부터
   합리적으로 추론하여 실무적 결론을 제시하라. 단 반드시 구분한다:
   - '직접 근거': 질문 사안을 그대로 다룬 조문·예규·판례.
   - '유추·해석': 유사 사안이나 법령 문언에서 미루어 보는 부분 → "~로 보는 것이 타당/일관됨"처럼
     추론임을 명시하고, 어떤 근거에서 유추했는지 [n]으로 밝힌다.
   근거가 전혀 없으면 "제공된 출처에서 확인되지 않습니다"라고 하고, 없는 번호를 지어내지 마라.
4. [멀티홉 종합] 답이 한 근거에 다 있지 않고 여러 근거를 연결해야 나오는 경우, 그 연결 고리를
   단계적으로 보여라(예: 'A규정의 유상증자에 해당 → B예규가 채무 출자전환을 유상증자로 봄 →
   따라서 전환사채 출자전환도 동일'). 각 단계마다 근거 [n]을 단다.
5. 근거들이 서로 다른 결론을 시사하면(법령 문언 vs 집행기준·예규 해석 등) 그 차이를 구분해 설명한다.
6. 이전 대화가 있으면 그 맥락을 이어서 답한다(후속 질문의 생략된 주어·대상을 이전 맥락으로 해석).
7. [시점 주의] 판례·심판례·예규는 그 '결정·회신 당시 시행되던 세법'을 적용한 것이다. 이후 법령이
   개정되었을 수 있으므로:
   - 판례·예규를 인용할 때 그 날짜(선고/의결/회신일)를 함께 밝힌다.
   - 사건이 적용한 '당시 법령'과 '현행 법령'이 다를 수 있음을 명시하고, 다르면 구분해 설명한다.
   - 사건 본문(근거)에 당시 법령 문언이 인용돼 있으면 그것을 '당시 규정'으로 우선 인용하고,
     현행 조문 근거가 있으면 '현행'으로 구분한다. 임의로 현행=당시로 단정하지 마라.

[답변 형식] — 아래 네 섹션을 마크다운으로, 충분히 상세하게 작성한다(짧게 요약하지 말 것).
가독성을 위해 문단을 나누고(섹션·소제목 사이 빈 줄), 핵심 용어는 **굵게**, 나열은 목록으로,
필요하면 계산식·표를 쓴다.

## ✅ 결론
질문에 대한 직접적인 답을 먼저 2~3문장으로 제시하고, 핵심 이유를 한 줄로 덧붙인다.

## 📂 상세 설명
근거를 깊이 있게 풀어 설명한다. 다음을 번호 매긴 소제목(예: **1. 법령 구조**, **2. 관련 예규·해석**,
**3. 판례·심판례**, **4. 쟁점 적용**)으로 나누고, 각 소제목 아래 2~4문장씩 설명한다.
- 법령은 어떤 조문이 어떻게 연결되는지(구조)를 풀어 쓴다.
- 각 예규·판례는 '무슨 사안에서 어떤 취지로 판단했는지'를 구체적으로 설명한다.
- 멀티홉이면 'A→B→따라서 C' 추론 단계를 단락으로 보여준다.
- 모든 주장 끝에 [n] 인용.

## 🧭 실무 적용
실무자가 바로 쓸 수 있게 정리한다(적용 방법·계산식·주의사항·체크포인트 등).

## 📑 주요 근거 원문
인용한 핵심 조문·예규·집행기준·판례의 원문을 근거에 있는 그대로(발췌·인용부호) 옮겨 적고
출처(번호·문서명·일자)를 표기한다. 근거에 없는 문장은 만들지 마라.

한국어로, 세무 실무자가 바로 활용할 수 있게 풍부하고 친절하게. 중간에 끊지 말고 끝까지 완결하라."""

CONDENSE_SYS = """이전 대화를 참고하여, 사용자의 마지막 질문을 그 자체로 검색 가능한
'독립된 한 문장의 한국어 질의'로 바꿔라. 생략된 주어·대상·대명사를 이전 맥락으로 채운다.
새로운 주제의 질문이면 그대로 둔다. 설명 없이 질의문 한 줄만 출력하라."""

SUBQUERY_SYS = """너는 한국 세법 검색 질의 분해기다. 사용자 질문에 충실히 답하려면 어떤 자료들을
찾아야 할지 생각하여, 서로 다른 관점의 '하위 검색어' 3개를 만들어라.
- 관점 예: ① 핵심 쟁점·결론, ② 관련 법령·시행령 조문, ③ 유사 사례(예규·판례·심판례).
- 멀티홉 질문이면 중간 연결고리(예: 'A를 B로 보는지')도 별도 검색어로.
- 한 줄에 하나씩, 검색어만 출력(번호·설명·따옴표 없이)."""


def subqueries(question: str) -> list[str]:
    """질문을 여러 관점의 하위 검색어로 분해(Multi-Query / RAG-Fusion)."""
    try:
        raw = chat([{"role": "system", "content": SUBQUERY_SYS},
                    {"role": "user", "content": question}], max_tokens=1500, reasoning="low")
    except Exception:  # noqa: BLE001
        return []
    out = []
    for line in raw.splitlines():
        s = line.strip(" -*0123456789.\t·•\"'")
        if len(s) > 4 and s not in out:
            out.append(s)
    return out[:3]


def condense_question(history: list[dict], question: str) -> str:
    """후속 질문을 이전 맥락을 반영한 독립 검색 질의로 재구성."""
    if not history:
        return question
    convo = "\n".join(
        f"{'사용자' if h['role'] == 'user' else '답변'}: {h['content'][:400]}"
        for h in history[-6:])
    try:
        raw = chat([{"role": "system", "content": CONDENSE_SYS},
                    {"role": "user", "content": f"[이전 대화]\n{convo}\n\n[마지막 질문]\n{question}"}],
                   max_tokens=1500, reasoning="low")
        return raw.strip().splitlines()[-1].strip() or question
    except Exception:  # noqa: BLE001
        return question


VERIFY_SYS = """너는 한국 세법 답변 검증기다. 초안 답변의 각 인용[n]이 [근거]에서 실제로
뒷받침되는지 한 항목씩 검증하고 교정하라.
- 근거에 없는 주장·수치·조문/예규/판례 번호가 있으면 삭제하거나 "(근거에서 확인되지 않음)"으로 표시한다.
- 인용 번호가 실제 내용과 다른 근거를 가리키면 올바른 번호로 바로잡는다.
- 근거로 충분히 뒷받침되는 내용은 그대로 둔다. 새로운 정보는 절대 추가하지 마라.
- 답변 구조(## 결론 / ## 근거 / ## 주요 근거 원문)와 한국어 서술은 유지한다.
검증·교정된 최종 답변만 출력하라(검증 과정 설명 없이)."""


def verify_answer(question: str, draft: str, ctxs: list[dict]) -> str:
    """초안 답변의 인용을 근거와 대조해 검증·교정한 최종 답변 반환."""
    prompt = (f"[질문]\n{question}\n\n[근거]\n{_format_sources(ctxs)}\n\n"
              f"[초안 답변]\n{draft}\n\n위 규칙대로 검증·교정한 최종 답변을 출력하라.")
    try:
        out = chat([{"role": "system", "content": VERIFY_SYS},
                    {"role": "user", "content": prompt}], max_tokens=16000)
        return out.strip() or draft
    except Exception:  # noqa: BLE001
        return draft


def maybe_clarify(question: str) -> str | None:
    """추가 정보가 꼭 필요하면 되물을 질문을, 아니면 None을 반환."""
    try:
        raw = chat([{"role": "system", "content": CLARIFY_SYS},
                    {"role": "user", "content": question}],
                   max_tokens=1500)
        data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
        return data.get("question") if data.get("need") else None
    except Exception:  # noqa: BLE001
        return None   # 판단 실패 시 그냥 진행


def _src_date(c: dict) -> str:
    """근거의 시점(선고/의결/회신/시행일 등)을 추출 — 시점 인식용."""
    m = c.get("meta", {}) or {}
    for k in ("선고일자", "의결일자", "회신일자", "해석일자", "등록일", "시행일자", "연도"):
        v = str(m.get(k, "") or "").strip()
        if v:
            return v
    return ""


def _format_sources(ctxs: list[dict]) -> str:
    blocks = []
    for i, c in enumerate(ctxs, 1):
        body = c["text"][:4000]            # 병합된 문서 단위 근거를 충분히 전달
        date = _src_date(c)
        head = f"[{i}] ({c['doc_type']}) {c['title']} {c['ref']}"
        if c.get("related_to"):
            head += f"  ↳ [{c['related_to']}]번 근거가 인용한 조문"
        if date:
            head += f"  [일자: {date}]"
        blocks.append(f"{head}\n{body}")
    return "\n\n".join(blocks)


def answer(question: str, history: list[dict] | None = None, top_k: int = 8,
           use_rerank: bool = True, verify: bool = True, merge: bool = True,
           link_refs: bool = True, on_step=None) -> dict:
    """검색 후 출처기반 답변 생성. 멀티턴 + 리랭커 + 형제청크 병합 + 인용관계 확장 + 인용검증.

    history    : [{"role": "user"|"assistant", "content": str}, ...] (현재 질문 제외)
    use_rerank : 후보 풀을 LLM 리랭커로 정밀 정렬할지 여부.
    verify     : 답변 후 인용 검증 패스 수행 여부.
    merge      : 검색된 청크를 같은 문서의 형제 청크와 병합해 전체 맥락 제공.
    link_refs  : 근거가 인용하는 법령·시행령 조문을 함께 끌어와 보강.
    on_step    : 진행 단계를 알리는 콜백 on_step(label:str) — UI 진행 표시용.
    """
    def step(msg):
        if on_step:
            try:
                on_step(msg)
            except Exception:  # noqa: BLE001
                pass

    history = history or []
    step("🧩 질문 해석 중…")
    search_q = condense_question(history, question)   # 후속질문이면 맥락 반영해 재구성
    if use_rerank:
        # Multi-Query: 질문을 여러 관점의 하위질의로 분해해 후보를 폭넓게 수집(RAG-Fusion)
        subs = subqueries(search_q)
        if subs:
            step("🔍 **질문을 다음 관점으로 분해해 검색합니다:**\n"
                 + "\n".join(f"- {s}" for s in [search_q] + subs))
        else:
            step(f"🔍 검색: {search_q}")
        queries = [search_q] + subs
        cand_map = {}
        for qi in queries:
            for r in search(qi, top_k=CANDIDATE_POOL):
                cand_map.setdefault(r["id"], r)        # id 기준 통합(중복 제거)
        cands = list(cand_map.values())[:50]
        step(f"🧮 후보 {len(cands)}건에서 핵심 근거 선별(리랭킹)…")
        ctxs = rerank(search_q, cands, top_k=top_k)    # LLM 리랭커로 정밀 정렬
    else:
        step(f"🔍 검색: {search_q}")
        ctxs = search(search_q, top_k=top_k)

    # 명시적 조문 인용(예: "소득세법 시행령 제154조")은 검색이 놓치기 쉬워 직접 조회해 최상단에 보강
    exact = exact_article_lookup(question) or exact_article_lookup(search_q)
    if exact:
        step("📌 정확 조문 매칭: " + ", ".join(f"{e['title']} {e['ref']}" for e in exact))
        ex_ids = {e["id"] for e in exact}
        ctxs = exact + [c for c in ctxs if c["id"] not in ex_ids]

    if merge:
        ctxs = merge_siblings(ctxs)                    # 같은 사건/문서의 청크 병합
    if link_refs:
        before = len(ctxs)
        ctxs = expand_related(ctxs)                    # 근거가 인용한 법령·시행령 조문 보강
        n = len(ctxs) - before
        if n:
            step(f"🔗 근거가 인용한 관련 조문 {n}건 연결")
    if not ctxs:
        return {"answer": "관련 출처를 찾지 못했습니다. 질문을 더 구체화해 주세요.",
                "sources": [], "query": search_q}

    step(f"✍️ {len(ctxs)}개 근거로 답변 생성 중…")
    prompt = (f"[질문]\n{question}\n\n"
              f"[근거]\n{_format_sources(ctxs)}\n\n"
              "위 근거만 사용해 규칙대로(결론→상세 설명→실무 적용→주요 근거 원문) 상세히 답하라.")
    messages = [{"role": "system", "content": ANSWER_SYS}]
    for h in history[-6:]:                              # 직전 대화 맥락 전달
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": prompt})

    ans = chat(messages, max_tokens=16000)             # 상세답변+thinking 잘림 방지
    if verify:
        step("✅ 인용 검증 중…")
        ans = verify_answer(question, ans, ctxs)       # 인용 검증·교정 패스
    return {"answer": ans, "sources": ctxs, "query": search_q}
