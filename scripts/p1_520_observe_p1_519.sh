#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/p1_520_observe_p1_519.sh
#
# P1-520: P1-519 관측 결과 자동 스냅샷
# - trading.log에서 Action/Reason 집계
# - news_blocked_events.json 이벤트 수 집계
# - 주기적 크론 실행용

set -euo pipefail

BASE_DIR="/volume2/data1/my_project/coinet"
LOG_TRADING="${BASE_DIR}/logs/trading/trading.log"
NEWS_JSON="${BASE_DIR}/data/news_blocked_events.json"

NOW_LOCAL="$(date +%Y-%m-%d_%H%M%S)"
YM="$(date +%Y%m)"
OUT_DIR="${BASE_DIR}/logs/reports/${YM}"
OUT_FILE="${OUT_DIR}/p1_519_snapshot_${NOW_LOCAL}.txt"

mkdir -p "${OUT_DIR}"

if [ ! -f "${LOG_TRADING}" ]; then
  echo "[P1-520] ERROR: missing ${LOG_TRADING}" > "${OUT_FILE}"
  exit 0
fi

# Action 카운트 (한글 로그 포맷: "액션: BUY/HOLD/SELL")
TOTAL_CYCLES="$(grep -c '액션:' "${LOG_TRADING}" 2>/dev/null || echo 0)"
BUY_CNT="$(grep -c '액션: BUY' "${LOG_TRADING}" 2>/dev/null || echo 0)"
HOLD_CNT="$(grep -c '액션: HOLD' "${LOG_TRADING}" 2>/dev/null || echo 0)"
SELL_CNT="$(grep -c '액션: SELL' "${LOG_TRADING}" 2>/dev/null || echo 0)"

# Reason 분류 (키워드 기반, 겹침 가능)
# 로그 예시: "이유: 전반적인 하락 추세가 이어지고 있으며..."
TREND_DOWN_CNT="$(grep -ciE '하락.*추세|추세.*하락|DOWNTREND|하방' "${LOG_TRADING}" 2>/dev/null || echo 0)"
MA_BEARISH_CNT="$(grep -ciE '역배열|이동평균.*하방|이동평균.*아래|MA.*아래' "${LOG_TRADING}" 2>/dev/null || echo 0)"
LOW_VOLUME_CNT="$(grep -ciE '낮은.*거래량|거래량.*낮|극.*거래량|거래량.*부족' "${LOG_TRADING}" 2>/dev/null || echo 0)"
SIGNAL_WEAK_CNT="$(grep -ciE '신호.*부재|매수.*신호.*없|반등.*신호.*없|불확실' "${LOG_TRADING}" 2>/dev/null || echo 0)"
SYSTEM_FALLBACK_CNT="$(grep -ciE '\[COOLDOWN\]|\[SKIP\]|\[RECOVER\]|쿨타임|폴백|fallback' "${LOG_TRADING}" 2>/dev/null || echo 0)"

NEWS_TOTAL="0"
NEWS_LAST_24H="(not-computed)"

if [ -f "${NEWS_JSON}" ]; then
  if command -v jq >/dev/null 2>&1; then
    NEWS_TOTAL="$(jq 'length' "${NEWS_JSON}" 2>/dev/null || echo 0)"
    # 24시간 이내 이벤트 수 계산
    CUTOFF="$(date -d '1 day ago' +%Y-%m-%dT%H:%M:%S 2>/dev/null || date -v-1d +%Y-%m-%dT%H:%M:%S 2>/dev/null || echo '')"
    if [ -n "${CUTOFF}" ]; then
      NEWS_LAST_24H="$(jq --arg cutoff "${CUTOFF}" '[.[] | select(.timestamp > $cutoff)] | length' "${NEWS_JSON}" 2>/dev/null || echo 0)"
    fi
  elif command -v python3 >/dev/null 2>&1; then
    NEWS_TOTAL="$(python3 -c 'import sys,json; print(len(json.load(open(sys.argv[1]))))' "${NEWS_JSON}" 2>/dev/null || echo 0)"
    NEWS_LAST_24H="$(python3 -c '
import sys, json
from datetime import datetime, timedelta
data = json.load(open(sys.argv[1]))
cutoff = datetime.now() - timedelta(hours=24)
count = sum(1 for e in data if datetime.fromisoformat(e.get("timestamp","")[:19]) > cutoff)
print(count)
' "${NEWS_JSON}" 2>/dev/null || echo 0)"
  else
    NEWS_TOTAL="$(wc -l < "${NEWS_JSON}" | tr -d ' ')"
    NEWS_LAST_24H="(jq/python3-not-found)"
  fi
fi

cat > "${OUT_FILE}" <<REPORT
P1-520 (R01-00): P1-519 관측 자동 스냅샷
==================================================
Generated: $(date '+%Y-%m-%d %H:%M:%S')
Log file:  ${LOG_TRADING}

[Action Distribution]
Total cycles: ${TOTAL_CYCLES}
BUY:  ${BUY_CNT}
HOLD: ${HOLD_CNT}
SELL: ${SELL_CNT}

[Reason keyword counts] (not mutually exclusive)
TREND_DOWN:      ${TREND_DOWN_CNT}
MA_BEARISH:      ${MA_BEARISH_CNT}
LOW_VOLUME:      ${LOW_VOLUME_CNT}
SIGNAL_WEAK:     ${SIGNAL_WEAK_CNT}
SYSTEM_FALLBACK: ${SYSTEM_FALLBACK_CNT}

[News Blocked Events]
Total:    ${NEWS_TOTAL}
Last 24h: ${NEWS_LAST_24H}

Notes:
- Observation-only. No trading policy changes.
- Telegram excluded.
- Keywords may overlap (same log line can match multiple categories).
REPORT

echo "[P1-520] wrote ${OUT_FILE}"
