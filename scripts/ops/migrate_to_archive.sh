#!/bin/bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/migrate_to_archive.sh
#
# 기존 data/, logs/ 파일을 archive/ 구조로 마이그레이션
# 사용법: ./scripts/migrate_to_archive.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "=== Archive 마이그레이션 시작 ==="
echo ""

# 디렉토리 생성
mkdir -p archive/{state,db,logs,reports}
echo "[OK] archive 디렉토리 구조 생성됨"

# state 파일 이동 (data/ → archive/state/)
STATE_FILES=(
    "short_position_state.json"
    "long_position_state.json"
    "short_scan_state.json"
    "long_state.json"
    "short_positions.json"
    "long_positions.json"
    "pending_orders.json"
    "conditional_orders.json"
    "alert_dedup_state.json"
    "entry_state.json"
    "positions.json"
)

echo ""
echo "[1/4] State 파일 마이그레이션 (data/ → archive/state/)"
for f in "${STATE_FILES[@]}"; do
    if [[ -f "data/$f" ]]; then
        cp "data/$f" "archive/state/$f"
        echo "  [OK] $f"
    fi
done

# DB 파일 이동 (data/ → archive/db/)
DB_FILES=(
    "coinet.db"
    "position_history.json"
    "trading_stats.json"
    "news_blocked_events.json"
)

echo ""
echo "[2/4] DB 파일 마이그레이션 (data/ → archive/db/)"
for f in "${DB_FILES[@]}"; do
    if [[ -f "data/$f" ]]; then
        cp "data/$f" "archive/db/$f"
        echo "  [OK] $f"
    fi
done

# 로그 파일 이동 (logs/ → archive/logs/)
echo ""
echo "[3/4] 로그 파일 마이그레이션 (logs/ → archive/logs/)"
if [[ -d "logs" ]]; then
    # 하위 디렉토리 복사 (심링크 제외)
    for dir in logs/*/; do
        if [[ -d "$dir" ]] && [[ ! -L "${dir%/}" ]]; then
            dir_name=$(basename "$dir")
            if [[ "$dir_name" != "reports" ]] && [[ "$dir_name" != "reports_daily" ]]; then
                mkdir -p "archive/logs/$dir_name"
                cp -r "$dir"* "archive/logs/$dir_name/" 2>/dev/null || true
                echo "  [OK] logs/$dir_name/"
            fi
        fi
    done
fi

# 리포트 이동 (logs/reports, logs/reports_daily → archive/reports/)
echo ""
echo "[4/4] 리포트 마이그레이션 (logs/reports* → archive/reports/)"
if [[ -d "logs/reports" ]]; then
    cp -r logs/reports/* archive/reports/ 2>/dev/null || true
    echo "  [OK] logs/reports/"
fi
if [[ -d "logs/reports_daily" ]]; then
    cp -r logs/reports_daily/* archive/reports/ 2>/dev/null || true
    echo "  [OK] logs/reports_daily/"
fi

echo ""
echo "=== 마이그레이션 완료 ==="
echo ""
echo "archive/ 구조:"
find archive -type f | head -20
echo ""
echo "주의: 기존 data/, logs/는 그대로 유지됩니다."
echo "      문제없이 동작하면 나중에 삭제하세요."
