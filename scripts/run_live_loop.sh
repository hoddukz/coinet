#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_live_loop.sh
#
# P1-582: LIVE 루프 실행 표준 래퍼
# - 가드 검사 후 루프 실행
# - 로그 파일명 표준화

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SYMBOL="${1:-KRW-BTC}"

fail=0

log() { printf "\n[%s] %s\n" "$(date '+%F %T')" "$*"; }
ok()  { echo "✅ $*"; }
bad() { echo "❌ $*"; fail=1; }

log "P1-582 LIVE LOOP PRE-CHECK (symbol=$SYMBOL)"

# ============================================
# 1. .env 파일 존재 확인
# ============================================
if [[ ! -f ".env" ]]; then
  bad ".env 파일이 없습니다"
  exit 1
fi

# ============================================
# 2. TEST 플래그 체크 (있으면 차단)
# ============================================
TEST_FLAGS=(
  "TEST_NO_GEMINI"
  "TEST_NO_TELEGRAM"
  "SHORT_TEST_FORCE_OPEN"
  "SHORT_TEST_FORCE_EXIT"
  "SHORT_TEST_SKIP_RECONCILE"
)

for flag in "${TEST_FLAGS[@]}"; do
  if grep -qE "^${flag}=" .env; then
    bad ".env에 ${flag} 설정됨 (LIVE 금지)"
  fi
done

# ============================================
# 3. LIVE 필수 가드 체크
# ============================================
if ! grep -qE "^SHORT_LIVE_ALLOW=YES" .env; then
  bad "SHORT_LIVE_ALLOW=YES 미설정"
fi

# Upbit 키 체크
ACCESS_KEY=$(grep -E "^UPBIT_ACCESS_KEY=" .env | cut -d'=' -f2 || echo "")
SECRET_KEY=$(grep -E "^UPBIT_SECRET_KEY=" .env | cut -d'=' -f2 || echo "")

if [[ -z "$ACCESS_KEY" ]] || [[ "$ACCESS_KEY" == "your_access_key_here" ]]; then
  bad "UPBIT_ACCESS_KEY 미설정"
fi

if [[ -z "$SECRET_KEY" ]] || [[ "$SECRET_KEY" == "your_secret_key_here" ]]; then
  bad "UPBIT_SECRET_KEY 미설정"
fi

# ============================================
# 4. 최종 판정
# ============================================
if [[ $fail -ne 0 ]]; then
  bad "가드 검사 실패 - LIVE 루프 차단"
  exit 1
fi

ok "ALL CHECKS PASSED"

# ============================================
# 5. 확인 프롬프트
# ============================================
echo ""
echo "========================================="
echo "⚠️  LIVE 무한 루프를 시작합니다."
echo "   실제 거래가 계속 발생합니다!"
echo "   심볼: $SYMBOL"
echo "   종료: Ctrl+C"
echo "========================================="
echo ""
read -p "계속하시겠습니까? (yes/no): " CONFIRM

if [[ "$CONFIRM" != "yes" ]]; then
  echo "취소되었습니다."
  exit 0
fi

# ============================================
# 6. 로그 파일 준비
# ============================================
DATE="$(date +%Y%m%d)"
TS="$(date +%H%M%S)"
LOGDIR="logs/live"
mkdir -p "$LOGDIR"

LOGFILE="${LOGDIR}/live_loop_${DATE}_${TS}_${SYMBOL}.log"

log "LIVE 루프 시작 - 로그: $LOGFILE"
echo "로그 실시간 확인: tail -f $LOGFILE"
echo ""

# ============================================
# 7. LIVE 루프 실행
# ============================================
docker exec coinet python main.py --live --loop --symbol "$SYMBOL" 2>&1 | tee "$LOGFILE"

EXIT_CODE=$?

log "LIVE 루프 종료 (exit_code=$EXIT_CODE)"
log "로그 파일: $LOGFILE"

exit $EXIT_CODE
