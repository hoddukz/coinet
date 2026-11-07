#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_report.py
"""
ops/ 집계 — "뭐가 몇 번 났나 / 늘고 있나" (2026-11-07)

## 왜 필요한가
`error.log` 는 **사람이 읽는** 자유 텍스트라 집계가 안 된다.
"스키마 누락이 이번 주에 몇 번 났나", "늘고 있나"를 답할 수 없었다.
`ops/` 는 kind·severity 가 붙은 JSONL 이라 셀 수 있다. 이 도구가 그걸 센다.

읽기 전용.

사용:
    python scripts/ops_report.py                    # 이번 달 요약
    python scripts/ops_report.py --kind ENTRY_BLOCK # 특정 종류만
    python scripts/ops_report.py --daily            # 일별 추이
    python scripts/ops_report.py --exchange kis
"""

import argparse
import collections
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.records import store  # noqa: E402

SEV_ORDER = {"CRITICAL": 0, "MAJOR": 1, "MINOR": 2, "INFO": 3}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exchange", default="coin")
    ap.add_argument("--month", default=datetime.now().strftime("%Y-%m"))
    ap.add_argument("--kind", default="", help="이 종류만 본다")
    ap.add_argument("--daily", action="store_true", help="일별 추이")
    ap.add_argument("--tail", type=int, default=0, help="최근 N건 원문")
    a = ap.parse_args()

    y, m = (int(x) for x in a.month.split("-"))
    when = datetime(y, m, 1)
    path = store.resolve_path(a.exchange, store.OPS, when)
    evs = list(store.read_events(a.exchange, store.OPS, when))
    if a.kind:
        evs = [e for e in evs if e.get("kind") == a.kind]

    print("=" * 70)
    print(f"ops 집계   거래소={a.exchange}  기간={a.month}"
          + (f"  종류={a.kind}" if a.kind else ""))
    print(f"파일: {path}")
    print("=" * 70)

    if not evs:
        print("\n기록 없음. (ops 수집은 2026-11-07부터 시작한다)")
        return 0

    print(f"\n총 {len(evs)}건\n")

    by_kind = collections.Counter(e.get("kind", "?") for e in evs)
    by_sev = collections.Counter(e.get("severity", "?") for e in evs)

    print("── 심각도별 ──")
    for s, n in sorted(by_sev.items(), key=lambda x: SEV_ORDER.get(x[0], 9)):
        print(f"  {s:<10} {n:>6}건")

    print("\n── 종류별 ──")
    for k, n in by_kind.most_common():
        sample = next(e for e in evs if e.get("kind") == k)
        print(f"  {k:<24} {n:>6}건   예: {str(sample.get('message'))[:40]}")

    if a.daily:
        print("\n── 일별 추이 ──")
        per_day = collections.defaultdict(collections.Counter)
        for e in evs:
            per_day[str(e.get("ts", ""))[:10]][e.get("kind", "?")] += 1
        for d in sorted(per_day):
            tot = sum(per_day[d].values())
            top = ", ".join(f"{k}:{v}" for k, v in per_day[d].most_common(3))
            print(f"  {d}  총 {tot:>4}건   {top}")

    # 주의가 필요한 것만 따로
    serious = [e for e in evs if e.get("severity") in ("CRITICAL", "MAJOR")]
    if serious:
        print(f"\n🔴 MAJOR 이상 {len(serious)}건")
        for e in serious[-10:]:
            print(f"  {str(e.get('ts'))[:19]} [{e.get('kind')}] "
                  f"{e.get('source')} — {str(e.get('message'))[:50]}")
    else:
        print("\n✅ MAJOR 이상 없음")

    if a.tail:
        print(f"\n── 최근 {a.tail}건 원문 ──")
        for e in evs[-a.tail:]:
            print(f"  {str(e.get('ts'))[:19]} [{e.get('severity')}] "
                  f"{e.get('kind')} | {e.get('source')} | {e.get('message')} "
                  f"| {e.get('detail')}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
