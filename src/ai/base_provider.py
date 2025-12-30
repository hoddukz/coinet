"""
AI Provider 추상 클래스
- 모든 AI Provider가 구현해야 할 인터페이스 정의
- TradingDecision: AI의 판단 결과 데이터 클래스
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional, List, Dict, Any
from enum import Enum


class Action(Enum):
    """매매 액션"""
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"  # 관망


@dataclass
class TradingDecision:
    """AI의 매매 판단 결과"""
    action: Action
    symbol: str  # 예: "KRW-BTC"
    confidence: float  # 0.0 ~ 1.0 (확신도)
    reason: str  # 판단 이유
    amount: Optional[float] = None  # 매수 금액 (KRW)
    quantity: Optional[float] = None  # 매도 수량
    stop_loss: Optional[float] = None  # 손절가
    take_profit: Optional[float] = None  # 익절가
    analysis: Optional[str] = None  # 상세 분석 내용

    def __str__(self):
        return f"[{self.action.value}] {self.symbol} (확신도: {self.confidence:.0%}) - {self.reason}"


@dataclass
class MarketContext:
    """AI에게 전달할 시장 컨텍스트"""
    symbol: str
    current_price: float
    price_history: List[Dict[str, Any]]  # OHLCV 데이터
    indicators: Dict[str, float]  # RSI, MA 등
    news: Optional[List[str]] = None  # 뉴스 헤드라인
    holdings: Optional[Dict[str, float]] = None  # 보유 현황
    balance: Optional[float] = None  # 원화 잔고


class AIProvider(ABC):
    """
    AI Provider 추상 클래스

    사용법:
        provider = GeminiProvider()
        decision = provider.analyze(market_context)
        if decision.action == Action.BUY:
            trader.execute_buy(decision.symbol, decision.amount)
    """

    def __init__(self):
        self.name = "BaseProvider"
        self.model = "unknown"

    @abstractmethod
    def analyze(self, context: MarketContext) -> TradingDecision:
        """
        시장 상황을 분석하고 매매 판단을 반환

        Args:
            context: 시장 컨텍스트 (가격, 지표, 뉴스 등)

        Returns:
            TradingDecision: 매매 판단 결과
        """
        pass

    @abstractmethod
    def analyze_multiple(self, contexts: List[MarketContext]) -> List[TradingDecision]:
        """
        여러 종목을 한 번에 분석

        Args:
            contexts: 여러 종목의 시장 컨텍스트

        Returns:
            List[TradingDecision]: 각 종목별 매매 판단
        """
        pass

    def get_info(self) -> Dict[str, str]:
        """Provider 정보 반환"""
        return {
            "name": self.name,
            "model": self.model,
        }

    def _parse_response(self, response_text: str, symbol: str) -> TradingDecision:
        """
        AI 응답 텍스트를 TradingDecision으로 파싱

        각 Provider에서 오버라이드 가능
        """
        import json
        import re

        # JSON 블록 추출 시도
        json_match = re.search(r'```json\s*(.*?)\s*```', response_text, re.DOTALL)
        if json_match:
            try:
                data = json.loads(json_match.group(1))
                return self._dict_to_decision(data, symbol)
            except json.JSONDecodeError:
                pass

        # 직접 JSON 파싱 시도
        try:
            data = json.loads(response_text)
            return self._dict_to_decision(data, symbol)
        except json.JSONDecodeError:
            pass

        # 텍스트에서 액션 추출
        response_upper = response_text.upper()
        if "BUY" in response_upper:
            action = Action.BUY
        elif "SELL" in response_upper:
            action = Action.SELL
        else:
            action = Action.HOLD

        return TradingDecision(
            action=action,
            symbol=symbol,
            confidence=0.5,
            reason="텍스트 파싱 결과",
            analysis=response_text,
        )

    def _dict_to_decision(self, data: Dict[str, Any], symbol: str) -> TradingDecision:
        """딕셔너리를 TradingDecision으로 변환"""
        action_str = data.get("action", "HOLD").upper()
        action = Action[action_str] if action_str in Action.__members__ else Action.HOLD

        return TradingDecision(
            action=action,
            symbol=data.get("symbol", symbol),
            confidence=float(data.get("confidence", 0.5)),
            reason=data.get("reason", ""),
            amount=data.get("amount"),
            quantity=data.get("quantity"),
            stop_loss=data.get("stop_loss"),
            take_profit=data.get("take_profit"),
            analysis=data.get("analysis"),
        )
