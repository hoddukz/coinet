#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_health.sh
#
# P1-604: 운영 상태 종합 진단
# - 1번 명령으로 전체 상태 확인
# - 한 줄 요약 + 상세(옵션)
# - 이상 시 exit code != 0

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONTAINER="coinet"
DATA_DIR="data"
LOG_DIR="logs"
SHORT_STATE="${DATA_DIR}/short_position_state.json"
LONG_STATE="${DATA_DIR}/long_position_state.json"
ENV_FILE=".env"

# 파싱 옵션
VERBOSE=0
for arg in "$@"; do
    case "$arg" in
        -v|--verbose) VERBOSE=1 ;;
    esac
done

# 문제 카운터
ISSUES=0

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
get_env_value() {
    local key="$1"
    local default="$2"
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
# 1. 컨테이너 상태
# ============================================
CONTAINER_STATUS="STOPPED"
if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
    CONTAINER_STATUS="RUNNING"
else
    ISSUES=$((ISSUES + 1))
fi

# ============================================
# 2. 모드 (DRY/LIVE)
# ============================================
DRY_RUN=$(get_env_value "DRY_RUN" "true")
if [[ "$DRY_RUN" == "false" ]]; then
    MODE="LIVE"
else
    MODE="DRY"
fi

# ============================================
# 3. SHORT/LONG 엔진 상태
# ============================================
SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "false")
LONG_ENABLED=$(get_env_value "LONG_TRACK_ENABLED" "false")
SHORT_STR="OFF"
LONG_STR="OFF"
[[ "$SHORT_ENABLED" == "true" ]] && SHORT_STR="ON"
[[ "$LONG_ENABLED" == "true" ]] && LONG_STR="ON"

# ============================================
# 4. 심볼
# ============================================
SYMBOL=""
if [[ -f "$SHORT_STATE" ]]; then
    SYMBOL=$(cat "$SHORT_STATE" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
fi
if [[ -z "$SYMBOL" ]] && [[ -f "$LONG_STATE" ]]; then
    SYMBOL=$(cat "$LONG_STATE" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
fi
if [[ -z "$SYMBOL" ]]; then
    SYMBOL=$(get_env_value "TRADING_SYMBOL" "KRW-BTC")
fi

# ============================================
# 5. 포지션 상태
# ============================================
SHORT_POS="NONE"
LONG_POS="NONE"
SHORT_PNL=""
LONG_PNL=""

if [[ -f "$SHORT_STATE" ]]; then
    SHORT_POS="OPEN"
    SHORT_ENTRY=$(cat "$SHORT_STATE" 2>/dev/null | grep -oP '"entry_price":\s*\K[0-9.]+' || echo "")
    SHORT_QTY=$(cat "$SHORT_STATE" 2>/dev/null | grep -oP '"quantity":\s*\K[0-9.]+' || echo "")
    [[ -n "$SHORT_ENTRY" ]] && SHORT_PNL="qty=${SHORT_QTY} entry=${SHORT_ENTRY}"
fi

if [[ -f "$LONG_STATE" ]]; then
    LONG_POS="OPEN"
    LONG_ENTRY=$(cat "$LONG_STATE" 2>/dev/null | grep -oP '"entry_price":\s*\K[0-9.]+' || echo "")
    LONG_QTY=$(cat "$LONG_STATE" 2>/dev/null | grep -oP '"quantity":\s*\K[0-9.]+' || echo "")
    [[ -n "$LONG_ENTRY" ]] && LONG_PNL="qty=${LONG_QTY} entry=${LONG_ENTRY}"
fi

# ============================================
# 6. Last Cycle (최근 로그에서)
# ============================================
LAST_CYCLE="N/A"
if [[ "$CONTAINER_STATUS" == "RUNNING" ]]; then
    CYCLE_LOG=$($DOCKER_CMD logs --tail 200 "$CONTAINER" 2>&1 | grep -E '\[CYCLE_SUMMARY\]|\[CYCLE\]' | tail -1 || echo "")
    if [[ -n "$CYCLE_LOG" ]]; then
        # 시간 추출 시도
        LAST_CYCLE=$(echo "$CYCLE_LOG" | grep -oP '\d{4}-\d{2}-\d{2} \d{2}:\d{2}' | tail -1 || echo "")
        [[ -z "$LAST_CYCLE" ]] && LAST_CYCLE="recent"
    fi
fi

# ============================================
# 7. Watchdog 상태
# ============================================
WATCHDOG_ENABLED=$(get_env_value "OPS_WATCHDOG_ENABLED" "0")
WATCHDOG_STR="OFF"
[[ "$WATCHDOG_ENABLED" == "1" ]] && WATCHDOG_STR="ON"

# ============================================
# 8. 최근 에러 (최근 50줄에서 ERROR 카운트)
# ============================================
RECENT_ERRORS=0
if [[ "$CONTAINER_STATUS" == "RUNNING" ]]; then
    # docker logs는 stdout/stderr 모두 출력하므로 임시파일로 처리
    TMP_LOG=$(mktemp)
    $DOCKER_CMD logs --tail 50 "$CONTAINER" > "$TMP_LOG" 2>&1
    RECENT_ERRORS=$(grep -ciE '\[ERROR\]|Exception|Traceback' "$TMP_LOG" 2>/dev/null || echo "0")
    rm -f "$TMP_LOG"
    # 숫자만 추출
    RECENT_ERRORS=$(echo "$RECENT_ERRORS" | grep -oE '^[0-9]+' | head -1)
    [[ -z "$RECENT_ERRORS" ]] && RECENT_ERRORS=0
fi
if [[ "$RECENT_ERRORS" -gt 0 ]]; then
    ISSUES=$((ISSUES + 1))
fi

# ============================================
# 9. State 파일 건강
# ============================================
STATE_HEALTH="OK"
CORRUPT_COUNT=$(ls -1 "$DATA_DIR"/*.corrupt.* 2>/dev/null | wc -l | tr -d ' \n' || echo "0")
[[ ! "$CORRUPT_COUNT" =~ ^[0-9]+$ ]] && CORRUPT_COUNT=0
if [[ "$CORRUPT_COUNT" -gt 0 ]]; then
    STATE_HEALTH="WARN(${CORRUPT_COUNT}corrupt)"
fi

# ============================================
# 10. 최신 Daily Report
# ============================================
LATEST_REPORT="N/A"
if [[ -d "$LOG_DIR/daily" ]]; then
    LATEST_REPORT=$(ls -1t "$LOG_DIR/daily/"*.json 2>/dev/null | head -1 || echo "")
    if [[ -n "$LATEST_REPORT" ]]; then
        LATEST_REPORT=$(basename "$LATEST_REPORT")
    else
        LATEST_REPORT="N/A"
    fi
fi

# ============================================
# 11. Uptime
# ============================================
UPTIME_STR="N/A"
if [[ "$CONTAINER_STATUS" == "RUNNING" ]]; then
    UPTIME=$($DOCKER_CMD inspect --format='{{.State.StartedAt}}' "$CONTAINER" 2>/dev/null || echo "")
    if [[ -n "$UPTIME" ]]; then
        START_TS=$(date -d "$UPTIME" +%s 2>/dev/null || date -j -f "%Y-%m-%dT%H:%M:%S" "${UPTIME%%.*}" +%s 2>/dev/null || echo "0")
        NOW_TS=$(date +%s)
        if [[ "$START_TS" != "0" ]]; then
            DIFF=$((NOW_TS - START_TS))
            HOURS=$((DIFF / 3600))
            MINS=$(((DIFF % 3600) / 60))
            UPTIME_STR="${HOURS}h${MINS}m"
        fi
    fi
fi

# ============================================
# 출력
# ============================================
echo ""
echo "========================================"
echo "  P1-604 OPS Health Check"
echo "========================================"

# 한 줄 요약
SUMMARY="[OPS_HEALTH] container=$CONTAINER_STATUS mode=$MODE short=$SHORT_STR long=$LONG_STR symbol=$SYMBOL"
if [[ "$SHORT_POS" == "OPEN" ]] || [[ "$LONG_POS" == "OPEN" ]]; then
    SUMMARY="$SUMMARY pos=OPEN"
else
    SUMMARY="$SUMMARY pos=NONE"
fi
SUMMARY="$SUMMARY errors=$RECENT_ERRORS state=$STATE_HEALTH uptime=$UPTIME_STR"
echo ""
echo "$SUMMARY"
echo ""

# 상세 출력 (verbose 또는 기본)
if [[ $VERBOSE -eq 1 ]] || [[ $ISSUES -gt 0 ]]; then
    echo "----------------------------------------"
    echo "  상세 정보"
    echo "----------------------------------------"
    echo "  Container: $CONTAINER_STATUS (uptime=$UPTIME_STR)"
    echo "  Mode: $MODE"
    echo "  SHORT: $SHORT_STR (pos=$SHORT_POS) $SHORT_PNL"
    echo "  LONG:  $LONG_STR (pos=$LONG_POS) $LONG_PNL"
    echo "  Symbol: $SYMBOL"
    echo "  Last Cycle: $LAST_CYCLE"
    echo "  Watchdog: $WATCHDOG_STR"
    echo "  Recent Errors: $RECENT_ERRORS"
    echo "  State Health: $STATE_HEALTH"
    echo "  Latest Report: $LATEST_REPORT"
    echo "----------------------------------------"
fi

# 문제 있으면 표시
if [[ $ISSUES -gt 0 ]]; then
    echo ""
    echo "[OPS_HEALTH] ISSUES FOUND: $ISSUES"
    echo ""
    exit 1
else
    echo "[OPS_HEALTH] ALL OK"
    echo ""
    exit 0
fi
