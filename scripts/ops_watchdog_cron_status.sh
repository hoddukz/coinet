#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_watchdog_cron_status.sh
#
# P1-594: OPS Watchdog Cron 상태 확인
# - cron 등록 여부
# - 마지막 실행 시간
# - 최근 로그 요약

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CRONTAB_FILE="/etc/crontab"
LOG_FILE="${ROOT}/logs/ops/watchdog_cron.log"
STATE_FILE="${ROOT}/logs/ops/watchdog_state.json"

echo ""
echo "========================================"
echo "  OPS Watchdog Cron 상태"
echo "========================================"
echo ""

# ============================================
# 1. Cron 등록 여부
# ============================================
if [[ -f "$CRONTAB_FILE" ]] && grep -q "ops_watchdog.sh" "$CRONTAB_FILE" 2>/dev/null; then
    CRON_LINE=$(grep "ops_watchdog.sh" "$CRONTAB_FILE")
    # 스케줄 추출 (첫 번째 필드)
    SCHEDULE=$(echo "$CRON_LINE" | awk '{print $1}')
    echo "[CRON_STATUS] installed=YES schedule=${SCHEDULE}"
    echo "  라인: $CRON_LINE"
else
    echo "[CRON_STATUS] installed=NO"
fi
echo ""

# ============================================
# 2. 로그 파일 상태
# ============================================
if [[ -f "$LOG_FILE" ]]; then
    LOG_SIZE=$(du -h "$LOG_FILE" 2>/dev/null | cut -f1)
    LOG_LINES=$(wc -l < "$LOG_FILE" 2>/dev/null || echo "0")
    LAST_MOD=$(stat -c '%Y' "$LOG_FILE" 2>/dev/null || stat -f '%m' "$LOG_FILE" 2>/dev/null || echo "0")
    if [[ "$LAST_MOD" != "0" ]]; then
        LAST_MOD_STR=$(date -d "@$LAST_MOD" '+%Y-%m-%d %H:%M:%S' 2>/dev/null || date -r "$LAST_MOD" '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo "N/A")
    else
        LAST_MOD_STR="N/A"
    fi
    echo "[CRON_STATUS] log_file=${LOG_FILE}"
    echo "  size=${LOG_SIZE} lines=${LOG_LINES}"
    echo "  last_modified=${LAST_MOD_STR}"
else
    echo "[CRON_STATUS] log_file=NOT_FOUND"
fi
echo ""

# ============================================
# 3. 마지막 재시작 정보
# ============================================
if [[ -f "$STATE_FILE" ]]; then
    echo "[CRON_STATUS] last_restart_info:"
    cat "$STATE_FILE" | head -10
else
    echo "[CRON_STATUS] last_restart_info=NONE (아직 재시작 없음)"
fi
echo ""

# ============================================
# 4. 최근 로그 (20줄)
# ============================================
if [[ -f "$LOG_FILE" ]]; then
    echo "[CRON_STATUS] 최근 로그 (tail -20):"
    echo "----------------------------------------"
    tail -20 "$LOG_FILE"
    echo "----------------------------------------"
fi
echo ""

exit 0
