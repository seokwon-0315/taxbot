"""멀티페이지 진입점.  실행:  streamlit run home.py

- 세법 AI 챗봇(app.py) — 기본 화면
- 자료 현황 대시보드(dashboard.py)
두 화면을 한 프로세스로 묶고, 사이드바 버튼(st.switch_page)으로 전환한다.
기본 페이지 네비게이션은 숨기고 각 화면의 커스텀 사이드바를 그대로 쓴다.
"""
import streamlit as st

chat = st.Page("app.py", title="세법 AI 챗봇", icon="⚖️", default=True)
dash = st.Page("dashboard.py", title="자료 현황", icon="📊")

st.navigation([chat, dash], position="hidden").run()
