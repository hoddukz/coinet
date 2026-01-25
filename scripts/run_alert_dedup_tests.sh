#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_alert_dedup_tests.sh
#
# P1-599: Alert Dedup 테스트 스위트
# - TC01: 같은 key 연속 호출 시 1회만 send
# - TC02: TTL 만료 후 재발송
# - TC03: state 파일 corrupt 복구
#
# 사용법:
#   ./scripts/run_alert_dedup_tests.sh

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/alert_dedup"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
SUMMARY_FILE="${LOG_DIR}/summary_${TIMESTAMP}.log"

echo ""
echo "========================================"
echo "  P1-599 Alert Dedup 테스트 스위트"
echo "========================================"
echo "  시작: $(date '+%Y-%m-%d %H:%M:%S')"
echo "  요약: $SUMMARY_FILE"
echo "========================================"
echo ""

# Docker 명령어 결정
DOCKER_CMD="docker"
if ! docker ps &>/dev/null; then
    DOCKER_CMD="sudo docker"
fi

# 컨테이너 확인
if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^coinet$"; then
    echo "[ALERT_DEDUP_TESTS] SKIP: coinet container not running"
    exit 2
fi

# 결과 카운터
PASS=0
FAIL=0
SKIP=0

# ========================================
# TC01: 같은 key 연속 5회 호출 → send 1회
# ========================================
echo "----------------------------------------"
echo "[TC01] 같은 key 연속 호출 테스트"
echo "----------------------------------------"

TC01_CODE='
import os
import sys
os.environ["TEST_NO_TELEGRAM"] = "1"
os.environ["ALERT_DEDUP_SEC"] = "60"

sys.path.insert(0, "/app")

# 기존 state 초기화
from pathlib import Path
state_file = Path("/app/data/alert_dedup_state.json")
if state_file.exists():
    state_file.unlink()

from src.utils.alert_dedup import AlertDedup

dedup = AlertDedup()
key = dedup.make_key("SHORT", "KRW-BTC", "GHOST_STATE")

send_count = 0
skip_count = 0

for i in range(5):
    should_send, reason = dedup.should_send(key)
    if should_send:
        send_count += 1
        dedup.record_sent(key)
    else:
        skip_count += 1

print(f"[TC01] send_count={send_count} skip_count={skip_count}")

if send_count == 1 and skip_count == 4:
    print("[TC01] PASS")
    sys.exit(0)
else:
    print("[TC01] FAIL: expected send=1, skip=4")
    sys.exit(1)
'

$DOCKER_CMD exec -e TEST_NO_TELEGRAM=1 coinet python -c "$TC01_CODE"
TC01_EXIT=$?

if [[ $TC01_EXIT -eq 0 ]]; then
    echo "TC01: PASS" >> "$SUMMARY_FILE"
    ((PASS++))
else
    echo "TC01: FAIL" >> "$SUMMARY_FILE"
    ((FAIL++))
fi
echo ""

# ========================================
# TC02: TTL 만료 후 재발송
# ========================================
echo "----------------------------------------"
echo "[TC02] TTL 만료 후 재발송 테스트"
echo "----------------------------------------"

TC02_CODE='
import os
import sys
import time
os.environ["TEST_NO_TELEGRAM"] = "1"
os.environ["ALERT_DEDUP_SEC"] = "2"  # 2초 TTL

sys.path.insert(0, "/app")

# 기존 state 초기화
from pathlib import Path
state_file = Path("/app/data/alert_dedup_state.json")
if state_file.exists():
    state_file.unlink()

from src.utils.alert_dedup import AlertDedup

dedup = AlertDedup()
key = dedup.make_key("SHORT", "KRW-ETH", "QTY_DIFF")

# 1차 발송
should_send1, reason1 = dedup.should_send(key)
if should_send1:
    dedup.record_sent(key)
    print(f"[TC02] 1st: send (reason={reason1})")
else:
    print("[TC02] FAIL: 1st should send")
    sys.exit(1)

# TTL 내 재발송 시도 (스킵되어야 함)
should_send2, reason2 = dedup.should_send(key)
if should_send2:
    print("[TC02] FAIL: 2nd should skip within TTL")
    sys.exit(1)
print(f"[TC02] 2nd: skip ({reason2})")

# 3초 대기 (TTL=2초 만료)
print("[TC02] waiting 3 seconds for TTL expiry...")
time.sleep(3)

# TTL 만료 후 재발송
dedup2 = AlertDedup()  # reload
should_send3, reason3 = dedup2.should_send(key)
if should_send3 and reason3 == "recur":
    print(f"[TC02] 3rd: send (reason={reason3})")
    print("[TC02] PASS")
    sys.exit(0)
else:
    print(f"[TC02] FAIL: expected recur, got should_send={should_send3} reason={reason3}")
    sys.exit(1)
'

$DOCKER_CMD exec -e TEST_NO_TELEGRAM=1 -e ALERT_DEDUP_SEC=2 coinet python -c "$TC02_CODE"
TC02_EXIT=$?

if [[ $TC02_EXIT -eq 0 ]]; then
    echo "TC02: PASS" >> "$SUMMARY_FILE"
    ((PASS++))
else
    echo "TC02: FAIL" >> "$SUMMARY_FILE"
    ((FAIL++))
fi
echo ""

# ========================================
# TC03: state 파일 corrupt 복구
# ========================================
echo "----------------------------------------"
echo "[TC03] state 파일 corrupt 복구 테스트"
echo "----------------------------------------"

TC03_CODE='
import os
import sys
os.environ["TEST_NO_TELEGRAM"] = "1"

sys.path.insert(0, "/app")

from pathlib import Path

# corrupt 파일 생성
state_file = Path("/app/data/alert_dedup_state.json")
state_file.parent.mkdir(parents=True, exist_ok=True)
state_file.write_text("{ invalid json }")

print("[TC03] Created corrupt state file")

# 로드 시도 (백업 후 초기화되어야 함)
from src.utils.alert_dedup import AlertDedup

try:
    dedup = AlertDedup()
    stats = dedup.get_stats()
    print(f"[TC03] Loaded with {stats['total_keys']} keys")

    # 백업 파일 확인
    backup_files = list(state_file.parent.glob("alert_dedup_state.corrupt.*.json"))
    if backup_files:
        print(f"[TC03] Backup created: {backup_files[-1].name}")
        print("[TC03] PASS")
        sys.exit(0)
    else:
        print("[TC03] FAIL: No backup file created")
        sys.exit(1)
except Exception as e:
    print(f"[TC03] FAIL: Exception {e}")
    sys.exit(1)
'

$DOCKER_CMD exec -e TEST_NO_TELEGRAM=1 coinet python -c "$TC03_CODE"
TC03_EXIT=$?

if [[ $TC03_EXIT -eq 0 ]]; then
    echo "TC03: PASS" >> "$SUMMARY_FILE"
    ((PASS++))
else
    echo "TC03: FAIL" >> "$SUMMARY_FILE"
    ((FAIL++))
fi
echo ""

# ========================================
# 요약
# ========================================
echo "========================================"
echo "  테스트 결과 요약"
echo "========================================"
echo "  PASS: $PASS"
echo "  FAIL: $FAIL"
echo "  SKIP: $SKIP"
echo "========================================"
echo ""

# 요약 파일에 최종 결과 추가
echo "" >> "$SUMMARY_FILE"
echo "TOTAL: PASS=$PASS FAIL=$FAIL SKIP=$SKIP" >> "$SUMMARY_FILE"
echo "TIMESTAMP: $(date '+%Y-%m-%d %H:%M:%S')" >> "$SUMMARY_FILE"

# 최종 exit code
if [[ $FAIL -gt 0 ]]; then
    echo "[ALERT_DEDUP_TESTS] FAILED"
    exit 1
else
    echo "[ALERT_DEDUP_TESTS] PASSED"
    exit 0
fi
