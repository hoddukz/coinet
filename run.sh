#!/usr/bin/env bash
# coinet runner (NAS)
# - DRY:  ./run.sh dry
# - LIVE: ./run.sh live
# - STOP: ./run.sh stop
# - LOGS: ./run.sh logs
#
# Overrides (shell):
#   SYMBOL=KRW-BTC INTERVAL_SEC=1800 ./run.sh live

set -euo pipefail

PROJECT_DIR="/volume2/data1/my_project/coinet"
ENV_FILE="${PROJECT_DIR}/.env"
DATA_DIR="${PROJECT_DIR}/data"
LOGS_DIR="${PROJECT_DIR}/logs"
IMAGE="coinet:latest"
NAME="coinet"

# Shell-level defaults (do NOT rely on .env parsing here)
SYMBOL="${SYMBOL:-KRW-BTC}"
INTERVAL_SEC="${INTERVAL_SEC:-1800}"   # default: 30 minutes

usage() {
  cat <<EOF
Usage:
  $0 dry    # DRY RUN container (loop)
  $0 live   # LIVE container (loop)
  $0 stop   # stop/remove container
  $0 logs   # show recent logs

Overrides (shell):
  SYMBOL=KRW-BTC
  INTERVAL_SEC=1800

Notes:
- This script does NOT source .env (safe with inline comments).
- .env is passed to the container via --env-file only.
- Avoid defining INTERVAL_SEC inside .env to prevent duplicates.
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

# Optional: ensure dirs exist
ensure_dirs() {
  sudo mkdir -p "$DATA_DIR" "$LOGS_DIR" >/dev/null 2>&1 || true
  # Do not chmod aggressively here; keep minimal touch.
}

run_container_loop() {
  local mode="$1"   # "dry" or "live"

  require_env_file
  ensure_dirs
  stop_container

  local python_args=""
  if [[ "$mode" == "dry" ]]; then
    python_args="--dry-run"
  elif [[ "$mode" == "live" ]]; then
    python_args="--live"
    # LIVE_CONFIRM must exist in .env (P1-501)
    if ! grep -qE '^[[:space:]]*LIVE_CONFIRM[[:space:]]*=' "$ENV_FILE"; then
      echo "[ERROR] LIVE_CONFIRM is missing in $ENV_FILE" >&2
      echo "        Add: LIVE_CONFIRM=yes" >&2
      exit 1
    fi
  else
    echo "[ERROR] invalid mode: $mode" >&2
    exit 1
  fi

  echo "[INFO] Starting ${mode^^} container..."
  echo "       SYMBOL=$SYMBOL  INTERVAL_SEC=$INTERVAL_SEC"
  if [[ "$mode" == "live" ]]; then
    echo "       (Make sure MAX_BUY_RATIO / MAX_BUY_KRW are set as intended in .env)"
  fi

  # NOTE:
  # - INTERVAL_SEC is injected ONCE (single source of truth: this script).
  # - .env is passed as-is to the container (keys, risk params, etc.).
  sudo docker run -d --name "$NAME" --restart unless-stopped \
    --env-file "$ENV_FILE" \
    -e "INTERVAL_SEC=$INTERVAL_SEC" \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do python coinet/main.py ${python_args} --symbol '$SYMBOL'; sleep \"\${INTERVAL_SEC}\"; done"

  echo "[INFO] ${mode^^} started: $NAME"
}

cmd="${1:-}"
case "$cmd" in
  dry)  run_container_loop "dry" ;;
  live) run_container_loop "live" ;;
  stop) stop_container; echo "[INFO] stopped: $NAME" ;;
  logs) show_logs ;;
  *) usage; exit 1 ;;
esac

