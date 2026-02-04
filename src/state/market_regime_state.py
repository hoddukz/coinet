# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/market_regime_state.py
"""
Phase 4: 시장 레짐 상태 관리

레짐 감지기 결과를 저장하고, 엔진에서 참조할 수 있게 함.
DEFENSE_MODE (기본) / ATTACK_ALLOWED 상태를 관리.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

STATE_FILE = "archive/state/market_regime_state.json"
KST = timezone(timedelta(hours=9))


def _load_state() -> dict:
    """상태 파일 로드"""
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[REGIME_STATE][WARN] load failed: {e}")
        return {}


def _save_state(state: dict):
    """상태 파일 저장"""
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[REGIME_STATE][ERROR] save failed: {e}")


def update_regime(
    allowed: bool,
    reason: str,
    metrics: dict,
) -> dict:
    """
    레짐 상태 업데이트

    Args:
        allowed: 공격 허가 여부
        reason: 판단 사유
        metrics: 지표 딕셔너리 (limit_tp_ratio, timeout_avg_mfe, sl_ratio, be_ratio)

    Returns:
        저장된 상태
    """
    now = datetime.now(KST)

    state = {
        "regime": "ATTACK" if allowed else "DEFENSE",
        "allowed": allowed,
        "reason": reason,
        "metrics": metrics,
        "updated_at": now.isoformat(),
    }

    _save_state(state)
    print(f"[REGIME_STATE] updated regime={state['regime']} reason={reason}")

    return state


def get_current_regime() -> Tuple[str, bool, dict]:
    """
    현재 레짐 상태 조회

    Returns:
        Tuple[str, bool, dict]: (regime, allowed, metrics)
        - regime: "DEFENSE" 또는 "ATTACK"
        - allowed: 공격 허가 여부
        - metrics: 지표 딕셔너리
    """
    state = _load_state()

    if not state:
        # 상태 없으면 기본 DEFENSE
        return "DEFENSE", False, {}

    regime = state.get("regime", "DEFENSE")
    allowed = state.get("allowed", False)
    metrics = state.get("metrics", {})

    return regime, allowed, metrics


def is_attack_allowed() -> bool:
    """공격모드 허가 여부 (단순 조회)"""
    _, allowed, _ = get_current_regime()
    return allowed


def get_regime_summary() -> str:
    """레짐 상태 1줄 요약"""
    state = _load_state()
    if not state:
        return "[REGIME] DEFENSE (no data)"

    regime = state.get("regime", "DEFENSE")
    reason = state.get("reason", "")
    metrics = state.get("metrics", {})

    tp = metrics.get("limit_tp_ratio", 0) * 100
    sl = metrics.get("sl_ratio", 0) * 100
    mfe = metrics.get("timeout_avg_mfe", 0) * 100

    return f"[REGIME] {regime} | TP:{tp:.1f}% SL:{sl:.1f}% TO_MFE:{mfe:.2f}% | {reason}"
