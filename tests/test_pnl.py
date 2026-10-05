# Tag: testfile (손익 계산 단일 진입점 — X-08 회귀 방지)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_pnl.py

r"""
pnl 계산 단일 진입점 테스트

핵심 성질:
  1. 왕복 수수료(매수+매도)를 차감한다 — 현금 흐름으로 검산됨
  2. 장부와 히스토리가 같은 값을 쓴다 → 어긋날 수 없다
  3. 잘못된 입력에 예외를 던지지 않는다 — 청산 경로가 끊기면 포지션이 갇힌다
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.trading.pnl import compute_pnl, compute_pnl_pct, compute_fees  # noqa: E402

RATE = 0.0005


class TestCashFlowCorrectness:
    """실제 현금 흐름과 일치해야 한다."""

    def test_현금흐름_검산(self):
        """500,000원 → 100,000 매수 → +5% 매도 → 실제 손익 +4,895원"""
        spent = 100_000
        entry = 1_000_000.0
        qty = (spent - spent * RATE) / entry      # 수수료 뺀 금액으로 코인 매수
        exit_p = entry * 1.05

        received = exit_p * qty - exit_p * qty * RATE
        true_pnl = received - spent

        got = compute_pnl(entry, exit_p, qty, fee_rate=RATE)
        assert abs(got - true_pnl) < 1.0, \
            f"계산 {got:+,.2f} vs 실제 현금흐름 {true_pnl:+,.2f}"

    def test_매도수수료만_빼면_과대계상된다(self):
        """기존 trading_stats 수식이 틀렸음을 고정한다."""
        e, x, q = 675.348, 676.0, 160.4833
        correct = compute_pnl(e, x, q, fee_rate=RATE)
        sell_only = (x - e) * q - x * q * RATE
        assert correct < sell_only, "왕복이 매도만보다 작아야 한다"
        buy_fee = e * q * RATE
        assert abs((sell_only - correct) - buy_fee) < 0.01, \
            "차이가 정확히 매수 수수료여야 한다"

    def test_실측_ONDO_레코드와_일치(self):
        """position_history 실제 기록값과 맞는가 (2026-10-05 NAS 실측)."""
        for e, x, q, expected in [
            (675.3480, 676.0, 160.4833, -4.00),
            (676.3500, 666.0, 160.2753, -1766.00),
        ]:
            got = compute_pnl(e, x, q, fee_rate=RATE)
            assert abs(got - expected) < 1.0, \
                f"entry={e} exit={x}: 계산 {got:+.2f} vs 기록 {expected:+.2f}"


class TestExplicitFees:
    def test_실제_매도수수료를_주면_그것을_쓴다(self):
        e, x, q = 100.0, 110.0, 10.0
        got = compute_pnl(e, x, q, sell_fee=7.0, fee_rate=RATE)
        expected = (x - e) * q - (e * q * RATE) - 7.0
        assert abs(got - expected) < 1e-9

    def test_양쪽_실제수수료를_주면_추정하지_않는다(self):
        e, x, q = 100.0, 110.0, 10.0
        got = compute_pnl(e, x, q, buy_fee=3.0, sell_fee=7.0)
        assert abs(got - ((x - e) * q - 10.0)) < 1e-9


class TestNeverRaises:
    """🔴 청산 경로에서 예외가 나면 포지션이 갇힌다 (북극성 1순위)."""

    def test_0이나_음수_입력에_예외없이_0반환(self):
        for args in [(0, 100, 1), (100, 0, 1), (100, 110, 0),
                     (-1, 100, 1), (100, -1, 1), (100, 110, -1)]:
            assert compute_pnl(*args) == 0.0
            assert compute_pnl_pct(*args) == 0.0
            assert compute_fees(*args) == 0.0


class TestPct:
    def test_분모는_매수원가(self):
        e, x, q = 1000.0, 1100.0, 10.0
        pct = compute_pnl_pct(e, x, q, fee_rate=RATE)
        pnl = compute_pnl(e, x, q, fee_rate=RATE)
        assert abs(pct - pnl / (e * q)) < 1e-12

    def test_수수료가_손익률에_반영된다(self):
        e, x, q = 1000.0, 1100.0, 10.0
        pct = compute_pnl_pct(e, x, q, fee_rate=RATE)
        assert pct < 0.10, "수수료를 빼면 +10%보다 작아야 한다"
        assert pct > 0.09


class TestSingleSourceOfTruth:
    """pnl 계산이 이 모듈에만 있어야 한다."""

    def test_다른_파일에_중복수식이_없다(self):
        import glob
        import re
        bad = []
        for f in glob.glob("src/**/*.py", recursive=True) + ["main.py"]:
            if "__pycache__" in f or f.endswith("pnl.py"):
                continue
            try:
                lines = open(f, encoding="utf-8").read().split("\n")
            except OSError:
                continue
            for i, ln in enumerate(lines, 1):
                m = re.search(r"^\s*(?:self\.)?pnl\s*=\s*(.+)$", ln)
                if not m:
                    continue
                expr = m.group(1)
                if "compute_pnl" in expr:
                    continue           # 올바른 호출
                if "exit" in expr or "result.price" in expr:
                    bad.append(f"{f}:{i}  {ln.strip()}")
        assert not bad, (
            "pnl을 직접 계산하는 곳이 남아 있다 — src/trading/pnl.py를 쓸 것:\n  "
            + "\n  ".join(bad)
        )


# ══════════════════════════════════════════════════════════════
# "1회 계산해서 전달" — 여러 번 반영/누락 방지
# ══════════════════════════════════════════════════════════════
class TestComputeOnce:
    """같은 거래의 pnl을 여러 곳에서 각자 계산하면, 입력이 조금만 달라도
    장부·히스토리·state 값이 어긋난다. 특히 LIVE에서 실제 수수료와
    추정이 다를 때 그렇다. 계산 지점을 1회로 묶는 것이 근본 해법이다.
    """

    def test_record_trade가_pnl을_받는다(self):
        import inspect
        from src.trading_stats import TradingStats
        sig = inspect.signature(TradingStats.record_trade)
        assert "pnl" in sig.parameters, "record_trade가 pnl을 받지 않는다"
        assert sig.parameters["pnl"].default is None, "기본값 None(하위호환)이어야 한다"

    def test_받은_pnl을_그대로_쓴다(self, tmp_path, monkeypatch):
        """🔴 장부가 자기 계산으로 덮어쓰면 히스토리와 어긋난다."""
        monkeypatch.setenv("FEE_RATE", "0.0005")
        from src.trading_stats import TradingStats
        s = TradingStats(initial_balance=500_000,
                         data_file=str(tmp_path / "ts.json"))
        s.record_buy("KRW-BTC", 100_000)
        s.record_trade("KRW-BTC", 100_000_000, 105_000_000, 0.001,
                       "take_profit", sell_fee=52.5, pnl=12_345.0)
        assert abs(s.all_trades[-1].pnl - 12_345.0) < 1e-6, \
            "넘긴 pnl을 무시하고 재계산했다"
        st = s._get_today_stats()
        assert abs(st["total_pnl"] - 12_345.0) < 1e-6, "장부에 다른 값이 들어갔다"

    def test_state_함수들이_pnl을_받는다(self):
        import inspect
        from src.state import multi_positions, long_position_state, short_position_state
        for fn, name in [
            (multi_positions.MultiPositionManager.close_position, "multi_positions"),
            (long_position_state.close_position, "long_position_state"),
            (short_position_state.close_position, "short_position_state"),
        ]:
            sig = inspect.signature(fn)
            assert "pnl" in sig.parameters, f"{name}.close_position이 pnl을 받지 않는다"

    def test_order_executor가_실제수수료로_1회_계산한다(self):
        """추정 대신 거래소가 준 실제 수수료를 써야 LIVE에서 어긋나지 않는다."""
        s = open("src/order_executor.py", encoding="utf-8").read()
        i = s.find("pnl = compute_pnl(entry_price, result.price")
        assert i > 0, "주 계산 지점을 찾을 수 없다"
        block = s[i:i + 220]
        assert "sell_fee=" in block, \
            "실제 매도 수수료를 넘기지 않는다 — LIVE에서 추정과 어긋난다"

    def test_호출부가_pnl을_전달한다(self):
        """record_trade와 state 함수 호출에 pnl=이 붙어 있는가."""
        s = open("src/order_executor.py", encoding="utf-8").read()
        i = s.find("self.trading_stats.record_trade(")
        assert i > 0
        assert "pnl=pnl" in s[i:i + 500], "record_trade에 pnl을 넘기지 않는다"
        # state 전달 — 최소 1곳 이상
        assert s.count("pnl=pnl)") + s.count("pnl=pnl,") >= 4, \
            "state 함수들에 pnl 전달이 누락됐다"
