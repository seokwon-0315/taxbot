"""세법 AI 챗봇 UI — 세무법인 넥스트(TALA) 브랜드.

멀티턴 · 다중세션(영속화) · 인용출처 패널. 실행:  streamlit run app.py
세션은 data/sessions/*.json 에 저장되어 재실행해도 유지된다.
"""
import re
import json
import time
import uuid
import datetime
from collections import Counter

import streamlit as st

from config import DATA_DIR, LLM_MODEL, EMBED_BACKEND
from rag.pipeline import answer

SESS_DIR = DATA_DIR / "sessions"
SESS_DIR.mkdir(parents=True, exist_ok=True)

BRAND = "#FF7C00"
BRAND_DARK = "#1F2430"

# 출처 종류 → (한 글자 배지, 색)
TYPE_BADGE = {
    "법령": ("법", "#2563EB"), "부칙": ("부", "#64748B"), "집행기준": ("집", "#FF7C00"),
    "판례": ("판", "#D97706"), "조세심판례": ("심", "#7C3AED"), "해석례": ("해", "#0D9488"),
    "행정규칙": ("행", "#DB2777"), "질의회신": ("예", "#0891B2"),
    "헌재결정례": ("헌", "#DC2626"),
}

st.set_page_config(page_title="세법 AI 챗봇 | 세무법인 넥스트", page_icon="⚖️", layout="wide")

CITE_RE = re.compile(r"(\[\d+\])")


def badge_html(dt: str) -> str:
    ltr, col = TYPE_BADGE.get(dt, ("·", "#9AA0AA"))
    return f'<span class="nx-tb" style="background:{col}">{ltr}</span>'


def colorize_cites(md: str) -> str:
    return CITE_RE.sub(r'<span class="nx-cite">\1</span>', md)


def src_date(s: dict) -> str:
    m = s.get("meta", {}) or {}
    for k in ("선고일자", "의결일자", "회신일자", "해석일자", "등록일", "시행일자"):
        v = str(m.get(k, "") or "").strip()
        if v:
            return f"{v[:4]}.{v[4:6]}.{v[6:8]}" if (len(v) >= 8 and v[:8].isdigit()) else v
    return ""


def time_group(created: float) -> str:
    delta = (datetime.date.today() - datetime.date.fromtimestamp(created)).days
    return "오늘" if delta <= 0 else "어제" if delta == 1 else "지난 7일" if delta <= 7 else "이전"


st.markdown(f"""
<style>
  /* Streamlit 헤더: 투명 처리. 툴바는 유지(사이드바 펼침 버튼 포함)하되 Deploy·메뉴만 숨김 */
  header[data-testid="stHeader"] {{ background:transparent; box-shadow:none; }}
  [data-testid="stDecoration"] {{ display:none; }}
  [data-testid="stAppDeployButton"] {{ display:none; }}
  [data-testid="stMainMenu"] {{ display:none; }}
  /* 사이드바 펼침 버튼은 반드시 보이게 + 브랜드 색 */
  [data-testid="stExpandSidebarButton"] {{ display:inline-flex !important; color:{BRAND} !important; }}
  [data-testid="stExpandSidebarButton"] span {{ color:{BRAND} !important; }}
  .block-container {{ padding-top:2.4rem; }}
  section[data-testid="stSidebar"] > div {{ padding-top:1.2rem; }}
  a, a:visited {{ color:{BRAND}; text-decoration:none; }}
  .stButton button {{ border-radius:8px; font-weight:600; }}

  /* 상단 헤더 (화이트) */
  .nx-top {{
    display:flex; align-items:center; gap:11px;
    padding:6px 4px 12px; margin-bottom:6px; border-bottom:1px solid #ececef;
  }}
  .nx-top .nx-logo {{ width:26px; height:26px; border-radius:7px; background:{BRAND};
    box-shadow:3px 3px 0 #ffd2a6; }}
  .nx-top .nx-name {{ font-size:1.2rem; font-weight:800; color:{BRAND_DARK}; letter-spacing:-0.4px; }}
  .nx-top .nx-pw {{ color:#9aa0aa; font-size:.8rem; font-weight:500; }}
  .nx-top .nx-util {{ margin-left:auto; color:#c4c8ce; font-size:1.05rem; letter-spacing:8px; }}

  /* 채팅 말풍선 */
  [data-testid="stChatMessage"] {{ border-radius:12px; background:transparent; }}
  /* 인라인 인용 [n] — 오렌지 */
  .nx-cite {{ color:{BRAND}; font-weight:700; }}
  /* 답변 가독성: 줄간격·소제목·문단·목록·인용 */
  [data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] {{ line-height:1.78; font-size:.97rem; }}
  [data-testid="stChatMessage"] h2 {{ font-size:1.12rem; font-weight:800; color:{BRAND_DARK};
    margin:1.3rem 0 .55rem; padding-bottom:.32rem; border-bottom:1px solid #eceef1; }}
  [data-testid="stChatMessage"] h3 {{ font-size:1.0rem; font-weight:700; color:#374151; margin:1rem 0 .4rem; }}
  [data-testid="stChatMessage"] p {{ margin:.55rem 0; }}
  [data-testid="stChatMessage"] li {{ margin:.28rem 0; }}
  [data-testid="stChatMessage"] strong {{ color:{BRAND_DARK}; }}
  [data-testid="stChatMessage"] blockquote {{ border-left:3px solid {BRAND}; background:#fff8f2;
    padding:.45rem .85rem; border-radius:0 7px 7px 0; color:#4B4F58; margin:.5rem 0; }}
  [data-testid="stChatMessage"] table {{ font-size:.9rem; }}

  /* ── 사이드바 ── */
  section[data-testid="stSidebar"] {{ border-right:1px solid #ececef; }}
  .nx-side-brand {{ display:flex; align-items:center; gap:8px; padding:2px 4px 8px;
    font-weight:800; color:{BRAND_DARK}; font-size:1.02rem; letter-spacing:-0.3px; }}
  .nx-side-brand .nx-dot {{ width:14px; height:14px; border-radius:4px; background:{BRAND};
    box-shadow:2px 2px 0 #ffd2a6; }}
  .nx-side-label {{ color:#9aa0aa; font-size:.7rem; font-weight:700; letter-spacing:.6px;
    text-transform:uppercase; margin:15px 4px 3px; }}
  section[data-testid="stSidebar"] button[kind="primary"] {{
    border-radius:9px; font-weight:700; box-shadow:0 2px 6px rgba(255,124,0,.25); }}
  section[data-testid="stSidebar"] button[kind="secondary"] {{
    background:transparent; border:none; text-align:left; justify-content:flex-start;
    color:#374151; font-weight:500; padding:6px 10px; border-radius:8px;
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
  section[data-testid="stSidebar"] button[kind="secondary"] p {{
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
  section[data-testid="stSidebar"] button[kind="secondary"]:hover {{
    background:#f3f0ec; color:{BRAND_DARK}; }}
  .st-key-nav-active button {{ background:#fff4ea !important; border-left:3px solid {BRAND} !important;
    font-weight:700 !important; color:{BRAND_DARK} !important; }}
  /* 검색 입력 */
  section[data-testid="stSidebar"] [data-testid="stTextInput"] input {{
    border-radius:9px; background:#f4f5f7; border:1px solid #e6e8ec; font-size:.86rem; }}
  /* 계정 푸터 */
  .nx-acct {{ display:flex; align-items:center; gap:9px; padding:10px 6px 2px;
    margin-top:8px; border-top:1px solid #ececef; }}
  .nx-acct .nx-av {{ width:30px; height:30px; border-radius:8px; background:{BRAND_DARK};
    color:#fff; font-weight:700; font-size:.82rem; display:flex; align-items:center;
    justify-content:center; }}
  .nx-acct .nx-an {{ font-weight:700; color:{BRAND_DARK}; font-size:.84rem; }}
  .nx-acct .nx-am {{ color:#9aa0aa; font-size:.72rem; }}

  /* ── 우측 출처 패널 ── */
  /* 스크롤해도 따라오도록: 우측 컬럼 자체를 sticky(컬럼이 콘텐츠 높이만 차지하는 문제 회피) */
  [data-testid="stColumn"]:has(.st-key-srcpanel) {{
    align-self:flex-start; position:sticky; top:1rem; }}
  .st-key-srcpanel {{ max-height:calc(100vh - 2.5rem); overflow-y:auto; padding-right:4px; }}
  .st-key-srcpanel::-webkit-scrollbar {{ width:6px; }}
  .st-key-srcpanel::-webkit-scrollbar-thumb {{ background:#d6d9de; border-radius:3px; }}
  .nx-src-head {{ display:flex; align-items:center; gap:7px; font-weight:800;
    color:{BRAND_DARK}; font-size:1.0rem; margin:2px 2px 3px; }}
  .nx-src-head .nx-cnt {{ background:{BRAND}; color:#fff; font-size:.72rem; font-weight:700;
    border-radius:11px; padding:1px 9px; }}
  .nx-src-sub {{ color:#9aa0aa; font-size:.74rem; margin:0 2px 9px; }}
  .nx-chips {{ margin:0 0 9px; }}
  .nx-chip {{ display:inline-flex; align-items:center; gap:4px; font-size:.71rem; padding:2px 8px;
    border-radius:20px; margin:0 4px 5px 0; background:#f1f2f4; color:#4B4F58; font-weight:600; }}
  /* 출처 행(글자배지 + 이름 + 날짜) */
  .nx-snum {{ color:{BRAND}; font-weight:800; font-size:.82rem; flex:0 0 auto; min-width:22px; }}
  .nx-tb {{ display:inline-flex; align-items:center; justify-content:center; width:18px; height:18px;
    border-radius:5px; color:#fff; font-size:.7rem; font-weight:800; flex:0 0 auto; }}
  .nx-srow {{ display:flex; align-items:center; gap:9px; padding:8px 8px; border-radius:9px;
    border:1px solid #eef0f2; margin-bottom:6px; background:#fff; }}
  .nx-srow:hover {{ border-color:{BRAND}; background:#fffaf5; }}
  .nx-srow .nx-sname {{ flex:1; color:#374151; font-size:.82rem; font-weight:600;
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
  .nx-srow .nx-sdate {{ color:#9aa0aa; font-size:.72rem; flex:0 0 auto; }}
  .st-key-srcpanel [data-testid="stExpander"] {{ border:1px solid #eef0f2; border-radius:10px;
    margin-bottom:6px; background:#fff; }}
  .st-key-srcpanel [data-testid="stExpander"] summary {{ font-size:.82rem; font-weight:600;
    color:#374151; padding:5px 4px; }}
  .st-key-srcpanel [data-testid="stExpander"] summary:hover {{ color:{BRAND}; }}
</style>
""", unsafe_allow_html=True)


# ── 세션 영속화 ────────────────────────────────────────────
def load_sessions() -> dict:
    out = {}
    for f in SESS_DIR.glob("*.json"):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            out[s["id"]] = s
        except Exception:  # noqa: BLE001
            pass
    return out


def save_session(s: dict):
    (SESS_DIR / f"{s['id']}.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")


def delete_session(sid: str):
    (SESS_DIR / f"{sid}.json").unlink(missing_ok=True)
    st.session_state.sessions.pop(sid, None)


def new_session() -> dict:
    return {"id": uuid.uuid4().hex[:12], "title": "새 대화",
            "created": time.time(), "messages": []}


def source_label(s: dict) -> str:
    ref = (s.get("ref") or "").strip()
    title = (s.get("title") or "").strip()
    if s["doc_type"] in ("법령", "부칙", "집행기준"):
        return f"{title} {ref}".strip()
    return ref or title


# ── 상태 초기화 ────────────────────────────────────────────
if "sessions" not in st.session_state:
    st.session_state.sessions = load_sessions()
if "active" not in st.session_state or st.session_state.active not in st.session_state.sessions:
    if st.session_state.sessions:
        st.session_state.active = max(
            st.session_state.sessions.values(), key=lambda s: s["created"])["id"]
    else:
        s = new_session()
        st.session_state.sessions[s["id"]] = s
        st.session_state.active = s["id"]


# ── 사이드바 ───────────────────────────────────────────────
with st.sidebar:
    st.markdown('<div class="nx-side-brand"><span class="nx-dot"></span>세무법인 넥스트</div>',
                unsafe_allow_html=True)

    if st.button("✚  새 대화 시작", use_container_width=True, type="primary"):
        s = new_session()
        st.session_state.sessions[s["id"]] = s
        st.session_state.active = s["id"]
        st.rerun()

    if st.button("📊  자료 현황 대시보드", use_container_width=True):
        st.switch_page("dashboard.py")

    query = st.text_input("채팅 검색", placeholder="🔍  채팅 검색",
                          label_visibility="collapsed").strip()

    # 시간대별 그룹
    sessions = sorted(st.session_state.sessions.values(),
                      key=lambda x: x["created"], reverse=True)
    if query:
        sessions = [s for s in sessions if query in (s.get("title") or "")]
    groups: dict[str, list] = {}
    for s in sessions:
        groups.setdefault(time_group(s["created"]), []).append(s)

    for g in ("오늘", "어제", "지난 7일", "이전"):
        if g not in groups:
            continue
        st.markdown(f'<div class="nx-side-label">{g}</div>', unsafe_allow_html=True)
        for s in groups[g]:
            is_active = s["id"] == st.session_state.active
            c1, c2 = st.columns([6, 1])
            label = ("💬  " + (s["title"] or "새 대화"))[:28]
            key = "nav-active" if is_active else f"nav-{s['id']}"
            if c1.button(label, key=key, use_container_width=True):
                st.session_state.active = s["id"]
                st.rerun()
            if c2.button("✕", key=f"del_{s['id']}", help="대화 삭제"):
                delete_session(s["id"])
                st.rerun()

    with st.expander("⚙  정확도 설정"):
        use_rerank = st.toggle("정밀 검색 (리랭커)", value=True,
                               help="후보를 LLM이 재정렬해 핵심 근거를 상위로. 정확도↑·속도↓")
        verify = st.toggle("인용 검증", value=False,
                           help="답변의 각 인용을 근거와 대조·교정. 신뢰도↑·속도↓")
        link_refs = st.toggle("관련 조문 연결", value=True,
                              help="집행기준·판례·심판례가 인용한 법령·시행령 조문을 함께 끌어와 근거에 보강")
        st.caption(f"LLM `{LLM_MODEL}` · 임베딩 `{EMBED_BACKEND}`")

    st.markdown(
        '<div class="nx-acct"><div class="nx-av">넥</div>'
        '<div><div class="nx-an">세무법인 넥스트</div>'
        '<div class="nx-am">세법 AI · TALA</div></div></div>',
        unsafe_allow_html=True)


# 빈 세션 보장
if not st.session_state.sessions:
    s = new_session()
    st.session_state.sessions[s["id"]] = s
    st.session_state.active = s["id"]
sess = st.session_state.sessions[st.session_state.active]


# ── 본문(대화) + 우측(출처) ─────────────────────────────────
main, right = st.columns([3, 1.15])

with main:
    st.markdown("""
    <div class="nx-top">
      <span class="nx-logo"></span>
      <span class="nx-name">세법 AI 챗봇</span>
      <span class="nx-pw">Powered by 세무법인 넥스트</span>
      <span class="nx-util">🔔 ❓ ⓘ</span>
    </div>
    """, unsafe_allow_html=True)

    if not sess["messages"]:
        st.markdown(
            '<div style="color:#9aa0aa;padding:30px 4px;font-size:.92rem;">'
            '법령·집행기준·예규·판례·심판례를 근거로 답변합니다. 아래에 질문을 입력해 보세요.<br>'
            '예) <b>비거주자에게 사용료를 지급할 때 원천징수 세율은?</b></div>',
            unsafe_allow_html=True)

    for mi, m in enumerate(sess["messages"]):
        with st.chat_message(m["role"], avatar="⚖️" if m["role"] == "assistant" else None):
            if m["role"] == "assistant":
                st.markdown(colorize_cites(m["content"]), unsafe_allow_html=True)
            else:
                st.markdown(m["content"])

with right:
    with st.container(key="srcpanel"):
        last = next((m for m in reversed(sess["messages"]) if m.get("sources")), None)
        n = len(last["sources"]) if last else 0
        st.markdown(
            '<div class="nx-src-head">📚 인용 출처'
            + (f'<span class="nx-cnt">{n}</span>' if n else '')
            + '</div><div class="nx-src-sub">답변의 [번호]에 대응하는 근거입니다. 클릭하면 원문이 열립니다.</div>',
            unsafe_allow_html=True)
        if not last:
            st.caption("답변이 생성되면 인용된 출처가 여기 표시됩니다.")
        else:
            cnt = Counter(s["doc_type"] for s in last["sources"])
            chips = "".join(f'<span class="nx-chip">{badge_html(t)} {t} {c}</span>'
                            for t, c in cnt.most_common())
            st.markdown(f'<div class="nx-chips">{chips}</div>', unsafe_allow_html=True)
            rows = ""
            for i, s in enumerate(last["sources"], 1):
                lbl = source_label(s)
                rel = (f'<span class="nx-snum" style="background:#eef2ff;color:#4338ca" '
                       f'title="[{s["related_to"]}]번 근거가 인용한 조문">🔗{s["related_to"]}</span>'
                       if s.get("related_to") else "")
                rows += (f'<a class="nx-srow" href="{s["source_url"]}" target="_blank" title="{lbl}">'
                         f'<span class="nx-snum">[{i}]</span>'
                         f'{badge_html(s["doc_type"])}'
                         f'<span class="nx-sname">{lbl}</span>'
                         f'{rel}'
                         f'<span class="nx-sdate">{src_date(s)}</span></a>')
            st.markdown(rows, unsafe_allow_html=True)


# ── 입력 처리 (멀티턴) ──────────────────────────────────────
if q := st.chat_input("세법 질문을 입력하세요. 후속 질문도 이어집니다."):
    sess["messages"].append({"role": "user", "content": q})
    if sess["title"] in ("새 대화", "새 채팅", ""):
        sess["title"] = q[:28]
    history = [{"role": m["role"], "content": m["content"]}
               for m in sess["messages"][:-1] if m["role"] in ("user", "assistant")]
    with main:
        with st.chat_message("user"):              # 질문을 즉시 표시 (#3)
            st.markdown(q)
        with st.chat_message("assistant", avatar="⚖️"):
            with st.status("답변 준비 중…", expanded=True) as status:
                res = answer(q, history=history, use_rerank=use_rerank, verify=verify,
                             link_refs=link_refs,
                             on_step=lambda m: status.write(m))   # 분해·단계 라이브 표시 (#5)
                status.update(label="답변 완료", state="complete", expanded=False)
            st.markdown(colorize_cites(res["answer"]), unsafe_allow_html=True)
    sess["messages"].append({"role": "assistant", "content": res["answer"],
                             "sources": res["sources"]})
    save_session(sess)
    st.rerun()
