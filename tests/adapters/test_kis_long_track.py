# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_kis_long_track.py
"""
KIS LONG 트랙 v0 전략(src/strategies/kis_long_track.py) 단위 테스트 - API 키 불필요

- 진입: RSI/BB/MA confluence
- 청산: SL/TP/RSI 과열
- 데이터 부족 시 SKIP
"""

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.strategies.kis_long_track import (
    KISLongAction,
    KISLongTrackStrategy,
    compute_indicators,
)


def _make_strategy(monkeypatch, **env_overrides) -> KISLongTrackStrategy:
    """env를 설정한 뒤 새 전략 인스턴스를 생성 (싱글톤을 쓰지 않아 테스트 격리)"""
    defaults = {
        "KIS_LONG_BUY_RSI": "40",
        "KIS_LONG_BB_PROXIMITY_PCT": "0.02",
        "KIS_LONG_MA_PERIOD": "30",
        "KIS_LONG_SL_PCT": "0.05",
        "KIS_LONG_TP_PCT": "0.10",
        "KIS_LONG_SELL_RSI": "70",
        "KIS_LONG_ORDER_KRW": "100000",
    }
    defaults.update(env_overrides)
    for key, value in defaults.items():
        monkeypatch.setenv(key, value)
    return KISLongTrackStrategy()


# ──────────────────────────────────────────────
# fixture OHLCV (ma_period=30 기준으로 설계된 합성 데이터)
# RSI≈38.1(<40), BB하단 근접≈1.7%(<=2%), close>MA30 3조건 모두 충족 -> BUY
# ──────────────────────────────────────────────

_BASE = [82.0] * 10
_RALLY = [83.4, 84.0, 84.6, 85.2, 85.8, 86.4, 87.0, 87.6, 88.2, 88.8]
_PULLBACK = [87.9, 87.6, 87.2, 86.9, 86.6, 86.2, 85.9, 85.6, 85.2, 84.9]
BUY_CLOSES = _BASE + _RALLY + _PULLBACK  # 30 rows


def _df_from_closes(closes):
    return pd.DataFrame({"close": closes})


# ──────────────────────────────────────────────
# compute_indicators
# ──────────────────────────────────────────────


def test_compute_indicators_returns_none_when_insufficient_rows():
    df = _df_from_closes(BUY_CLOSES[:10])  # ma_period=30 요구, 10개뿐
    assert compute_indicators(df, ma_period=30) is None


def test_compute_indicators_returns_none_for_empty_df():
    assert compute_indicators(pd.DataFrame(), ma_period=30) is None
    assert compute_indicators(None, ma_period=30) is None


def test_compute_indicators_confluence_values():
    df = _df_from_closes(BUY_CLOSES)
    ind = compute_indicators(df, ma_period=30)
    assert ind is not None
    assert ind["rsi"] < 40
    assert ind["close"] > ind["ma"]
    dist_pct = abs(ind["close"] - ind["bb_lower"]) / ind["bb_lower"]
    assert dist_pct <= 0.02


# ──────────────────────────────────────────────
# evaluate_entry
# ──────────────────────────────────────────────


def test_evaluate_entry_buy_on_confluence(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    df = _df_from_closes(BUY_CLOSES)

    decision = strategy.evaluate_entry("005930", df)

    assert decision.action == KISLongAction.BUY
    assert decision.amount_krw == 100000.0
    assert decision.rsi is not None and decision.rsi < 40


def test_evaluate_entry_skip_on_insufficient_data(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    df = _df_from_closes(BUY_CLOSES[:10])  # 30일 MA 요구, 데이터 부족

    decision = strategy.evaluate_entry("005930", df)

    assert decision.action == KISLongAction.SKIP
    assert "데이터 부족" in decision.reason


def test_evaluate_entry_hold_when_flat_price_rsi_neutral(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    df = _df_from_closes([100.0] * 30)  # 변동 없음 -> RSI=50(중립), BB폭=0

    decision = strategy.evaluate_entry("005930", df)

    assert decision.action == KISLongAction.HOLD


# ──────────────────────────────────────────────
# evaluate_exit
# ──────────────────────────────────────────────


def _position(entry_price=100000.0, quantity=10):
    return {"symbol": "005930", "entry_price": entry_price, "quantity": quantity, "buy_fee": 15.0}


def test_evaluate_exit_stop_loss(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    position = _position(entry_price=100000.0)
    current_price = 100000.0 * (1 - 0.06)  # -6% <= -5% SL

    decision = strategy.evaluate_exit("005930", position, current_price, rsi=50.0)

    assert decision.action == KISLongAction.SELL
    assert "stop_loss" in decision.reason


def test_evaluate_exit_take_profit(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    position = _position(entry_price=100000.0)
    current_price = 100000.0 * (1 + 0.11)  # +11% >= 10% TP

    decision = strategy.evaluate_exit("005930", position, current_price, rsi=50.0)

    assert decision.action == KISLongAction.SELL
    assert "take_profit" in decision.reason


def test_evaluate_exit_rsi_overbought(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    position = _position(entry_price=100000.0)
    current_price = 100000.0 * 1.02  # SL/TP 미충족

    decision = strategy.evaluate_exit("005930", position, current_price, rsi=75.0)

    assert decision.action == KISLongAction.SELL
    assert "rsi_overbought" in decision.reason


def test_evaluate_exit_hold_when_no_condition_met(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    position = _position(entry_price=100000.0)
    current_price = 100000.0 * 1.01

    decision = strategy.evaluate_exit("005930", position, current_price, rsi=50.0)

    assert decision.action == KISLongAction.HOLD


def test_evaluate_exit_skip_on_invalid_position(monkeypatch):
    strategy = _make_strategy(monkeypatch)
    position = {"symbol": "005930", "entry_price": 0, "quantity": 0}

    decision = strategy.evaluate_exit("005930", position, current_price=100000.0, rsi=50.0)

    assert decision.action == KISLongAction.SKIP


def test_sl_takes_priority_over_rsi_overbought(monkeypatch):
    """SL과 RSI 과열이 동시에 성립하면 SL(우선순위 1)이 트리거되어야 한다"""
    strategy = _make_strategy(monkeypatch)
    position = _position(entry_price=100000.0)
    current_price = 100000.0 * (1 - 0.06)

    decision = strategy.evaluate_exit("005930", position, current_price, rsi=90.0)

    assert decision.action == KISLongAction.SELL
    assert "stop_loss" in decision.reason
