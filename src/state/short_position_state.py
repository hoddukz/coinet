# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/short_position_state.py
"""
P1-553: SHORT 포지션 상태 관리
P1-574: 스키마 버전 관리 및 마이그레이션
P1-584: SSOT 정리 - 표준 로그 패턴

SHORT 엔진의 포지션 상태를 파일로 영속화하여 재시작 시 복구한다.

표준 로그 패턴 (P1-584 R4):
  [SHORT_STATE] load ok|missing|invalid
  [SHORT_STATE] save symbol=... qty=... price=...
  [SHORT_STATE] clear reason=...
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

    P1-584 R4: 표준 로그 출력
      [SHORT_STATE] load ok|missing|invalid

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
        if not os.path.exists(STATE_FILE):
            print("[SHORT_STATE] load missing")
            return None

        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        # P1-584 R5: 필수 필드 검증
        if not data or not data.get("symbol"):
            print("[SHORT_STATE] load invalid reason=missing_symbol")
            return None

        # P1-574: 버전 체크 및 마이그레이션
        version = data.get("version", 1)
        if version < SCHEMA_VERSION:
            if version == 1:
                data = _migrate_v1_to_v2(data)
            # 마이그레이션 후 저장
            with open(STATE_FILE, "w", encoding="utf-8") as wf:
                json.dump(data, wf, indent=2, ensure_ascii=False)

        # P1-584 R4: 표준 로그
        print(f"[SHORT_STATE] load ok symbol={data.get('symbol')} qty={data.get('quantity', 0):.8f} price={data.get('entry_price', 0):,.0f}")
        return data

    except json.JSONDecodeError as e:
        # P1-584 R4/R5: invalid 로그 + 안전 처리
        print(f"[SHORT_STATE] load invalid reason=corrupt_json error={e}")
        _backup_corrupt_file()
        # 손상 파일 삭제
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
        print("[SHORT_STATE] clear reason=corrupt_json_recovery")
        return None
    except Exception as e:
        print(f"[SHORT_STATE] load invalid reason=exception error={e}")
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
        # P1-584 R4: 표준 로그
        print(f"[SHORT_STATE] save symbol={symbol} qty={quantity:.8f} price={entry_price:,.0f}")
        return True
    except Exception as e:
        print(f"[SHORT_STATE] save failed reason=exception error={e}")
        return False


def clear_position(reason: str = "closed") -> bool:
    """
    포지션 상태 삭제 (청산 시)

    P1-584 R4: 표준 로그 출력
      [SHORT_STATE] clear reason=...

    Args:
        reason: 삭제 사유 (closed, reconcile, manual 등)

    Returns:
        bool: 성공 여부
    """
    try:
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
            print(f"[SHORT_STATE] clear reason={reason}")
        else:
            print(f"[SHORT_STATE] clear reason={reason} (already_empty)")
        return True
    except Exception as e:
        print(f"[SHORT_STATE] clear failed reason=exception error={e}")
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
