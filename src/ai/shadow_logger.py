# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/shadow_logger.py

"""
TUNING-SHORT-B1: AI 섀도 로깅 (Phase C 채점용 데이터 수집)

PRIMARY AI(Groq/Gemini 등)의 배치 분석 결과와 별도로 OpenAI를 "섀도"로
호출해 동일 시점의 판단을 비교 로그로 남긴다. 매매 판단에는 전혀 관여하지
않는 참고용 데이터 수집 기능이다.

환경변수:
    AI_SHADOW_ENABLED: 섀도 로깅 ON/OFF (기본: false)
    OPENAI_API_KEY: OpenAI API 키 (없으면 provider 생성 실패 → 섀도 비활성)
    OPENAI_MODEL: 사용할 모델 (기본: gpt-4o-mini, OpenAIProvider 기본값 따름)

주의:
    - log_shadow_analysis()는 함수 전체가 try/except로 감싸여 있어
      어떤 예외도 상위(main.py)로 전파하지 않는다.
    - OpenAIProvider 생성은 lazy + 1회만 시도한다 (실패 시 재시도 없이
      이후 호출은 즉시 no-op).
"""

import os
import json
import time
from typing import List, Optional

from .base_provider import MarketContext, TradingDecision
from ..paths.paths import get_db_path

_SHADOW_LOG_FILENAME = "ai_shadow_log.jsonl"

# lazy 생성 상태 (모듈 전역, 프로세스당 1회만 생성 시도)
_shadow_provider = None
_shadow_provider_init_failed = False


def _get_shadow_provider():
    """OpenAIProvider를 lazy하게 생성한다. 실패 시 재시도하지 않고 None 고정."""
    global _shadow_provider, _shadow_provider_init_failed

    if _shadow_provider is not None:
        return _shadow_provider
    if _shadow_provider_init_failed:
        return None

    try:
        from .openai_provider import OpenAIProvider
        _shadow_provider = OpenAIProvider()
        return _shadow_provider
    except Exception as e:
        print(f"[AI_SHADOW] provider_init_failed: {e}")
        _shadow_provider_init_failed = True
        return None


def log_shadow_analysis(
    contexts: List[MarketContext],
    primary_decisions: List[TradingDecision],
    primary_model: Optional[str] = None,
) -> None:
    """
    PRIMARY AI 배치 결과와 별개로 OpenAI 섀도 분석을 수행해 jsonl에 기록.

    Args:
        contexts: 배치 분석에 사용된 MarketContext 리스트 (PRIMARY와 동일 입력)
        primary_decisions: PRIMARY AI의 TradingDecision 리스트 (contexts와 순서 동일)
        primary_model: PRIMARY AI provider 이름/모델 (로그 기록용, 선택)

    Note:
        - AI_SHADOW_ENABLED=true 가 아니면 즉시 no-op
        - 함수 전체가 try/except로 감싸여 있어 어떤 예외도 상위로 전파되지 않음
    """
    try:
        if os.getenv("AI_SHADOW_ENABLED", "false").lower() != "true":
            return

        if not contexts or not primary_decisions:
            return

        provider = _get_shadow_provider()
        if provider is None:
            return

        shadow_decisions = provider.analyze_multiple(contexts)

        records = []
        for ctx, primary_dec, shadow_dec in zip(contexts, primary_decisions, shadow_decisions):
            records.append({
                "ts": time.time(),
                "symbol": ctx.symbol,
                "price": ctx.current_price,
                "primary_model": primary_model or "primary",
                "primary_action": primary_dec.action.value,
                "primary_confidence": primary_dec.confidence,
                "shadow_model": provider.model,
                "shadow_action": shadow_dec.action.value,
                "shadow_confidence": shadow_dec.confidence,
            })

        log_path = get_db_path(_SHADOW_LOG_FILENAME)
        with open(log_path, "a", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    except Exception as e:
        # 어떤 예외도 상위로 전파하지 않음 (섀도 실패 = 로그 한 줄 남기고 무시)
        print(f"[AI_SHADOW] log_shadow_analysis_error: {e}")
