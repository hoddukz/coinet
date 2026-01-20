# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/src/utils/sandbox.py

"""
P1-536: Balance Sandbox Hook

LIVE 실거래 없이 LONG/SHORT 포지션·잔고 케이스를 재현하기 위한 샌드박스.

사용법:
    BALANCE_SANDBOX=yes SANDBOX_SYMBOL=KRW-BTC SANDBOX_QTY=0.0001 SANDBOX_PRICE=135000000 python main.py --live

주의:
    - 샌드박스가 활성화되면 실제 주문이 차단됨
    - 테스트 목적으로만 사용
"""

import os
from typing import Optional, Tuple


class BalanceSandbox:
    """Balance Sandbox 관리자"""

    _instance: Optional["BalanceSandbox"] = None
    _logged: bool = False  # 스팸 방지용 1회 출력 플래그

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self):
        """초기화 (싱글톤이므로 __init__ 대신 사용)"""
        self._enabled = False
        self._symbol: Optional[str] = None
        self._qty: float = 0.0
        self._price: float = 0.0
        self._parse_env()

    def _parse_env(self):
        """환경변수 파싱"""
        sandbox_flag = os.getenv("BALANCE_SANDBOX", "").lower()
        if sandbox_flag != "yes":
            self._enabled = False
            return

        # SANDBOX_SYMBOL 필수
        self._symbol = os.getenv("SANDBOX_SYMBOL", "").strip()
        if not self._symbol:
            print("[SANDBOX][WARN] BALANCE_SANDBOX=yes but SANDBOX_SYMBOL not set. Disabled.")
            self._enabled = False
            return

        # SANDBOX_QTY 파싱
        try:
            self._qty = float(os.getenv("SANDBOX_QTY", "0"))
        except ValueError:
            print(f"[SANDBOX][WARN] Invalid SANDBOX_QTY. Disabled.")
            self._enabled = False
            return

        # SANDBOX_PRICE 파싱
        try:
            self._price = float(os.getenv("SANDBOX_PRICE", "0"))
        except ValueError:
            print(f"[SANDBOX][WARN] Invalid SANDBOX_PRICE. Disabled.")
            self._enabled = False
            return

        if self._price <= 0:
            print(f"[SANDBOX][WARN] SANDBOX_PRICE must be > 0. Disabled.")
            self._enabled = False
            return

        self._enabled = True

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def symbol(self) -> Optional[str]:
        return self._symbol

    @property
    def qty(self) -> float:
        return self._qty

    @property
    def price(self) -> float:
        return self._price

    def log_once(self):
        """샌드박스 상태를 1회만 출력"""
        if self._enabled and not BalanceSandbox._logged:
            print(f"[SANDBOX] enabled symbol={self._symbol} qty={self._qty} price={self._price:,.0f}")
            BalanceSandbox._logged = True

    def get_position_override(self, symbol: str) -> Tuple[bool, float]:
        """
        포지션 조회 시 샌드박스 값 반환

        Args:
            symbol: 조회할 심볼

        Returns:
            (override 여부, 수량)
            - override=True: 샌드박스 수량 사용
            - override=False: 실제 API 호출
        """
        if not self._enabled:
            return False, 0.0

        if symbol == self._symbol:
            self.log_once()
            return True, self._qty

        return False, 0.0

    def get_price_override(self, symbol: str) -> Tuple[bool, float]:
        """
        현재가 조회 시 샌드박스 값 반환

        Args:
            symbol: 조회할 심볼

        Returns:
            (override 여부, 가격)
            - override=True: 샌드박스 가격 사용
            - override=False: 실제 API 호출
        """
        if not self._enabled:
            return False, 0.0

        if symbol == self._symbol:
            self.log_once()
            return True, self._price

        return False, 0.0

    def should_block_order(self) -> bool:
        """
        주문 차단 여부

        샌드박스가 활성화된 상태에서는 실제 주문을 차단해야 함
        """
        return self._enabled


# 싱글톤 접근 함수
def get_sandbox() -> BalanceSandbox:
    """BalanceSandbox 싱글톤 반환"""
    return BalanceSandbox()
