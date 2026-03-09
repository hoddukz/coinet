# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/short_scan_state.py

"""
P1-545: SHORT 스캔 상태 관리 (Stickiness)

선택된 SHORT 심볼과 선택 시각을 저장하여
매 사이클마다 심볼이 바뀌는 현상(심볼 플립)을 방지한다.
"""

import os
import json
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from dataclasses import dataclass, asdict

from src.paths import get_state_path

# 상태 파일 경로 (archive/state/short_scan_state.json)
STATE_FILE = get_state_path("short_scan_state.json")
STATE_VERSION = 1


@dataclass
class ShortScanSelected:
    """선택된 심볼 정보"""
    symbol: str
    selected_at: str  # ISO format
    source: str  # "priority" | "scanner" | "fallback"
    score: float
    candidates: int
    low_quality_count: int = 0  # P1-616: 연속 저품질 카운트


@dataclass
class ShortScanState:
    """SHORT 스캔 상태"""
    version: int
    selected: Optional[ShortScanSelected]


def _get_state_path() -> str:
    """상태 파일 경로 반환"""
    return STATE_FILE


def load_state() -> Optional[ShortScanState]:
    """
    상태 파일 로드

    Returns:
        ShortScanState or None (파일 없거나 파싱 실패 시)
    """
    path = _get_state_path()
    if not os.path.exists(path):
        return None

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 버전 체크
        if data.get("version") != STATE_VERSION:
            print(f"[SHORT_SCAN_STATE][WARN] version mismatch: {data.get('version')} != {STATE_VERSION}")
            return None

        selected_data = data.get("selected")
        if selected_data:
            selected = ShortScanSelected(
                symbol=selected_data.get("symbol", ""),
                selected_at=selected_data.get("selected_at", ""),
                source=selected_data.get("source", ""),
                score=selected_data.get("score", 0.0),
                candidates=selected_data.get("candidates", 0),
                low_quality_count=selected_data.get("low_quality_count", 0),  # P1-616
            )
        else:
            selected = None

        return ShortScanState(version=STATE_VERSION, selected=selected)

    except Exception as e:
        print(f"[SHORT_SCAN_STATE][WARN] load failed: {e}")
        return None


def save_state(state: ShortScanState) -> bool:
    """
    상태 파일 저장

    Returns:
        True if success, False otherwise
    """
    path = _get_state_path()

    try:
        # data 디렉토리 생성
        os.makedirs(os.path.dirname(path), exist_ok=True)

        data = {
            "version": state.version,
            "selected": asdict(state.selected) if state.selected else None,
        }

        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

        return True

    except Exception as e:
        print(f"[SHORT_SCAN_STATE][ERROR] save failed: {e}")
        return False


def get_selected_symbol() -> Optional[str]:
    """
    현재 선택된 심볼 반환

    Returns:
        심볼 문자열 or None
    """
    state = load_state()
    if state and state.selected:
        return state.selected.symbol
    return None


def get_selected_info() -> Optional[ShortScanSelected]:
    """
    현재 선택된 심볼 정보 전체 반환

    Returns:
        ShortScanSelected or None
    """
    state = load_state()
    if state and state.selected:
        return state.selected
    return None


def set_selected_symbol(
    symbol: str,
    source: str,
    score: float,
    candidates: int,
) -> bool:
    """
    선택된 심볼 저장

    Args:
        symbol: 선택된 심볼
        source: 선택 출처 ("priority" | "scanner" | "fallback")
        score: 심볼 점수
        candidates: 후보 수

    Returns:
        True if success
    """
    # POST-8: 같은 심볼이면 low_quality_count 보존
    prev_lqc = 0
    prev_state = load_state()
    if prev_state and prev_state.selected and prev_state.selected.symbol == symbol:
        prev_lqc = prev_state.selected.low_quality_count

    selected = ShortScanSelected(
        symbol=symbol,
        selected_at=datetime.now().isoformat(),
        source=source,
        score=score,
        candidates=candidates,
        low_quality_count=prev_lqc,
    )
    state = ShortScanState(version=STATE_VERSION, selected=selected)
    return save_state(state)


def get_ttl_remaining_minutes(sticky_minutes: int) -> Optional[float]:
    """
    TTL 남은 시간(분) 계산

    Args:
        sticky_minutes: Stickiness TTL (분)

    Returns:
        남은 분 (음수면 만료), None (상태 없음)
    """
    state = load_state()
    if not state or not state.selected:
        return None

    try:
        selected_at = datetime.fromisoformat(state.selected.selected_at)
        expire_at = selected_at + timedelta(minutes=sticky_minutes)
        remaining = (expire_at - datetime.now()).total_seconds() / 60
        return remaining
    except Exception:
        return None


def is_within_ttl(sticky_minutes: int) -> bool:
    """
    TTL 내인지 확인

    Args:
        sticky_minutes: Stickiness TTL (분)

    Returns:
        True if within TTL
    """
    remaining = get_ttl_remaining_minutes(sticky_minutes)
    if remaining is None:
        return False  # 상태 없으면 TTL 내 아님
    return remaining > 0


def is_symbol_still_valid(symbol: str, valid_symbols: list) -> bool:
    """
    심볼이 유효한 후보 목록에 있는지 확인

    Args:
        symbol: 확인할 심볼
        valid_symbols: 유효한 심볼 목록

    Returns:
        True if valid
    """
    return symbol in valid_symbols


# 환경변수 파싱 헬퍼
_warned_env = set()


def parse_sticky_minutes() -> int:
    """SHORT_SCAN_STICKY_MINUTES 파싱 (기본값 60)"""
    val = os.getenv("SHORT_SCAN_STICKY_MINUTES", "").strip()
    try:
        if val:
            result = int(val)
            if result < 0:
                raise ValueError("negative")
            return result
        return 60
    except Exception:
        if "sticky_minutes" not in _warned_env:
            print(f"[SHORT_SCAN_STATE][WARN] invalid STICKY_MINUTES={val}, using 60")
            _warned_env.add("sticky_minutes")
        return 60


def parse_switch_min_improvement_pct() -> float:
    """SHORT_SCAN_SWITCH_MIN_IMPROVEMENT_PCT 파싱 (기본값 0.20)"""
    val = os.getenv("SHORT_SCAN_SWITCH_MIN_IMPROVEMENT_PCT", "").strip()
    try:
        if val:
            result = float(val)
            if result < 0:
                raise ValueError("negative")
            return result
        return 0.20
    except Exception:
        if "switch_min_improvement" not in _warned_env:
            print(f"[SHORT_SCAN_STATE][WARN] invalid SWITCH_MIN_IMPROVEMENT_PCT={val}, using 0.20")
            _warned_env.add("switch_min_improvement")
        return 0.20


def parse_block_switch_when_position() -> bool:
    """SHORT_SCAN_BLOCK_SWITCH_WHEN_POSITION 파싱 (기본값 true)"""
    val = os.getenv("SHORT_SCAN_BLOCK_SWITCH_WHEN_POSITION", "").strip().lower()
    if val in ("true", "1", "yes"):
        return True
    if val in ("false", "0", "no"):
        return False
    return True  # 기본값


# ============================================
# P1-616: 품질 추적 함수
# ============================================

def increment_low_quality() -> bool:
    """
    저품질 카운트 증가 (AI 확신도 < 30% 시 호출)

    Returns:
        True if success
    """
    state = load_state()
    if not state or not state.selected:
        return False

    state.selected.low_quality_count += 1
    print(f"[SHORT_SCAN_STATE] low_quality_count incremented to {state.selected.low_quality_count}")
    return save_state(state)


def reset_low_quality() -> bool:
    """
    저품질 카운트 초기화 (AI 확신도 >= 30% 시 호출)

    Returns:
        True if success
    """
    state = load_state()
    if not state or not state.selected:
        return False

    if state.selected.low_quality_count > 0:
        state.selected.low_quality_count = 0
        print(f"[SHORT_SCAN_STATE] low_quality_count reset to 0")
        return save_state(state)
    return True


def is_low_quality(threshold: int = 2) -> bool:
    """
    저품질 여부 확인 (연속 N회 이상 저확신)

    Args:
        threshold: 저품질 판단 기준 횟수 (기본 2)

    Returns:
        True if low quality
    """
    state = load_state()
    if not state or not state.selected:
        return False

    return state.selected.low_quality_count >= threshold


def get_low_quality_count() -> int:
    """현재 저품질 카운트 반환"""
    state = load_state()
    if not state or not state.selected:
        return 0
    return state.selected.low_quality_count
