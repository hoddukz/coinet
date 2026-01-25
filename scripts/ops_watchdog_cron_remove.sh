#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_watchdog_cron_remove.sh
#
# P1-594: OPS Watchdog Cron 제거
# - /etc/crontab에서 watchdog 라인 삭제
# - 없으면 성공 처리 (멱등)
# - root 권한 필요

set -uo pipefail

CRONTAB_FILE="/etc/crontab"

# ============================================
# 유효성 검사
# ============================================
if [[ $EUID -ne 0 ]]; then
    echo "[CRON_REMOVE] ERROR: root 권한 필요 (sudo 사용)"
    exit 1
fi

if [[ ! -f "$CRONTAB_FILE" ]]; then
    echo "[CRON_REMOVE] ERROR: $CRONTAB_FILE 없음"
    exit 1
fi

# ============================================
# 존재 여부 확인
# ============================================
if ! grep -q "ops_watchdog.sh" "$CRONTAB_FILE" 2>/dev/null; then
    echo "[CRON_REMOVE] not_found (이미 없음)"
    exit 0
fi

# ============================================
# 제거 (watchdog 관련 라인 + 주석)
# ============================================
# 백업
cp "$CRONTAB_FILE" "${CRONTAB_FILE}.bak"

# watchdog 라인 제거
sed -i '/ops_watchdog.sh/d' "$CRONTAB_FILE"
# P1-594 주석 라인도 제거
sed -i '/P1-594: OPS Watchdog/d' "$CRONTAB_FILE"

# 연속 빈 줄 정리 (3줄 이상 → 2줄로)
sed -i '/^$/N;/^\n$/d' "$CRONTAB_FILE"

echo "[CRON_REMOVE] removed"
echo "  백업: ${CRONTAB_FILE}.bak"
echo ""
echo "  crond 재시작:"
echo "    sudo synoservice --restart crond"

exit 0
