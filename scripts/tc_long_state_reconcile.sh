#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/tc_long_state_reconcile.sh
#
# P1-597 TC01: LONG state 없음/깨짐 복구 테스트
# - state 파일이 없거나 깨져도 크래시 없이 복구되는지 검증

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/long"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
LOG_FILE="${LOG_DIR}/TC01_state_reconcile_${TIMESTAMP}.log"

echo "[TC01] LONG state reconcile 테스트"
echo "  로그: $LOG_FILE"

# Docker 명령어 결정
DOCKER_CMD="docker"
if ! docker ps &>/dev/null; then
    DOCKER_CMD="sudo docker"
fi

# 컨테이너 확인
if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^coinet$"; then
    echo "[TC01] SKIP: coinet container not running"
    echo "SKIP" > "$LOG_FILE"
    exit 2
fi

# Python 테스트 코드
TEST_CODE='
import os
import sys
import json

os.environ["DRY_RUN"] = "true"
os.environ["LONG_TRACK_ENABLED"] = "true"

sys.path.insert(0, "/app" if os.path.exists("/app/src") else ".")

from src.state import long_position_state

print("[TC01] Test 1: load missing state")
# 파일 삭제 (없는 상태 테스트)
state_file = "/app/data/long_position_state.json" if os.path.exists("/app") else "data/long_position_state.json"
if os.path.exists(state_file):
    os.remove(state_file)

result = long_position_state.load_position()
if result is None:
    print("[TC01] Test 1 PASS: missing state handled correctly")
else:
    print("[TC01] Test 1 FAIL: expected None")
    sys.exit(1)

print("[TC01] Test 2: load corrupt state")
# 깨진 JSON 작성
os.makedirs(os.path.dirname(state_file), exist_ok=True)
with open(state_file, "w") as f:
    f.write("xxx invalid json xxx")

result = long_position_state.load_position()
if result is None:
    print("[TC01] Test 2 PASS: corrupt state handled correctly")
else:
    print("[TC01] Test 2 FAIL: expected None")
    sys.exit(1)

print("[TC01] Test 3: save and load valid state")
from datetime import datetime
success = long_position_state.save_position(
    symbol="KRW-BTC",
    entry_price=130000000,
    opened_at=datetime.now(),
    quantity=0.0001,
    entry_reason="test_entry",
)

if not success:
    print("[TC01] Test 3 FAIL: save failed")
    sys.exit(1)

result = long_position_state.load_position()
if result and result.get("symbol") == "KRW-BTC":
    print("[TC01] Test 3 PASS: save/load working correctly")
else:
    print("[TC01] Test 3 FAIL: load returned unexpected result")
    sys.exit(1)

print("[TC01] Test 4: clear state")
success = long_position_state.clear_position(reason="test_clear")
result = long_position_state.load_position()
if result is None:
    print("[TC01] Test 4 PASS: clear working correctly")
else:
    print("[TC01] Test 4 FAIL: state not cleared")
    sys.exit(1)

print("[TC01] ALL TESTS PASSED")
sys.exit(0)
'

# 실행
echo "[TC01] Running in Docker container..."
$DOCKER_CMD exec -e DRY_RUN=true -e LONG_TRACK_ENABLED=true \
    -e TEST_NO_GEMINI=1 -e TEST_NO_TELEGRAM=1 \
    coinet python -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
EXIT_CODE=${PIPESTATUS[0]}

exit $EXIT_CODE
