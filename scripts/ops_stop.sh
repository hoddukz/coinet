#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_stop.sh
#
# P1-585: 운영 안전 정지 스크립트
# - 상태 요약 출력 후 안전하게 컨테이너 중단
# - 절대 exit 1 하지 않음 (운영 스크립트)

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONTAINER="coinet"
FORCE="${1:-}"
DATA_DIR="data"
STATE_FILE="${DATA_DIR}/short_position_state.json"

# ============================================
# 헬퍼 함수
# ============================================
log() { echo "[$(date '+%F %T')] $*"; }

# ============================================
# 1. 상태 요약 출력
# ============================================
echo ""
echo "[OPS_STOP] 상태 확인 중..."

# 컨테이너 실행 여부
if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    echo "[OPS_STOP] container not running"
    exit 0
fi

# 모드 확인 (최근 로그에서)
MODE=$(docker logs --tail 50 "$CONTAINER" 2>&1 | grep -oP '모드 확정: \K(LIVE|DRY)' | tail -1 || echo "UNKNOWN")
if [[ -z "$MODE" ]]; then
    MODE="UNKNOWN"
fi

# SHORT 엔진 상태
SHORT_ENGINE=$(docker logs --tail 50 "$CONTAINER" 2>&1 | grep -oP 'short_engine=\K(ON|OFF|true|false)' | tail -1 || echo "UNKNOWN")
if [[ "$SHORT_ENGINE" == "true" ]]; then SHORT_ENGINE="ON"; fi
if [[ "$SHORT_ENGINE" == "false" ]]; then SHORT_ENGINE="OFF"; fi
if [[ -z "$SHORT_ENGINE" ]]; then SHORT_ENGINE="UNKNOWN"; fi

# 심볼 확인
SYMBOL=$(docker logs --tail 50 "$CONTAINER" 2>&1 | grep -oP '\[CYCLE\] symbol=\K[A-Z-]+' | tail -1 || echo "UNKNOWN")
if [[ -z "$SYMBOL" ]]; then
    SYMBOL=$(docker logs --tail 50 "$CONTAINER" 2>&1 | grep -oP 'symbol=\K[A-Z-]+' | tail -1 || echo "UNKNOWN")
fi
if [[ -z "$SYMBOL" ]]; then SYMBOL="UNKNOWN"; fi

# 포지션 상태
if [[ -f "$STATE_FILE" ]]; then
    POSITION="OPEN"
else
    POSITION="NONE"
fi

echo ""
echo "[OPS_STOP]"
echo "  mode=$MODE"
echo "  symbol=$SYMBOL"
echo "  short_engine=$SHORT_ENGINE"
echo "  position=$POSITION"
echo ""

# ============================================
# 2. 최근 로그 덤프 (중요 패턴만)
# ============================================
echo "[OPS_STOP] 최근 중요 로그:"
docker logs --tail 50 "$CONTAINER" 2>&1 | grep -E '\[SHORT_EXIT\]|\[CYCLE_SUMMARY\]|\[ERROR\]|\[FATAL\]' | tail -10 || echo "  (관련 로그 없음)"
echo ""

# ============================================
# 3. 종료 시그널 전송
# ============================================
log "docker stop $CONTAINER (SIGTERM)..."
docker stop "$CONTAINER" --time 10 >/dev/null 2>&1 || true

# 10초 대기 후 확인
sleep 2

# ============================================
# 4. 종료 확인
# ============================================
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    echo "[OPS_STOP][WARN] container still running after SIGTERM"

    if [[ "$FORCE" == "--force" ]]; then
        log "docker kill $CONTAINER (SIGKILL)..."
        docker kill "$CONTAINER" >/dev/null 2>&1 || true
        sleep 2

        if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
            echo "[OPS_STOP][WARN] container still running after SIGKILL"
        else
            echo "[OPS_STOP] stopped successfully (force)"
        fi
    else
        echo "[OPS_STOP] use --force to send SIGKILL"
    fi
else
    echo "[OPS_STOP] stopped successfully"
fi

exit 0
