#!/usr/bin/env bash
# whyhold.sh
# 목적: docker logs에서 "가장 최근 1회 사이클"을 사람이 읽기 좋게 잘라서 출력
#
# 사용:
#   sudo ./whyhold.sh
#   sudo ./whyhold.sh 2000        # tail 라인 수 조정 (기본 1200)
#   NAME=coinet sudo ./whyhold.sh # 컨테이너명 오버라이드
#
set -euo pipefail

NAME="${NAME:-coinet}"
TAIL_LINES="${1:-1200}"

logs="$(sudo docker logs --tail "$TAIL_LINES" "$NAME" 2>/dev/null || true)"

if [[ -z "${logs//[[:space:]]/}" ]]; then
  echo "[ERROR] no logs (container=$NAME). Is it running?" >&2
  exit 1
fi

# 마지막 "⏰ 시간:" 라인의 라인번호
start_line="$(printf '%s\n' "$logs" | grep -nE '^⏰ 시간:' | tail -n 1 | cut -d: -f1 || true)"

if [[ -z "${start_line}" ]]; then
  echo "[WARN] could not find '^⏰ 시간:' in last $TAIL_LINES lines. Printing last 200 lines instead." >&2
  printf '%s\n' "$logs" | tail -n 200
  exit 0
fi

# 마지막 사이클 시작점부터 끝까지
chunk="$(printf '%s\n' "$logs" | tail -n +"$start_line")"

# (드물게) chunk에 시간이 2번 이상 있으면 두 번째 시간 직전까지 컷
second_time_line="$(printf '%s\n' "$chunk" | grep -nE '^⏰ 시간:' | sed -n '2p' | cut -d: -f1 || true)"

if [[ -n "${second_time_line}" ]]; then
  printf '%s\n' "$chunk" | head -n "$((second_time_line - 1))"
else
  printf '%s\n' "$chunk"
fi

echo ""
echo "----"
echo "[HINT] Wider window: sudo ./whyhold.sh 3000"
echo "[HINT] Quick filter example:"
echo "       sudo docker logs --tail 2000 $NAME | grep -E '⏰ 시간:|모드:|\\[DecisionContext\\]|\\[BudgetContext\\]|\\[BUY_PREVIEW\\]|\\[HOLD_SUMMARY\\]|액션:|확신도|이유:|NewsFilter|EntryGuard|429|ERROR|Exception|Traceback'"
