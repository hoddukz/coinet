#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_stop.sh
#
# P1-585 + P1-588: 운영 안전 정지 스크립트
# - 상태 요약 출력 후 안전하게 컨테이너 중단
# - 포지션 보유 시 경고
# - 절대 exit 1 하지 않음 (운영 스크립트)

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONTAINER="coinet"
FORCE="${1:-}"
DATA_DIR="data"
STATE_FILE="${DATA_DIR}/short_position_state.json"
ENV_FILE=".env"

# ============================================
# 헬퍼 함수
# ============================================
get_env_value() {
    local key="$1"
    local default="${2:-UNKNOWN}"
    if [[ -f "$ENV_FILE" ]]; then
        local val=$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | cut -d'=' -f2 | tr -d '"' | tr -d "'" || echo "")
        if [[ -n "$val" ]]; then
            echo "$val"
            return
        fi
    fi
    echo "$default"
}

get_status_line() {
    # 컨테이너 미실행 시
    if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
        echo "[OPS_STOP] container=STOPPED"
        return
    fi

    # mode
    local DRY_RUN=$(get_env_value "DRY_RUN" "UNKNOWN")
    local MODE="UNKNOWN"
    if [[ "$DRY_RUN" == "false" ]]; then MODE="LIVE"; fi
    if [[ "$DRY_RUN" == "true" ]]; then MODE="DRY"; fi

    # short
    local SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "UNKNOWN")
    local SHORT="UNKNOWN"
    if [[ "$SHORT_ENABLED" == "true" ]]; then SHORT="ON"; fi
    if [[ "$SHORT_ENABLED" == "false" ]]; then SHORT="OFF"; fi

    # profile
    local PROFILE=$(get_env_value "SHORT_PROFILE" "standard")

    # symbol
    local SYMBOL=$(docker logs --tail 50 "$CONTAINER" 2>&1 | grep -oP '\[CYCLE\] symbol=\K[A-Z-]+' | tail -1 || echo "UNKNOWN")
    if [[ -z "$SYMBOL" ]]; then SYMBOL="UNKNOWN"; fi

    # position
    local POS="NONE"
    if [[ -f "$STATE_FILE" ]]; then
        POS="OPEN"
        local POS_SYMBOL=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
        if [[ -n "$POS_SYMBOL" ]]; then SYMBOL="$POS_SYMBOL"; fi
    fi

    # uptime
    local UPTIME_STR="UNKNOWN"
    local UPTIME=$(docker inspect --format='{{.State.StartedAt}}' "$CONTAINER" 2>/dev/null || echo "")
    if [[ -n "$UPTIME" ]]; then
        local START_TS=$(date -d "$UPTIME" +%s 2>/dev/null || date -j -f "%Y-%m-%dT%H:%M:%S" "${UPTIME%%.*}" +%s 2>/dev/null || echo "0")
        local NOW_TS=$(date +%s)
        if [[ "$START_TS" != "0" ]]; then
            local DIFF=$((NOW_TS - START_TS))
            local HOURS=$((DIFF / 3600))
            local MINS=$(((DIFF % 3600) / 60))
            UPTIME_STR="${HOURS}h${MINS}m"
        fi
    fi

    echo "[OPS_STOP] mode=$MODE short=$SHORT profile=$PROFILE symbol=$SYMBOL pos=$POS uptime=$UPTIME_STR"
}

# ============================================
# 1. 상태 헤더 출력 (P1-588 통일 포맷)
# ============================================
echo ""
get_status_line
echo ""

# 컨테이너 미실행 시 종료
if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    exit 0
fi

# ============================================
# 2. 포지션 경고 (P1-588)
# ============================================
if [[ -f "$STATE_FILE" ]]; then
    echo "=========================================="
    echo "⚠️  경고: 포지션 보유 중 종료합니다!"
    echo "=========================================="
    cat "$STATE_FILE" | head -10
    echo ""
    echo "종료 후 포지션 상태 파일은 유지됩니다."
    echo "재시작 시 reconcile로 정합성 체크됩니다."
    echo ""
fi

# ============================================
# 3. 최근 CYCLE_SUMMARY 출력 (P1-588)
# ============================================
echo "[OPS_STOP] 최근 사이클 요약:"
docker logs --tail 100 "$CONTAINER" 2>&1 | grep '\[CYCLE_SUMMARY\]' | tail -3 || echo "  (CYCLE_SUMMARY 없음)"
echo ""

# ============================================
# 4. 최근 중요 로그
# ============================================
echo "[OPS_STOP] 최근 중요 로그:"
docker logs --tail 50 "$CONTAINER" 2>&1 | grep -E '\[SHORT_EXIT\]|\[SHORT_TRADE\]|\[ERROR\]|\[FATAL\]' | tail -5 || echo "  (관련 로그 없음)"
echo ""

# ============================================
# 5. 종료 시그널 전송
# ============================================
echo "[$(date '+%F %T')] docker stop $CONTAINER (SIGTERM, timeout=10s)..."
docker stop "$CONTAINER" --time 10 >/dev/null 2>&1 || true

sleep 2

# ============================================
# 6. 종료 확인
# ============================================
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    echo "[OPS_STOP][WARN] container still running after SIGTERM"

    if [[ "$FORCE" == "--force" ]]; then
        echo "[$(date '+%F %T')] docker kill $CONTAINER (SIGKILL)..."
        docker kill "$CONTAINER" >/dev/null 2>&1 || true
        sleep 2

        if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
            echo "[OPS_STOP][WARN] container still running after SIGKILL"
        else
            echo "[OPS_STOP] stopped successfully (force kill)"
        fi
    else
        echo "[OPS_STOP] use --force to send SIGKILL"
    fi
else
    echo "[OPS_STOP] stopped successfully (graceful shutdown)"
fi

exit 0
