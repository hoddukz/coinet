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

PROJECT_DIR="/volume2/data1/my_project/coinet"
ENV_FILE="${PROJECT_DIR}/.env"
DATA_DIR="${PROJECT_DIR}/data"
LOGS_DIR="${PROJECT_DIR}/logs"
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

run_container_loop() {
  local mode="$1"   # dry or live
  local py_flag     # --dry-run or --live

  case "$mode" in
    dry)  py_flag="--dry-run" ;;
    live) py_flag="--live" ;;
    *) echo "[ERROR] invalid mode: $mode" >&2; exit 1 ;;
  esac

  require_env_file
  load_env_vars
  stop_container

  mkdir -p "$DATA_DIR" "$LOGS_DIR"

  echo "[INFO] Starting ${mode^^} container..."
  echo "       NAME=$NAME  SYMBOL=$SYMBOL  INTERVAL_SEC=$INTERVAL_SEC"
  echo "       (Make sure MAX_BUY_RATIO / MAX_BUY_KRW are set as intended in .env)"

  # --env-file로 대부분 주입하고, INTERVAL_SEC는 "딱 1번만" 명시적으로 -e로 오버라이드
  # (중복 Env 방지 핵심)
  local user_args
  user_args="$(docker_user_args)"

  # shellcheck disable=SC2086
  sudo docker run -d --name "$NAME" --restart unless-stopped \
    $user_args \
    --env-file "$ENV_FILE" \
    -e "INTERVAL_SEC=$INTERVAL_SEC" \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do python coinet/main.py ${py_flag} --symbol '$SYMBOL'; sleep \${INTERVAL_SEC}; done"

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

