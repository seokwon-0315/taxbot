"""세목별 자료 현황 대시보드.  실행:  streamlit run dashboard.py

records*.jsonl 을 실시간으로 읽어 세목·유형별 문서 수를 보여준다(수집 중에도 확인 가능).
"""
import json
import glob
from collections import defaultdict

import pandas as pd
import streamlit as st

from config import RAW_DIR
from ingest.taxonomy import classify_semok, SEMOK

BRAND = "#FF7C00"
BRAND_DARK = "#1F2430"

st.set_page_config(page_title="자료 현황 | 세무법인 넥스트", page_icon="📊", layout="wide")
st.markdown(f"""
<style>
  header[data-testid="stHeader"] {{ background:transparent; }}
  [data-testid="stToolbar"] {{ display:none; }}
  .block-container {{ padding-top:2rem; }}
  .nx-h {{ display:flex; align-items:center; gap:10px; font-size:1.4rem; font-weight:800;
    color:{BRAND_DARK}; margin-bottom:2px; }}
  .nx-h .d {{ width:22px; height:22px; border-radius:6px; background:{BRAND};
    box-shadow:3px 3px 0 #ffd2a6; }}
  [data-testid="stMetricValue"] {{ color:{BRAND_DARK}; }}
</style>
<div class="nx-h"><span class="d"></span>자료 현황 대시보드</div>
""", unsafe_allow_html=True)
st.caption("세무법인 넥스트 · 세법 AI 코퍼스 — 세목·유형별 수집 현황")

if st.button("←  세법 AI 챗봇으로"):
    st.switch_page("app.py")

BADGE = {"법령": "🟦", "부칙": "📎", "집행기준": "📕", "판례": "🟨", "조세심판례": "⚖️",
         "해석례": "🟩", "행정규칙": "🟧", "질의회신": "📨", "헌재결정례": "🟥"}


@st.cache_data(ttl=60)
def load_stats():
    seen = set()
    rows = []
    for path in sorted(glob.glob(str(RAW_DIR / "records*.jsonl"))):
        for line in open(path, encoding="utf-8"):
            r = json.loads(line)
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            # 집계 단위 키. 법령은 조문 단위(1조문=1레코드)로, 나머지는 문서 단위
            # (판례·예규 등은 여러 청크로 쪼개지므로 일련번호로 묶어 문서 수로 셈).
            m = r.get("meta", {}) or {}
            if r["doc_type"] == "법령":
                doc_key = (r["doc_type"], r["id"])          # 조문 단위
            else:
                doc_key = (r["doc_type"], m.get("일련번호") or m.get("법령ID")
                           or f'{r.get("title")}|{r.get("ref")}')
            rows.append({"doc_type": r["doc_type"], "semok": classify_semok(r),
                         "doc_key": doc_key})
    return rows


rows = load_stats()
total_chunks = len(rows)
docs = set((r["doc_key"]) for r in rows)
st.caption(f"🔄 60초마다 갱신 · 마지막 로드 기준")

c1, c2, c3 = st.columns(3)
c1.metric("총 청크", f"{total_chunks:,}")
c2.metric("총 문서(고유)", f"{len(docs):,}")
c3.metric("세목 수", f"{len({r['semok'] for r in rows})}")

# ── 세목별 ─────────────────────────────────────────────
st.subheader("세목별 문서 수")
by_semok = defaultdict(set)
for r in rows:
    by_semok[r["semok"]].add(r["doc_key"])
sem_df = pd.DataFrame(
    [{"세목": s, "문서수": len(by_semok.get(s, set()))} for s in SEMOK if by_semok.get(s)]
).sort_values("문서수", ascending=False).reset_index(drop=True)
left, right = st.columns([1, 1.3])
left.dataframe(sem_df, use_container_width=True, hide_index=True)
right.bar_chart(sem_df.set_index("세목")["문서수"], color=BRAND, horizontal=True)

# ── 유형별 ─────────────────────────────────────────────
st.subheader("자료 유형별 문서 수")
by_type = defaultdict(set)
for r in rows:
    by_type[r["doc_type"]].add(r["doc_key"])
type_df = pd.DataFrame(
    [{"유형": f'{BADGE.get(t, "▫️")} {t}', "문서수": len(d)} for t, d in by_type.items()]
).sort_values("문서수", ascending=False).reset_index(drop=True)
t1, t2 = st.columns([1, 1.3])
t1.dataframe(type_df, use_container_width=True, hide_index=True)
t2.bar_chart(type_df.set_index("유형")["문서수"], color=BRAND, horizontal=True)

# ── 세목 × 유형 교차표 ──────────────────────────────────
st.subheader("세목 × 유형 교차표")
st.caption("법령은 조문 단위, 그 외(판례·심판례·예규 등)는 문서 단위로 집계합니다.")
cross = defaultdict(lambda: defaultdict(set))
for r in rows:
    cross[r["semok"]][r["doc_type"]].add(r["doc_key"])
types = [t for t in BADGE if any(t in cross[s] for s in cross)]
cross_df = pd.DataFrame(
    [{"세목": s, **{t: len(cross[s].get(t, set())) for t in types}}
     for s in SEMOK if s in cross]
).set_index("세목")
st.dataframe(cross_df, use_container_width=True)

if st.button("🔄 새로고침"):
    st.cache_data.clear()
    st.rerun()
