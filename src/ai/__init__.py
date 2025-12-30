"""
AI Provider 모듈
- 다양한 LLM (Gemini, GPT, Claude) 추상화
- 환경변수로 쉽게 교체 가능
"""

from .base_provider import AIProvider, TradingDecision
from .gemini_provider import GeminiProvider
from .openai_provider import OpenAIProvider

__all__ = [
    'AIProvider',
    'TradingDecision',
    'GeminiProvider',
    'OpenAIProvider',
]


def get_ai_provider(provider_name: str = None) -> AIProvider:
    """
    환경변수 또는 파라미터로 AI Provider 선택

    사용법:
        provider = get_ai_provider()  # 환경변수 AI_PROVIDER 사용
        provider = get_ai_provider("gemini")  # 직접 지정
    """
    import os

    if provider_name is None:
        provider_name = os.getenv("AI_PROVIDER", "gemini").lower()

    providers = {
        "gemini": GeminiProvider,
        "openai": OpenAIProvider,
        "gpt": OpenAIProvider,
        # "claude": ClaudeProvider,  # 나중에 추가
    }

    if provider_name not in providers:
        raise ValueError(f"Unknown AI provider: {provider_name}. Available: {list(providers.keys())}")

    return providers[provider_name]()
