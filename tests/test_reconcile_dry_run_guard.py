# Tag: testfile (CLEANUP-R02 Phase 2 — A1 회귀 테스트)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_reconcile_dry_run_guard.py

r"""
CLEANUP-R02 Phase 2 / A1 — reconcile의 DRY_RUN 가드

버그 (2026-09-12 발견, 2026-10-03 시점 여전히 진행 중):
  DRY_RUN에서 `trader.get_holdings()`는 **항상 `{}`**를 반환한다 (`trader.py:1019-1020`).
  `multi_positions.reconcile_all()`은 `holdings.get(symbol, 0) == 0`을
  "외부에서 매도됨"으로 해석해 포지션을 CLEARED 처리한다.
  → DRY_RUN에서 멀티 계통 포지션이 매 사이클 소멸한다.

  `long_cycle.py`는 이 호출이 `if ctx.dry_run / else` **블록 밖**에 있어 무조건 실행된다.
  `short_cycle.py`는 `else:` 안에 있어 DRY_RUN에서 실행되지 않는다.
  **차이는 들여쓰기 한 단계였다.**

실측 피해 (9/12 → 10/03, 21일):
  장부에 설명 안 되는 +22,287원 생성 (주당 약 7,430원)
  — reconcile이 원금을 복원한 뒤 단일 계통의 실제 매도가 또 복원했기 때문

수정 방침:
  호출부 들여쓰기에 의존하지 않는다. `reconcile_all()`이 **스스로** 방어한다.
  → `dry_run` 파라미터를 받아 True면 전체를 건너뛴다.

실행: venv/bin/python -m pytest tests/test_reconcile_dry_run_guard.py -v
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def manager(tmp_path, monkeypatch):
    """임시 디렉토리에 격리된 멀티 포지션 매니저."""
    monkeypatch.setenv("ARCHIVE_DIR", str(tmp_path))
    import importlib
    from src.paths import paths
    importlib.reload(paths)
    from src.state import multi_positions as mp
    importlib.reload(mp)
    return mp.MultiPositionManager(track="LONG")


def _open(manager, symbol="KRW-BTC", qty=0.001, price=100_000_000):
    return manager.add_position(
        symbol=symbol, entry_price=price, quantity=qty,
        entry_reason="테스트 진입", allocation_pct=1.0,
    )


class TestDryRunGuard:
    """DRY_RUN에서 reconcile이 포지션을 지우면 안 된다."""

    def test_dry_run이면_포지션을_지우지_않는다(self, manager):
        """🔴 이 테스트가 A1 버그를 직접 잡는다.

        DRY_RUN의 holdings는 항상 {}다. 그걸 "청산됨"으로 읽으면 안 된다.
        """
        pos = _open(manager)
        assert pos is not None
        assert len(manager.get_open_positions()) == 1

        results = manager.reconcile_all(holdings={}, dry_run=True)

        assert len(manager.get_open_positions()) == 1, \
            "DRY_RUN에서 포지션이 소멸했다 — A1 버그 재발"
        assert all(r == "SKIPPED" for r in results.values()) or results == {}, \
            f"DRY_RUN에서는 판정하지 않아야 한다: {results}"

    def test_dry_run이면_장부도_건드리지_않는다(self, manager):
        """reconcile이 restore_open_cost를 부르면 이중 복원의 씨앗이 된다."""
        _open(manager)

        calls = []

        class SpyStats:
            def restore_open_cost(self, symbol, fallback_amount=0):
                calls.append((symbol, fallback_amount))
                return fallback_amount

        manager.reconcile_all(holdings={}, dry_run=True, trading_stats=SpyStats())
        assert calls == [], f"DRY_RUN에서 장부를 복원했다: {calls}"

    def test_LIVE에서는_잔고0이면_여전히_CLEARED(self, manager):
        """실거래에서는 원래 동작을 보존해야 한다. 가드가 기능을 죽이면 안 된다."""
        _open(manager)
        results = manager.reconcile_all(holdings={}, dry_run=False)
        assert "CLEARED" in results.values(), \
            "LIVE에서 잔고 0이면 CLEARED가 맞다 — 가드가 과하게 걸렸다"
        assert len(manager.get_open_positions()) == 0

    def test_LIVE에서_잔고가_있으면_KEEP(self, manager):
        _open(manager, qty=0.001)
        results = manager.reconcile_all(holdings={"KRW-BTC": 0.001}, dry_run=False)
        assert "KEEP" in results.values()
        assert len(manager.get_open_positions()) == 1

    def test_기본값은_LIVE다(self, manager):
        """하위호환: dry_run을 넘기지 않으면 기존 동작(LIVE)을 유지한다.

        기본값을 True로 하면 실거래에서 reconcile이 조용히 죽는다 — 더 위험하다.
        """
        _open(manager)
        results = manager.reconcile_all(holdings={})
        assert "CLEARED" in results.values()


class TestCallSites:
    """호출부가 dry_run을 실제로 전달하는가."""

    def test_long_cycle이_dry_run을_전달한다(self):
        src = open("src/cycle/long_cycle.py", encoding="utf-8").read()
        i = src.find("long_multi_manager.reconcile_all(")
        assert i > 0, "호출부를 찾을 수 없다"
        block = src[i:i + 400]
        assert "dry_run" in block, \
            "long_cycle이 dry_run을 전달하지 않는다 — A1 버그 재발"

    def test_short_cycle이_dry_run을_전달한다(self):
        src = open("src/cycle/short_cycle.py", encoding="utf-8").read()
        i = src.find("short_multi_manager.reconcile_all(")
        assert i > 0, "호출부를 찾을 수 없다"
        block = src[i:i + 400]
        assert "dry_run" in block, \
            "short_cycle이 dry_run을 전달하지 않는다 (현재는 else 안이라 무해하나, " \
            "들여쓰기가 바뀌면 같은 버그가 된다)"


# ══════════════════════════════════════════════════════════════
# A2 — 이중 복원이 A1 수정으로 닫혔는가
# ══════════════════════════════════════════════════════════════
class TestDoubleRestoreStillReachable:
    """A1을 고쳤으니 A2도 사라졌는가? **추측하지 말고 확인한다.**

    A2 기전: reconcile이 open_buy_costs를 비운 뒤, 포지션이 다른 계통에 살아남아
             실제 매도까지 가면 record_trade가 fallback으로 원금을 재계산해
             같은 돈을 두 번 복원한다.
    """

    def _stats(self, tmp_path, monkeypatch):
        monkeypatch.setenv("FEE_RATE", "0.0005")
        from src.trading_stats import TradingStats
        return TradingStats(initial_balance=500_000,
                            data_file=str(tmp_path / "trading_stats.json"))

    def test_A2_기전은_여전히_살아있다(self, tmp_path, monkeypatch):
        """🔴 A1 수정과 **무관하게** trading_stats 층에서 여전히 재현된다.

        A1은 "reconcile이 호출되는 것"을 막았을 뿐,
        "reconcile 후 실매도가 오면 이중 복원된다"는 기전 자체는 그대로다.
        LIVE에서 reconcile이 정당하게 발생한 뒤 경합이 생기면 재현 가능하다.
        → A2는 별도 수정이 필요하다.
        """
        stats = self._stats(tmp_path, monkeypatch)
        ENTRY, QTY = 100_000_000, 0.001
        COST = ENTRY * QTY

        stats.record_buy("KRW-BTC", COST)
        stats.restore_open_cost("KRW-BTC", fallback_amount=COST)   # reconcile 복원
        stats.record_trade("KRW-BTC", ENTRY, 105_000_000, QTY,
                           "take_profit", sell_fee=52.5)            # 실매도 → 또 복원

        ending = stats._get_today_stats()["ending_balance"]
        normal = 500_000 + 4_947.5   # 정상 청산 시 (골든마스터 S1)

        assert ending > normal, "A2가 닫혔다면 이 테스트를 갱신해야 한다"
        assert abs((ending - normal) - 100_050) < 1, \
            f"이중 복원액이 매수원금+수수료와 달라졌다: {ending - normal:+,.1f}"

    def test_A2_정상경로는_영향없음(self, tmp_path, monkeypatch):
        """reconcile 없이 바로 매도하면 정상이다 (대조군)."""
        stats = self._stats(tmp_path, monkeypatch)
        ENTRY, QTY = 100_000_000, 0.001
        stats.record_buy("KRW-BTC", ENTRY * QTY)
        stats.record_trade("KRW-BTC", ENTRY, 105_000_000, QTY,
                           "take_profit", sell_fee=52.5)
        assert abs(stats._get_today_stats()["ending_balance"] - 504_947.5) < 1
