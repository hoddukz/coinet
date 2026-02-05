# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/ai_throttle_state.py

"""
AI 호출 스로틀 + 패닉콜 상태 관리

목적:
- AI 분석 호출을 AI_ANALYSIS_INTERVAL_SEC 간격으로 제한
- 가격 급변/RSI 과열·침체 시 패닉콜로 즉시 AI 호출
- 캐시된 AI 판단 결과 재사용

사용법:
    from src.state import ai_throttle_state

    run_ai, reason = ai_throttle_state.should_run_ai("LONG", symbol, price, rsi)
    if run_ai:
        decision = ai.analyze(context)
        ai_throttle_state.record_ai_call("LONG", symbol, price, decision_cache)
    else:
        cached = ai_throttle_state.get_cached_decision("LONG", symbol)

환경변수:
    AI_ANALYSIS_INTERVAL_SEC: AI 분석 호출 간격 (기본: 1800 = 30분)
    PANIC_PRICE_CHANGE_PCT: 패닉콜 가격 변동 임계값 (기본: 3.0%)
    PANIC_RSI_UPPER: 패닉콜 RSI 과매수 임계값 (기본: 80)
    PANIC_RSI_LOWER: 패닉콜 RSI 과매도 임계값 (기본: 20)

상태 파일: archive/state/ai_throttle_state.json
키: {track}_{symbol} (예: LONG_KRW-BTC, SHORT_KRW-ETH)
"""

import os
import json
from datetime import datetime
from typing import Tuple, Optional, Dict

from src.paths import get_state_path


# 상태 파일 경로
STATE_FILE = get_state_path("ai_throttle_state.json")


def _get_config() -> dict:
    """환경변수에서 설정 로드"""
    return {
        "interval_sec": int(os.getenv("AI_ANALYSIS_INTERVAL_SEC", "1800")),
        "panic_price_pct": float(os.getenv("PANIC_PRICE_CHANGE_PCT", "3.0")),
        "panic_rsi_upper": float(os.getenv("PANIC_RSI_UPPER", "80")),
        "panic_rsi_lower": float(os.getenv("PANIC_RSI_LOWER", "20")),
    }


def _load_state() -> dict:
    """상태 파일 로드"""
    try:
        if not os.path.exists(STATE_FILE):
            return {}
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[AI_THROTTLE] load_error error={e}")
        return {}


def _save_state(state: dict) -> bool:
    """상태 파일 저장"""
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[AI_THROTTLE] save_error error={e}")
        return False


def _make_key(track: str, symbol: str) -> str:
    """상태 키 생성"""
    return f"{track}_{symbol}"


def should_run_ai(
    track: str,
    symbol: str,
    current_price: float,
    current_rsi: Optional[float],
) -> Tuple[bool, str]:
    """
    AI 분석 호출 여부 판단

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼 (예: KRW-BTC)
        current_price: 현재 가격
        current_rsi: 현재 RSI 값 (None이면 RSI 패닉콜 스킵)

    Returns:
        (run_ai, reason): 호출 여부와 사유
        사유: "TIME_ELAPSED" | "PANIC_PRICE" | "PANIC_RSI_HIGH" | "PANIC_RSI_LOW" | "FIRST_RUN" | "THROTTLED"
    """
    config = _get_config()
    state = _load_state()
    key = _make_key(track, symbol)

    entry = state.get(key)

    # 첫 실행 (캐시 없음) → 즉시 AI 호출
    if not entry or "last_ai_time" not in entry:
        return True, "FIRST_RUN"

    last_ai_time_str = entry.get("last_ai_time", "")
    last_ai_price = entry.get("last_ai_price", 0)

    # 1. 시간 필터: 마지막 호출 후 interval 경과
    try:
        last_ai_time = datetime.fromisoformat(last_ai_time_str)
        elapsed_sec = (datetime.now() - last_ai_time).total_seconds()
    except Exception:
        return True, "FIRST_RUN"

    if elapsed_sec >= config["interval_sec"]:
        return True, "TIME_ELAPSED"

    # 2. 패닉콜: 가격 급변
    if last_ai_price and last_ai_price > 0 and current_price > 0:
        price_change_pct = abs(current_price - last_ai_price) / last_ai_price * 100
        if price_change_pct >= config["panic_price_pct"]:
            return True, "PANIC_PRICE"

    # 3. 패닉콜: RSI 과매수
    if current_rsi is not None:
        if current_rsi >= config["panic_rsi_upper"]:
            return True, "PANIC_RSI_HIGH"

        # 4. 패닉콜: RSI 과매도
        if current_rsi <= config["panic_rsi_lower"]:
            return True, "PANIC_RSI_LOW"

    # 5. 해당없음 → 캐시 사용
    remaining = int(config["interval_sec"] - elapsed_sec)
    return False, f"THROTTLED (next in {remaining}s)"


def record_ai_call(
    track: str,
    symbol: str,
    current_price: float,
    decision_cache: dict,
) -> bool:
    """
    AI 호출 완료 후 상태 기록

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼
        current_price: AI 호출 시점 가격
        decision_cache: 캐시할 AI 판단 결과 dict
            (action, confidence, reason, allocation, use_reserve,
             reserve_allocation, expected_gain_pct, symbol 등)

    Returns:
        bool: 저장 성공 여부
    """
    state = _load_state()
    key = _make_key(track, symbol)

    state[key] = {
        "last_ai_time": datetime.now().isoformat(),
        "last_ai_price": current_price,
        "cached_decision": decision_cache,
    }

    return _save_state(state)


def get_cached_decision(track: str, symbol: str) -> Optional[Dict]:
    """
    캐시된 AI 판단 결과 반환

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼

    Returns:
        캐시된 decision dict 또는 None
    """
    state = _load_state()
    key = _make_key(track, symbol)

    entry = state.get(key)
    if not entry:
        return None

    return entry.get("cached_decision")


def clear_symbol(track: str, symbol: str) -> bool:
    """
    특정 심볼의 스로틀 상태 초기화

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼

    Returns:
        bool: 성공 여부
    """
    state = _load_state()
    key = _make_key(track, symbol)

    if key in state:
        del state[key]
        return _save_state(state)

    return True


def get_status(track: str, symbol: str) -> Optional[Dict]:
    """
    디버그용 상태 조회

    Returns:
        상태 dict 또는 None
    """
    state = _load_state()
    key = _make_key(track, symbol)

    entry = state.get(key)
    if not entry:
        return None

    config = _get_config()
    last_ai_time_str = entry.get("last_ai_time", "")

    try:
        last_ai_time = datetime.fromisoformat(last_ai_time_str)
        elapsed_sec = int((datetime.now() - last_ai_time).total_seconds())
        remaining_sec = max(0, config["interval_sec"] - elapsed_sec)
    except Exception:
        elapsed_sec = 0
        remaining_sec = 0

    return {
        "key": key,
        "last_ai_time": last_ai_time_str,
        "last_ai_price": entry.get("last_ai_price", 0),
        "elapsed_sec": elapsed_sec,
        "remaining_sec": remaining_sec,
        "interval_sec": config["interval_sec"],
        "has_cache": entry.get("cached_decision") is not None,
    }
