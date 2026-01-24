# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/short_position_state.py
"""
P1-553: SHORT 포지션 상태 관리

SHORT 엔진의 포지션 상태를 파일로 영속화하여 재시작 시 복구한다.
"""

import json
import os
from datetime import datetime
from typing import Optional
from dataclasses import asdict

# 상태 파일 경로
STATE_FILE = os.path.join(os.path.dirname(__file__), "../../data/short_position_state.json")


def _ensure_data_dir():
    """data 디렉토리 존재 확인"""
    data_dir = os.path.dirname(STATE_FILE)
    if not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)


def load_position() -> Optional[dict]:
    """
    저장된 포지션 상태 로드

    Returns:
        dict: 포지션 정보 또는 None
        {
            "symbol": "KRW-BTC",
            "entry_price": 130000000,
            "entry_time": "2026-01-24T10:30:00",
            "quantity": 0.0001,
            "highest_price": 131000000,
            "trailing_active": false
        }
    """
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data and data.get("symbol"):
                    print(f"[SHORT_STATE] loaded position={data.get('symbol')} entry={data.get('entry_price')}")
                    return data
    except Exception as e:
        print(f"[SHORT_STATE][WARN] load failed: {e}")
    return None


def save_position(
    symbol: str,
    entry_price: float,
    entry_time: datetime,
    quantity: float,
    highest_price: float = 0.0,
    trailing_active: bool = False,
    mode: str = "rule",
) -> bool:
    """
    포지션 상태 저장 (P1-553-R01)

    Args:
        symbol: 심볼
        entry_price: 진입가
        entry_time: 진입시각
        quantity: 수량
        highest_price: 트레일링용 고점
        trailing_active: 트레일링 활성화 여부
        mode: 진입 모드 (rule/ai)

    Returns:
        bool: 성공 여부
    """
    try:
        _ensure_data_dir()
        data = {
            "symbol": symbol,
            "entry_price": entry_price,
            "entry_time": entry_time.isoformat() if isinstance(entry_time, datetime) else entry_time,
            "quantity": quantity,
            "highest_price": highest_price,
            "trailing_active": trailing_active,
            "mode": mode,
            "status": "OPEN",
            "saved_at": datetime.now().isoformat(),
        }
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"[SHORT_STATE] saved position={symbol} qty={quantity:.8f} mode={mode}")
        return True
    except Exception as e:
        print(f"[SHORT_STATE][ERROR] save failed: {e}")
        return False


def clear_position() -> bool:
    """
    포지션 상태 삭제 (청산 시)

    Returns:
        bool: 성공 여부
    """
    try:
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
            print("[SHORT_STATE] position cleared")
        return True
    except Exception as e:
        print(f"[SHORT_STATE][ERROR] clear failed: {e}")
        return False


def update_highest_price(new_high: float) -> bool:
    """
    트레일링용 고점 업데이트

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if data:
            data["highest_price"] = new_high
            data["saved_at"] = datetime.now().isoformat()
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            return True
    except Exception as e:
        print(f"[SHORT_STATE][ERROR] update_highest failed: {e}")
    return False


def set_trailing_active(active: bool = True) -> bool:
    """
    트레일링 활성화 상태 업데이트

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if data:
            data["trailing_active"] = active
            data["saved_at"] = datetime.now().isoformat()
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            return True
    except Exception as e:
        print(f"[SHORT_STATE][ERROR] set_trailing_active failed: {e}")
    return False
