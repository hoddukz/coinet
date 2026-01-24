#!/bin/bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_live_short_safe.sh
#
# P1-570: LIVE SHORT 안전 실행 프리셋 스크립트
# - 안전한 기본값 강제 적용
# - run.sh를 경유하여 실행
#
# 사용법:
#   ./scripts/run_live_short_safe.sh
#   ./scripts/run_live_short_safe.sh --symbol KRW-ETH
#

set -euo pipefail

# ============================================
# P1-570: 안전 프리셋 값
# ============================================
export SHORT_ENGINE_ENABLED=true
export SHORT_ENTRY_MODE=rule
export SHORT_ENTRY_COOLDOWN_MIN=60          # 연속 진입 제한 60분
export SHORT_ENTRY_MIN_VOLUME_KRW=1000000000  # 최소 거래대금 10억
export SHORT_ENTRY_PANIC_DROP_PCT=-10       # 급락 감지 -10%
export SHORT_ENTRY_PANIC_COOLDOWN_MIN=60    # 급락 후 60분 대기
export SHORT_ENTRY_MAX_RSI=30               # 과매도 구간만 진입
export SHORT_SL_PCT=0.02                    # 손절 2%
export SHORT_TP_PCT=0.05                    # 익절 5%
export SHORT_MAX_HOLD_MINUTES=240           # 최대 보유 4시간

# 텔레그램 알림 강제 활성화 (이미 .env에 설정되어 있어야 함)
# export TELEGRAM_BOT_TOKEN=...  # .env에서 로드됨
# export TELEGRAM_CHAT_ID=...    # .env에서 로드됨

# ============================================
# 프리셋 출력
# ============================================
echo ""
echo "========================================"
echo "P1-570: LIVE SHORT 안전 실행 프리셋"
echo "========================================"
echo "SHORT_ENGINE_ENABLED      = $SHORT_ENGINE_ENABLED"
echo "SHORT_ENTRY_MODE          = $SHORT_ENTRY_MODE"
echo "SHORT_ENTRY_COOLDOWN_MIN  = $SHORT_ENTRY_COOLDOWN_MIN"
echo "SHORT_ENTRY_MIN_VOLUME_KRW= $SHORT_ENTRY_MIN_VOLUME_KRW (10억)"
echo "SHORT_ENTRY_PANIC_DROP_PCT= $SHORT_ENTRY_PANIC_DROP_PCT"
echo "SHORT_ENTRY_PANIC_COOLDOWN= $SHORT_ENTRY_PANIC_COOLDOWN_MIN"
echo "SHORT_ENTRY_MAX_RSI       = $SHORT_ENTRY_MAX_RSI"
echo "SHORT_SL_PCT              = $SHORT_SL_PCT (2%)"
echo "SHORT_TP_PCT              = $SHORT_TP_PCT (5%)"
echo "SHORT_MAX_HOLD_MINUTES    = $SHORT_MAX_HOLD_MINUTES (4시간)"
echo "========================================"
echo ""

# ============================================
# 확인 프롬프트
# ============================================
echo "⚠️  LIVE 모드로 실행합니다. 실거래가 발생합니다!"
echo ""
read -p "계속하시겠습니까? (yes/no): " CONFIRM

if [[ "$CONFIRM" != "yes" ]]; then
    echo "취소되었습니다."
    exit 0
fi

# ============================================
# run.sh 경유 실행
# ============================================
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo ""
echo "🚀 LIVE 실행 시작..."
echo ""

# run.sh live 실행 (추가 인자 전달)
cd "$PROJECT_DIR"
exec ./run.sh live --loop "$@"
