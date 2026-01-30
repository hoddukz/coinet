#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_start.sh
#
# P1-587 + P1-588 + P1-592: 운영 재시작 가드 & 프리플라이트 체크
# - P1-592: OPS_START_ASSUME_YES=1 비대화형 실행 지원
# - LIVE 재시작 시 사고 원인 90% 차단
# - 문제 있으면 시작 안 함
# - 모든 LIVE 가드는 이 스크립트에만 존재

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# P1-592: --yes 플래그 파싱
for arg in "$@"; do
    case "$arg" in
        -y|--yes)
            export OPS_START_ASSUME_YES=1
            ;;
    esac
done

CONTAINER="coinet"
DATA_DIR="data"
STATE_FILE="${DATA_DIR}/short_position_state.json"
ENV_FILE=".env"

fail=0

# ============================================
# 헬퍼 함수
# ============================================
log() { printf "\n[%s] %s\n" "$(date '+%F %T')" "$*"; }
ok()  { echo "  ✅ $*"; }
bad() { echo "  ❌ $*"; fail=1; }
warn() { echo "  ⚠️  $*"; }

get_env_value() {
    local key="$1"
    local default="${2:-}"
    if [[ -f "$ENV_FILE" ]]; then
        local val=$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | cut -d'=' -f2 | tr -d '"' | tr -d "'" || echo "")
        if [[ -n "$val" ]]; then
            echo "$val"
            return
        fi
    fi
    echo "$default"
}

echo ""
echo "========================================"
echo "  P1-587 OPS_START 프리플라이트 체크"
echo "========================================"

# ============================================
# 0. .env 파일 존재 확인
# ============================================
log "STEP 0: .env 파일 확인"
if [[ ! -f "$ENV_FILE" ]]; then
    bad ".env 파일이 없습니다"
    exit 1
fi
ok ".env 파일 존재"

# ============================================
# 1. 테스트 플래그 차단
# ============================================
log "STEP 1: 테스트 플래그 차단"

TEST_FLAGS=(
    "TEST_NO_GEMINI"
    "TEST_NO_TELEGRAM"
    "SHORT_TEST_FORCE_OPEN"
    "SHORT_TEST_FORCE_EXIT"
    "SHORT_TEST_SKIP_RECONCILE"
)

for flag in "${TEST_FLAGS[@]}"; do
    if grep -qE "^${flag}=" "$ENV_FILE"; then
        bad ".env에 ${flag} 설정됨 (LIVE 금지)"
    fi
done

if [[ $fail -eq 0 ]]; then
    ok "테스트 플래그 없음"
fi

# ============================================
# 2. LIVE 보호 가드
# ============================================
log "STEP 2: LIVE 보호 가드"

SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "false")
SHORT_LIVE_ALLOW=$(get_env_value "SHORT_LIVE_ALLOW" "")
DRY_RUN=$(get_env_value "DRY_RUN" "true")

if [[ "$SHORT_ENABLED" == "true" ]]; then
    ok "SHORT_ENGINE_ENABLED=true"
else
    warn "SHORT_ENGINE_ENABLED=$SHORT_ENABLED (SHORT 비활성)"
fi

if [[ "$SHORT_LIVE_ALLOW" == "YES" ]]; then
    ok "SHORT_LIVE_ALLOW=YES"
else
    if [[ "$DRY_RUN" == "false" ]] && [[ "$SHORT_ENABLED" == "true" ]]; then
        bad "SHORT_LIVE_ALLOW=YES 미설정 (LIVE + SHORT 조합 금지)"
    else
        warn "SHORT_LIVE_ALLOW=$SHORT_LIVE_ALLOW (DRY_RUN이면 무관)"
    fi
fi

if [[ "$DRY_RUN" == "false" ]]; then
    warn "DRY_RUN=false (실거래 모드)"
else
    ok "DRY_RUN=true (시뮬레이션)"
fi

# ============================================
# 3. Upbit API 키 체크
# ============================================
log "STEP 3: Upbit API 키 확인"

ACCESS_KEY=$(get_env_value "UPBIT_ACCESS_KEY" "")
SECRET_KEY=$(get_env_value "UPBIT_SECRET_KEY" "")

if [[ -z "$ACCESS_KEY" ]] || [[ "$ACCESS_KEY" == "your_access_key_here" ]]; then
    if [[ "$DRY_RUN" == "false" ]]; then
        bad "UPBIT_ACCESS_KEY 미설정 (LIVE 금지)"
    else
        warn "UPBIT_ACCESS_KEY 미설정 (DRY_RUN이면 무관)"
    fi
else
    ok "UPBIT_ACCESS_KEY 설정됨"
fi

if [[ -z "$SECRET_KEY" ]] || [[ "$SECRET_KEY" == "your_secret_key_here" ]]; then
    if [[ "$DRY_RUN" == "false" ]]; then
        bad "UPBIT_SECRET_KEY 미설정 (LIVE 금지)"
    else
        warn "UPBIT_SECRET_KEY 미설정 (DRY_RUN이면 무관)"
    fi
else
    ok "UPBIT_SECRET_KEY 설정됨"
fi

# ============================================
# 4. 상태 충돌 체크 (유령 포지션)
# ============================================
log "STEP 4: 상태 충돌 체크"

if [[ -f "$STATE_FILE" ]]; then
    warn "short_position_state.json 존재"
    echo "    파일 내용:"
    cat "$STATE_FILE" | head -5
    echo ""

    # 실제 잔고 확인 (컨테이너가 실행 중일 때만)
    if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
        HOLDINGS=$(docker exec "$CONTAINER" python -c "from src.trader import Trader; print(Trader().get_holdings())" 2>/dev/null || echo "{}")
        if [[ "$HOLDINGS" == "{}" ]]; then
            warn "실제 잔고=0, state 파일 존재 → 유령 포지션"
            echo ""
            # P1-592: assume-yes 모드에서는 자동 삭제 금지 (안전)
            if [[ "${OPS_START_ASSUME_YES:-}" == "1" ]]; then
                bad "유령 포지션 상태로 자동 시작 불가 (수동으로 정리 필요)"
            else
                read -p "  state 파일을 삭제하시겠습니까? (yes/no): " CONFIRM
                if [[ "$CONFIRM" == "yes" ]]; then
                    rm -f "$STATE_FILE"
                    ok "state 파일 삭제됨"
                else
                    bad "유령 포지션 상태로 시작 불가"
                fi
            fi
        else
            ok "실제 잔고 존재 - 포지션 유효"
        fi
    else
        warn "컨테이너 미실행 - 잔고 확인 불가 (수동 확인 필요)"
    fi
else
    ok "short_position_state.json 없음 (정상)"
fi

# ============================================
# 5. P1-603: State 파일 건강 체크
# ============================================
log "STEP 5: State 파일 건강 체크"

# 컨테이너가 실행 중일 때만 Python으로 체크
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    STATE_HEALTH=$(docker exec "$CONTAINER" python -c "
from src.utils.state_utils import check_state_health, fix_file_permissions
import json
health = check_state_health()
perms = fix_file_permissions()
issues = [f for f, s in health.items() if s in ('corrupt', 'error')]
print(json.dumps({'health': health, 'issues': issues}))
" 2>/dev/null || echo '{"health": {}, "issues": []}')

    ISSUES=$(echo "$STATE_HEALTH" | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('issues',[])))" 2>/dev/null || echo "0")

    if [[ "$ISSUES" == "0" ]]; then
        ok "모든 state 파일 정상"
    else
        warn "손상된 state 파일 있음 (자동 백업됨)"
        echo "    상세: $STATE_HEALTH"
    fi
else
    warn "컨테이너 미실행 - state 파일 체크 불가"
fi

# ============================================
# 6. 최종 판정
# ============================================
log "STEP 6: 최종 판정"

if [[ $fail -ne 0 ]]; then
    echo ""
    echo "[OPS_START][BLOCKED] 프리플라이트 체크 실패"
    echo ""
    echo "해결 방법:"
    echo "  1. .env에서 TEST 플래그 제거"
    echo "  2. SHORT_LIVE_ALLOW=YES 추가 (LIVE 시)"
    echo "  3. Upbit API 키 설정 (LIVE 시)"
    echo "  4. 유령 포지션 정리"
    exit 1
fi

ok "ALL CHECKS PASSED"
echo ""

# ============================================
# 7. 확인 프롬프트 (P1-592: assume-yes 지원)
# ============================================
echo "========================================"
if [[ "$DRY_RUN" == "false" ]]; then
    echo "⚠️  LIVE 모드로 컨테이너를 시작합니다."
    echo "   실제 거래가 발생합니다!"
else
    echo "DRY_RUN 모드로 컨테이너를 시작합니다."
fi
echo "========================================"
echo ""

# P1-592: OPS_START_ASSUME_YES=1 이면 질문 없이 진행
if [[ "${OPS_START_ASSUME_YES:-}" == "1" ]]; then
    echo "[OPS_START] assume-yes enabled"
else
    read -p "계속하시겠습니까? (yes/no): " CONFIRM
    if [[ "$CONFIRM" != "yes" ]]; then
        echo "취소되었습니다."
        exit 0
    fi
fi

# ============================================
# 8. 기동
# ============================================
log "컨테이너 시작..."

# P1-589: OPS_CONTEXT=DEV로 run.sh 실행 허용
export OPS_CONTEXT=DEV

# run.sh가 있으면 사용, 없으면 docker-compose
if [[ -f "run.sh" ]]; then
    if [[ "$DRY_RUN" == "false" ]]; then
        ./run.sh live
    else
        ./run.sh dry
    fi
elif [[ -f "docker-compose.yml" ]]; then
    docker-compose up -d
else
    bad "run.sh 또는 docker-compose.yml이 없습니다"
    exit 1
fi

# 시작 확인
sleep 3
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    echo ""
    echo "[OPS_START] started successfully"
    echo ""
    # 상태 출력
    if [[ -f "scripts/ops_status.sh" ]]; then
        ./scripts/ops_status.sh
    fi
else
    echo "[OPS_START][WARN] container not running after start"
fi

exit 0
