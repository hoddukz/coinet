#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/tc_long_exit.sh
#
# P1-597 TC03: LONG FORCE_EXIT 청산 테스트
# - LONG_TEST_FORCE_EXIT=1 으로 청산 흐름 검증

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/long"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
LOG_FILE="${LOG_DIR}/TC03_exit_${TIMESTAMP}.log"

echo "[TC03] LONG FORCE_EXIT 테스트"
echo "  로그: $LOG_FILE"

# Docker 명령어 결정
DOCKER_CMD="docker"
if ! docker ps &>/dev/null; then
    DOCKER_CMD="sudo docker"
fi

# 컨테이너 확인
if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^coinet$"; then
    echo "[TC03] SKIP: coinet container not running"
    echo "SKIP" > "$LOG_FILE"
    exit 2
fi

# Python 테스트 코드
TEST_CODE='
import os
import sys
from datetime import datetime

os.environ["DRY_RUN"] = "true"
os.environ["LONG_TRACK_ENABLED"] = "true"
os.environ["LONG_TEST_FORCE_EXIT"] = "true"

sys.path.insert(0, "/app" if os.path.exists("/app/src") else ".")

from src.strategies.long_track import get_long_strategy, LongExitAction, LongExitReason
from src.state import long_position_state

print("[TC03] Testing LONG_TEST_FORCE_EXIT...")

# 먼저 테스트용 포지션 생성
long_position_state.save_position(
    symbol="KRW-BTC",
    entry_price=130000000,
    opened_at=datetime.now(),
    quantity=0.0001,
    entry_reason="test_position",
)

print("[TC03] Created test position")

# strategy 초기화 (환경변수 반영)
strategy = get_long_strategy()

# force_exit 플래그 확인
if not strategy.test_force_exit:
    print("[TC03] FAIL: test_force_exit flag not set")
    sys.exit(1)

print(f"[TC03] test_force_exit={strategy.test_force_exit}")

# 청산 평가
current_price = 131000000  # 약간의 수익
decision = strategy.evaluate_exit(
    symbol="KRW-BTC",
    current_price=current_price,
)

print(f"[TC03] decision: action={decision.action.value}")
if decision.reason:
    print(f"[TC03] reason={decision.reason.value}")
print(f"[TC03] reason_str={decision.reason_str}")

# FORCE_EXIT이므로 SELL이어야 함
if decision.action != LongExitAction.SELL:
    print("[TC03] FAIL: expected SELL action")
    sys.exit(1)

if decision.reason != LongExitReason.FORCE_EXIT:
    print("[TC03] FAIL: expected FORCE_EXIT reason")
    sys.exit(1)

# 정리
long_position_state.clear_position(reason="test_cleanup")

print("[TC03] PASS: FORCE_EXIT correctly triggered SELL")
sys.exit(0)
'

# 실행
echo "[TC03] Running in Docker container..."
$DOCKER_CMD exec -e DRY_RUN=true -e LONG_TRACK_ENABLED=true \
    -e LONG_TEST_FORCE_EXIT=true \
    -e TEST_NO_GEMINI=1 -e TEST_NO_TELEGRAM=1 \
    coinet python -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
EXIT_CODE=${PIPESTATUS[0]}

exit $EXIT_CODE
