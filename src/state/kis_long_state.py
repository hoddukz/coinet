# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/kis_long_state.py
"""
KIS LONG 트랙 v0 포지션 상태 관리 (심볼당 1포지션, DCA 없음)

기존 MultiPositionManager(src/state/multi_positions.py)를 재사용하지 않고
경량 신규 모듈로 만든 이유 (docs/KIS_EXPANSION_NOTES.md §1 참고):
- MultiPositionManager.close_position()은 pnl 계산 시 fee를 env FEE_RATE 단일
  요율로 재계산한다 (매수=매도 대칭 가정, 코인 기준으로는 정확함).
- KIS는 매도에만 증권거래세가 붙는 비대칭 수수료라 그 가정이 맞지 않는다.
- 이 모듈은 재계산하지 않고 진입/청산 시점에 실제 체결 결과(수수료 포함)를
  그대로 전달받아 저장/사용한다 (체결 기반 fee 기록 원칙).

파일: archive/state/kis_long_positions.json
표준 로그 패턴: [KIS_LONG_STATE] load|save|add|remove
"""

import json
import os
from datetime import datetime
from typing import Dict, List, Optional

from src.paths import get_state_path

STATE_FILE = get_state_path("kis_long_positions.json")
SCHEMA_VERSION = 1
LOG_PREFIX = "[KIS_LONG_STATE]"


def _load() -> dict:
    """상태 파일 로드"""
    try:
        if not os.path.exists(STATE_FILE):
            return {"version": SCHEMA_VERSION, "positions": []}
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("positions", [])
        return data
    except (json.JSONDecodeError, OSError) as e:
        print(f"{LOG_PREFIX} load failed reason=corrupt error={e}")
        return {"version": SCHEMA_VERSION, "positions": []}
    except Exception as e:
        print(f"{LOG_PREFIX} load failed error={e}")
        return {"version": SCHEMA_VERSION, "positions": []}


def _save(data: dict) -> bool:
    """상태 파일 저장 (원자적 쓰기 시도)"""
    try:
        data["version"] = SCHEMA_VERSION
        data["last_update"] = datetime.now().isoformat()
        try:
            from src.utils.state_utils import atomic_write_json
            if not atomic_write_json(STATE_FILE, data):
                raise Exception("atomic_write_json failed")
        except ImportError:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"{LOG_PREFIX} save failed error={e}")
        return False


def get_all_positions() -> List[dict]:
    """모든 포지션 반환"""
    return _load().get("positions", [])


def get_position(symbol: str) -> Optional[dict]:
    """심볼로 포지션 조회"""
    for p in get_all_positions():
        if p.get("symbol") == symbol:
            return p
    return None


def has_position(symbol: str) -> bool:
    """해당 심볼 포지션 보유 여부"""
    return get_position(symbol) is not None


def add_position(
    symbol: str,
    entry_price: float,
    quantity: float,
    entry_reason: str = "",
    buy_fee: float = 0.0,
) -> Optional[dict]:
    """
    새 포지션 추가 (심볼당 1개, 중복 시 실패)

    Args:
        symbol: 종목코드
        entry_price: 체결가
        quantity: 체결 수량 (정수 주)
        entry_reason: 진입 사유
        buy_fee: 매수 시 실제 수수료 (AdapterOrderResult.fee)

    Returns:
        dict: 생성된 포지션, 실패 시 None
    """
    if has_position(symbol):
        print(f"{LOG_PREFIX} add_position failed reason=duplicate symbol={symbol}")
        return None

    position = {
        "symbol": symbol,
        "entry_price": entry_price,
        "quantity": quantity,
        "entry_time": datetime.now().isoformat(),
        "entry_reason": entry_reason,
        "buy_fee": buy_fee,
    }

    data = _load()
    data["positions"].append(position)

    if _save(data):
        print(f"{LOG_PREFIX} add symbol={symbol} qty={quantity:g} price={entry_price:,.0f}")
        return position
    return None


def remove_position(symbol: str) -> Optional[dict]:
    """
    포지션 제거

    Returns:
        dict: 제거된 포지션(히스토리 기록용), 없으면 None
    """
    data = _load()
    positions = data.get("positions", [])

    for i, p in enumerate(positions):
        if p.get("symbol") == symbol:
            removed = positions.pop(i)
            if _save(data):
                print(f"{LOG_PREFIX} remove symbol={symbol}")
                return removed
            return None

    print(f"{LOG_PREFIX} remove_position failed reason=not_found symbol={symbol}")
    return None
