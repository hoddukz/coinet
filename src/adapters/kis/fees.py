# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/kis/fees.py
"""
KIS 국내주식 매수/매도 수수료(비대칭) 순수 함수

- 매수: amount * KIS_BUY_FEE_RATE
- 매도: amount * (KIS_SELL_FEE_RATE + KIS_TAX_RATE)  (매도에만 증권거래세 부과)
- 모든 rate는 env로 덮어쓸 수 있다.

# TODO(7/6 키 발급 후 실제 확인): 아래 기본값은 스펙 명세서의 예시값을 그대로 사용한 것으로,
# 2026년 확정 증권거래세율(KIS_TAX_RATE)을 실제 계좌/공식 문서로 재검증해야 한다.
# (참고: 국내 증권거래세는 2023~2025년 단계적 인하가 진행되었으며, 2025년 이후 코스피
#  거래세 자체는 폐지/농특세 0.15%만 남는 방향으로 개정된 바 있음 - 최종 확정치는 미검증)
"""

import os

DEFAULT_BUY_FEE_RATE = 0.00015
DEFAULT_SELL_FEE_RATE = 0.00015
DEFAULT_TAX_RATE = 0.0015


def get_buy_fee_rate() -> float:
    return float(os.getenv("KIS_BUY_FEE_RATE", DEFAULT_BUY_FEE_RATE))


def get_sell_fee_rate() -> float:
    return float(os.getenv("KIS_SELL_FEE_RATE", DEFAULT_SELL_FEE_RATE))


def get_tax_rate() -> float:
    return float(os.getenv("KIS_TAX_RATE", DEFAULT_TAX_RATE))


def calc_buy_fee(amount: float) -> float:
    """매수 수수료 (세금 없음)"""
    return amount * get_buy_fee_rate()


def calc_sell_fee(amount: float) -> float:
    """매도 수수료 + 증권거래세 (비대칭 - 매수보다 높음)"""
    return amount * (get_sell_fee_rate() + get_tax_rate())
