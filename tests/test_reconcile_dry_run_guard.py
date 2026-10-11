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
    # ⚠️ 이 setenv는 **경로를 바꾸지 못한다** (2026-10-11 확인).
    #    src/paths/paths.py:20과 src/state/position_history.py:20이 경로를
    #    **import 시점**에 모듈 상수로 굳히기 때문이다. 이 줄이 있는데도
    #    운영 장부가 오염됐다 (CLEANUP-R02-BACKLOG §7).
    #    실제 격리는 루트 `conftest.py`가 한다. 이 줄은 의도 표시용으로만 남긴다.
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

    def test_A2_이중복원이_닫혔다(self, tmp_path, monkeypatch):
        """✅ A2 수정 확인 (2026-10-03).

        이전에는 이 경로가 +100,050원(매수원금+수수료)을 만들어냈다.
        A1 수정으로는 닫히지 않았고(테스트로 확인), `open_buy_costs`를 날짜 독립으로
        옮기고 **톰스톤(0)** 을 도입해서야 닫혔다.

        기전: reconcile이 키를 **삭제**하면 record_trade가 "미추적"으로 보고
             원금을 재계산해 또 복원했다. 이제 0을 남겨 "이미 정산됨"을 알린다.
        """
        stats = self._stats(tmp_path, monkeypatch)
        ENTRY, QTY = 100_000_000, 0.001
        COST = ENTRY * QTY

        stats.record_buy("KRW-BTC", COST)
        stats.restore_open_cost("KRW-BTC", fallback_amount=COST)   # reconcile 복원
        stats.record_trade("KRW-BTC", ENTRY, 105_000_000, QTY,
                           "take_profit", sell_fee=52.5)            # 실매도

        ending = stats._get_today_stats()["ending_balance"]
        # ⚠️ 기대값을 하드코딩하면 수수료 규칙이 바뀔 때마다 깨진다
        #    (2026-10-05 X-08 수정으로 실제로 깨졌다). 모듈에서 계산한다.
        from src.trading.pnl import compute_pnl
        normal = 500_000 + compute_pnl(ENTRY, 105_000_000, QTY, sell_fee=52.5)

        assert abs(ending - normal) < 1, \
            f"이중 복원이 재발했다: {ending:,.1f} (정상 {normal:,.1f}, 차이 {ending-normal:+,.1f})"
        assert stats.open_buy_costs.get("KRW-BTC") == 0.0, "톰스톤이 남아야 한다"

    def test_A2_reconcile_두번불러도_한번만_복원(self, tmp_path, monkeypatch):
        """reconcile이 중복 호출돼도 멱등해야 한다."""
        stats = self._stats(tmp_path, monkeypatch)
        COST = 100_000
        stats.record_buy("KRW-BTC", COST)
        first = stats.restore_open_cost("KRW-BTC", fallback_amount=COST)
        second = stats.restore_open_cost("KRW-BTC", fallback_amount=COST)
        assert first == COST
        assert second == 0, "두 번째 복원은 0이어야 한다 (톰스톤)"
        assert abs(stats._get_today_stats()["ending_balance"] - 500_000) < 1

    def test_A2_톰스톤_위에_재매수_가능(self, tmp_path, monkeypatch):
        """정산된 심볼을 다시 사면 정상 추적돼야 한다."""
        stats = self._stats(tmp_path, monkeypatch)
        stats.record_buy("KRW-BTC", 100_000)
        stats.restore_open_cost("KRW-BTC", fallback_amount=100_000)
        stats.record_buy("KRW-BTC", 70_000)          # 톰스톤 위에 재매수
        assert stats.open_buy_costs["KRW-BTC"] == 70_000, "톰스톤이 누적을 오염시켰다"
        assert abs(stats._get_today_stats()["ending_balance"] - 430_000) < 1

    def test_A2_정상경로는_영향없음(self, tmp_path, monkeypatch):
        """reconcile 없이 바로 매도하면 정상이다 (대조군)."""
        stats = self._stats(tmp_path, monkeypatch)
        ENTRY, QTY = 100_000_000, 0.001
        stats.record_buy("KRW-BTC", ENTRY * QTY)
        stats.record_trade("KRW-BTC", ENTRY, 105_000_000, QTY,
                           "take_profit", sell_fee=52.5)
        from src.trading.pnl import compute_pnl
        expected = 500_000 + compute_pnl(ENTRY, 105_000_000, QTY, sell_fee=52.5)
        assert abs(stats._get_today_stats()["ending_balance"] - expected) < 1


# ══════════════════════════════════════════════════════════════
# A2 마이그레이션 — 구버전 파일에서 과거 잔재를 되살리면 안 된다
# ══════════════════════════════════════════════════════════════
class TestMigration:
    """구버전은 open_buy_costs가 daily_stats[날짜] 안에 있었다.

    자정을 넘기면 소실되고 그 날짜 dict에 화석처럼 남았다.
    실측(2026-10-03 NAS): 과거분 13건 약 902,864원이 남아 있었고 **전부 이미 청산된** 것.
    값을 그대로 살리면 다음 매도 때 재복원되어 없는 돈이 생긴다.
    """

    def _legacy_file(self, tmp_path, legacy_by_date):
        import json
        from datetime import date
        daily = {}
        for d, costs in legacy_by_date.items():
            daily[d] = {
                "date": d, "starting_balance": 500_000, "ending_balance": 500_000,
                "total_pnl": 0, "total_pnl_pct": 0, "trade_count": 0,
                "wins": 0, "losses": 0, "trades": [], "trading_halted": False,
                "open_buy_costs": costs,
            }
        p = tmp_path / "trading_stats.json"
        p.write_text(json.dumps({"daily_stats": daily, "all_trades": []}),
                     encoding="utf-8")
        return str(p)

    def _load(self, path, monkeypatch):
        monkeypatch.setenv("FEE_RATE", "0.0005")
        from src.trading_stats import TradingStats
        return TradingStats(initial_balance=500_000, data_file=path)

    def test_과거날짜_잔재는_톰스톤으로_가져온다(self, tmp_path, monkeypatch):
        """🔴 값을 살리면 재복원되어 돈이 생긴다. 0으로 가져와야 한다."""
        p = self._legacy_file(tmp_path, {
            "2026-05-01": {"KRW-SOL": 250_348.81},
            "2026-06-15": {"KRW-WLD": 230_583.88},
        })
        stats = self._load(p, monkeypatch)
        assert stats.open_buy_costs == {"KRW-SOL": 0.0, "KRW-WLD": 0.0}, \
            "과거 잔재를 값 그대로 살렸다 — 다음 매도 때 돈이 생긴다"

    def test_톰스톤이면_매도시_복원하지_않는다(self, tmp_path, monkeypatch):
        """마이그레이션의 목적 자체를 검증한다."""
        p = self._legacy_file(tmp_path, {"2026-05-01": {"KRW-SOL": 250_348.81}})
        stats = self._load(p, monkeypatch)
        before = stats._get_today_stats()["ending_balance"]
        stats.record_trade("KRW-SOL", 200_000, 210_000, 1.0,
                           "take_profit", sell_fee=105)
        after = stats._get_today_stats()["ending_balance"]
        from src.trading.pnl import compute_pnl
        pnl = compute_pnl(200_000, 210_000, 1.0, sell_fee=105)
        assert abs((after - before) - pnl) < 1, \
            f"원금이 재복원됐다: 변화 {after-before:+,.0f} (pnl만이면 {pnl:+,.0f})"

    def test_당일분은_값을_보존한다(self, tmp_path, monkeypatch):
        """오늘 산 것은 실제 미청산일 수 있으므로 유지해야 한다."""
        from datetime import date
        today = date.today().isoformat()
        p = self._legacy_file(tmp_path, {today: {"KRW-BTC": 74_395.0}})
        stats = self._load(p, monkeypatch)
        assert stats.open_buy_costs == {"KRW-BTC": 74_395.0}, \
            "당일 미청산 원금을 날렸다 — 매도 시 돈이 증발한다"

    def test_daily_stats에서_제거된다(self, tmp_path, monkeypatch):
        p = self._legacy_file(tmp_path, {"2026-05-01": {"KRW-SOL": 1000}})
        stats = self._load(p, monkeypatch)
        assert all("open_buy_costs" not in d for d in stats.daily_stats.values()), \
            "구버전 위치가 남아 있으면 두 곳이 진실을 다투게 된다"
