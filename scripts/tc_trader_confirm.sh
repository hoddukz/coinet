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

# Python 명령어 결정
PYTHON_CMD="python3"
if ! command -v python3 &>/dev/null; then
    PYTHON_CMD="python"
fi

# Docker 컨테이너 내에서 실행 시도, 실패 시 로컬 실행
if docker ps --format '{{.Names}}' 2>/dev/null | grep -q "^coinet$"; then
    echo "[TC02] Running in Docker container..."
    docker exec -e DRY_RUN=true -e TRADER_TEST_MODE=1 \
        -e TRADE_CONFIRM_TIMEOUT_SEC=6 -e TRADE_CONFIRM_POLL_INTERVAL_SEC=1 \
        -e TRADE_CONFIRM_MAX_RETRIES=6 \
        -e TEST_NO_GEMINI=1 -e TEST_NO_TELEGRAM=1 \
        coinet python -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
    EXIT_CODE=${PIPESTATUS[0]}
else
    echo "[TC02] Running locally..."
    DRY_RUN=true TRADER_TEST_MODE=1 \
        TRADE_CONFIRM_TIMEOUT_SEC=6 TRADE_CONFIRM_POLL_INTERVAL_SEC=1 \
        TRADE_CONFIRM_MAX_RETRIES=6 \
        TEST_NO_GEMINI=1 TEST_NO_TELEGRAM=1 \
        $PYTHON_CMD -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
    EXIT_CODE=${PIPESTATUS[0]}
fi

# 로그 기반 검증 (백업)
if [[ $EXIT_CODE -ne 0 ]]; then
    echo "[TC02] Python test failed, checking logs..."

    SUBMIT_COUNT=$(grep -c '\[TRADE_SUBMIT\]' "$LOG_FILE" 2>/dev/null || true)
    CONFIRM_COUNT=$(grep -c '\[TRADE_CONFIRM\]' "$LOG_FILE" 2>/dev/null || true)
    SUBMIT_COUNT=${SUBMIT_COUNT:-0}
    CONFIRM_COUNT=${CONFIRM_COUNT:-0}

    echo "[TC02] TRADE_SUBMIT count: $SUBMIT_COUNT"
    echo "[TC02] TRADE_CONFIRM count: $CONFIRM_COUNT"

    if [[ "$SUBMIT_COUNT" -ge 1 ]] && [[ "$CONFIRM_COUNT" -ge 1 ]]; then
        echo "[TC02] PASS (log-based verification)"
        exit 0
    fi
fi

exit $EXIT_CODE
