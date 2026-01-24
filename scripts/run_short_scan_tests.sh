#!/bin/bash
# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_short_scan_tests.sh
#
# P1-549: SHORT 스캐너 테스트 러너
# .env 수정 없이 docker exec 환경변수 주입으로 TC 실행
#
# 사용법:
#   MODE=DRY_RUN ./scripts/run_short_scan_tests.sh   # 기본 (권장)
#   MODE=LIVE ./scripts/run_short_scan_tests.sh      # 실거래 주의
#   TC=TC01 ./scripts/run_short_scan_tests.sh        # 특정 TC만 실행

set -euo pipefail

# ============================================
# 설정
# ============================================
CONTAINER_NAME="coinet"
LOG_DIR="logs/tests/short_scan"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
MODE="${MODE:-DRY_RUN}"
TC_FILTER="${TC:-}"  # 특정 TC만 실행 (빈값이면 전체)

# 모드 플래그 결정
if [[ "$MODE" == "LIVE" ]]; then
    PY_FLAG="--live"
    echo "⚠️  MODE=LIVE: 실거래 모드로 실행합니다!"
else
    PY_FLAG="--dry-run"
    echo "✅ MODE=DRY_RUN: 시뮬레이션 모드로 실행합니다"
fi

# 로그 디렉토리 생성
mkdir -p "$LOG_DIR"

# 결과 카운터
PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
INFO_COUNT=0

# ============================================
# 유틸리티 함수
# ============================================

# TC 실행 함수
# $1: TC 이름
# $2: 설명
# $3: 환경변수 (KEY=VAL KEY2=VAL2 형식)
# $4: 기대 패턴 (grep -E 패턴)
# $5: 필수 여부 (required|optional)
run_tc() {
    local tc_name="$1"
    local description="$2"
    local env_vars="$3"
    local expected_pattern="$4"
    local required="${5:-required}"

    # TC 필터링
    if [[ -n "$TC_FILTER" && "$TC_FILTER" != "$tc_name" ]]; then
        return 0
    fi

    local log_file="${LOG_DIR}/${tc_name}_${TIMESTAMP}.log"

    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "[$tc_name] $description"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # docker exec 명령 구성
    # 환경변수를 -e 플래그로 변환
    local env_flags=""
    for kv in $env_vars; do
        env_flags="$env_flags -e $kv"
    done

    # 공통 환경변수
    env_flags="$env_flags -e SHORT_SCAN_ENABLED=true"
    # P1-553: Telegram 억제 (테스트 러너에서 알림 노이즈 제거)
    env_flags="$env_flags -e TELEGRAM_CHAT_ID="
    # P1-554: Gemini 호출 억제 (429/쿨다운 노이즈 제거, 테스트 속도 향상)
    env_flags="$env_flags -e LLM_PROVIDER=disabled"

    # 실행
    echo "실행 중..."
    if sudo docker exec $env_flags "$CONTAINER_NAME" \
        python main.py $PY_FLAG --symbol KRW-BTC 2>&1 | tee "$log_file"; then
        :
    else
        echo "[WARN] docker exec 종료 코드: $?"
    fi

    # 패턴 검증
    echo ""
    echo "검증: grep -E '$expected_pattern'"
    if grep -qE "$expected_pattern" "$log_file"; then
        if [[ "$required" == "optional" ]]; then
            echo "✅ [$tc_name] INFO (optional pattern matched)"
            ((INFO_COUNT++)) || true
        else
            echo "✅ [$tc_name] PASS"
            ((PASS_COUNT++)) || true
        fi
    else
        if [[ "$required" == "optional" ]]; then
            echo "ℹ️  [$tc_name] INFO (optional pattern not matched - acceptable)"
            ((INFO_COUNT++)) || true
        else
            echo "❌ [$tc_name] FAIL - 기대 패턴 미발견"
            ((FAIL_COUNT++)) || true
        fi
    fi

    echo "로그: $log_file"
}

# ============================================
# 사전 검증
# ============================================
echo ""
echo "========================================"
echo "P1-549: SHORT 스캐너 테스트 러너"
echo "========================================"
echo "시간: $(date '+%Y-%m-%d %H:%M:%S')"
echo "모드: $MODE"
echo ""

# 컨테이너 실행 확인
if ! sudo docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    echo "❌ 컨테이너 '$CONTAINER_NAME' 가 실행 중이 아닙니다."
    echo "   먼저 ./run.sh live 로 컨테이너를 시작하세요."
    exit 1
fi

echo "✅ 컨테이너 실행 중: $CONTAINER_NAME"

# ============================================
# TC01 – 기본 스캔 흐름
# ============================================
run_tc "TC01" "기본 스캔 흐름" \
    "SHORT_SCAN_TOP_N=20 SHORT_SCAN_LOG_TOPK=5 SHORT_SCAN_STICKY_MINUTES=0 SHORT_SCAN_MIN_VOLUME_KRW=0 SHORT_SCAN_MAX_VOLATILITY_PCT=100" \
    "(SHORT_SCAN.*selected=|CYCLE.*symbol=)" \
    "required"

# ============================================
# TC02 – allowlist no_candidates → fallback
# ============================================
run_tc "TC02" "allowlist no_candidates → fallback" \
    "SHORT_SCAN_ALLOWLIST=KRW-NOTEXIST SHORT_SCAN_STICKY_MINUTES=0" \
    "(no.candidates|reason=no_candidates|source=fallback)" \
    "required"

# ============================================
# TC03 – sticky_hold 강제 유지
# ============================================
# 먼저 상태 파일이 있어야 스티키가 동작함
run_tc "TC03" "sticky_hold 강제 유지" \
    "SHORT_SCAN_STICKY_MINUTES=9999 SHORT_SCAN_SWITCH_MIN_IMPROVEMENT_PCT=99" \
    "(decision=HOLD|sticky_active|sticky_hold|same_symbol)" \
    "required"

# ============================================
# TC04 – priority 선택 케이스 (optional)
# ============================================
run_tc "TC04" "priority 선택 케이스" \
    "SHORT_PRIORITY_SYMBOLS=KRW-BTC SHORT_SCAN_STICKY_MINUTES=0" \
    "source=priority" \
    "optional"

# ============================================
# TC05 – volatility 필터 엄격
# ============================================
run_tc "TC05" "volatility 필터 엄격" \
    "SHORT_SCAN_MAX_VOLATILITY_PCT=0.01 SHORT_SCAN_STICKY_MINUTES=0" \
    "filtered_by_volatility=[1-9]" \
    "required"

# ============================================
# TC06 – 상태 파일 검증
# ============================================
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "[TC06] 상태 파일 생성/갱신"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# TC 필터링
if [[ -z "$TC_FILTER" || "$TC_FILTER" == "TC06" ]]; then
    STATE_FILE="data/short_scan_state.json"

    if sudo docker exec "$CONTAINER_NAME" test -f "$STATE_FILE"; then
        echo "✅ 상태 파일 존재: $STATE_FILE"

        # 필드 검증
        STATE_CONTENT=$(sudo docker exec "$CONTAINER_NAME" cat "$STATE_FILE")
        echo "내용:"
        echo "$STATE_CONTENT" | head -20

        if echo "$STATE_CONTENT" | grep -q '"symbol"'; then
            echo ""
            echo "✅ [TC06] PASS - 필수 필드 존재"
            ((PASS_COUNT++)) || true
        else
            echo ""
            echo "❌ [TC06] FAIL - 필수 필드 누락"
            ((FAIL_COUNT++)) || true
        fi
    else
        echo "❌ 상태 파일 없음: $STATE_FILE"
        echo "❌ [TC06] FAIL"
        ((FAIL_COUNT++)) || true
    fi
fi

# ============================================
# 결과 요약
# ============================================
echo ""
echo "========================================"
echo "테스트 결과 요약"
echo "========================================"
echo "✅ PASS: $PASS_COUNT"
echo "❌ FAIL: $FAIL_COUNT"
echo "ℹ️  INFO: $INFO_COUNT"
echo "⏭️  SKIP: $SKIP_COUNT"
echo ""
echo "로그 디렉토리: $LOG_DIR"
echo ""

if [[ $FAIL_COUNT -gt 0 ]]; then
    echo "❌ 일부 테스트 실패"
    exit 1
else
    echo "✅ 모든 필수 테스트 통과"
    exit 0
fi
