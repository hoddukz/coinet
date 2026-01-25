#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_long_tests.sh
#
# P1-597: LONG 테스트 스위트 러너
# - TC01: state 없음/깨짐 복구
# - TC02: FORCE_ENTER
# - TC03: FORCE_EXIT
#
# 사용법:
#   ./scripts/run_long_tests.sh

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# 로그 디렉토리
LOG_DIR="${ROOT_DIR}/logs/tests/long"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
SUMMARY_FILE="${LOG_DIR}/summary_${TIMESTAMP}.log"

echo ""
echo "========================================"
echo "  P1-597 LONG 테스트 스위트"
echo "========================================"
echo "  시작: $(date '+%Y-%m-%d %H:%M:%S')"
echo "  요약: $SUMMARY_FILE"
echo "========================================"
echo ""

# 결과 카운터
PASS=0
FAIL=0
SKIP=0

# 테스트 실행 함수
run_test() {
    local name="$1"
    local script="$2"

    echo "----------------------------------------"
    echo "[RUN] $name"
    echo "----------------------------------------"

    if [[ ! -f "$script" ]]; then
        echo "[SKIP] $name - script not found"
        echo "$name: SKIP (script not found)" >> "$SUMMARY_FILE"
        ((SKIP++))
        return
    fi

    chmod +x "$script"
    "$script"
    local exit_code=$?

    if [[ $exit_code -eq 0 ]]; then
        echo "[PASS] $name"
        echo "$name: PASS" >> "$SUMMARY_FILE"
        ((PASS++))
    elif [[ $exit_code -eq 2 ]]; then
        echo "[SKIP] $name"
        echo "$name: SKIP" >> "$SUMMARY_FILE"
        ((SKIP++))
    else
        echo "[FAIL] $name (exit=$exit_code)"
        echo "$name: FAIL (exit=$exit_code)" >> "$SUMMARY_FILE"
        ((FAIL++))
    fi
    echo ""
}

# 테스트 실행
run_test "TC01: state reconcile" "${SCRIPT_DIR}/tc_long_state_reconcile.sh"
run_test "TC02: FORCE_ENTER" "${SCRIPT_DIR}/tc_long_entry.sh"
run_test "TC03: FORCE_EXIT" "${SCRIPT_DIR}/tc_long_exit.sh"

# 요약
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
    echo "[LONG_TESTS] FAILED"
    exit 1
else
    echo "[LONG_TESTS] PASSED"
    exit 0
fi
