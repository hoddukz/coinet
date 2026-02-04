# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/timeout_block_state.py
"""
Phase 4: TIMEOUT 기반 심볼 쿨다운 상태 관리

BAD_ENTRY TIMEOUT 발생 시 해당 심볼에 시간 기반 쿨다운을 적용한다.
PARTIAL/MISS_BY_TIME은 차단하지 않고 통계만 기록한다.

상태 파일: archive/state/timeout_block_state.json
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple

STATE_FILE = "archive/state/timeout_block_state.json"


def _load_state() -> dict:
    """상태 파일 로드"""
    if not os.path.exists(STATE_FILE):
        return {"version": 1, "symbols": {}}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[TIMEOUT_BLOCK][WARN] load failed: {e}")
        return {"version": 1, "symbols": {}}


def _save_state(state: dict):
    """상태 파일 저장"""
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[TIMEOUT_BLOCK][ERROR] save failed: {e}")


def is_symbol_in_cooldown(symbol: str) -> Tuple[bool, str]:
    """
    심볼이 쿨다운 상태인지 확인

    Returns:
        Tuple[bool, str]: (쿨다운 여부, 남은 시간 문자열)
    """
    state = _load_state()
    symbols = state.get("symbols", {})

    # 심볼 정규화: KRW-BTC → BTC
    base_symbol = symbol.split("-")[-1].upper()

    # 전체 심볼 형식도 체크 (KRW-BTC)
    for key in [symbol, base_symbol, f"KRW-{base_symbol}"]:
        if key in symbols:
            data = symbols[key]
            cooldown_until = data.get("cooldown_until")
            if cooldown_until:
                try:
                    until_dt = datetime.fromisoformat(cooldown_until)
                    if datetime.now() < until_dt:
                        remaining = until_dt - datetime.now()
                        remaining_min = remaining.total_seconds() / 60
                        return True, f"{remaining_min:.0f}m"
                except Exception:
                    pass

    return False, ""


def set_symbol_cooldown(symbol: str, hours: float = 2.0):
    """
    심볼에 쿨다운 설정 (BAD_ENTRY 발생 시)

    Args:
        symbol: 심볼 (KRW-BTC 또는 BTC)
        hours: 쿨다운 시간 (기본 2시간)
    """
    state = _load_state()
    symbols = state.get("symbols", {})

    # 심볼 정규화
    base_symbol = symbol.split("-")[-1].upper()
    key = f"KRW-{base_symbol}"

    now = datetime.now()
    cooldown_until = now + timedelta(hours=hours)

    if key not in symbols:
        symbols[key] = {}

    symbols[key]["cooldown_until"] = cooldown_until.isoformat()

    # 24시간 내 BAD_ENTRY 카운트 증가
    count_24h = symbols[key].get("bad_entry_count_24h", 0)
    last_reset = symbols[key].get("count_reset_time")

    # 24시간 지났으면 카운트 리셋
    if last_reset:
        try:
            reset_dt = datetime.fromisoformat(last_reset)
            if (now - reset_dt).total_seconds() > 86400:  # 24시간
                count_24h = 0
        except Exception:
            count_24h = 0

    symbols[key]["bad_entry_count_24h"] = count_24h + 1
    symbols[key]["count_reset_time"] = now.isoformat()
    symbols[key]["last_bad_entry"] = now.isoformat()

    state["symbols"] = symbols
    _save_state(state)

    print(f"[TIMEOUT_BLOCK] set_cooldown symbol={key} until={cooldown_until.strftime('%H:%M')} count_24h={count_24h + 1}")


def record_partial(symbol: str):
    """PARTIAL 발생 기록 (차단 없음, 통계만)"""
    state = _load_state()
    symbols = state.get("symbols", {})

    base_symbol = symbol.split("-")[-1].upper()
    key = f"KRW-{base_symbol}"

    if key not in symbols:
        symbols[key] = {}

    partial_count = symbols[key].get("partial_count_24h", 0) + 1
    symbols[key]["partial_count_24h"] = partial_count
    symbols[key]["last_partial"] = datetime.now().isoformat()

    state["symbols"] = symbols
    _save_state(state)

    print(f"[TIMEOUT_BLOCK] record_partial symbol={key} count_24h={partial_count}")


def record_miss_by_time(symbol: str):
    """MISS_BY_TIME 발생 기록 (차단 없음, 통계만)"""
    state = _load_state()
    symbols = state.get("symbols", {})

    base_symbol = symbol.split("-")[-1].upper()
    key = f"KRW-{base_symbol}"

    if key not in symbols:
        symbols[key] = {}

    miss_count = symbols[key].get("miss_count_24h", 0) + 1
    symbols[key]["miss_count_24h"] = miss_count
    symbols[key]["last_miss"] = datetime.now().isoformat()

    state["symbols"] = symbols
    _save_state(state)

    print(f"[TIMEOUT_BLOCK] record_miss symbol={key} count_24h={miss_count}")


def get_symbol_stats(symbol: str) -> dict:
    """심볼의 TIMEOUT 통계 조회"""
    state = _load_state()
    symbols = state.get("symbols", {})

    base_symbol = symbol.split("-")[-1].upper()
    key = f"KRW-{base_symbol}"

    if key in symbols:
        return symbols[key]
    return {}


def clear_expired_cooldowns():
    """만료된 쿨다운 정리"""
    state = _load_state()
    symbols = state.get("symbols", {})
    now = datetime.now()
    cleared = []

    for key, data in list(symbols.items()):
        cooldown_until = data.get("cooldown_until")
        if cooldown_until:
            try:
                until_dt = datetime.fromisoformat(cooldown_until)
                if now >= until_dt:
                    data.pop("cooldown_until", None)
                    cleared.append(key)
            except Exception:
                pass

    if cleared:
        state["symbols"] = symbols
        _save_state(state)
        print(f"[TIMEOUT_BLOCK] cleared_expired: {cleared}")


def get_all_cooldowns() -> Dict[str, str]:
    """현재 활성화된 모든 쿨다운 조회"""
    state = _load_state()
    symbols = state.get("symbols", {})
    now = datetime.now()
    active = {}

    for key, data in symbols.items():
        cooldown_until = data.get("cooldown_until")
        if cooldown_until:
            try:
                until_dt = datetime.fromisoformat(cooldown_until)
                if now < until_dt:
                    remaining = until_dt - now
                    active[key] = f"{remaining.total_seconds() / 60:.0f}m"
            except Exception:
                pass

    return active
