# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_fees.py
"""KIS 매수/매도 비대칭 수수료 순수 함수 단위 테스트 - API 키 불필요"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.adapters.kis import fees


def test_calc_buy_fee_default_rate(monkeypatch):
    monkeypatch.delenv("KIS_BUY_FEE_RATE", raising=False)
    amount = 1_000_000
    fee = fees.calc_buy_fee(amount)
    assert fee == amount * fees.DEFAULT_BUY_FEE_RATE


def test_calc_sell_fee_default_rate(monkeypatch):
    monkeypatch.delenv("KIS_SELL_FEE_RATE", raising=False)
    monkeypatch.delenv("KIS_TAX_RATE", raising=False)
    amount = 1_000_000
    fee = fees.calc_sell_fee(amount)
    expected = amount * (fees.DEFAULT_SELL_FEE_RATE + fees.DEFAULT_TAX_RATE)
    assert fee == expected


def test_sell_fee_is_higher_than_buy_fee_for_same_amount(monkeypatch):
    """매도 수수료(수수료+세금)가 매수 수수료보다 항상 커야 한다 (비대칭)"""
    monkeypatch.delenv("KIS_BUY_FEE_RATE", raising=False)
    monkeypatch.delenv("KIS_SELL_FEE_RATE", raising=False)
    monkeypatch.delenv("KIS_TAX_RATE", raising=False)
    amount = 500_000
    buy_fee = fees.calc_buy_fee(amount)
    sell_fee = fees.calc_sell_fee(amount)
    assert sell_fee > buy_fee


def test_fee_rates_overridable_via_env(monkeypatch):
    monkeypatch.setenv("KIS_BUY_FEE_RATE", "0.001")
    monkeypatch.setenv("KIS_SELL_FEE_RATE", "0.001")
    monkeypatch.setenv("KIS_TAX_RATE", "0.002")

    amount = 100_000
    buy_fee = fees.calc_buy_fee(amount)
    sell_fee = fees.calc_sell_fee(amount)

    assert buy_fee == 100_000 * 0.001
    assert sell_fee == 100_000 * (0.001 + 0.002)


def test_zero_amount_yields_zero_fee():
    assert fees.calc_buy_fee(0) == 0
    assert fees.calc_sell_fee(0) == 0
