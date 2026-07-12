# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/kis_long_track.py
"""
KIS(국내주식) LONG 트랙 v0 전략

기존 src/strategies/long_track.py(코인 LONG, pyupbit ohlcv_cache 결합 + DCA/분할익절 등
다수 기능 포함)를 수정하지 않고, KIS_EXPANSION-MASTER-R01 W1-3 범위(v0)에 맞춘
경량 신규 구현이다.

진입 (3조건 동시 충족):
1. RSI(14, 일봉) < KIS_LONG_BUY_RSI (기본 40)
2. 종가가 볼린저밴드(20, 2std) 하단 ±KIS_LONG_BB_PROXIMITY_PCT 이내 (기본 2%)
3. 종가 > KIS_LONG_MA_PERIOD(기본 100)일 이동평균

청산 (우선순위: SL > TP > RSI 과열):
- 손절: KIS_LONG_SL_PCT (기본 0.05 = -5%)
- 익절: KIS_LONG_TP_PCT (기본 0.10 = +10%)
- RSI 과열: RSI > KIS_LONG_SELL_RSI (기본 70)

v0 범위 밖(하지 않음): 물타기/DCA, 심볼당 복수 포지션, AI 판단 결합, 트레일링/분할익절.
지표 계산은 src/analysis/technical_indicators.py와 동일한 수식(단순 rolling
mean/population std RSI)을 사용하되, 그 모듈은 pyupbit 전용 ohlcv_cache에
결합되어 있어 재사용하지 않고 KIS 어댑터가 반환한 DataFrame을 직접 받는
독립 함수로 재구현했다.
"""

import os
from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional

import numpy as np
import pandas as pd

RSI_PERIOD = 14
BB_PERIOD = 20
BB_STD_DEV = 2


class KISLongAction(Enum):
    """KIS LONG 트랙 판단 액션"""
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    SKIP = "SKIP"


@dataclass
class KISLongDecision:
    """KIS LONG 트랙 판단 결과 (진입/청산 공용)"""
    action: KISLongAction
    reason: str
    symbol: str = ""
    amount_krw: float = 0.0  # BUY 시 주문 금액
    quantity: float = 0.0    # SELL 시 매도 수량
    rsi: Optional[float] = None
    profit_pct: Optional[float] = None


# ──────────────────────────────────────────────
# 지표 계산 (순수 함수 - DataFrame 입력, KIS/코인 무관)
# ──────────────────────────────────────────────


def _calc_rsi(close: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    """RSI 계산 (src/analysis/technical_indicators.py와 동일 수식)"""
    delta = close.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50)


def compute_indicators(df: Optional[pd.DataFrame], ma_period: int) -> Optional[Dict]:
    """
    RSI/BB/MA 통합 지표 계산

    Args:
        df: OHLCV DataFrame (KISAdapter.get_ohlcv() 반환 형식, close 컬럼 필수)
        ma_period: 이동평균 기간

    Returns:
        dict: {rsi, bb_upper, bb_middle, bb_lower, ma, close} 또는 None(데이터 부족)
    """
    if df is None or df.empty:
        return None

    required = max(ma_period, BB_PERIOD, RSI_PERIOD + 1)
    if len(df) < required:
        return None

    close = df["close"]

    rsi_series = _calc_rsi(close, period=RSI_PERIOD)
    rsi = float(rsi_series.iloc[-1])

    middle = close.rolling(window=BB_PERIOD).mean()
    std = close.rolling(window=BB_PERIOD).std(ddof=0)  # population std (classical BB)
    bb_upper = float((middle + BB_STD_DEV * std).iloc[-1])
    bb_middle = float(middle.iloc[-1])
    bb_lower = float((middle - BB_STD_DEV * std).iloc[-1])

    ma = float(close.rolling(window=ma_period).mean().iloc[-1])
    latest_close = float(close.iloc[-1])

    return {
        "rsi": rsi,
        "bb_upper": bb_upper,
        "bb_middle": bb_middle,
        "bb_lower": bb_lower,
        "ma": ma,
        "close": latest_close,
    }


# ──────────────────────────────────────────────
# 전략
# ──────────────────────────────────────────────


class KISLongTrackStrategy:
    """KIS LONG 트랙 v0 전략 (심볼당 1포지션, DCA 없음)"""

    def __init__(self):
        self.buy_rsi = self._parse_float(os.getenv("KIS_LONG_BUY_RSI", "40"), 40)
        self.bb_proximity_pct = self._parse_float(
            os.getenv("KIS_LONG_BB_PROXIMITY_PCT", "0.02"), 0.02
        )
        self.ma_period = int(self._parse_float(os.getenv("KIS_LONG_MA_PERIOD", "100"), 100))

        self.sl_pct = self._parse_float(os.getenv("KIS_LONG_SL_PCT", "0.05"), 0.05)
        self.tp_pct = self._parse_float(os.getenv("KIS_LONG_TP_PCT", "0.10"), 0.10)
        self.sell_rsi = self._parse_float(os.getenv("KIS_LONG_SELL_RSI", "70"), 70)

        # v0: 주문 금액(1회 진입 금액) - 워크오더에 명시되지 않아 코인 LONG_ORDER_KRW와
        # 동일한 성격의 신규 env로 도입 (기본값은 KIS_INITIAL_BALANCE 500,000원의 20% 수준)
        self.order_krw = self._parse_float(os.getenv("KIS_LONG_ORDER_KRW", "100000"), 100000)

    @staticmethod
    def _parse_float(value: str, default: float) -> float:
        try:
            if value is None or value == "":
                return default
            return float(value)
        except (ValueError, TypeError):
            return default

    def required_ohlcv_count(self) -> int:
        """지표 계산에 필요한 최소 일봉 개수(여유분 포함)"""
        return max(self.ma_period, BB_PERIOD, RSI_PERIOD + 1) + 10

    def evaluate_entry(self, symbol: str, df: Optional[pd.DataFrame]) -> KISLongDecision:
        """
        진입 평가 (RSI < buy_rsi AND BB 하단 근접 AND 종가 > MA 동시 충족 시 BUY)
        """
        indicators = compute_indicators(df, self.ma_period)
        if indicators is None:
            return KISLongDecision(
                action=KISLongAction.SKIP,
                reason="데이터 부족 (RSI/BB/MA 계산 불가)",
                symbol=symbol,
            )

        rsi = indicators["rsi"]
        close = indicators["close"]
        bb_lower = indicators["bb_lower"]
        ma = indicators["ma"]

        rsi_ok = rsi < self.buy_rsi

        near_bb_lower = False
        if bb_lower > 0:
            distance_pct = abs(close - bb_lower) / bb_lower
            near_bb_lower = distance_pct <= self.bb_proximity_pct

        above_ma = close > ma

        print(
            f"[KIS_LONG][ENTRY_CHECK] symbol={symbol} RSI={rsi:.1f}(<{self.buy_rsi}:{rsi_ok}) "
            f"close={close:,.0f} BB_lower={bb_lower:,.0f}(near:{near_bb_lower}) "
            f"MA{self.ma_period}={ma:,.0f}(above:{above_ma})"
        )

        if not (rsi_ok and near_bb_lower and above_ma):
            reasons = []
            if not rsi_ok:
                reasons.append(f"RSI={rsi:.1f}>={self.buy_rsi}")
            if not near_bb_lower:
                reasons.append(f"BB하단 미근접(close={close:,.0f}, lower={bb_lower:,.0f})")
            if not above_ma:
                reasons.append(f"MA{self.ma_period} 하회(close={close:,.0f}, ma={ma:,.0f})")
            return KISLongDecision(
                action=KISLongAction.HOLD,
                reason="조건 미충족: " + ", ".join(reasons),
                symbol=symbol,
                rsi=rsi,
            )

        return KISLongDecision(
            action=KISLongAction.BUY,
            reason=(
                f"confluence (RSI={rsi:.1f}<{self.buy_rsi}, BB하단±"
                f"{self.bb_proximity_pct*100:.0f}%✓, MA{self.ma_period}↑)"
            ),
            symbol=symbol,
            amount_krw=self.order_krw,
            rsi=rsi,
        )

    def evaluate_exit(
        self,
        symbol: str,
        position: dict,
        current_price: float,
        rsi: Optional[float] = None,
    ) -> KISLongDecision:
        """
        청산 평가 (SL > TP > RSI 과열 순으로 체크)

        Args:
            symbol: 종목코드
            position: kis_long_state의 포지션 dict (entry_price, quantity 포함)
            current_price: 현재가
            rsi: 최신 RSI (None이면 RSI 과열 조건은 건너뜀)
        """
        entry_price = position.get("entry_price", 0)
        quantity = position.get("quantity", 0)

        if entry_price <= 0 or quantity <= 0 or current_price <= 0:
            return KISLongDecision(
                action=KISLongAction.SKIP,
                reason="invalid_position_or_price",
                symbol=symbol,
            )

        profit_pct = (current_price - entry_price) / entry_price

        if profit_pct <= -self.sl_pct:
            return KISLongDecision(
                action=KISLongAction.SELL,
                reason=f"stop_loss ({profit_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%)",
                symbol=symbol,
                quantity=quantity,
                rsi=rsi,
                profit_pct=profit_pct,
            )

        if profit_pct >= self.tp_pct:
            return KISLongDecision(
                action=KISLongAction.SELL,
                reason=f"take_profit ({profit_pct*100:.2f}% >= +{self.tp_pct*100:.1f}%)",
                symbol=symbol,
                quantity=quantity,
                rsi=rsi,
                profit_pct=profit_pct,
            )

        if rsi is not None and rsi > self.sell_rsi:
            return KISLongDecision(
                action=KISLongAction.SELL,
                reason=f"rsi_overbought (RSI={rsi:.1f} > {self.sell_rsi})",
                symbol=symbol,
                quantity=quantity,
                rsi=rsi,
                profit_pct=profit_pct,
            )

        return KISLongDecision(
            action=KISLongAction.HOLD,
            reason=f"조건 미충족 (profit={profit_pct*100:+.2f}%)",
            symbol=symbol,
            quantity=quantity,
            rsi=rsi,
            profit_pct=profit_pct,
        )


_kis_long_strategy: Optional[KISLongTrackStrategy] = None


def get_kis_long_strategy() -> KISLongTrackStrategy:
    """KISLongTrackStrategy 싱글톤 반환"""
    global _kis_long_strategy
    if _kis_long_strategy is None:
        _kis_long_strategy = KISLongTrackStrategy()
    return _kis_long_strategy
