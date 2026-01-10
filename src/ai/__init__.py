# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/__init__.py

"""
AI Provider 모듈
- 다양한 LLM (Gemini, GPT, Claude) 추상화
- 환경변수로 쉽게 교체 가능

P0-106: AI 실패 시 안전 처리 함수 추가
- validate_decision: 응답 스키마 검증
- create_fallback_decision: 실패 시 HOLD 생성
"""

from .base_provider import (
    AIProvider,
    TradingDecision,
    validate_decision,
    create_fallback_decision,
)
from .gemini_provider import GeminiProvider
from .openai_provider import OpenAIProvider

__all__ = [
    'AIProvider',
    'TradingDecision',
    'GeminiProvider',
    'OpenAIProvider',
    'validate_decision',
    'create_fallback_decision',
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
