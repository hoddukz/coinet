# Tag: testfile (CLEANUP-R02 Phase 2 — 불변식 진입 차단 게이트)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_entry_gate_invariant.py

r"""
CLEANUP-R02 Phase 2 — 불변식 MAJOR 시 신규 진입 차단

가장 중요한 성질 두 가지:
  1. MAJOR면 **신규 진입**을 막는다
  2. **청산·손절은 절대 막지 않는다** — 출구를 막으면 손실 포지션이 갇혀
     계좌가 녹는다 (북극성 1순위 위반)

소스 수준 검사로 "게이트가 존재하고, 출구 경로에는 걸리지 않는지"를 고정한다.
전체 사이클 통합 테스트는 외부 의존이 많아 골든마스터(고정 입력)로 다룬다.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _src(path):
    return open(path, encoding="utf-8").read()


class TestContextField:
    def test_CycleContext에_entry_blocked가_있다(self):
        from src.cycle import CycleContext
        f = CycleContext.__dataclass_fields__
        assert "entry_blocked" in f
        assert "entry_block_reason" in f
        assert f["entry_blocked"].default is False, "기본값은 차단 해제여야 한다"


class TestEntryGates:
    def test_LONG_진입에_게이트가_있다(self):
        """⚠️ `ctx.entry_blocked`는 파일에 여러 곳 있다(불변식 게이트 + 매수 기록 불일치
        차단). "첫 번째"를 집으면 엉뚱한 곳을 본다 — 2026-10-05에 실제로 깨졌다.
        **판정 줄 자체**로 특정한다.
        """
        s = _src("src/cycle/long_cycle.py")
        gate = next((l for l in s.split("\n")
                     if "long_decision_action == LongAction.BUY and ctx.entry_blocked" in l), None)
        assert gate is not None, "LONG 진입 게이트(BUY + entry_blocked)가 없다"
        i = s.find(gate)
        assert "LongAction.HOLD" in s[i:i + 400], "차단 시 HOLD로 전환해야 한다"

    def test_SHORT_진입에_게이트가_있다(self):
        s = _src("src/cycle/short_cycle.py")
        assert "ctx.entry_blocked" in s, "SHORT 진입 게이트가 없다"

    def test_main이_불변식을_검사하고_전달한다(self):
        s = _src("main.py")
        assert "check_all" in s and "entry_allowed" in s, "불변식 검사가 없다"
        assert "entry_blocked=_inv_blocked" in s, "ctx로 전달하지 않는다"

    def test_검사실패가_사이클을_죽이지_않는다(self):
        """감시 장치가 거래를 멈추면 안 된다."""
        s = _src("main.py")
        i = s.find("from src.monitoring.invariants import")
        block = s[max(0, i - 200):i + 1600]
        assert "except Exception" in block, "검사 예외가 격리되지 않았다"
        assert "사이클은 계속" in block


class TestExitNeverBlocked:
    """🔴 가장 중요한 성질 — 출구는 절대 막지 않는다."""

    def test_청산경로에_게이트가_없다(self):
        for path, exits in [
            ("src/cycle/long_cycle.py", ["LongExitAction", "execute_sell"]),
            ("src/cycle/short_cycle.py", ["execute_sell"]),
        ]:
            s = _src(path)
            for token in exits:
                for idx in _all_idx(s, token):
                    window = s[max(0, idx - 500):idx]
                    assert "ctx.entry_blocked" not in window, (
                        f"{path}의 청산 경로({token}) 바로 앞에 진입 게이트가 있다 — "
                        f"출구를 막으면 계좌가 녹는다"
                    )

    def test_게이트는_진입_분기_안에만_있다(self):
        """불변식 게이트는 BUY 분기와 같은 줄에 있어야 한다 (청산 경로 보호)."""
        s = _src("src/cycle/long_cycle.py")
        gate = next((l for l in s.split("\n")
                     if "LongAction.BUY and ctx.entry_blocked" in l), None)
        assert gate is not None, "게이트가 BUY 분기와 결합돼 있지 않다"


class TestBuyWriteFailureBlocks:
    """체결 후 기록이 일부 실패하면 다음 진입을 멈춘다.

    체결 롤백은 불가능하므로(이미 거래소에서 완료) 할 수 있는 것은
    **반영을 최대한 보장하고, 실패를 숨기지 않고, 다음 진입을 멈추는 것**이다.
    """

    def test_BuyResult가_실패목록을_담는다(self):
        from src.order_executor import BuyResult
        r = BuyResult(success=True)
        assert hasattr(r, "write_failures")
        assert r.write_failures == [], "기본값은 빈 리스트여야 한다"

    def test_execute_buy가_실패를_수집한다(self):
        s = _src("src/order_executor.py")
        assert "_write_failures" in s, "기록 실패를 수집하지 않는다"
        # 네 계통 전부 try로 감싸고 실패를 모으는가
        assert s.count("_write_failures.append") >= 4, \
            "일부 계통의 실패가 수집되지 않는다 (장부/단일/pm/멀티 4곳)"

    def test_실패를_조용히_넘기지_않는다(self):
        s = _src("src/order_executor.py")
        assert "INCONSISTENT" in s, "불일치를 명시적으로 보고하지 않는다"
        assert "send_error_alert" in s, "알림을 보내지 않는다"

    def test_양_트랙_호출부가_진입을_멈춘다(self):
        for path in ("src/cycle/long_cycle.py", "src/cycle/short_cycle.py"):
            s = _src(path)
            assert "write_failures" in s, f"{path}가 기록 실패를 확인하지 않는다"
            i = s.find("write_failures")
            assert "entry_blocked = True" in s[i:i + 500], \
                f"{path}가 불일치 시 진입을 멈추지 않는다"

    def test_LONG의_두_매수경로_모두_확인한다(self):
        """주 매수와 DCA 매수 둘 다 검사해야 한다."""
        s = _src("src/cycle/long_cycle.py")
        assert "dca_buy_result, 'write_failures'" in s, "DCA 경로 누락"
        assert "long_buy_result, 'write_failures'" in s, "주 매수 경로 누락"


def _all_idx(s, token):
    out, i = [], s.find(token)
    while i >= 0:
        out.append(i)
        i = s.find(token, i + 1)
    return out
