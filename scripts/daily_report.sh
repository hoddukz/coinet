#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/daily_report.sh
#
# 목적: 최근 24h 운영 요약 (로그/홀드이유/에러/거래요약)
#
# 사용:
#   sudo ./scripts/daily_report.sh
#   NAME=coinet sudo ./scripts/daily_report.sh
#
set -euo pipefail
NAME="${NAME:-coinet}"

echo "=================================================="
echo "📊 DAILY REPORT (last 24h)  container=$NAME"
echo "=================================================="

echo ""
echo "[1] Errors / rate-limit signals (last 24h)"
sudo docker logs --since 24h "$NAME" 2>/dev/null | \
  grep -Ei "ERROR|Exception|Traceback|429|timeout|quota|할당량 초과" || echo "(none)"

echo ""
echo "[2] HOLD reason frequency (last 24h)"
sudo docker logs --since 24h "$NAME" 2>/dev/null | \
  grep -E "액션: HOLD|이유:" | \
  sed -n 's/.*이유: //p' | \
  sort | uniq -c | sort -nr | head -20 || echo "(no HOLD reasons found)"

echo ""
echo "[3] Trade stats (data/trading_stats.json)"
if [[ -f "data/trading_stats.json" ]]; then
  if command -v jq >/dev/null 2>&1; then
    jq '{date: .date, total_pnl: .total_pnl, total_pnl_pct: .total_pnl_pct, trade_count: (.all_trades|length)}' data/trading_stats.json
  else
    echo "[WARN] jq not installed. showing raw head:"
    head -n 40 data/trading_stats.json
  fi
else
  echo "(missing data/trading_stats.json)"
fi

echo ""
echo "[4] Last cycle (whyhold)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
sudo "$SCRIPT_DIR/whyhold.sh" 2000 | \
  grep -E "⏰ 시간:|🔧 모드:|액션:|확신도|이유:|\\[DecisionContext\\]|\\[BudgetContext\\]|\\[BUY_PREVIEW\\]|\\[HOLD_SUMMARY\\]|보유 원화|보유 KRW-BTC|SYNC|429|ERROR|Exception|Traceback" || true

echo ""
echo "=================================================="
echo "END"
echo "=================================================="
