# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/long_position_state.py
"""
P1-595: LONG 포지션 상태 관리
P1-608: 포지션 라이프사이클 (OPEN → CLOSING → CLOSED + 히스토리)

LONG 엔진의 포지션 상태를 파일로 영속화하여 재시작 시 복구한다.
SHORT와 동일한 구조이나, 파일 분리하여 서로 침범 없이 관리.

표준 로그 패턴:
  [LONG_STATE] load ok|missing|invalid
  [LONG_STATE] save symbol=... qty=... price=...
  [LONG_STATE] clear reason=...
  [LONG_STATE] closing reason=...
  [LONG_STATE] closed reason=... → history
  [LONG_STATE] rollback reason=closing_failed
"""

import json
import os
import shutil
from datetime import datetime
from typing import Optional

from src.paths import get_state_path
from src.trading.pnl import compute_pnl  # X-08: 손익 계산 단일 진입점

# 상태 파일 경로 (archive/state/long_position_state.json)
STATE_FILE = get_state_path("long_position_state.json")

# 스키마 버전 (P1-622: SHORT와 통일)
SCHEMA_VERSION = 2


def _ensure_data_dir():
    """state 디렉토리 존재 확인 (paths.py에서 자동 생성)"""
    pass  # get_state_path()에서 디렉토리 생성됨


def _migrate_v1_to_v2(data: dict) -> dict:
    """P1-622: v1 → v2 마이그레이션 (SHORT 스키마 통일)"""
    data["version"] = 2
    # opened_at → entry_time 변환
    if "opened_at" in data and "entry_time" not in data:
        data["entry_time"] = data.pop("opened_at")
    # mode, opened_by 추가
    data.setdefault("mode", "long")
    data.setdefault("opened_by", "long")
    # saved_at 추가
    data.setdefault("saved_at", data.get("last_update_at", datetime.now().isoformat()))
    print(f"[LONG_STATE] migrated v1 -> v2")
    return data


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


def _save_raw(data: dict) -> bool:
    """P1-608: 내부용 state 파일 직접 쓰기"""
    try:
        _ensure_data_dir()
        data["last_update_at"] = datetime.now().isoformat()
        # P1-603: 원자적 쓰기
        try:
            from src.utils.state_utils import atomic_write_json
            if not atomic_write_json(STATE_FILE, data):
                raise Exception("atomic_write_json failed")
        except ImportError:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[LONG_STATE] _save_raw failed error={e}")
        return False


def load_position() -> Optional[dict]:
    """
    저장된 포지션 상태 로드

    P1-608: status 필드 포함 (OPEN/CLOSING/CLOSED)

    Returns:
        dict: 포지션 정보 또는 None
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

        # P1-622: 버전 체크 및 마이그레이션
        version = data.get("version", 1)
        if version < SCHEMA_VERSION:
            if version == 1:
                data = _migrate_v1_to_v2(data)
            # 마이그레이션 후 저장
            with open(STATE_FILE, "w", encoding="utf-8") as wf:
                json.dump(data, wf, indent=2, ensure_ascii=False)

        # P1-608: status 필드 기본값 보장
        data.setdefault("status", "OPEN")

        # P1-608: CLOSING 상태 경고 로그
        status = data.get("status", "OPEN")
        if status == "CLOSING":
            print(f"[LONG_STATE] load ok status=CLOSING symbol={data.get('symbol')} (매도 시도 중 중단됨 — 복구 필요)")
        else:
            # 표준 로그
            print(f"[LONG_STATE] load ok symbol={data.get('symbol')} qty={data.get('quantity', 0):.8f} price={data.get('entry_price', 0):,.0f} status={status}")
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
    entry_time: datetime = None,
    quantity: float = 0,
    highest_price: float = 0.0,
    trailing_active: bool = False,
    mode: str = "long",
    entry_reason: str = "",
    meta: dict = None,
    # 하위호환: opened_at 파라미터도 허용
    opened_at: datetime = None,
) -> bool:
    """
    포지션 상태 저장

    Args:
        symbol: 심볼
        entry_price: 진입가
        entry_time: 진입시각 (또는 opened_at)
        quantity: 수량
        highest_price: 트레일링용 고점
        trailing_active: 트레일링 활성화 여부
        mode: 진입 모드 (long/ai)
        entry_reason: 진입 사유
        meta: 추가 메타데이터

    Returns:
        bool: 성공 여부
    """
    try:
        _ensure_data_dir()
        now = datetime.now().isoformat()

        # 하위호환: opened_at → entry_time
        if entry_time is None and opened_at is not None:
            entry_time = opened_at
        if entry_time is None:
            entry_time = datetime.now()

        if highest_price <= 0:
            highest_price = entry_price

        data = {
            "version": SCHEMA_VERSION,
            "symbol": symbol,
            "entry_price": entry_price,
            "entry_time": entry_time.isoformat() if isinstance(entry_time, datetime) else entry_time,
            "quantity": quantity,
            "highest_price": highest_price,
            "trailing_active": trailing_active,
            "mode": mode,
            "status": "OPEN",
            "opened_by": mode,
            "entry_reason": entry_reason,
            "exit_reason": None,
            "last_update_at": now,
            "saved_at": now,
            "meta": meta or {},
        }
        # P1-603: 원자적 쓰기
        try:
            from src.utils.state_utils import atomic_write_json
            if not atomic_write_json(STATE_FILE, data):
                raise Exception("atomic_write_json failed")
        except ImportError:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        print(f"[LONG_STATE] save symbol={symbol} qty={quantity:.8f} price={entry_price:,.0f}")
        return True
    except Exception as e:
        print(f"[LONG_STATE] save failed reason=exception error={e}")
        return False


# ============================================
# P1-608: 라이프사이클 함수
# ============================================

def set_closing(reason: str = "") -> bool:
    """
    P1-608: 매도 주문 전송 전에 호출 — status를 CLOSING으로 변경

    Args:
        reason: 청산 사유

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            print("[LONG_STATE] set_closing failed reason=no_position")
            return False

        data["status"] = "CLOSING"
        data["exit_reason"] = reason
        result = _save_raw(data)
        if result:
            print(f"[LONG_STATE] closing reason={reason} symbol={data.get('symbol')}")
        return result
    except Exception as e:
        print(f"[LONG_STATE] set_closing failed error={e}")
        return False


def close_position(
    reason: str = "closed",
    exit_price: float = 0,
    exit_quantity: float = 0,
    pnl: float = None,  # X-08: 호출부 1회 계산값. None이면 여기서 계산(하위호환)
) -> bool:
    """
    P1-608: 매도 체결 확인 후 호출 — CLOSED 처리 + 히스토리 기록

    Args:
        reason: 청산 사유
        exit_price: 청산가
        exit_quantity: 청산 수량

    Returns:
        bool: 성공 여부
    """
    try:
        # state 읽기 (히스토리 기록용)
        data = None
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass

        # 히스토리 기록
        if data and data.get("symbol"):
            entry_price = data.get("entry_price", 0)
            quantity = exit_quantity if exit_quantity > 0 else data.get("quantity", 0)
            # P1-619: pnl 절대금액 계산 (원화) — 매수+매도 수수료 차감
            fee_rate = float(os.getenv("FEE_RATE", "0.0005"))
            fees = (entry_price + exit_price) * quantity * fee_rate
            # X-08: 호출부가 넘긴 값을 우선 사용한다. 없으면 계산(하위호환)
            if pnl is None:
                pnl = compute_pnl(entry_price, exit_price, quantity)
            pnl_pct = pnl / (entry_price * quantity) * 100 if entry_price > 0 and quantity > 0 else 0

            # HISTORY-SCHEMA-R01 (2026-11-07): 조립은 build_history_record 한 곳에서만
            from src.state.position_history import build_history_record
            history_record = build_history_record(
                track="LONG",
                symbol=data.get("symbol"),
                entry_price=entry_price,
                exit_price=exit_price,
                quantity=quantity,
                # 하위호환: 구버전 상태 파일은 opened_at 을 썼다
                entry_time=data.get("entry_time") or data.get("opened_at", ""),
                exit_reason=reason,
                pnl=pnl,
                pnl_pct=pnl_pct,
                entry_reason=data.get("entry_reason", ""),
                highest_price=data.get("highest_price"),
                meta=data.get("meta"),
            )

            try:
                from src.state.position_history import append_history
                append_history(history_record)
            except Exception as e:
                print(f"[LONG_STATE][WARN] history append failed error={e}")

        # state 파일 삭제
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
            print(f"[LONG_STATE] closed reason={reason}")
        else:
            print(f"[LONG_STATE] closed reason={reason} (already_empty)")

        return True
    except Exception as e:
        print(f"[LONG_STATE] close_position failed error={e}")
        return False


def rollback_closing() -> bool:
    """
    P1-608: 매도 실패 시 호출 — CLOSING → OPEN 복구

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            print("[LONG_STATE] rollback failed reason=no_position")
            return False

        if data.get("status") != "CLOSING":
            print(f"[LONG_STATE] rollback skipped reason=not_closing status={data.get('status')}")
            return False

        data["status"] = "OPEN"
        data["exit_reason"] = None
        result = _save_raw(data)
        if result:
            print(f"[LONG_STATE] rollback reason=closing_failed symbol={data.get('symbol')}")
        return result
    except Exception as e:
        print(f"[LONG_STATE] rollback failed error={e}")
        return False


def is_closing() -> bool:
    """P1-608: 현재 CLOSING 상태인지 확인"""
    try:
        if not os.path.exists(STATE_FILE):
            return False
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("status") == "CLOSING"
    except Exception:
        return False


def clear_position(reason: str = "closed", exit_price: float = 0) -> bool:
    """
    포지션 상태 삭제 (하위 호환 wrapper)

    P1-608: close_position()으로 위임하여 히스토리 기록 포함.
    P1-619: exit_price 파라미터 추가 (reconcile 시 pnl 계산용)

    Args:
        reason: 삭제 사유
        exit_price: 청산가 (P1-619)

    Returns:
        bool: 성공 여부
    """
    return close_position(reason=reason, exit_price=exit_price)


def update_highest_price(new_high: float) -> bool:
    """트레일링용 고점 업데이트"""
    try:
        data = load_position()
        if data:
            old_high = data.get("highest_price", 0)
            if new_high > old_high:
                data["highest_price"] = new_high
                return _save_raw(data)
        return True
    except Exception as e:
        print(f"[LONG_STATE][ERROR] update_highest failed: {e}")
    return False


def set_trailing_active(active: bool = True) -> bool:
    """트레일링 활성화 상태 업데이트"""
    try:
        data = load_position()
        if data:
            data["trailing_active"] = active
            result = _save_raw(data)
            if result:
                print(f"[LONG_STATE] trailing_active={active}")
            return result
    except Exception as e:
        print(f"[LONG_STATE][ERROR] set_trailing_active failed: {e}")
    return False


# ============================================
# P2-REFACTOR Phase 4: DCA 분할매수 상태 관리
# ============================================

def init_dca_info(total_tranches: int = 3, first_price: float = 0, first_quantity: float = 0, first_amount_krw: float = 0) -> bool:
    """
    DCA 최초 진입 시 dca 정보 초기화

    Args:
        total_tranches: 총 트랜치 수
        first_price: 1차 진입가
        first_quantity: 1차 수량
        first_amount_krw: 1차 투입 금액

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            print("[LONG_DCA] init failed: no position")
            return False

        data["dca"] = {
            "tranche_filled": 1,
            "total_tranches": total_tranches,
            "avg_price": first_price,
            "total_invested": first_amount_krw,
            "history": [
                {
                    "tranche": 1,
                    "price": first_price,
                    "quantity": first_quantity,
                    "amount_krw": first_amount_krw,
                    "time": datetime.now().isoformat(),
                }
            ],
        }
        result = _save_raw(data)
        if result:
            print(f"[LONG_DCA] init ok tranches=1/{total_tranches} avg={first_price:,.0f}")
        return result
    except Exception as e:
        print(f"[LONG_DCA] init failed error={e}")
        return False


def record_dca_fill(tranche: int, price: float, quantity: float, amount_krw: float) -> bool:
    """
    DCA 추가 매수 체결 기록

    평균단가 + 총수량 + 총투자금을 재계산하여 state에 반영.

    Args:
        tranche: 트랜치 번호 (2, 3, ...)
        price: 체결가
        quantity: 체결 수량
        amount_krw: 투입 금액

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            print("[LONG_DCA] record_fill failed: no position")
            return False

        dca = data.get("dca", {})
        history = dca.get("history", [])

        # 히스토리 추가
        history.append({
            "tranche": tranche,
            "price": price,
            "quantity": quantity,
            "amount_krw": amount_krw,
            "time": datetime.now().isoformat(),
        })

        # 평균단가 재계산 (가중평균)
        total_qty = sum(h["quantity"] for h in history)
        total_cost = sum(h["price"] * h["quantity"] for h in history)
        avg_price = total_cost / total_qty if total_qty > 0 else price
        total_invested = sum(h.get("amount_krw", 0) for h in history)

        dca["tranche_filled"] = tranche
        dca["avg_price"] = round(avg_price, 2)
        dca["total_invested"] = round(total_invested, 0)
        dca["history"] = history
        data["dca"] = dca

        # 메인 state에도 총수량 + 평균단가 동기화
        data["quantity"] = total_qty
        data["entry_price"] = round(avg_price, 2)

        result = _save_raw(data)
        if result:
            print(f"[LONG_DCA] fill ok tranche={tranche}/{dca.get('total_tranches', 3)} avg={avg_price:,.0f} total_qty={total_qty:.8f}")
        return result
    except Exception as e:
        print(f"[LONG_DCA] record_fill failed error={e}")
        return False


# ============================================
# POST-7: 분할 익절 (Graduated Take-Profit)
# ============================================

def record_partial_tp(stage: int, price: float, quantity: float) -> bool:
    """
    POST-7: 부분 익절 기록

    tp_history에 단계별 매도 기록을 추가하고, 남은 수량을 차감한다.

    Args:
        stage: TP 단계 (1, 2, 3)
        price: 체결가
        quantity: 매도 수량

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            print(f"[LONG_STATE] record_partial_tp failed: no position")
            return False

        tp_history = data.get("tp_history", [])

        # 초과 매도 방지
        old_qty = data.get("quantity", 0)
        if quantity > old_qty:
            print(f"[LONG_STATE][WARN] partial_tp quantity={quantity:.8f} > old_qty={old_qty:.8f}, clamping")
            quantity = old_qty

        tp_history.append({
            "stage": stage,
            "price": price,
            "quantity": quantity,
            "time": datetime.now().isoformat(),
        })
        data["tp_history"] = tp_history

        # 남은 수량 차감 (floating-point dust 방지)
        new_qty = round(max(0, old_qty - quantity), 8)
        data["quantity"] = new_qty

        result = _save_raw(data)
        if result:
            print(f"[LONG_STATE] partial_tp stage={stage} sold={quantity:.8f} remaining={new_qty:.8f} price={price:,.0f}")
        return result
    except Exception as e:
        print(f"[LONG_STATE] record_partial_tp failed error={e}")
        return False


def get_tp_stage() -> int:
    """
    POST-7: 현재까지 완료된 TP 단계 반환

    Returns:
        int: 0(미시작), 1(TP1 완료), 2(TP2 완료)
    """
    try:
        if not os.path.exists(STATE_FILE):
            return 0
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        tp_history = data.get("tp_history", [])
        if not tp_history:
            return 0
        return max(h.get("stage", 0) for h in tp_history)
    except Exception:
        return 0


def set_tp3_trailing_armed(armed: bool) -> bool:
    """POST-7: TP3 트레일링 활성화 상태 설정"""
    try:
        data = load_position()
        if not data:
            return False
        data["tp3_trailing_armed"] = armed
        return _save_raw(data)
    except Exception as e:
        print(f"[LONG_STATE] set_tp3_trailing_armed failed error={e}")
        return False


def update_tp3_highest(price: float) -> bool:
    """POST-7: TP3 트레일링 고점 추적"""
    try:
        data = load_position()
        if not data:
            return False
        current_highest = data.get("tp3_highest", 0)
        if price > current_highest:
            data["tp3_highest"] = price
            return _save_raw(data)
        return True
    except Exception as e:
        print(f"[LONG_STATE] update_tp3_highest failed error={e}")
        return False


def update_max_profit(profit_pct: float) -> bool:
    """
    POST-7: 최대 수익률 추적 (DCA 중단 조건용)

    Args:
        profit_pct: 현재 수익률 (0.03 = 3%)

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            return False
        current_max = data.get("max_profit_pct", 0)
        if profit_pct > current_max:
            data["max_profit_pct"] = profit_pct
            return _save_raw(data)
        return True
    except Exception as e:
        print(f"[LONG_STATE] update_max_profit failed error={e}")
        return False


def has_position() -> bool:
    """현재 LONG 포지션이 있는지 확인"""
    try:
        if not os.path.exists(STATE_FILE):
            return False
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return bool(data and data.get("symbol") and data.get("quantity", 0) > 0)
    except Exception:
        return False


def get_position_symbol() -> Optional[str]:
    """현재 LONG 포지션의 심볼 반환"""
    try:
        if not os.path.exists(STATE_FILE):
            return None
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data and data.get("quantity", 0) > 0:
            return data.get("symbol")
    except Exception:
        pass
    return None


# ============================================
# Reconcile 함수 (P1-595)
# ============================================

class ReconcileResult:
    """Reconcile 판정 결과"""
    KEEP = "KEEP"
    CLEARED = "CLEARED"
    FIXED = "FIXED"
    ADOPTED = "ADOPTED"
    SKIPPED = "SKIPPED"


def reconcile_position(
    actual_qty: float,
    actual_symbol: str = None,
    actual_avg_price: float = 0.0,
    dry_run: bool = False,
    tolerance_ratio: float = 0.001,
    tolerance_abs: float = 1e-8,
    recent_sell_price: float = 0.0,  # P1-619: 업비트에서 조회한 최근 매도가
    trading_stats=None,  # fix/ledger-reconcile: 제공 시 CLEARED 처리에서 매수 원금 복원
) -> tuple:
    """
    LONG 포지션 정합성 체크 (거래소 잔고 vs state)

    Args:
        recent_sell_price: P1-619 - 업비트 최근 매도 체결가 (reconcile_cleared 시 pnl 계산용)
        trading_stats: fix/ledger-reconcile - 제공 시 CLEARED 처리에서
                        매수 원금(open_buy_costs)을 ending_balance로 복원

    Returns:
        tuple: (ReconcileResult, reason_str)
    """
    state = load_position()
    state_exists = state is not None
    state_qty = state.get("quantity", 0) if state else 0
    state_symbol = state.get("symbol") if state else None
    state_entry_price = state.get("entry_price", 0) if state else 0

    # 허용 오차 계산
    tolerance = max(tolerance_abs, state_qty * tolerance_ratio) if state_qty > 0 else tolerance_abs

    # Case 1: state 없음 + 잔고 없음 → KEEP
    if not state_exists and actual_qty <= tolerance_abs:
        print(f"[LONG_RECONCILE] result=KEEP reason=no_state_no_balance")
        return (ReconcileResult.KEEP, "no_state_no_balance")

    # Case 2: state OPEN + 잔고 0 → CLEARED (심볼 일치 시에만)
    if state_exists and actual_qty <= tolerance_abs:
        # P1-621: 심볼 불일치면 스킵 (다른 심볼 루프에서 처리)
        if actual_symbol and state_symbol and actual_symbol != state_symbol:
            print(f"[LONG_RECONCILE] result=SKIPPED reason=symbol_mismatch state={state_symbol} check={actual_symbol}")
            return (ReconcileResult.SKIPPED, "symbol_mismatch")
        # P1-619: 최근 매도가로 pnl 계산
        exit_price_info = f" exit_price={recent_sell_price:,.0f}" if recent_sell_price > 0 else " exit_price=unknown"
        print(f"[LONG_RECONCILE] result=CLEARED reason=state_open_but_no_balance symbol={state_symbol}{exit_price_info}")
        if not dry_run:
            close_position(reason="reconcile_cleared", exit_price=recent_sell_price)
            # fix/ledger-reconcile: 매수 원금 복원 (복원 실패가 reconcile을 막지 않도록 격리)
            if trading_stats and state_symbol:
                try:
                    trading_stats.restore_open_cost(state_symbol, fallback_amount=state_entry_price * state_qty)
                except Exception as e:
                    print(f"[LONG_RECONCILE][WARN] restore_open_cost failed: {e}")
        return (ReconcileResult.CLEARED, "state_open_but_no_balance")

    # Case 3: state 없음 + 잔고 있음 → ADOPTED (LONG_SYMBOLS 체크)
    if not state_exists and actual_qty > tolerance_abs:
        # P1-618: LONG_SYMBOLS에 있는 심볼만 이어받기 (SHORT 포지션 충돌 방지)
        long_symbols_str = os.getenv("LONG_SYMBOLS", "KRW-BTC,KRW-ETH")
        long_symbols = [s.strip() for s in long_symbols_str.split(",") if s.strip()]

        if actual_symbol not in long_symbols:
            print(f"[LONG_RECONCILE] result=SKIPPED reason=not_long_symbol symbol={actual_symbol} long_symbols={long_symbols}")
            return (ReconcileResult.SKIPPED, "not_long_symbol")

        print(f"[LONG_RECONCILE] result=ADOPTED reason=no_state_but_has_balance symbol={actual_symbol} qty={actual_qty:.8f} avg_price={actual_avg_price:,.0f}")
        if not dry_run and actual_symbol:
            save_position(
                symbol=actual_symbol,
                entry_price=actual_avg_price,
                entry_time=datetime.now(),
                quantity=actual_qty,
                entry_reason="reconcile_adopted",
            )
        return (ReconcileResult.ADOPTED, "no_state_but_has_balance")

    # Case 4: state와 잔고 모두 있음 → 수량 비교 (심볼 일치 시에만)
    if state_exists and actual_qty > tolerance_abs:
        # P1-621: 심볼 불일치면 스킵
        if actual_symbol and state_symbol and actual_symbol != state_symbol:
            print(f"[LONG_RECONCILE] result=SKIPPED reason=symbol_mismatch state={state_symbol} check={actual_symbol}")
            return (ReconcileResult.SKIPPED, "symbol_mismatch")
        qty_diff = abs(state_qty - actual_qty)
        if qty_diff <= tolerance:
            print(f"[LONG_RECONCILE] result=KEEP reason=qty_match state={state_qty:.8f} actual={actual_qty:.8f}")
            return (ReconcileResult.KEEP, "qty_match")
        else:
            print(f"[LONG_RECONCILE] result=FIXED reason=qty_mismatch state={state_qty:.8f} actual={actual_qty:.8f} diff={qty_diff:.8f}")
            if not dry_run:
                state["quantity"] = actual_qty
                state["last_update_at"] = datetime.now().isoformat()
                with open(STATE_FILE, "w", encoding="utf-8") as f:
                    json.dump(state, f, indent=2, ensure_ascii=False)
            return (ReconcileResult.FIXED, "qty_mismatch")

    # Fallback
    print(f"[LONG_RECONCILE] result=SKIPPED reason=unknown_case")
    return (ReconcileResult.SKIPPED, "unknown_case")
