#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/fix_logs_layout.sh
#
# P1-516: 로그 디렉토리 구조 자동 복구 스크립트
# - 목표 디렉토리 강제 생성
# - 루트에 흩어진 로그 파일을 해당 디렉토리로 안전 이동
# - 심링크 보장 (없으면 생성, 잘못되면 교체)
# - 권한 완화 (g+rwX)

set -euo pipefail

# 스크립트 위치 기준 프로젝트 루트 찾기
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

# 환경에 따라 LOGS_DIR 결정 (NAS 운영 vs 로컬 개발)
if [[ -d "/volume2/data1/my_project/coinet/logs" ]]; then
    LOGS_DIR="/volume2/data1/my_project/coinet/logs"
else
    LOGS_DIR="${PROJECT_DIR}/logs"
fi

echo "[fix_logs_layout] LOGS_DIR=${LOGS_DIR}"

# 디렉토리 존재 확인
if [[ ! -d "$LOGS_DIR" ]]; then
    echo "[fix_logs_layout] Creating LOGS_DIR..."
    mkdir -p "$LOGS_DIR"
fi

cd "$LOGS_DIR"

# =============================================================================
# 1. 목표 디렉토리 강제 생성
# =============================================================================
TARGET_DIRS=("debug" "error" "trading" "reports_daily" "reports")

for dir in "${TARGET_DIRS[@]}"; do
    if [[ ! -d "$dir" ]]; then
        echo "[fix_logs_layout] Creating directory: $dir/"
        mkdir -p "$dir"
    fi
done

# =============================================================================
# 2. 루트에 흩어진 로그 파일 → 해당 디렉토리로 안전 이동
# =============================================================================
# 이동 함수: 충돌 시 .bak.<timestamp> 로 보관
safe_move() {
    local src="$1"
    local dest_dir="$2"
    local filename
    filename="$(basename "$src")"
    local dest="${dest_dir}/${filename}"

    if [[ -f "$dest" ]]; then
        local ts
        ts="$(date +%Y%m%d%H%M%S)"
        local backup="${dest}.bak.${ts}"
        echo "[fix_logs_layout] Conflict: $dest exists → backup to $backup"
        mv "$dest" "$backup"
    fi

    echo "[fix_logs_layout] Moving: $src → $dest_dir/"
    mv "$src" "$dest_dir/"
}

# debug.log.* 이동 (심링크 제외, 실제 파일만)
for f in debug.log.*; do
    [[ -f "$f" && ! -L "$f" ]] && safe_move "$f" "debug" || true
done

# error.log.* 이동
for f in error.log.*; do
    [[ -f "$f" && ! -L "$f" ]] && safe_move "$f" "error" || true
done

# trading.log.* 이동
for f in trading.log.*; do
    [[ -f "$f" && ! -L "$f" ]] && safe_move "$f" "trading" || true
done

# 루트의 기본 로그 파일도 이동 (심링크가 아닌 실제 파일인 경우)
for logtype in debug error trading; do
    if [[ -f "${logtype}.log" && ! -L "${logtype}.log" ]]; then
        safe_move "${logtype}.log" "${logtype}"
    fi
done

# =============================================================================
# 3. 심링크 보장 (없으면 생성, 잘못되면 교체)
# =============================================================================
ensure_symlink() {
    local link_path="$1"
    local target="$2"

    # 이미 올바른 심링크인지 확인
    if [[ -L "$link_path" ]]; then
        local current_target
        current_target="$(readlink "$link_path")"
        if [[ "$current_target" == "$target" ]]; then
            echo "[fix_logs_layout] Symlink OK: $link_path → $target"
            return 0
        else
            echo "[fix_logs_layout] Symlink wrong: $link_path → $current_target (expected: $target)"
            # P1-516-R01-01: ln -sfn으로 원자적 교체 (rm 불필요)
        fi
    elif [[ -e "$link_path" ]]; then
        # 심링크가 아닌 다른 것(파일/디렉토리)이 있으면 백업 후 제거
        local ts
        ts="$(date +%Y%m%d%H%M%S)"
        echo "[fix_logs_layout] $link_path is not a symlink, backing up..."
        mv "$link_path" "${link_path}.bak.${ts}"
    fi

    # P1-516-R01-01: ln -sfn으로 원자적 심링크 생성/교체
    echo "[fix_logs_layout] Creating symlink: $link_path → $target"
    if ! ln -sfn "$target" "$link_path"; then
        echo "[fix_logs_layout][ERROR] Failed to create symlink: $link_path → $target" >&2
        exit 1
    fi
}

# 로그 파일 심링크 (logs/debug.log → debug/debug.log)
ensure_symlink "debug.log" "debug/debug.log"
ensure_symlink "error.log" "error/error.log"
ensure_symlink "trading.log" "trading/trading.log"

# 레거시 경로 심링크 (logs/reports/daily → ../reports_daily)
ensure_symlink "reports/daily" "../reports_daily"

# =============================================================================
# 4. 권한 완화 (그룹 읽기/쓰기/실행)
# =============================================================================
echo "[fix_logs_layout] Fixing permissions..."
chmod -R g+rwX debug error trading reports reports_daily 2>/dev/null || true

# 심링크 대상 파일이 없으면 빈 파일 생성 (첫 실행 시)
for logtype in debug error trading; do
    local_file="${logtype}/${logtype}.log"
    if [[ ! -f "$local_file" ]]; then
        echo "[fix_logs_layout] Creating empty: $local_file"
        touch "$local_file"
        chmod g+rw "$local_file" 2>/dev/null || true
    fi
done

echo "[fix_logs_layout] Done."
