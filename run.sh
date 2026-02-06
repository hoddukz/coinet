#!/usr/bin/env bash
# run.sh - coinet 운영 스크립트 (DRY/LIVE)
# 사용:
#   ./run.sh dry
#   ./run.sh live
#   ./run.sh stop
#   ./run.sh logs [N]
#   ./run.sh whyhold [TAIL_LINES]
#   ./run.sh report [--save-only|--no-save|--quiet|...]
#
# Env override:
#   SYMBOL=KRW-BTC INTERVAL_SEC=1800 ./run.sh live

set -euo pipefail

# ============================================
# P1-589: 개발 전용 격리 가드
# ============================================
# run.sh는 ops_start.sh를 통해서만 실행 가능
# 직접 실행 시 차단됨
if [ "${OPS_CONTEXT:-}" != "DEV" ]; then
  echo "❌ run.sh is DEV-ONLY. Use ops_start.sh for any execution."
  echo "   운영 시작: ./scripts/ops_start.sh"
  echo "   운영 중지: ./scripts/ops_stop.sh"
  exit 1
fi

PROJECT_DIR="/volume2/data1/my_project/coinet"
ENV_FILE="${PROJECT_DIR}/.env"
DATA_DIR="${PROJECT_DIR}/data"
LOGS_DIR="${PROJECT_DIR}/logs"
ARCHIVE_DIR="${PROJECT_DIR}/archive"  # 상태/DB 저장 디렉토리 (rw 필요)
CODE_DIR="${PROJECT_DIR}"   # 코드 디렉토리 (main.py 위치)
IMAGE="coinet:latest"
NAME="${NAME:-coinet}"

# 기본값(깨지지 않게)
SYMBOL_DEFAULT="KRW-BTC"
INTERVAL_DEFAULT="1800"

usage() {
  cat <<EOF
Usage:
  $0 dry                 # DRY RUN 컨테이너 실행
  $0 live                # LIVE(실거래) 컨테이너 실행
  $0 stop                # 컨테이너 중지/삭제
  $0 logs [N]            # 최근 로그 보기 (기본 200)
  $0 whyhold [TAIL]      # 최근 1회 사이클 요약
  $0 report [args...]    # daily_report.sh 실행 (args 그대로 전달)

Env overrides:
  NAME=coinet
  SYMBOL=KRW-BTC
  INTERVAL_SEC=1800
EOF
}

require_env_file() {
  if [[ ! -f "$ENV_FILE" ]]; then
    echo "[ERROR] ENV file not found: $ENV_FILE" >&2
    exit 1
  fi
}

# 컨테이너에서 실행할 코드(호스트)를 읽을 수 있는지 사전 점검
require_code_readable() {
  if [[ ! -d "$CODE_DIR" ]]; then
    echo "[ERROR] CODE_DIR not found: $CODE_DIR" >&2
    echo "        Expected: ${PROJECT_DIR} (contains main.py)" >&2
    exit 1
  fi

  if [[ ! -f "${CODE_DIR}/main.py" ]]; then
    echo "[ERROR] main.py not found: ${CODE_DIR}/main.py" >&2
    exit 1
  fi

  # 최소 요구: 읽기 가능 + 디렉토리 접근 가능
  # (컨테이너는 --user 로 실행될 수 있으므로, 너무 빡빡한 권한(0700)은 실전에서 문제가 됨)
  if [[ ! -r "${CODE_DIR}/main.py" ]]; then
    echo "[ERROR] main.py is not readable: ${CODE_DIR}/main.py" >&2
    echo "        Fix (recommended): chmod 755 ${CODE_DIR}/main.py" >&2
    exit 1
  fi
  if [[ ! -x "${CODE_DIR}" ]]; then
    echo "[ERROR] CODE_DIR is not searchable (execute bit missing): ${CODE_DIR}" >&2
    echo "        Fix (recommended): chmod 755 ${CODE_DIR}" >&2
    exit 1
  fi
}

# .env를 "스크립트 변수"로도 읽어오기 (docker --env-file 과 별개)
# - INTERVAL_SEC가 .env에 있으면 스크립트 echo/override에 사용
# - 없으면 기본값 사용
load_env_vars() {
  # 기본값
  SYMBOL="${SYMBOL:-$SYMBOL_DEFAULT}"
  INTERVAL_SEC="${INTERVAL_SEC:-$INTERVAL_DEFAULT}"

  # .env에서 값 로드(주석 제거, TRADING_SYMBOL/INTERVAL_SEC 등만)
  # shellcheck disable=SC1090
  set +u
  if [[ -f "$ENV_FILE" ]]; then
    # 안전하게 필요한 키만 파싱
    local v
    v="$(grep -E '^[[:space:]]*TRADING_SYMBOL=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | sed 's/#.*$//' | xargs || true)"
    if [[ -n "${v}" ]]; then
      # TRADING_SYMBOL 우선 적용 (SYMBOL이 별도 지정되지 않았을 때)
      if [[ "${SYMBOL:-}" == "$SYMBOL_DEFAULT" ]]; then
        SYMBOL="$v"
      fi
    fi

    v="$(grep -E '^[[:space:]]*INTERVAL_SEC=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | sed 's/#.*$//' | xargs || true)"
    if [[ -n "${v}" ]]; then
      INTERVAL_SEC="$v"
    fi
  fi
  set -u

  # 최종 방어
  SYMBOL="${SYMBOL:-$SYMBOL_DEFAULT}"
  INTERVAL_SEC="${INTERVAL_SEC:-$INTERVAL_DEFAULT}"
}

stop_container() {
  sudo docker rm -f "$NAME" >/dev/null 2>&1 || true
}

show_logs() {
  local n="${1:-200}"
  sudo docker logs --tail "$n" "$NAME" || true
}

# 파일 소유권 이슈 완화: 가능하면 host UID/GID로 실행
docker_user_args() {
  local uid gid
  uid="$(id -u 2>/dev/null || true)"
  gid="$(id -g 2>/dev/null || true)"

  if [[ -n "${uid}" && -n "${gid}" ]]; then
    echo "--user ${uid}:${gid}"
  else
    echo ""
  fi
}

# 안전: LIVE 실행 전 .env에 LIVE_CONFIRM 존재 확인
require_live_confirm() {
  if ! grep -qE '^[[:space:]]*LIVE_CONFIRM[[:space:]]*=' "$ENV_FILE"; then
    echo "[ERROR] LIVE_CONFIRM is missing in $ENV_FILE" >&2
    echo "        Add: LIVE_CONFIRM=yes" >&2
    exit 1
  fi
}

# ✅ P1-518: 권한 자가치유 강화 (Per-Run Self-Heal)
fix_runtime_perms() {
  echo "[PERMS] Starting runtime permission self-heal..."

  # 1. 핵심 디렉토리 보장
  local dirs=(
    "$DATA_DIR"
    "$LOGS_DIR"
    "$LOGS_DIR/debug"
    "$LOGS_DIR/error"
    "$LOGS_DIR/trading"
    "$LOGS_DIR/reports_daily"
    "$LOGS_DIR/reports"
    "$LOGS_DIR/errors"
  )

  for dir in "${dirs[@]}"; do
    if [[ ! -d "$dir" ]]; then
      echo "[PERMS] Creating directory: $dir"
      sudo mkdir -p "$dir" 2>/dev/null || true
    fi
  done

  # 2. 소유권 정렬 (전체 -R, 실패해도 계속)
  local uid gid
  uid="$(id -u)"
  gid="$(id -g)"
  sudo chown -R "${uid}:${gid}" "$DATA_DIR" "$LOGS_DIR" 2>/dev/null || {
    echo "[PERMS][WARN] chown failed (some files may be owned by root)"
  }

  # 3. 디렉토리 권한 완화 (핵심 디렉토리만)
  for dir in "${dirs[@]}"; do
    if [[ -d "$dir" ]]; then
      sudo chmod u+rwX,g+rwX "$dir" 2>/dev/null || true
    fi
  done

  # 4. 핵심 파일 권한 완화 (있으면)
  local files=(
    "$DATA_DIR/trading_stats.json"
    "$DATA_DIR/news_blocked_events.json"
    "$LOGS_DIR/trading/trading.log"
    "$LOGS_DIR/debug/debug.log"
    "$LOGS_DIR/error/error.log"
  )

  for file in "${files[@]}"; do
    if [[ -f "$file" ]]; then
      sudo chmod u+rw,g+rw "$file" 2>/dev/null || true
    fi
  done

  # 5. 심링크 타겟 파일도 권한 완화 (심링크가 가리키는 실제 파일)
  for link in "$LOGS_DIR/trading.log" "$LOGS_DIR/debug.log" "$LOGS_DIR/error.log"; do
    if [[ -L "$link" ]]; then
      local target
      target="$(readlink -f "$link" 2>/dev/null || true)"
      if [[ -f "$target" ]]; then
        sudo chmod u+rw,g+rw "$target" 2>/dev/null || true
      fi
    fi
  done

  # 6. 쓰기 테스트 (핵심 경로)
  local test_paths=("$DATA_DIR" "$LOGS_DIR/trading")
  local failed_paths=()

  for path in "${test_paths[@]}"; do
    if [[ -d "$path" ]]; then
      local test_file="${path}/.perm_test"
      if touch "$test_file" 2>/dev/null; then
        rm -f "$test_file" 2>/dev/null || true
      else
        failed_paths+=("$path")
      fi
    fi
  done

  if [[ ${#failed_paths[@]} -gt 0 ]]; then
    echo "[PERMS][WARN] Write test failed for: ${failed_paths[*]}"
    echo "[PERMS][WARN] Try: sudo chown -R \$(id -u):\$(id -g) data logs"
  else
    echo "[PERMS] Permission self-heal completed."
  fi
}

# P1-516: 로그 디렉토리 구조 복구 (심링크/권한 보장)
fix_logs_layout() {
  local script="${PROJECT_DIR}/scripts/fix_logs_layout.sh"
  if [[ -x "$script" ]]; then
    echo "[INFO] Running fix_logs_layout.sh..."
    if ! bash "$script"; then
      echo "[ERROR] fix_logs_layout.sh failed (symlink/move error). Aborting." >&2
      exit 1
    fi
  else
    echo "[WARN] fix_logs_layout.sh not found or not executable: $script"
  fi
}

run_container_loop() {
  local mode="$1"   # dry or live
  local py_flag     # --dry-run or --live
  local dry_run_val # P1-527: DRY_RUN 환경변수 값

  case "$mode" in
    dry)
      py_flag="--dry-run"
      dry_run_val="true"
      ;;
    live)
      py_flag="--live"
      dry_run_val="false"  # P1-527: live 모드는 반드시 DRY_RUN=false
      ;;
    *) echo "[ERROR] invalid mode: $mode" >&2; exit 1 ;;
  esac

  require_env_file
  load_env_vars
  require_code_readable   # ✅ 추가: 코드 권한/존재 점검
  stop_container

  fix_runtime_perms
  fix_logs_layout         # P1-516: 로그 구조 복구

  echo "[INFO] Starting ${mode^^} container..."
  echo "       NAME=$NAME  SYMBOL=$SYMBOL  INTERVAL_SEC=$INTERVAL_SEC"
  echo "       CODE_DIR=$CODE_DIR  -> /app (read-only mount)"
  echo "       (Make sure MAX_BUY_RATIO / MAX_BUY_KRW are set as intended in .env)"

  # P1-589: OPS_LAUNCHED 환경변수 (main.py 가드용)
  local ops_launched="1"

  # P1-534: LONG 설정 출력 및 위험값 경고
  local long_cooldown long_rsi long_order
  long_cooldown="$(grep -E '^[[:space:]]*LONG_BUY_COOLDOWN_HOURS=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | sed 's/#.*$//' | xargs || echo "24")"
  long_rsi="$(grep -E '^[[:space:]]*LONG_BUY_RSI_THRESHOLD=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | sed 's/#.*$//' | xargs || echo "35")"
  long_order="$(grep -E '^[[:space:]]*LONG_ORDER_KRW=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | sed 's/#.*$//' | xargs || echo "10000")"
  long_cooldown="${long_cooldown:-24}"
  long_rsi="${long_rsi:-35}"
  long_order="${long_order:-10000}"

  echo "[LONG] cooldown=${long_cooldown}h, rsi_threshold=${long_rsi}, order_krw=${long_order}"

  # 위험값 경고 (cooldown < 6h)
  if awk "BEGIN {exit !($long_cooldown < 6)}"; then
    echo "⚠️  [WARN] LONG_BUY_COOLDOWN_HOURS=${long_cooldown} is too low! (기본=24h, 최소권장=6h)"
  fi
  # RSI 비정상값 경고 (>50 또는 <10)
  if awk "BEGIN {exit !($long_rsi > 50 || $long_rsi < 10)}"; then
    echo "⚠️  [WARN] LONG_BUY_RSI_THRESHOLD=${long_rsi} is unusual! (기본=35, 권장=25~40)"
  fi

  # P1-532: 임시 env 파일 생성 (DRY_RUN 제거하여 중복 방지)
  local tmp_env="/tmp/coinet.env.$$"
  grep -v '^DRY_RUN=' "$ENV_FILE" > "$tmp_env" || true
  echo "[INFO] Created temp env file: $tmp_env (DRY_RUN filtered)"

  local user_args
  user_args="$(docker_user_args)"

  # shellcheck disable=SC2086
  # P1-527: DRY_RUN을 -e로 단일 주입 (임시 env에서 제거됨)
  # P1-532: --env-file은 DRY_RUN 필터링된 임시 파일 사용
  # P1-533-R00-01: ALLOW_LONG_LIVE_EXEC는 커맨드 레벨에서만 주입 (exec 단발은 가드 발동)
  # P1-589: OPS_LAUNCHED=1로 main.py LIVE 가드 통과
  # P1-611: TZ=Asia/Seoul로 KST 타임존 설정
  sudo docker run -d --name "$NAME" --restart unless-stopped \
    $user_args \
    --env-file "$tmp_env" \
    -e "TZ=Asia/Seoul" \
    -e "INTERVAL_SEC=$INTERVAL_SEC" \
    -e "DRY_RUN=$dry_run_val" \
    -e "OPS_LAUNCHED=$ops_launched" \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    -v "$ARCHIVE_DIR":/app/archive \
    -v "$CODE_DIR":/app:ro \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do ALLOW_LONG_LIVE_EXEC=yes python main.py ${py_flag} --symbol '$SYMBOL'; sleep \${INTERVAL_SEC}; done"

  # P1-532: 임시 env 파일 정리
  rm -f "$tmp_env" 2>/dev/null || true
  echo "[INFO] Cleaned up temp env file"

  echo "[INFO] ${mode^^} started: $NAME"
}

run_dry()  { run_container_loop dry; }
run_live() { require_live_confirm; run_container_loop live; }

run_whyhold() {
  load_env_vars
  local tail_lines="${1:-1200}"
  if [[ -x "${PROJECT_DIR}/scripts/whyhold.sh" ]]; then
    sudo "${PROJECT_DIR}/scripts/whyhold.sh" "$tail_lines"
  elif [[ -x "${PROJECT_DIR}/whyhold.sh" ]]; then
    # 레거시 경로
    sudo "${PROJECT_DIR}/whyhold.sh" "$tail_lines"
  else
    echo "[ERROR] whyhold.sh not found. Expected scripts/whyhold.sh or ./whyhold.sh" >&2
    exit 1
  fi
}

run_report() {
  if [[ -x "${PROJECT_DIR}/scripts/daily_report.sh" ]]; then
    # args 그대로 전달
    sudo "${PROJECT_DIR}/scripts/daily_report.sh" "$@"
  else
    echo "[ERROR] scripts/daily_report.sh not found." >&2
    exit 1
  fi
}

cmd="${1:-}"
case "$cmd" in
  dry)      shift; run_dry "$@" ;;
  live)     shift; run_live "$@" ;;
  stop)     stop_container; echo "[INFO] stopped: $NAME" ;;
  logs)     shift; show_logs "${1:-200}" ;;
  whyhold)  shift; run_whyhold "${1:-1200}" ;;
  report)   shift; run_report "$@" ;;
  ""|help|-h|--help) usage ;;
  *) usage; exit 1 ;;
esac


sudo docker logs --tail 200 coinet | grep -E '\[SHORT_CONFIG\]|\[LONG_CONFIG\]|\[CYCLE_SUMMARY\]' 
sudo docker logs --tail 200 coinet | grep -E '\[LONG_EXIT\]|\[LONG_TRADE\]' 
sudo docker logs --tail 100 coinet | grep -E '\[ERROR\]|Exception' 

sudo docker logs --tail 200 coinet | grep -E '\[SHORT_CONFIG\]|\[LONG_CONFIG\]|\[LONG_EXIT\]|\[LONG_TRADE\]|\[CYCLE_SUMMARY\]|\[ERROR\]' 