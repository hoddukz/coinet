#!/usr/bin/env bash
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_ops_smoke.sh
#
# P1-580: 통합 운영 스모크 테스트
# A: LIVE 전환 준비 (once 점검)
# B: 운영 안정성 (reconcile/상태파일/로그)
# C: 전략 완성도 (진입/청산/스위치)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="${MODE:-DRY_RUN}"

# optional flags
TEST_NO_GEMINI="${TEST_NO_GEMINI:-0}"
TEST_NO_TELEGRAM="${TEST_NO_TELEGRAM:-0}"

fail=0

log() { printf "\n[%s] %s\n" "$(date '+%F %T')" "$*"; }
ok()  { echo "✅ $*"; }
bad() { echo "❌ $*"; fail=1; }

need() {
  local f="$1"
  if [[ -f "$f" ]] || [[ -d "$f" ]]; then ok "found: $f"; else bad "missing: $f"; fi
}

grep_need() {
  local pattern="$1"
  local file="$2"
  if grep -qE "$pattern" "$file"; then
    ok "pattern ok: $pattern"
  else
    bad "pattern missing: $pattern"
  fi
}

log "P1-580 OPS SMOKE START (MODE=$MODE TEST_NO_GEMINI=$TEST_NO_GEMINI TEST_NO_TELEGRAM=$TEST_NO_TELEGRAM)"

# 필수 파일/디렉토리 확인
need "./scripts/run_short_scan_tests.sh"
need "./data"

# logs/tests 디렉토리 생성
mkdir -p "./logs/tests"

# 1) short_scan tests (already stable)
log "STEP 1: run short_scan test runner"
if MODE="$MODE" TEST_NO_GEMINI="$TEST_NO_GEMINI" TEST_NO_TELEGRAM="$TEST_NO_TELEGRAM" \
  ./scripts/run_short_scan_tests.sh >/dev/null 2>&1; then
  ok "short_scan tests passed"
else
  bad "short_scan tests failed"
fi

# 2) once cycle smoke (engine log visibility)
log "STEP 2: run main.py --once (dry-run) via docker"
TS="$(date +%Y%m%d_%H%M%S)"
OUT="logs/tests/ops_smoke_${TS}.log"

if docker exec \
  -e TEST_NO_GEMINI="$TEST_NO_GEMINI" \
  -e TEST_NO_TELEGRAM="$TEST_NO_TELEGRAM" \
  -e SHORT_ENGINE_ENABLED=true \
  coinet \
  python main.py --dry-run --once --symbol KRW-BTC >"$OUT" 2>&1; then
  ok "once cycle completed"
else
  bad "once cycle failed"
fi

ok "once log: $OUT"

# required patterns
grep_need '\[SHORT_SCAN_SUMMARY\]' "$OUT"
grep_need '\[CYCLE\] symbol=' "$OUT"
grep_need '\[CYCLE_SUMMARY\]' "$OUT"

# P1-579: SHORT_CONFIG (이전 SHORT_ENGINE → SHORT_CONFIG로 변경됨)
grep_need '\[SHORT_CONFIG\]' "$OUT"

# entry/exit logs may not appear if conditions SKIP or no position; we require at least one of them
if grep -qE '\[SHORT_ENTRY\] decision=' "$OUT" || grep -qE '\[SHORT_EXIT\] decision=' "$OUT"; then
  ok "entry/exit decision log present"
else
  bad "entry/exit decision log missing"
fi

# 3) guard: .env must not contain test flags for LIVE
log "STEP 3: pre-LIVE guard check (.env)"
if [[ -f ".env" ]]; then
  if grep -qE '^(TEST_NO_GEMINI|TEST_NO_TELEGRAM|SHORT_TEST_FORCE_OPEN|SHORT_TEST_FORCE_EXIT|SHORT_TEST_SKIP_RECONCILE)=' .env; then
    bad ".env contains TEST flags (LIVE forbidden)"
  else
    ok ".env has no TEST flags"
  fi
else
  ok ".env not found (skip)"
fi

# exit
log "P1-580 OPS SMOKE END"
if [[ $fail -eq 0 ]]; then
  ok "ALL PASS"
  exit 0
else
  bad "FAILED"
  exit 1
fi
