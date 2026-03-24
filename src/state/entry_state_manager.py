# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/entry_state_manager.py
"""
4H 캔들 가드 + 진입 상태 관리

동일 4시간봉에서 같은 심볼 재진입을 방지한다.
main.py에서 분리됨 (Task 2-C-2).
"""

import os
import json
from datetime import datetime, timedelta
from typing import Dict, Tuple, Optional

from src.paths import get_state_path
from src.position_manager import PositionManager

ENTRY_STATE_FILE = get_state_path("entry_state.json")


def get_4h_candle_key(timestamp: datetime = None) -> str:
    """
    현재 4시간봉의 시작 시각을 candle_key로 반환 (P0-103)

    4시간봉은 00:00, 04:00, 08:00, 12:00, 16:00, 20:00 에 시작
    KST 기준으로 계산

    Args:
        timestamp: 기준 시각 (None이면 현재 시각)

    Returns:
        str: 4시간봉 시작 시각 (ISO format, 예: "2025-01-09T12:00:00")
    """
    if timestamp is None:
        timestamp = datetime.now()

    # 4시간 단위로 내림
    hour = timestamp.hour
    candle_start_hour = (hour // 4) * 4

    candle_start = timestamp.replace(
        hour=candle_start_hour,
        minute=0,
        second=0,
        microsecond=0
    )

    return candle_start.isoformat()


def get_4h_candle_end(candle_key: str) -> datetime:
    """
    4시간봉 종료 시각 계산 (P0-103-R01-01)

    Args:
        candle_key: 4시간봉 시작 시각 (ISO format)

    Returns:
        datetime: 4시간봉 종료 시각 (시작 + 4시간)
    """
    candle_start = datetime.fromisoformat(candle_key)
    return candle_start + timedelta(hours=4)


def load_entry_state(auto_cleanup: bool = True) -> Dict:
    """
    진입 상태 파일 로드 (P0-103-R01-01)

    Args:
        auto_cleanup: True면 만료된 항목 자동 삭제

    Returns:
        dict: 심볼별 진입 상태
        예: {"KRW-BTC": {"candle_key": "...", "created_at": "...", "expires_at": "...", "version": 2}}
    """
    if not os.path.exists(ENTRY_STATE_FILE):
        return {}

    try:
        with open(ENTRY_STATE_FILE, 'r') as f:
            state = json.load(f)
    except Exception as e:
        print(f"[EntryGuard] 상태 파일 로드 실패: {e}")
        return {}

    if not auto_cleanup:
        return state

    # P0-103-R01-01: 만료된 항목 자동 삭제
    now = datetime.now()
    expired_symbols = []
    cleaned_state = {}

    for symbol, data in state.items():
        expires_at_str = data.get("expires_at")

        # 구버전 데이터 호환성: expires_at 없으면 즉시 만료 처리
        if not expires_at_str:
            # 구버전: last_entry_candle_key로 expires_at 계산 시도
            old_candle_key = data.get("last_entry_candle_key")
            if old_candle_key:
                try:
                    expires_at = get_4h_candle_end(old_candle_key)
                    expires_at_str = expires_at.isoformat()
                except Exception:
                    expires_at_str = None

            if not expires_at_str:
                print(f"[EntryGuard] 구버전 데이터 만료 처리: {symbol}")
                expired_symbols.append(symbol)
                continue

        # 만료 체크
        try:
            expires_at = datetime.fromisoformat(expires_at_str)
            if now >= expires_at:
                print(f"[EntryGuard] ENTRY_STATE expired -> cleared: {symbol}")
                print(f"  만료 시각: {expires_at_str}")
                print(f"  현재 시각: {now.isoformat()}")
                expired_symbols.append(symbol)
            else:
                # 구버전 데이터 업그레이드 (version 필드가 없으면 v1)
                if data.get("version") is None:
                    old_candle_key = data.get("last_entry_candle_key", "")
                    old_time = data.get("last_entry_time", now.isoformat())
                    upgraded_data = {
                        "candle_key": old_candle_key,
                        "created_at": old_time,
                        "expires_at": expires_at_str,
                        "reason": "SAME_CANDLE",
                        "version": 2,
                    }
                    cleaned_state[symbol] = upgraded_data
                    print(f"[EntryGuard] 구버전 데이터 업그레이드: {symbol}")
                else:
                    cleaned_state[symbol] = data
        except Exception as e:
            print(f"[EntryGuard] 만료 시각 파싱 실패: {symbol}, {e}")
            expired_symbols.append(symbol)

    # 만료/업그레이드된 항목이 있으면 파일 업데이트
    if expired_symbols or state != cleaned_state:
        save_entry_state(cleaned_state)

    return cleaned_state


def save_entry_state(state: Dict):
    """
    진입 상태 파일 저장 (P0-103)

    Args:
        state: 저장할 상태 딕셔너리
    """
    try:
        os.makedirs(os.path.dirname(ENTRY_STATE_FILE), exist_ok=True)
        with open(ENTRY_STATE_FILE, 'w') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[EntryGuard] 상태 파일 저장 실패: {e}")


def can_enter_trade(
    symbol: str,
    position_manager: PositionManager,
) -> Tuple[bool, str, Optional[str]]:
    """
    진입 가능 여부 판단 (P0-103-R01-01)

    두 가지 조건을 확인:
    1. 해당 심볼 포지션이 없어야 함
    2. 동일 4시간봉에서 이미 진입 시도하지 않았어야 함

    Args:
        symbol: 거래 심볼 (예: KRW-BTC)
        position_manager: PositionManager 인스턴스

    Returns:
        tuple: (can_enter: bool, reason: str, candle_key: str)
        - can_enter: True면 진입 가능
        - reason: 차단 사유 (ALREADY_IN_POSITION, SAME_CANDLE, 또는 빈 문자열)
        - candle_key: 현재 4시간봉 키
    """
    timestamp = datetime.now()
    candle_key = get_4h_candle_key(timestamp)

    # 1. 포지션 존재 여부 확인
    if position_manager.has_position(symbol):
        reason = "ALREADY_IN_POSITION"
        print(f"[EntryGuard] 진입 차단: {symbol}")
        print(f"  사유: {reason}")
        print(f"  candle_key: {candle_key}")
        print(f"  timestamp: {timestamp.isoformat()}")
        return False, reason, candle_key

    # 2. 동일 4시간봉 재진입 확인 (만료된 항목은 자동 삭제됨)
    entry_state = load_entry_state()
    if symbol in entry_state:
        data = entry_state[symbol]
        # 신버전: candle_key, 구버전 호환: last_entry_candle_key
        stored_candle_key = data.get("candle_key") or data.get("last_entry_candle_key", "")

        if stored_candle_key == candle_key:
            reason = "SAME_CANDLE"
            expires_at = data.get("expires_at", "N/A")
            created_at = data.get("created_at") or data.get("last_entry_time", "N/A")

            print(f"[EntryGuard] 진입 차단: {symbol}")
            print(f"  사유: {reason}")
            print(f"  candle_key: {candle_key}")
            print(f"  진입 시각: {created_at}")
            print(f"  해제 예정: {expires_at}")
            print(f"  현재 시각: {timestamp.isoformat()}")
            return False, reason, candle_key

    # 진입 가능
    return True, "", candle_key


def record_entry_attempt(symbol: str, candle_key: str, success: bool = True):
    """
    진입 시도 기록 (P0-103-R01-01)

    Args:
        symbol: 거래 심볼
        candle_key: 4시간봉 키
        success: 진입 성공 여부 (True면 기록, False면 재시도 허용을 위해 기록 안함)
    """
    if not success:
        # 진입 실패 시 재시도 허용 (candle_key 기록 안함)
        print(f"[EntryGuard] 진입 실패 - 재시도 허용: {symbol}")
        return

    timestamp = datetime.now()
    expires_at = get_4h_candle_end(candle_key)

    # auto_cleanup=False로 로드 (기록 직전이므로 클린업 불필요)
    entry_state = load_entry_state(auto_cleanup=False)

    entry_state[symbol] = {
        "candle_key": candle_key,
        "created_at": timestamp.isoformat(),
        "expires_at": expires_at.isoformat(),
        "reason": "SAME_CANDLE",
        "version": 2,
    }

    save_entry_state(entry_state)
    print(f"[EntryGuard] 진입 기록: {symbol}")
    print(f"  candle_key: {candle_key}")
    print(f"  해제 예정: {expires_at.isoformat()}")
