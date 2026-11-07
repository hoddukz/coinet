# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/multi_positions.py
"""
P1-610: 멀티 포지션 상태 관리

LONG/SHORT 각각 N개의 포지션을 동시에 관리한다.
기존 단일 포지션 모듈(long_position_state.py, short_position_state.py)과 병행 사용 가능.

파일:
  data/long_positions.json   - LONG 멀티 포지션
  data/short_positions.json  - SHORT 멀티 포지션

표준 로그 패턴:
  [LONG_MULTI] / [SHORT_MULTI] load|save|add|remove|update
"""

import json
import os
import uuid
from datetime import datetime
from typing import Optional, List, Dict
from dataclasses import dataclass, asdict, field

from src.paths import get_state_path
from src.trading.pnl import compute_pnl  # X-08: 손익 계산 단일 진입점


# ============================================
# 데이터 클래스
# ============================================

@dataclass
class Position:
    """개별 포지션 데이터"""
    id: str
    symbol: str
    status: str  # OPEN, CLOSING
    entry_price: float
    quantity: float
    entry_time: str
    entry_reason: str = ""
    exit_reason: Optional[str] = None
    allocation_pct: float = 1.0  # AI가 결정한 투입 비율
    used_reserve: bool = False   # 예비자금 사용 여부
    reserve_pct: float = 0.0     # 사용한 예비자금 비율
    highest_price: float = 0.0   # 트레일링용 고점
    trailing_active: bool = False
    meta: Dict = field(default_factory=dict)

    @staticmethod
    def create(
        symbol: str,
        entry_price: float,
        quantity: float,
        entry_reason: str = "",
        allocation_pct: float = 1.0,
        used_reserve: bool = False,
        reserve_pct: float = 0.0,
        meta: Dict = None
    ) -> "Position":
        """새 포지션 생성"""
        return Position(
            id=str(uuid.uuid4())[:8],
            symbol=symbol,
            status="OPEN",
            entry_price=entry_price,
            quantity=quantity,
            entry_time=datetime.now().isoformat(),
            entry_reason=entry_reason,
            allocation_pct=allocation_pct,
            used_reserve=used_reserve,
            reserve_pct=reserve_pct,
            highest_price=entry_price,
            meta=meta or {}
        )

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "Position":
        return Position(**data)


# ============================================
# 멀티 포지션 매니저
# ============================================

class MultiPositionManager:
    """
    멀티 포지션 관리자

    Usage:
        manager = MultiPositionManager("LONG")
        manager.add_position(symbol="KRW-BTC", entry_price=95000000, ...)
        positions = manager.get_open_positions()
        manager.set_closing(position_id, reason="take_profit")
        manager.close_position(position_id, exit_price=96000000)
    """

    SCHEMA_VERSION = 1

    def __init__(self, track: str):
        """
        Args:
            track: "LONG" 또는 "SHORT"
        """
        self.track = track.upper()
        self.log_prefix = f"[{self.track}_MULTI]"

        # 파일 경로 설정 (archive/state/{track}_positions.json)
        filename = f"{track.lower()}_positions.json"
        self.state_file = get_state_path(filename)

    def _ensure_data_dir(self):
        """state 디렉토리 존재 확인 (paths.py에서 자동 생성)"""
        pass  # get_state_path()에서 디렉토리 생성됨

    def _load_state(self) -> dict:
        """상태 파일 로드"""
        try:
            if not os.path.exists(self.state_file):
                return {"version": self.SCHEMA_VERSION, "positions": []}

            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)

            # 버전 체크
            if data.get("version", 1) < self.SCHEMA_VERSION:
                data = self._migrate(data)

            return data
        except json.JSONDecodeError as e:
            print(f"{self.log_prefix} load failed reason=corrupt_json error={e}")
            return {"version": self.SCHEMA_VERSION, "positions": []}
        except Exception as e:
            print(f"{self.log_prefix} load failed error={e}")
            return {"version": self.SCHEMA_VERSION, "positions": []}

    def _save_state(self, data: dict) -> bool:
        """상태 파일 저장"""
        try:
            self._ensure_data_dir()
            data["version"] = self.SCHEMA_VERSION
            data["last_update"] = datetime.now().isoformat()

            # 원자적 쓰기 시도
            try:
                from src.utils.state_utils import atomic_write_json
                if not atomic_write_json(self.state_file, data):
                    raise Exception("atomic_write_json failed")
            except ImportError:
                with open(self.state_file, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)

            return True
        except Exception as e:
            print(f"{self.log_prefix} save failed error={e}")
            return False

    def _migrate(self, data: dict) -> dict:
        """스키마 마이그레이션"""
        # 현재는 v1만 존재
        data["version"] = self.SCHEMA_VERSION
        return data

    # ============================================
    # 조회 메서드
    # ============================================

    def get_all_positions(self) -> List[Position]:
        """모든 포지션 반환"""
        state = self._load_state()
        return [Position.from_dict(p) for p in state.get("positions", [])]

    def get_open_positions(self) -> List[Position]:
        """OPEN 상태 포지션만 반환"""
        return [p for p in self.get_all_positions() if p.status == "OPEN"]

    def get_closing_positions(self) -> List[Position]:
        """CLOSING 상태 포지션만 반환"""
        return [p for p in self.get_all_positions() if p.status == "CLOSING"]

    def get_position_by_id(self, position_id: str) -> Optional[Position]:
        """ID로 포지션 조회"""
        for p in self.get_all_positions():
            if p.id == position_id:
                return p
        return None

    def get_position_by_symbol(self, symbol: str) -> Optional[Position]:
        """심볼로 포지션 조회 (OPEN/CLOSING만)"""
        for p in self.get_all_positions():
            if p.symbol == symbol and p.status in ("OPEN", "CLOSING"):
                return p
        return None

    def has_position(self, symbol: str) -> bool:
        """해당 심볼 포지션 보유 여부"""
        return self.get_position_by_symbol(symbol) is not None

    def count_positions(self) -> int:
        """현재 포지션 수 (OPEN + CLOSING)"""
        return len([p for p in self.get_all_positions() if p.status in ("OPEN", "CLOSING")])

    def get_symbols(self) -> List[str]:
        """보유 중인 심볼 목록"""
        return [p.symbol for p in self.get_all_positions() if p.status in ("OPEN", "CLOSING")]

    # ============================================
    # 포지션 관리 메서드
    # ============================================

    def add_position(
        self,
        symbol: str,
        entry_price: float,
        quantity: float,
        entry_reason: str = "",
        allocation_pct: float = 1.0,
        used_reserve: bool = False,
        reserve_pct: float = 0.0,
        meta: Dict = None
    ) -> Optional[Position]:
        """
        새 포지션 추가

        Returns:
            Position: 생성된 포지션, 실패 시 None
        """
        # 중복 체크
        if self.has_position(symbol):
            print(f"{self.log_prefix} add_position failed reason=duplicate symbol={symbol}")
            return None

        position = Position.create(
            symbol=symbol,
            entry_price=entry_price,
            quantity=quantity,
            entry_reason=entry_reason,
            allocation_pct=allocation_pct,
            used_reserve=used_reserve,
            reserve_pct=reserve_pct,
            meta=meta
        )

        state = self._load_state()
        state["positions"].append(position.to_dict())

        if self._save_state(state):
            print(f"{self.log_prefix} add symbol={symbol} qty={quantity:.8f} price={entry_price:,.0f} alloc={allocation_pct:.0%}")
            return position
        return None

    def set_closing(self, position_id: str, reason: str = "") -> bool:
        """
        P1-608: 매도 주문 전 CLOSING 상태로 변경
        """
        state = self._load_state()

        for p in state["positions"]:
            if p["id"] == position_id:
                if p["status"] != "OPEN":
                    print(f"{self.log_prefix} set_closing failed reason=not_open status={p['status']}")
                    return False

                p["status"] = "CLOSING"
                p["exit_reason"] = reason

                if self._save_state(state):
                    print(f"{self.log_prefix} closing id={position_id} symbol={p['symbol']} reason={reason}")
                    return True
                return False

        print(f"{self.log_prefix} set_closing failed reason=not_found id={position_id}")
        return False

    def rollback_closing(self, position_id: str) -> bool:
        """
        P1-608: 매도 실패 시 OPEN으로 복구
        """
        state = self._load_state()

        for p in state["positions"]:
            if p["id"] == position_id:
                if p["status"] != "CLOSING":
                    print(f"{self.log_prefix} rollback failed reason=not_closing status={p['status']}")
                    return False

                p["status"] = "OPEN"
                p["exit_reason"] = None

                if self._save_state(state):
                    print(f"{self.log_prefix} rollback id={position_id} symbol={p['symbol']}")
                    return True
                return False

        print(f"{self.log_prefix} rollback failed reason=not_found id={position_id}")
        return False

    def close_position(
        self,
        position_id: str,
        exit_price: float = 0,
        exit_quantity: float = 0,
        reason: str = "closed",
        record_history: bool = True,
        pnl: float = None,  # X-08: 호출부 1회 계산값. None이면 여기서 계산(하위호환)
    ) -> bool:
        """
        P1-608: 포지션 청산 + 히스토리 기록
        """
        state = self._load_state()

        position_data = None
        position_idx = -1

        for i, p in enumerate(state["positions"]):
            if p["id"] == position_id:
                position_data = p
                position_idx = i
                break

        if position_data is None:
            print(f"{self.log_prefix} close_position failed reason=not_found id={position_id}")
            return False

        # 히스토리 기록
        entry_price = position_data.get("entry_price", 0)
        quantity = exit_quantity if exit_quantity > 0 else position_data.get("quantity", 0)
        # pnl 절대금액 계산 (원화) — 매수+매도 수수료 차감
        fee_rate = float(os.getenv("FEE_RATE", "0.0005"))
        fees = (entry_price + exit_price) * quantity * fee_rate
        # X-08: 호출부가 넘긴 값을 우선 사용한다. 없으면 계산(하위호환)
        if pnl is None:
            pnl = compute_pnl(entry_price, exit_price, quantity)
        pnl_pct = pnl / (entry_price * quantity) * 100 if entry_price > 0 and quantity > 0 else 0

        if record_history:
            # HISTORY-SCHEMA-R01 (2026-11-07): 조립은 build_history_record 한 곳에서만
            from src.state.position_history import build_history_record
            history_record = build_history_record(
                track=self.track,
                symbol=position_data.get("symbol"),
                entry_price=entry_price,
                exit_price=exit_price,
                quantity=quantity,
                entry_time=position_data.get("entry_time", ""),
                exit_reason=reason,
                pnl=pnl,
                pnl_pct=pnl_pct,
                entry_reason=position_data.get("entry_reason", ""),
                highest_price=position_data.get("highest_price"),
                meta=position_data.get("meta"),
                extras={
                    "allocation_pct": position_data.get("allocation_pct", 1.0),
                    "used_reserve": position_data.get("used_reserve", False),
                },
            )

            try:
                from src.state.position_history import append_history
                append_history(history_record)
            except Exception as e:
                print(f"{self.log_prefix}[WARN] history append failed error={e}")

        # 포지션 제거
        state["positions"].pop(position_idx)

        if self._save_state(state):
            print(f"{self.log_prefix} closed id={position_id} symbol={position_data.get('symbol')} reason={reason} pnl={pnl_pct:+.2f}%")
            return True
        return False

    def update_position(self, position_id: str, **updates) -> bool:
        """
        포지션 필드 업데이트 (highest_price, trailing_active 등)
        """
        state = self._load_state()

        for p in state["positions"]:
            if p["id"] == position_id:
                for key, value in updates.items():
                    if key in p:
                        p[key] = value
                return self._save_state(state)

        return False

    # ============================================
    # P1-619: Reconcile (잔고 정합성 체크)
    # ============================================

    def reconcile_all(
        self,
        holdings: Dict[str, float],
        get_recent_sell_price_func=None,
        tolerance_pct: float = 0.01,
        trading_stats=None,
        dry_run: bool = False,
    ) -> Dict[str, str]:
        """
        P1-619: 모든 포지션에 대해 잔고 정합성 체크

        Args:
            holdings: 실제 보유 잔고 {symbol: quantity}
            get_recent_sell_price_func: 최근 매도가 조회 함수 (symbol, lookback_hours) -> float
            tolerance_pct: 수량 오차 허용 범위
            trading_stats: fix/ledger-reconcile - 제공 시 CLEARED 처리에서
                            매수 원금(open_buy_costs)을 ending_balance로 복원
            dry_run: CLEANUP-R02 A1 — True면 정합성 체크를 건너뛴다.
                     DRY_RUN에는 대조할 실제 거래소 잔고가 없다.

        Returns:
            dict: {position_id: result} - KEEP, CLEARED, FIXED, SKIPPED
        """
        results = {}
        positions = self.get_open_positions()

        if not positions:
            return results

        # CLEANUP-R02 A1 (2026-10-03): DRY_RUN 가드.
        #
        # DRY_RUN에서 trader.get_holdings()는 **항상 {}** 를 반환한다(trader.py:1019-1020).
        # 그 빈 dict를 "외부에서 매도됨"으로 해석하면 포지션이 매 사이클 CLEARED 된다.
        # 실제로 long_cycle.py의 호출이 `if ctx.dry_run/else` 블록 밖에 있어
        # 2026-04~10 내내 LONG 멀티 포지션이 매일 소멸했고, reconcile 복원 + 단일 계통의
        # 실제 매도가 겹쳐 장부에 돈이 생성됐다(21일간 +22,287원).
        #
        # 가드를 호출부가 아니라 **이 함수 안에** 둔다. 호출부 들여쓰기에 의존하면
        # 같은 실수가 반복된다. (short_cycle은 우연히 else 안에 있어 무사했다)
        if dry_run:
            print(f"{self.log_prefix} reconcile SKIPPED reason=dry_run "
                  f"(거래소 잔고 없음, {len(positions)}건 보존)")
            return {pos.id: "SKIPPED" for pos in positions}

        for pos in positions:
            symbol = pos.symbol
            position_id = pos.id
            state_qty = pos.quantity
            actual_qty = holdings.get(symbol, 0)

            # 오차 허용 범위 계산
            tolerance_abs = state_qty * tolerance_pct

            # Case 1: 잔고 있음 → KEEP
            if actual_qty > tolerance_abs:
                results[position_id] = "KEEP"
                continue

            # Case 2: 잔고 없음 → CLEARED (외부에서 매도됨)
            # Upbit API로 최근 매도가 조회
            exit_price = 0.0
            if get_recent_sell_price_func:
                try:
                    exit_price = get_recent_sell_price_func(symbol, 24) or 0.0
                except Exception as e:
                    print(f"{self.log_prefix}[WARN] get_recent_sell_price failed: {e}")

            # 2026-11-07: 이미 최종 청산이 기록된 포지션은 **기록을 건너뛴다.**
            # 멀티 계통이 단일 계통과 동기화되지 않아, 정상 청산된 포지션을
            # "거래소에서 사라졌다"고 보고 또 기록하던 중복(reconcile_* 13건)을 막는다.
            # 포지션 정리(clear)는 어느 쪽이든 그대로 한다 — 막으면 상태가 꼬인다.
            _already_closed = False
            try:
                from src.state.position_history import has_final_close_record
                _already_closed = has_final_close_record(
                    symbol, pos.entry_time)
            except Exception as e:
                # 판정 실패 시 기록하는 쪽으로 — 중복은 지울 수 있고 누락은 못 만든다
                print(f"{self.log_prefix}[WARN] 중복 판정 실패 error={e} → 기록 진행")

            print(f"{self.log_prefix} reconcile 기록판정 symbol={symbol} "
                  f"entry_time={pos.entry_time} already_closed={_already_closed} "
                  f"→ {'기록 건너뜀(중복)' if _already_closed else '기록'}")

            self.close_position(
                position_id=position_id,
                exit_price=exit_price,
                reason="reconcile_cleared",
                record_history=not _already_closed,
            )
            # fix/ledger-reconcile: 매수 원금 복원 (복원 실패가 reconcile을 막지 않도록 격리)
            if trading_stats:
                try:
                    trading_stats.restore_open_cost(symbol, fallback_amount=pos.entry_price * pos.quantity)
                except Exception as e:
                    print(f"{self.log_prefix}[WARN] restore_open_cost failed: {e}")
            results[position_id] = "CLEARED"
            print(f"{self.log_prefix} reconcile CLEARED id={position_id} symbol={symbol} exit_price={exit_price:,.0f}")

        return results

    # ============================================
    # 마이그레이션 헬퍼
    # ============================================

    def migrate_from_single(self, single_state_file: str) -> bool:
        """
        기존 단일 포지션 파일에서 마이그레이션

        Args:
            single_state_file: 기존 파일 경로 (long_position_state.json 등)
        """
        try:
            if not os.path.exists(single_state_file):
                return True  # 마이그레이션 할 것 없음

            with open(single_state_file, "r", encoding="utf-8") as f:
                old_data = json.load(f)

            if not old_data or not old_data.get("symbol"):
                return True  # 빈 파일

            # 이미 마이그레이션 됐는지 확인
            if self.has_position(old_data["symbol"]):
                print(f"{self.log_prefix} migrate skipped reason=already_exists symbol={old_data['symbol']}")
                return True

            # 포지션 추가
            position = self.add_position(
                symbol=old_data["symbol"],
                entry_price=old_data.get("entry_price", 0),
                quantity=old_data.get("quantity", 0),
                entry_reason=old_data.get("entry_reason", "migrated"),
                meta={"migrated_from": single_state_file}
            )

            if position:
                # 기존 파일 백업 후 삭제
                backup_path = single_state_file + f".migrated.{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                os.rename(single_state_file, backup_path)
                print(f"{self.log_prefix} migrated symbol={old_data['symbol']} backup={backup_path}")
                return True

            return False
        except Exception as e:
            print(f"{self.log_prefix} migrate failed error={e}")
            return False


# ============================================
# 편의 함수 (싱글톤 패턴)
# ============================================

_long_manager: Optional[MultiPositionManager] = None
_short_manager: Optional[MultiPositionManager] = None


def get_long_manager() -> MultiPositionManager:
    """LONG 멀티 포지션 매니저 싱글톤"""
    global _long_manager
    if _long_manager is None:
        _long_manager = MultiPositionManager("LONG")
    return _long_manager


def get_short_manager() -> MultiPositionManager:
    """SHORT 멀티 포지션 매니저 싱글톤"""
    global _short_manager
    if _short_manager is None:
        _short_manager = MultiPositionManager("SHORT")
    return _short_manager
