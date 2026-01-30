#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_status.sh
#
# P1-586 + P1-591: 운영 상태 스냅샷 스크립트
# - 1줄로 현재 봇 상태 출력
# - 상태 변경 없음 (읽기 전용)
# - UNKNOWN 출력 금지 (P1-591)
# - 항상 exit 0

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONTAINER="coinet"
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

# ============================================
# 컨테이너 실행 여부
# ============================================
if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"; then
    echo "[OPS_STATUS] container=STOPPED"
    exit 0
fi

# ============================================
# 1. mode (DRY/LIVE) - .env 기준
# ============================================
DRY_RUN=$(get_env_value "DRY_RUN" "true")
if [[ "$DRY_RUN" == "false" ]]; then
    MODE="LIVE"
else
    MODE="DRY"
fi

# ============================================
# 2. short engine - .env 기준
# ============================================
SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "false")
if [[ "$SHORT_ENABLED" == "true" ]]; then
    SHORT="ON"
else
    SHORT="OFF"
fi

# ============================================
# 3. profile - .env 기준
# ============================================
PROFILE=$(get_env_value "SHORT_PROFILE" "standard")

# ============================================
# 4. symbol - 우선순위: state파일 > 로그 > env > 기본값
# ============================================
SYMBOL=""

# 4-1. short_position_state.json에서 (포지션 있으면)
if [[ -f "$STATE_FILE" ]]; then
    SYMBOL=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
fi

# 4-2. 최근 CYCLE 로그에서
if [[ -z "$SYMBOL" ]]; then
    SYMBOL=$($DOCKER_CMD logs --tail 100 "$CONTAINER" 2>&1 | grep -oP '\[CYCLE\] symbol=\K[A-Z-]+' | tail -1 || echo "")
fi

# 4-3. .env의 TRADING_SYMBOL
if [[ -z "$SYMBOL" ]]; then
    SYMBOL=$(get_env_value "TRADING_SYMBOL" "")
fi

# 4-4. 기본값
if [[ -z "$SYMBOL" ]]; then
    SYMBOL="KRW-BTC"
fi

# ============================================
# 5. position - state 파일 기준
# ============================================
POS="NONE"
PNL=""
if [[ -f "$STATE_FILE" ]]; then
    POS="OPEN"
    ENTRY_PRICE=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"entry_price":\s*\K[0-9.]+' || echo "")
    if [[ -n "$ENTRY_PRICE" ]]; then
        PNL="(entry=${ENTRY_PRICE})"
    fi
fi

# ============================================
# 6. uptime - docker inspect 기준
# ============================================
UPTIME_STR="0h0m"
UPTIME=$($DOCKER_CMD inspect --format='{{.State.StartedAt}}' "$CONTAINER" 2>/dev/null || echo "")
if [[ -n "$UPTIME" ]]; then
    # macOS와 Linux 호환
    START_TS=$(date -d "$UPTIME" +%s 2>/dev/null || date -j -f "%Y-%m-%dT%H:%M:%S" "${UPTIME%%.*}" +%s 2>/dev/null || echo "0")
    NOW_TS=$(date +%s)
    if [[ "$START_TS" != "0" ]]; then
        DIFF=$((NOW_TS - START_TS))
        HOURS=$((DIFF / 3600))
        MINS=$(((DIFF % 3600) / 60))
        UPTIME_STR="${HOURS}h${MINS}m"
    fi
fi

# ============================================
# 출력 (1줄)
# ============================================
OUTPUT="[OPS_STATUS] mode=$MODE short=$SHORT profile=$PROFILE symbol=$SYMBOL pos=$POS"
if [[ -n "$PNL" ]]; then
    OUTPUT="$OUTPUT $PNL"
fi
OUTPUT="$OUTPUT uptime=$UPTIME_STR"

echo "$OUTPUT"

exit 0
