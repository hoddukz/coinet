# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/long_position_state.py
"""
P1-595: LONG 포지션 상태 관리

LONG 엔진의 포지션 상태를 파일로 영속화하여 재시작 시 복구한다.
SHORT와 동일한 구조이나, 파일 분리하여 서로 침범 없이 관리.

표준 로그 패턴:
  [LONG_STATE] load ok|missing|invalid
  [LONG_STATE] save symbol=... qty=... price=...
  [LONG_STATE] clear reason=...
"""

import json
import os
import shutil
from datetime import datetime
from typing import Optional

# 상태 파일 경로
STATE_FILE = os.path.join(os.path.dirname(__file__), "../../data/long_position_state.json")

# 스키마 버전
SCHEMA_VERSION = 1


def _ensure_data_dir():
    """data 디렉토리 존재 확인"""
    data_dir = os.path.dirname(STATE_FILE)
    if not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)


def _backup_corrupt_file() -> str:
    """P1-603: 손상된 파일을 월별 백업 폴더로 이동"""
    try:
        from src.utils.state_utils import backup_corrupt_file
        backup_path = backup_corrupt_file(STATE_FILE, reason="corrupt")
        if backup_path:
            print(f"[LONG_STATE][WARN] corrupt backed_up_to={backup_path}")
            return str(backup_path)
    except Exception as e:
        # fallback: 기존 방식
        if os.path.exists(STATE_FILE):
            backup_path = STATE_FILE + f".corrupt.{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            shutil.copy2(STATE_FILE, backup_path)
            print(f"[LONG_STATE][WARN] corrupt backed_up_to={backup_path}")
            return backup_path
    return ""


def load_position() -> Optional[dict]:
    """
    저장된 포지션 상태 로드

    Returns:
        dict: 포지션 정보 또는 None
        {
            "version": 1,
            "status": "OPEN",
            "symbol": "KRW-BTC",
            "entry_price": 131070000.0,
            "quantity": 0.00007626,
            "opened_at": "2026-01-25T15:10:15",
            "highest_price": 131070000.0,
            "trailing_active": false,
            "entry_reason": "RSI <= 35",
            "exit_reason": null,
            "last_update_at": "...",
            "meta": {...}
        }
    """
    try:
        if not os.path.exists(STATE_FILE):
            print("[LONG_STATE] load missing")
            return None

        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 필수 필드 검증
        if not data or not data.get("symbol"):
            print("[LONG_STATE] load invalid reason=missing_symbol")
            return None

        # 표준 로그
        print(f"[LONG_STATE] load ok symbol={data.get('symbol')} qty={data.get('quantity', 0):.8f} price={data.get('entry_price', 0):,.0f}")
        return data

    except json.JSONDecodeError as e:
        print(f"[LONG_STATE] load invalid reason=corrupt_json error={e}")
        _backup_corrupt_file()
        # 손상 파일 삭제
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
        print("[LONG_STATE] clear reason=corrupt_json_recovery")
        return None
    except Exception as e:
        print(f"[LONG_STATE] load invalid reason=exception error={e}")
        return None


def save_position(
    symbol: str,
    entry_price: float,
    opened_at: datetime,
    quantity: float,
    highest_price: float = 0.0,
    trailing_active: bool = False,
    entry_reason: str = "",
    meta: dict = None,
) -> bool:
    """
    포지션 상태 저장

    Args:
        symbol: 심볼
        entry_price: 진입가
        opened_at: 진입시각
        quantity: 수량
        highest_price: 트레일링용 고점
        trailing_active: 트레일링 활성화 여부
        entry_reason: 진입 사유
        meta: 추가 메타데이터 (uuid_buy, fee_krw 등)

    Returns:
        bool: 성공 여부
    """
    try:
        _ensure_data_dir()
        now = datetime.now().isoformat()

        if highest_price <= 0:
            highest_price = entry_price

        data = {
            "version": SCHEMA_VERSION,
            "status": "OPEN",
            "symbol": symbol,
            "entry_price": entry_price,
            "quantity": quantity,
            "opened_at": opened_at.isoformat() if isinstance(opened_at, datetime) else opened_at,
            "highest_price": highest_price,
            "trailing_active": trailing_active,
            "entry_reason": entry_reason,
            "exit_reason": None,
            "last_update_at": now,
            "meta": meta or {},
        }
        # P1-603: 원자적 쓰기
        try:
            from src.utils.state_utils import atomic_write_json
            if not atomic_write_json(STATE_FILE, data):
                raise Exception("atomic_write_json failed")
        except:
            # fallback: 직접 쓰기
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        print(f"[LONG_STATE] save symbol={symbol} qty={quantity:.8f} price={entry_price:,.0f}")
        return True
    except Exception as e:
        print(f"[LONG_STATE] save failed reason=exception error={e}")
        return False


def clear_position(reason: str = "closed") -> bool:
    """
    포지션 상태 삭제 (청산 시)

    Args:
        reason: 삭제 사유 (closed, reconcile, manual, tp, sl, trail, max_hold 등)

    Returns:
        bool: 성공 여부
    """
    try:
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
            print(f"[LONG_STATE] clear reason={reason}")
        else:
            print(f"[LONG_STATE] clear reason={reason} (already_empty)")
        return True
    except Exception as e:
        print(f"[LONG_STATE] clear failed reason=exception error={e}")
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
            old_high = data.get("highest_price", 0)
            if new_high > old_high:
                data["highest_price"] = new_high
                data["last_update_at"] = datetime.now().isoformat()
                with open(STATE_FILE, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                return True
    except Exception as e:
        print(f"[LONG_STATE][ERROR] update_highest failed: {e}")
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
            data["last_update_at"] = datetime.now().isoformat()
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            print(f"[LONG_STATE] trailing_active={active}")
            return True
    except Exception as e:
        print(f"[LONG_STATE][ERROR] set_trailing_active failed: {e}")
    return False


def has_position() -> bool:
    """
    현재 LONG 포지션이 있는지 확인
    (파일 존재 및 유효성 체크)

    Returns:
        bool: 포지션 존재 여부
    """
    try:
        if not os.path.exists(STATE_FILE):
            return False
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return bool(data and data.get("symbol") and data.get("quantity", 0) > 0)
    except:
        return False


def get_position_symbol() -> Optional[str]:
    """
    현재 LONG 포지션의 심볼 반환

    Returns:
        str: 심볼 또는 None
    """
    try:
        if not os.path.exists(STATE_FILE):
            return None
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data and data.get("quantity", 0) > 0:
            return data.get("symbol")
    except:
        pass
    return None


# ============================================
# Reconcile 함수 (P1-595)
# ============================================

class ReconcileResult:
    """Reconcile 판정 결과"""
    KEEP = "KEEP"           # state와 실제 잔고 일치
    CLEARED = "CLEARED"     # state는 OPEN인데 실제 잔고가 0 → state clear
    FIXED = "FIXED"         # qty mismatch → state 수량 조정
    ADOPTED = "ADOPTED"     # P1-600: state 없음 + 잔고 있음 → 자동 이어받기
    SKIPPED = "SKIPPED"     # reconcile 스킵 (DRY_RUN 등)


def reconcile_position(
    actual_qty: float,
    actual_symbol: str = None,
    actual_avg_price: float = 0.0,
    dry_run: bool = False,
    tolerance_ratio: float = 0.001,
    tolerance_abs: float = 1e-8,
) -> tuple:
    """
    LONG 포지션 정합성 체크 (거래소 잔고 vs state)

    Args:
        actual_qty: 실제 거래소 잔고 수량
        actual_symbol: 실제 심볼 (잔고가 있는 경우)
        actual_avg_price: 실제 평균 매수가 (FIXED 시 사용)
        dry_run: DRY_RUN 모드 여부
        tolerance_ratio: 수량 오차 허용 비율 (0.001 = 0.1%)
        tolerance_abs: 수량 오차 허용 절대값

    Returns:
        tuple: (ReconcileResult, reason_str)
    """
    state = load_position()
    state_exists = state is not None
    state_qty = state.get("quantity", 0) if state else 0
    state_symbol = state.get("symbol") if state else None

    # 허용 오차 계산
    tolerance = max(tolerance_abs, state_qty * tolerance_ratio) if state_qty > 0 else tolerance_abs

    # Case 1: state 없음 + 잔고 없음 → KEEP (정상)
    if not state_exists and actual_qty <= tolerance_abs:
        print(f"[LONG_RECONCILE] result=KEEP reason=no_state_no_balance")
        return (ReconcileResult.KEEP, "no_state_no_balance")

    # Case 2: state OPEN + 잔고 0 → CLEARED
    if state_exists and actual_qty <= tolerance_abs:
        print(f"[LONG_RECONCILE] result=CLEARED reason=state_open_but_no_balance symbol={state_symbol}")
        if not dry_run:
            clear_position(reason="reconcile_cleared")
        return (ReconcileResult.CLEARED, "state_open_but_no_balance")

    # Case 3: state 없음 + 잔고 있음 → P1-600 ADOPTED (자동 이어받기)
    if not state_exists and actual_qty > tolerance_abs:
        print(f"[LONG_RECONCILE] result=ADOPTED reason=no_state_but_has_balance symbol={actual_symbol} qty={actual_qty:.8f} avg_price={actual_avg_price:,.0f}")
        if not dry_run and actual_symbol:
            save_position(
                symbol=actual_symbol,
                entry_price=actual_avg_price,
                opened_at=datetime.now(),
                quantity=actual_qty,
                entry_reason="reconcile_adopted",
            )
        return (ReconcileResult.ADOPTED, "no_state_but_has_balance")

    # Case 4: state와 잔고 모두 있음 → 수량 비교
    if state_exists and actual_qty > tolerance_abs:
        qty_diff = abs(state_qty - actual_qty)
        if qty_diff <= tolerance:
            print(f"[LONG_RECONCILE] result=KEEP reason=qty_match state={state_qty:.8f} actual={actual_qty:.8f}")
            return (ReconcileResult.KEEP, "qty_match")
        else:
            print(f"[LONG_RECONCILE] result=FIXED reason=qty_mismatch state={state_qty:.8f} actual={actual_qty:.8f} diff={qty_diff:.8f}")
            if not dry_run:
                # 실제 잔고 기준으로 state 업데이트
                state["quantity"] = actual_qty
                state["last_update_at"] = datetime.now().isoformat()
                with open(STATE_FILE, "w", encoding="utf-8") as f:
                    json.dump(state, f, indent=2, ensure_ascii=False)
            return (ReconcileResult.FIXED, "qty_mismatch")

    # Fallback
    print(f"[LONG_RECONCILE] result=SKIPPED reason=unknown_case")
    return (ReconcileResult.SKIPPED, "unknown_case")
