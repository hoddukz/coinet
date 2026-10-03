# Tag: util (1회성 장부 정정 — CLEANUP-R02 Phase 1. 실행 후 보관만)
# Path: /Users/hodduk/Documents/git/coinet/scripts/apply_ledger_adjustment.py

r"""
CLEANUP-R02 Phase 1 — 장부 정정 (Adjustment Record 방식)

설계: docs/work_order/CLEANUP-R02-MASTER.md §4-2

## 왜 필요한가
2026-04~05 reconcile 경로에서 매수 원금이 복원되지 않아 돈이 증발했고(-223,467원),
2026-07~10 반대 방향 버그로 돈이 생성됐다(+약 100,787원). 원인은 2026-10-03에
모두 수정·배포됐으나 **누적 피해액은 장부에 그대로 남아 있다.**

## 방식 — 과거를 재작성하지 않는다
`daily_stats`의 과거 일자 데이터는 **한 글자도 수정하지 않는다.**
오늘 날짜에 `ledger_adjustments` 항목을 **추가**하고 `ending_balance`에만 반영한다.
  원본 기록 + 정정 기록 = 현재 잔액
이렇게 해야 "언제 얼마를 왜 고쳤는지"가 장부에 남아 다음 감사에서 추적된다.

## 정정액 산출 근거
    진실한 현금 = 초기자본 − Σ(실현손익) − Σ(미청산 포지션 원가)

미청산 포지션 원가를 빼는 이유: 그 돈은 현금이 아니라 코인으로 들어가 있다.

함께 수행: 열린 포지션의 `open_buy_costs`를 톰스톤(0) → 실제 원가로 복원.
톰스톤은 "정산 완료"를 뜻하는데 포지션이 열려 있으면 모순이다.
(2026-09-17 ETH 사례: 매수 −51,974와 reconcile 복원 +51,974가 같은 날 상쇄되어
 포지션은 보유 중인데 원금은 현금으로 돌아온 어정쩡한 상태가 됐다)

## 안전장치
  - `--dry-run`(기본): 계산만 출력, 파일 무변경
  - `--apply`: 수행. 수행 전 장부 파일 백업
  - 정정 후 불변식 A가 통과하는지 **스스로 검증**하고, 실패하면 롤백
  - 이미 정정 기록이 있으면 중단 (중복 적용 방지)

사용:
  python3 scripts/apply_ledger_adjustment.py <archive_dir>
  python3 scripts/apply_ledger_adjustment.py <archive_dir> --apply
"""

import json
import os
import shutil
import sys
from datetime import date, datetime

TOL = 1.0
MARKER = "ledger_adjustments"


def _load(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return None


def _open_positions(state_dir):
    """열린 포지션의 (심볼 → 원가) 집계. 단일 계통을 진실로 삼는다."""
    out = {}
    for f in ("long_position_state.json", "short_position_state.json"):
        d = _load(os.path.join(state_dir, f))
        if not d or not d.get("symbol"):
            continue
        if str(d.get("status", "")).upper() not in ("OPEN", "CLOSING"):
            continue
        cost = d.get("entry_price", 0) * d.get("quantity", 0)
        if cost > 0:
            out[d["symbol"]] = out.get(d["symbol"], 0) + cost
    return out


def main():
    apply = "--apply" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    arch = args[0] if args else "/app/archive"
    db_dir, state_dir = os.path.join(arch, "db"), os.path.join(arch, "state")
    stats_path = os.path.join(db_dir, "trading_stats.json")

    data = _load(stats_path)
    if data is None:
        print(f"🔴 장부를 읽을 수 없다: {stats_path}")
        return 1

    daily = data.get("daily_stats", {})
    trades = data.get("all_trades", [])
    if not daily:
        print("🔴 daily_stats가 비어 있다")
        return 1

    today = date.today().isoformat()
    last_key = sorted(daily.keys())[-1]
    tgt = daily.get(today) or daily[last_key]
    tgt_key = today if today in daily else last_key

    if MARKER in tgt:
        print(f"🔴 {tgt_key}에 이미 정정 기록이 있다 → 중복 적용 방지로 중단")
        print(f"   기존: {tgt[MARKER]}")
        return 1

    initial = float(os.getenv("INITIAL_BALANCE", 500000))
    cash = tgt.get("ending_balance", 0)
    realized = sum(t.get("pnl", 0) for t in trades)
    opens = _open_positions(state_dir)
    open_cost = sum(opens.values())

    truth = initial + realized - open_cost
    adjust = truth - cash

    print("=" * 74)
    print(f"장부 정정 — {'실행' if apply else '리허설(파일 무변경)'}")
    print("=" * 74)
    print(f"  대상 일자        : {tgt_key}")
    print(f"  초기자본         : {initial:>12,.0f}원")
    print(f"  실현손익 누계    : {realized:>+12,.0f}원  ({len(trades)}건)")
    print(f"  미청산 포지션 원가: {-open_cost:>+12,.0f}원  {opens or '(없음)'}")
    print(f"  ─────────────────────────────────────")
    print(f"  진실한 현금      : {truth:>12,.0f}원")
    print(f"  현재 장부        : {cash:>12,.0f}원")
    print(f"  **정정액**       : {adjust:>+12,.0f}원")
    print()
    print(f"  검산: {truth:,.0f} + {open_cost:,.0f} = {truth + open_cost:,.0f}"
          f"  vs  {initial:,.0f} {realized:+,.0f} = {initial + realized:,.0f}")

    if abs(adjust) <= TOL:
        print("\n✅ 정정 불필요 (허용오차 내)")
        return 0

    # open_buy_costs 복원 계획
    obc = data.get("open_buy_costs", {})
    plan_obc = {s: c for s, c in opens.items() if obc.get(s, 0) != c}
    if plan_obc:
        print(f"\n  open_buy_costs 복원 예정 (톰스톤/미추적 → 실제 원가):")
        for s, c in plan_obc.items():
            print(f"    {s}: {obc.get(s, '없음')} → {c:,.0f}")

    if not apply:
        print("\n실제 수행: --apply")
        return 0

    bak = stats_path + f".bak_{datetime.now():%Y%m%d_%H%M%S}"
    shutil.copy2(stats_path, bak)
    print(f"\n  백업: {bak}")

    # 🔴 과거 일자는 건드리지 않는다. 오늘 날짜에 정정 기록을 **추가**한다.
    tgt[MARKER] = [{
        "applied_at": datetime.now().isoformat(),
        "amount": round(adjust, 2),
        "reason": "CLEANUP-R02 Phase 1 — 2026-04~10 reconcile 장부 손상 누적 정정",
        "basis": "초기자본 - Σ실현손익 - Σ미청산원가",
        "evidence": "docs/work_order/CLEANUP-R02-MASTER.md §1-3, §4-1",
        "before": round(cash, 2),
        "after": round(cash + adjust, 2),
    }]
    tgt["ending_balance"] = cash + adjust
    for s, c in plan_obc.items():
        obc[s] = c
    data["open_buy_costs"] = obc

    # 자기 검증 — 불변식 A가 통과하는가
    new_cash = tgt["ending_balance"]
    lhs = new_cash + sum(v for v in obc.values() if v > 0)
    rhs = initial + realized
    if abs(lhs - rhs) > TOL:
        print(f"🔴 정정 후에도 불변식 A 위반 ({lhs - rhs:+,.2f}) → 롤백")
        shutil.copy2(bak, stats_path)
        return 1

    with open(stats_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print(f"  ✅ 정정 완료: {cash:,.0f} → {new_cash:,.0f}")
    print(f"  ✅ 불변식 A 자기검증 통과 (좌변 {lhs:,.0f} == 우변 {rhs:,.0f})")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
