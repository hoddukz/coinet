# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/filters/ohlcv_cache.py

"""
Phase 1: 사이클 단위 OHLCV 캐시

목적:
- 동일 사이클 내 API 중복 호출 방지
- 데이터 일관성 보장 (같은 사이클에서 같은 데이터 사용)

사용법:
    from src.filters import ohlcv_cache

    # 사이클 시작 시 초기화
    ohlcv_cache.set_cycle("2024-01-01T12:00:00")

    # 데이터 조회 (캐시 자동 적용)
    df = ohlcv_cache.get("KRW-BTC", "day", count=60)
"""

import os
from datetime import datetime
from typing import Dict, Optional

import pandas as pd
import pyupbit


class OHLCVCache:
    """사이클 단위 OHLCV 캐시 (데이터 일관성 보장)"""

    def __init__(self):
        self._cache: Dict[str, pd.DataFrame] = {}
        self._cycle_id: Optional[str] = None
        self._hit_count = 0
        self._miss_count = 0

    def set_cycle(self, cycle_id: str = None):
        """
        새 사이클 시작 시 캐시 초기화

        Args:
            cycle_id: 사이클 식별자 (None이면 현재 시간)
        """
        new_cycle_id = cycle_id or datetime.now().isoformat()

        if self._cycle_id != new_cycle_id:
            # 이전 사이클 통계 로그
            if self._cycle_id and (self._hit_count + self._miss_count) > 0:
                total = self._hit_count + self._miss_count
                hit_rate = self._hit_count / total * 100 if total > 0 else 0
                print(f"[OHLCV_CACHE] cycle_end hit={self._hit_count} miss={self._miss_count} rate={hit_rate:.0f}%")

            # 새 사이클 시작
            self._cache = {}
            self._cycle_id = new_cycle_id
            self._hit_count = 0
            self._miss_count = 0

    def get(
        self,
        symbol: str,
        interval: str,
        count: int = 60,
    ) -> Optional[pd.DataFrame]:
        """
        캐시된 OHLCV 데이터 반환 (없으면 API 호출)

        Args:
            symbol: 심볼 (예: KRW-BTC)
            interval: 봉 타입 (day, minute240, minute60 등)
            count: 가져올 봉 개수

        Returns:
            pd.DataFrame: OHLCV 데이터 (open, high, low, close, volume)
        """
        cache_key = f"{symbol}_{interval}_{count}"

        # 캐시 히트
        if cache_key in self._cache:
            self._hit_count += 1
            return self._cache[cache_key]

        # 캐시 미스 - API 호출
        self._miss_count += 1

        try:
            df = pyupbit.get_ohlcv(
                ticker=symbol,
                interval=interval,
                count=count,
            )

            if df is not None and not df.empty:
                self._cache[cache_key] = df
                return df
            else:
                print(f"[OHLCV_CACHE] fetch_failed symbol={symbol} interval={interval}")
                return None

        except Exception as e:
            print(f"[OHLCV_CACHE] error symbol={symbol} interval={interval} error={e}")
            return None

    def clear(self):
        """캐시 강제 초기화"""
        self._cache = {}
        self._hit_count = 0
        self._miss_count = 0

    def get_stats(self) -> dict:
        """캐시 통계 반환"""
        total = self._hit_count + self._miss_count
        return {
            "cycle_id": self._cycle_id,
            "cache_size": len(self._cache),
            "hit_count": self._hit_count,
            "miss_count": self._miss_count,
            "hit_rate": self._hit_count / total * 100 if total > 0 else 0,
        }


# 싱글톤 인스턴스
ohlcv_cache = OHLCVCache()
