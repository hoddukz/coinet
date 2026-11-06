#!/bin/bash
# KIS 컨테이너를 전용 아카이브로 재생성 (마운트 경로만 변경, 나머지 동일)
set -e
D=/usr/local/bin/docker
$D rm -f coinet-kis
$D run -d --name coinet-kis \
  --network host --restart unless-stopped --log-opt max-size=50m \
  -e TZ=Asia/Seoul \
  --env-file /volume2/data1/my_project/coinet/.env.kis \
  -v /volume2/data1/my_project/coinet-kis-data/archive:/app/archive \
  coinet-kis python main_kis.py --loop
sleep 8
$D ps --filter name=coinet-kis --format "{{.Names}} {{.Status}}"
$D inspect coinet-kis --format "마운트: {{range .Mounts}}{{.Source}}{{end}}"
