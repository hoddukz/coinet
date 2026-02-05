# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/ai_throttle_state.py

"""
AI 호출 스로틀 + 패닉콜 상태 관리

목적:
- AI 분석 호출을 매시 지정 분(AI_SCHEDULED_MINUTE)에만 허용
- 콤마 구분으로 여러 분 지정 가능 (예: "1,31" → 매시 01분, 31분)
- 가격 급변/RSI 과열·침체 시 패닉콜로 즉시 AI 호출 (정기 타이머에 영향 없음)
- 캐시된 AI 판단 결과 재사용

사용법:
    from src.state import ai_throttle_state

    run_ai, reason = ai_throttle_state.should_run_ai("LONG", symbol, price, rsi)
    if run_ai:
        decision = ai.analyze(context)
        ai_throttle_state.record_ai_call("LONG", symbol, price, decision_cache, reason)
    else:
        cached = ai_throttle_state.get_cached_decision("LONG", symbol)

환경변수:
    AI_SCHEDULED_MINUTE: 매시 몇 분에 정기 AI 호출 (콤마 구분, 기본: "1")
        예: "1" → 매시 01분 / "1,31" → 매시 01분, 31분 / "1,16,31,46" → 15분 간격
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


def _parse_scheduled_minutes(raw: str) -> list:
    """콤마 구분 분 목록 파싱 → 정렬된 int 리스트"""
    try:
        minutes = sorted(set(int(m.strip()) for m in raw.split(",") if m.strip()))
        return [m for m in minutes if 0 <= m <= 59] or [1]
    except Exception:
        return [1]


def _get_config() -> dict:
    """환경변수에서 설정 로드"""
    return {
        "scheduled_minutes": _parse_scheduled_minutes(os.getenv("AI_SCHEDULED_MINUTE", "1")),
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
        사유: "TIME_SCHEDULED" | "PANIC_PRICE" | "PANIC_RSI_HIGH" | "PANIC_RSI_LOW" | "FIRST_RUN" | "THROTTLED"
    """
    config = _get_config()
    state = _load_state()
    key = _make_key(track, symbol)

    entry = state.get(key)

    # 첫 실행 (캐시 없음) → 즉시 AI 호출
    if not entry or "last_ai_time" not in entry:
        return True, "FIRST_RUN"

    last_ai_price = entry.get("last_ai_price", 0)

    # 1. 패닉콜: 가격 급변 (정기 타이머와 무관)
    if last_ai_price and last_ai_price > 0 and current_price > 0:
        price_change_pct = abs(current_price - last_ai_price) / last_ai_price * 100
        if price_change_pct >= config["panic_price_pct"]:
            return True, "PANIC_PRICE"

    # 2. 패닉콜: RSI 과매수/과매도 (정기 타이머와 무관)
    if current_rsi is not None:
        if current_rsi >= config["panic_rsi_upper"]:
            return True, "PANIC_RSI_HIGH"
        if current_rsi <= config["panic_rsi_lower"]:
            return True, "PANIC_RSI_LOW"

    # 3. 정기 호출: 매시 지정 분 체크 (콤마 구분 복수 지원)
    now = datetime.now()
    scheduled_minutes = config["scheduled_minutes"]
    last_scheduled_slot = entry.get("last_scheduled_slot", "")
    current_slot = f"{now.strftime('%Y-%m-%d-%H')}-{now.minute:02d}"

    if now.minute in scheduled_minutes and current_slot != last_scheduled_slot:
        return True, "TIME_SCHEDULED"

    # 4. 해당없음 → 캐시 사용
    # 다음 정기 호출까지 남은 시간 계산
    next_minutes = [m for m in scheduled_minutes if m > now.minute]
    if next_minutes:
        remaining_min = next_minutes[0] - now.minute
        next_min_val = next_minutes[0]
    else:
        # 다음 시간의 첫 번째 슬롯
        remaining_min = 60 - now.minute + scheduled_minutes[0]
        next_min_val = scheduled_minutes[0]

    return False, f"THROTTLED (next at xx:{next_min_val:02d}, ~{remaining_min}m)"


def record_ai_call(
    track: str,
    symbol: str,
    current_price: float,
    decision_cache: dict,
    reason: str = "",
) -> bool:
    """
    AI 호출 완료 후 상태 기록

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼
        current_price: AI 호출 시점 가격
        decision_cache: 캐시할 AI 판단 결과 dict
        reason: 호출 사유 ("TIME_SCHEDULED"일 때만 last_scheduled_hour 갱신)

    Returns:
        bool: 저장 성공 여부
    """
    state = _load_state()
    key = _make_key(track, symbol)

    # 기존 entry 유지 (last_scheduled_hour 보존)
    existing = state.get(key, {})

    existing["last_ai_time"] = datetime.now().isoformat()
    existing["last_ai_price"] = current_price
    existing["cached_decision"] = decision_cache

    # TIME_SCHEDULED일 때만 정기 호출 슬롯 기록
    # 패닉콜/FIRST_RUN은 정기 타이머에 영향 없음
    if reason == "TIME_SCHEDULED":
        now = datetime.now()
        existing["last_scheduled_slot"] = f"{now.strftime('%Y-%m-%d-%H')}-{now.minute:02d}"

    state[key] = existing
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
    scheduled_minutes = config["scheduled_minutes"]
    last_scheduled_slot = entry.get("last_scheduled_slot", "")

    return {
        "key": key,
        "last_ai_time": entry.get("last_ai_time", ""),
        "last_ai_price": entry.get("last_ai_price", 0),
        "last_scheduled_slot": last_scheduled_slot,
        "scheduled_minutes": scheduled_minutes,
        "has_cache": entry.get("cached_decision") is not None,
    }
