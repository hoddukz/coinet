# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/long_track.py

"""
LONG Track 전략 (P1-526)

역할:
- LONG 트랙의 매수 트리거 평가
- 예산 계산 (LONG 30%)
- 규칙 기반 매수 (LLM 미사용)
- 익절/손절은 후속 단계 (placeholder만)

매수 조건:
1. RSI(1D) <= LONG_BUY_RSI_THRESHOLD (기본 35)
2. 마지막 매수 후 LONG_BUY_COOLDOWN_HOURS 경과
3. LONG 예산 잔여 > LONG_ORDER_KRW
4. LONG_TRACK_ENABLED=true
"""

import os
from typing import Optional, Dict, Any, Tuple
from dataclasses import dataclass
from enum import Enum

import numpy as np
import pandas as pd
import pyupbit

from src.state.long_state import get_long_state_manager


class LongAction(Enum):
    """LONG 트랙 액션"""
    BUY = "BUY"
    HOLD = "HOLD"
    SKIP = "SKIP"


@dataclass
class LongDecision:
    """LONG 트랙 판단 결과"""
    action: LongAction
    reason: str
    symbol: str = ""
    amount_krw: float = 0
    rsi_1d: float = 0
    budget_available: float = 0


class LongTrackStrategy:
    """LONG 트랙 전략"""

    def __init__(self):
        """환경변수에서 설정 로드"""
        self.enabled = self._parse_bool(os.getenv("LONG_TRACK_ENABLED", "false"))
        self.symbols = self._parse_symbols(os.getenv("LONG_SYMBOLS", "KRW-BTC"))
        self.order_krw = self._parse_float(os.getenv("LONG_ORDER_KRW", "10000"), 10000)
        self.rsi_threshold = self._parse_float(os.getenv("LONG_BUY_RSI_THRESHOLD", "35"), 35)
        self.cooldown_hours = self._parse_float(os.getenv("LONG_BUY_COOLDOWN_HOURS", "24"), 24)

        # P1-535: 익절 설정
        self.take_profit_rate = self._parse_float(os.getenv("LONG_TAKE_PROFIT_RATE", "0.20"), 0.20)

        # 포트폴리오 비율
        self.reserve_ratio = self._parse_float(os.getenv("RESERVE_RATIO", "0.30"), 0.30)
        self.short_ratio = self._parse_float(os.getenv("SHORT_TRACK_RATIO", "0.40"), 0.40)
        self.long_ratio = self._parse_float(os.getenv("LONG_TRACK_RATIO", "0.30"), 0.30)

        self.state_manager = get_long_state_manager()

    def _parse_bool(self, value: str) -> bool:
        """문자열을 bool로 파싱"""
        return value.lower() in ("true", "1", "yes", "on")

    def _parse_float(self, value: str, default: float) -> float:
        """문자열을 float로 파싱"""
        try:
            return float(value)
        except (ValueError, TypeError):
            return default

    def _parse_symbols(self, value: str) -> list:
        """심볼 리스트 파싱"""
        if not value:
            return ["KRW-BTC"]
        return [s.strip() for s in value.split(",") if s.strip()]

    def is_enabled(self) -> bool:
        """LONG 트랙 활성화 여부"""
        return self.enabled

    def calculate_budgets(self, total_krw: float) -> Dict[str, float]:
        """
        전체 자산에서 트랙별 예산 계산

        Args:
            total_krw: 총 자산 (원화 + 보유 코인 평가액)

        Returns:
            dict: {reserve, short_budget, long_budget}
        """
        reserve = total_krw * self.reserve_ratio
        short_budget = total_krw * self.short_ratio
        long_budget = total_krw * self.long_ratio

        return {
            "total": total_krw,
            "reserve": reserve,
            "short_budget": short_budget,
            "long_budget": long_budget,
        }

    def calculate_long_available(
        self,
        total_krw: float,
        long_exposure_krw: float = 0,
    ) -> float:
        """
        LONG 트랙 가용 예산 계산

        Args:
            total_krw: 총 자산
            long_exposure_krw: 현재 LONG 트랙 노출 (LONG 포지션 평가액)

        Returns:
            float: LONG 트랙 가용 예산 (KRW)
        """
        budgets = self.calculate_budgets(total_krw)
        long_budget = budgets["long_budget"]
        available = max(0, long_budget - long_exposure_krw)
        return available

    def get_rsi_1d(self, symbol: str) -> Optional[float]:
        """
        1일봉 RSI 조회

        Args:
            symbol: 심볼 (예: KRW-BTC)

        Returns:
            float: RSI 값 (None이면 조회 실패)
        """
        try:
            # pyupbit에서 일봉 데이터 수집
            df = pyupbit.get_ohlcv(
                ticker=symbol,
                interval="day",
                count=30,  # RSI 계산에 충분한 기간
            )

            if df is None or df.empty:
                print(f"[LONG] RSI 1D 조회 실패: 데이터 없음 ({symbol})")
                return None

            # RSI 계산
            rsi = self._calculate_rsi(df['close'], period=14)
            latest_rsi = float(rsi.iloc[-1])

            return latest_rsi

        except Exception as e:
            print(f"[LONG] RSI 1D 조회 실패: {e}")
            return None

    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> pd.Series:
        """RSI 계산"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()

        rs = gain / loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))

        return rsi.fillna(50)

    def evaluate(
        self,
        symbol: str,
        total_krw: float,
        long_exposure_krw: float = 0,
        dry_run: bool = True,
    ) -> LongDecision:
        """
        LONG 트랙 매수 평가

        Args:
            symbol: 심볼
            total_krw: 총 자산
            long_exposure_krw: 현재 LONG 노출
            dry_run: DRY RUN 모드 여부

        Returns:
            LongDecision: 판단 결과
        """
        # 1. LONG 트랙 비활성화 체크
        if not self.enabled:
            return LongDecision(
                action=LongAction.SKIP,
                reason="LONG_TRACK_ENABLED=false",
                symbol=symbol,
            )

        # 2. 심볼 체크
        if symbol not in self.symbols:
            return LongDecision(
                action=LongAction.SKIP,
                reason=f"심볼 미지원 ({symbol} not in {self.symbols})",
                symbol=symbol,
            )

        # 3. 예산 체크
        available = self.calculate_long_available(total_krw, long_exposure_krw)
        if available < self.order_krw:
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"예산 부족 (가용: {available:,.0f} < 주문: {self.order_krw:,.0f})",
                symbol=symbol,
                budget_available=available,
            )

        # 4. 쿨다운 체크
        can_buy, cooldown_reason, remaining = self.state_manager.can_buy(
            symbol, int(self.cooldown_hours)
        )
        if not can_buy:
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"쿨다운: {cooldown_reason}",
                symbol=symbol,
                budget_available=available,
            )

        # 5. RSI 조회
        rsi_1d = self.get_rsi_1d(symbol)
        if rsi_1d is None:
            return LongDecision(
                action=LongAction.HOLD,
                reason="RSI 1D 조회 실패",
                symbol=symbol,
                budget_available=available,
            )

        # 6. RSI 트리거 체크
        if rsi_1d > self.rsi_threshold:
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"RSI 트리거 미충족 (RSI={rsi_1d:.1f} > {self.rsi_threshold})",
                symbol=symbol,
                rsi_1d=rsi_1d,
                budget_available=available,
            )

        # 7. 모든 조건 충족 → BUY
        return LongDecision(
            action=LongAction.BUY,
            reason=f"RSI 트리거 충족 (RSI={rsi_1d:.1f} <= {self.rsi_threshold})",
            symbol=symbol,
            amount_krw=self.order_krw,
            rsi_1d=rsi_1d,
            budget_available=available,
        )

    def record_buy(self, symbol: str, price: float, reason: str):
        """매수 기록"""
        self.state_manager.record_buy(
            symbol=symbol,
            price=price,
            reason=reason,
            amount_krw=self.order_krw,
        )

    # ========================================
    # 익절/손절 placeholder (후속 구현)
    # ========================================

    def should_take_profit(
        self,
        symbol: str,
        entry_price: float,
        current_price: float,
        quantity: float,
    ) -> Tuple[bool, float, str]:
        """
        익절 판단 (P1-527에서 구현)

        Args:
            symbol: 심볼
            entry_price: 진입가
            current_price: 현재가
            quantity: 보유 수량

        Returns:
            tuple: (should_sell: bool, sell_quantity: float, reason: str)
        """
        # TODO: P1-527에서 구현
        # 예정 로직:
        # - 평균가 +15% → 30% 매도
        # - 평균가 +30% → 추가 30% 매도
        return False, 0, "익절 미구현 (P1-527)"

    def should_stop_loss(
        self,
        symbol: str,
        entry_price: float,
        current_price: float,
        quantity: float,
    ) -> Tuple[bool, float, str]:
        """
        손절 판단 (P1-527에서 구현)

        Args:
            symbol: 심볼
            entry_price: 진입가
            current_price: 현재가
            quantity: 보유 수량

        Returns:
            tuple: (should_sell: bool, sell_quantity: float, reason: str)
        """
        # TODO: P1-527에서 구현
        # 장기 트랙은 손절 없이 보유가 기본
        return False, 0, "손절 미구현 (P1-527)"

    def check_take_profit(
        self,
        symbol: str,
        entry_price: float,
        current_price: float,
        quantity: float,
    ) -> Tuple[bool, float, str]:
        """
        P1-535: LONG 익절 판단

        Args:
            symbol: 심볼
            entry_price: 평균 매수가
            current_price: 현재가
            quantity: 보유 수량

        Returns:
            tuple: (should_sell: bool, sell_quantity: float, reason: str)
        """
        if entry_price <= 0 or current_price <= 0:
            return False, 0, "가격 정보 없음"

        profit_pct = (current_price - entry_price) / entry_price
        target_pct = self.take_profit_rate

        if profit_pct >= target_pct:
            return True, quantity, f"익절 목표 달성 (+{profit_pct*100:.1f}% >= +{target_pct*100:.0f}%)"

        return False, 0, f"목표 미달 (+{profit_pct*100:.1f}% < +{target_pct*100:.0f}%)"

    def print_status(self, symbol: str, total_krw: float, long_exposure_krw: float = 0):
        """LONG 트랙 상태 출력"""
        budgets = self.calculate_budgets(total_krw)
        available = self.calculate_long_available(total_krw, long_exposure_krw)

        # P1-534: 기본값 정의 (변경 여부 표시용)
        DEFAULT_ORDER_KRW = 10000
        DEFAULT_RSI_THRESHOLD = 35
        DEFAULT_COOLDOWN_HOURS = 24
        DEFAULT_TAKE_PROFIT_RATE = 0.20  # P1-535

        def mark_if_changed(current, default):
            return " ⚠️ (변경됨)" if current != default else ""

        print("\n" + "=" * 50)
        print("[LONG TRACK STATUS]")
        print("=" * 50)
        print(f"  enabled: {self.enabled}")
        print(f"  symbols: {self.symbols}")
        print(f"  order_krw: {self.order_krw:,.0f}{mark_if_changed(self.order_krw, DEFAULT_ORDER_KRW)}")
        print(f"  rsi_threshold(1D): {self.rsi_threshold}{mark_if_changed(self.rsi_threshold, DEFAULT_RSI_THRESHOLD)}")
        print(f"  cooldown_hours: {self.cooldown_hours}{mark_if_changed(self.cooldown_hours, DEFAULT_COOLDOWN_HOURS)}")
        print(f"  take_profit_rate: {self.take_profit_rate*100:.0f}%{mark_if_changed(self.take_profit_rate, DEFAULT_TAKE_PROFIT_RATE)}")
        print()
        print(f"  총 자산: {total_krw:,.0f}")
        print(f"  RESERVE (30%): {budgets['reserve']:,.0f}")
        print(f"  SHORT (40%): {budgets['short_budget']:,.0f}")
        print(f"  LONG (30%): {budgets['long_budget']:,.0f}")
        print(f"  LONG 노출: {long_exposure_krw:,.0f}")
        print(f"  LONG 가용: {available:,.0f}")

        # 쿨다운 상태
        can_buy, reason, remaining = self.state_manager.can_buy(symbol, int(self.cooldown_hours))
        print(f"  쿨다운: {reason}")
        print("=" * 50)


# 싱글톤 인스턴스
_long_strategy: Optional[LongTrackStrategy] = None


def get_long_strategy() -> LongTrackStrategy:
    """LongTrackStrategy 싱글톤 반환"""
    global _long_strategy
    if _long_strategy is None:
        _long_strategy = LongTrackStrategy()
    return _long_strategy
