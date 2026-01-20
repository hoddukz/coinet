# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/coinet/src/ai/disabled_provider.py
"""
P1-508: AI 비활성 Provider

항상 HOLD를 반환하는 AI Provider.
- AI 분석 없이 시스템 동작 테스트 시 사용
- AI 장애 시 안전 폴백으로 사용 가능
- Live/Dry Run 공통 사용 가능
"""

from typing import List
from datetime import datetime

from .base_provider import (
    AIProvider,
    TradingDecision,
    MarketContext,
    Action,
)


class DisabledProvider(AIProvider):
    """
    AI 비활성 Provider

    항상 HOLD를 반환하며, 예외를 발생시키지 않는다.
    - LLM_PROVIDER=disabled 설정 시 사용
    - AI 없이 시스템 동작만 검증할 때 유용
    """

    def __init__(self):
        super().__init__()
        self.name = "DisabledProvider"
        self.model = "disabled"
        print(f"[AI] DisabledProvider initialized - 모든 분석이 HOLD로 반환됩니다")

    def analyze(self, context: MarketContext) -> TradingDecision:
        """
        항상 HOLD 반환

        Args:
            context: 시장 컨텍스트 (사용하지 않음)

        Returns:
            TradingDecision: HOLD 결정
        """
        return TradingDecision(
            action=Action.HOLD,
            symbol=context.symbol,
            confidence=0.0,
            reason="AI 비활성 모드 (LLM_PROVIDER=disabled)",
            analysis=f"[DisabledProvider] {datetime.now().isoformat()} - AI 분석 스킵됨",
        )

    def analyze_multiple(self, contexts: List[MarketContext]) -> List[TradingDecision]:
        """
        여러 종목 분석 - 모두 HOLD 반환

        Args:
            contexts: 여러 종목의 시장 컨텍스트

        Returns:
            List[TradingDecision]: 모든 종목 HOLD
        """
        return [self.analyze(ctx) for ctx in contexts]
