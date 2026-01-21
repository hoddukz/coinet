# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/budget_manager.py

"""
Budget Manager - 자산 할당 방화벽
- 4:3:3 포트폴리오 구조 강제
- 숏 트랙(40%)만 봇이 접근 가능
- 나머지 60%는 "없는 돈"으로 처리
"""

import os
from typing import Dict, Optional
from dataclasses import dataclass

try:
    import pyupbit
except ImportError:
    pyupbit = None

from config import PORTFOLIO_ALLOCATION, SHORT_TRACK_SYMBOLS, get_min_buy_order_krw


@dataclass
class BudgetAllocation:
    """예산 배분 결과"""
    total_balance: float          # 전체 KRW 잔고
    short_track_budget: float     # 숏 트랙 예산 (40%)
    long_track_budget: float      # 롱 트랙 예산 (30%)
    reserve_budget: float         # 예비금 (30%)
    btc_budget: float             # BTC 예산 (숏의 60%)
    eth_budget: float             # ETH 예산 (숏의 40%)

    def __str__(self):
        return f"""
💼 자산 배분 현황
{'='*40}
전체 잔고: {self.total_balance:,.0f}원

📊 포트폴리오:
  숏 트랙 (40%): {self.short_track_budget:,.0f}원
    ├─ BTC (60%): {self.btc_budget:,.0f}원
    └─ ETH (40%): {self.eth_budget:,.0f}원
  롱 트랙 (30%): {self.long_track_budget:,.0f}원 (대기)
  예비금 (30%): {self.reserve_budget:,.0f}원 (잠금)
{'='*40}
"""


class BudgetManager:
    """
    자산 할당 관리자

    핵심 기능:
    - 전체 잔고의 40%만 숏 트랙에 할당
    - 숏 트랙 내 BTC 60%, ETH 40% 배분
    - 나머지 60%는 접근 불가 (방화벽)
    """

    def __init__(
        self,
        access_key: str = None,
        secret_key: str = None,
        dry_run: bool = True,
        initial_balance: float = 500000,  # 드라이런용
    ):
        self.access_key = access_key or os.getenv("UPBIT_ACCESS_KEY")
        self.secret_key = secret_key or os.getenv("UPBIT_SECRET_KEY")
        self.dry_run = dry_run
        self.initial_balance = initial_balance

        # 업비트 연결
        self.upbit = None
        if not dry_run and pyupbit and self.access_key and self.secret_key:
            self.upbit = pyupbit.Upbit(self.access_key, self.secret_key)

        # 포지션 추적 (심볼별 투입 금액)
        self.invested: Dict[str, float] = {
            'KRW-BTC': 0,
            'KRW-ETH': 0,
        }

    def get_total_balance(self) -> float:
        """전체 KRW 잔고 조회 (현금만)"""
        if self.dry_run:
            # 드라이런: 투입 금액 차감
            total_invested = sum(self.invested.values())
            return self.initial_balance - total_invested

        if self.upbit:
            try:
                krw = self.upbit.get_balance("KRW")
                return float(krw) if krw else 0
            except Exception as e:
                print(f"[BudgetManager] 잔고 조회 실패: {e}")
                return 0
        return 0

    def get_effective_total(self) -> float:
        """총 자산 (현금 + 투자금)"""
        krw = self.get_total_balance()
        total_invested = sum(self.invested.values())
        return krw + total_invested

    def get_allocation(self) -> BudgetAllocation:
        """현재 자산 배분 계산 (초기 자산 기준)"""
        # 핵심: 배분은 항상 초기 자산 기준으로 계산
        # 이래야 4:3:3 비율이 유지됨
        if self.dry_run:
            total = self.initial_balance
        else:
            total = self.get_effective_total()

        # 4:3:3 배분
        short_budget = total * PORTFOLIO_ALLOCATION['short']
        long_budget = total * PORTFOLIO_ALLOCATION['long']
        reserve_budget = total * PORTFOLIO_ALLOCATION['reserve']

        # 숏 트랙 내 BTC/ETH 배분
        btc_budget = short_budget * SHORT_TRACK_SYMBOLS['KRW-BTC']['allocation']
        eth_budget = short_budget * SHORT_TRACK_SYMBOLS['KRW-ETH']['allocation']

        return BudgetAllocation(
            total_balance=total,
            short_track_budget=short_budget,
            long_track_budget=long_budget,
            reserve_budget=reserve_budget,
            btc_budget=btc_budget,
            eth_budget=eth_budget,
        )

    def get_available_budget(self, symbol: str) -> float:
        """
        특정 코인에 투입 가능한 예산 반환

        핵심: 이미 투입된 금액을 빼고 남은 예산만 반환
        """
        allocation = self.get_allocation()

        if symbol == 'KRW-BTC':
            max_budget = allocation.btc_budget
        elif symbol == 'KRW-ETH':
            max_budget = allocation.eth_budget
        else:
            return 0  # 허용되지 않은 코인

        # 이미 투입된 금액 차감
        already_invested = self.invested.get(symbol, 0)
        available = max_budget - already_invested

        return max(0, available)

    def can_buy(self, symbol: str, amount: float) -> tuple[bool, str]:
        """
        매수 가능 여부 확인 (방화벽)

        Returns:
            (가능 여부, 사유)
        """
        if symbol not in SHORT_TRACK_SYMBOLS:
            return False, f"허용되지 않은 코인: {symbol}"

        available = self.get_available_budget(symbol)

        if amount > available:
            return False, f"예산 초과: 요청 {amount:,.0f}원 > 가용 {available:,.0f}원"

        min_order = get_min_buy_order_krw()
        if amount < min_order:
            return False, f"최소 주문 금액 미달: {amount:,.0f}원 < {min_order:,.0f}원"

        return True, "매수 가능"

    def record_buy(self, symbol: str, amount: float):
        """매수 기록 (투입 금액 추적)"""
        if symbol in self.invested:
            self.invested[symbol] += amount
            print(f"[BudgetManager] {symbol} 매수 기록: +{amount:,.0f}원 (총 {self.invested[symbol]:,.0f}원)")

    def record_sell(self, symbol: str, amount: float):
        """매도 기록 (투입 금액 회수)"""
        if symbol in self.invested:
            self.invested[symbol] = max(0, self.invested[symbol] - amount)
            print(f"[BudgetManager] {symbol} 매도 기록: -{amount:,.0f}원 (총 {self.invested[symbol]:,.0f}원)")

    def get_position_value(self, symbol: str) -> float:
        """특정 코인 현재 포지션 가치 조회"""
        if self.dry_run:
            return self.invested.get(symbol, 0)

        if self.upbit:
            try:
                coin = symbol.replace('KRW-', '')
                balance = self.upbit.get_balance(coin)
                price = pyupbit.get_current_price(symbol)
                if balance and price:
                    return float(balance) * float(price)
            except Exception as e:
                print(f"[BudgetManager] 포지션 조회 실패: {e}")
        return 0

    def print_status(self):
        """현재 상태 출력"""
        allocation = self.get_allocation()
        print(allocation)

        print("📈 현재 포지션:")
        for symbol, invested in self.invested.items():
            available = self.get_available_budget(symbol)
            print(f"  {symbol}: 투입 {invested:,.0f}원 / 가용 {available:,.0f}원")

    def reset(self):
        """포지션 초기화 (테스트용)"""
        self.invested = {'KRW-BTC': 0, 'KRW-ETH': 0}


# 테스트
if __name__ == '__main__':
    # 드라이런 모드로 테스트
    bm = BudgetManager(dry_run=True, initial_balance=500000)

    print("=" * 50)
    print("🧪 Budget Manager 테스트")
    print("=" * 50)

    # 초기 상태
    bm.print_status()

    # BTC 매수 시도
    print("\n📌 BTC 10만원 매수 시도...")
    can_buy, reason = bm.can_buy('KRW-BTC', 100000)
    print(f"  결과: {can_buy} - {reason}")

    if can_buy:
        bm.record_buy('KRW-BTC', 100000)

    # ETH 매수 시도
    print("\n📌 ETH 5만원 매수 시도...")
    can_buy, reason = bm.can_buy('KRW-ETH', 50000)
    print(f"  결과: {can_buy} - {reason}")

    if can_buy:
        bm.record_buy('KRW-ETH', 50000)

    # 예산 초과 매수 시도
    print("\n📌 BTC 5만원 추가 매수 시도 (예산 초과)...")
    can_buy, reason = bm.can_buy('KRW-BTC', 50000)
    print(f"  결과: {can_buy} - {reason}")

    # SOL 매수 시도 (제외 코인)
    print("\n📌 SOL 5만원 매수 시도 (제외 코인)...")
    can_buy, reason = bm.can_buy('KRW-SOL', 50000)
    print(f"  결과: {can_buy} - {reason}")

    # 최종 상태
    print("\n" + "=" * 50)
    print("📊 최종 상태")
    print("=" * 50)
    bm.print_status()
