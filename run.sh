#!/usr/bin/env bash
# 파일명 예시:
#   scripts/run_dry.sh   (DRY RUN)
#   scripts/run_live.sh  (LIVE)
# 공통 전제:
#   - /volume2/data1/my_project/coinet 에서 실행
#   - .env 파일 존재 (UPBIT/GEMINI 키 등 포함)
#   - 이미지: coinet:latest

set -euo pipefail

PROJECT_DIR="/volume2/data1/my_project/coinet"
ENV_FILE="${PROJECT_DIR}/.env"
DATA_DIR="${PROJECT_DIR}/data"
LOGS_DIR="${PROJECT_DIR}/logs"
IMAGE="coinet:latest"
NAME="coinet"
SYMBOL="${SYMBOL:-KRW-BTC}"
INTERVAL_SEC="${INTERVAL_SEC:-600}"

usage() {
  cat <<EOF
Usage:
  $0 dry   # DRY RUN 컨테이너 실행
  $0 live  # LIVE(실거래) 컨테이너 실행
  $0 stop  # 컨테이너 중지/삭제
  $0 logs  # 최근 로그 보기

Env overrides:
  SYMBOL=KRW-BTC
  INTERVAL_SEC=600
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
  sudo docker logs --tail 120 "$NAME" || true
}

run_dry() {
  require_env_file
  stop_container

  echo "[INFO] Starting DRY RUN container..."
  echo "       SYMBOL=$SYMBOL  INTERVAL_SEC=$INTERVAL_SEC"

  sudo docker run -d --name "$NAME" --restart unless-stopped \
    --env-file "$ENV_FILE" \
    -e INTERVAL_SEC="$INTERVAL_SEC" \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do python coinet/main.py --dry-run --symbol '$SYMBOL'; sleep \${INTERVAL_SEC}; done"

  echo "[INFO] DRY RUN started: $NAME"
}

run_live() {
  require_env_file
  stop_container

  # LIVE_CONFIRM은 .env에 있어야 함 (P1-501)
  if ! grep -qE '^[[:space:]]*LIVE_CONFIRM[[:space:]]*=' "$ENV_FILE"; then
    echo "[ERROR] LIVE_CONFIRM is missing in $ENV_FILE" >&2
    echo "        Add: LIVE_CONFIRM=yes" >&2
    exit 1
  fi

  echo "[INFO] Starting LIVE container..."
  echo "       SYMBOL=$SYMBOL  INTERVAL_SEC=$INTERVAL_SEC"
  echo "       (Make sure MAX_BUY_RATIO / MAX_BUY_KRW are set as intended in .env)"

  sudo docker run -d --name "$NAME" --restart unless-stopped \
    --env-file "$ENV_FILE" \
    -e INTERVAL_SEC="$INTERVAL_SEC" \
    -v "$DATA_DIR":/app/data \
    -v "$LOGS_DIR":/app/logs \
    --network host \
    "$IMAGE" \
    bash -lc "while true; do python coinet/main.py --live --symbol '$SYMBOL'; sleep \${INTERVAL_SEC}; done"

  echo "[INFO] LIVE started: $NAME"
}

cmd="${1:-}"
case "$cmd" in
  dry)  run_dry ;;
  live) run_live ;;
  stop) stop_container; echo "[INFO] stopped: $NAME" ;;
  logs) show_logs ;;
  *) usage; exit 1 ;;
esac

