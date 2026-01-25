#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/tc_trader_dup_guard.sh
#
# P1-590-R01 TC01: 중복 주문 방지(dup guard) 재현
# - 동일 심볼/side 주문이 TRADE_DUP_GUARD_SEC 내에 차단되는지 검증

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/trader"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
LOG_FILE="${LOG_DIR}/TC01_dup_guard_${TIMESTAMP}.log"

echo "[TC01] 중복 주문 방지(dup guard) 테스트"
echo "  로그: $LOG_FILE"

# Python 테스트 코드
TEST_CODE='
import os
import sys
import time

# 환경변수 설정
os.environ["DRY_RUN"] = "true"
os.environ["TRADER_TEST_MODE"] = "1"
os.environ["TRADE_DUP_GUARD_SEC"] = "60"

sys.path.insert(0, "/app" if os.path.exists("/app/src") else ".")

from src.trader import Trader

trader = Trader(dry_run=True)
symbol = "KRW-BTC"
amount = 10000

print("[TC01] 1st BUY...")
result1 = trader.execute_buy(symbol, amount)
print(f"[TC01] 1st result: success={result1.success}")

print("[TC01] waiting 1 second...")
time.sleep(1)

print("[TC01] 2nd BUY (should be blocked)...")
result2 = trader.execute_buy(symbol, amount)
print(f"[TC01] 2nd result: success={result2.success}, message={result2.message}")

# 결과 검증
if result1.success and not result2.success and "TRADE_GUARD" in result2.message:
    print("[TC01] PASS: dup guard working correctly")
    sys.exit(0)
else:
    print("[TC01] FAIL: dup guard not working as expected")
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
    echo "[TC01] Running in Docker container..."
    $DOCKER_CMD exec -e DRY_RUN=true -e TRADER_TEST_MODE=1 -e TRADE_DUP_GUARD_SEC=60 \
        -e TEST_NO_GEMINI=1 -e TEST_NO_TELEGRAM=1 \
        coinet python -c "$TEST_CODE" 2>&1 | tee "$LOG_FILE"
    EXIT_CODE=${PIPESTATUS[0]}
else
    echo "[TC01] SKIP: coinet container not running"
    echo "[TC01] Start container first: ./scripts/ops_start.sh"
    echo "SKIP" > "$LOG_FILE"
    exit 2
fi

exit $EXIT_CODE
