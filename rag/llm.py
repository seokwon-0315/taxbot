"""LLM 호출 추상화. LiteLLM 경유로 provider 무관하게 동작.

config.LLM_MODEL 문자열만 바꾸면 Claude ↔ GPT ↔ Gemini 교체.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import LLM_MODEL, LLM_REASONING


def chat(messages: list[dict], temperature: float = 0.0, max_tokens: int = 8000,
         reasoning: str | None = None) -> str:
    """reasoning: None=설정값(LLM_REASONING) 사용 / "disable"·"low"·… = 이 호출만 오버라이드.
    기계적 보조 호출(질의 재구성·분해·리랭크)은 'disable'로 빠르게(thinking 미사용)."""
    import litellm
    litellm.drop_params = True            # provider 미지원 파라미터 자동 무시
    litellm.suppress_debug_info = True     # "Give Feedback / LiteLLM.Info" 잡음 억제
    eff = reasoning if reasoning is not None else LLM_REASONING
    kwargs = dict(model=LLM_MODEL, messages=messages,
                  temperature=temperature, max_tokens=max_tokens)
    if eff:
        kwargs["reasoning_effort"] = eff   # thinking 강도(미지원 모델은 drop)
    resp = litellm.completion(**kwargs)
    return resp["choices"][0]["message"]["content"] or ""
