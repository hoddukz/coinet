# Tag: testfile (CLEANUP-R02 Phase 0 — 골든마스터. 리팩토링 전후 동작 대조)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_golden_master.py

r"""
CLEANUP-R02 Phase 0 — 골든마스터 (고정 입력 주입)

설계: docs/work_order/CLEANUP-R02-MASTER.md §3-1

목적: 리팩토링에서 **깨지면 안 되는 행동**을 고정한다.
      "현재 동작이 옳다"는 뜻이 아니라 "현재 무엇을 하고 있는가"의 기록이다.
      Phase 2에서 버그를 고치면 해당 스냅샷을 의도적으로 갱신하고 사유를 남긴다.

⚠️ "실행해서 출력을 비교"는 불가능하다 — 가격·API·시각·LLM이 비결정적이다.
   따라서 외부 입력을 전부 고정값으로 주입한다.

  고정 입력                     고정 출력 (비교 대상)
  ─────────────                 ──────────────────────
  체결 가격/수량/수수료          장부 변화 (ending_balance, open_buy_costs)
  계좌 잔고·장부 상태            포지션 상태 전이
  현재 시각                      히스토리 레코드
                                 주문 성공/실패 판정

시나리오 6종 (§3-1. 확장 금지 — 이 목록이 Gate 3d 승격 조건과 동일하다):
  1. LONG 정상 진입 → 전량 청산      기준선
  2. LONG 부분익절 3단계             8/23 재발 방어
  3. LONG 손절                       하방방어
  4. reconcile 청산                  7/17 재발 방어
  5. 주문 실패                       X-09 (실패가 조용함)
  6. 재시작 후 상태 복구             X-03 (CLOSING 고착)

실행: venv/bin/python -m pytest tests/test_golden_master.py -v
갱신: GOLDEN_UPDATE=1 venv/bin/python -m pytest tests/test_golden_master.py
      (의도된 동작 변경일 때만. 반드시 사유를 커밋 메시지에 남길 것)
"""

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SNAPSHOT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden")
INITIAL = 500_000
FEE_RATE = 0.0005
FIXED_NOW = datetime(2026, 9, 12, 10, 0, 0)


# ══════════════════════════════════════════════════════════════
# 고정 입력 — 외부 의존을 전부 주입 가능한 형태로 대체
# ══════════════════════════════════════════════════════════════
@dataclass
class FakeTradeResult:
    success: bool
    order_type: str
    symbol: str
    price: float
    quantity: float
    amount: float
    fee: float
    message: str = "fixed"
    timestamp: datetime = FIXED_NOW
    is_dry_run: bool = True
    uuid: Optional[str] = None
    status: str = "FILLED"


class FakeTrader:
    """가격·체결을 고정값으로 반환한다. 네트워크 호출 없음."""

    def __init__(self, price_map, fail_symbols=()):
        self.price_map = price_map
        self.fail_symbols = set(fail_symbols)
        self.calls = []

    def execute_buy(self, symbol, amount_krw):
        self.calls.append(("BUY", symbol, amount_krw))
        if symbol in self.fail_symbols:
            return FakeTradeResult(False, "BUY", symbol, 0, 0, 0, 0,
                                   message="잔고 부족 (고정 입력)")
        price = self.price_map[symbol]
        fee = amount_krw * FEE_RATE
        qty = (amount_krw - fee) / price
        return FakeTradeResult(True, "BUY", symbol, price, qty, amount_krw, fee)

    def execute_sell(self, symbol, quantity=None, sell_all=False):
        self.calls.append(("SELL", symbol, quantity))
        if symbol in self.fail_symbols:
            return FakeTradeResult(False, "SELL", symbol, 0, 0, 0, 0,
                                   message="매도 실패 (고정 입력)")
        price = self.price_map[symbol]
        amount = price * (quantity or 0)
        return FakeTradeResult(True, "SELL", symbol, price, quantity or 0,
                               amount, amount * FEE_RATE)

    def get_current_price(self, symbol):
        return self.price_map.get(symbol, 0)

    def get_position(self, symbol):
        return 0  # DRY_RUN 현행 동작 (X-02)

    def get_balance(self):
        return INITIAL


# ══════════════════════════════════════════════════════════════
# 스냅샷 비교
# ══════════════════════════════════════════════════════════════
def _round_floats(obj, nd=6):
    """부동소수점 잡음을 제거해 비교를 안정화한다."""
    if isinstance(obj, dict):
        return {k: _round_floats(v, nd) for k, v in sorted(obj.items())}
    if isinstance(obj, list):
        return [_round_floats(v, nd) for v in obj]
    if isinstance(obj, float):
        return round(obj, nd)
    return obj


def assert_golden(name: str, actual: dict):
    """스냅샷과 대조. GOLDEN_UPDATE=1이면 갱신한다."""
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    path = os.path.join(SNAPSHOT_DIR, f"{name}.json")
    actual = _round_floats(actual)

    if os.environ.get("GOLDEN_UPDATE") == "1" or not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(actual, f, ensure_ascii=False, indent=2, sort_keys=True)
        if os.environ.get("GOLDEN_UPDATE") != "1":
            pytest.skip(f"스냅샷 신규 생성: {name} — 내용 확인 후 커밋할 것")
        return

    with open(path, "r", encoding="utf-8") as f:
        expected = _round_floats(json.load(f))

    if actual != expected:
        diff = []
        for k in sorted(set(expected) | set(actual)):
            if expected.get(k) != actual.get(k):
                diff.append(f"  {k}:\n    기대 {expected.get(k)}\n    실제 {actual.get(k)}")
        raise AssertionError(
            f"골든마스터 불일치: {name}\n" + "\n".join(diff) +
            "\n\n의도된 변경이면 GOLDEN_UPDATE=1로 갱신하고 사유를 커밋에 남길 것"
        )


# ══════════════════════════════════════════════════════════════
# 장부 시나리오 — TradingStats 직접 구동 (가장 사고가 잦은 층)
# ══════════════════════════════════════════════════════════════
@pytest.fixture
def stats(tmp_path, monkeypatch):
    monkeypatch.setenv("FEE_RATE", str(FEE_RATE))
    monkeypatch.setenv("INITIAL_BALANCE", str(INITIAL))
    from src.trading_stats import TradingStats
    return TradingStats(initial_balance=INITIAL,
                        data_file=str(tmp_path / "trading_stats.json"))


def _ledger_snapshot(stats):
    s = stats._get_today_stats()
    return {
        "ending_balance": s.get("ending_balance", 0),
        # CLEANUP-R02 A2/R-08: open_buy_costs가 daily_stats → 인스턴스 최상위로 이동
        "open_buy_costs": dict(stats.open_buy_costs),
        "trade_count": s.get("trade_count", 0),
        "total_pnl": s.get("total_pnl", 0),
        "wins": s.get("wins", 0),
        "losses": s.get("losses", 0),
        "all_trades_count": len(stats.all_trades),
    }


class TestLedgerGolden:
    """장부 층 골든마스터. 시나리오 1~4는 여기서 재현된다."""

    ENTRY = 100_000_000
    QTY = 0.001
    COST = ENTRY * QTY  # 100,000원

    def test_S1_정상진입_전량청산(self, stats):
        """시나리오 1 — 기준선."""
        stats.record_buy("KRW-BTC", self.COST)
        stats.record_trade("KRW-BTC", self.ENTRY, 105_000_000, self.QTY,
                           "take_profit", sell_fee=52.5)
        assert_golden("S1_정상진입_전량청산", _ledger_snapshot(stats))

    def test_S2_부분익절_3단계(self, stats):
        """시나리오 2 — 2026-08-23 재발 지점.

        partial=True로 3회 청산. 각 회차가 수량 비례분만 복원해야 한다.
        """
        stats.record_buy("KRW-BTC", self.COST)
        for i, (px, q) in enumerate([(102_000_000, 0.0003),
                                     (104_000_000, 0.0003),
                                     (106_000_000, 0.0004)], 1):
            stats.record_trade("KRW-BTC", self.ENTRY, px, q,
                               f"take_profit_{i}", sell_fee=px * q * FEE_RATE,
                               partial=True)
        assert_golden("S2_부분익절_3단계", _ledger_snapshot(stats))

    def test_S3_손절(self, stats):
        """시나리오 3 — 하방방어."""
        stats.record_buy("KRW-BTC", self.COST)
        stats.record_trade("KRW-BTC", self.ENTRY, 95_000_000, self.QTY,
                           "stop_loss", sell_fee=47.5)
        assert_golden("S3_손절", _ledger_snapshot(stats))

    def test_S4_reconcile_청산(self, stats):
        """시나리오 4 — 2026-07-17 재발 지점.

        매도 체결 없이 포지션만 제거되는 경로. restore_open_cost가
        매수원금을 복원해야 한다 (복원 누락 시 돈이 증발한다).
        """
        stats.record_buy("KRW-BTC", self.COST)
        restored = stats.restore_open_cost("KRW-BTC", fallback_amount=self.COST)
        snap = _ledger_snapshot(stats)
        snap["restored_amount"] = restored
        assert_golden("S4_reconcile_청산", snap)

    def test_S4b_reconcile후_실매도_이중복원(self, stats):
        """시나리오 4b — 2026-09-12 발견. **현재 살아있는 버그를 고정한다.**

        reconcile이 open_buy_costs를 비운 뒤 포지션이 다른 계통에 살아남아
        실제 매도까지 가면, record_trade가 fallback으로 원금을 재계산해
        같은 돈을 두 번 복원한다.

        ⚠️ 이 스냅샷은 **버그 동작의 기록**이다. Phase 1/2에서 고치면
           GOLDEN_UPDATE로 갱신하고 사유를 남길 것.
        """
        stats.record_buy("KRW-BTC", self.COST)
        stats.restore_open_cost("KRW-BTC", fallback_amount=self.COST)  # 1차 복원
        stats.record_trade("KRW-BTC", self.ENTRY, 105_000_000, self.QTY,
                           "take_profit", sell_fee=52.5)               # 2차 복원
        snap = _ledger_snapshot(stats)
        snap["_note"] = "이중 복원 버그의 현재 동작 기록 (Phase 1 조사 대상)"
        assert_golden("S4b_reconcile후_실매도_이중복원", snap)

    def test_S5_매수실패는_장부를_건드리지_않는다(self, stats):
        """시나리오 5 — 주문 실패. 실패가 장부에 흔적을 남기면 안 된다.

        `order_executor.execute_buy()`는 체결 실패 시 L128-135에서 조기 return하여
        `record_buy()`(L144)에 도달하지 않는다. 그 제어 흐름을 재현한다.
        """
        trader = FakeTrader({"KRW-BTC": 100_000_000}, fail_symbols=["KRW-BTC"])
        before = _ledger_snapshot(stats)

        result = trader.execute_buy("KRW-BTC", self.COST)
        if result.success:                      # 현행 order_executor의 분기
            stats.record_buy("KRW-BTC", result.amount)
        # else: 조기 return → 장부 미접촉

        after = _ledger_snapshot(stats)
        assert result.success is False
        assert trader.calls == [("BUY", "KRW-BTC", self.COST)], "주문 시도는 있어야 한다"
        assert after == before, "실패한 주문이 장부를 바꾸면 안 된다"
        assert after["ending_balance"] == INITIAL
        assert_golden("S5_매수실패", after)

    def test_S5b_성공경로와_대조(self, stats):
        """S5가 '아무것도 안 해서 통과'하는 게 아님을 보장한다.

        같은 제어 흐름에 성공 결과를 넣으면 장부가 **반드시** 변해야 한다.
        이 테스트가 없으면 S5는 공허한 단언이 된다.
        """
        trader = FakeTrader({"KRW-BTC": 100_000_000})
        before = _ledger_snapshot(stats)

        result = trader.execute_buy("KRW-BTC", self.COST)
        if result.success:
            stats.record_buy("KRW-BTC", result.amount)

        after = _ledger_snapshot(stats)
        assert result.success is True
        assert after != before, "성공 주문은 장부를 바꿔야 한다"
        assert after["ending_balance"] == INITIAL - self.COST
        assert after["open_buy_costs"] == {"KRW-BTC": self.COST}

    def test_S6_일자경계_보유(self, stats):
        """시나리오 6 — 재시작/일자경계. R-08 관련.

        open_buy_costs는 당일 dict 안에 있어 날짜가 바뀌면 사라진다.
        자정을 넘긴 포지션의 매도가 어떻게 복원되는지 고정한다.
        """
        stats.record_buy("KRW-BTC", self.COST)
        today = stats._get_today_stats()
        carried = dict(today.get("open_buy_costs", {}))
        today["open_buy_costs"] = {}  # 일자 경계 재현
        stats.record_trade("KRW-BTC", self.ENTRY, 105_000_000, self.QTY,
                           "take_profit", sell_fee=52.5)
        snap = _ledger_snapshot(stats)
        snap["carried_open_costs"] = carried
        assert_golden("S6_일자경계_보유", snap)


# ══════════════════════════════════════════════════════════════
# 주문 실행 층 — FakeTrader로 체결을 고정
# ══════════════════════════════════════════════════════════════
class TestExecutionGolden:
    """실행 층. 외부 호출을 FakeTrader로 대체해 결정적으로 만든다."""

    def test_고정체결_계산(self):
        """체결 수량·수수료 계산이 고정 입력에서 재현되는가."""
        t = FakeTrader({"KRW-BTC": 100_000_000})
        r = t.execute_buy("KRW-BTC", 100_000)
        assert_golden("E1_고정체결_매수", {
            "success": r.success, "price": r.price,
            "quantity": round(r.quantity, 10), "amount": r.amount, "fee": r.fee,
        })

    def test_주문실패_전파(self):
        """시나리오 5 — 실패가 조용히 성공으로 둔갑하지 않는가 (X-09)."""
        t = FakeTrader({"KRW-BTC": 100_000_000}, fail_symbols=["KRW-BTC"])
        r = t.execute_buy("KRW-BTC", 100_000)
        assert r.success is False
        assert_golden("E2_주문실패", {
            "success": r.success, "quantity": r.quantity,
            "amount": r.amount, "message": r.message,
        })
