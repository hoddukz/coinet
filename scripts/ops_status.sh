#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_status.sh
#
# P1-586: 운영 상태 스냅샷 스크립트
# - 1줄로 현재 봇 상태 출력
# - 상태 변경 없음 (읽기 전용)
# - 항상 exit 0

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONTAINER="coinet"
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

# ============================================
# 데이터 수집
# ============================================

# 컨테이너 실행 여부
if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    echo "[OPS_STATUS] container=STOPPED"
    exit 0
fi

# mode (LIVE/DRY)
DRY_RUN=$(get_env_value "DRY_RUN" "UNKNOWN")
if [[ "$DRY_RUN" == "false" ]]; then
    MODE="LIVE"
elif [[ "$DRY_RUN" == "true" ]]; then
    MODE="DRY"
else
    # 로그에서 확인
    MODE=$(docker logs --tail 30 "$CONTAINER" 2>&1 | grep -oP '모드 확정: \K(LIVE|DRY)' | tail -1 || echo "UNKNOWN")
    if [[ -z "$MODE" ]]; then MODE="UNKNOWN"; fi
fi

# short engine
SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "UNKNOWN")
if [[ "$SHORT_ENABLED" == "true" ]]; then
    SHORT="ON"
elif [[ "$SHORT_ENABLED" == "false" ]]; then
    SHORT="OFF"
else
    SHORT="UNKNOWN"
fi

# profile
PROFILE=$(get_env_value "SHORT_PROFILE" "standard")

# symbol (최근 로그에서)
SYMBOL=$(docker logs --tail 50 "$CONTAINER" 2>&1 | grep -oP '\[CYCLE\] symbol=\K[A-Z-]+' | tail -1 || echo "")
if [[ -z "$SYMBOL" ]]; then
    SYMBOL=$(get_env_value "SYMBOL" "UNKNOWN")
fi

# position & pnl
POS="NONE"
PNL=""
if [[ -f "$STATE_FILE" ]]; then
    POS="OPEN"
    # pnl 계산 시도 (선택적)
    ENTRY_PRICE=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"entry_price":\s*\K[0-9.]+' || echo "0")
    POS_SYMBOL=$(cat "$STATE_FILE" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
    if [[ -n "$POS_SYMBOL" ]] && [[ "$ENTRY_PRICE" != "0" ]]; then
        SYMBOL="$POS_SYMBOL"
        # 현재가 조회는 복잡하므로 생략, pnl은 OPEN 표시만
        PNL="(entry=${ENTRY_PRICE})"
    fi
fi

# uptime
UPTIME=$(docker inspect --format='{{.State.StartedAt}}' "$CONTAINER" 2>/dev/null || echo "")
if [[ -n "$UPTIME" ]]; then
    # 간단한 uptime 계산
    START_TS=$(date -d "$UPTIME" +%s 2>/dev/null || date -j -f "%Y-%m-%dT%H:%M:%S" "${UPTIME%%.*}" +%s 2>/dev/null || echo "0")
    NOW_TS=$(date +%s)
    if [[ "$START_TS" != "0" ]]; then
        DIFF=$((NOW_TS - START_TS))
        HOURS=$((DIFF / 3600))
        MINS=$(((DIFF % 3600) / 60))
        UPTIME_STR="${HOURS}h${MINS}m"
    else
        UPTIME_STR="UNKNOWN"
    fi
else
    UPTIME_STR="UNKNOWN"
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
