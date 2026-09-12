# Tag: util (CLEANUP-R02 Phase 0 산출물 — Replay/Shadow Ledger. 읽기 전용)
# Path: /Users/hodduk/Documents/git/coinet/scripts/replay_ledger.py

r"""
CLEANUP-R02 Phase 0 — Replay / Shadow Ledger (읽기 전용)

목적: 원본 거래 기록을 독립적으로 재생해 현재 장부와 대조하고,
      차이가 발생한 지점을 날짜·거래 단위로 특정한다.

설계: docs/work_order/CLEANUP-R02-MASTER.md §3-3

⚠️ 읽기 전용. 운영 파일에 쓰지 않는다. 입력은 복사본만 사용한다.

답해야 할 열린 질문 (마스터 §10):
  #1 7/31 LONG 매수가 왜 차감되지 않았나
  #2 그 버그가 현재도 살아있나
  #3 all_trades 214건이 완전한가
  #4 4~5월 누수의 정확한 경로
  #5 6월 정상화가 코드 수정 없이 일어난 이유

⚠️ 알려진 한계 (2026-09-12 자기 검토에서 발견 — 결과 해석 시 반드시 감안)

  1. **미청산 포지션이 보이지 않는다.**
     매수 이벤트를 `position_history`의 `entry_*` 필드로 복원하는데,
     해당 레코드는 **청산 시점에만** 생성된다. 아직 열려 있거나 유령 레코드
     (`reconcile_*`/`closed_*`)만 있는 진입은 재생에서 통째로 빠진다.
     실제로 2026-09-11 진입한 BTC(74,395원)는 `reconcile_cleared` 레코드만 있어
     이 도구에 잡히지 않는다.
     → **정정액 산출 시 열린 포지션을 별도로 더해야 한다.**

  2. **부분익절 진입 수량이 과소 추정된다.**
     `qty = Σ(청산 레코드 수량)`으로 복원하는데, 2026-08-23 이전 거래는
     TP1/TP2 레코드가 누락돼 있어 합이 실제 진입 수량보다 작다.

  3. **`all_trades`에 매수가 없다.** 따라서 "매수가 장부에서 차감됐는지"는
     이 도구로 검증할 수 없다. 일별 장부 변화와의 대조로 간접 추정할 뿐이다.

사용: venv/bin/python scripts/replay_ledger.py <데이터디렉토리>
"""

import json
import os
import sys
from collections import defaultdict
from datetime import datetime

INITIAL_BALANCE = 500_000
FEE_RATE = 0.0005
GHOST_PREFIXES = ("closed_", "reconcile_")


def _dt(s):
    return datetime.fromisoformat(str(s).replace("Z", ""))


def load(data_dir):
    ts = json.load(open(os.path.join(data_dir, "trading_stats.json")))
    ph = json.load(open(os.path.join(data_dir, "position_history.json")))
    records = ph["records"] if isinstance(ph, dict) else ph
    return ts["daily_stats"], ts["all_trades"], records


# ──────────────────────────────────────────────────────────────
# 1. 원천 사실 진단 — 재생이 가능한 데이터인가
# ──────────────────────────────────────────────────────────────
def diagnose_sources(daily, trades, records):
    print("=" * 78)
    print("[1] 원천 사실 진단 — 무엇이 기록돼 있고 무엇이 없는가")
    print("=" * 78)

    actions = defaultdict(int)
    for t in trades:
        actions[t.get("action", "?")] += 1
    print(f"  all_trades          : {len(trades)}건  {dict(actions)}")

    if actions.get("BUY", 0) == 0:
        print("  🔴 매수 기록이 0건이다.")
        print("     record_buy()는 ending_balance를 즉시 변형만 하고 흔적을 남기지 않는다.")
        print("     → 장부만으로는 '매수가 차감됐는지' 사후 확인이 불가능하다.")
        print("     → 이것이 7/31 미차감을 5개월간 발견 못 한 구조적 원인이다. (#1)")

    coin = [r for r in records if r.get("track") in ("LONG", "SHORT")]
    ghost = [r for r in coin if str(r.get("exit_reason", "")).startswith(GHOST_PREFIXES)]
    real = [r for r in coin if not str(r.get("exit_reason", "")).startswith(GHOST_PREFIXES)]
    print(f"  position_history    : {len(records)}건 (코인 {len(coin)}, "
          f"실거래 {len(real)}, 유령 {len(ghost)})")

    print(f"\n  ▸ 대조: all_trades 매도 {len(trades)}건  vs  position_history 실거래 {len(real)}건")
    if len(trades) != len(real):
        print(f"    ⚠️ {abs(len(trades) - len(real))}건 불일치 — 두 파일의 진실이 다르다 (#3)")

    pnl_ts = sum(t.get("pnl", 0) for t in trades)
    pnl_ph = sum(r.get("pnl", 0) for r in real)
    print(f"  ▸ pnl 합계: all_trades {pnl_ts:+,.0f}원  vs  position_history {pnl_ph:+,.0f}원")
    print(f"    차이 {pnl_ts - pnl_ph:+,.0f}원  ← 불변식 C가 감시할 지점")
    return real, pnl_ts, pnl_ph


# ──────────────────────────────────────────────────────────────
# 2. Shadow Ledger 재생 — position_history에서 매수/매도 이벤트 복원
# ──────────────────────────────────────────────────────────────
def build_events(real_records):
    """position_history에서 Financial Event를 복원한다.

    all_trades에 매수가 없으므로 position_history의 entry_* 필드로 매수를 복원한다.
    부분익절로 같은 진입이 여러 레코드에 걸쳐 나타나므로,
    (symbol, entry_time, entry_price)를 하나의 진입으로 묶는다.
    """
    entries = {}
    for r in real_records:
        key = (r["symbol"], str(r.get("entry_time", ""))[:19], round(r.get("entry_price", 0), 4))
        entries.setdefault(key, []).append(r)

    events = []
    for (symbol, entry_time, entry_price), group in entries.items():
        qty = sum(g.get("quantity", 0) for g in group)  # 분할 청산분 합 = 진입 수량
        events.append({
            "time": entry_time,
            "type": "BUY_FILL",
            "symbol": symbol,
            "price": entry_price,
            "quantity": qty,
            "cash_delta": -(entry_price * qty * (1 + FEE_RATE)),
            "parts": len(group),
        })
        for g in group:
            events.append({
                "time": str(g.get("exit_time", ""))[:19],
                "type": "SELL_FILL",
                "symbol": symbol,
                "price": g.get("exit_price", 0),
                "quantity": g.get("quantity", 0),
                "cash_delta": entry_price * g.get("quantity", 0) * (1 + FEE_RATE) + g.get("pnl", 0),
                "pnl": g.get("pnl", 0),
                "reason": g.get("exit_reason", ""),
            })
    events.sort(key=lambda e: e["time"])
    return events


def replay(events):
    cash = float(INITIAL_BALANCE)
    open_cost = defaultdict(float)
    for e in events:
        cash += e["cash_delta"]
        if e["type"] == "BUY_FILL":
            open_cost[e["symbol"]] += -e["cash_delta"]
        else:
            open_cost[e["symbol"]] -= (e["cash_delta"] - e.get("pnl", 0))
            if abs(open_cost[e["symbol"]]) < 1e-6:
                open_cost.pop(e["symbol"], None)
    return cash, dict(open_cost)


# ──────────────────────────────────────────────────────────────
# 3. 대조
# ──────────────────────────────────────────────────────────────
def compare(daily, shadow_cash, open_cost, pnl_ts, pnl_ph):
    ks = sorted(daily.keys())
    actual = daily[ks[-1]].get("ending_balance", 0)

    print("\n" + "=" * 78)
    print("[2] Shadow Ledger vs 현재 장부")
    print("=" * 78)
    print(f"  Shadow Ledger 재생 결과 : {shadow_cash:>12,.0f}원")
    print(f"  현재 장부 ending_balance: {actual:>12,.0f}원")
    print(f"  차이                    : {shadow_cash - actual:>+12,.0f}원")
    if open_cost:
        print(f"  ⚠️ 미청산 잔여: {open_cost}")

    print("\n  [불변식 A] ending_balance + Σ(미청산원금) == 초기자본 + Σ(실현손익)")
    for label, pnl in (("all_trades 기준", pnl_ts), ("position_history 기준", pnl_ph)):
        expected = INITIAL_BALANCE + pnl
        gap = actual - expected
        mark = "✅ 통과" if abs(gap) < 1 else f"🚨 위반 {gap:+,.0f}원"
        print(f"    {label:24s}: 좌변 {actual:>10,.0f}  우변 {expected:>10,.0f}  {mark}")


def find_divergence(daily, events):
    """일별로 Shadow Ledger와 실제 장부의 변화량을 대조해 차이 지점을 특정한다."""
    by_day = defaultdict(float)
    for e in events:
        by_day[e["time"][:10]] += e["cash_delta"]

    print("\n" + "=" * 78)
    print("[3] 차이 발생 지점 (일별, 1,000원 이상)")
    print("=" * 78)
    print("  날짜         장부변화    Shadow변화        차이  비고")
    print("  " + "-" * 68)

    ks = sorted(daily.keys())
    total = 0.0
    rows = []
    for k in ks:
        v = daily[k]
        actual_chg = v.get("ending_balance", 0) - v.get("starting_balance", 0)
        shadow_chg = by_day.get(k, 0.0)
        gap = actual_chg - shadow_chg
        total += gap
        if abs(gap) >= 1000:
            rows.append((k, actual_chg, shadow_chg, gap))

    for k, a, s, g in rows:
        note = "장부가 덜 반영" if g < 0 else "장부가 더 반영"
        print(f"  {k}  {a:>+10,.0f}  {s:>+10,.0f}  {g:>+10,.0f}  {note}")
    print("  " + "-" * 68)
    print(f"  차이 발생일 {len(rows)}일 / 누적 차이 {total:+,.0f}원")
    return rows


def main():
    data_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    daily, trades, records = load(data_dir)

    real, pnl_ts, pnl_ph = diagnose_sources(daily, trades, records)
    events = build_events(real)
    shadow_cash, open_cost = replay(events)
    compare(daily, shadow_cash, open_cost, pnl_ts, pnl_ph)
    find_divergence(daily, events)

    print("\n" + "=" * 78)
    print("※ 읽기 전용 실행. 운영 파일 무변경.")
    print("=" * 78)


if __name__ == "__main__":
    main()
