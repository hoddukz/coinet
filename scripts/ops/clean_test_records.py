#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops/clean_test_records.py
"""
장부·이력에서 **테스트 합성 레코드**를 제거한다 (CLEANUP-R02-BACKLOG §7).

왜 필요한가
  테스트가 운영 경로(`archive/db/`)에 직접 써서 이력이 오염됐다.
  로컬 `position_history.json` 149건 중 **148건이 합성**, 실거래는 1건이었다.
  피해가 '보기 흉함'에서 끝나지 않는다:

    - C5 감사가 "18종 중 18종 0건"을 보고했다 (정본으로는 8종)
    - **불변식 C가 MAJOR를 띄운다** → `BLOCKED_INVARIANT` → **신규 진입 전면 차단**
      (`src/cycle/long_cycle.py:418`, `short_cycle.py:407`)
      로컬 실측: 건수 -92건 / 손익 -115,207원 괴리 — 전부 합성 레코드 탓

  ⚠️ 2026-10-11 기준 **NAS 정본(`coinet-phase3/archive/db`)은 깨끗하다**(제외 0건).
     오염은 리포 옆 아카이브에서만 확인됐다.

판별 로직은 **C5와 공유한다** (`audit_config_wiring._synthetic_why`).
같은 판정을 두 벌 쓰면 갈라진다 — X-08(pnl 수식 6종)에서 겪은 그대로다.

재발 방지는 이 스크립트가 아니라 루트 `conftest.py`가 한다 (ARCHIVE_DIR 격리).
이건 **이미 생긴 오염을 치우는** 1회성 도구다.

사용:
  python scripts/ops/clean_test_records.py archive/db/position_history.json
      → 기본은 **드라이런**. 무엇을 지울지만 보여준다
  python scripts/ops/clean_test_records.py archive/db/position_history.json --apply
      → 백업(`.bak_<타임스탬프>`)을 만들고 실제로 제거한다
"""

import argparse
import datetime as dt
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from audit_config_wiring import _synthetic_why  # noqa: E402  판별 로직 단일화


def _records_key(data):
    """position_history는 records, trading_stats는 all_trades를 쓴다."""
    if isinstance(data, dict):
        for k in ("records", "all_trades"):
            if k in data and isinstance(data[k], list):
                return k
    return None


def clean(path, apply=False):
    if not os.path.exists(path):
        print(f"❌ 파일이 없다: {path}")
        return 1
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"❌ 읽을 수 없다: {path} — {e}")
        return 1

    key = _records_key(data)
    if key is None:
        print(f"❌ records/all_trades 배열을 찾을 수 없다: {path}")
        return 1

    rows = data[key]
    keep, drop = [], []
    for r in rows:
        why = _synthetic_why(r) if isinstance(r, dict) else None
        (drop if why else keep).append((r, why))

    print(f"파일: {os.path.relpath(path, ROOT)}  (`{key}` {len(rows)}건)")
    print(f"  유지 {len(keep)}건 / 제거 {len(drop)}건")
    if drop:
        by_why = {}
        for _, why in drop:
            by_why[why] = by_why.get(why, 0) + 1
        for why, n in sorted(by_why.items()):
            print(f"    {why:28s} {n}건")
        print("  제거 예시 3건:")
        for r, why in drop[:3]:
            print(f"    [{why}] {r.get('exit_time') or r.get('entry_time')} "
                  f"{r.get('track')} {r.get('exit_reason')!r} "
                  f"entry_reason={r.get('entry_reason')!r} pnl={r.get('pnl')}")
    if keep:
        print("  유지 예시 3건:")
        for r, _ in keep[:3]:
            print(f"    {r.get('exit_time') or r.get('entry_time')} "
                  f"{r.get('track')} {r.get('exit_reason')!r} pnl={r.get('pnl')}")

    if not drop:
        print("✅ 합성 레코드가 없다 — 할 일 없음")
        return 0

    if not apply:
        print("\n드라이런이다. 실제로 지우려면 --apply 를 붙인다.")
        return 0

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = f"{path}.bak_{stamp}"
    shutil.copy2(path, backup)

    data[key] = [r for r, _ in keep]
    if "count" in data:
        data["count"] = len(data[key])   # position_history가 쓰는 필드
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)   # 원자적 교체 — 중간에 깨진 파일을 남기지 않는다

    print(f"\n✅ {len(drop)}건 제거. 백업: {os.path.relpath(backup, ROOT)}")
    print("   ⚠️ 불변식 기준선(baseline)을 쓰는 검사가 있다 — 제거 후 재확인할 것")
    return 0


def main():
    ap = argparse.ArgumentParser(description="테스트 합성 레코드 제거 (기본 드라이런)")
    ap.add_argument("paths", nargs="+", help="position_history.json / trading_stats.json")
    ap.add_argument("--apply", action="store_true", help="실제로 제거한다 (백업 생성)")
    a = ap.parse_args()
    rc = 0
    for p in a.paths:
        print("=" * 72)
        rc |= clean(p, a.apply)
    print("=" * 72)
    return rc


if __name__ == "__main__":
    sys.exit(main())
