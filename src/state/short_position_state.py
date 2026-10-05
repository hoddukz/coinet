# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/short_position_state.py
"""
P1-553: SHORT 포지션 상태 관리
P1-574: 스키마 버전 관리 및 마이그레이션
P1-584: SSOT 정리 - 표준 로그 패턴
P1-608: 포지션 라이프사이클 (OPEN → CLOSING → CLOSED + 히스토리)

SHORT 엔진의 포지션 상태를 파일로 영속화하여 재시작 시 복구한다.

표준 로그 패턴 (P1-584 R4):
  [SHORT_STATE] load ok|missing|invalid
  [SHORT_STATE] save symbol=... qty=... price=...
  [SHORT_STATE] clear reason=...
  [SHORT_STATE] closing reason=...
  [SHORT_STATE] closed reason=... → history
  [SHORT_STATE] rollback reason=closing_failed
"""

import json
import os
import shutil
from datetime import datetime
from typing import Optional
from dataclasses import asdict

from src.paths import get_state_path
from src.trading.pnl import compute_pnl  # X-08: 손익 계산 단일 진입점

# 상태 파일 경로 (archive/state/short_position_state.json)
STATE_FILE = get_state_path("short_position_state.json")

# P1-574: 현재 스키마 버전
SCHEMA_VERSION = 2


def _ensure_data_dir():
    """state 디렉토리 존재 확인 (paths.py에서 자동 생성)"""
    pass  # get_state_path()에서 디렉토리 생성됨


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


def _save_raw(data: dict) -> bool:
    """내부용: state 파일에 직접 쓰기 (atomic write)"""
    try:
        _ensure_data_dir()
        data["last_update_at"] = datetime.now().isoformat()
        from src.utils.state_utils import atomic_write_json
        if not atomic_write_json(STATE_FILE, data):
            raise Exception("atomic_write_json failed")
        return True
    except Exception as e:
        print(f"[SHORT_STATE] _save_raw failed error={e}")
        # fallback: 직접 쓰기 시도
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            print(f"[SHORT_STATE] _save_raw fallback OK")
            return True
        except Exception as e2:
            print(f"[SHORT_STATE] _save_raw fallback also failed error={e2}")
            return False


def load_position() -> Optional[dict]:
    """
    저장된 포지션 상태 로드 (P1-574: 버전 마이그레이션 지원)

    P1-584 R4: 표준 로그 출력
      [SHORT_STATE] load ok|missing|invalid

    P1-608: status 필드 포함 (OPEN/CLOSING/CLOSED)

    Returns:
        dict: 포지션 정보 또는 None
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
            from src.utils.state_utils import atomic_write_json
            atomic_write_json(STATE_FILE, data)

        # P1-608: status 필드 기본값 보장
        data.setdefault("status", "OPEN")

        # P1-608: CLOSING 상태 경고 로그
        status = data.get("status", "OPEN")
        if status == "CLOSING":
            print(f"[SHORT_STATE] load ok status=CLOSING symbol={data.get('symbol')} (매도 시도 중 중단됨 — 복구 필요)")
        else:
            # P1-584 R4: 표준 로그
            print(f"[SHORT_STATE] load ok symbol={data.get('symbol')} qty={data.get('quantity', 0):.8f} price={data.get('entry_price', 0):,.0f} status={status}")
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
    breakeven_guard_active: bool = False,  # Phase 1.2
    mode: str = "rule",
    entry_reason: str = "",
    meta: dict = None,
) -> bool:
    """
    포지션 상태 저장 (P1-553-R01 + P1-574 + Phase 1.2)

    Args:
        symbol: 심볼
        entry_price: 진입가
        entry_time: 진입시각
        quantity: 수량
        highest_price: 트레일링용 고점
        trailing_active: 트레일링 활성화 여부
        breakeven_guard_active: Phase 1.2 본절 가드 활성화 여부
        mode: 진입 모드 (rule/ai)
        entry_reason: P1-574 진입 사유
        meta: 추가 메타데이터 (LONG과 통일)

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
            "breakeven_guard_active": breakeven_guard_active,  # Phase 1.2
            "mode": mode,
            "status": "OPEN",
            "opened_by": mode,  # P1-574
            "entry_reason": entry_reason,  # P1-574
            "exit_reason": None,  # P1-574
            "last_update_at": now,  # P1-574
            "saved_at": now,
            "meta": meta or {},
        }
        from src.utils.state_utils import atomic_write_json
        atomic_write_json(STATE_FILE, data)
        # P1-584 R4: 표준 로그
        be_info = " be_guard=ON" if breakeven_guard_active else ""
        print(f"[SHORT_STATE] save symbol={symbol} qty={quantity:.8f} price={entry_price:,.0f}{be_info}")
        return True
    except Exception as e:
        print(f"[SHORT_STATE] save failed reason=exception error={e}")
        return False


# ============================================
# P1-608: 라이프사이클 함수
# ============================================

def set_closing(reason: str = "") -> bool:
    """
    P1-608: 매도 주문 전송 전에 호출 — status를 CLOSING으로 변경

    매도 주문 전에 의도를 기록하여, 컨테이너 다운 시 복구 근거를 남긴다.

    Args:
        reason: 청산 사유 (stop_loss, take_profit 등)

    Returns:
        bool: 성공 여부
    """
    try:
        data = load_position()
        if not data:
            print("[SHORT_STATE] set_closing failed reason=no_position")
            return False

        # 이미 CLOSING이면 거부 (PriceWatcher/메인 사이클 중복 방지)
        if data.get("status") == "CLOSING":
            print(f"[SHORT_STATE] set_closing rejected reason=already_closing")
            return False

        data["status"] = "CLOSING"
        data["exit_reason"] = reason
        result = _save_raw(data)
        if result:
            print(f"[SHORT_STATE] closing reason={reason} symbol={data.get('symbol')}")
        return result
    except Exception as e:
        print(f"[SHORT_STATE] set_closing failed error={e}")
        return False


def close_position(
    reason: str = "closed",
    exit_price: float = 0,
    exit_quantity: float = 0,
    pnl: float = None,  # X-08: 호출부 1회 계산값. None이면 여기서 계산(하위호환)
) -> bool:
    """
    P1-608: 매도 체결 확인 후 호출 — CLOSED 처리 + 히스토리 기록

    1. 현재 state를 읽어 히스토리 레코드 생성
    2. position_history에 append
    3. state 파일 삭제

    Args:
        reason: 청산 사유
        exit_price: 청산가 (0이면 미기록)
        exit_quantity: 청산 수량 (0이면 state 수량 사용)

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

            # Phase 3B LIVE: MFE (Maximum Favorable Excursion) 계산
            highest_price = data.get("highest_price", entry_price)
            mfe_pct = ((highest_price - entry_price) / entry_price * 100) if entry_price > 0 else 0

            # Phase 3B LIVE: 진입 시 메타데이터 가져오기
            entry_meta = data.get("meta", {})

            history_record = {
                "track": "SHORT",
                "symbol": data.get("symbol"),
                "entry_price": entry_price,
                "exit_price": exit_price,
                "quantity": quantity,
                "entry_time": data.get("entry_time", ""),
                "exit_time": datetime.now().isoformat(),
                "exit_reason": reason,
                "pnl_pct": round(pnl_pct, 4),
                "pnl": round(pnl, 0),  # P1-619: 절대금액
                "entry_reason": data.get("entry_reason", ""),
                # Phase 3B LIVE: 분석용 추가 필드
                "mfe_pct": round(mfe_pct, 4),  # 최고 수익률 (고점 기준)
                "highest_price": highest_price,  # 보유 중 최고가
                "entry_rsi": entry_meta.get("rsi"),  # 진입 시 RSI
                "entry_rsi_slope": entry_meta.get("rsi_slope"),  # RSI 기울기
                "target_tp_pct": entry_meta.get("expected_gain_pct"),  # 목표 익절%
            }

            try:
                from src.state.position_history import append_history
                append_history(history_record)
            except Exception as e:
                print(f"[SHORT_STATE][WARN] history append failed error={e}")

            # Phase 3B LIVE: 가드레일 기록
            # R-02(2026-08-23 감사): 가드레일은 "실제 거래 결과"만 기록해야 한다.
            #  (a) reconcile_* 은 유령 포지션 정리(실거래 아님) → 기록 자체를 스킵.
            #      기록하면 exit_reason != "stop_loss" 이므로 consecutive_sl/sl_cooldown이
            #      리셋되어 연속 손절 쿨다운(24h)이 통째로 풀린다.
            #  (b) recovered_closing_<원인> 은 실거래이지만 접두사 때문에 SL로 인식되지 않아
            #      역시 쿨다운을 리셋한다 → 원래 청산 사유로 되돌려 전달.
            try:
                from src.state import short_guardrail_state
                _reason_str = str(reason or "")
                if _reason_str.startswith("reconcile_"):
                    print(f"[SHORT_STATE] guardrail skip reason={_reason_str} (정리성 청산, 실거래 아님)")
                else:
                    _guard_reason = _reason_str
                    if _guard_reason.startswith("recovered_closing_"):
                        _guard_reason = _guard_reason[len("recovered_closing_"):]
                    short_guardrail_state.record_trade_result(
                        pnl=round(pnl, 0),
                        exit_reason=_guard_reason,
                    )
            except Exception as e:
                print(f"[SHORT_STATE][WARN] guardrail record failed error={e}")

        # state 파일 삭제
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
            print(f"[SHORT_STATE] closed reason={reason}")
        else:
            print(f"[SHORT_STATE] closed reason={reason} (already_empty)")

        return True
    except Exception as e:
        print(f"[SHORT_STATE] close_position failed error={e}")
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
            print("[SHORT_STATE] rollback failed reason=no_position")
            return False

        if data.get("status") != "CLOSING":
            print(f"[SHORT_STATE] rollback skipped reason=not_closing status={data.get('status')}")
            return False

        data["status"] = "OPEN"
        data["exit_reason"] = None
        result = _save_raw(data)
        if result:
            print(f"[SHORT_STATE] rollback reason=closing_failed symbol={data.get('symbol')}")
        return result
    except Exception as e:
        print(f"[SHORT_STATE] rollback failed error={e}")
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
            return _save_raw(data)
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
            return _save_raw(data)
    except Exception as e:
        print(f"[SHORT_STATE][ERROR] set_trailing_active failed: {e}")
    return False
