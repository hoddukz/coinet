#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_live_once_check.sh
#
# P1-582: LIVE once 실행 전 가드 검사
# - TEST 플래그 존재 여부
# - SHORT_LIVE_ALLOW 존재 여부
# - Upbit 키 존재 여부

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SYMBOL="${1:-KRW-BTC}"

fail=0

log() { printf "\n[%s] %s\n" "$(date '+%F %T')" "$*"; }
ok()  { echo "✅ $*"; }
bad() { echo "❌ $*"; fail=1; }
warn() { echo "⚠️  $*"; }

log "P1-582 LIVE ONCE PRE-CHECK (symbol=$SYMBOL)"

# ============================================
# 1. .env 파일 존재 확인
# ============================================
if [[ ! -f ".env" ]]; then
  bad ".env 파일이 없습니다"
  exit 1
fi
ok ".env 파일 존재"

# ============================================
# 2. TEST 플래그 체크 (있으면 차단)
# ============================================
log "STEP 1: TEST 플래그 체크"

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

if [[ $fail -eq 0 ]]; then
  ok "TEST 플래그 없음"
fi

# ============================================
# 3. LIVE 필수 가드 체크
# ============================================
log "STEP 2: LIVE 필수 가드 체크"

# SHORT_LIVE_ALLOW=YES 필수
if grep -qE "^SHORT_LIVE_ALLOW=YES" .env; then
  ok "SHORT_LIVE_ALLOW=YES 설정됨"
else
  bad "SHORT_LIVE_ALLOW=YES 미설정 (LIVE 금지)"
fi

# DRY_RUN=false 확인
if grep -qE "^DRY_RUN=false" .env; then
  ok "DRY_RUN=false 설정됨"
else
  warn "DRY_RUN=false 미설정 (--live 인자로 override 가능)"
fi

# ============================================
# 4. Upbit API 키 체크
# ============================================
log "STEP 3: Upbit API 키 체크"

ACCESS_KEY=$(grep -E "^UPBIT_ACCESS_KEY=" .env | cut -d'=' -f2 || echo "")
SECRET_KEY=$(grep -E "^UPBIT_SECRET_KEY=" .env | cut -d'=' -f2 || echo "")

if [[ -z "$ACCESS_KEY" ]] || [[ "$ACCESS_KEY" == "your_access_key_here" ]]; then
  bad "UPBIT_ACCESS_KEY 미설정 또는 기본값"
else
  ok "UPBIT_ACCESS_KEY 설정됨"
fi

if [[ -z "$SECRET_KEY" ]] || [[ "$SECRET_KEY" == "your_secret_key_here" ]]; then
  bad "UPBIT_SECRET_KEY 미설정 또는 기본값"
else
  ok "UPBIT_SECRET_KEY 설정됨"
fi

# ============================================
# 5. 최종 판정
# ============================================
log "P1-582 LIVE ONCE PRE-CHECK 완료"

if [[ $fail -ne 0 ]]; then
  bad "가드 검사 실패 - LIVE 실행 차단"
  echo ""
  echo "해결 방법:"
  echo "  1. .env에서 TEST 플래그 제거/주석 처리"
  echo "  2. SHORT_LIVE_ALLOW=YES 추가"
  echo "  3. Upbit API 키 설정"
  exit 1
fi

ok "ALL CHECKS PASSED"
echo ""

# ============================================
# 6. 확인 프롬프트
# ============================================
echo "========================================="
echo "⚠️  LIVE 모드로 1회 실행합니다."
echo "   실제 거래가 발생할 수 있습니다!"
echo "   심볼: $SYMBOL"
echo "========================================="
echo ""
read -p "계속하시겠습니까? (yes/no): " CONFIRM

if [[ "$CONFIRM" != "yes" ]]; then
  echo "취소되었습니다."
  exit 0
fi

# ============================================
# 7. LIVE once 실행
# ============================================
log "LIVE once 실행 시작..."

TS="$(date +%Y%m%d_%H%M%S)"
LOGFILE="logs/live_once_${TS}.log"
mkdir -p logs

docker exec coinet python main.py --live --once --symbol "$SYMBOL" 2>&1 | tee "$LOGFILE"

log "LIVE once 완료 - 로그: $LOGFILE"
