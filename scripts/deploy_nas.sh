#!/usr/bin/env bash
# Tag: core (배포 재현성 — O-R01 대응)
# Path: /Users/hodduk/Documents/git/coinet/scripts/deploy_nas.sh
#
# NAS 코인봇 배포 (A/B 컨테이너). 수동 docker run 명령의 표준화 버전.
# 사용: ssh vpn_hodduk 'bash -s' < scripts/deploy_nas.sh [a|b|all]
#
# 주의사항 (감사 반영):
#  - --loop 필수: 없으면 PriceWatcher(10초 손절감시)·CommandBot이 생성조차 안 됨 (O-R01)
#  - TZ 필수: 없으면 UTC로 돌아 일일 손실한도 리셋이 KST 09시로 밀림 (O-R12)
#  - restart로는 .env 반영 안 됨 → 반드시 rm -f 후 run
set -euo pipefail

DOCKER=/usr/local/bin/docker
REPO=/volume2/data1/my_project/coinet
TARGET="${1:-all}"

deploy() {
  local name=$1 envf=$2 arch=$3
  echo "── $name 배포"
  $DOCKER rm -f "$name" >/dev/null 2>&1 || true
  $DOCKER run -d --name "$name" \
    --network host \
    --restart unless-stopped \
    --log-opt max-size=50m \
    -e TZ=Asia/Seoul \
    --env-file "$REPO/$envf" \
    -v "/volume2/data1/my_project/$arch/archive:/app/archive" \
    coinet-phase3 \
    bash -lc 'while true; do cd /app && python main.py --loop --symbol KRW-BTC; echo "재시작 대기 5초"; sleep 5; done' >/dev/null
}

cd "$REPO"
git pull -q origin main
$DOCKER build --network host -t coinet-phase3 . 2>&1 | tail -1

[[ "$TARGET" == "a" || "$TARGET" == "all" ]] && deploy coinet-phase3  .env   coinet-phase3
[[ "$TARGET" == "b" || "$TARGET" == "all" ]] && deploy coinet-phase3b .env.b coinet-phase3b

sleep 35
echo "── 검증"
for c in coinet-phase3 coinet-phase3b; do
  $DOCKER ps --format '{{.Names}}' | grep -q "^$c$" || continue
  printf "%s: TZ=%s / PriceWatcher=%s / 에러=%s\n" "$c" \
    "$($DOCKER exec $c date '+%Z')" \
    "$($DOCKER logs $c 2>&1 | grep -c 'PriceWatcher.*started')" \
    "$($DOCKER logs $c 2>&1 | grep -c Traceback)"
done
