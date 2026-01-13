#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/rebuild.sh
#
# 목적: Docker 이미지 재빌드 + 컨테이너 재시작
#
# 사용:
#   ./scripts/rebuild.sh          # stop → build → live
#   ./scripts/rebuild.sh --dry    # stop → build → dry (테스트용)
#   ./scripts/rebuild.sh --no-start  # stop → build만 (재시작 안함)
#
set -euo pipefail

MODE="live"
NO_START=false

# args 파싱
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry)
      MODE="dry"
      shift
      ;;
    --no-start)
      NO_START=true
      shift
      ;;
    *)
      echo "[WARN] Unknown option: $1" >&2
      shift
      ;;
  esac
done

echo "=========================================="
echo "🔄 Docker Rebuild Script"
echo "=========================================="

# 1. Stop
echo ""
echo "[1/3] Stopping container..."
./run.sh stop || true

# 2. Build
echo ""
echo "[2/3] Building image..."
sudo docker build -t coinet:latest .

# 3. Start
if [[ "$NO_START" == "true" ]]; then
  echo ""
  echo "[3/3] Skipping start (--no-start)"
  echo "✅ Build complete. Run './run.sh live' or './run.sh dry' to start."
else
  echo ""
  echo "[3/3] Starting container (mode=$MODE)..."
  ./run.sh "$MODE"
fi

echo ""
echo "=========================================="
echo "✅ Done"
echo "=========================================="
