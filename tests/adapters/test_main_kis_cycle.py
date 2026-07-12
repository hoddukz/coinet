# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_main_kis_cycle.py
"""
main_kis.py 사이클 통합 테스트 (mock 어댑터, API 키 불필요)

- 진입 조건 충족 -> DRY_RUN 매수 (가상잔고 차감)
- SL 충족 -> DRY_RUN 매도 (가상잔고 복원, 히스토리 기록)
- 장외시간 -> 사이클 스킵 (어댑터 호출 0건)
- RSI/지표 데이터 부족 -> 매수 스킵
- DRY_RUN 수수료 비대칭(매도에만 세금) 반영 확인
"""

import os
import sys
from datetime import datetime

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.adapters.kis.fees import calc_buy_fee, calc_sell_fee
from src.state import kis_long_state
from src.state import position_history
from src.strategies.kis_long_track import KISLongTrackStrategy

import main_kis
from main_kis import KISDryRunLedger, run_cycle


# ──────────────────────────────────────────────
# fixture 데이터 (test_kis_long_track.py와 동일 confluence 시나리오)
# ──────────────────────────────────────────────

_BASE = [82.0] * 10
_RALLY = [83.4, 84.0, 84.6, 85.2, 85.8, 86.4, 87.0, 87.6, 88.2, 88.8]
_PULLBACK = [87.9, 87.6, 87.2, 86.9, 86.6, 86.2, 85.9, 85.6, 85.2, 84.9]
BUY_CLOSES = _BASE + _RALLY + _PULLBACK  # 30 rows, confluence at close=84.9

SYMBOL = "005930"


def _buy_df():
    return pd.DataFrame({"close": BUY_CLOSES})


class MockAdapter:
    """get_ohlcv/get_current_price만 지원하는 mock (키 불필요)"""

    def __init__(self, ohlcv=None, price=0.0):
        self.ohlcv = ohlcv
        self.price = price
        self.ohlcv_calls = []
        self.price_calls = []
        self.buy_calls = []
        self.sell_calls = []

    def get_ohlcv(self, symbol, count=100):
        self.ohlcv_calls.append((symbol, count))
        return self.ohlcv

    def get_current_price(self, symbol):
        self.price_calls.append(symbol)
        return self.price

    def buy_market(self, symbol, amount_krw):
        self.buy_calls.append((symbol, amount_krw))
        raise AssertionError("DRY_RUN 사이클에서는 실주문(buy_market)이 호출되면 안 된다")

    def sell_market(self, symbol, quantity):
        self.sell_calls.append((symbol, quantity))
        raise AssertionError("DRY_RUN 사이클에서는 실주문(sell_market)이 호출되면 안 된다")


@pytest.fixture(autouse=True)
def _isolate_state_files(tmp_path, monkeypatch):
    """kis_long_state / position_history 파일을 tmp 경로로 격리 (레포 상태 오염 방지)"""
    monkeypatch.setattr(kis_long_state, "STATE_FILE", str(tmp_path / "kis_long_positions.json"))
    monkeypatch.setattr(position_history, "HISTORY_FILE", str(tmp_path / "position_history.json"))
    yield


def _strategy(monkeypatch, **overrides) -> KISLongTrackStrategy:
    defaults = {
        "KIS_LONG_BUY_RSI": "40",
        "KIS_LONG_BB_PROXIMITY_PCT": "0.02",
        "KIS_LONG_MA_PERIOD": "30",
        "KIS_LONG_SL_PCT": "0.05",
        "KIS_LONG_TP_PCT": "0.10",
        "KIS_LONG_SELL_RSI": "70",
        "KIS_LONG_ORDER_KRW": "100000",
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        monkeypatch.setenv(key, value)
    return KISLongTrackStrategy()


# ──────────────────────────────────────────────
# 장외시간 -> 스킵
# ──────────────────────────────────────────────


def test_run_cycle_skips_when_market_closed(monkeypatch):
    strategy = _strategy(monkeypatch)
    adapter = MockAdapter(ohlcv=_buy_df(), price=84.9)
    ledger = KISDryRunLedger(initial_balance=500000.0)

    saturday = datetime(2026, 7, 18, 10, 0)  # 토요일
    summary = run_cycle(adapter, strategy, [SYMBOL], dry_run=True, ledger=ledger, now=saturday)

    assert summary["skipped_market_closed"] is True
    assert adapter.ohlcv_calls == []
    assert adapter.price_calls == []
    assert ledger.balance == 500000.0


# ──────────────────────────────────────────────
# 진입 조건 충족 -> DRY_RUN 매수
# ──────────────────────────────────────────────


def test_run_cycle_entry_buy_dry_run(monkeypatch):
    strategy = _strategy(monkeypatch)
    price = 84.9
    adapter = MockAdapter(ohlcv=_buy_df(), price=price)
    ledger = KISDryRunLedger(initial_balance=500000.0)

    monday_open = datetime(2026, 7, 13, 10, 0)
    summary = run_cycle(adapter, strategy, [SYMBOL], dry_run=True, ledger=ledger, now=monday_open)

    assert len(summary["buys"]) == 1
    assert adapter.buy_calls == []  # 실주문 없음

    position = kis_long_state.get_position(SYMBOL)
    assert position is not None
    assert position["entry_price"] == price

    import math
    expected_qty = math.floor(100000 / price)
    expected_cost = price * expected_qty
    expected_fee = calc_buy_fee(expected_cost)
    assert position["quantity"] == expected_qty
    assert ledger.balance == pytest.approx(500000.0 - expected_cost - expected_fee)


def test_run_cycle_no_buy_when_symbol_data_insufficient(monkeypatch):
    strategy = _strategy(monkeypatch)
    short_df = pd.DataFrame({"close": BUY_CLOSES[:10]})  # ma_period=30 요구, 데이터 부족
    adapter = MockAdapter(ohlcv=short_df, price=84.9)
    ledger = KISDryRunLedger(initial_balance=500000.0)

    monday_open = datetime(2026, 7, 13, 10, 0)
    summary = run_cycle(adapter, strategy, [SYMBOL], dry_run=True, ledger=ledger, now=monday_open)

    assert summary["buys"] == []
    assert kis_long_state.has_position(SYMBOL) is False
    assert ledger.balance == 500000.0
    # 데이터 부족 시 진입 평가에서 즉시 SKIP -> get_current_price(현재가 조회)까지는 불필요
    assert adapter.price_calls == []


# ──────────────────────────────────────────────
# 청산: SL -> DRY_RUN 매도, 잔고 복원 + 히스토리 기록
# ──────────────────────────────────────────────


def test_run_cycle_exit_stop_loss_dry_run(monkeypatch):
    strategy = _strategy(monkeypatch)
    entry_price = 100000.0
    kis_long_state.add_position(
        symbol=SYMBOL,
        entry_price=entry_price,
        quantity=10,
        entry_reason="test_seed",
        buy_fee=calc_buy_fee(entry_price * 10),
    )

    sl_price = entry_price * (1 - 0.06)  # -6% <= -5% SL
    adapter = MockAdapter(ohlcv=_buy_df(), price=sl_price)
    ledger = KISDryRunLedger(initial_balance=100000.0)

    monday_open = datetime(2026, 7, 13, 10, 0)
    summary = run_cycle(adapter, strategy, [SYMBOL], dry_run=True, ledger=ledger, now=monday_open)

    assert len(summary["sells"]) == 1
    assert adapter.sell_calls == []  # 실주문 없음
    assert kis_long_state.has_position(SYMBOL) is False

    expected_amount = sl_price * 10
    expected_fee = calc_sell_fee(expected_amount)
    assert ledger.balance == pytest.approx(100000.0 + expected_amount - expected_fee)

    # 히스토리 기록 확인 (market="kis" 필드 포함, 코인 봇 레코드와 구분)
    records = position_history.load_history()
    assert len(records) == 1
    record = records[0]
    assert record["market"] == "kis"
    assert record["track"] == "KIS_LONG"
    assert "stop_loss" in record["exit_reason"]


def test_run_cycle_hold_when_no_exit_condition_met(monkeypatch):
    strategy = _strategy(monkeypatch)
    entry_price = 100000.0
    kis_long_state.add_position(
        symbol=SYMBOL,
        entry_price=entry_price,
        quantity=10,
        entry_reason="test_seed",
        buy_fee=calc_buy_fee(entry_price * 10),
    )

    hold_price = entry_price * 1.01  # SL/TP 미충족
    adapter = MockAdapter(ohlcv=_buy_df(), price=hold_price)
    ledger = KISDryRunLedger(initial_balance=100000.0)

    monday_open = datetime(2026, 7, 13, 10, 0)
    summary = run_cycle(adapter, strategy, [SYMBOL], dry_run=True, ledger=ledger, now=monday_open)

    assert summary["sells"] == []
    assert kis_long_state.has_position(SYMBOL) is True
    assert ledger.balance == 100000.0  # 변동 없음


# ──────────────────────────────────────────────
# DRY_RUN 원장 - 수수료 비대칭 (매도에만 세금)
# ──────────────────────────────────────────────


def test_dry_run_ledger_buy_sell_fee_asymmetry():
    ledger = KISDryRunLedger(initial_balance=1_000_000.0)

    buy_result = ledger.simulate_buy(SYMBOL, price=1000.0, amount_krw=100_000.0)
    assert buy_result.success is True
    assert buy_result.quantity == 100  # floor(100000/1000)

    sell_result = ledger.simulate_sell(SYMBOL, price=1000.0, quantity=buy_result.quantity)
    assert sell_result.success is True
    # 매도 수수료(수수료+세금)가 매수 수수료보다 커야 한다 (비대칭)
    assert sell_result.fee > buy_result.fee

    # 매수/매도를 동일가로 왕복했으므로 최종 잔고는 초기 잔고보다 수수료만큼 적어야 함
    total_fee = buy_result.fee + sell_result.fee
    assert ledger.balance == pytest.approx(1_000_000.0 - total_fee)


def test_dry_run_ledger_rejects_insufficient_balance():
    ledger = KISDryRunLedger(initial_balance=1000.0)

    result = ledger.simulate_buy(SYMBOL, price=1000.0, amount_krw=100_000.0)

    assert result.success is False
    assert result.status == "REJECTED"
    assert ledger.balance == 1000.0  # 잔고 변동 없음


def test_dry_run_ledger_rejects_zero_quantity():
    ledger = KISDryRunLedger(initial_balance=1_000_000.0)

    result = ledger.simulate_buy(SYMBOL, price=1_000_000.0, amount_krw=500.0)

    assert result.success is False
    assert result.quantity == 0.0
    assert ledger.balance == 1_000_000.0
