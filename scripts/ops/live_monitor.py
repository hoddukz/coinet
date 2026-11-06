# Tag: temp (Phase 4 시작 전까지 임시 사용)
# Path: /Users/hodduk/Documents/git/coinet/scripts/live_monitor.py
"""
Phase 3B LIVE 모니터링 스크립트

사용법:
    python scripts/live_monitor.py --daily       # 일일 리포트 (텔레그램)
    python scripts/live_monitor.py --check-risk  # 위험 신호 감지
    python scripts/live_monitor.py --phase4      # Phase 4 분석 (30건 이상)
    python scripts/live_monitor.py --all         # 전부 실행
"""

import os
import sys
import json
import argparse
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional

# 🔴 2026-10-11: dirname 2번이면 `scripts/`를 가리킨다 (이 파일은 scripts/<하위>/에 있다).
# 그래서 `src` import가 깨지고 archive 경로가 `scripts/archive`를 가리켰다.
# 파일이 하위 디렉터리로 옮겨질 때 깊이를 안 고친 탓이다. (CLEANUP-R02-BACKLOG §9)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")
sys.path.insert(0, PROJECT_ROOT)

# .env 로드
ENV_FILE = os.path.join(PROJECT_ROOT, ".env")
if os.path.exists(ENV_FILE):
    with open(ENV_FILE, "r") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value

# 경로 설정
ARCHIVE_DIR = os.getenv("ARCHIVE_DIR", "archive")
STATE_DIR = os.path.join(ARCHIVE_DIR, "state")
DB_DIR = os.path.join(ARCHIVE_DIR, "db")
LOGS_DIR = os.path.join(ARCHIVE_DIR, "logs")

GUARDRAIL_FILE = os.path.join(STATE_DIR, "short_guardrail_state.json")
HISTORY_FILE = os.path.join(DB_DIR, "position_history.json")
MONITOR_LOG_FILE = os.path.join(LOGS_DIR, "live_monitor.log")

KST = timezone(timedelta(hours=9))


def log_to_file(message: str):
    """로그 파일에 기록"""
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        timestamp = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
        with open(MONITOR_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n[{timestamp}]\n{message}\n")
    except Exception as e:
        print(f"[WARN] 로그 파일 기록 실패: {e}")


def load_json(path: str) -> dict:
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[ERROR] {path} 로드 실패: {e}")
    return {}


def send_telegram(message: str):
    """텔레그램 메시지 발송"""
    try:
        from src.utils.telegram_bot import TelegramNotifier
        notifier = TelegramNotifier()
        if notifier.enabled:
            notifier.send_message(message)
            print("[OK] 텔레그램 발송 완료")
        else:
            print("[SKIP] 텔레그램 비활성화")
            print(message)
    except Exception as e:
        print(f"[ERROR] 텔레그램 발송 실패: {e}")
        print(message)


def get_today_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def get_today_records(records: List[dict]) -> List[dict]:
    """오늘 청산된 거래만 필터"""
    today = get_today_str()
    return [r for r in records if r.get("exit_time", "").startswith(today)]


# =============================================================================
# 1) 일일 리포트
# =============================================================================
def daily_report():
    """일일 리포트: 가드레일 상태 + 당일 거래 요약"""
    print("\n" + "=" * 50)
    print("📊 LIVE 일일 리포트")
    print("=" * 50)

    lines = []
    lines.append(f"📅 {get_today_str()} 일일 리포트\n")

    # 가드레일 상태
    guardrail = load_json(GUARDRAIL_FILE)
    today = get_today_str()
    week = datetime.now(KST).strftime("%Y-W%W")

    daily_pnl = guardrail.get("daily_pnl", {}).get(today, 0)
    weekly_pnl = guardrail.get("weekly_pnl", {}).get(week, 0)
    daily_trades = guardrail.get("daily_trades", {}).get(today, 0)
    consecutive_sl = guardrail.get("consecutive_sl", 0)
    sl_cooldown = guardrail.get("sl_cooldown_until")

    lines.append("🛡️ 가드레일 상태:")
    lines.append(f"  일 손익: {daily_pnl:+,.0f}원")
    lines.append(f"  주 손익: {weekly_pnl:+,.0f}원")
    lines.append(f"  일 거래: {daily_trades}/2")
    lines.append(f"  연속 SL: {consecutive_sl}/2")

    if sl_cooldown:
        lines.append(f"  ⚠️ 쿨다운: {sl_cooldown}")
    else:
        lines.append("  ✅ 거래 가능")

    # 당일 거래
    history = load_json(HISTORY_FILE)
    records = history.get("records", [])
    today_records = get_today_records(records)

    lines.append(f"\n📈 당일 거래: {len(today_records)}건")

    if today_records:
        for r in today_records[-3:]:  # 최근 3건만
            exit_reason = r.get("exit_reason", "?")
            pnl = r.get("pnl", 0)
            mfe = r.get("mfe_pct", 0) or 0
            target_tp = r.get("target_tp_pct", 0) or 0
            entry_rsi = r.get("entry_rsi")

            rsi_str = f"{entry_rsi:.1f}" if entry_rsi else "N/A"
            lines.append(f"  • {exit_reason}: {pnl:+,.0f}원 (MFE:{mfe*100:.1f}%, TP:{target_tp*100:.1f}%, RSI:{rsi_str})")

    # 데이터 품질 체크
    lines.append("\n🔍 데이터 품질:")
    if today_records:
        has_rsi = sum(1 for r in today_records if r.get("entry_rsi") is not None)
        has_mfe = sum(1 for r in today_records if r.get("mfe_pct") is not None)
        lines.append(f"  entry_rsi 기록: {has_rsi}/{len(today_records)}")
        lines.append(f"  mfe_pct 기록: {has_mfe}/{len(today_records)}")
    else:
        lines.append("  (당일 거래 없음)")

    message = "\n".join(lines)
    print(message)
    log_to_file(message)
    send_telegram(message)


# =============================================================================
# 2) 위험 신호 감지
# =============================================================================
def check_risk():
    """위험 신호 감지"""
    print("\n" + "=" * 50)
    print("⚠️ 위험 신호 감지")
    print("=" * 50)

    alerts = []

    # 1) 가드레일 파일 존재 확인
    if not os.path.exists(GUARDRAIL_FILE):
        alerts.append("❌ guardrail_state.json 없음")

    # 2) 히스토리 파일 갱신 확인
    if os.path.exists(HISTORY_FILE):
        mtime = os.path.getmtime(HISTORY_FILE)
        last_update = datetime.fromtimestamp(mtime)
        hours_ago = (datetime.now() - last_update).total_seconds() / 3600
        if hours_ago > 24:
            alerts.append(f"⚠️ position_history.json {hours_ago:.0f}시간 전 갱신")
    else:
        alerts.append("❌ position_history.json 없음")

    # 3) 최근 거래에서 이상 패턴 확인
    history = load_json(HISTORY_FILE)
    records = history.get("records", [])

    if len(records) >= 2:
        # 연속 LIMIT_TP 실패 체크 (2회 연속 TIMEOUT이면서 MFE >= target의 80%)
        recent = records[-5:]
        timeout_with_high_mfe = 0
        for r in recent:
            if r.get("exit_reason") == "timeout":
                mfe = r.get("mfe_pct", 0) or 0
                target = r.get("target_tp_pct", 0) or 0
                if target > 0 and mfe >= target * 0.8:
                    timeout_with_high_mfe += 1

        if timeout_with_high_mfe >= 2:
            alerts.append(f"⚠️ TIMEOUT+고MFE {timeout_with_high_mfe}건 (체결 문제 의심)")

        # expected_gain_pct 비정상 체크
        low_tp_count = 0
        for r in recent:
            tp = r.get("target_tp_pct", 0) or 0
            if 0 < tp < 0.01:  # 1% 미만
                low_tp_count += 1

        if low_tp_count >= 2:
            alerts.append(f"⚠️ target_tp < 1% 거래 {low_tp_count}건 (AI TP 비정상)")

    # 결과 출력
    if alerts:
        message = "🚨 LIVE 위험 신호 감지\n\n" + "\n".join(alerts)
        print(message)
        log_to_file(message)
        send_telegram(message)
        return False
    else:
        message = "✅ 위험 신호 없음"
        print(message)
        log_to_file(message)
        return True


# =============================================================================
# 3) Phase 4 분석
# =============================================================================
def phase4_analysis():
    """Phase 4 분석 (30건 이상)"""
    print("\n" + "=" * 50)
    print("📊 Phase 4 분석")
    print("=" * 50)

    history = load_json(HISTORY_FILE)
    records = history.get("records", [])

    # P1-623: 청산된 거래만 필터 (BUY 이벤트/미청산 레코드 제외)
    records = [r for r in records if r.get("exit_reason") and r.get("exit_time")]

    # SHORT만 필터
    short_records = [r for r in records if r.get("track") == "SHORT"]

    print(f"총 SHORT 거래: {len(short_records)}건 (청산 완료만)")

    if len(short_records) < 30:
        print(f"⚠️ 30건 미만 - 분석 보류 ({len(short_records)}/30)")
        return

    lines = []
    lines.append(f"📊 Phase 4 분석 ({len(short_records)}건)\n")

    # Q1. AI 목표 TP 분포
    tp_values = [r.get("target_tp_pct", 0) or 0 for r in short_records if r.get("target_tp_pct")]
    if tp_values:
        import statistics
        avg_tp = statistics.mean(tp_values) * 100
        median_tp = statistics.median(tp_values) * 100
        min_tp = min(tp_values) * 100
        lines.append("📈 Q1. AI 목표 TP 분포:")
        lines.append(f"  평균: {avg_tp:.2f}%")
        lines.append(f"  중앙: {median_tp:.2f}%")
        lines.append(f"  최소: {min_tp:.2f}%")

    # Q2. TIMEOUT 분석
    timeout_records = [r for r in short_records if r.get("exit_reason") == "timeout"]
    lines.append(f"\n⏱️ Q2. TIMEOUT 분석: {len(timeout_records)}건 ({len(timeout_records)/len(short_records)*100:.0f}%)")

    if timeout_records:
        mfe_reached = 0
        mfe_not_reached = 0
        for r in timeout_records:
            mfe = r.get("mfe_pct", 0) or 0
            target = r.get("target_tp_pct", 0) or 0
            if target > 0 and mfe >= target:
                mfe_reached += 1
            else:
                mfe_not_reached += 1

        lines.append(f"  MFE >= TP (체결 문제): {mfe_reached}건")
        lines.append(f"  MFE < TP (목표 미도달): {mfe_not_reached}건")

    # Q3. SL 패턴
    sl_records = [r for r in short_records if r.get("exit_reason") == "stop_loss"]
    lines.append(f"\n🛑 Q3. SL 패턴: {len(sl_records)}건 ({len(sl_records)/len(short_records)*100:.0f}%)")

    if sl_records:
        sl_rsi = [r.get("entry_rsi", 0) or 0 for r in sl_records if r.get("entry_rsi")]
        if sl_rsi:
            avg_sl_rsi = sum(sl_rsi) / len(sl_rsi)
            lines.append(f"  SL 진입 평균 RSI: {avg_sl_rsi:.1f}")

    # 청산 사유 분포
    lines.append("\n📋 청산 사유 분포:")
    reason_counts = {}
    for r in short_records:
        reason = r.get("exit_reason", "unknown")
        reason_counts[reason] = reason_counts.get(reason, 0) + 1

    for reason, count in sorted(reason_counts.items(), key=lambda x: -x[1]):
        pct = count / len(short_records) * 100
        lines.append(f"  {reason}: {count}건 ({pct:.0f}%)")

    message = "\n".join(lines)
    print(message)
    log_to_file(message)
    send_telegram(message)


# =============================================================================
# Main
# =============================================================================
def main():
    parser = argparse.ArgumentParser(description="LIVE 모니터링")
    parser.add_argument("--daily", action="store_true", help="일일 리포트")
    parser.add_argument("--check-risk", action="store_true", help="위험 신호 감지")
    parser.add_argument("--phase4", action="store_true", help="Phase 4 분석")
    parser.add_argument("--all", action="store_true", help="전부 실행")

    args = parser.parse_args()

    # 🔴 무엇을 읽고 있는지 먼저 밝힌다. 2026-10-11에 이 도구는 레코드 1건짜리
    #    아카이브를 읽고 "✅ 위험 신호 없음"을 보고했다 — 가장 나쁜 종류의 통과다.
    sys.path.insert(0, SCRIPTS_DIR)
    from data_source import report_lines
    print("\n── 데이터 출처 ──")
    for _ln in report_lines(ARCHIVE_DIR):
        print(_ln)

    if args.all or args.daily:
        daily_report()

    if args.all or args.check_risk:
        check_risk()

    if args.all or args.phase4:
        phase4_analysis()

    if not (args.daily or args.check_risk or args.phase4 or args.all):
        parser.print_help()


if __name__ == "__main__":
    main()
