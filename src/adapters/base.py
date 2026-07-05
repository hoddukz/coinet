# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/base.py
"""
ExchangeAdapter 추상 인터페이스

- 거래소 무관 전략 레이어(long_track, short_track)가 의존해야 하는 유일한 계약.
- 각 거래소(업비트, KIS 등)는 이 인터페이스를 구현하는 어댑터만 추가하면 된다.
- 반환 타입 AdapterOrderResult는 기존 src/trader.py의 TradeResult와 호환되는
  형태(같은 필드 의미)를 유지하되, 거래소 공통으로 쓸 수 있도록 이 패키지 안에
  신규로 정의한다. fee 필드는 체결 기반 수수료 기록 원칙(KIS_EXPANSION_NOTES.md §1)에
  따라 필수로 채워야 한다.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional


@dataclass
class AdapterOrderResult:
    """
    거래소 어댑터 주문/체결 결과 (공용 dataclass)

    - success=False 인 경우도 예외가 아니라 정상적인 반환값이다.
      (예: 주문 거부, VI, 상하한가, 장마감, 수량 0주 등)
    - fee는 반드시 체결(혹은 체결 추정) 기준으로 계산되어 채워져야 한다.
    """

    success: bool
    order_type: str  # "BUY" | "SELL"
    symbol: str
    price: float  # 체결가(Live) 또는 조회 시점 가격 (실패 시 참고용)
    quantity: float  # 체결 수량 (실패 시 0)
    amount: float  # 체결 총액 (price * quantity, 실패 시 0)
    fee: float  # 수수료 (+ 매도 시 세금 포함), 실패 시 0
    message: str  # 성공 메시지 또는 거부/실패 사유
    timestamp: datetime
    order_id: Optional[str] = None  # 거래소 발급 주문번호
    status: str = "FILLED"  # FILLED | ACCEPTED | REJECTED | PARTIAL | UNKNOWN | FAILED
    raw_response: Optional[Dict[str, Any]] = None  # 원본 API 응답 (디버깅용)

    def __str__(self) -> str:
        prefix = "" if self.success else "[FAILED] "
        return (
            f"{prefix}{self.order_type} {self.symbol}: "
            f"{self.quantity:g} @ {self.price:,.2f} ({self.status})"
        )


class ExchangeAdapter(ABC):
    """
    거래소 어댑터 추상 인터페이스

    전략 로직은 이 인터페이스의 메서드만 호출해야 하며, 거래소별 구현 세부사항
    (TR ID, 엔드포인트, 인증 방식 등)을 알아서는 안 된다.
    """

    @abstractmethod
    def get_current_price(self, symbol: str) -> float:
        """현재가 조회"""
        raise NotImplementedError

    @abstractmethod
    def get_balance(self) -> Dict[str, Any]:
        """
        잔고 조회

        반환 형태(권장): {"cash": float, "total_evaluation": float, "holdings": {symbol: qty}}
        """
        raise NotImplementedError

    @abstractmethod
    def buy_market(self, symbol: str, amount_krw: float) -> AdapterOrderResult:
        """시장가 매수 (금액 기준)"""
        raise NotImplementedError

    @abstractmethod
    def sell_market(self, symbol: str, quantity: float) -> AdapterOrderResult:
        """시장가 매도 (수량 기준)"""
        raise NotImplementedError

    @abstractmethod
    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        """주문 체결 조회"""
        raise NotImplementedError

    @abstractmethod
    def is_market_open(self) -> bool:
        """현재 거래소가 주문 가능한 상태인지 여부"""
        raise NotImplementedError
