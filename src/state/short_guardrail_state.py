# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/short_guardrail_state.py
"""
Phase 3B LIVE: SHORT 가드레일 상태 관리

목적: 전략 로직 보호가 아닌, 실험 보호를 위한 운영 가드

가드레일:
  - 일 손실 한도: -1.0%
  - 주 손실 한도: -3.0%
  - 연속 SL 2회 → 24시간 중지
  - 하루 최대 거래 수: 2회
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from src.paths import get_state_path

# 타임존: Asia/Seoul (UTC+9)
KST = timezone(timedelta(hours=9))

# 상태 파일 경로
GUARDRAIL_FILE = get_state_path("short_guardrail_state.json")

# 가드레일 설정
DAILY_LOSS_LIMIT_PCT = -0.01      # 일 손실 한도 -1%
WEEKLY_LOSS_LIMIT_PCT = -0.03    # 주 손실 한도 -3%
CONSECUTIVE_SL_LIMIT = 2          # 연속 SL 한도
SL_COOLDOWN_HOURS = 24            # SL 쿨다운 (시간)
DAILY_TRADE_LIMIT = int(os.getenv("SHORT_DAILY_TRADE_LIMIT", "5"))  # 하루 최대 거래 수


def _get_today_key() -> str:
    """오늘 날짜 키 (YYYY-MM-DD)"""
    return datetime.now(KST).strftime("%Y-%m-%d")


def _get_week_key() -> str:
    """이번 주 키 (YYYY-WNN)"""
    return datetime.now(KST).strftime("%Y-W%W")


def _load_state() -> dict:
    """가드레일 상태 로드"""
    try:
        if os.path.exists(GUARDRAIL_FILE):
            with open(GUARDRAIL_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[SHORT_GUARDRAIL] load failed error={e}")
    return {}


def _cleanup_old_keys(data: dict, max_days: int = 7):
    """오래된 날짜 키 정리 (최근 max_days일치만 유지)"""
    today = datetime.now(KST)
    cutoff = (today - timedelta(days=max_days)).strftime("%Y-%m-%d")

    for dict_key in ("daily_pnl", "daily_trades"):
        if dict_key in data and isinstance(data[dict_key], dict):
            old_keys = [k for k in data[dict_key] if k < cutoff]
            for k in old_keys:
                del data[dict_key][k]

    # weekly_pnl: 최근 2주치만 유지
    if "weekly_pnl" in data and isinstance(data["weekly_pnl"], dict):
        current_week = today.strftime("%Y-W%W")
        last_week = (today - timedelta(weeks=1)).strftime("%Y-W%W")
        keep = {current_week, last_week}
        old_weeks = [k for k in data["weekly_pnl"] if k not in keep]
        for k in old_weeks:
            del data["weekly_pnl"][k]


def _save_state(data: dict) -> bool:
    """가드레일 상태 저장 (오래된 키 정리 포함)"""
    try:
        _cleanup_old_keys(data)
        data["last_update"] = datetime.now(KST).isoformat()
        with open(GUARDRAIL_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[SHORT_GUARDRAIL] save failed error={e}")
        return False


def check_guardrails(capital: float = 10_000_000) -> Tuple[bool, str]:
    """
    가드레일 체크 (진입 전 호출)

    Args:
        capital: 기준 자본금 (손실% 계산용)

    Returns:
        Tuple[bool, str]: (통과 여부, 차단 사유)
    """
    state = _load_state()
    today = _get_today_key()
    week = _get_week_key()

    # 1) 일일 손실 한도 체크
    daily_pnl = state.get("daily_pnl", {}).get(today, 0)
    daily_pct = daily_pnl / capital if capital > 0 else 0
    if daily_pct <= DAILY_LOSS_LIMIT_PCT:
        reason = f"daily_loss_limit: {daily_pct*100:.2f}% <= {DAILY_LOSS_LIMIT_PCT*100:.1f}%"
        print(f"[SHORT_GUARDRAIL] BLOCKED {reason}")
        return False, reason

    # 2) 주간 손실 한도 체크
    weekly_pnl = state.get("weekly_pnl", {}).get(week, 0)
    weekly_pct = weekly_pnl / capital if capital > 0 else 0
    if weekly_pct <= WEEKLY_LOSS_LIMIT_PCT:
        reason = f"weekly_loss_limit: {weekly_pct*100:.2f}% <= {WEEKLY_LOSS_LIMIT_PCT*100:.1f}%"
        print(f"[SHORT_GUARDRAIL] BLOCKED {reason}")
        return False, reason

    # 3) 연속 SL 쿨다운 체크
    consecutive_sl = state.get("consecutive_sl", 0)
    sl_cooldown_until = state.get("sl_cooldown_until")
    if sl_cooldown_until:
        cooldown_time = datetime.fromisoformat(sl_cooldown_until)
        # naive datetime이면 KST로 간주
        if cooldown_time.tzinfo is None:
            cooldown_time = cooldown_time.replace(tzinfo=KST)
        if datetime.now(KST) < cooldown_time:
            remaining = (cooldown_time - datetime.now(KST)).total_seconds() / 3600
            reason = f"sl_cooldown: {remaining:.1f}h remaining (consecutive_sl={consecutive_sl})"
            print(f"[SHORT_GUARDRAIL] BLOCKED {reason}")
            return False, reason

    # 4) 일일 거래 수 한도 체크
    daily_trades = state.get("daily_trades", {}).get(today, 0)
    if daily_trades >= DAILY_TRADE_LIMIT:
        reason = f"daily_trade_limit: {daily_trades} >= {DAILY_TRADE_LIMIT}"
        print(f"[SHORT_GUARDRAIL] BLOCKED {reason}")
        return False, reason

    print(f"[SHORT_GUARDRAIL] PASSED daily_pnl={daily_pct*100:.2f}% weekly_pnl={weekly_pct*100:.2f}% trades={daily_trades}/{DAILY_TRADE_LIMIT}")
    return True, "ok"


def record_trade_result(
    pnl: float,
    exit_reason: str,
    capital: float = 10_000_000,
) -> dict:
    """
    거래 결과 기록 (청산 후 호출)

    Args:
        pnl: 손익 (원화)
        exit_reason: 청산 사유 (stop_loss, take_profit, etc.)
        capital: 기준 자본금

    Returns:
        dict: 업데이트된 가드레일 상태
    """
    state = _load_state()
    today = _get_today_key()
    week = _get_week_key()

    # 일일 손익 누적
    if "daily_pnl" not in state:
        state["daily_pnl"] = {}
    state["daily_pnl"][today] = state["daily_pnl"].get(today, 0) + pnl

    # 주간 손익 누적
    if "weekly_pnl" not in state:
        state["weekly_pnl"] = {}
    state["weekly_pnl"][week] = state["weekly_pnl"].get(week, 0) + pnl

    # 일일 거래 수 증가
    if "daily_trades" not in state:
        state["daily_trades"] = {}
    state["daily_trades"][today] = state["daily_trades"].get(today, 0) + 1

    # 연속 SL 처리
    if exit_reason == "stop_loss":
        state["consecutive_sl"] = state.get("consecutive_sl", 0) + 1

        # 연속 SL 한도 도달 시 쿨다운 설정
        if state["consecutive_sl"] >= CONSECUTIVE_SL_LIMIT:
            cooldown_until = datetime.now(KST) + timedelta(hours=SL_COOLDOWN_HOURS)
            state["sl_cooldown_until"] = cooldown_until.isoformat()
            print(f"[SHORT_GUARDRAIL] SL_COOLDOWN_SET consecutive={state['consecutive_sl']} until={cooldown_until.isoformat()}")
    else:
        # SL이 아니면 연속 카운트 리셋
        state["consecutive_sl"] = 0
        state["sl_cooldown_until"] = None

    _save_state(state)

    daily_pct = state["daily_pnl"][today] / capital * 100 if capital > 0 else 0
    weekly_pct = state["weekly_pnl"][week] / capital * 100 if capital > 0 else 0
    print(f"[SHORT_GUARDRAIL] RECORDED pnl={pnl:,.0f} daily={daily_pct:.2f}% weekly={weekly_pct:.2f}% trades={state['daily_trades'][today]}")

    return state


def record_entry() -> bool:
    """
    진입 기록 (거래 수 카운트용, 진입 직후 호출)

    Returns:
        bool: 성공 여부
    """
    state = _load_state()
    today = _get_today_key()

    if "daily_trades" not in state:
        state["daily_trades"] = {}
    state["daily_trades"][today] = state["daily_trades"].get(today, 0) + 1

    _save_state(state)
    print(f"[SHORT_GUARDRAIL] ENTRY_RECORDED trades_today={state['daily_trades'][today]}")
    return True


def get_status() -> dict:
    """현재 가드레일 상태 조회"""
    state = _load_state()
    today = _get_today_key()
    week = _get_week_key()

    return {
        "daily_pnl": state.get("daily_pnl", {}).get(today, 0),
        "weekly_pnl": state.get("weekly_pnl", {}).get(week, 0),
        "daily_trades": state.get("daily_trades", {}).get(today, 0),
        "consecutive_sl": state.get("consecutive_sl", 0),
        "sl_cooldown_until": state.get("sl_cooldown_until"),
        "limits": {
            "daily_loss_pct": DAILY_LOSS_LIMIT_PCT,
            "weekly_loss_pct": WEEKLY_LOSS_LIMIT_PCT,
            "consecutive_sl": CONSECUTIVE_SL_LIMIT,
            "daily_trades": DAILY_TRADE_LIMIT,
        }
    }


def reset_daily() -> bool:
    """일일 카운터 리셋 (수동 또는 스케줄러용)"""
    state = _load_state()
    today = _get_today_key()

    if "daily_pnl" in state and today in state["daily_pnl"]:
        del state["daily_pnl"][today]
    if "daily_trades" in state and today in state["daily_trades"]:
        del state["daily_trades"][today]

    _save_state(state)
    print(f"[SHORT_GUARDRAIL] DAILY_RESET {today}")
    return True
