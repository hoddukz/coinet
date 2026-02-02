# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/filters/__init__.py

"""
Phase 1: 필터 모듈

- ohlcv_cache: 사이클 단위 OHLCV 캐시
- trend_filter: BTC 추세 필터 (하락장 브레이크)
"""

from .ohlcv_cache import ohlcv_cache
from .trend_filter import (
    TrendFilterState,
    trend_filter_daily,
    trend_filter_4h,
)

__all__ = [
    "ohlcv_cache",
    "TrendFilterState",
    "trend_filter_daily",
    "trend_filter_4h",
]
