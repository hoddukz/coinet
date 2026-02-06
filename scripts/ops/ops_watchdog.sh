#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_watchdog.sh
#
# P1-593 + P1-594: OPS Watchdog - 자동 재시작 + 상태 기반 안전 복구
# - 컨테이너 다운/스테일 감지 시 자동 복구
# - ops_start 경로만 사용 (P1-589 가드 유지)
# - LIVE 자동 재시작은 기본 비활성
# - 재시작 루프 방지 쿨다운 지원
#
# 사용법:
#   OPS_WATCHDOG_ENABLED=1 sudo -E ./scripts/ops_watchdog.sh
#   또는 cron에서:
#   */5 * * * * OPS_WATCHDOG_ENABLED=1 /path/to/scripts/ops_watchdog.sh >> /path/to/logs/ops/watchdog_cron.log 2>&1

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# ============================================
# 환경변수 기본값
# ============================================
OPS_WATCHDOG_ENABLED="${OPS_WATCHDOG_ENABLED:-0}"
OPS_WD_STALE_MINUTES="${OPS_WD_STALE_MINUTES:-90}"
OPS_WD_ASSUME_YES="${OPS_WD_ASSUME_YES:-1}"
OPS_WD_ALLOW_LIVE_AUTORESTART="${OPS_WD_ALLOW_LIVE_AUTORESTART:-0}"
OPS_WD_COOLDOWN_MINUTES="${OPS_WD_COOLDOWN_MINUTES:-30}"
OPS_WD_LOG_MAX_KB="${OPS_WD_LOG_MAX_KB:-1024}"

CONTAINER="coinet"
ENV_FILE=".env"
OPS_LOG_DIR="logs/ops"
STATE_FILE="${OPS_LOG_DIR}/watchdog_state.json"
TODAY=$(date '+%Y%m%d')
LOG_FILE="${OPS_LOG_DIR}/watchdog_${TODAY}.log"

# ============================================
# Docker 명령어 결정 (NAS: /usr/local/bin/docker)
# ============================================
if /usr/local/bin/docker ps &>/dev/null 2>&1; then
    DOCKER_CMD="/usr/local/bin/docker"
elif docker ps &>/dev/null 2>&1; then
    DOCKER_CMD="docker"
else
    DOCKER_CMD="sudo docker"
fi

# ============================================
# 헬퍼 함수
# ============================================
log_wd() {
    local ts=$(date '+%Y-%m-%d %H:%M:%S')
    echo "[WD] ts=$ts $*" | tee -a "$LOG_FILE"
}

get_env_value() {
    local key="$1"
    local default="${2:-}"
    if [[ -f "$ENV_FILE" ]]; then
        local val=$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | cut -d'=' -f2 | tr -d '"' | tr -d "'" || echo "")
        if [[ -n "$val" ]]; then
            echo "$val"
            return
        fi
    fi
    echo "$default"
}

# ============================================
# 디렉토리 생성
# ============================================
mkdir -p "$OPS_LOG_DIR"

# ============================================
# P1-594: 로그 로테이션 (watchdog_cron.log)
# ============================================
CRON_LOG_FILE="${OPS_LOG_DIR}/watchdog_cron.log"
if [[ -f "$CRON_LOG_FILE" ]]; then
    LOG_SIZE_KB=$(du -k "$CRON_LOG_FILE" 2>/dev/null | cut -f1 || echo "0")
    if [[ "$LOG_SIZE_KB" -gt "$OPS_WD_LOG_MAX_KB" ]]; then
        mv -f "$CRON_LOG_FILE" "${CRON_LOG_FILE}.1"
        echo "[WD] log rotated: ${CRON_LOG_FILE} (${LOG_SIZE_KB}KB > ${OPS_WD_LOG_MAX_KB}KB)"
    fi
fi

# ============================================
# 0. 활성화 체크
# ============================================
if [[ "$OPS_WATCHDOG_ENABLED" != "1" ]]; then
    echo "[WD] disabled (OPS_WATCHDOG_ENABLED != 1)"
    exit 0
fi

log_wd "action=CHECK stale_min=$OPS_WD_STALE_MINUTES cooldown_min=$OPS_WD_COOLDOWN_MINUTES"

# ============================================
# 1. 현재 모드 확인
# ============================================
DRY_RUN=$(get_env_value "DRY_RUN" "true")
if [[ "$DRY_RUN" == "false" ]]; then
    MODE="LIVE"
else
    MODE="DRY"
fi

# ============================================
# 2. 쿨다운 체크
# ============================================
check_cooldown() {
    if [[ ! -f "$STATE_FILE" ]]; then
        return 0  # 쿨다운 없음
    fi

    local last_restart_ts=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"last_restart_ts":\s*\K[0-9]+' || echo "0")
    local now_ts=$(date +%s)
    local cooldown_sec=$((OPS_WD_COOLDOWN_MINUTES * 60))
    local elapsed=$((now_ts - last_restart_ts))

    if [[ $elapsed -lt $cooldown_sec ]]; then
        local remaining=$(((cooldown_sec - elapsed) / 60))
        log_wd "action=SKIP_COOLDOWN elapsed_min=$((elapsed / 60)) remaining_min=$remaining"
        return 1  # 쿨다운 중
    fi

    return 0  # 쿨다운 종료
}

# ============================================
# 3. 컨테이너 상태 체크
# ============================================
CONTAINER_RUNNING=0
if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
    CONTAINER_RUNNING=1
fi

# ============================================
# 4. 스테일 체크 (최근 CYCLE_SUMMARY)
# ============================================
STALE=0
LAST_CYCLE="N/A"

if [[ $CONTAINER_RUNNING -eq 1 ]]; then
    # 최근 N분간의 로그에서 CYCLE_SUMMARY 찾기
    SINCE="${OPS_WD_STALE_MINUTES}m"
    LAST_CYCLE_LINE=$($DOCKER_CMD logs --since "$SINCE" "$CONTAINER" 2>&1 | grep '\[CYCLE_SUMMARY\]' | tail -1 || echo "")

    if [[ -z "$LAST_CYCLE_LINE" ]]; then
        STALE=1
        LAST_CYCLE="NONE_IN_${OPS_WD_STALE_MINUTES}m"
    else
        # 타임스탬프 추출 (로그 형식: 2026-01-25 12:34:56 [CYCLE_SUMMARY] ...)
        LAST_CYCLE=$(echo "$LAST_CYCLE_LINE" | grep -oP '^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}' || echo "FOUND")
    fi
fi

# ============================================
# 5. FAIL 조건 판정
# ============================================
FAIL=0
REASON=""

if [[ $CONTAINER_RUNNING -eq 0 ]]; then
    FAIL=1
    REASON="CONTAINER_DOWN"
elif [[ $STALE -eq 1 ]]; then
    FAIL=1
    REASON="STALE"
fi

# ============================================
# 6. 정상 상태면 종료
# ============================================
if [[ $FAIL -eq 0 ]]; then
    log_wd "action=OK container=RUNNING last_cycle=$LAST_CYCLE mode=$MODE"
    exit 0
fi

# ============================================
# 7. FAIL 상태 - 복구 필요
# ============================================
log_wd "action=FAIL_DETECTED reason=$REASON last_cycle=$LAST_CYCLE mode=$MODE"

# LIVE 자동 재시작 차단 체크
if [[ "$MODE" == "LIVE" ]] && [[ "$OPS_WD_ALLOW_LIVE_AUTORESTART" != "1" ]]; then
    log_wd "action=BLOCKED_LIVE reason=OPS_WD_ALLOW_LIVE_AUTORESTART=0"
    echo ""
    echo "[WD] ⚠️  LIVE 자동 재시작이 비활성화되어 있습니다."
    echo "    OPS_WD_ALLOW_LIVE_AUTORESTART=1 설정 필요"
    exit 1
fi

# 쿨다운 체크
if ! check_cooldown; then
    exit 0
fi

# ============================================
# 8. 복구 실행
# ============================================
log_wd "action=RESTART_BEGIN reason=$REASON mode=$MODE"

# 8.1 현재 상태 기록
echo ""
echo "[WD] ========== 복구 전 상태 =========="
$DOCKER_CMD ps -a --filter "name=$CONTAINER" 2>/dev/null || true
echo ""
$DOCKER_CMD logs --tail 10 "$CONTAINER" 2>&1 || true
echo "[WD] ===================================="
echo ""

# 8.2 컨테이너 중지 (실행 중이면)
if [[ $CONTAINER_RUNNING -eq 1 ]]; then
    log_wd "action=STOP_CONTAINER"
    ./scripts/ops_stop.sh >/dev/null 2>&1 || true
    sleep 2
fi

# 8.3 ops_start 호출
log_wd "action=START_CONTAINER assume_yes=$OPS_WD_ASSUME_YES"

if [[ "$OPS_WD_ASSUME_YES" == "1" ]]; then
    export OPS_START_ASSUME_YES=1
fi

./scripts/ops_start.sh
START_RESULT=$?

# ============================================
# 9. 상태 저장
# ============================================
NOW_TS=$(date +%s)
cat > "$STATE_FILE" <<EOF
{
  "last_restart_ts": $NOW_TS,
  "last_restart_time": "$(date '+%Y-%m-%d %H:%M:%S')",
  "last_reason": "$REASON",
  "last_mode": "$MODE",
  "result": $START_RESULT
}
EOF

if [[ $START_RESULT -eq 0 ]]; then
    log_wd "action=RESTART_SUCCESS reason=$REASON mode=$MODE"
else
    log_wd "action=RESTART_FAILED reason=$REASON mode=$MODE exit_code=$START_RESULT"
fi

exit $START_RESULT
