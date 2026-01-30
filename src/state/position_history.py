# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/position_history.py
"""
P1-608: 포지션 히스토리 관리

CLOSED된 포지션 레코드를 누적 저장하여 매매 이력을 추적한다.
최근 500건 롤링 정책으로 파일 크기를 제한한다.

파일: data/position_history.json
"""

import json
import os
from datetime import datetime
from typing import List, Optional

from src.paths import get_db_path

# 히스토리 파일 경로 (archive/db/position_history.json)
HISTORY_FILE = get_db_path("position_history.json")

# 롤링 상한
MAX_HISTORY = 500


def _ensure_data_dir():
    """db 디렉토리 존재 확인 (paths.py에서 자동 생성)"""
    pass  # get_db_path()에서 디렉토리 생성됨


def load_history(limit: int = MAX_HISTORY) -> List[dict]:
    """
    히스토리 로드 (최근 N건)

    Args:
        limit: 최대 로드 건수

    Returns:
        list: 히스토리 레코드 리스트 (최신이 마지막)
    """
    try:
        if not os.path.exists(HISTORY_FILE):
            return []

        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        records = data.get("records", [])
        if limit > 0 and len(records) > limit:
            records = records[-limit:]
        return records

    except json.JSONDecodeError as e:
        print(f"[POSITION_HISTORY] load failed reason=corrupt_json error={e}")
        return []
    except Exception as e:
        print(f"[POSITION_HISTORY] load failed reason=exception error={e}")
        return []


def append_history(record: dict) -> bool:
    """
    CLOSED 레코드를 히스토리에 추가

    Args:
        record: 히스토리 레코드
            {
                "track": "SHORT" | "LONG",
                "symbol": "KRW-ETH",
                "entry_price": 4500000,
                "exit_price": 4600000,
                "quantity": 0.001,
                "entry_time": "2026-01-27T10:00:00",
                "exit_time": "2026-01-27T14:30:00",
                "exit_reason": "take_profit",
                "pnl_pct": 2.22
            }

    Returns:
        bool: 성공 여부
    """
    try:
        _ensure_data_dir()

        # 기존 히스토리 로드
        records = load_history(limit=0)  # 전체 로드

        # 레코드 추가
        records.append(record)

        # 롤링: MAX_HISTORY 초과 시 오래된 것 탈락
        if len(records) > MAX_HISTORY:
            records = records[-MAX_HISTORY:]

        # 저장
        data = {
            "version": 1,
            "count": len(records),
            "last_update": datetime.now().isoformat(),
            "records": records,
        }

        # 원자적 쓰기 시도
        try:
            from src.utils.state_utils import atomic_write_json
            if not atomic_write_json(HISTORY_FILE, data):
                raise Exception("atomic_write_json failed")
        except ImportError:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        print(f"[POSITION_HISTORY] append track={record.get('track')} symbol={record.get('symbol')} reason={record.get('exit_reason')} total={len(records)}")
        return True

    except Exception as e:
        print(f"[POSITION_HISTORY] append failed error={e}")
        return False


def get_history_count() -> int:
    """현재 히스토리 건수 반환"""
    records = load_history(limit=0)
    return len(records)


def record_entry(track: str, symbol: str, entry_price: float, quantity: float, entry_reason: str = "") -> bool:
    """
    매수(진입) 기록 추가

    Args:
        track: "LONG" | "SHORT"
        symbol: "KRW-ETH"
        entry_price: 진입가
        quantity: 수량
        entry_reason: 진입 사유

    Returns:
        bool: 성공 여부
    """
    record = {
        "action": "BUY",
        "track": track,
        "symbol": symbol,
        "entry_price": entry_price,
        "quantity": quantity,
        "entry_time": datetime.now().isoformat(),
        "entry_reason": entry_reason,
        "exit_price": 0,
        "exit_time": "",
        "exit_reason": "",
        "pnl_pct": 0,
    }
    return append_history(record)
