#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/p1_520_observe_p1_519.sh
#
# P1-520-R01-04: P1-519 관측 결과 자동 스냅샷
# - R01-02: grep -c 0매칭 시 "0\n0" 버그 수정
# - R01-03: umask 022로 파일 생성 권한 기본값 644 보장
# - R01-04: Last 24h 뉴스 차단 이벤트 정확 계산 (python3)

set -euo pipefail
umask 022  # root cron에서도 스냅샷을 사용자 계정이 읽을 수 있게 보장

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

# -----------------------------
# Action 카운트 (0매칭 시 exit=1 가능 → VAR="$(cmd)" || VAR=0 패턴 사용)
# -----------------------------
TOTAL_CYCLES="$(grep -c '액션:' "${LOG_TRADING}" 2>/dev/null)" || TOTAL_CYCLES=0
BUY_CNT="$(grep -c '액션: BUY' "${LOG_TRADING}" 2>/dev/null)" || BUY_CNT=0
HOLD_CNT="$(grep -c '액션: HOLD' "${LOG_TRADING}" 2>/dev/null)" || HOLD_CNT=0
SELL_CNT="$(grep -c '액션: SELL' "${LOG_TRADING}" 2>/dev/null)" || SELL_CNT=0

# -----------------------------
# Reason 카운트 (겹침 가능, 키워드 기반)
# -----------------------------
TREND_DOWN_CNT="$(grep -ciE 'TREND[_ ]?DOWN|DOWNTREND|하락추세|하락 추세' "${LOG_TRADING}" 2>/dev/null)" || TREND_DOWN_CNT=0
MA_BEARISH_CNT="$(grep -ciE 'MA[_ ]?BEARISH|역배열|MA 하방|MA 아래' "${LOG_TRADING}" 2>/dev/null)" || MA_BEARISH_CNT=0
LOW_VOLUME_CNT="$(grep -ciE 'LOW[_ ]?VOLUME|낮은 거래량|극저 거래량|거래량 부족' "${LOG_TRADING}" 2>/dev/null)" || LOW_VOLUME_CNT=0
SIGNAL_WEAK_CNT="$(grep -ciE 'SIGNAL[_ ]?WEAK|신호 약|매수신호 부재|반등신호 부재' "${LOG_TRADING}" 2>/dev/null)" || SIGNAL_WEAK_CNT=0
SYSTEM_FALLBACK_CNT="$(grep -ciE '\[COOLDOWN\]|\[SKIP\]|\[RECOVER\]|LLM 실패|fallback|폴백' "${LOG_TRADING}" 2>/dev/null)" || SYSTEM_FALLBACK_CNT=0

NEWS_TOTAL="0"
NEWS_LAST_24H="0"

if [ -f "${NEWS_JSON}" ]; then
  # Total count (jq 우선, 없으면 python3)
  if command -v jq >/dev/null 2>&1; then
    NEWS_TOTAL="$(jq 'length' "${NEWS_JSON}" 2>/dev/null)" || NEWS_TOTAL=0
  elif command -v python3 >/dev/null 2>&1; then
    NEWS_TOTAL="$(python3 -c 'import sys,json; print(len(json.load(open(sys.argv[1]))))' "${NEWS_JSON}" 2>/dev/null)" || NEWS_TOTAL=0
  fi

  # Last 24h count (python3 필수)
  if command -v python3 >/dev/null 2>&1; then
    NEWS_LAST_24H="$(python3 -c '
import sys, json
from datetime import datetime, timedelta
try:
    data = json.load(open(sys.argv[1]))
    cutoff = datetime.now() - timedelta(hours=24)
    count = sum(1 for e in data if datetime.fromisoformat(e.get("timestamp","")[:19]) > cutoff)
    print(count)
except:
    print(0)
' "${NEWS_JSON}" 2>/dev/null)" || NEWS_LAST_24H=0
  else
    NEWS_LAST_24H="(python3-not-found)"
  fi
fi

cat > "${OUT_FILE}" <<REPORT
P1-520 (R01-04): P1-519 관측 자동 스냅샷
==================================================
Generated: $(date +%Y-%m-%d\ %H:%M:%S)

[Action Distribution]
Total cycles (approx): ${TOTAL_CYCLES}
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
REPORT

# 누구나 읽을 수 있도록 권한 설정 (root로 실행 시에도)
chmod 644 "${OUT_FILE}"

echo "[P1-520] wrote ${OUT_FILE}"
