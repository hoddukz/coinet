# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_records_store.py
"""
기록 저장소 테스트 (2026-11-07)

막으려는 것:
- 월별 파일 경로가 어긋나 기록이 흩어지는 것
- 기록 실패가 **거래를 막는** 것 (북극성: 기록 경로가 거래를 막지 않는다)
- 분류가 ops/trades 밖으로 늘어나는 것
- 손상된 줄 하나가 전체 조회를 죽이는 것
"""

import io
import json
import os
from datetime import datetime, timezone, timedelta

import pytest

from src.records import store

KST = timezone(timedelta(hours=9))
WHEN = datetime(2026, 11, 7, 15, 30, tzinfo=KST)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "LOG_ROOT", str(tmp_path / "log"))
    return tmp_path / "log"


# ── 경로 ──────────────────────────────────────────────────────
def test_경로가_거래소_종류_연_월로_갈린다(root):
    p = store.resolve_path("coin", store.TRADES, WHEN)
    assert p.endswith(os.path.join("coin", "trades", "2026", "11.jsonl"))
    p2 = store.resolve_path("kis", store.OPS, WHEN)
    assert p2.endswith(os.path.join("kis", "ops", "2026", "11.jsonl"))


def test_같은_모듈이_거래소만_바꿔_재사용된다(root):
    """KIS 확장 시 exchange 인자만 바꾸면 된다 — 그것이 이 구조의 목적이다."""
    for ex in ("coin", "kis"):
        assert store.write_trade(exchange=ex, side="BUY", symbol="X",
                                 price=1, quantity=1, dry_run=True, when=WHEN)
    assert (root / "coin" / "trades" / "2026" / "11.jsonl").exists()
    assert (root / "kis" / "trades" / "2026" / "11.jsonl").exists()


def test_분류는_ops_trades_둘뿐이다(root):
    """층을 늘리려 하면 여기서 막힌다 — 일부러 좁게 뒀다."""
    with pytest.raises(ValueError):
        store.resolve_path("coin", "incidents", WHEN)
    with pytest.raises(ValueError):
        store.resolve_path("coin", "ledger", WHEN)


def test_거래소명에_경로구분자를_못_넣는다(root):
    with pytest.raises(ValueError):
        store.resolve_path("../etc", store.OPS, WHEN)


def test_월이_바뀌면_파일이_갈린다(root):
    nov = datetime(2026, 11, 30, 23, 59, tzinfo=KST)
    dec = datetime(2026, 12, 1, 0, 1, tzinfo=KST)
    store.write_trade(exchange="coin", side="BUY", symbol="A", price=1,
                      quantity=1, dry_run=True, when=nov)
    store.write_trade(exchange="coin", side="BUY", symbol="B", price=1,
                      quantity=1, dry_run=True, when=dec)
    assert (root / "coin" / "trades" / "2026" / "11.jsonl").exists()
    assert (root / "coin" / "trades" / "2026" / "12.jsonl").exists()


# ── trades ────────────────────────────────────────────────────
def test_매수와_매도_양쪽을_기록한다(root):
    """JSON 장부는 청산만 기록한다. 이 저장소는 side 로 양쪽을 남긴다."""
    store.write_trade(exchange="coin", side="BUY", symbol="KRW-BTC",
                      price=100_000_000, quantity=0.0001, amount=10_000,
                      fee=5.0, track="LONG", reason="momentum",
                      balance_after=490_000, dry_run=True, when=WHEN)
    store.write_trade(exchange="coin", side="SELL", symbol="KRW-BTC",
                      price=110_000_000, quantity=0.0001, fee=5.5,
                      track="LONG", reason="take_profit_1", pnl=989.5,
                      entry_price=100_000_000, balance_after=500_989,
                      dry_run=True, when=WHEN)
    evs = list(store.read_events("coin", store.TRADES, WHEN))
    assert [e["side"] for e in evs] == ["BUY", "SELL"]
    buy, sell = evs
    assert buy["pnl"] is None and buy["balance_after"] == 490_000
    assert sell["pnl"] == 989.5 and sell["entry_price"] == 100_000_000
    assert buy["fee"] == 5.0 and sell["fee"] == 5.5


def test_dry_run_상태가_같은_파일에_함께_기록된다(root):
    """모드는 지우는 것이 아니라 기록하는 것이다 (사용자 설계)."""
    store.write_trade(exchange="coin", side="BUY", symbol="A", price=1,
                      quantity=1, dry_run=True, when=WHEN)
    store.write_trade(exchange="coin", side="BUY", symbol="B", price=1,
                      quantity=1, dry_run=False, when=WHEN)
    evs = list(store.read_events("coin", store.TRADES, WHEN))
    assert [e["dry_run"] for e in evs] == [True, False]


def test_amount_를_안_주면_계산한다(root):
    store.write_trade(exchange="coin", side="BUY", symbol="A", price=200,
                      quantity=3, dry_run=True, when=WHEN)
    e = list(store.read_events("coin", store.TRADES, WHEN))[0]
    assert e["amount"] == 600


def test_잘못된_side_는_거부하되_예외를_안_던진다(root):
    assert store.write_trade(exchange="coin", side="HOLD", symbol="A",
                             price=1, quantity=1, dry_run=True,
                             when=WHEN) is False


# ── ops ───────────────────────────────────────────────────────
def test_ops_는_돈이_아닌_사건을_남긴다(root):
    store.write_ops(exchange="coin", kind="SCHEMA_MISSING", severity="MINOR",
                    source="position_history", message="필드 누락",
                    detail={"missing": ["mfe_pct"]}, dry_run=True, when=WHEN)
    e = list(store.read_events("coin", store.OPS, WHEN))[0]
    assert e["kind"] == "SCHEMA_MISSING"
    assert e["severity"] == "MINOR"
    assert e["detail"]["missing"] == ["mfe_pct"]


def test_ops_와_trades_는_다른_파일이다(root):
    store.write_ops(exchange="coin", kind="HALT", severity="CRITICAL",
                    source="main", message="중지", when=WHEN)
    store.write_trade(exchange="coin", side="BUY", symbol="A", price=1,
                      quantity=1, dry_run=True, when=WHEN)
    assert len(list(store.read_events("coin", store.OPS, WHEN))) == 1
    assert len(list(store.read_events("coin", store.TRADES, WHEN))) == 1


# ── 안전성 ────────────────────────────────────────────────────
def test_기록_실패가_예외를_밖으로_내보내지_않는다(root, monkeypatch):
    """북극성: 기록 경로가 거래를 막지 않는다."""
    def boom(*a, **k):
        raise OSError("디스크 꽉참")
    monkeypatch.setattr(store.io, "open", boom)
    assert store.write_trade(exchange="coin", side="BUY", symbol="A", price=1,
                             quantity=1, dry_run=True, when=WHEN) is False
    assert store.write_ops(exchange="coin", kind="X", severity="MINOR",
                           source="s", message="m", when=WHEN) is False


def test_손상된_줄_하나가_전체_조회를_죽이지_않는다(root):
    store.write_trade(exchange="coin", side="BUY", symbol="A", price=1,
                      quantity=1, dry_run=True, when=WHEN)
    p = store.resolve_path("coin", store.TRADES, WHEN)
    with io.open(p, "a", encoding="utf-8") as f:
        f.write("{깨진 줄\n")
    store.write_trade(exchange="coin", side="SELL", symbol="B", price=2,
                      quantity=1, dry_run=True, when=WHEN)
    evs = list(store.read_events("coin", store.TRADES, WHEN))
    assert [e["symbol"] for e in evs] == ["A", "B"], "정상 줄은 살아야 한다"


def test_append_only_기존_줄을_덮지_않는다(root):
    for i in range(5):
        store.write_trade(exchange="coin", side="BUY", symbol=f"S{i}",
                          price=1, quantity=1, dry_run=True, when=WHEN)
    evs = list(store.read_events("coin", store.TRADES, WHEN))
    assert [e["symbol"] for e in evs] == [f"S{i}" for i in range(5)]


def test_파일이_없으면_빈_결과(root):
    assert list(store.read_events("coin", store.TRADES, WHEN)) == []
