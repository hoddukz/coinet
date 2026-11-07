# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_records_integration.py
"""
trades/ · ops/ 연결 통합 테스트 (2026-11-07)

연결점은 **셋뿐**이다. 그 셋이 끊기면 기록이 사라지므로 테스트로 고정한다.
  BUY   order_executor 매수 블록        (result 가 있어 price·qty·fee 를 안다)
  SELL  trading_stats.record_trade 내부  (호출부 3곳이 자동으로 따라온다)
  OPS   logger.log_critical 내부         (오늘 연결한 4곳이 자동으로 따라온다)

⚠️ 섀도 모드다 — 아직 아무도 읽지 않는다. 기존 장부와 대조해 검증한 뒤 승격한다.
"""

import json
import os
from datetime import datetime

import pytest

from src.records import store


@pytest.fixture
def rec_root(tmp_path, monkeypatch):
    """기록 경로를 테스트별로 격리한다.

    ⚠️ `ARCHIVE_DIR` monkeypatch 는 쓰지 않는다 — conftest.py 가 세션 단위로
    이미 격리했고, 경로 상수는 import 시점에 굳어 테스트 안에서 바꿔도 늦다.
    대신 `store.LOG_ROOT` 를 직접 갈고, 장부는 `data_file=` 로 분리한다.
    (세션 공유 장부를 쓰면 테스트끼리 잔고·거래가 섞인다)
    """
    monkeypatch.setattr(store, "LOG_ROOT", str(tmp_path / "log"))
    monkeypatch.setenv("DRY_RUN", "true")
    return tmp_path


def _trades(exchange="coin"):
    return list(store.read_events(exchange, store.TRADES))


def _ops(exchange="coin"):
    return list(store.read_events(exchange, store.OPS))


# ── SELL ──────────────────────────────────────────────────────
def test_record_trade_가_SELL_을_남긴다(rec_root, tmp_path, monkeypatch):
    from src.trading_stats import TradingStats

    st = TradingStats(data_file=str(tmp_path / "ts.json"))
    st.record_buy("KRW-BTC", 10_000)
    st.record_trade("KRW-BTC", entry_price=100_000_000, exit_price=110_000_000,
                    quantity=0.0001, exit_reason="take_profit_1", sell_fee=5.5)

    evs = _trades()
    sells = [e for e in evs if e["side"] == "SELL"]
    assert len(sells) == 1
    s = sells[0]
    assert s["symbol"] == "KRW-BTC"
    assert s["entry_price"] == 100_000_000
    assert s["price"] == 110_000_000
    assert s["fee"] == 5.5
    assert s["reason"] == "take_profit_1"
    assert s["pnl"] is not None
    assert s["dry_run"] is True
    # 장부 갱신 **뒤**에 기록하므로 balance_after 가 정확해야 한다
    assert s["balance_after"] == st._get_today_stats()["ending_balance"]


def test_기록_실패가_장부를_막지_않는다(rec_root, tmp_path, monkeypatch):
    """북극성: 기록 경로가 거래를 막지 않는다."""
    from src.trading_stats import TradingStats

    def boom(**kw):
        raise OSError("디스크 꽉참")

    monkeypatch.setattr("src.records.write_trade", boom)
    st = TradingStats(data_file=str(tmp_path / "ts.json"))
    st.record_buy("KRW-BTC", 10_000)
    st.record_trade("KRW-BTC", entry_price=100, exit_price=110,
                    quantity=1, exit_reason="tp", sell_fee=0)
    # 장부는 정상이어야 한다
    assert len(st.all_trades) == 1


# ── BUY ───────────────────────────────────────────────────────
def test_execute_buy_가_BUY_를_남긴다(rec_root, tmp_path, monkeypatch):
    from src.trader import TradeResult, TradeStatus
    from src.trading_stats import TradingStats
    from src.position_manager import PositionManager
    from src.order_executor import OrderExecutor

    class FakeTrader:
        dry_run = True

        def execute_buy(self, symbol, amount, **kw):
            return TradeResult(success=True, order_type="BUY", symbol=symbol,
                               price=100_000_000, quantity=0.0001, amount=amount,
                               fee=5.0, message="sim", timestamp=datetime.now(),
                               is_dry_run=True, status=TradeStatus.FILLED)

    st = TradingStats(data_file=str(tmp_path / "ts.json"))
    ex = OrderExecutor(trader=FakeTrader(), trading_stats=st,
                       position_manager=PositionManager())
    r = ex.execute_buy(track="LONG", symbol="KRW-BTC", amount_krw=10_000,
                       entry_reason="momentum")

    assert r.success
    assert r.write_failures == [], f"쓰기 실패: {r.write_failures}"

    buys = [e for e in _trades() if e["side"] == "BUY"]
    assert len(buys) == 1, "매수가 trades/ 에 안 남았다 — 기존 장부는 청산만 기록한다"
    b = buys[0]
    assert b["symbol"] == "KRW-BTC"
    assert b["price"] == 100_000_000
    assert b["quantity"] == 0.0001
    assert b["amount"] == 10_000
    assert b["fee"] == 5.0
    assert b["track"] == "LONG"
    assert b["reason"] == "momentum"
    assert b["pnl"] is None, "매수에는 손익이 없다"
    assert b["dry_run"] is True
    assert b["balance_after"] == 490_000


# ── OPS ───────────────────────────────────────────────────────
def test_log_critical_이_ops_를_남긴다(rec_root, tmp_path):
    from src.utils.logger import TradingLogger

    lg = TradingLogger(log_dir=str(tmp_path / "logs"))
    lg.log_critical("기록 스키마", "필드 누락", "missing=mfe_pct",
                    kind="SCHEMA_MISSING", severity="MINOR")

    evs = _ops()
    assert len(evs) == 1
    e = evs[0]
    assert e["kind"] == "SCHEMA_MISSING"
    assert e["severity"] == "MINOR"
    assert e["source"] == "기록 스키마"
    # error.log 에도 남아야 한다 — 역할이 다르지 중복이 아니다
    err = (tmp_path / "logs" / "error.log").read_text(encoding="utf-8")
    assert "필드 누락" in err


def test_kind_를_안_넘기면_추론한다(rec_root, tmp_path):
    from src.utils.logger import TradingLogger

    lg = TradingLogger(log_dir=str(tmp_path / "logs"))
    lg.log_critical("불변식 검사", "MAJOR 위반", "A: 불일치")
    lg.log_critical("장부 대조[LONG]", "기록 불일치", "")
    kinds = [e["kind"] for e in _ops()]
    assert kinds == ["INVARIANT_VIOLATION", "LEDGER_MISMATCH"]


def test_ops_기록_실패가_error_log_를_막지_않는다(rec_root, tmp_path, monkeypatch):
    from src.utils.logger import TradingLogger

    def boom(**kw):
        raise OSError("디스크 꽉참")

    monkeypatch.setattr("src.records.write_ops", boom)
    lg = TradingLogger(log_dir=str(tmp_path / "logs"))
    lg.log_critical("불변식 검사", "MAJOR 위반", "detail")
    err = (tmp_path / "logs" / "error.log").read_text(encoding="utf-8")
    assert "MAJOR 위반" in err, "ops 실패가 error.log 를 막았다"


# ── 진입 차단 기록 (2026-11-07) ────────────────────────────────
# "데이터 수집용"이라 적혀 있었으나 print 로만 나가 컨테이너 재생성 시
# 소멸했다. S3 전진 검증 중에는 "왜 진입 안 했나"가 핵심 데이터다.

def test_LONG_진입차단이_ops_에_남는다(rec_root):
    from src.strategies.long_track import LongTrackStrategy

    s = LongTrackStrategy(dry_run=True)
    s._log_entry_block("KRW-BTC", "s3_vol_x0.11<2.0,hi_dist11.5%>3%")

    evs = _ops()
    assert len(evs) == 1
    e = evs[0]
    assert e["kind"] == "ENTRY_BLOCK"
    assert e["source"] == "LONG"
    assert e["detail"]["symbol"] == "KRW-BTC"
    # 조건에 얼마나 근접했는지가 값째로 남아야 분석이 된다
    assert "vol_x0.11" in e["message"]


def test_SHORT_진입차단도_ops_에_남는다(rec_root):
    from src.strategies.short_track import ShortEngine

    s = ShortEngine()
    s._log_entry_block("KRW-ETH", "bull_market_filter")

    evs = _ops()
    assert len(evs) == 1
    assert evs[0]["kind"] == "ENTRY_BLOCK"
    assert evs[0]["source"] == "SHORT"


def test_진입차단_기록_실패가_전략을_막지_않는다(rec_root, monkeypatch):
    from src.strategies.long_track import LongTrackStrategy

    def boom(**kw):
        raise OSError("디스크 꽉참")

    monkeypatch.setattr("src.records.write_ops", boom)
    s = LongTrackStrategy(dry_run=True)
    s._log_entry_block("KRW-BTC", "reason")  # 예외가 새면 사이클이 죽는다
