# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/short_position_state.py
"""
P1-553: SHORT 포지션 상태 관리
P1-574: 스키마 버전 관리 및 마이그레이션

SHORT 엔진의 포지션 상태를 파일로 영속화하여 재시작 시 복구한다.
"""

import json
import os
import shutil
from datetime import datetime
from typing import Optional
from dataclasses import asdict

# 상태 파일 경로
STATE_FILE = os.path.join(os.path.dirname(__file__), "../../data/short_position_state.json")

# P1-574: 현재 스키마 버전
SCHEMA_VERSION = 2


def _ensure_data_dir():
    """data 디렉토리 존재 확인"""
    data_dir = os.path.dirname(STATE_FILE)
    if not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)


def _migrate_v1_to_v2(data: dict) -> dict:
    """P1-574: v1 → v2 마이그레이션"""
    data["version"] = 2
    data.setdefault("opened_by", data.get("mode", "rule"))
    data.setdefault("entry_reason", "migrated_from_v1")
    data.setdefault("exit_reason", None)
    data.setdefault("last_update_at", data.get("saved_at", datetime.now().isoformat()))
    print(f"[SHORT_STATE] migrated v1 -> v2")
    return data


def _backup_corrupt_file():
    """P1-574: 손상된 파일 백업"""
    if os.path.exists(STATE_FILE):
        backup_path = STATE_FILE + f".corrupt.{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        shutil.copy2(STATE_FILE, backup_path)
        print(f"[SHORT_STATE][WARN] corrupt file backed up to {backup_path}")


def load_position() -> Optional[dict]:
    """
    저장된 포지션 상태 로드 (P1-574: 버전 마이그레이션 지원)

    Returns:
        dict: 포지션 정보 또는 None
        {
            "version": 2,
            "symbol": "KRW-BTC",
            "entry_price": 130000000,
            "entry_time": "2026-01-24T10:30:00",
            "quantity": 0.0001,
            "highest_price": 131000000,
            "trailing_active": false,
            "opened_by": "rule",
            "entry_reason": "...",
            "exit_reason": null,
            "last_update_at": "..."
        }
    """
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data and data.get("symbol"):
                    # P1-574: 버전 체크 및 마이그레이션
                    version = data.get("version", 1)
                    if version < SCHEMA_VERSION:
                        if version == 1:
                            data = _migrate_v1_to_v2(data)
                        # 마이그레이션 후 저장
                        with open(STATE_FILE, "w", encoding="utf-8") as wf:
                            json.dump(data, wf, indent=2, ensure_ascii=False)
                    print(f"[SHORT_STATE] loaded position={data.get('symbol')} entry={data.get('entry_price')}")
                    return data
    except json.JSONDecodeError as e:
        print(f"[SHORT_STATE][ERROR] corrupt JSON: {e}")
        _backup_corrupt_file()
        # 손상 파일 삭제
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
        print(f"[SHORT_STATE][WARN] corrupt file removed, starting fresh")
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
    entry_reason: str = "",
) -> bool:
    """
    포지션 상태 저장 (P1-553-R01 + P1-574)

    Args:
        symbol: 심볼
        entry_price: 진입가
        entry_time: 진입시각
        quantity: 수량
        highest_price: 트레일링용 고점
        trailing_active: 트레일링 활성화 여부
        mode: 진입 모드 (rule/ai)
        entry_reason: P1-574 진입 사유

    Returns:
        bool: 성공 여부
    """
    try:
        _ensure_data_dir()
        now = datetime.now().isoformat()
        data = {
            "version": SCHEMA_VERSION,  # P1-574
            "symbol": symbol,
            "entry_price": entry_price,
            "entry_time": entry_time.isoformat() if isinstance(entry_time, datetime) else entry_time,
            "quantity": quantity,
            "highest_price": highest_price,
            "trailing_active": trailing_active,
            "mode": mode,
            "status": "OPEN",
            "opened_by": mode,  # P1-574
            "entry_reason": entry_reason,  # P1-574
            "exit_reason": None,  # P1-574
            "last_update_at": now,  # P1-574
            "saved_at": now,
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
