# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/__init__.py

"""
AI Provider 모듈
- 다양한 LLM (Gemini, GPT, Claude, 로컬 LLM) 추상화
- 환경변수로 쉽게 교체 가능

P0-106: AI 실패 시 안전 처리 함수 추가
- validate_decision: 응답 스키마 검증
- create_fallback_decision: 실패 시 HOLD 생성

P1-508: LLM Provider 확장 대비 구조 정비
- LLM_PROVIDER 환경변수 지원 (AI_PROVIDER 호환 유지)
- DisabledProvider 추가 (항상 HOLD 반환)
- 미지정/오류 값은 Gemini로 안전 폴백
"""

from .base_provider import (
    AIProvider,
    TradingDecision,
    validate_decision,
    create_fallback_decision,
)
from .gemini_provider import GeminiProvider
from .groq_provider import GroqProvider
from .openai_provider import OpenAIProvider
from .disabled_provider import DisabledProvider

__all__ = [
    'AIProvider',
    'TradingDecision',
    'GeminiProvider',
    'GroqProvider',
    'OpenAIProvider',
    'DisabledProvider',
    'validate_decision',
    'create_fallback_decision',
]

# P1-508: 지원 Provider 목록 (단일 진입점)
PROVIDERS = {
    "groq": GroqProvider,
    "gemini": GeminiProvider,
    "openai": OpenAIProvider,
    "gpt": OpenAIProvider,
    "disabled": DisabledProvider,
}

# 기본 Provider (폴백)
DEFAULT_PROVIDER = "gemini"


def get_ai_provider(provider_name: str = None) -> AIProvider:
    """
    환경변수 또는 파라미터로 AI Provider 선택

    P1-508: Provider 선택 단일 진입점
    - LLM_PROVIDER 환경변수 우선 (신규)
    - AI_PROVIDER 환경변수 호환 유지 (기존)
    - 미지정/오류 값은 Gemini로 안전 폴백

    P1-560: TEST_NO_GEMINI=1 이면 disabled로 강제 전환

    사용법:
        provider = get_ai_provider()  # 환경변수 사용
        provider = get_ai_provider("gemini")  # 직접 지정
        provider = get_ai_provider("disabled")  # AI 비활성 (항상 HOLD)

    환경변수 우선순위:
        1. TEST_NO_GEMINI=1 이면 무조건 disabled
        2. 파라미터로 직접 지정
        3. LLM_PROVIDER
        4. AI_PROVIDER (하위 호환)
        5. 기본값: gemini
    """
    import os

    # P1-560: TEST_NO_GEMINI 플래그 체크
    test_no_gemini = os.getenv("TEST_NO_GEMINI", "").lower() in ("1", "true", "yes")
    if test_no_gemini:
        print("[Gemini] disabled by TEST_NO_GEMINI")
        return PROVIDERS["disabled"]()

    if provider_name is None:
        # P1-508: LLM_PROVIDER 우선, AI_PROVIDER 호환 유지
        provider_name = os.getenv("LLM_PROVIDER") or os.getenv("AI_PROVIDER", DEFAULT_PROVIDER)

    provider_name = provider_name.lower().strip()

    # 지원되지 않는 Provider는 안전하게 기본값으로 폴백
    if provider_name not in PROVIDERS:
        print(f"[AI] 알 수 없는 Provider: {provider_name}")
        print(f"[AI] 지원 목록: {list(PROVIDERS.keys())}")
        print(f"[AI] 기본값으로 폴백: {DEFAULT_PROVIDER}")
        provider_name = DEFAULT_PROVIDER

    return PROVIDERS[provider_name]()
