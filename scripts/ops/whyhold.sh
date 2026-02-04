#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/whyhold.sh
#
# 목적: docker logs에서 "가장 최근 1회 사이클"을 사람이 읽기 좋게 출력
# 옵션:
#   -o <file> : 결과를 파일로 저장(동시에 stdout 출력)
# 인자:
#   [TAIL_LINES] : docker logs tail 라인 수(기본 1200)
#
# 사용 예:
#   sudo ./scripts/whyhold.sh
#   sudo ./scripts/whyhold.sh 3000
#   NAME=coinet sudo ./scripts/whyhold.sh
#   sudo ./scripts/whyhold.sh -o /tmp/whyhold.txt 2000

set -euo pipefail

NAME="${NAME:-coinet}"
TAIL_LINES="1200"
OUT=""

# args 파싱
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o)
      OUT="${2:-}"
      if [[ -z "$OUT" ]]; then
        echo "[ERROR] -o requires a file path" >&2
        exit 1
      fi
      shift 2
      ;;
    *)
      TAIL_LINES="$1"
      shift
      ;;
  esac
done

logs="$(sudo docker logs --tail "$TAIL_LINES" "$NAME" 2>/dev/null || true)"
if [[ -z "${logs//[[:space:]]/}" ]]; then
  echo "[ERROR] no logs (container=$NAME). Is it running?" >&2
  exit 1
fi

start_line="$(printf '%s\n' "$logs" | grep -nE '^⏰ 시간:' | tail -n 1 | cut -d: -f1 || true)"
if [[ -z "${start_line}" ]]; then
  msg="[WARN] could not find '^⏰ 시간:' in last $TAIL_LINES lines. Printing last 200 lines instead."
  if [[ -n "$OUT" ]]; then
    { echo "$msg"; printf '%s\n' "$logs" | tail -n 200; } | tee "$OUT"
  else
    echo "$msg" >&2
    printf '%s\n' "$logs" | tail -n 200
  fi
  exit 0
fi

chunk="$(printf '%s\n' "$logs" | tail -n +"$start_line")"
second_time_line="$(printf '%s\n' "$chunk" | grep -nE '^⏰ 시간:' | sed -n '2p' | cut -d: -f1 || true)"

render() {
  if [[ -n "${second_time_line}" ]]; then
    printf '%s\n' "$chunk" | head -n "$((second_time_line - 1))"
  else
    printf '%s\n' "$chunk"
  fi
  echo ""
  echo "----"
  echo "[HINT] wider window: sudo ./scripts/whyhold.sh 3000"
  echo "[HINT] decision-only filter:"
  echo "       sudo docker logs --tail 2000 $NAME | grep -E '⏰ 시간:|모드:|\\[DecisionContext\\]|\\[BudgetContext\\]|\\[BUY_PREVIEW\\]|\\[HOLD_SUMMARY\\]|액션:|확신도|이유:|NewsFilter|EntryGuard|429|ERROR|Exception|Traceback'"
}

if [[ -n "$OUT" ]]; then
  render | tee "$OUT"
else
  render
fi
