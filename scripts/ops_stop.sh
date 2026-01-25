#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_stop.sh
#
# P1-585 + P1-588 + P1-591: 운영 안전 정지 스크립트
# - 상태 요약 출력 후 안전하게 컨테이너 중단
# - 포지션 보유 시 경고
# - UNKNOWN 출력 금지 (P1-591)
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
# Docker 명령어 결정 (sudo 필요 시)
# ============================================
DOCKER_CMD="docker"
if ! docker ps &>/dev/null; then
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

get_status_line() {
    # 컨테이너 미실행 시
    if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
        echo "[OPS_STOP] container=STOPPED"
        return
    fi

    # mode - .env 기준
    local DRY_RUN=$(get_env_value "DRY_RUN" "true")
    local MODE="DRY"
    if [[ "$DRY_RUN" == "false" ]]; then MODE="LIVE"; fi

    # short - .env 기준
    local SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "false")
    local SHORT="OFF"
    if [[ "$SHORT_ENABLED" == "true" ]]; then SHORT="ON"; fi

    # profile
    local PROFILE=$(get_env_value "SHORT_PROFILE" "standard")

    # symbol - 우선순위: state파일 > 로그 > env > 기본값
    local SYMBOL=""
    if [[ -f "$STATE_FILE" ]]; then
        SYMBOL=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
    fi
    if [[ -z "$SYMBOL" ]]; then
        SYMBOL=$($DOCKER_CMD logs --tail 100 "$CONTAINER" 2>&1 | grep -oP '\[CYCLE\] symbol=\K[A-Z-]+' | tail -1 || echo "")
    fi
    if [[ -z "$SYMBOL" ]]; then
        SYMBOL=$(get_env_value "TRADING_SYMBOL" "")
    fi
    if [[ -z "$SYMBOL" ]]; then
        SYMBOL="KRW-BTC"
    fi

    # position
    local POS="NONE"
    if [[ -f "$STATE_FILE" ]]; then
        POS="OPEN"
    fi

    # uptime
    local UPTIME_STR="0h0m"
    local UPTIME=$($DOCKER_CMD inspect --format='{{.State.StartedAt}}' "$CONTAINER" 2>/dev/null || echo "")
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
if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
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
$DOCKER_CMD logs --tail 100 "$CONTAINER" 2>&1 | grep '\[CYCLE_SUMMARY\]' | tail -3 || echo "  (CYCLE_SUMMARY 없음)"
echo ""

# ============================================
# 4. 최근 중요 로그
# ============================================
echo "[OPS_STOP] 최근 중요 로그:"
$DOCKER_CMD logs --tail 50 "$CONTAINER" 2>&1 | grep -E '\[SHORT_EXIT\]|\[SHORT_TRADE\]|\[ERROR\]|\[FATAL\]' | tail -5 || echo "  (관련 로그 없음)"
echo ""

# ============================================
# 5. 종료 시그널 전송
# ============================================
echo "[$(date '+%F %T')] docker stop $CONTAINER (SIGTERM, timeout=10s)..."
$DOCKER_CMD stop "$CONTAINER" --time 10 >/dev/null 2>&1 || true

sleep 2

# ============================================
# 6. 종료 확인
# ============================================
if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
    echo "[OPS_STOP][WARN] container still running after SIGTERM"

    if [[ "$FORCE" == "--force" ]]; then
        echo "[$(date '+%F %T')] docker kill $CONTAINER (SIGKILL)..."
        $DOCKER_CMD kill "$CONTAINER" >/dev/null 2>&1 || true
        sleep 2

        if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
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
