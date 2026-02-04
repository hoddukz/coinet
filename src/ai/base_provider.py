# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/base_provider.py

"""
AI Provider 추상 클래스
- 모든 AI Provider가 구현해야 할 인터페이스 정의
- TradingDecision: AI의 판단 결과 데이터 클래스

P0-106: AI 실패 시 HOLD 폴백 및 안전한 사이클 지속 처리
- validate_decision(): 스키마 검증 + 유효성 클램프
- 예외 시 HOLD 반환 보장
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
from enum import Enum
from datetime import datetime
import math


class Action(Enum):
    """매매 액션"""
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"  # 관망


@dataclass
class PlannedOrder:
    """P1-610 Phase5: 미래 계획 주문"""
    condition: str  # 조건: "price_drop_5%", "price_rise_10%", "time_after_1h" 등
    action: str  # "BUY" | "SELL"
    allocation: float  # 가용 예산 비율 (0.0 ~ 1.0)
    price_type: str = "limit"  # "market" | "limit"
    target_price: Optional[float] = None  # 지정가
    reason: str = ""  # 주문 사유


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
    # P1-610: AI 자율 배분 필드
    allocation: float = 1.0  # 가용 예산 대비 투입 비율 (0.0 ~ 1.0)
    use_reserve: bool = False  # 예비자금 사용 여부
    reserve_allocation: float = 0.0  # 예비자금 투입 비율 (0.0 ~ 0.15)
    # P1-610 Phase5: 지정가 주문 필드
    price_type: str = "market"  # "market" | "limit"
    target_price: Optional[float] = None  # limit일 때 목표가
    expire_minutes: int = 60  # 미체결 시 만료 시간 (분)
    fallback: str = "cancel"  # 만료 시 처리: "market" | "cancel"
    # P1-610 Phase5: 미래 계획 주문
    planned_orders: Optional[List[PlannedOrder]] = None
    # P1-622: AI 예측 상승률 (0.0~0.20, 예: 0.035 = 3.5%)
    expected_gain_pct: Optional[float] = None

    def __str__(self):
        reserve_info = f", 예비자금 {self.reserve_allocation:.0%}" if self.use_reserve else ""
        price_info = f", 지정가 {self.target_price:,.0f}" if self.price_type == "limit" and self.target_price else ""
        gain_info = f", 예상상승 {self.expected_gain_pct:.1%}" if self.expected_gain_pct else ""
        return f"[{self.action.value}] {self.symbol} (확신도: {self.confidence:.0%}, 배분: {self.allocation:.0%}{reserve_info}{price_info}{gain_info}) - {self.reason}"

    @property
    def is_limit_order(self) -> bool:
        return self.price_type == "limit" and self.target_price is not None

    @property
    def has_planned_orders(self) -> bool:
        return self.planned_orders is not None and len(self.planned_orders) > 0


def validate_decision(
    decision: TradingDecision,
    balance: float = None,
    min_order_amount: float = 10000,
) -> TradingDecision:
    """
    P0-106: AI 응답 스키마 검증 및 유효성 클램프

    검증 항목:
    1. confidence: 0~1 범위로 클램프, NaN/inf면 0
    2. amount: 0 이하, balance 초과, 최소주문 미만이면 None 처리
    3. action이 비정상이면 이미 HOLD로 처리됨 (_dict_to_decision에서)

    Args:
        decision: 검증할 TradingDecision
        balance: 현재 잔고 (amount 검증용)
        min_order_amount: 최소 주문 금액 (기본 10000원)

    Returns:
        TradingDecision: 검증/클램프된 결과
    """
    modified = False
    original_values = {}

    # 1. confidence 검증 (0~1 범위)
    if decision.confidence is None or math.isnan(decision.confidence) or math.isinf(decision.confidence):
        original_values['confidence'] = decision.confidence
        decision.confidence = 0.0
        modified = True
    elif decision.confidence < 0:
        original_values['confidence'] = decision.confidence
        decision.confidence = 0.0
        modified = True
    elif decision.confidence > 1:
        original_values['confidence'] = decision.confidence
        decision.confidence = 1.0
        modified = True

    # 2. amount 검증 (BUY 시에만 의미 있음)
    if decision.action == Action.BUY and decision.amount is not None:
        invalid_amount = False
        reason = ""

        if decision.amount <= 0:
            invalid_amount = True
            reason = f"amount <= 0 ({decision.amount})"
        elif balance is not None and decision.amount > balance:
            invalid_amount = True
            reason = f"amount > balance ({decision.amount} > {balance})"
        elif decision.amount < min_order_amount:
            invalid_amount = True
            reason = f"amount < min_order ({decision.amount} < {min_order_amount})"

        if invalid_amount:
            original_values['amount'] = decision.amount
            original_values['amount_reason'] = reason
            decision.amount = None
            modified = True

    # 3. 수정 사항 로그
    if modified:
        print(f"[AI] 응답 검증 - 값 수정됨")
        print(f"  symbol: {decision.symbol}")
        for key, value in original_values.items():
            print(f"  {key}: {value}")
        print(f"  timestamp: {datetime.now().isoformat()}")

    return decision


def create_fallback_decision(
    symbol: str,
    error_type: str,
    error_msg: str,
    provider: str = "UNKNOWN",
) -> TradingDecision:
    """
    P0-106: AI 실패 시 안전한 HOLD 결정 생성

    Args:
        symbol: 거래 심볼
        error_type: 에러 유형
        error_msg: 에러 메시지 (민감 정보 제외)
        provider: AI Provider 이름

    Returns:
        TradingDecision: HOLD 결정
    """
    # 에러 메시지 정제 (API 키 등 민감 정보 제거)
    safe_error_msg = error_msg[:100] if error_msg else "Unknown error"
    if "api_key" in safe_error_msg.lower() or "key" in safe_error_msg.lower():
        safe_error_msg = "API 인증 오류"

    print(f"[AI] 분석 실패 - HOLD 폴백")
    print(f"  symbol: {symbol}")
    print(f"  provider: {provider}")
    print(f"  error_type: {error_type}")
    print(f"  error_msg: {safe_error_msg}")
    print(f"  fallback: HOLD")
    print(f"  timestamp: {datetime.now().isoformat()}")

    return TradingDecision(
        action=Action.HOLD,
        symbol=symbol,
        confidence=0.0,
        reason=f"AI 분석 실패 ({error_type}): {safe_error_msg}",
        analysis=None,
    )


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
    strategy: str = "SHORT"  # P1-606: "SHORT" | "LONG" 전략 구분
    # P1-610: 멀티 포지션 컨텍스트
    available_budget: Optional[float] = None  # 해당 트랙 가용 예산
    reserve_fund: Optional[float] = None  # 전체 예비자금
    max_reserve_use: float = 0.15  # 트랙당 예비자금 최대 사용 비율
    current_positions: Optional[List[Dict]] = None  # 현재 보유 포지션 리스트
    max_positions: int = 1  # 최대 동시 보유 종목 수
    # Dynamic Market Regime: 시장 변동성 기반 레짐
    market_regime: str = "STANDARD"  # "SCALPING" | "STANDARD" | "DEFENSE"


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

        # P1-610: allocation 파싱 (0~1 범위로 클램프)
        allocation = float(data.get("allocation", 1.0))
        allocation = max(0.0, min(1.0, allocation))

        # P1-610: reserve 파싱
        use_reserve = bool(data.get("use_reserve", False))
        reserve_allocation = float(data.get("reserve_allocation", 0.0))
        reserve_allocation = max(0.0, min(0.15, reserve_allocation))  # 최대 15%

        # P1-610 Phase5: 지정가 주문 필드
        price_type = data.get("price_type", "market")
        if price_type not in ("market", "limit"):
            price_type = "market"

        target_price = data.get("target_price")
        if target_price is not None:
            target_price = float(target_price)

        expire_minutes = int(data.get("expire_minutes", 60))
        expire_minutes = max(1, min(1440, expire_minutes))  # 1분 ~ 24시간

        fallback = data.get("fallback", "cancel")
        if fallback not in ("market", "cancel"):
            fallback = "cancel"

        # P1-610 Phase5: 미래 계획 주문
        planned_orders = None
        planned_data = data.get("planned_orders")
        if planned_data and isinstance(planned_data, list):
            planned_orders = []
            for po in planned_data:
                if isinstance(po, dict):
                    po_allocation = float(po.get("allocation", 0.5))
                    po_allocation = max(0.0, min(1.0, po_allocation))
                    planned_orders.append(PlannedOrder(
                        condition=po.get("condition", ""),
                        action=po.get("action", "HOLD").upper(),
                        allocation=po_allocation,
                        price_type=po.get("price_type", "limit"),
                        target_price=po.get("target_price"),
                        reason=po.get("reason", ""),
                    ))

        # P1-622: AI 예측 상승률 파싱 (0~20% 클램프)
        expected_gain_pct = data.get("expected_gain_pct")
        if expected_gain_pct is not None:
            try:
                expected_gain_pct = float(expected_gain_pct)
                expected_gain_pct = max(0.0, min(0.20, expected_gain_pct))  # 0~20% 클램프
            except (ValueError, TypeError):
                expected_gain_pct = None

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
            allocation=allocation,
            use_reserve=use_reserve,
            reserve_allocation=reserve_allocation,
            price_type=price_type,
            target_price=target_price,
            expire_minutes=expire_minutes,
            fallback=fallback,
            planned_orders=planned_orders,
            expected_gain_pct=expected_gain_pct,
        )
