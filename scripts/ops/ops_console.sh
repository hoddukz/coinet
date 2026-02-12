#!/bin/bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops/ops_console.sh
#
# Coinet 운영 콘솔 - 대화형 메뉴 기반 운영 도구
# 사용법: ./scripts/ops_console.sh

set -uo pipefail

# ============================================
# 설정
# ============================================
# 심볼릭 링크 지원: 실제 스크립트 경로 추적
SCRIPT_PATH="$0"
if [[ -L "$SCRIPT_PATH" ]]; then
    SCRIPT_PATH="$(readlink -f "$SCRIPT_PATH" 2>/dev/null || readlink "$SCRIPT_PATH")"
fi
SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
PROJECT_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"  # scripts/ops → scripts → project root
ARCHIVE_DIR="$PROJECT_DIR/archive"
STATE_DIR="$ARCHIVE_DIR/state"
DB_DIR="$ARCHIVE_DIR/db"
LOGS_DIR="$ARCHIVE_DIR/logs"
REPORTS_DIR="$ARCHIVE_DIR/reports"
# 하위 호환 (기존 DATA_DIR 참조)
DATA_DIR="$STATE_DIR"
CONTAINER_NAME="coinet"

# 색상
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color
BOLD='\033[1m'

# ============================================
# Docker 명령어 결정 (NAS: /usr/local/bin/docker)
# ============================================
if /usr/local/bin/docker ps &>/dev/null 2>&1; then
    DOCKER_CMD="/usr/local/bin/docker"
elif docker ps &>/dev/null 2>&1; then
    DOCKER_CMD="docker"
else
    DOCKER_CMD="sudo docker"
fi

# ============================================
# 공통 헬퍼 함수 (ops_start/stop/status 통합)
# ============================================
get_env_value() {
    local key="$1"
    local default="${2:-}"
    local env_file="$PROJECT_DIR/.env"
    if [[ -f "$env_file" ]]; then
        local val=$(grep -E "^${key}=" "$env_file" 2>/dev/null | cut -d'=' -f2 | tr -d '"' | tr -d "'" || echo "")
        if [[ -n "$val" ]]; then
            echo "$val"
            return
        fi
    fi
    echo "$default"
}

# 프리플라이트 체크용
log_check() { printf "\n[%s] %s\n" "$(date '+%F %T')" "$*"; }
ok_check()  { echo -e "  ${GREEN}✅ $*${NC}"; }
bad_check() { echo -e "  ${RED}❌ $*${NC}"; PREFLIGHT_FAIL=1; }
warn_check() { echo -e "  ${YELLOW}⚠️  $*${NC}"; }

# ============================================
# 유틸리티 함수
# ============================================
print_header() {
    clear
    echo -e "${CYAN}"
    echo "═══════════════════════════════════════════════════════"
    echo "          Coinet 운영 콘솔 v2.0"
    echo "═══════════════════════════════════════════════════════"
    echo -e "${NC}"
    # 빠른 상태 표시
    fn_quick_status_line
    echo ""
}

print_submenu_header() {
    local title="$1"
    clear
    echo -e "${CYAN}"
    echo "═══════════════════════════════════════════════════════"
    echo "  $title"
    echo "═══════════════════════════════════════════════════════"
    echo -e "${NC}"
}

print_menu_item() {
    local num="$1"
    local title="$2"
    local desc="$3"
    echo -e "  ${BOLD}[$num]${NC} $title"
    echo -e "      ${CYAN}└─ $desc${NC}"
    echo ""
}

print_divider() {
    echo -e "${CYAN}───────────────────────────────────────────────────────${NC}"
}

print_nav() {
    echo ""
    print_divider
    echo -e "  ${BOLD}[9]${NC} 뒤로가기    ${BOLD}[0]${NC} 종료"
    print_divider
}

prompt() {
    echo ""
    echo -ne "${GREEN}선택 >> ${NC}"
}

press_enter() {
    echo ""
    echo -ne "${YELLOW}Enter를 누르면 계속...${NC}"
    read -r
}

confirm_action() {
    local msg="$1"
    echo -e "${YELLOW}⚠️  $msg${NC}"
    echo -ne "${YELLOW}계속하시겠습니까? (y/N) >> ${NC}"
    read -r answer
    [[ "$answer" =~ ^[Yy]$ ]]
}

# ============================================
# 기능 함수
# ============================================

# --- 빠른 상태 (ops_status 통합) ---
fn_quick_status_line() {
    # 컨테이너 실행 여부
    if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
        echo -e "${RED}  ⏹  컨테이너 중지됨${NC}"
        return
    fi

    # mode (DRY/LIVE)
    local DRY_RUN=$(get_env_value "DRY_RUN" "true")
    local MODE="${GREEN}DRY${NC}"
    if [[ "$DRY_RUN" == "false" ]]; then MODE="${RED}LIVE${NC}"; fi

    # short engine
    local SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "false")
    local SHORT="${YELLOW}OFF${NC}"
    if [[ "$SHORT_ENABLED" == "true" ]]; then SHORT="${GREEN}ON${NC}"; fi

    # long engine
    local LONG_ENABLED=$(get_env_value "LONG_TRACK_ENABLED" "false")
    local LONG="${YELLOW}OFF${NC}"
    if [[ "$LONG_ENABLED" == "true" ]]; then LONG="${GREEN}ON${NC}"; fi

    # profile
    local PROFILE=$(get_env_value "SHORT_PROFILE" "standard")

    # position 상태
    local SHORT_POS="${CYAN}--${NC}"
    local LONG_POS="${CYAN}--${NC}"
    if [[ -f "$DATA_DIR/short_position_state.json" ]]; then
        SHORT_POS="${GREEN}OPEN${NC}"
    fi
    if [[ -f "$DATA_DIR/long_position_state.json" ]]; then
        LONG_POS="${GREEN}OPEN${NC}"
    fi

    # 보유 심볼 목록 수집 (멀티포지션 파일 우선, 없으면 단일 파일)
    local -a SYMBOLS=()

    # SHORT: 멀티포지션 파일 우선
    if [[ -f "$DATA_DIR/short_positions.json" ]]; then
        while IFS= read -r sym; do
            [[ -n "$sym" ]] && SYMBOLS+=("S:$sym")
        done < <(cat "$DATA_DIR/short_positions.json" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || true)
    elif [[ -f "$DATA_DIR/short_position_state.json" ]]; then
        local sym=$(cat "$DATA_DIR/short_position_state.json" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
        [[ -n "$sym" ]] && SYMBOLS+=("S:$sym")
    fi

    # LONG: 멀티포지션 파일 우선
    if [[ -f "$DATA_DIR/long_positions.json" ]]; then
        while IFS= read -r sym; do
            [[ -n "$sym" ]] && SYMBOLS+=("L:$sym")
        done < <(cat "$DATA_DIR/long_positions.json" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || true)
    elif [[ -f "$DATA_DIR/long_position_state.json" ]]; then
        local sym=$(cat "$DATA_DIR/long_position_state.json" 2>/dev/null | grep -oP '"symbol":\s*"\K[^"]+' || echo "")
        [[ -n "$sym" ]] && SYMBOLS+=("L:$sym")
    fi

    # uptime
    local UPTIME_STR="0h0m"
    local UPTIME=$($DOCKER_CMD inspect --format='{{.State.StartedAt}}' "$CONTAINER_NAME" 2>/dev/null || echo "")
    if [[ -n "$UPTIME" ]]; then
        local START_TS=$(date -d "$UPTIME" +%s 2>/dev/null || date -j -f "%Y-%m-%dT%H:%M:%S" "${UPTIME%%.*}" +%s 2>/dev/null || echo "0")
        local NOW_TS=$(date +%s)
        if [[ "$START_TS" != "0" ]]; then
            local DIFF=$((NOW_TS - START_TS))
            local HOURS=$((DIFF / 3600))
            local MINS=$(((DIFF % 3600) / 60))
            UPTIME_STR="${HOURS}h${MINS}m"
        fi
    fi

    # 예쁘게 출력
    echo -e "${CYAN}┌─────────────────────────────────────────────────────┐${NC}"
    echo -e "${CYAN}│${NC}  ${BOLD}모드${NC} $MODE  │  ${BOLD}가동시간${NC} $UPTIME_STR"
    echo -e "${CYAN}├─────────────────────────────────────────────────────┤${NC}"
    echo -e "${CYAN}│${NC}  ${BOLD}SHORT${NC} $SHORT  │  ${BOLD}LONG${NC} $LONG  │  ${BOLD}프로파일${NC} $PROFILE"
    echo -e "${CYAN}│${NC}  ${BOLD}SHORT포지션${NC} $SHORT_POS  │  ${BOLD}LONG포지션${NC} $LONG_POS"

    # 보유현황 출력 (한 줄에 3개씩)
    echo -e "${CYAN}├─────────────────────────────────────────────────────┤${NC}"
    echo -e "${CYAN}│${NC}  ${BOLD}보유현황${NC}"
    echo -e "${CYAN}├─────────────────────────────────────────────────────┤${NC}"
    if [[ ${#SYMBOLS[@]} -gt 0 ]]; then
        local idx=1
        local line=""
        local count=0
        for sym in "${SYMBOLS[@]}"; do
            local track="${sym%%:*}"
            local symbol="${sym#*:}"
            local track_color="${GREEN}"
            [[ "$track" == "L" ]] && track_color="${BLUE}"

            if [[ $count -eq 0 ]]; then
                line="${CYAN}│${NC}  ${BOLD}$idx.${NC} ${track_color}[$track]${NC} ${YELLOW}$symbol${NC}"
            else
                line="$line  │  ${BOLD}$idx.${NC} ${track_color}[$track]${NC} ${YELLOW}$symbol${NC}"
            fi
            ((idx++))
            ((count++))
            # 3개마다 줄바꿈
            if [[ $count -eq 3 ]]; then
                echo -e "$line"
                line=""
                count=0
            fi
        done
        # 남은 항목 출력
        [[ -n "$line" ]] && echo -e "$line"
    else
        echo -e "${CYAN}│${NC}  ${YELLOW}(없음)${NC}"
    fi

    echo -e "${CYAN}└─────────────────────────────────────────────────────┘${NC}"
}

fn_quick_status() {
    print_submenu_header "빠른 상태"
    echo ""
    fn_quick_status_line
    echo ""
    press_enter
}

# --- 상태 확인 ---
fn_status_summary() {
    print_submenu_header "전체 요약"
    echo -e "${BOLD}[컨테이너]${NC}"
    docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" | grep -E "NAMES|$CONTAINER_NAME" || echo "컨테이너 없음"

    echo ""
    echo -e "${BOLD}[LONG 포지션]${NC}"
    if [[ -f "$DATA_DIR/long_position_state.json" ]]; then
        cat "$DATA_DIR/long_position_state.json" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f\"  심볼: {d.get('symbol','N/A')}\n  상태: {d.get('status','N/A')}\n  수량: {d.get('quantity',0):.8f}\n  진입가: {d.get('entry_price',0):,.0f}\")" 2>/dev/null || echo "  파싱 오류"
    else
        echo "  포지션 없음"
    fi

    echo ""
    echo -e "${BOLD}[SHORT 포지션]${NC}"
    if [[ -f "$DATA_DIR/short_position_state.json" ]]; then
        cat "$DATA_DIR/short_position_state.json" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f\"  심볼: {d.get('symbol','N/A')}\n  상태: {d.get('status','N/A')}\n  수량: {d.get('quantity',0):.8f}\n  진입가: {d.get('entry_price',0):,.0f}\")" 2>/dev/null || echo "  파싱 오류"
    else
        echo "  포지션 없음"
    fi

    echo ""
    echo -e "${BOLD}[최근 에러 (5건)]${NC}"
    docker logs --tail 200 "$CONTAINER_NAME" 2>&1 | grep -E "ERROR|FATAL" | tail -5 || echo "  에러 없음"

    press_enter
}

fn_container_status() {
    print_submenu_header "컨테이너 상태"
    echo -e "${BOLD}[Docker 상태]${NC}"
    docker ps -a --format "table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.CreatedAt}}" | grep -E "NAMES|$CONTAINER_NAME"

    echo ""
    echo -e "${BOLD}[리소스 사용량]${NC}"
    docker stats "$CONTAINER_NAME" --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}" 2>/dev/null || echo "컨테이너 실행 중이 아님"

    press_enter
}

fn_long_position() {
    print_submenu_header "LONG 포지션 상태"
    if [[ -f "$DATA_DIR/long_position_state.json" ]]; then
        echo -e "${BOLD}[상태 파일 내용]${NC}"
        cat "$DATA_DIR/long_position_state.json" | python3 -m json.tool 2>/dev/null || cat "$DATA_DIR/long_position_state.json"
    else
        echo "LONG 포지션 없음 (파일 없음)"
    fi
    press_enter
}

fn_short_position() {
    print_submenu_header "SHORT 포지션 상태"
    if [[ -f "$DATA_DIR/short_position_state.json" ]]; then
        echo -e "${BOLD}[상태 파일 내용]${NC}"
        cat "$DATA_DIR/short_position_state.json" | python3 -m json.tool 2>/dev/null || cat "$DATA_DIR/short_position_state.json"
    else
        echo "SHORT 포지션 없음 (파일 없음)"
    fi
    press_enter
}

fn_exchange_balance() {
    print_submenu_header "거래소 실제 잔고"
    echo "거래소 API 조회 중..."
    docker exec "$CONTAINER_NAME" python3 -c "
from src.trader import Trader
t = Trader()
# KRW 잔고
krw = t.get_balance('KRW')
print(f'\\n[원화 잔고]')
print(f'  KRW: {krw:,.0f}원')
# 코인 잔고 (상세)
holdings = t.get_holdings_detail()
print(f'\\n[보유 자산]')
if not holdings:
    print('  보유 코인 없음')
else:
    for symbol, info in holdings.items():
        qty = info.get('qty', 0)
        avg_price = info.get('avg_buy_price', 0)
        value = qty * avg_price
        if avg_price > 0:
            print(f'  {symbol}: {qty:.8f} (평단: {avg_price:,.0f}, 가치: {value:,.0f}원)')
        else:
            print(f'  {symbol}: {qty:.8f}')
" 2>/dev/null || echo "조회 실패 (컨테이너 실행 확인)"
    press_enter
}

# --- 로그 분석 ---
fn_log_realtime() {
    print_submenu_header "실시간 로그"
    echo -e "${YELLOW}Ctrl+C를 누르면 종료됩니다${NC}"
    echo ""
    $DOCKER_CMD logs -f "$CONTAINER_NAME" 2>&1
}

fn_log_errors() {
    print_submenu_header "최근 에러/경고"
    echo -e "${BOLD}[ERROR/WARN/FATAL/RECONCILE 문제 - 최근 30건]${NC}"
    # 파일 로그 + docker logs 모두 검색
    {
        cat "$LOGS_DIR/trading.log" 2>/dev/null
        $DOCKER_CMD logs --tail 1000 "$CONTAINER_NAME" 2>&1
    } | grep -E "ERROR|WARN|FATAL|RECONCILE.*CLEARED|SYNC ERROR" | tail -30
    press_enter
}

fn_log_long() {
    print_submenu_header "LONG 트랙 로그"
    echo -e "${BOLD}[LONG 관련 로그 - 최근 30건]${NC}"
    $DOCKER_CMD logs --tail 1000 "$CONTAINER_NAME" 2>&1 | grep -E "\[LONG_" | tail -30
    press_enter
}

fn_log_short() {
    print_submenu_header "SHORT 트랙 로그"
    echo -e "${BOLD}[SHORT 관련 로그 - 최근 30건]${NC}"
    $DOCKER_CMD logs --tail 1000 "$CONTAINER_NAME" 2>&1 | grep -E "\[SHORT_" | tail -30
    press_enter
}

fn_log_trades() {
    print_submenu_header "매매 체결 로그"
    echo -e "${BOLD}[체결 로그 - 최근 30건]${NC}"
    # 파일 로그 (거래 성공) + docker logs (TRADE 태그) 모두 검색
    {
        cat "$LOGS_DIR/trading.log" 2>/dev/null | grep -E "거래 성공|거래 실패"
        $DOCKER_CMD logs --tail 2000 "$CONTAINER_NAME" 2>&1 | grep -E "\[TRADE_SUBMIT\]|\[TRADE_CONFIRM\]|\[LONG_TRADE\]|\[SHORT_TRADE\]"
    } | tail -30
    press_enter
}

fn_log_search() {
    print_submenu_header "키워드 검색"
    echo -ne "검색할 키워드 입력 >> "
    read -r keyword
    if [[ -n "$keyword" ]]; then
        echo ""
        echo -e "${BOLD}['$keyword' 검색 결과 - 최근 50건]${NC}"
        $DOCKER_CMD logs --tail 5000 "$CONTAINER_NAME" 2>&1 | grep -i "$keyword" | tail -50
    fi
    press_enter
}

# --- 히스토리 ---
fn_history_recent() {
    print_submenu_header "최근 매매 10건"
    if [[ -f "$DB_DIR/position_history.json" ]]; then
        cat "$DB_DIR/position_history.json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
records = data.get('records', [])[-10:]
if not records:
    print('매매 내역 없음')
else:
    for r in records:
        action = r.get('action', 'SELL')
        track = r.get('track', '?')
        symbol = r.get('symbol', '?')
        if action == 'BUY':
            time_str = r.get('entry_time', '?')[:16]
            reason = r.get('entry_reason', '')[:20] or 'entry'
            print(f'[{track}] {symbol} | BUY | {reason} | {time_str}')
        else:
            pnl = r.get('pnl_pct', 0)
            pnl_str = f'+{pnl:.2f}%' if pnl >= 0 else f'{pnl:.2f}%'
            time_str = r.get('exit_time', '?')[:16]
            reason = r.get('exit_reason', '?')
            print(f'[{track}] {symbol} | SELL | {reason} | {pnl_str} | {time_str}')
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

fn_history_today() {
    print_submenu_header "오늘 매매 내역"
    local today=$(date +%Y-%m-%d)
    if [[ -f "$DB_DIR/position_history.json" ]]; then
        cat "$DB_DIR/position_history.json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
today = '$today'
# BUY는 entry_time, SELL은 exit_time으로 필터링
records = []
for r in data.get('records', []):
    action = r.get('action', 'SELL')
    if action == 'BUY' and r.get('entry_time', '').startswith(today):
        records.append(r)
    elif action != 'BUY' and r.get('exit_time', '').startswith(today):
        records.append(r)
if not records:
    print('오늘 매매 내역 없음')
else:
    total_pnl = 0
    buy_count = 0
    sell_count = 0
    for r in records:
        action = r.get('action', 'SELL')
        track = r.get('track', '?')
        symbol = r.get('symbol', '?')
        if action == 'BUY':
            buy_count += 1
            reason = r.get('entry_reason', '')[:20] or 'entry'
            print(f'[{track}] {symbol} | BUY | {reason}')
        else:
            sell_count += 1
            pnl = r.get('pnl_pct', 0)
            total_pnl += pnl
            pnl_str = f'+{pnl:.2f}%' if pnl >= 0 else f'{pnl:.2f}%'
            reason = r.get('exit_reason', '?')
            print(f'[{track}] {symbol} | SELL | {reason} | {pnl_str}')
    print(f'\\n총 {len(records)}건 (BUY {buy_count}, SELL {sell_count}), 청산 손익: {total_pnl:+.2f}%')
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

fn_history_profit() {
    print_submenu_header "수익 거래"
    if [[ -f "$DB_DIR/position_history.json" ]]; then
        cat "$DB_DIR/position_history.json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
records = [r for r in data.get('records', []) if r.get('pnl_pct', 0) > 0][-20:]
if not records:
    print('수익 거래 없음')
else:
    for r in records:
        pnl = r.get('pnl_pct', 0)
        print(f\"[{r.get('track','?')}] {r.get('symbol','?')} | +{pnl:.2f}% | {r.get('exit_reason','?')}\")
    print(f'\\n총 {len(records)}건')
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

fn_history_loss() {
    print_submenu_header "손실 거래"
    if [[ -f "$DB_DIR/position_history.json" ]]; then
        cat "$DB_DIR/position_history.json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
records = [r for r in data.get('records', []) if r.get('pnl_pct', 0) < 0][-20:]
if not records:
    print('손실 거래 없음')
else:
    for r in records:
        pnl = r.get('pnl_pct', 0)
        print(f\"[{r.get('track','?')}] {r.get('symbol','?')} | {pnl:.2f}% | {r.get('exit_reason','?')}\")
    print(f'\\n총 {len(records)}건')
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

fn_history_stats() {
    print_submenu_header "청산사유별 통계"
    if [[ -f "$DB_DIR/position_history.json" ]]; then
        cat "$DB_DIR/position_history.json" | python3 -c "
import sys, json
from collections import defaultdict
data = json.load(sys.stdin)
records = data.get('records', [])
if not records:
    print('거래 내역 없음')
else:
    stats = defaultdict(lambda: {'count': 0, 'pnl': 0})
    for r in records:
        reason = r.get('exit_reason', 'unknown')
        stats[reason]['count'] += 1
        stats[reason]['pnl'] += r.get('pnl_pct', 0)

    print(f'총 거래: {len(records)}건\\n')
    print(f'{\"사유\":<20} {\"건수\":>6} {\"평균손익\":>10}')
    print('-' * 40)
    for reason, s in sorted(stats.items(), key=lambda x: -x[1]['count']):
        avg_pnl = s['pnl'] / s['count'] if s['count'] > 0 else 0
        print(f\"{reason:<20} {s['count']:>6}건 {avg_pnl:>+10.2f}%\")
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

# --- 운영 ---
fn_ops_start() {
    print_submenu_header "봇 시작 - 프리플라이트 체크"

    local ENV_FILE="$PROJECT_DIR/.env"
    local STATE_FILE="$DATA_DIR/short_position_state.json"
    PREFLIGHT_FAIL=0

    echo ""
    echo "========================================"
    echo "  프리플라이트 체크"
    echo "========================================"

    # STEP 0: .env 파일 확인
    log_check "STEP 0: .env 파일 확인"
    if [[ ! -f "$ENV_FILE" ]]; then
        bad_check ".env 파일이 없습니다"
        press_enter
        return
    fi
    ok_check ".env 파일 존재"

    # STEP 1: 테스트 플래그 차단
    log_check "STEP 1: 테스트 플래그 차단"
    local TEST_FLAGS=("TEST_NO_GEMINI" "TEST_NO_TELEGRAM" "SHORT_TEST_FORCE_OPEN" "SHORT_TEST_FORCE_EXIT" "SHORT_TEST_SKIP_RECONCILE")
    local flag_found=0
    for flag in "${TEST_FLAGS[@]}"; do
        if grep -qE "^${flag}=" "$ENV_FILE"; then
            bad_check ".env에 ${flag} 설정됨 (LIVE 금지)"
            flag_found=1
        fi
    done
    if [[ $flag_found -eq 0 ]]; then
        ok_check "테스트 플래그 없음"
    fi

    # STEP 2: LIVE 보호 가드
    log_check "STEP 2: LIVE 보호 가드"
    local SHORT_ENABLED=$(get_env_value "SHORT_ENGINE_ENABLED" "false")
    local SHORT_LIVE_ALLOW=$(get_env_value "SHORT_LIVE_ALLOW" "")
    local LONG_ENABLED=$(get_env_value "LONG_TRACK_ENABLED" "false")
    local LONG_LIVE_ALLOW=$(get_env_value "LONG_LIVE_ALLOW" "")
    local DRY_RUN=$(get_env_value "DRY_RUN" "true")

    if [[ "$SHORT_ENABLED" == "true" ]]; then
        ok_check "SHORT_ENGINE_ENABLED=true"
    else
        warn_check "SHORT_ENGINE_ENABLED=$SHORT_ENABLED (SHORT 비활성)"
    fi

    if [[ "$LONG_ENABLED" == "true" ]]; then
        ok_check "LONG_TRACK_ENABLED=true"
    else
        warn_check "LONG_TRACK_ENABLED=$LONG_ENABLED (LONG 비활성)"
    fi

    if [[ "$DRY_RUN" == "false" ]]; then
        warn_check "DRY_RUN=false (실거래 모드)"
        if [[ "$SHORT_ENABLED" == "true" ]] && [[ "$SHORT_LIVE_ALLOW" != "YES" ]]; then
            bad_check "SHORT_LIVE_ALLOW=YES 미설정 (LIVE + SHORT 조합 금지)"
        fi
        if [[ "$LONG_ENABLED" == "true" ]] && [[ "$LONG_LIVE_ALLOW" != "YES" ]]; then
            bad_check "LONG_LIVE_ALLOW=YES 미설정 (LIVE + LONG 조합 금지)"
        fi
    else
        ok_check "DRY_RUN=true (시뮬레이션)"
    fi

    # STEP 3: Upbit API 키 체크
    log_check "STEP 3: Upbit API 키 확인"
    local ACCESS_KEY=$(get_env_value "UPBIT_ACCESS_KEY" "")
    local SECRET_KEY=$(get_env_value "UPBIT_SECRET_KEY" "")

    if [[ -z "$ACCESS_KEY" ]] || [[ "$ACCESS_KEY" == "your_access_key_here" ]]; then
        if [[ "$DRY_RUN" == "false" ]]; then
            bad_check "UPBIT_ACCESS_KEY 미설정 (LIVE 금지)"
        else
            warn_check "UPBIT_ACCESS_KEY 미설정 (DRY_RUN이면 무관)"
        fi
    else
        ok_check "UPBIT_ACCESS_KEY 설정됨"
    fi

    if [[ -z "$SECRET_KEY" ]] || [[ "$SECRET_KEY" == "your_secret_key_here" ]]; then
        if [[ "$DRY_RUN" == "false" ]]; then
            bad_check "UPBIT_SECRET_KEY 미설정 (LIVE 금지)"
        else
            warn_check "UPBIT_SECRET_KEY 미설정 (DRY_RUN이면 무관)"
        fi
    else
        ok_check "UPBIT_SECRET_KEY 설정됨"
    fi

    # STEP 4: 상태 충돌 체크 (유령 포지션)
    log_check "STEP 4: 상태 충돌 체크"
    if [[ -f "$STATE_FILE" ]]; then
        warn_check "short_position_state.json 존재"
        echo "    파일 내용:"
        cat "$STATE_FILE" | head -5
        echo ""

        # 실제 잔고 확인 (컨테이너가 실행 중일 때만)
        if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
            local HOLDINGS=$($DOCKER_CMD exec "$CONTAINER_NAME" python -c "from src.trader import Trader; print(Trader().get_holdings())" 2>/dev/null || echo "{}")
            if [[ "$HOLDINGS" == "{}" ]]; then
                warn_check "실제 잔고=0, state 파일 존재 → 유령 포지션 가능성"
                if confirm_action "state 파일을 삭제하시겠습니까?"; then
                    rm -f "$STATE_FILE"
                    ok_check "state 파일 삭제됨"
                else
                    bad_check "유령 포지션 상태로 시작 불가"
                fi
            else
                ok_check "실제 잔고 존재 - 포지션 유효"
            fi
        else
            warn_check "컨테이너 미실행 - 잔고 확인 불가"
        fi
    else
        ok_check "short_position_state.json 없음 (정상)"
    fi

    # STEP 5: 최종 판정
    log_check "STEP 5: 최종 판정"
    if [[ $PREFLIGHT_FAIL -ne 0 ]]; then
        echo ""
        echo -e "${RED}[BLOCKED] 프리플라이트 체크 실패${NC}"
        echo ""
        echo "해결 방법:"
        echo "  1. .env에서 TEST 플래그 제거"
        echo "  2. SHORT_LIVE_ALLOW=YES / LONG_LIVE_ALLOW=YES 추가 (LIVE 시)"
        echo "  3. Upbit API 키 설정 (LIVE 시)"
        echo "  4. 유령 포지션 정리"
        press_enter
        return
    fi

    ok_check "ALL CHECKS PASSED"
    echo ""

    # 확인 프롬프트
    echo "========================================"
    if [[ "$DRY_RUN" == "false" ]]; then
        echo -e "${RED}⚠️  LIVE 모드로 컨테이너를 시작합니다.${NC}"
        echo -e "${RED}   실제 거래가 발생합니다!${NC}"
    else
        echo "DRY_RUN 모드로 컨테이너를 시작합니다."
    fi
    echo "========================================"
    echo ""

    if ! confirm_action "계속하시겠습니까?"; then
        echo "취소되었습니다."
        press_enter
        return
    fi

    # 기동 (run.sh 의존 없이 직접 실행)
    log_check "컨테이너 시작..."

    # 기존 컨테이너 제거
    $DOCKER_CMD rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true

    # 환경변수 로드
    local INTERVAL_SEC=$(get_env_value "INTERVAL_SEC" "1800")
    local SYMBOL=$(get_env_value "TRADING_SYMBOL" "KRW-BTC")

    # DRY_RUN 값 설정
    local dry_run_val="true"
    local py_flag="--dry-run"
    if [[ "$DRY_RUN" == "false" ]]; then
        dry_run_val="false"
        py_flag="--live"
    fi

    # 임시 env 파일 생성 (DRY_RUN 제거하여 중복 방지)
    local tmp_env="/tmp/coinet.env.$$"
    grep -v '^DRY_RUN=' "$ENV_FILE" > "$tmp_env" || true

    # UID/GID 가져오기
    local uid=$(id -u)
    local gid=$(id -g)

    # archive 디렉토리 구조 보장
    mkdir -p "$STATE_DIR" "$DB_DIR" "$LOGS_DIR" "$REPORTS_DIR" 2>/dev/null || true

    local mode_str="DRY"
    [[ "$dry_run_val" == "false" ]] && mode_str="LIVE"
    echo "[INFO] Starting ${mode_str} container..."
    echo "       CONTAINER=$CONTAINER_NAME  SYMBOL=$SYMBOL  INTERVAL_SEC=$INTERVAL_SEC"
    echo "       ARCHIVE=$ARCHIVE_DIR"

    # Docker run (archive 볼륨 마운트 + 로그 파일 저장)
    $DOCKER_CMD run -d --name "$CONTAINER_NAME" --restart unless-stopped \
        --user "${uid}:${gid}" \
        --env-file "$tmp_env" \
        -e "TZ=Asia/Seoul" \
        -e "INTERVAL_SEC=$INTERVAL_SEC" \
        -e "DRY_RUN=$dry_run_val" \
        -e "OPS_LAUNCHED=1" \
        -e "ARCHIVE_DIR=/app/archive" \
        -v "$ARCHIVE_DIR":/app/archive \
        -v "$PROJECT_DIR":/app:ro \
        --network host \
        coinet:latest \
        bash -lc 'python src/telegram_command_bot.py >> /app/archive/logs/telegram_bot.log 2>&1 & LOG_FILE="/app/archive/logs/coinet_$(date +%Y%m%d).log"; echo "=== Container started at $(date) ===" >> "$LOG_FILE"; while true; do ALLOW_LONG_LIVE_EXEC=yes python main.py '"${py_flag}"' --symbol '"'$SYMBOL'"' 2>&1 | tee -a "$LOG_FILE"; sleep ${INTERVAL_SEC}; done'

    # 임시 파일 정리
    rm -f "$tmp_env" 2>/dev/null || true

    # 시작 확인
    sleep 3
    if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
        echo ""
        echo -e "${GREEN}[OPS_START] 컨테이너 시작 완료${NC}"
        fn_quick_status_line
    else
        echo -e "${YELLOW}[OPS_START][WARN] 컨테이너가 시작되지 않았습니다${NC}"
    fi

    press_enter
}

fn_ops_stop() {
    fn_ops_stop_internal "graceful"
}

fn_ops_force_stop() {
    fn_ops_stop_internal "force"
}

fn_ops_stop_internal() {
    local STOP_MODE="${1:-graceful}"
    local STATE_FILE="$DATA_DIR/short_position_state.json"

    if [[ "$STOP_MODE" == "force" ]]; then
        print_submenu_header "봇 강제 중지"
    else
        print_submenu_header "봇 중지"
    fi

    # 컨테이너 실행 여부 확인
    if ! $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
        echo -e "${YELLOW}[OPS_STOP] container=STOPPED (이미 중지됨)${NC}"
        press_enter
        return
    fi

    # 현재 상태 출력
    echo ""
    fn_quick_status_line
    echo ""

    # 포지션 경고
    if [[ -f "$STATE_FILE" ]]; then
        echo "=========================================="
        echo -e "${RED}⚠️  경고: 포지션 보유 중 종료합니다!${NC}"
        echo "=========================================="
        cat "$STATE_FILE" | head -10
        echo ""
        echo "종료 후 포지션 상태 파일은 유지됩니다."
        echo "재시작 시 reconcile로 정합성 체크됩니다."
        echo ""
    fi

    # 최근 CYCLE_SUMMARY 출력
    echo "[OPS_STOP] 최근 사이클 요약:"
    $DOCKER_CMD logs --tail 100 "$CONTAINER_NAME" 2>&1 | grep '\[CYCLE_SUMMARY\]' | tail -3 || echo "  (CYCLE_SUMMARY 없음)"
    echo ""

    # 최근 중요 로그
    echo "[OPS_STOP] 최근 중요 로그:"
    $DOCKER_CMD logs --tail 50 "$CONTAINER_NAME" 2>&1 | grep -E '\[SHORT_EXIT\]|\[SHORT_TRADE\]|\[LONG_EXIT\]|\[LONG_TRADE\]|\[ERROR\]|\[FATAL\]' | tail -5 || echo "  (관련 로그 없음)"
    echo ""

    # 확인
    if [[ "$STOP_MODE" == "force" ]]; then
        if ! confirm_action "봇을 강제 종료합니다 (SIGKILL)"; then
            echo "취소되었습니다."
            press_enter
            return
        fi
    else
        if ! confirm_action "봇을 중지합니다"; then
            echo "취소되었습니다."
            press_enter
            return
        fi
    fi

    # 종료 시그널 전송
    echo "[$(date '+%F %T')] docker stop $CONTAINER_NAME (SIGTERM, timeout=10s)..."
    $DOCKER_CMD stop "$CONTAINER_NAME" --time 10 >/dev/null 2>&1 || true

    sleep 2

    # 종료 확인
    if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
        echo -e "${YELLOW}[OPS_STOP][WARN] SIGTERM 후에도 컨테이너 실행 중${NC}"

        if [[ "$STOP_MODE" == "force" ]]; then
            echo "[$(date '+%F %T')] docker kill $CONTAINER_NAME (SIGKILL)..."
            $DOCKER_CMD kill "$CONTAINER_NAME" >/dev/null 2>&1 || true
            sleep 2

            if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
                echo -e "${RED}[OPS_STOP][WARN] SIGKILL 후에도 컨테이너 실행 중${NC}"
            else
                echo -e "${GREEN}[OPS_STOP] 강제 종료 완료${NC}"
            fi
        else
            echo "강제 종료가 필요하면 '강제 중지' 메뉴를 사용하세요."
        fi
    else
        echo -e "${GREEN}[OPS_STOP] 정상 종료 완료${NC}"
    fi

    press_enter
}

fn_ops_restart() {
    print_submenu_header "봇 재시작"
    echo -e "${YELLOW}⚠️  주의: .env 변경 시 '중지 후 시작'을 사용하세요.${NC}"
    echo -e "${YELLOW}   재시작은 기존 환경변수를 그대로 유지합니다.${NC}"
    echo ""
    if confirm_action "봇을 재시작합니다"; then
        echo "재시작 중..."
        $DOCKER_CMD restart "$CONTAINER_NAME"
        sleep 3
        if $DOCKER_CMD ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
            echo -e "${GREEN}재시작 완료${NC}"
            fn_quick_status_line
        else
            echo -e "${RED}재시작 실패 - 컨테이너 상태를 확인하세요${NC}"
        fi
    fi
    press_enter
}

fn_ops_rebuild() {
    print_submenu_header "이미지 리빌드"
    if confirm_action "Docker 이미지를 리빌드합니다 (캐시 미사용, 시간 소요)"; then
        echo "빌드 중... (--no-cache --network=host)"
        cd "$PROJECT_DIR" && $DOCKER_CMD build --no-cache --network=host -t coinet .
        echo ""
        echo "리빌드 완료. 컨테이너 재시작이 필요합니다."
    fi
    press_enter
}

# --- 장애 대응 ---
fn_trouble_check() {
    print_submenu_header "정합성 체크"
    echo -e "${BOLD}[상태 파일 vs 거래소 잔고 비교]${NC}"
    echo ""

    # LONG 체크
    echo -e "${CYAN}[LONG]${NC}"
    if [[ -f "$DATA_DIR/long_position_state.json" ]]; then
        local long_symbol=$(cat "$DATA_DIR/long_position_state.json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('symbol',''))" 2>/dev/null)
        local long_qty=$(cat "$DATA_DIR/long_position_state.json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('quantity',0))" 2>/dev/null)
        echo "  State: $long_symbol, qty=$long_qty"
    else
        echo "  State: 없음"
    fi

    # SHORT 체크
    echo -e "${CYAN}[SHORT]${NC}"
    if [[ -f "$DATA_DIR/short_position_state.json" ]]; then
        local short_symbol=$(cat "$DATA_DIR/short_position_state.json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('symbol',''))" 2>/dev/null)
        local short_qty=$(cat "$DATA_DIR/short_position_state.json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('quantity',0))" 2>/dev/null)
        echo "  State: $short_symbol, qty=$short_qty"
    else
        echo "  State: 없음"
    fi

    echo ""
    echo -e "${CYAN}[거래소 잔고]${NC}"
    docker exec "$CONTAINER_NAME" python3 -c "
from src.trader import Trader
t = Trader()
holdings = t.get_holdings()
if not holdings:
    print('  보유 코인 없음')
else:
    for symbol, qty in holdings.items():
        print(f'  {symbol}: {qty:.8f}')
" 2>/dev/null || echo "  조회 실패"

    press_enter
}

fn_trouble_closing() {
    print_submenu_header "CLOSING 상태 복구"
    echo "CLOSING 상태인 포지션이 있으면 컨테이너 재시작으로 자동 복구됩니다."
    echo ""

    # 상태 확인
    local long_status=$(cat "$DATA_DIR/long_position_state.json" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null)
    local short_status=$(cat "$DATA_DIR/short_position_state.json" 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null)

    echo "LONG 상태: ${long_status:-없음}"
    echo "SHORT 상태: ${short_status:-없음}"
    echo ""

    if [[ "$long_status" == "CLOSING" ]] || [[ "$short_status" == "CLOSING" ]]; then
        if confirm_action "CLOSING 상태가 감지되었습니다. 컨테이너를 재시작할까요?"; then
            $DOCKER_CMD restart "$CONTAINER_NAME"
            echo "재시작 완료"
        fi
    else
        echo "CLOSING 상태인 포지션이 없습니다."
    fi

    press_enter
}

fn_trouble_clear_short() {
    print_submenu_header "SHORT 상태 초기화"
    echo -e "${RED}⚠️  주의: 거래소에 실제 잔고가 없는 경우에만 실행하세요!${NC}"
    echo ""

    if [[ -f "$DATA_DIR/short_position_state.json" ]]; then
        echo "[현재 SHORT 상태]"
        cat "$DATA_DIR/short_position_state.json" | python3 -m json.tool 2>/dev/null
        echo ""

        if confirm_action "SHORT 상태 파일을 삭제합니다"; then
            rm "$DATA_DIR/short_position_state.json"
            echo "삭제 완료. 컨테이너 재시작 권장."
        fi
    else
        echo "SHORT 상태 파일이 없습니다."
    fi

    press_enter
}

fn_trouble_clear_long() {
    print_submenu_header "LONG 상태 초기화"
    echo -e "${RED}⚠️  주의: 거래소에 실제 잔고가 없는 경우에만 실행하세요!${NC}"
    echo ""

    if [[ -f "$DATA_DIR/long_position_state.json" ]]; then
        echo "[현재 LONG 상태]"
        cat "$DATA_DIR/long_position_state.json" | python3 -m json.tool 2>/dev/null
        echo ""

        if confirm_action "LONG 상태 파일을 삭제합니다"; then
            rm "$DATA_DIR/long_position_state.json"
            echo "삭제 완료. 컨테이너 재시작 권장."
        fi
    else
        echo "LONG 상태 파일이 없습니다."
    fi

    press_enter
}

fn_trouble_clear_all() {
    print_submenu_header "전체 상태 초기화"
    echo -e "${RED}⚠️⚠️⚠️  경고: 모든 포지션 상태를 삭제합니다!${NC}"
    echo -e "${RED}거래소에 실제 잔고가 없는 경우에만 실행하세요!${NC}"
    echo ""

    if confirm_action "정말로 전체 상태를 초기화하시겠습니까?"; then
        echo -ne "확인을 위해 'DELETE'를 입력하세요 >> "
        read -r confirm_text
        if [[ "$confirm_text" == "DELETE" ]]; then
            rm -f "$DATA_DIR/short_position_state.json"
            rm -f "$DATA_DIR/long_position_state.json"
            echo "전체 상태 파일 삭제 완료"
            $DOCKER_CMD restart "$CONTAINER_NAME"
            echo "컨테이너 재시작 완료"
        else
            echo "취소됨"
        fi
    fi

    press_enter
}

# --- 설정 ---

# 대화형 설정 편집 함수
# 사용법: fn_interactive_config "제목" "grep패턴" "설명"
fn_interactive_config() {
    local title="$1"
    local pattern="$2"
    local desc="$3"
    local env_file="$PROJECT_DIR/.env"

    if [[ ! -f "$env_file" ]]; then
        echo -e "${RED}.env 파일이 없습니다: $env_file${NC}"
        press_enter
        return
    fi

    while true; do
        print_submenu_header "$title"
        echo -e "${CYAN}$desc${NC}"
        echo ""

        # 설정 목록 읽기 (주석 제외, 패턴 매칭)
        local -a keys=()
        local -a values=()
        local idx=1

        while IFS='=' read -r key value; do
            # 빈 줄, 주석 제외
            [[ -z "$key" ]] && continue
            [[ "$key" =~ ^[[:space:]]*# ]] && continue

            # 키 정리
            key=$(echo "$key" | xargs)
            value=$(echo "$value" | xargs)

            keys+=("$key")
            values+=("$value")

            # 민감정보 마스킹 표시
            local display_value="$value"
            if echo "$key" | grep -qiE "KEY|TOKEN|SECRET|PASSWORD"; then
                display_value="********"
            fi

            printf "  ${BOLD}[%2d]${NC} %-35s = %s\n" "$idx" "$key" "$display_value"
            ((idx++))
        done < <(grep -E "$pattern" "$env_file" 2>/dev/null | grep -v "^[[:space:]]*#")

        if [[ ${#keys[@]} -eq 0 ]]; then
            echo -e "  ${YELLOW}해당하는 설정이 없습니다${NC}"
            press_enter
            return
        fi

        echo ""
        print_divider
        echo -e "  ${BOLD}[a]${NC} 새 설정 추가    ${BOLD}[9]${NC} 뒤로가기    ${BOLD}[0]${NC} 종료"
        print_divider
        echo ""
        echo -ne "${GREEN}변경할 항목 번호 >> ${NC}"
        read -r choice

        case $choice in
            9) return ;;
            0) exit 0 ;;
            a|A)
                echo ""
                echo -ne "새 설정 키 입력 (예: SHORT_NEW_OPTION) >> "
                read -r new_key
                if [[ -n "$new_key" ]]; then
                    echo -ne "값 입력 >> "
                    read -r new_value
                    if [[ -n "$new_value" ]]; then
                        echo "${new_key}=${new_value}" >> "$env_file"
                        echo ""
                        echo -e "${GREEN}✅ 추가됨: ${new_key}=${new_value}${NC}"
                        echo -e "${YELLOW}⚠️  컨테이너 재시작 필요: docker restart $CONTAINER_NAME${NC}"
                        press_enter
                    fi
                fi
                ;;
            *)
                if [[ "$choice" =~ ^[0-9]+$ ]] && [[ "$choice" -ge 1 ]] && [[ "$choice" -le ${#keys[@]} ]]; then
                    local selected_key="${keys[$((choice-1))]}"
                    local selected_value="${values[$((choice-1))]}"

                    echo ""
                    echo -e "${BOLD}선택: $selected_key${NC}"
                    echo -e "현재값: $selected_value"
                    echo ""
                    echo -ne "새 값 입력 (취소: Enter) >> "
                    read -r new_value

                    if [[ -n "$new_value" ]]; then
                        # sed로 .env 파일 업데이트
                        # macOS와 Linux 호환
                        if [[ "$(uname)" == "Darwin" ]]; then
                            sed -i '' "s|^${selected_key}=.*|${selected_key}=${new_value}|" "$env_file"
                        else
                            sed -i "s|^${selected_key}=.*|${selected_key}=${new_value}|" "$env_file"
                        fi

                        echo ""
                        echo -e "${GREEN}✅ 변경됨: ${selected_key}=${new_value}${NC}"
                        echo -e "${YELLOW}⚠️  컨테이너 재시작 필요: docker restart $CONTAINER_NAME${NC}"
                        press_enter
                    fi
                fi
                ;;
        esac
    done
}

fn_config_env() {
    fn_interactive_config \
        "전체 환경변수" \
        "LONG|SHORT|DRY_RUN|UPBIT|TELEGRAM|GEMINI|GROQ|TRADE|ENGINE" \
        "주요 환경변수를 확인하고 편집합니다"
}

fn_config_long() {
    fn_interactive_config \
        "LONG 설정" \
        "^LONG" \
        "LONG 트랙 관련 설정을 확인하고 편집합니다"
}

fn_config_short() {
    fn_interactive_config \
        "SHORT 설정" \
        "^SHORT" \
        "SHORT 트랙 관련 설정을 확인하고 편집합니다"
}

fn_config_general() {
    fn_interactive_config \
        "일반 설정" \
        "^DRY_RUN|^UPBIT|^TELEGRAM|^GEMINI|^GROQ" \
        "API 키, 모드 등 일반 설정을 확인하고 편집합니다"
}

fn_config_edit() {
    print_submenu_header ".env 파일 직접 편집"
    local env_file="$PROJECT_DIR/.env"
    if [[ -f "$env_file" ]]; then
        if command -v nano &>/dev/null; then
            nano "$env_file"
        elif command -v vi &>/dev/null; then
            vi "$env_file"
        else
            echo ".env 파일 위치: $env_file"
            echo "편집기를 찾을 수 없습니다. 수동으로 편집하세요."
            press_enter
        fi
    else
        echo ".env 파일이 없습니다: $env_file"
        press_enter
    fi
}

# ============================================
# 메뉴 함수
# ============================================

menu_status() {
    while true; do
        print_submenu_header "상태 확인"
        print_menu_item "1" "빠른 상태" "1줄 상태 요약 (mode/short/long/symbol/pos/uptime)"
        print_menu_item "2" "전체 요약" "컨테이너 + 포지션 + 최근 에러를 한눈에"
        print_menu_item "3" "컨테이너 상태" "Docker 컨테이너 실행 상태 및 리소스"
        print_menu_item "4" "LONG 포지션" "LONG 트랙 포지션 상세 정보"
        print_menu_item "5" "SHORT 포지션" "SHORT 트랙 포지션 상세 정보"
        print_menu_item "6" "거래소 잔고" "업비트 실제 보유 자산 조회"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_quick_status ;;
            2) fn_status_summary ;;
            3) fn_container_status ;;
            4) fn_long_position ;;
            5) fn_short_position ;;
            6) fn_exchange_balance ;;
            9) return ;;
            0) exit 0 ;;
            *) ;;
        esac
    done
}

menu_logs() {
    while true; do
        print_submenu_header "로그 분석"
        print_menu_item "1" "실시간 로그" "로그 스트림 실시간 확인 (Ctrl+C 종료)"
        print_menu_item "2" "에러/경고" "ERROR, WARN, FATAL 로그만 필터링"
        print_menu_item "3" "LONG 로그" "LONG 트랙 관련 로그만 필터링"
        print_menu_item "4" "SHORT 로그" "SHORT 트랙 관련 로그만 필터링"
        print_menu_item "5" "매매 체결" "BUY, SELL, 체결 관련 로그"
        print_menu_item "6" "키워드 검색" "원하는 키워드로 로그 검색"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_log_realtime ;;
            2) fn_log_errors ;;
            3) fn_log_long ;;
            4) fn_log_short ;;
            5) fn_log_trades ;;
            6) fn_log_search ;;
            9) return ;;
            0) exit 0 ;;
            *) ;;
        esac
    done
}

menu_history() {
    while true; do
        print_submenu_header "거래 히스토리"
        print_menu_item "1" "최근 10건" "가장 최근 청산된 거래 10건"
        print_menu_item "2" "오늘 거래" "오늘 날짜 거래 내역만"
        print_menu_item "3" "수익 거래" "손익이 플러스인 거래만"
        print_menu_item "4" "손실 거래" "손익이 마이너스인 거래만"
        print_menu_item "5" "청산사유 통계" "청산 사유별 건수 및 평균 손익"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_history_recent ;;
            2) fn_history_today ;;
            3) fn_history_profit ;;
            4) fn_history_loss ;;
            5) fn_history_stats ;;
            9) return ;;
            0) exit 0 ;;
            *) ;;
        esac
    done
}

menu_ops() {
    while true; do
        print_submenu_header "운영 (ops)"
        print_menu_item "1" "시작" "프리플라이트 체크 후 봇 시작"
        print_menu_item "2" "중지" "안전하게 봇 중지 (SIGTERM)"
        print_menu_item "3" "강제 중지" "즉시 봇 종료 (SIGKILL)"
        print_menu_item "4" "재시작" "봇 컨테이너 재시작"
        print_menu_item "5" "이미지 리빌드" "Docker 이미지 새로 빌드"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_ops_start ;;
            2) fn_ops_stop ;;
            3) fn_ops_force_stop ;;
            4) fn_ops_restart ;;
            5) fn_ops_rebuild ;;
            9) return ;;
            0) exit 0 ;;
            *) ;;
        esac
    done
}

menu_trouble() {
    while true; do
        print_submenu_header "장애 대응"
        print_menu_item "1" "정합성 체크" "상태 파일 vs 거래소 잔고 비교"
        print_menu_item "2" "CLOSING 복구" "CLOSING 상태 포지션 복구"
        print_menu_item "3" "SHORT 초기화" "SHORT 상태 파일 삭제 (주의)"
        print_menu_item "4" "LONG 초기화" "LONG 상태 파일 삭제 (주의)"
        print_menu_item "5" "전체 초기화" "모든 상태 파일 삭제 (매우 주의!)"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_trouble_check ;;
            2) fn_trouble_closing ;;
            3) fn_trouble_clear_short ;;
            4) fn_trouble_clear_long ;;
            5) fn_trouble_clear_all ;;
            9) return ;;
            0) exit 0 ;;
            *) ;;
        esac
    done
}

menu_config() {
    while true; do
        print_submenu_header "설정"
        print_menu_item "1" "전체 설정" "주요 환경변수 확인 및 편집"
        print_menu_item "2" "LONG 설정" "LONG 트랙 관련 설정 편집"
        print_menu_item "3" "SHORT 설정" "SHORT 트랙 관련 설정 편집"
        print_menu_item "4" "일반 설정" "API 키, 모드 등 일반 설정 편집"
        print_menu_item "5" ".env 직접 편집" "편집기로 .env 파일 열기"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_config_env ;;
            2) fn_config_long ;;
            3) fn_config_short ;;
            4) fn_config_general ;;
            5) fn_config_edit ;;
            9) return ;;
            0) exit 0 ;;
            *) ;;
        esac
    done
}

# ============================================
# 메인 메뉴
# ============================================

main_menu() {
    while true; do
        print_header
        print_menu_item "1" "상태 확인" "컨테이너, 포지션, 잔고 상태 조회"
        print_menu_item "2" "로그 분석" "실시간 로그, 에러 확인, 키워드 검색"
        print_menu_item "3" "히스토리" "거래 내역 조회 및 통계"
        print_menu_item "4" "운영 (ops)" "시작, 중지, 재시작, 리빌드"
        print_menu_item "5" "장애 대응" "정합성 체크, 상태 초기화"
        print_menu_item "6" "설정" "환경변수 확인 및 편집"
        echo ""
        print_divider
        echo -e "  ${BOLD}[0]${NC} 종료"
        print_divider
        prompt
        read -r choice

        case $choice in
            1) menu_status ;;
            2) menu_logs ;;
            3) menu_history ;;
            4) menu_ops ;;
            5) menu_trouble ;;
            6) menu_config ;;
            0)
                echo ""
                echo -e "${GREEN}Coinet 운영 콘솔을 종료합니다.${NC}"
                exit 0
                ;;
            *) ;;
        esac
    done
}

# ============================================
# 실행
# ============================================
main_menu
