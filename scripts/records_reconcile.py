#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/records_reconcile.py
"""
trades/ 섀도 기록 ↔ 기존 장부 대조 (2026-11-07)

## 왜 필요한가
`archive/log/{거래소}/trades/` 는 **섀도 모드**다 — 쓰기만 하고 아무도 읽지 않는다.
읽는 쪽이 없는 저장소는 죽는다(`coinet.db/trade_logs` 가 그렇게 0행으로 남았다).
승격하려면 **기존 장부와 같은 말을 하는지** 먼저 확인해야 한다.

## 무엇을 대조하나
```
SELL  trades/ 의 SELL  ↔  trading_stats.all_trades     건수·손익
BUY   trades/ 의 BUY   ↔  (기존 장부에 상대가 없다)     신규 정보
```
기존 장부는 **청산만** 기록한다. BUY 는 이 저장소에만 있는 정보라
대조 대상이 아니라 **증가분**이다.

## 읽기 전용
이 스크립트는 아무것도 쓰지 않는다.

사용:
    python scripts/records_reconcile.py                 # 이번 달
    python scripts/records_reconcile.py --month 2026-11
    python scripts/records_reconcile.py --exchange kis
"""

import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.paths.paths import DB_DIR  # noqa: E402
from src.records import store  # noqa: E402


def _load_stats_trades(month: str):
    p = os.path.join(DB_DIR, "trading_stats.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    return [t for t in d.get("all_trades", [])
            if str(t.get("timestamp") or "")[:7] == month]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exchange", default="coin")
    ap.add_argument("--month", default=datetime.now().strftime("%Y-%m"))
    a = ap.parse_args()

    y, m = (int(x) for x in a.month.split("-"))
    when = datetime(y, m, 1)

    path = store.resolve_path(a.exchange, store.TRADES, when)
    evs = list(store.read_events(a.exchange, store.TRADES, when))
    buys = [e for e in evs if e.get("side") == "BUY"]
    sells = [e for e in evs if e.get("side") == "SELL"]

    print("=" * 68)
    print(f"trades/ ↔ 장부 대조   거래소={a.exchange}  기간={a.month}")
    print(f"파일: {path}")
    print("=" * 68)

    if not evs:
        print("\n기록 없음. (섀도 기록은 2026-11-07부터 시작한다)")
        return 0

    dr = sum(1 for e in evs if e.get("dry_run"))
    print(f"\n[trades/]  총 {len(evs)}건   BUY {len(buys)} / SELL {len(sells)}"
          f"   DRY_RUN {dr} / LIVE {len(evs) - dr}")

    pnl_shadow = sum(float(e.get("pnl") or 0) for e in sells)
    print(f"           SELL 손익 합계 {pnl_shadow:+,.2f}원")

    st = _load_stats_trades(a.month)
    if st is None:
        print("\n[장부] trading_stats.json 없음 — 대조 불가")
        return 0

    pnl_ledger = sum(float(t.get("pnl") or 0) for t in st)
    print(f"\n[장부]     SELL {len(st)}건   손익 합계 {pnl_ledger:+,.2f}원")

    gap_cnt = len(st) - len(sells)
    gap_pnl = pnl_ledger - pnl_shadow
    print(f"\n[대조]     건수 차이 {gap_cnt:+d}   손익 차이 {gap_pnl:+,.2f}원")

    ok = (gap_cnt == 0 and abs(gap_pnl) < 1.0)
    if ok:
        print("           ✅ 일치 — 섀도 기록이 장부와 같은 말을 한다")
    else:
        print("           ⚠️ 불일치")
        print("           섀도 기록은 2026-11-07 배포 이후 거래만 담는다.")
        print("           배포 전 거래가 장부에 있으면 차이는 정상이다.")
        print("           배포 이후 거래에서 벌어지면 그것이 문제다.")

    if buys:
        amt = sum(float(e.get("amount") or 0) for e in buys)
        print(f"\n[증가분]   BUY {len(buys)}건 {amt:,.0f}원 — 기존 장부에 없던 정보다")
        print("           (기존 장부는 청산만 기록하고 매수는 금액만 남긴다)")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
