# =========================
# FILE: run.sh
# =========================
#!/usr/bin/env bash
# Usage:
#   ./run.sh dry     # DRY RUN 컨테이너 실행(백그라운드)
#   ./run.sh live    # LIVE(실거래) 컨테이너 실행(백그라운드)
#   ./run.sh stop    # 컨테이너 중지/삭제
#   ./run.sh logs    # 최근 로그 보기
#   ./run.sh status  # 실행 상태/명령/환경 요약
#
# Env overrides (run.sh 실행 시점에만 적용됨):
#   SYMBOL=KRW-BTC INTERVAL_SEC=1800 ./run.sh live

set -euo pipefail

PROJECT_DIR="/volume2/data1/my_project/coinet"
ENV_FILE="${PROJECT_DIR}/.env"
DATA_DIR="${PROJECT_DIR}/data"
LOGS_DIR="${PROJECT_DIR}/logs"
IMAGE="coinet:latest"
NAME="coinet"

# -------------------------
# Helpers
# -------------------------
usage() {
  cat <<EOF
Usage:
  $0 dry     # DRY RUN container (detached)
  $0 live    # LIVE(실거래) container (detached)
  $0 stop    # stop/remove container
  $0 logs    # show recent logs
  $0 status  # show container summary

Env overrides:
  SYMBOL=KRW-BTC
  INTERVAL_SEC=1800

Priority:
  env override > .env value > default(600)
EOF
}

require_env_file() {
  if [[ ! -f "$ENV_FILE" ]]; then
    echo "[ERROR] ENV file not found: $ENV_FILE" >&2
    exit 1
  fi
}

stop_container() {
  sudo docker rm -f "$NAME" >/dev/null 2>&1 || true
}

show_logs() {
  sudo docker logs --tail 200 "$NAME" || true
}

show_status() {
  if ! sudo docker ps -a --format '{{.Names}}' | grep -qx "$NAME"; then
    echo "[INFO] container not found: $NAME"
    return 0
  fi
  echo "[INFO] container: $NAME"
  echo "  - state:"
  sudo docker inspect "$NAME" --format '    Status={{.State.Status}} Running={{.State.Running}} RestartCount={{.RestartCount}}' || true
  echo "  - cmd:"
  sudo docker inspect "$NAME" --format '    {{json .Config.Cmd}}' || true
  echo "  - env (filtered):"
  sudo docker inspect "$NAME" --format '{{json .Config.Env}}' \
    | tr ',' '\n' \
    | grep -E 'INTERVAL_SEC=|LIVE_CONFIRM=|TRADING_SYMBOL=|UPBIT_|GEMINI_|AI_PROVIDER=' \
    || true
}

# Read KEY=VALUE from .env (strip inline comments). Returns empty if missing.
env_get() {
  local key="$1"
  # shellcheck disable=SC2002
  cat "$ENV_FILE" \
    | sed -e 's/\r$//' \
    | grep -E "^[[:space:]]*${key}[[:space:]]*=" \
    | tail -n 1 \
    | sed -E "s/^[[:space:]]*${key}[[:space:]]*=[[:space:]]*//" \
    | sed -E 's/[[:space:]]*#.*$//' \
    | sed -E 's/^[[:space:]]+|[[:space:]]+$//g' \
    || true
}

# Determine effective INTERVAL_SEC with priority:
# 1) env override (INTERVAL_SEC in current shell)
# 2) .env file
# 3) default 600
resolve_interval_sec() {
  local override="${INTERVAL_SEC-}"   # may be unset
  local from_file=""
  from_file="$(env_get "INTERVAL_SEC")"

  if [[ -n "${override:-}" ]]; then
    echo "$override"
    return 0
  fi
  if [[ -n "${from_file:-}" ]]; then
    echo "$from_file"
    return 0
  fi
  echo "600"
}

# Return 0 if .env contains KEY=
env_has_key() {
  local key="$1"
  grep -qE "^[[:space:]]*${key}[[:space:]]*=" "$ENV_FILE"
}

# Build docker -e arguments:
# - If override is set in current shell => pass -e INTERVAL_SEC=<override>
# - Else if .env has INTERVAL_SEC => do not pass -e (avoid duplicates)
# - Else pass -e INTERVAL_SEC=<default>
build_interval_env_args() {
  local effective="$1"
  local override="${INTERVAL_SEC-}"
  if [[ -n "${override:-}" ]]; then
    echo "-e INTERVAL_SEC=${effective}"
    return 0
  fi
  if env_has_key "INTERVAL_SEC"; then
    echo ""   # rely on --env-file value
    return 0
  fi
  echo "-e INTERVAL_SEC=${effective}"
}

# Determine symbol
resolve_symbol() {
  local override="${SYMBOL-}"
  if [[ -n "${override:-}" ]]; then
    echo "$override"
    return 0
  fi
  # If TRADING_SYMBOL exists in .env, prefer it for consistency
  local from_file=""
  from_file="$(env_get "TRADING_SYMBOL")"
  if [[ -n "${from_file:-}" ]]; then
    # Some .env lines include comments; env_get strips them.
    echo "$from_file"
    return 0
  fi
  echo "KRW-BTC"
}

run_dry() {
  require_env_file
  stop_container

  local symbol interval env_args
  symbol="$(resolve_symbol)"
  interval="$(resolve_interval_sec)"
  env_args="$(build_interval_env_args "$interval")"

  echo "[INFO] Starting DRY RUN container..."
  echo "       SYMBOL=${symbol}  INTERVAL_SEC=${interval}"

  # shellcheck disable=SC2086
  sudo docker run -d --name "$NAME" --restart unless-stopped \
    --env-file "$ENV_FILE" \
    $env_args \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do python coinet/main.py --dry-run --symbol '${symbol}'; sleep \${INTERVAL_SEC}; done"

  echo "[INFO] DRY RUN started: $NAME"
}

run_live() {
  require_env_file
  stop_container

  # LIVE_CONFIRM은 .env에 있어야 함 (P1-501)
  if ! env_has_key "LIVE_CONFIRM"; then
    echo "[ERROR] LIVE_CONFIRM is missing in $ENV_FILE" >&2
    echo "        Add: LIVE_CONFIRM=yes" >&2
    exit 1
  fi

  local symbol interval env_args
  symbol="$(resolve_symbol)"
  interval="$(resolve_interval_sec)"
  env_args="$(build_interval_env_args "$interval")"

  echo "[INFO] Starting LIVE container..."
  echo "       SYMBOL=${symbol}  INTERVAL_SEC=${interval}"
  echo "       (Make sure MAX_BUY_RATIO / MAX_BUY_KRW are set as intended in .env)"

  # shellcheck disable=SC2086
  sudo docker run -d --name "$NAME" --restart unless-stopped \
    --env-file "$ENV_FILE" \
    $env_args \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do python coinet/main.py --live --symbol '${symbol}'; sleep \${INTERVAL_SEC}; done"

  echo "[INFO] LIVE started: $NAME"
}

cmd="${1:-}"
case "$cmd" in
  dry)    run_dry ;;
  live)   run_live ;;
  stop)   stop_container; echo "[INFO] stopped: $NAME" ;;
  logs)   show_logs ;;
  status) show_status ;;
  *)      usage; exit 1 ;;
esac
