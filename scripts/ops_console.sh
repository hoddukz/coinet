#!/bin/bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/ops_console.sh
#
# Coinet 운영 콘솔 - 대화형 메뉴 기반 운영 도구
# 사용법: ./scripts/ops_console.sh

set -uo pipefail

# ============================================
# 설정
# ============================================
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
DATA_DIR="$PROJECT_DIR/data"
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
# 유틸리티 함수
# ============================================
print_header() {
    clear
    echo -e "${CYAN}"
    echo "═══════════════════════════════════════════════════════"
    echo "          Coinet 운영 콘솔 v1.0"
    echo "═══════════════════════════════════════════════════════"
    echo -e "${NC}"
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
    docker logs -f "$CONTAINER_NAME" 2>&1
}

fn_log_errors() {
    print_submenu_header "최근 에러/경고"
    echo -e "${BOLD}[ERROR/WARN/FATAL - 최근 30건]${NC}"
    docker logs --tail 1000 "$CONTAINER_NAME" 2>&1 | grep -E "ERROR|WARN|FATAL" | tail -30
    press_enter
}

fn_log_long() {
    print_submenu_header "LONG 트랙 로그"
    echo -e "${BOLD}[LONG 관련 로그 - 최근 30건]${NC}"
    docker logs --tail 1000 "$CONTAINER_NAME" 2>&1 | grep -E "\[LONG" | tail -30
    press_enter
}

fn_log_short() {
    print_submenu_header "SHORT 트랙 로그"
    echo -e "${BOLD}[SHORT 관련 로그 - 최근 30건]${NC}"
    docker logs --tail 1000 "$CONTAINER_NAME" 2>&1 | grep -E "\[SHORT" | tail -30
    press_enter
}

fn_log_trades() {
    print_submenu_header "매매 체결 로그"
    echo -e "${BOLD}[BUY/SELL/EXECUTED - 최근 30건]${NC}"
    docker logs --tail 2000 "$CONTAINER_NAME" 2>&1 | grep -iE "BUY|SELL|EXECUTED|체결" | tail -30
    press_enter
}

fn_log_search() {
    print_submenu_header "키워드 검색"
    echo -ne "검색할 키워드 입력 >> "
    read -r keyword
    if [[ -n "$keyword" ]]; then
        echo ""
        echo -e "${BOLD}['$keyword' 검색 결과 - 최근 50건]${NC}"
        docker logs --tail 5000 "$CONTAINER_NAME" 2>&1 | grep -i "$keyword" | tail -50
    fi
    press_enter
}

# --- 히스토리 ---
fn_history_recent() {
    print_submenu_header "최근 거래 10건"
    if [[ -f "$DATA_DIR/position_history.json" ]]; then
        cat "$DATA_DIR/position_history.json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
records = data.get('records', [])[-10:]
if not records:
    print('거래 내역 없음')
else:
    for r in records:
        pnl = r.get('pnl_pct', 0)
        pnl_str = f'+{pnl:.2f}%' if pnl >= 0 else f'{pnl:.2f}%'
        print(f\"[{r.get('track','?')}] {r.get('symbol','?')} | {r.get('exit_reason','?')} | {pnl_str} | {r.get('exit_time','?')[:16]}\")
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

fn_history_today() {
    print_submenu_header "오늘 거래 내역"
    local today=$(date +%Y-%m-%d)
    if [[ -f "$DATA_DIR/position_history.json" ]]; then
        cat "$DATA_DIR/position_history.json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
today = '$today'
records = [r for r in data.get('records', []) if r.get('exit_time', '').startswith(today)]
if not records:
    print('오늘 거래 내역 없음')
else:
    total_pnl = 0
    for r in records:
        pnl = r.get('pnl_pct', 0)
        total_pnl += pnl
        pnl_str = f'+{pnl:.2f}%' if pnl >= 0 else f'{pnl:.2f}%'
        print(f\"[{r.get('track','?')}] {r.get('symbol','?')} | {r.get('exit_reason','?')} | {pnl_str}\")
    print(f'\\n총 {len(records)}건, 합계 손익: {total_pnl:+.2f}%')
" 2>/dev/null || echo "파싱 오류"
    else
        echo "히스토리 파일 없음"
    fi
    press_enter
}

fn_history_profit() {
    print_submenu_header "수익 거래"
    if [[ -f "$DATA_DIR/position_history.json" ]]; then
        cat "$DATA_DIR/position_history.json" | python3 -c "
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
    if [[ -f "$DATA_DIR/position_history.json" ]]; then
        cat "$DATA_DIR/position_history.json" | python3 -c "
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
    if [[ -f "$DATA_DIR/position_history.json" ]]; then
        cat "$DATA_DIR/position_history.json" | python3 -c "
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
    print_submenu_header "봇 시작"
    if [[ -f "$SCRIPT_DIR/ops_start.sh" ]]; then
        "$SCRIPT_DIR/ops_start.sh"
    else
        echo "ops_start.sh 파일을 찾을 수 없습니다"
    fi
    press_enter
}

fn_ops_stop() {
    print_submenu_header "봇 중지"
    if confirm_action "봇을 중지합니다"; then
        if [[ -f "$SCRIPT_DIR/ops_stop.sh" ]]; then
            "$SCRIPT_DIR/ops_stop.sh"
        else
            docker stop "$CONTAINER_NAME"
        fi
    fi
    press_enter
}

fn_ops_force_stop() {
    print_submenu_header "봇 강제 중지"
    if confirm_action "봇을 강제 중지합니다 (SIGKILL)"; then
        if [[ -f "$SCRIPT_DIR/ops_stop.sh" ]]; then
            "$SCRIPT_DIR/ops_stop.sh" --force
        else
            docker kill "$CONTAINER_NAME"
        fi
    fi
    press_enter
}

fn_ops_restart() {
    print_submenu_header "봇 재시작"
    if confirm_action "봇을 재시작합니다"; then
        echo "재시작 중..."
        docker restart "$CONTAINER_NAME"
        echo "완료"
    fi
    press_enter
}

fn_ops_rebuild() {
    print_submenu_header "이미지 리빌드"
    if confirm_action "Docker 이미지를 리빌드합니다 (시간 소요)"; then
        echo "빌드 중..."
        cd "$PROJECT_DIR" && docker build --network=host -t coinet .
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
            docker restart "$CONTAINER_NAME"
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
            docker restart "$CONTAINER_NAME"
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
        "LONG|SHORT|DRY_RUN|UPBIT|TELEGRAM|GEMINI|TRADE|ENGINE" \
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
        "^DRY_RUN|^UPBIT|^TELEGRAM|^GEMINI" \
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
        print_menu_item "1" "전체 요약" "컨테이너 + 포지션 + 최근 에러를 한눈에"
        print_menu_item "2" "컨테이너 상태" "Docker 컨테이너 실행 상태 및 리소스"
        print_menu_item "3" "LONG 포지션" "LONG 트랙 포지션 상세 정보"
        print_menu_item "4" "SHORT 포지션" "SHORT 트랙 포지션 상세 정보"
        print_menu_item "5" "거래소 잔고" "업비트 실제 보유 자산 조회"
        print_nav
        prompt
        read -r choice

        case $choice in
            1) fn_status_summary ;;
            2) fn_container_status ;;
            3) fn_long_position ;;
            4) fn_short_position ;;
            5) fn_exchange_balance ;;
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
