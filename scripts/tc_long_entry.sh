#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/tc_long_entry.sh
#
# P1-597 TC02: LONG FORCE_ENTER 진입 테스트
# - LONG_TEST_FORCE_ENTER=1 으로 진입 흐름 검증

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/long"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
LOG_FILE="${LOG_DIR}/TC02_entry_${TIMESTAMP}.log"

echo "[TC02] LONG FORCE_ENTER 테스트"
echo "  로그: $LOG_FILE"

# Docker 명령어 결정
DOCKER_CMD="docker"
if ! docker ps &>/dev/null; then
    DOCKER_CMD="sudo docker"
fi

# 컨테이너 확인
if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^coinet$"; then
    echo "[TC02] SKIP: coinet container not running"
    echo "SKIP" > "$LOG_FILE"
    exit 2
fi

# Python 테스트 코드
TEST_CODE='
import os
import sys

os.environ["DRY_RUN"] = "true"
os.environ["LONG_TRACK_ENABLED"] = "true"
os.environ["LONG_TEST_FORCE_ENTER"] = "true"

sys.path.insert(0, "/app" if os.path.exists("/app/src") else ".")

from src.strategies.long_track import get_long_strategy, LongAction
from src.state import long_position_state

# 기존 state 정리
long_position_state.clear_position(reason="test_cleanup")

print("[TC02] Testing LONG_TEST_FORCE_ENTER...")

strategy = get_long_strategy()

# force_enter 플래그 확인
if not strategy.test_force_enter:
    print("[TC02] FAIL: test_force_enter flag not set")
    sys.exit(1)

print(f"[TC02] test_force_enter={strategy.test_force_enter}")
print(f"[TC02] enabled={strategy.enabled}")

# evaluate는 force_enter 와 별개로 동작
# force_enter는 main.py 에서 진입 로직을 강제 트리거하는 용도
# 여기서는 플래그가 제대로 설정되는지만 확인

# 진입 조건 평가 (force가 아닌 일반 평가)
decision = strategy.evaluate(
    symbol="KRW-BTC",
    total_krw=1000000,
    long_exposure_krw=0,
    dry_run=True,
)

print(f"[TC02] decision: action={decision.action.value} reason={decision.reason}")

# force_enter가 true이면 main.py에서 BUY 강제 실행
# 여기서는 플래그 설정만 확인
print("[TC02] PASS: FORCE_ENTER flag correctly set")
print("[TC02] (Actual entry execution happens in main.py)")
sys.exit(0)
'

# 실행
echo "[TC02] Running in Docker container..."
$DOCKER_CMD exec -e DRY_RUN=true -e LONG_TRACK_ENABLED=true \
    -e LONG_TEST_FORCE_ENTER=true \
    -e TEST_NO_GEMINI=1 -e TEST_NO_TELEGRAM=1 \
    coinet python -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
EXIT_CODE=${PIPESTATUS[0]}

exit $EXIT_CODE
