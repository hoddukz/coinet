#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_trader_tests.sh
#
# P1-590-R01: Trader 테스트 통합 러너
# - TC01: 중복 주문 방지 (dup guard)
# - TC02: 체결 확인 (confirm)
#
# 사용법:
#   ./scripts/run_trader_tests.sh
#   TEST_NO_GEMINI=1 TEST_NO_TELEGRAM=1 ./scripts/run_trader_tests.sh

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$ROOT_DIR"

# 로그 디렉토리 생성
LOG_DIR="${ROOT_DIR}/logs/tests/trader"
mkdir -p "$LOG_DIR"

TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
SUMMARY_LOG="${LOG_DIR}/summary_${TIMESTAMP}.log"

# 카운터
PASS=0
FAIL=0
SKIP=0

echo ""
echo "=========================================="
echo "  P1-590-R01 Trader Tests"
echo "  $(date '+%F %T')"
echo "=========================================="
echo ""

# TC01: 중복 주문 방지
echo "----------------------------------------"
echo "[TC01] 중복 주문 방지 (dup guard)"
echo "----------------------------------------"

if [[ -x "${SCRIPT_DIR}/tc_trader_dup_guard.sh" ]]; then
    bash "${SCRIPT_DIR}/tc_trader_dup_guard.sh"
    TC_EXIT=$?
    if [[ $TC_EXIT -eq 0 ]]; then
        echo "[TC01] PASS"
        ((PASS++))
        echo "TC01: PASS" >> "$SUMMARY_LOG"
    elif [[ $TC_EXIT -eq 2 ]]; then
        echo "[TC01] SKIP"
        ((SKIP++))
        echo "TC01: SKIP" >> "$SUMMARY_LOG"
    else
        echo "[TC01] FAIL"
        ((FAIL++))
        echo "TC01: FAIL" >> "$SUMMARY_LOG"
    fi
else
    echo "[TC01] SKIP (script not found)"
    ((SKIP++))
    echo "TC01: SKIP" >> "$SUMMARY_LOG"
fi

echo ""

# TC02: 체결 확인
echo "----------------------------------------"
echo "[TC02] 체결 확인 (confirm)"
echo "----------------------------------------"

if [[ -x "${SCRIPT_DIR}/tc_trader_confirm.sh" ]]; then
    bash "${SCRIPT_DIR}/tc_trader_confirm.sh"
    TC_EXIT=$?
    if [[ $TC_EXIT -eq 0 ]]; then
        echo "[TC02] PASS"
        ((PASS++))
        echo "TC02: PASS" >> "$SUMMARY_LOG"
    elif [[ $TC_EXIT -eq 2 ]]; then
        echo "[TC02] SKIP"
        ((SKIP++))
        echo "TC02: SKIP" >> "$SUMMARY_LOG"
    else
        echo "[TC02] FAIL"
        ((FAIL++))
        echo "TC02: FAIL" >> "$SUMMARY_LOG"
    fi
else
    echo "[TC02] SKIP (script not found)"
    ((SKIP++))
    echo "TC02: SKIP" >> "$SUMMARY_LOG"
fi

echo ""

# Summary
echo "=========================================="
echo "  Summary"
echo "=========================================="
echo "  PASS: $PASS"
echo "  FAIL: $FAIL"
echo "  SKIP: $SKIP"
echo ""
echo "  Log directory: $LOG_DIR"
echo "  Summary: $SUMMARY_LOG"
echo "=========================================="

# Exit code
if [[ $FAIL -gt 0 ]]; then
    echo ""
    echo "[TRADER_TESTS] FAILED"
    exit 1
else
    echo ""
    echo "[TRADER_TESTS] ALL PASS"
    exit 0
fi
