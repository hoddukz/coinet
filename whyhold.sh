#!/usr/bin/env bash
# scripts/why_hold.sh

docker logs --tail 1000 coinet | \
grep -E "⏰ 시간:|🔧 모드:|액션:|확신도|이유:|NewsFilter|EntryGuard|Budget|보유 원화|포지션" | \
tail -200

