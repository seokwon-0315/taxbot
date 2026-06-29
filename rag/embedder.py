"""임베딩 백엔드 추상화. config.EMBED_BACKEND 로 전환.

local  : multilingual-e5 (sentence-transformers, 오프라인, 추가 키 불필요)
openai : text-embedding-3-large (litellm 경유, OPENAI_API_KEY 필요)
"""
import os
import logging
import warnings

# 임베딩 모델 로드 시 뜨는 무해한 경고/진행바 차단 (sentence_transformers import 전에 설정)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
warnings.filterwarnings("ignore")
for _n in ("huggingface_hub", "transformers", "sentence_transformers", "torch"):
    logging.getLogger(_n).setLevel(logging.ERROR)
try:                                    # huggingface_hub 자체 verbosity(미인증 경고 등) 차단
    from huggingface_hub.utils import logging as _hub_log
    _hub_log.set_verbosity_error()
except Exception:  # noqa: BLE001
    pass

from functools import lru_cache

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import EMBED_BACKEND, EMBED_MODEL_LOCAL, EMBED_MODEL_OPENAI


class _LocalEmbedder:
    def __init__(self, model_name: str):
        try:                                    # transformers 로딩 진행바/로그 억제
            from transformers.utils import logging as _hl
            _hl.set_verbosity_error()
            _hl.disable_progress_bar()
        except Exception:  # noqa: BLE001
            pass
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(model_name)
        # e5 계열은 query:/passage: 프리픽스를 쓰면 정확도가 오른다.
        self.is_e5 = "e5" in model_name.lower()

    def encode(self, texts: list[str], kind: str = "passage") -> list[list[float]]:
        if self.is_e5:
            texts = [f"{kind}: {t}" for t in texts]
        vecs = self.model.encode(texts, normalize_embeddings=True,
                                 show_progress_bar=False)
        return [v.tolist() for v in vecs]


class _OpenAIEmbedder:
    def __init__(self, model_name: str):
        import litellm
        self._embed = litellm.embedding
        self.model_name = model_name

    def encode(self, texts: list[str], kind: str = "passage") -> list[list[float]]:
        resp = self._embed(model=self.model_name, input=texts)
        return [d["embedding"] for d in resp["data"]]


@lru_cache(maxsize=1)
def get_embedder():
    if EMBED_BACKEND == "openai":
        return _OpenAIEmbedder(EMBED_MODEL_OPENAI)
    return _LocalEmbedder(EMBED_MODEL_LOCAL)
