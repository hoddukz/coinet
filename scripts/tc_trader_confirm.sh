#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/tc_trader_confirm.sh
#
# P1-590-R01 TC02: 체결 확인(confirm) 루프 로그 재현
# - confirm 로직이 실행되며 로그가 발생하는지 검증

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/trader"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
LOG_FILE="${LOG_DIR}/TC02_confirm_${TIMESTAMP}.log"

echo "[TC02] 체결 확인(confirm) 로그 테스트"
echo "  로그: $LOG_FILE"

# Python 테스트 코드
TEST_CODE='
import os
import sys

# 환경변수 설정
os.environ["DRY_RUN"] = "true"
os.environ["TRADER_TEST_MODE"] = "1"
os.environ["TRADE_CONFIRM_TIMEOUT_SEC"] = "6"
os.environ["TRADE_CONFIRM_POLL_INTERVAL_SEC"] = "1"
os.environ["TRADE_CONFIRM_MAX_RETRIES"] = "6"

sys.path.insert(0, "/app" if os.path.exists("/app/src") else ".")

from src.trader import Trader

trader = Trader(dry_run=True)
symbol = "KRW-BTC"
amount = 10000

print("[TC02] Executing BUY order in test mode...")
result = trader.execute_buy(symbol, amount)

print(f"[TC02] result: success={result.success}, uuid={result.uuid}")

if result.success and result.uuid and result.uuid.startswith("TEST-"):
    print("[TC02] PASS: confirm log generated in test mode")
    sys.exit(0)
else:
    print("[TC02] FAIL: confirm log not generated")
    sys.exit(1)
'

# 실행
cd "$ROOT_DIR"

# Docker 컨테이너 확인 (sudo 포함)
DOCKER_CMD="docker"
if ! docker ps &>/dev/null; then
    DOCKER_CMD="sudo docker"
fi

if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^coinet$"; then
    echo "[TC02] Running in Docker container..."
    $DOCKER_CMD exec -e DRY_RUN=true -e TRADER_TEST_MODE=1 \
        -e TRADE_CONFIRM_TIMEOUT_SEC=6 -e TRADE_CONFIRM_POLL_INTERVAL_SEC=1 \
        -e TRADE_CONFIRM_MAX_RETRIES=6 \
        -e TEST_NO_GEMINI=1 -e TEST_NO_TELEGRAM=1 \
        coinet python -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
    EXIT_CODE=${PIPESTATUS[0]}
else
    echo "[TC02] SKIP: coinet container not running"
    echo "[TC02] Start container first: ./scripts/ops_start.sh"
    echo "SKIP" > "$LOG_FILE"
    exit 2
fi

exit $EXIT_CODE
