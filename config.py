"""중앙 설정. .env 에서 값을 읽고 기본값을 제공한다."""
from pathlib import Path
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

# 데이터 저장 위치
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"           # API 원문 JSON
VEC_DIR = DATA_DIR / "vectors"       # 벡터 스토어 (numpy)
VEC_PATH = VEC_DIR / "store.npz"     # 임베딩 + id 저장
for d in (RAW_DIR, VEC_DIR):
    d.mkdir(parents=True, exist_ok=True)

# law.go.kr
LAWGO_OC = os.getenv("LAWGO_OC", "")
LAWGO_BASE = "https://www.law.go.kr/DRF"

# LLM (LiteLLM 모델 문자열)
LLM_MODEL = os.getenv("LLM_MODEL", "anthropic/claude-sonnet-4-6")
# 추론(thinking) 강도: ""(모델기본=ON) | disable | low | medium | high
# 세법은 정확도가 중요해 기본 ON. 속도가 더 급하면 LLM_REASONING=disable (단, 미묘한
# 다중규칙 판단에서 오류 위험↑ — 검증에서 disable 시 양도가액 포함/제외를 혼동한 사례 있었음).
LLM_REASONING = os.getenv("LLM_REASONING", "")

# 임베딩
EMBED_BACKEND = os.getenv("EMBED_BACKEND", "local").lower()
EMBED_MODEL_LOCAL = os.getenv("EMBED_MODEL_LOCAL", "intfloat/multilingual-e5-base")
EMBED_MODEL_OPENAI = os.getenv("EMBED_MODEL_OPENAI", "text-embedding-3-large")

# 검색 파라미터
TOP_K = 8                # 최종 LLM 에 넘길 근거 개수
CANDIDATE_K = 30         # 각 검색기(키워드/의미)에서 뽑을 후보 수
RRF_K = 60               # Reciprocal Rank Fusion 상수
MAX_CHUNKS_PER_DOC = 2   # 한 문서(조문/사건)에서 top-k에 넣을 최대 청크 수(다양성)
