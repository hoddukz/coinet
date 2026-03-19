# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/analysis/__init__.py
"""
Phase 4 분석 모듈

- market_regime: 시장 레짐 감지 (공격 허가 스위치)
"""

from .market_regime import check_market_regime, MarketRegime

__all__ = [
    "check_market_regime",
    "MarketRegime",
]
