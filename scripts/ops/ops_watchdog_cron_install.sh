#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_watchdog_cron_install.sh
#
# P1-594: OPS Watchdog Cron 설치
# - /etc/crontab에 watchdog 라인 등록
# - 중복 등록 방지 (멱등)
# - root 권한 필요

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CRONTAB_FILE="/etc/crontab"

# 환경변수 기본값
OPS_WD_CRON_EVERY_MIN="${OPS_WD_CRON_EVERY_MIN:-5}"

# ============================================
# 유효성 검사
# ============================================
if [[ $EUID -ne 0 ]]; then
    echo "[CRON_INSTALL] ERROR: root 권한 필요 (sudo 사용)"
    exit 1
fi

if [[ ! -f "$CRONTAB_FILE" ]]; then
    echo "[CRON_INSTALL] ERROR: $CRONTAB_FILE 없음"
    exit 1
fi

# 분 간격 유효성 (1~59)
if ! [[ "$OPS_WD_CRON_EVERY_MIN" =~ ^[0-9]+$ ]] || \
   [[ "$OPS_WD_CRON_EVERY_MIN" -lt 1 ]] || \
   [[ "$OPS_WD_CRON_EVERY_MIN" -gt 59 ]]; then
    echo "[CRON_INSTALL] ERROR: OPS_WD_CRON_EVERY_MIN=$OPS_WD_CRON_EVERY_MIN (1~59 범위만 허용)"
    exit 1
fi

# ============================================
# 경로 설정
# ============================================
SCRIPT_PATH="${ROOT}/scripts/ops_watchdog.sh"
LOG_PATH="${ROOT}/logs/ops/watchdog_cron.log"
LOG_DIR="${ROOT}/logs/ops"

# 로그 디렉토리 생성
mkdir -p "$LOG_DIR"

# ============================================
# Cron 라인 생성
# ============================================
CRON_LINE="*/${OPS_WD_CRON_EVERY_MIN}	*	*	*	*	root	OPS_WATCHDOG_ENABLED=1 ${SCRIPT_PATH} >> ${LOG_PATH} 2>&1"

# ============================================
# 중복 체크 (watchdog.sh 경로로 판단)
# ============================================
if grep -q "ops_watchdog.sh" "$CRONTAB_FILE" 2>/dev/null; then
    # 기존 라인 확인
    EXISTING=$(grep "ops_watchdog.sh" "$CRONTAB_FILE")
    echo "[CRON_INSTALL] already_installed"
    echo "  기존 라인: $EXISTING"
    echo ""
    echo "  변경하려면 먼저 remove 후 다시 install:"
    echo "    sudo ./scripts/ops_watchdog_cron_remove.sh"
    echo "    sudo OPS_WD_CRON_EVERY_MIN=${OPS_WD_CRON_EVERY_MIN} ./scripts/ops_watchdog_cron_install.sh"
    exit 0
fi

# ============================================
# Cron 등록
# ============================================
echo "" >> "$CRONTAB_FILE"
echo "# P1-594: OPS Watchdog (auto-restart on container down/stale)" >> "$CRONTAB_FILE"
echo "$CRON_LINE" >> "$CRONTAB_FILE"

echo "[CRON_INSTALL] installed"
echo "  schedule: */${OPS_WD_CRON_EVERY_MIN} (매 ${OPS_WD_CRON_EVERY_MIN}분)"
echo "  script: ${SCRIPT_PATH}"
echo "  log: ${LOG_PATH}"
echo ""
echo "  crond 재시작:"
echo "    sudo synoservice --restart crond"

exit 0
