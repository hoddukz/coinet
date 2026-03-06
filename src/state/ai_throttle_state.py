# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/ai_throttle_state.py

"""
AI 호출 스로틀 + 패닉콜 상태 관리

목적:
- 정기 AI 분석을 매시 지정 분(AI_SCHEDULED_MINUTE)에 배치 호출
- 패닉콜(가격 급변/RSI 과열·침체)은 개별 심볼 단위로 즉시 호출
- 캐시된 AI 판단 결과 재사용

배치 호출 패턴:
    from src.state import ai_throttle_state

    # 1. 정기 호출 체크 (사이클 레벨, 심볼 무관)
    is_scheduled, sched_reason = ai_throttle_state.should_run_scheduled_ai()

    if is_scheduled:
        # 배치: LONG + SHORT 전 심볼 한 번에 분석
        decisions = ai.analyze_multiple(contexts)
        ai_throttle_state.record_batch_ai_call(results, reason="TIME_SCHEDULED")
    else:
        # 2. 개별 패닉콜 체크 (심볼별)
        for track, symbol, price, rsi in coins:
            is_panic, panic_reason = ai_throttle_state.check_panic_condition(track, symbol, price, rsi)
            if is_panic:
                decision = ai.analyze(context)
                ai_throttle_state.record_ai_call(track, symbol, price, cache, reason=panic_reason)
            else:
                cached = ai_throttle_state.get_cached_decision(track, symbol)

환경변수:
    AI_SCHEDULED_MINUTE: 매시 몇 분에 정기 AI 호출 (콤마 구분, 기본: "1")
        예: "1" → 매시 01분 / "1,31" → 매시 01분, 31분 / "1,16,31,46" → 15분 간격
    PANIC_PRICE_CHANGE_PCT: 패닉콜 가격 변동 임계값 (기본: 3.0%)
    PANIC_RSI_UPPER: 패닉콜 RSI 과매수 임계값 (기본: 80)
    PANIC_RSI_LOWER: 패닉콜 RSI 과매도 임계값 (기본: 20)

상태 파일: archive/state/ai_throttle_state.json
키: {track}_{symbol} (예: LONG_KRW-BTC, SHORT_KRW-ETH)
배치 키: _BATCH_SCHEDULED (정기 호출 슬롯 추적)
"""

import os
import json
from datetime import datetime
from typing import Tuple, Optional, Dict, List

from src.paths import get_state_path


# 상태 파일 경로
STATE_FILE = get_state_path("ai_throttle_state.json")

# 배치 정기 호출 추적용 글로벌 키
BATCH_KEY = "_BATCH_SCHEDULED"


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


def _cleanup_old_keys(state: dict, max_days: int = 3):
    """오래된 심볼 키 정리 (last_ai_time이 max_days일 이상된 항목 삭제)"""
    now = datetime.now()
    remove_keys = []

    for key, entry in state.items():
        # 배치 키, 비-dict 항목은 건너뜀
        if key == BATCH_KEY or not isinstance(entry, dict):
            continue
        last_ai_time = entry.get("last_ai_time")
        if not last_ai_time:
            remove_keys.append(key)
            continue
        try:
            last_dt = datetime.fromisoformat(last_ai_time)
            if (now - last_dt).days >= max_days:
                remove_keys.append(key)
        except (ValueError, TypeError):
            remove_keys.append(key)

    for key in remove_keys:
        del state[key]

    if remove_keys:
        print(f"[AI_THROTTLE] cleanup removed={len(remove_keys)} keys={remove_keys}")


def _save_state(state: dict) -> bool:
    """상태 파일 저장 (오래된 키 정리 포함)"""
    try:
        _cleanup_old_keys(state)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[AI_THROTTLE] save_error error={e}")
        return False


def _make_key(track: str, symbol: str) -> str:
    """상태 키 생성"""
    return f"{track}_{symbol}"


def _compute_scheduled_slot() -> str:
    """
    현재 시간 기준 정기 호출 슬롯 문자열 계산.
    체크 함수(should_run_*)와 기록 함수(record_*)에서 동일한 형식을 보장.

    예: AI_SCHEDULED_MINUTE=1, 현재 분=5 → "2026-02-08-15-01" (예정 분 기준)
    """
    config = _get_config()
    now = datetime.now()
    scheduled_minutes = config["scheduled_minutes"]
    passed_minutes = [m for m in scheduled_minutes if m <= now.minute]
    slot_min = passed_minutes[-1] if passed_minutes else now.minute
    return f"{now.strftime('%Y-%m-%d-%H')}-{slot_min:02d}"


# =============================================================================
# 배치 AI 호출 (정기 스케줄)
# =============================================================================

def should_run_scheduled_ai() -> Tuple[bool, str]:
    """
    정기 배치 AI 호출 여부 판단 (사이클 레벨, 심볼 무관)

    Returns:
        (run_ai, reason): 호출 여부와 사유
        사유: "TIME_SCHEDULED" | "THROTTLED (next at xx:MM, ~Nm)"
    """
    config = _get_config()
    state = _load_state()

    now = datetime.now()
    scheduled_minutes = config["scheduled_minutes"]

    batch_entry = state.get(BATCH_KEY, {})
    last_scheduled_slot = batch_entry.get("last_scheduled_slot", "")

    # 이미 지나간 예정 분 중 처리 안 된 것 감지 (사이클이 정확한 분을 놓칠 수 있음)
    passed_minutes = [m for m in scheduled_minutes if m <= now.minute]
    if passed_minutes:
        target_min = passed_minutes[-1]  # 이번 시간대에서 가장 최근 예정 분
        target_slot = f"{now.strftime('%Y-%m-%d-%H')}-{target_min:02d}"
        if target_slot != last_scheduled_slot:
            return True, "TIME_SCHEDULED"

    # 다음 정기 호출까지 남은 시간 계산
    next_minutes = [m for m in scheduled_minutes if m > now.minute]
    if next_minutes:
        remaining_min = next_minutes[0] - now.minute
        next_min_val = next_minutes[0]
    else:
        remaining_min = 60 - now.minute + scheduled_minutes[0]
        next_min_val = scheduled_minutes[0]

    return False, f"THROTTLED (next at xx:{next_min_val:02d}, ~{remaining_min}m)"


def check_panic_condition(
    track: str,
    symbol: str,
    current_price: float,
    current_rsi: Optional[float],
) -> Tuple[bool, str]:
    """
    개별 심볼 패닉콜 체크 (정기 호출과 독립)

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼 (예: KRW-BTC)
        current_price: 현재 가격
        current_rsi: 현재 RSI 값 (None이면 RSI 패닉콜 스킵)

    Returns:
        (is_panic, reason): 패닉 여부와 사유
        사유: "FIRST_RUN" | "PANIC_PRICE" | "PANIC_RSI_HIGH" | "PANIC_RSI_LOW" | "NO_PANIC"
    """
    config = _get_config()
    state = _load_state()
    key = _make_key(track, symbol)

    entry = state.get(key)

    # 첫 실행 (캐시 없음) → 즉시 AI 호출 필요
    if not entry or "last_ai_time" not in entry:
        return True, "FIRST_RUN"

    last_ai_price = entry.get("last_ai_price", 0)

    # 1. 패닉콜: 가격 급변
    if last_ai_price and last_ai_price > 0 and current_price > 0:
        price_change_pct = abs(current_price - last_ai_price) / last_ai_price * 100
        if price_change_pct >= config["panic_price_pct"]:
            return True, "PANIC_PRICE"

    # 2. 패닉콜: RSI 과매수/과매도
    if current_rsi is not None:
        if current_rsi >= config["panic_rsi_upper"]:
            return True, "PANIC_RSI_HIGH"
        if current_rsi <= config["panic_rsi_lower"]:
            return True, "PANIC_RSI_LOW"

    return False, "NO_PANIC"


def record_batch_ai_call(results: List[Dict], reason: str = "") -> bool:
    """
    배치 AI 호출 결과 일괄 기록

    Args:
        results: 결과 리스트, 각 항목:
            {
                "track": "LONG" or "SHORT",
                "symbol": "KRW-BTC",
                "price": 현재가,
                "decision": {action, confidence, reason, allocation, ...}
            }
        reason: 호출 사유 ("TIME_SCHEDULED"이면 배치 슬롯 갱신)

    Returns:
        bool: 저장 성공 여부
    """
    state = _load_state()
    now = datetime.now()

    for result in results:
        track = result.get("track", "")
        symbol = result.get("symbol", "")
        if not track or not symbol:
            continue

        key = _make_key(track, symbol)
        existing = state.get(key, {})

        existing["last_ai_time"] = now.isoformat()
        existing["last_ai_price"] = result.get("price", 0)
        existing["cached_decision"] = result.get("decision", {})

        state[key] = existing

    # TIME_SCHEDULED이면 배치 슬롯 갱신
    if reason == "TIME_SCHEDULED":
        batch_entry = state.get(BATCH_KEY, {})
        batch_entry["last_scheduled_slot"] = _compute_scheduled_slot()
        batch_entry["last_batch_time"] = now.isoformat()
        batch_entry["batch_size"] = len(results)
        state[BATCH_KEY] = batch_entry

    return _save_state(state)


# =============================================================================
# 개별 AI 호출 (패닉콜 / 하위 호환)
# =============================================================================

def should_run_ai(
    track: str,
    symbol: str,
    current_price: float,
    current_rsi: Optional[float],
) -> Tuple[bool, str]:
    """
    [하위 호환] AI 분석 호출 여부 판단 (심볼 단위)
    배치 전환 후에는 check_panic_condition() 사용 권장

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

    # 3. 정기 호출: 배치 슬롯 기준 (지나간 예정 분도 감지)
    now = datetime.now()
    scheduled_minutes = config["scheduled_minutes"]
    batch_entry = state.get(BATCH_KEY, {})
    last_scheduled_slot = batch_entry.get("last_scheduled_slot", "")

    passed_minutes = [m for m in scheduled_minutes if m <= now.minute]
    if passed_minutes:
        target_min = passed_minutes[-1]
        target_slot = f"{now.strftime('%Y-%m-%d-%H')}-{target_min:02d}"
        if target_slot != last_scheduled_slot:
            return True, "TIME_SCHEDULED"

    # 4. 해당없음 → 캐시 사용
    next_minutes = [m for m in scheduled_minutes if m > now.minute]
    if next_minutes:
        remaining_min = next_minutes[0] - now.minute
        next_min_val = next_minutes[0]
    else:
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
    개별 AI 호출 완료 후 상태 기록 (패닉콜 등)

    Args:
        track: "LONG" 또는 "SHORT"
        symbol: 심볼
        current_price: AI 호출 시점 가격
        decision_cache: 캐시할 AI 판단 결과 dict
        reason: 호출 사유

    Returns:
        bool: 저장 성공 여부
    """
    state = _load_state()
    key = _make_key(track, symbol)

    existing = state.get(key, {})

    existing["last_ai_time"] = datetime.now().isoformat()
    existing["last_ai_price"] = current_price
    existing["cached_decision"] = decision_cache

    # TIME_SCHEDULED일 때만 배치 슬롯 기록
    if reason == "TIME_SCHEDULED":
        batch_entry = state.get(BATCH_KEY, {})
        batch_entry["last_scheduled_slot"] = _compute_scheduled_slot()
        state[BATCH_KEY] = batch_entry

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

    # 배치 슬롯 정보 포함
    batch_entry = state.get(BATCH_KEY, {})
    last_scheduled_slot = batch_entry.get("last_scheduled_slot", "")

    return {
        "key": key,
        "last_ai_time": entry.get("last_ai_time", ""),
        "last_ai_price": entry.get("last_ai_price", 0),
        "last_scheduled_slot": last_scheduled_slot,
        "scheduled_minutes": scheduled_minutes,
        "has_cache": entry.get("cached_decision") is not None,
    }


def get_batch_status() -> Dict:
    """
    배치 스케줄 상태 조회

    Returns:
        배치 상태 dict
    """
    state = _load_state()
    config = _get_config()

    batch_entry = state.get(BATCH_KEY, {})

    return {
        "last_scheduled_slot": batch_entry.get("last_scheduled_slot", ""),
        "last_batch_time": batch_entry.get("last_batch_time", ""),
        "batch_size": batch_entry.get("batch_size", 0),
        "scheduled_minutes": config["scheduled_minutes"],
    }
