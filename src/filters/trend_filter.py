# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/filters/trend_filter.py

"""
Phase 1: BTC 추세 필터 (하락장 브레이크)

목적:
- BTC가 하락 추세일 때 신규 진입 차단
- 청산(손절/익절/트레일링)은 항상 허용

상태:
- ALLOW: 진입 허용
- BLOCK: 진입 차단
- WARMUP: 재개 조건 확인 중 (히스테리시스)

사용법:
    from src.filters import trend_filter_daily, trend_filter_4h, TrendFilterState

    # LONG 진입 전
    state = trend_filter_daily.evaluate()
    if state != TrendFilterState.ALLOW:
        return  # 진입 차단

    # SHORT 진입 전
    state = trend_filter_4h.evaluate()
    if state != TrendFilterState.ALLOW:
        return  # 진입 차단

환경변수:
    TREND_FILTER_ENABLED: 필터 ON/OFF (기본: true)
    TREND_FILTER_CONFIRM_N: 히스테리시스 확인 횟수 (기본: 2)
    TREND_FILTER_RATIO_THRESHOLD_LONG: LONG용 임계값 (기본: 0.95)
    TREND_FILTER_RATIO_THRESHOLD_SHORT: SHORT용 임계값 (기본: 0.90)
"""

import os
import json
from enum import Enum
from typing import Optional
from pathlib import Path

import pandas as pd

from .ohlcv_cache import ohlcv_cache

# 상태 저장 경로
TREND_FILTER_STATE_DIR = Path("archive/state")


class TrendFilterState(Enum):
    """추세 필터 상태"""
    ALLOW = "allow"      # 진입 허용
    BLOCK = "block"      # 진입 차단
    WARMUP = "warmup"    # 재개 조건 확인 중


class TrendFilter:
    """
    BTC 추세 필터

    MA20 >= MA60 이면 상승 추세로 판단
    히스테리시스: 연속 N회 확인 후 ALLOW
    """

    def __init__(
        self,
        timeframe: str,
        name: str = "",
        ratio_threshold: float = 0.95,
        threshold_env_key: str = None,
        stateless: bool = False,
    ):
        """
        Args:
            timeframe: 봉 타입 (day, minute240 등)
            name: 필터 이름 (로그용)
            ratio_threshold: MA20/MA60 비율 임계값 기본값
            threshold_env_key: 임계값 환경변수 키 (있으면 환경변수 우선)
            stateless: True면 confirm_count/WARMUP/상태파일 로직을 건너뛰고
                       현재봉+직전봉 ratio가 둘 다 임계값 이상이면 즉시 ALLOW,
                       아니면 즉시 BLOCK (TUNING-SHORT-B1: SHORT 필터 심볼별 오염 방지)
        """
        self.timeframe = timeframe
        self.name = name or f"trend_{timeframe}"
        self.stateless = stateless

        # 환경변수에서 설정 로드
        self.enabled = os.getenv("TREND_FILTER_ENABLED", "true").lower() == "true"
        self.confirm_n = int(os.getenv("TREND_FILTER_CONFIRM_N", "2"))

        # 임계값: 환경변수 > 파라미터 기본값
        if threshold_env_key and os.getenv(threshold_env_key):
            self.ratio_threshold = float(os.getenv(threshold_env_key))
        else:
            self.ratio_threshold = ratio_threshold

        # 상태 파일 경로
        self._state_file = TREND_FILTER_STATE_DIR / f"trend_filter_{self.name.lower()}.json"

        # 상태 초기화 후 파일에서 로드
        self._confirm_count = 0
        self._last_state = TrendFilterState.BLOCK
        if not self.stateless:
            self._load_state()
        self._last_ma20 = 0.0
        self._last_ma60 = 0.0
        self._last_ratio = 0.0

    def evaluate(self, symbol: str = "KRW-BTC") -> TrendFilterState:
        """
        추세 판단 + 히스테리시스 적용

        Args:
            symbol: 기준 심볼 (기본: KRW-BTC)

        Returns:
            TrendFilterState: ALLOW/BLOCK/WARMUP
        """
        # 필터 비활성화 시 항상 ALLOW
        if not self.enabled:
            return TrendFilterState.ALLOW

        # OHLCV 데이터 조회 (캐시 적용)
        df = ohlcv_cache.get(symbol, self.timeframe, count=70)

        if df is None or len(df) < 60:
            print(f"[TREND_FILTER] {self.name} data_insufficient symbol={symbol}")
            # 데이터 부족 시 안전하게 BLOCK
            self._last_state = TrendFilterState.BLOCK
            return self._last_state

        # MA 계산
        ma20 = df['close'].rolling(20).mean()
        ma60 = df['close'].rolling(60).mean()

        # 현재 + 직전 봉 체크 (히스테리시스 강화)
        current_ma20 = ma20.iloc[-1]
        current_ma60 = ma60.iloc[-1]
        prev_ma20 = ma20.iloc[-2]
        prev_ma60 = ma60.iloc[-2]

        # 저장 (로그/디버깅용)
        self._last_ma20 = current_ma20
        self._last_ma60 = current_ma60
        self._last_ratio = current_ma20 / current_ma60 if current_ma60 > 0 else 0

        # ratio 기반 상승추세 판단 (임계값 이상이면 허용)
        current_uptrend = self._last_ratio >= self.ratio_threshold
        prev_ratio = prev_ma20 / prev_ma60 if prev_ma60 > 0 else 0
        prev_uptrend = prev_ratio >= self.ratio_threshold

        if self.stateless:
            # TUNING-SHORT-B1: 무상태 평가 - 현재봉+직전봉 ratio 둘 다 임계값
            # 이상이면 ALLOW, 아니면 BLOCK. confirm_count/WARMUP/상태파일 미사용.
            self._last_state = (
                TrendFilterState.ALLOW if (current_uptrend and prev_uptrend) else TrendFilterState.BLOCK
            )

            print(
                f"[TREND_FILTER] {self.name} "
                f"state={self._last_state.value} "
                f"symbol={symbol} "
                f"MA20={current_ma20:,.0f} MA60={current_ma60:,.0f} "
                f"ratio={self._last_ratio:.4f} (threshold={self.ratio_threshold})"
            )

            return self._last_state

        # 상태 판단 + 히스테리시스
        if current_uptrend and prev_uptrend:
            self._confirm_count += 1
            if self._confirm_count >= self.confirm_n:
                self._last_state = TrendFilterState.ALLOW
            else:
                self._last_state = TrendFilterState.WARMUP
        else:
            self._confirm_count = 0
            self._last_state = TrendFilterState.BLOCK

        # 상세 로그
        print(
            f"[TREND_FILTER] {self.name} "
            f"state={self._last_state.value} "
            f"MA20={current_ma20:,.0f} MA60={current_ma60:,.0f} "
            f"ratio={self._last_ratio:.4f} (threshold={self.ratio_threshold}) "
            f"confirm={self._confirm_count}/{self.confirm_n}"
        )

        # 상태 저장 (재시작 시 복원용)
        self._save_state()

        return self._last_state

    def get_state(self) -> TrendFilterState:
        """마지막 평가 상태 반환 (재평가 없이)"""
        return self._last_state

    def get_info(self) -> dict:
        """필터 정보 반환"""
        return {
            "name": self.name,
            "timeframe": self.timeframe,
            "enabled": self.enabled,
            "state": self._last_state.value,
            "ma20": self._last_ma20,
            "ma60": self._last_ma60,
            "ratio": self._last_ratio,
            "confirm_count": self._confirm_count,
            "confirm_n": self.confirm_n,
        }

    def reset(self):
        """상태 초기화"""
        self._confirm_count = 0
        self._last_state = TrendFilterState.BLOCK
        self._save_state()

    def _load_state(self):
        """파일에서 상태 로드 (재시작 시 복원)"""
        try:
            if self._state_file.exists():
                with open(self._state_file, "r") as f:
                    data = json.load(f)
                self._confirm_count = data.get("confirm_count", 0)
                state_str = data.get("state", "block")
                self._last_state = TrendFilterState(state_str)
                print(f"[TREND_FILTER] {self.name} state_loaded confirm={self._confirm_count} state={state_str}")
        except Exception as e:
            print(f"[TREND_FILTER] {self.name} state_load_error: {e}")
            self._confirm_count = 0
            self._last_state = TrendFilterState.BLOCK

    def _save_state(self):
        """상태를 파일로 저장"""
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "confirm_count": self._confirm_count,
                "state": self._last_state.value,
            }
            with open(self._state_file, "w") as f:
                json.dump(data, f)
        except Exception as e:
            print(f"[TREND_FILTER] {self.name} state_save_error: {e}")


# ============================================
# 싱글톤 인스턴스
# ============================================

# LONG용: 일봉 추세 필터 (기본 0.95)
trend_filter_daily = TrendFilter(
    timeframe="day",
    name="LONG_DAILY",
    ratio_threshold=0.95,
    threshold_env_key="TREND_FILTER_RATIO_THRESHOLD_LONG",
)

# SHORT용: 1시간봉 추세 필터 (기본 0.90)
# TUNING-SHORT-B1: 심볼별 오염(다른 심볼의 confirm_count를 이어받는 결함) 방지를 위해
# stateless=True (현재봉+직전봉 ratio 둘 다 임계값 이상이면 즉시 ALLOW, 아니면 즉시 BLOCK)
trend_filter_4h = TrendFilter(
    timeframe="minute60",
    name="SHORT_1H",
    ratio_threshold=0.90,
    threshold_env_key="TREND_FILTER_RATIO_THRESHOLD_SHORT",
    stateless=True,
)
