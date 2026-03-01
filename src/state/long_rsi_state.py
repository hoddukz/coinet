# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/long_rsi_state.py

"""
Phase 1: LONG RSI ARMED 상태 관리

목적:
- RSI 2단계 트리거 구현
- RSI <= 35 → ARMED (관찰 시작)
- RSI > cross_level(36) → 진입 허용
- 24시간 TTL 또는 RSI > 50 시 자동 초기화

사용법:
    from src.state.long_rsi_state import (
        set_armed, check_armed, clear_armed, is_armed
    )

    # RSI 과매도 감지 시
    if current_rsi <= 35:
        set_armed(symbol, current_rsi)

    # 진입 조건 체크
    can_enter, reason = check_armed(symbol, current_rsi)
    if can_enter:
        # 진입 실행

환경변수:
    LONG_RSI_ARM_TTL_HOURS: ARMED 유효기간 (기본: 24)
    LONG_RSI_CROSS_LEVEL: 돌파 확인 레벨 (기본: 36)
"""

import os
import json
from datetime import datetime, timedelta
from typing import Tuple, Optional, Dict

from src.paths import get_state_path


# 상태 파일 경로
STATE_FILE = get_state_path("long_rsi_armed.json")


def _load_all_states() -> Dict[str, dict]:
    """모든 ARMED 상태 로드"""
    try:
        if not os.path.exists(STATE_FILE):
            return {}
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[LONG_RSI] load_error error={e}")
        return {}


def _save_all_states(states: Dict[str, dict]) -> bool:
    """모든 ARMED 상태 저장"""
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(states, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[LONG_RSI] save_error error={e}")
        return False


def set_armed(symbol: str, rsi: float) -> bool:
    """
    ARMED 상태 설정

    Args:
        symbol: 심볼 (예: KRW-BTC)
        rsi: 현재 RSI 값

    Returns:
        bool: 성공 여부
    """
    states = _load_all_states()

    # 이미 ARMED 상태면 업데이트하지 않음 (최초 감지 시점 유지)
    if symbol in states:
        print(f"[LONG_RSI] ARMED already_set symbol={symbol}")
        return True

    states[symbol] = {
        "armed_at": datetime.now().isoformat(),
        "armed_rsi": rsi,
    }

    success = _save_all_states(states)

    if success:
        print(f"[LONG_RSI] ARMED set symbol={symbol} rsi={rsi:.1f}")

    return success


def clear_armed(symbol: str, reason: str = "") -> bool:
    """
    ARMED 상태 해제

    Args:
        symbol: 심볼
        reason: 해제 사유 (로그용)

    Returns:
        bool: 성공 여부
    """
    states = _load_all_states()

    if symbol not in states:
        return True

    del states[symbol]
    success = _save_all_states(states)

    if success:
        reason_str = f" reason={reason}" if reason else ""
        print(f"[LONG_RSI] ARMED cleared symbol={symbol}{reason_str}")

    return success


def is_armed(symbol: str) -> bool:
    """ARMED 상태 여부 확인 (TTL 체크 없이)"""
    states = _load_all_states()
    return symbol in states


def check_armed(symbol: str, current_rsi: float) -> Tuple[bool, str]:
    """
    ARMED 상태 체크 및 진입 가능 여부 판단

    Args:
        symbol: 심볼
        current_rsi: 현재 RSI 값

    Returns:
        (can_enter, reason): 진입 가능 여부와 사유
    """
    states = _load_all_states()

    # ARMED 상태가 아니면
    if symbol not in states:
        return False, "not_armed"

    state = states[symbol]
    armed_at_str = state.get("armed_at", "")
    armed_rsi = state.get("armed_rsi", 0)

    # 환경변수에서 설정 로드
    ttl_hours = int(os.getenv("LONG_RSI_ARM_TTL_HOURS", "24"))
    cross_level = int(os.getenv("LONG_RSI_CROSS_LEVEL", "36"))

    # 1. TTL 만료 체크
    try:
        armed_at = datetime.fromisoformat(armed_at_str)
        elapsed = datetime.now() - armed_at

        if elapsed > timedelta(hours=ttl_hours):
            clear_armed(symbol, reason="ttl_expired")
            print(f"[LONG_RSI] ARMED expired symbol={symbol} elapsed={elapsed}")
            return False, "armed_expired"
    except Exception as e:
        print(f"[LONG_RSI] ttl_check_error symbol={symbol} error={e}")
        clear_armed(symbol, reason="invalid_timestamp")
        return False, "invalid_armed_state"

    # 2. RSI > 50 시 자동 초기화 (모멘텀 소멸)
    if current_rsi > 50:
        clear_armed(symbol, reason="momentum_lost")
        print(f"[LONG_RSI] ARMED reset symbol={symbol} rsi={current_rsi:.1f} > 50 (momentum_lost)")
        return False, "momentum_lost"

    # 3. 상향 돌파 확인 (버퍼 적용)
    if current_rsi > cross_level:
        elapsed_min = int(elapsed.total_seconds() / 60)
        print(
            f"[LONG_RSI] ARMED cross_confirmed symbol={symbol} "
            f"rsi={current_rsi:.1f} > {cross_level} "
            f"armed_rsi={armed_rsi:.1f} elapsed={elapsed_min}m"
        )
        # 진입 가능 - ARMED 상태는 유지 (진입 후 별도로 clear 필요)
        return True, "cross_confirmed"

    # 4. 아직 돌파 대기 중
    elapsed_min = int(elapsed.total_seconds() / 60)
    return False, f"waiting_cross (rsi={current_rsi:.1f}, target>{cross_level}, elapsed={elapsed_min}m)"


def get_armed_info(symbol: str) -> Optional[dict]:
    """ARMED 상태 정보 반환"""
    states = _load_all_states()

    if symbol not in states:
        return None

    state = states[symbol]
    armed_at_str = state.get("armed_at", "")

    try:
        armed_at = datetime.fromisoformat(armed_at_str)
        elapsed = datetime.now() - armed_at
        elapsed_min = int(elapsed.total_seconds() / 60)
    except Exception:
        elapsed_min = 0

    ttl_hours = int(os.getenv("LONG_RSI_ARM_TTL_HOURS", "24"))
    cross_level = int(os.getenv("LONG_RSI_CROSS_LEVEL", "36"))

    return {
        "symbol": symbol,
        "armed_at": armed_at_str,
        "armed_rsi": state.get("armed_rsi", 0),
        "elapsed_min": elapsed_min,
        "ttl_hours": ttl_hours,
        "cross_level": cross_level,
        "remaining_min": max(0, ttl_hours * 60 - elapsed_min),
    }


def get_all_armed() -> Dict[str, dict]:
    """모든 ARMED 상태 반환"""
    states = _load_all_states()
    result = {}

    for symbol, state in states.items():
        info = get_armed_info(symbol)
        if info:
            result[symbol] = info

    return result
