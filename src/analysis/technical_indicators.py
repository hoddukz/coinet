# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/analysis/technical_indicators.py

"""
POST-7: 기술적 지표 모듈

LONG 진입 판단용 볼린저밴드, 추세 MA 계산.
⚠️ MA 기간은 `LONG_MA_PERIOD`(기본 50)가 정한다 — 코드·로그에 숫자를 적지 않는다.
ohlcv_cache를 활용하여 API 호출 최소화.
"""

from typing import Optional, Dict

import numpy as np
import pandas as pd

from src.filters import ohlcv_cache


def calculate_bollinger_bands(symbol: str, period: int = 20, std_dev: int = 2) -> Optional[Dict]:
    """
    볼린저밴드 계산

    Args:
        symbol: 심볼 (예: KRW-BTC)
        period: 이동평균 기간 (기본 20)
        std_dev: 표준편차 배수 (기본 2)

    Returns:
        dict: {upper, middle, lower, close} 또는 None
    """
    try:
        count = max(period + 10, 30)
        df = ohlcv_cache.get(symbol, "day", count=count)
        if df is None or df.empty or len(df) < period:
            print(f"[TECH_IND] BB 계산 실패: 데이터 부족 ({symbol}, need={period}, got={len(df) if df is not None else 0})")
            return None

        close = df['close']
        middle = close.rolling(window=period).mean()
        std = close.rolling(window=period).std(ddof=0)  # population std (classical BB)

        upper = middle + std_dev * std
        lower = middle - std_dev * std

        latest_close = float(close.iloc[-1])
        latest_upper = float(upper.iloc[-1])
        latest_middle = float(middle.iloc[-1])
        latest_lower = float(lower.iloc[-1])

        return {
            "upper": latest_upper,
            "middle": latest_middle,
            "lower": latest_lower,
            "close": latest_close,
        }
    except Exception as e:
        print(f"[TECH_IND] BB 계산 오류: {e}")
        return None


def calculate_trend_ma(symbol: str, period: int = 200) -> Optional[Dict]:
    """추세 이동평균 계산.

    ⚠️ **호출처 0건** (2026-10-11 확인). `get_long_entry_indicators`가 대신 쓰인다.
       삭제 보류 상태로 남겨둔다.

    Args:
        symbol: 심볼
        period: 이동평균 기간

    Returns:
        dict: {ma, period, close, above_ma} 또는 None
        ※ `period`를 함께 돌려준다 — 호출자가 라벨을 **값에서** 만들게 하기 위해.
          라벨에 숫자를 손으로 적으면 설정과 어긋난다 (2026-10-11에 실제로 어긋났다:
          로그는 "200MA"인데 실제는 50일이었다).
    """
    try:
        df = ohlcv_cache.get(symbol, "day", count=period)
        if df is None or df.empty or len(df) < period:
            print(f"[TECH_IND] {period}MA 계산 실패: 데이터 부족 ({symbol}, need={period}, got={len(df) if df is not None else 0})")
            return None

        close = df['close']
        ma_value = float(close.rolling(window=period).mean().iloc[-1])
        latest_close = float(close.iloc[-1])

        return {
            "ma": ma_value,
            "period": period,
            "close": latest_close,
            "above_ma": latest_close > ma_value,
        }
    except Exception as e:
        print(f"[TECH_IND] {period}MA 계산 오류: {e}")
        return None


def _calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """RSI 계산 (long_track.py와 동일 로직)"""
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50)


def get_momentum_indicators(symbol: str, ma_period: int = 50,
                            vol_ma: int = 20, hi_days: int = 60) -> Optional[Dict]:
    """S3 모멘텀 진입용 지표 (2026-11-06).

    `scripts/strategies_v1.py:S3_Momentum`과 **같은 계산**이어야 한다.
    백테스트와 운영이 다른 값을 쓰면 전진 검증이 무의미해진다.

    S3 진입 조건: 거래량 ≥ 20일평균×2  +  60일 신고가 3% 이내  +  MA50 위
    봉인(2026-10-25)에서 코인만 통과했다. 꼬리 조건(상위10% 20일 ≥ +40%)
    측정 결과 주식은 미달이라 **코인 전용**이다.

    Returns:
        dict: {close, ma, vol, vol_ma, hi, above_ma, vol_ratio, hi_dist, tradable}
              또는 None
    """
    try:
        count = max(ma_period, hi_days, vol_ma) + 10
        df = ohlcv_cache.get(symbol, "day", count=count)
        if df is None or df.empty or len(df) < max(ma_period, hi_days):
            print(f"[TECH_IND] 모멘텀 지표 데이터 부족 ({symbol})")
            return None

        close = df["close"].astype(float)
        vol = df["volume"].astype(float) if "volume" in df else None
        if vol is None:
            print(f"[TECH_IND] 모멘텀 지표: volume 없음 ({symbol})")
            return None

        px = float(close.iloc[-1])
        ma = float(close.rolling(ma_period).mean().iloc[-1])
        v_now = float(vol.iloc[-1])
        v_ma = float(vol.rolling(vol_ma).mean().iloc[-1])
        hi = float(close.rolling(hi_days).max().iloc[-1])

        # 거래정지/무거래 방어 — 백테스트의 `tradable`과 같은 판정.
        # 2026-10-25: 093230이 18개월간 가격이 얼어 "상향돌파" 오신호를 냈다
        recent_v = float(vol.tail(vol_ma).sum())
        recent_move = float(close.pct_change().abs().tail(vol_ma).sum())
        tradable = recent_v > 0 and recent_move > 1e-9

        if not all(map(lambda x: x == x and x not in (None,), (px, ma, v_ma, hi))):
            return None
        if ma <= 0 or v_ma <= 0 or hi <= 0:
            return None

        return {
            "close": px, "ma": ma, "ma_period": ma_period,
            "vol": v_now, "vol_ma": v_ma, "hi": hi,
            "above_ma": px > ma,
            "vol_ratio": v_now / v_ma,
            "hi_dist": (hi - px) / hi,
            "tradable": tradable,
        }
    except Exception as e:
        print(f"[TECH_IND] 모멘텀 지표 오류 ({symbol}): {e}")
        return None


def get_long_entry_indicators(symbol: str, ma_period: int = 50) -> Optional[Dict]:
    """
    LONG 진입 판단용 통합 지표

    RSI + BB + MA 를 한 번에 조회하여 confluence 여부 판단.

    Args:
        symbol: 심볼
        ma_period: 이동평균 기간 (기본 50, 환경변수 LONG_MA_PERIOD)

    Returns:
        dict: {rsi, bb, ma_trend, confluence, change_24h} 또는 None
             ma_trend = {ma, period, close, above_ma}
    """
    try:
        count = max(ma_period, 30)
        df = ohlcv_cache.get(symbol, "day", count=count)
        if df is None or df.empty:
            print(f"[TECH_IND] 통합 지표 조회 실패: 데이터 없음 ({symbol})")
            return None

        close = df['close']
        latest_close = float(close.iloc[-1])

        # RSI (14일)
        rsi_series = _calculate_rsi(close, period=14)
        rsi_value = float(rsi_series.iloc[-1])

        # 최근 2일 RSI (DCA 중단 조건용)
        rsi_prev = float(rsi_series.iloc[-2]) if len(rsi_series) >= 2 else None

        # 24h 변화율 (crash guard용)
        change_24h = None
        if len(df) >= 2:
            prev_close = float(close.iloc[-2])
            if prev_close > 0:
                change_24h = (latest_close - prev_close) / prev_close

        # BB (20일)
        bb_data = None
        if len(df) >= 20:
            bb_period = 20
            middle = close.rolling(window=bb_period).mean()
            std = close.rolling(window=bb_period).std(ddof=0)  # population std
            bb_lower = float((middle - 2 * std).iloc[-1])
            bb_upper = float((middle + 2 * std).iloc[-1])
            bb_middle = float(middle.iloc[-1])
            bb_data = {
                "upper": bb_upper,
                "middle": bb_middle,
                "lower": bb_lower,
                "close": latest_close,
            }

        # 추세 MA (기간 = ma_period, LONG_MA_PERIOD가 정한다)
        ma_trend_data = None
        above_ma = None
        if len(df) >= ma_period:
            ma_value = float(close.rolling(window=ma_period).mean().iloc[-1])
            above_ma = latest_close > ma_value
            ma_trend_data = {
                "ma": ma_value,
                "period": ma_period,   # ← 라벨을 값에서 만들기 위해 함께 돌려준다
                "close": latest_close,
                "above_ma": above_ma,
            }
        else:
            print(f"[TECH_IND] {ma_period}MA 계산 실패: 데이터 부족 ({symbol}, need={ma_period}, got={len(df)})")

        # Confluence 판단: BB 하단 ±2% 이내 + MA 위
        near_bb_lower = False
        if bb_data and bb_data["lower"] > 0:
            distance_pct = abs(latest_close - bb_data["lower"]) / bb_data["lower"]
            near_bb_lower = distance_pct <= 0.02

        confluence = (
            bb_data is not None
            and ma_trend_data is not None
            and near_bb_lower
            and above_ma
        )

        return {
            "rsi": rsi_value,
            "rsi_prev": rsi_prev,
            "bb": bb_data,
            "ma_trend": ma_trend_data,
            "near_bb_lower": near_bb_lower,
            "above_ma": above_ma,
            "confluence": confluence,
            "close": latest_close,
            "change_24h": change_24h,
        }
    except Exception as e:
        print(f"[TECH_IND] 통합 지표 조회 오류: {e}")
        return None
