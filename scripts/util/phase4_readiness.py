# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/phase4_readiness.py
"""
Phase 4 준비 상태 점검 스크립트

사용법:
    python scripts/phase4_readiness.py           # 전체 점검
    python scripts/phase4_readiness.py --regime  # 시장 레짐만
    python scripts/phase4_readiness.py --timeout # TIMEOUT 분석만
    python scripts/phase4_readiness.py --check   # 체크리스트만

이 스크립트로 확인되면 Claude 끊어도 됨.


🔴 **이 도구는 현재 돌지 않는다 (2026-10-11 확인).**
아래 import가 **삭제된 모듈**을 가리킨다:
    src.analysis.market_regime    ← 80c9f31 (Task 2-B-5)에서 삭제
    src.analysis.timeout_analyzer ← c51800d (Task 2-B-4)에서 삭제
→ `ModuleNotFoundError`로 즉시 죽는다. CLEANUP 때 호출처를 안 지운 잔재다.

경로 버그(`PROJECT_ROOT` 깊이)는 고쳤으나 **모듈 부재는 고치지 않았다** —
삭제할지 되살릴지는 사람이 결정할 일이다. CLEANUP-R02-BACKLOG §9 참조.
"""

import os
import sys
import json
import argparse
from datetime import datetime, timedelta, timezone

# 🔴 2026-10-11: dirname 2번이면 `scripts/`를 가리킨다 (이 파일은 scripts/<하위>/에 있다).
# 그래서 `src` import가 깨지고 archive 경로가 `scripts/archive`를 가리켰다.
# 파일이 하위 디렉터리로 옮겨질 때 깊이를 안 고친 탓이다. (CLEANUP-R02-BACKLOG §9)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")
sys.path.insert(0, PROJECT_ROOT)

from src.analysis.market_regime import check_market_regime, load_trades_from_history
from src.analysis.timeout_analyzer import analyze_timeouts, analyze_timeout_by_rsi

# 타임존
KST = timezone(timedelta(hours=9))

# 경로 설정
ARCHIVE_DIR = os.getenv("ARCHIVE_DIR", "archive")
STATE_DIR = os.path.join(PROJECT_ROOT, ARCHIVE_DIR, "state")
DB_DIR = os.path.join(PROJECT_ROOT, ARCHIVE_DIR, "db")
LOGS_DIR = os.path.join(PROJECT_ROOT, ARCHIVE_DIR, "logs")

HISTORY_FILE = os.path.join(DB_DIR, "position_history.json")
GUARDRAIL_FILE = os.path.join(STATE_DIR, "short_guardrail_state.json")


def print_header(title: str):
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)


def check_phase4_readiness() -> dict:
    """
    Phase 4 준비 체크리스트

    Returns:
        체크리스트 결과 dict
    """
    print_header("Phase 4 준비 체크리스트")

    checks = {}

    # 1. Phase 3B LIVE 안정화
    print("\n[1] Phase 3B LIVE 안정화")
    guardrail_exists = os.path.exists(GUARDRAIL_FILE)
    checks["guardrail_exists"] = guardrail_exists
    print(f"  - Guardrail 상태 파일: {'✅' if guardrail_exists else '❌'} {GUARDRAIL_FILE}")

    # 2. entry_meta + history 저장
    print("\n[2] entry_meta + history 저장")
    history_exists = os.path.exists(HISTORY_FILE)
    checks["history_exists"] = history_exists
    print(f"  - History 파일: {'✅' if history_exists else '❌'} {HISTORY_FILE}")

    if history_exists:
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
            records = history.get("records", [])
            # P1-623: 청산된 거래만 필터 (BUY 이벤트/미청산 레코드 제외)
            records = [r for r in records if r.get("exit_reason") and r.get("exit_time")]
            short_records = [r for r in records if r.get("track") == "SHORT"]

            # 최근 10건 중 entry_rsi 기록 비율
            recent = short_records[-10:] if len(short_records) >= 10 else short_records
            has_rsi = sum(1 for r in recent if r.get("entry_rsi") is not None)
            has_mfe = sum(1 for r in recent if r.get("mfe_pct") is not None)
            has_tp = sum(1 for r in recent if r.get("target_tp_pct") is not None)

            checks["total_short_trades"] = len(short_records)
            checks["recent_rsi_ratio"] = has_rsi / len(recent) if recent else 0
            checks["recent_mfe_ratio"] = has_mfe / len(recent) if recent else 0

            print(f"  - SHORT 거래 수: {len(short_records)}건")
            print(f"  - 최근 {len(recent)}건 entry_rsi 기록: {has_rsi}/{len(recent)}")
            print(f"  - 최근 {len(recent)}건 mfe_pct 기록: {has_mfe}/{len(recent)}")
            print(f"  - 최근 {len(recent)}건 target_tp_pct 기록: {has_tp}/{len(recent)}")

            # entry_meta가 충분히 쌓이고 있는지
            meta_ok = has_rsi >= len(recent) * 0.5  # 50% 이상
            checks["entry_meta_ok"] = meta_ok
            print(f"  - entry_meta 품질: {'✅' if meta_ok else '⚠️ 아직 쌓이는 중'}")

        except Exception as e:
            print(f"  - ❌ History 로드 실패: {e}")
            checks["history_load_error"] = str(e)

    # 3. Guardrail 정상 작동
    print("\n[3] Guardrail 정상 작동")
    if guardrail_exists:
        try:
            with open(GUARDRAIL_FILE, "r", encoding="utf-8") as f:
                guardrail = json.load(f)
            last_update = guardrail.get("last_update", "N/A")
            print(f"  - 마지막 업데이트: {last_update}")
            checks["guardrail_ok"] = True
            print("  - ✅ Guardrail 정상")
        except Exception as e:
            print(f"  - ❌ Guardrail 로드 실패: {e}")
            checks["guardrail_ok"] = False
    else:
        checks["guardrail_ok"] = False

    # 4. Market Regime Trigger 존재
    print("\n[4] Market Regime Trigger 코드")
    regime_file = os.path.join(PROJECT_ROOT, "src/analysis/market_regime.py")
    regime_exists = os.path.exists(regime_file)
    checks["regime_code_exists"] = regime_exists
    print(f"  - 파일: {'✅' if regime_exists else '❌'} {regime_file}")

    # 5. TIMEOUT 분석기 존재
    print("\n[5] TIMEOUT 사후 분석기 코드")
    timeout_file = os.path.join(PROJECT_ROOT, "src/analysis/timeout_analyzer.py")
    timeout_exists = os.path.exists(timeout_file)
    checks["timeout_code_exists"] = timeout_exists
    print(f"  - 파일: {'✅' if timeout_exists else '❌'} {timeout_file}")

    # 6. Phase 4 로직 OFF 상태 확인
    print("\n[6] Phase 4 로직 OFF 상태")
    phase4_enabled = os.getenv("PHASE4_ENABLED", "false").lower() == "true"
    checks["phase4_disabled"] = not phase4_enabled
    print(f"  - PHASE4_ENABLED: {'❌ ON (위험!)' if phase4_enabled else '✅ OFF (안전)'}")

    # 종합 판정
    print_header("종합 판정")

    required = [
        ("guardrail_exists", "Guardrail 파일"),
        ("history_exists", "History 파일"),
        ("regime_code_exists", "Regime 코드"),
        ("timeout_code_exists", "Timeout 분석기"),
        ("phase4_disabled", "Phase 4 OFF"),
    ]

    all_pass = True
    for key, name in required:
        status = checks.get(key, False)
        if not status:
            all_pass = False
        print(f"  {'✅' if status else '❌'} {name}")

    print()
    if all_pass:
        print("🎉 Phase 4 준비 완료! Claude 끊어도 됩니다.")
        print("   → 시장이 좋아지면 PHASE4_ENABLED=true로 전환")
    else:
        print("⚠️ 아직 준비 안 됨. 위 항목 확인 필요.")

    checks["all_pass"] = all_pass
    return checks


def run_regime_analysis():
    """시장 레짐 분석"""
    print_header("Market Regime Analysis")

    trades = load_trades_from_history(HISTORY_FILE, track="SHORT", limit=50)
    print(f"분석 대상: 최근 SHORT {len(trades)}건")

    if len(trades) < 10:
        print("⚠️ 데이터 부족 (최소 10건 필요)")
        return

    regime = check_market_regime(trades)
    print()
    print(regime.summary())
    print()

    # 상세 출력
    print("=== 상세 지표 ===")
    print(f"  LIMIT_TP 비율: {regime.limit_tp_ratio*100:.1f}% ({regime.limit_tp_count}/{regime.total_trades})")
    print(f"  TIMEOUT 평균 MFE: {regime.timeout_avg_mfe*100:.2f}% (n={regime.timeout_count})")
    print(f"  BE 비율: {regime.be_ratio*100:.1f}% ({regime.be_count}/{regime.total_trades})")
    print(f"  SL 비율: {regime.sl_ratio*100:.1f}% ({regime.sl_count}/{regime.total_trades})")
    print(f"  기타: {regime.other_count}건")
    print()

    print("=== 판정 ===")
    if regime.allowed:
        print("🟢 ATTACK_ALLOWED - Phase 4 공격 모드 허용")
    else:
        print(f"🔴 DEFENSE_MODE - {regime.reason}")
    print()


def run_timeout_analysis():
    """TIMEOUT 사후 분석"""
    print_header("TIMEOUT 사후 분석")

    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        trades = data.get("records", [])
        # P1-623: 청산된 거래만 필터 (BUY 이벤트/미청산 레코드 제외)
        trades = [t for t in trades if t.get("exit_reason") and t.get("exit_time")]
        trades = [t for t in trades if t.get("track", "").upper() == "SHORT"]
    except Exception as e:
        print(f"❌ 데이터 로드 실패: {e}")
        return

    print(f"분석 대상: SHORT {len(trades)}건 (청산 완료만)")

    analysis = analyze_timeouts(trades)
    print()
    print(analysis.summary())
    print()

    if analysis.total_timeouts == 0:
        print("TIMEOUT 케이스 없음")
        return

    # 분류별 상세
    print("=== 분류 상세 ===")
    print(f"  MISS_BY_TIME (시간만 부족): {analysis.miss_by_time}건 ({analysis.miss_ratio*100:.0f}%)")
    print(f"  PARTIAL_SUCCESS (부분 성공): {analysis.partial_success}건 ({analysis.partial_ratio*100:.0f}%)")
    print(f"  BAD_ENTRY (진입 실패): {analysis.bad_entry}건 ({analysis.bad_ratio*100:.0f}%)")
    print()

    # 통계
    print("=== 통계 ===")
    print(f"  평균 MFE: {analysis.avg_mfe*100:.2f}%")
    print(f"  평균 목표: {analysis.avg_target*100:.2f}%")
    print(f"  평균 달성률: {analysis.avg_ratio*100:.0f}%")
    print()

    # 인사이트
    print("=== Phase 4 인사이트 ===")
    for insight in analysis.get_insights():
        print(f"  {insight}")
    print()

    # RSI 구간별 분석
    print("=== RSI 구간별 TIMEOUT ===")
    rsi_analysis = analyze_timeout_by_rsi(trades)
    for bucket, stats in rsi_analysis.items():
        if stats["count"] > 0:
            print(f"  {bucket}: n={stats['count']}, avgMFE={stats['avg_mfe']*100:.2f}%")


def main():
    parser = argparse.ArgumentParser(description="Phase 4 준비 상태 점검")
    parser.add_argument("--regime", action="store_true", help="시장 레짐 분석")
    parser.add_argument("--timeout", action="store_true", help="TIMEOUT 분석")
    parser.add_argument("--check", action="store_true", help="체크리스트만")
    parser.add_argument("--all", action="store_true", help="전체 실행 (기본)")

    args = parser.parse_args()

    # 🔴 무엇을 읽고 있는지 먼저 밝힌다 — 빈/낡은 데이터로 "이상 없음"을 내면 안 된다
    sys.path.insert(0, SCRIPTS_DIR)
    from data_source import report_lines
    print("\n── 데이터 출처 ──")
    for _ln in report_lines(os.path.join(PROJECT_ROOT, ARCHIVE_DIR)):
        print(_ln)

    # 아무 옵션도 없으면 전체 실행
    run_all = args.all or not (args.regime or args.timeout or args.check)

    print(f"\n📅 {datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S')} KST")

    if run_all or args.check:
        check_phase4_readiness()

    if run_all or args.regime:
        run_regime_analysis()

    if run_all or args.timeout:
        run_timeout_analysis()


if __name__ == "__main__":
    main()
