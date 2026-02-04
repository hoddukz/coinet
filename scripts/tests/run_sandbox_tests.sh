#!/usr/bin/env bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_sandbox_tests.sh
#
# P1-537: 샌드박스 테스트 러너
# 표준 TC들을 1커맨드로 실행하고 결과 요약 출력
#
# 사용법:
#   cd /volume2/data1/my_project/coinet
#   ./scripts/run_sandbox_tests.sh

set -euo pipefail

# 색상 정의
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 프로젝트 루트
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
DATA_DIR="${PROJECT_DIR}/data"
BACKUP_DIR="/tmp/coinet_test_backup_$$"
LOG_DIR="/tmp/coinet_test_logs_$$"

# 결과 저장
declare -a TC_NAMES
declare -a TC_RESULTS
declare -a TC_LOGS

PASS_COUNT=0
FAIL_COUNT=0

# 헬퍼 함수
log_info() { echo -e "${YELLOW}[INFO]${NC} $1"; }
log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; }

# 데이터 백업
backup_data() {
    log_info "데이터 백업 중..."
    mkdir -p "$BACKUP_DIR"
    cp -f "$DATA_DIR/positions.json" "$BACKUP_DIR/" 2>/dev/null || true
    cp -f "$DATA_DIR/long_state.json" "$BACKUP_DIR/" 2>/dev/null || true
}

# 데이터 복원
restore_data() {
    log_info "데이터 복원 중..."
    if [[ -f "$BACKUP_DIR/positions.json" ]]; then
        cp -f "$BACKUP_DIR/positions.json" "$DATA_DIR/"
    else
        rm -f "$DATA_DIR/positions.json"
    fi
    if [[ -f "$BACKUP_DIR/long_state.json" ]]; then
        cp -f "$BACKUP_DIR/long_state.json" "$DATA_DIR/"
    else
        rm -f "$DATA_DIR/long_state.json"
    fi
    rm -rf "$BACKUP_DIR"
}

# 정리 함수 (스크립트 종료 시 호출)
cleanup() {
    restore_data
    log_info "정리 완료"
}
trap cleanup EXIT

# 테스트 실행 함수
run_test() {
    local tc_name="$1"
    local env_vars="$2"
    local expected_pattern="$3"
    local setup_cmd="${4:-}"

    log_info "[$tc_name] 실행 중..."

    # 설정 실행 (있으면)
    if [[ -n "$setup_cmd" ]]; then
        eval "$setup_cmd"
    fi

    # 로그 파일
    mkdir -p "$LOG_DIR"
    local log_file="$LOG_DIR/${tc_name}.log"

    # main.py 실행 (샌드박스 + DRY_RUN=false + LIVE)
    # 주의: 샌드박스가 실주문을 차단하므로 안전
    cd "$PROJECT_DIR"
    (
        export BALANCE_SANDBOX=yes
        export LIVE_CONFIRM=yes
        export DRY_RUN=false
        eval "export $env_vars"
        python main.py --live --symbol KRW-BTC 2>&1 | head -200
    ) > "$log_file" 2>&1 || true

    # 결과 판정
    if grep -qE "$expected_pattern" "$log_file"; then
        log_pass "[$tc_name] 패턴 일치: $expected_pattern"
        TC_RESULTS+=("PASS")
        ((PASS_COUNT++))
    else
        log_fail "[$tc_name] 패턴 미발견: $expected_pattern"
        TC_RESULTS+=("FAIL")
        ((FAIL_COUNT++))
        echo "--- 마지막 60줄 로그 ---"
        tail -60 "$log_file"
        echo "------------------------"
    fi

    TC_NAMES+=("$tc_name")
    TC_LOGS+=("$log_file")
}

# 메인
main() {
    echo "=============================================="
    echo "P1-537 샌드박스 테스트 러너"
    echo "=============================================="
    echo ""

    backup_data

    # TC-1: SANDBOX ON 표시 확인
    run_test "TC-1_SANDBOX_ON" \
        "SANDBOX_SYMBOL=KRW-BTC SANDBOX_QTY=0.0001 SANDBOX_PRICE=135000000" \
        "SANDBOX.*ENABLED|SANDBOX.*enabled" \
        "rm -f $DATA_DIR/positions.json $DATA_DIR/long_state.json"

    # TC-2: SYNC — 미추적 포지션 → HALT
    # 조건: 잔고>0, 내부 positions.json 없음, long_state.json 없음
    run_test "TC-2_SYNC_UNTRACKED" \
        "SANDBOX_SYMBOL=KRW-BTC SANDBOX_QTY=0.0001 SANDBOX_PRICE=135000000" \
        "SYNC ERROR|미추적|거래 중단" \
        "rm -f $DATA_DIR/positions.json $DATA_DIR/long_state.json"

    # TC-3: SYNC — long_state 존재 시 미추적 억제 → SYNC OK
    # 조건: 잔고>0, 내부 없음, long_state.json 있음
    run_test "TC-3_SYNC_LONG_STATE_OK" \
        "SANDBOX_SYMBOL=KRW-BTC SANDBOX_QTY=0.0001 SANDBOX_PRICE=135000000" \
        "SYNC OK.*LONG 상태 존재" \
        'rm -f $DATA_DIR/positions.json && cat > $DATA_DIR/long_state.json << EOF
{
  "version": 1,
  "symbols": {
    "KRW-BTC": {
      "last_buy_ts": "2025-01-01T00:00:00",
      "last_buy_price": 130000000,
      "last_buy_reason": "TEST",
      "buy_count": 1
    }
  }
}
EOF'

    # TC-4: SYNC — 유령 포지션 → HALT
    # 조건: 내부 positions.json 있음, 잔고=0
    run_test "TC-4_SYNC_GHOST" \
        "SANDBOX_SYMBOL=KRW-BTC SANDBOX_QTY=0 SANDBOX_PRICE=135000000" \
        "SYNC ERROR|유령 포지션" \
        'rm -f $DATA_DIR/long_state.json && cat > $DATA_DIR/positions.json << EOF
{
  "KRW-BTC": {
    "symbol": "KRW-BTC",
    "entry_price": 130000000,
    "quantity": 0.0001,
    "entry_time": "2025-01-01T00:00:00",
    "highest_price": 130000000,
    "trailing_activated": false,
    "position_type": "SHORT"
  }
}
EOF'

    # TC-5: TAKE_PROFIT 스코프 잠금 (SHORT 포지션에서 TP 미발동)
    # 조건: SHORT 포지션, 가격 +20% 이상
    run_test "TC-5_TP_SCOPE_SHORT" \
        "SANDBOX_SYMBOL=KRW-BTC SANDBOX_QTY=0.0001 SANDBOX_PRICE=156000000" \
        "LONG.*판단|SHORT|AI 판단" \
        'rm -f $DATA_DIR/long_state.json && cat > $DATA_DIR/positions.json << EOF
{
  "KRW-BTC": {
    "symbol": "KRW-BTC",
    "entry_price": 130000000,
    "quantity": 0.0001,
    "entry_time": "2025-01-01T00:00:00",
    "highest_price": 130000000,
    "trailing_activated": false,
    "position_type": "SHORT"
  }
}
EOF'
    # TC-5는 "[LONG][TP]" 로그가 없어야 PASS (역으로 확인 필요)
    # 위 run_test는 일반 패턴 확인이므로, 추가 검증 필요
    local tc5_log="$LOG_DIR/TC-5_TP_SCOPE_SHORT.log"
    if grep -q "LONG.*TP.*TAKE PROFIT" "$tc5_log" 2>/dev/null; then
        log_fail "[TC-5] SHORT 포지션에서 TAKE_PROFIT 발동됨 (스코프 잠금 실패)"
        TC_RESULTS[-1]="FAIL"
        ((PASS_COUNT--))
        ((FAIL_COUNT++))
    fi

    echo ""
    echo "=============================================="
    echo "테스트 결과 요약"
    echo "=============================================="
    printf "%-25s | %s\n" "테스트 케이스" "결과"
    echo "----------------------------------------------"
    for i in "${!TC_NAMES[@]}"; do
        local name="${TC_NAMES[$i]}"
        local result="${TC_RESULTS[$i]}"
        if [[ "$result" == "PASS" ]]; then
            printf "%-25s | ${GREEN}%s${NC}\n" "$name" "$result"
        else
            printf "%-25s | ${RED}%s${NC}\n" "$name" "$result"
        fi
    done
    echo "----------------------------------------------"
    echo -e "총 ${#TC_NAMES[@]}개 / ${GREEN}통과 ${PASS_COUNT}개${NC} / ${RED}실패 ${FAIL_COUNT}개${NC}"
    echo ""

    if [[ $FAIL_COUNT -gt 0 ]]; then
        echo "로그 디렉토리: $LOG_DIR"
        exit 1
    else
        rm -rf "$LOG_DIR"
        exit 0
    fi
}

main "$@"
