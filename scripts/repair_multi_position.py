# Tag: util (1회성 복구 — CLEANUP-R02 Phase 2. 실행 후 보관만)
# Path: /Users/hodduk/Documents/git/coinet/scripts/repair_multi_position.py

r"""
CLEANUP-R02 Phase 2 — 멀티 계통 레거시 불일치 복구 (1회성)

배경:
  A1 버그(reconcile_all의 DRY_RUN 가드 부재)로 2026-04~09 동안 LONG 포지션이
  멀티 계통에서 반복 삭제됐다. 단일 계통(`long_position_state`)은 DRY_RUN 가드로
  보호돼 살아남았고, 그 결과 두 계통이 어긋난 채 굳었다.

  A1 수정(2026-10-03 배포)은 **미래의 재발만** 막는다. 이미 소실된 멀티 기록은
  자동 복구되지 않는다. 그대로 두면 불변식 B가 영구히 MAJOR를 보고해
  신규 진입이 차단된다.

복구 방침:
  단일 계통이 보유한 **실측값**(symbol/quantity/entry_price/entry_time)으로
  멀티 계통에 포지션을 복원한다. 추측값을 만들지 않는다.
  단일 계통에 포지션이 없으면 아무것도 하지 않는다.

안전장치:
  - `--dry-run`(기본): 무엇을 할지만 출력하고 파일을 건드리지 않는다
  - `--apply`: 실제 수행. 수행 전 멀티 파일을 백업한다
  - 멀티에 이미 같은 심볼이 있으면 건너뛴다 (중복 생성 방지)
  - `entry_time`을 원본값으로 되돌린다 (보유시간·타임아웃 판정 보존)

사용:
  python3 scripts/repair_multi_position.py            # 리허설
  python3 scripts/repair_multi_position.py --apply    # 실행
"""

import json
import os
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TRACKS = [
    ("LONG", "long_position_state.json", "long_positions.json"),
    ("SHORT", "short_position_state.json", "short_positions.json"),
]


def _load(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return None


def repair(state_dir: str, apply: bool) -> int:
    mode = "실행" if apply else "리허설(파일 무변경)"
    print("=" * 74)
    print(f"멀티 계통 레거시 불일치 복구 — {mode}")
    print(f"state_dir: {state_dir}")
    print("=" * 74)

    repaired = 0
    for track, single_f, multi_f in TRACKS:
        single = _load(os.path.join(state_dir, single_f))
        multi_path = os.path.join(state_dir, multi_f)
        multi = _load(multi_path) or {"version": 1, "positions": []}

        if not single or not single.get("symbol"):
            print(f"\n[{track}] 단일 계통에 포지션 없음 → 할 일 없음")
            continue
        if str(single.get("status", "")).upper() not in ("OPEN", "CLOSING"):
            print(f"\n[{track}] 단일 상태={single.get('status')} → 복구 대상 아님")
            continue

        symbol = single["symbol"]
        qty = single.get("quantity", 0)
        price = single.get("entry_price", 0)
        entry_time = single.get("entry_time")

        existing = [p for p in multi.get("positions", []) if p.get("symbol") == symbol]
        if existing:
            print(f"\n[{track}] {symbol} 이미 멀티에 존재 → 건너뜀")
            continue
        if qty <= 0 or price <= 0:
            print(f"\n[{track}] {symbol} 값이 비정상(qty={qty} price={price}) → 중단")
            continue

        print(f"\n[{track}] 복구 대상")
        print(f"  symbol      : {symbol}")
        print(f"  quantity    : {qty}")
        print(f"  entry_price : {price:,.0f}")
        print(f"  entry_time  : {entry_time}  ← 원본 보존")
        print(f"  진입액      : {qty * price:,.0f}원")

        if not apply:
            repaired += 1
            continue

        shutil.copy2(multi_path, multi_path + f".bak_{datetime.now():%Y%m%d_%H%M%S}") \
            if os.path.exists(multi_path) else None

        new_pos = {
            "id": f"{track.lower()}_{symbol.replace('KRW-', '').lower()}_repair_"
                  f"{datetime.now():%Y%m%d%H%M%S}",
            "symbol": symbol,
            "entry_price": price,
            "quantity": qty,
            "entry_time": entry_time,       # 원본 보존 — 보유시간 판정이 어긋나지 않게
            "status": single.get("status", "OPEN"),
            "entry_reason": "CLEANUP-R02 A1 레거시 불일치 복구 (단일 계통 실측값)",
            "allocation_pct": 1.0,
            "used_reserve": single.get("used_reserve", False),
            "reserve_pct": single.get("reserve_pct", 0.0),
            "meta": {"repaired_from": single_f, "repaired_at": datetime.now().isoformat()},
        }
        multi.setdefault("positions", []).append(new_pos)
        multi["last_update"] = datetime.now().isoformat()
        with open(multi_path, "w", encoding="utf-8") as f:
            json.dump(multi, f, indent=2, ensure_ascii=False)
        print(f"  → {multi_f}에 복원 완료 (id={new_pos['id']})")
        repaired += 1

    print("\n" + "=" * 74)
    print(f"{'복구' if apply else '복구 예정'} {repaired}건")
    if not apply and repaired:
        print("실제 수행: --apply")
    print("=" * 74)
    return repaired


if __name__ == "__main__":
    apply = "--apply" in sys.argv
    sd = next((a for a in sys.argv[1:] if not a.startswith("--")), "/app/archive/state")
    repair(sd, apply)
