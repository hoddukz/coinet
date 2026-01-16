#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/daily_report.sh
#
# 기본(옵션 없음): 콘솔에 24h 요약 리포트 출력 + 상단에 옵션 안내
# 크론용: --save-only 로 파일 저장만 (콘솔 최소)
#
# 저장 경로(자동 분류):
#   <ROOT>/logs/reports/daily/YYYYMM/daily_report_${NAME}_${SYMBOL}_${TS}.txt
#
# 사용 예:
#   ./scripts/daily_report.sh
#   sudo ./scripts/daily_report.sh --save-only
#   sudo ./scripts/daily_report.sh --save-only -o /volume2/data1/my_project/coinet
#
set -euo pipefail

# ---------- defaults ----------
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT_DIR="$PROJECT_DIR"                   # -o 로 변경 가능
REPORT_TYPE="daily"
NAME="${NAME:-coinet}"
SYMBOL="${SYMBOL:-KRW-BTC}"
SINCE_HOURS="${SINCE_HOURS:-24}"

MODE="print" # print | save-only | save-and-print
QUIET=0

usage() {
  cat <<EOF
[daily_report.sh] options:
  --save-only        저장만 수행(크론용). 콘솔 출력 최소화
  --save             저장 + 콘솔 출력
  -o <dir>           저장 루트 디렉토리 변경 (기본: 프로젝트 루트)
  --quiet            콘솔 출력 더 줄임(저장모드에서 유용)
  -h, --help         도움말

env:
  NAME=coinet
  SYMBOL=KRW-BTC
  SINCE_HOURS=24
EOF
}

# ---------- arg parse ----------
while [[ $# -gt 0 ]]; do
  case "$1" in
    --save-only) MODE="save-only"; shift ;;
    --save)      MODE="save-and-print"; shift ;;
    -o)
      ROOT_DIR="${2:-}"
      if [[ -z "$ROOT_DIR" ]]; then
        echo "[ERROR] -o requires a directory path" >&2
        exit 1
      fi
      shift 2
      ;;
    --quiet) QUIET=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "[ERROR] unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

# ---------- helpers ----------
need_cmd() {
  command -v "$1" >/dev/null 2>&1 || { echo "[ERROR] missing command: $1" >&2; exit 1; }
}

# docker 권한이 없으면 자동으로 sudo docker 사용
docker_cmd() {
  if docker ps >/dev/null 2>&1; then
    echo "docker"
  else
    echo "sudo docker"
  fi
}

DOCKER="$(docker_cmd)"

# ---------- preflight ----------
need_cmd date
need_cmd grep
need_cmd sed
need_cmd tail
need_cmd head
need_cmd awk

# 컨테이너 존재 확인
if ! $DOCKER inspect "$NAME" >/dev/null 2>&1; then
  msg="[ERROR] container not found: $NAME"
  if [[ "$MODE" == "save-only" ]]; then
    # 크론에서는 조용히 실패 로그만 남기고 싶을 수 있어 stderr로만
    echo "$msg" >&2
  else
    echo "$msg" >&2
  fi
  exit 1
fi

# ---------- output paths ----------
TS="$(date '+%Y%m%d_%H%M%S')"
YYYYMM="$(date '+%Y%m')"

REPORT_DIR="${ROOT_DIR}/logs/reports/${REPORT_TYPE}/${YYYYMM}"
REPORT_FILE="${REPORT_DIR}/daily_report_${NAME}_${SYMBOL}_${TS}.txt"

mkdir -p "$REPORT_DIR" || true

# ---------- collect ----------
# 최근 24h 로그를 수집
LOGS="$($DOCKER logs --since "${SINCE_HOURS}h" "$NAME" 2>&1 || true)"

# ---------- build report ----------
build_report() {
  # 헤더
  echo "============================================================"
  echo "📄 DAILY REPORT (last ${SINCE_HOURS}h)"
  echo "  time: $(date '+%Y-%m-%d %H:%M:%S %z')"
  echo "  container: ${NAME}"
  echo "  symbol: ${SYMBOL}"
  echo "============================================================"
  echo ""

  # 1) 에러/예외/레이트리밋 (P1-514: 실제 장애 중심 필터)
  echo "[1] Errors / Exceptions / Rate limits"
  echo "------------------------------------------------------------"
  # P1-514: 운영 장애성 이벤트 중심 필터 + EntryGuard 정책 차단 제외
  echo "$LOGS" \
    | grep -Eai "ERROR|Exception|Traceback|PermissionError|429|503|timeout|rate limit|할당량|quota|RESOURCE_EXHAUSTED|UNAVAILABLE|write failed" \
    | grep -v "EntryGuard.*차단" \
    | tail -n 200 || true
  echo ""

  # 2) HOLD 이유 빈도(최근 24h)
  echo "[2] HOLD reasons (frequency)"
  echo "------------------------------------------------------------"
  # "이유:" 라인만 뽑아서 카운트
  echo "$LOGS" \
    | grep -E "액션: HOLD|이유:" \
    | sed -n 's/.*이유: //p' \
    | awk 'NF{print}' \
    | sort | uniq -c | sort -nr \
    | head -n 30 || true
  echo ""

  # 3) 마지막 사이클 스냅샷 (Decision/Budget 블록 중심)
  echo "[3] Last cycle snapshot (Decision/Budget)"
  echo "------------------------------------------------------------"
  # 마지막 "⏰ 시간:" 블록부터 출력(없으면 마지막 200줄)
  local start_line
  start_line="$(printf '%s\n' "$LOGS" | grep -nE '^⏰ 시간:' | tail -n 1 | cut -d: -f1 || true)"
  if [[ -n "$start_line" ]]; then
    local chunk second_time_line
    chunk="$(printf '%s\n' "$LOGS" | tail -n +"$start_line")"
    second_time_line="$(printf '%s\n' "$chunk" | grep -nE '^⏰ 시간:' | sed -n '2p' | cut -d: -f1 || true)"
    if [[ -n "$second_time_line" ]]; then
      printf '%s\n' "$chunk" | head -n "$((second_time_line - 1))" \
        | grep -E "⏰ 시간:|🔧 모드:|\[DecisionContext\]|\[BudgetContext\]|\[BUY_PREVIEW\]|\[HOLD_SUMMARY\]|액션:|확신도|이유:|보유 원화|보유 KRW|SYNC|EntryGuard|NewsFilter|IN|can_buy|min_order|limit_applied|INSUFFICIENT" \
        || true
    else
      printf '%s\n' "$chunk" \
        | grep -E "⏰ 시간:|🔧 모드:|\[DecisionContext\]|\[BudgetContext\]|\[BUY_PREVIEW\]|\[HOLD_SUMMARY\]|액션:|확신도|이유:|보유 원화|보유 KRW|SYNC|EntryGuard|NewsFilter|IN|can_buy|min_order|limit_applied|INSUFFICIENT" \
        || true
    fi
  else
    printf '%s\n' "$LOGS" | tail -n 200 || true
  fi
  echo ""

  # 4) trading_stats.json 요약(있으면)
  local stats="${ROOT_DIR}/data/trading_stats.json"
  echo "[4] Trading stats summary (data/trading_stats.json)"
  echo "------------------------------------------------------------"
  if [[ -f "$stats" ]]; then
    # jq 없을 수도 있으니, 있으면 jq / 없으면 cat
    if command -v jq >/dev/null 2>&1; then
      jq '{date: .date, total_pnl_krw: .total_pnl_krw, total_pnl_pct: .total_pnl_pct, total_trades: (.all_trades|length)}' "$stats" 2>/dev/null || cat "$stats"
    else
      cat "$stats"
    fi
  else
    echo "(no trading_stats.json found)"
  fi
  echo ""

  # P1-509: 뉴스 필터 차단 통계
  local news_blocked="${ROOT_DIR}/data/news_blocked_events.json"
  echo "[5] News Filter – BUY Block Summary (P1-509)"
  echo "------------------------------------------------------------"
  if [[ -f "$news_blocked" ]]; then
    # Python으로 통계 계산 (jq보다 정확한 날짜 필터링 가능)
    python3 - "$news_blocked" "$SINCE_HOURS" <<'PYEOF' 2>/dev/null || {
import sys
import json
from datetime import datetime, timedelta

events_file = sys.argv[1]
hours = int(sys.argv[2]) if len(sys.argv) > 2 else 24

try:
    with open(events_file, 'r') as f:
        events = json.load(f)
except:
    events = []

cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
filtered = [e for e in events if e.get('timestamp', '') >= cutoff]

if not filtered:
    print(f"- period: last {hours}h")
    print("- blocked_by_news: 0")
    print("- total_blocked_krw: ₩0")
else:
    blocked_krw = [e.get('effective_buy_krw', 0) for e in filtered]
    total = sum(blocked_krw)
    avg = total / len(filtered)
    print(f"- period: last {hours}h")
    print(f"- blocked_by_news: {len(filtered)}")
    print(f"- total_blocked_krw: ₩{total:,.0f}")
    print(f"- avg_blocked_krw: ₩{avg:,.0f}")
    print(f"- min/max_blocked_krw: ₩{min(blocked_krw):,.0f} / ₩{max(blocked_krw):,.0f}")
PYEOF
      # Python 실패 시 fallback (jq)
      if command -v jq >/dev/null 2>&1; then
        local count
        count=$(jq 'length' "$news_blocked" 2>/dev/null || echo "0")
        echo "- blocked_events_total: ${count}"
        echo "(run with Python for detailed stats)"
      else
        echo "(Python/jq not available for stats)"
      fi
    }
  else
    echo "- period: last ${SINCE_HOURS}h"
    echo "- blocked_by_news: 0"
    echo "- total_blocked_krw: ₩0"
    echo "(no news_blocked_events.json found)"
  fi
  echo ""
}

# ---------- execute ----------
if [[ "$MODE" == "print" ]]; then
  # 기본 실행: 옵션 안내를 먼저 보여주고, 리포트 출력
  usage
  echo ""
  build_report

elif [[ "$MODE" == "save-and-print" ]]; then
  # 저장 + 출력
  report="$(build_report)"
  printf '%s\n' "$report" | tee "$REPORT_FILE" >/dev/null
  if [[ $QUIET -eq 0 ]]; then
    echo "$report"
    echo "[SAVED] $REPORT_FILE"
  fi

else # save-only
  # 저장만 (크론용)
  report="$(build_report)"
  printf '%s\n' "$report" > "$REPORT_FILE"
  if [[ $QUIET -eq 0 ]]; then
    echo "[SAVED] $REPORT_FILE"
  fi
fi
