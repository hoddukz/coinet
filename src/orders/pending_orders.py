# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/orders/pending_orders.py

"""
P1-610 Phase5: 미체결 주문 상태 관리

기능:
- 지정가 주문 제출 시 pending_orders.json에 기록
- 주기적으로 체결/만료 상태 체크
- 만료 시 취소 또는 시장가 전환 처리

사용 예시:
    from src.orders.pending_orders import get_pending_order_manager

    manager = get_pending_order_manager()

    # 주문 추가
    manager.add_order(
        uuid="xxx",
        symbol="KRW-BTC",
        side="BUY",
        price=90000000,
        quantity=0.001,
        expire_minutes=60,
        fallback="market",
    )

    # 만료된 주문 조회
    expired = manager.get_expired_orders()

    # 주문 상태 업데이트
    manager.update_order_state("xxx", "done")
"""

import os
import json
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, asdict, field
from datetime import datetime, timedelta

from src.config.paths import get_state_path

# 상태 파일 경로 (archive/state/pending_orders.json)
DEFAULT_STATE_FILE = get_state_path("pending_orders.json")


@dataclass
class PendingOrder:
    """미체결 지정가 주문"""
    uuid: str
    symbol: str
    side: str  # BUY / SELL
    price: float  # 지정가
    quantity: float  # 주문 수량
    submitted_at: str  # ISO 형식 시간
    expire_at: str  # 만료 시간
    fallback: str  # 만료 시 처리: "market" / "cancel"
    state: str = "wait"  # wait / done / cancel / expired
    executed_volume: float = 0  # 체결 수량
    track: str = ""  # LONG / SHORT
    position_id: str = ""  # 연관 포지션 ID
    metadata: Dict = field(default_factory=dict)

    @property
    def is_expired(self) -> bool:
        """만료 여부"""
        now = datetime.now()
        expire_dt = datetime.fromisoformat(self.expire_at)
        return now >= expire_dt

    @property
    def is_waiting(self) -> bool:
        return self.state == "wait"

    @property
    def is_done(self) -> bool:
        return self.state == "done"

    @property
    def remaining_volume(self) -> float:
        return max(0, self.quantity - self.executed_volume)


class PendingOrderManager:
    """미체결 주문 관리자"""

    def __init__(self, state_file: str = None):
        self.state_file = state_file or os.path.normpath(DEFAULT_STATE_FILE)
        self._orders: Dict[str, PendingOrder] = {}
        self._load()

    def _load(self):
        """상태 파일 로드"""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for uuid, order_data in data.get("orders", {}).items():
                        self._orders[uuid] = PendingOrder(**order_data)
            except Exception as e:
                print(f"[PENDING_ORDERS] load error: {e}")
                self._orders = {}
        else:
            self._orders = {}

    def _save(self):
        """상태 파일 저장"""
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            data = {
                "updated_at": datetime.now().isoformat(),
                "orders": {uuid: asdict(order) for uuid, order in self._orders.items()},
            }
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[PENDING_ORDERS] save error: {e}")

    def add_order(
        self,
        uuid: str,
        symbol: str,
        side: str,
        price: float,
        quantity: float,
        expire_minutes: int = 60,
        fallback: str = "cancel",
        track: str = "",
        position_id: str = "",
        metadata: Dict = None,
    ) -> PendingOrder:
        """
        미체결 주문 추가

        Args:
            uuid: 주문 UUID
            symbol: 종목 심볼
            side: BUY / SELL
            price: 지정가
            quantity: 주문 수량
            expire_minutes: 만료 시간 (분)
            fallback: 만료 시 처리 ("market" / "cancel")
            track: LONG / SHORT
            position_id: 연관 포지션 ID
            metadata: 추가 메타데이터

        Returns:
            PendingOrder: 생성된 주문 객체
        """
        now = datetime.now()
        expire_at = now + timedelta(minutes=expire_minutes)

        order = PendingOrder(
            uuid=uuid,
            symbol=symbol,
            side=side.upper(),
            price=price,
            quantity=quantity,
            submitted_at=now.isoformat(),
            expire_at=expire_at.isoformat(),
            fallback=fallback,
            state="wait",
            track=track.upper() if track else "",
            position_id=position_id,
            metadata=metadata or {},
        )

        self._orders[uuid] = order
        self._save()

        print(f"[PENDING_ORDERS] ADD uuid={uuid} symbol={symbol} side={side} "
              f"price={price:,.0f} qty={quantity:.8f} expire={expire_minutes}min")

        return order

    def get_order(self, uuid: str) -> Optional[PendingOrder]:
        """주문 조회"""
        return self._orders.get(uuid)

    def get_all_orders(self) -> List[PendingOrder]:
        """전체 주문 목록"""
        return list(self._orders.values())

    def get_waiting_orders(self) -> List[PendingOrder]:
        """대기 중인 주문 목록"""
        return [o for o in self._orders.values() if o.is_waiting]

    def get_expired_orders(self) -> List[PendingOrder]:
        """만료된 대기 주문 목록"""
        return [o for o in self._orders.values() if o.is_waiting and o.is_expired]

    def get_orders_by_symbol(self, symbol: str) -> List[PendingOrder]:
        """심볼별 주문 목록"""
        return [o for o in self._orders.values() if o.symbol == symbol]

    def get_orders_by_track(self, track: str) -> List[PendingOrder]:
        """트랙별 주문 목록"""
        track = track.upper()
        return [o for o in self._orders.values() if o.track == track]

    def update_order_state(
        self,
        uuid: str,
        state: str,
        executed_volume: float = None,
    ) -> bool:
        """
        주문 상태 업데이트

        Args:
            uuid: 주문 UUID
            state: 새 상태 ("wait", "done", "cancel", "expired")
            executed_volume: 체결 수량 (선택)

        Returns:
            bool: 성공 여부
        """
        order = self._orders.get(uuid)
        if not order:
            return False

        old_state = order.state
        order.state = state

        if executed_volume is not None:
            order.executed_volume = executed_volume

        self._save()

        print(f"[PENDING_ORDERS] UPDATE uuid={uuid} state={old_state}→{state}")
        return True

    def remove_order(self, uuid: str) -> bool:
        """주문 제거"""
        if uuid in self._orders:
            del self._orders[uuid]
            self._save()
            print(f"[PENDING_ORDERS] REMOVE uuid={uuid}")
            return True
        return False

    def mark_as_done(self, uuid: str, executed_volume: float = None) -> bool:
        """체결 완료 처리"""
        order = self._orders.get(uuid)
        if not order:
            return False

        if executed_volume is None:
            executed_volume = order.quantity

        return self.update_order_state(uuid, "done", executed_volume)

    def mark_as_cancelled(self, uuid: str) -> bool:
        """취소 처리"""
        return self.update_order_state(uuid, "cancel")

    def mark_as_expired(self, uuid: str) -> bool:
        """만료 처리"""
        return self.update_order_state(uuid, "expired")

    def cleanup_old_orders(self, hours: int = 24) -> int:
        """
        오래된 완료/취소/만료 주문 정리

        Args:
            hours: 유지 시간 (기본 24시간)

        Returns:
            int: 삭제된 주문 수
        """
        cutoff = datetime.now() - timedelta(hours=hours)
        to_remove = []

        for uuid, order in self._orders.items():
            if order.state in ("done", "cancel", "expired"):
                submitted = datetime.fromisoformat(order.submitted_at)
                if submitted < cutoff:
                    to_remove.append(uuid)

        for uuid in to_remove:
            del self._orders[uuid]

        if to_remove:
            self._save()
            print(f"[PENDING_ORDERS] CLEANUP removed {len(to_remove)} old orders")

        return len(to_remove)

    def count_waiting(self) -> int:
        """대기 중인 주문 수"""
        return len(self.get_waiting_orders())

    def count_by_symbol(self, symbol: str) -> int:
        """심볼별 대기 주문 수"""
        return len([o for o in self.get_waiting_orders() if o.symbol == symbol])


# 싱글턴 인스턴스
_manager: Optional[PendingOrderManager] = None


def get_pending_order_manager() -> PendingOrderManager:
    """전역 PendingOrderManager 인스턴스 반환"""
    global _manager
    if _manager is None:
        _manager = PendingOrderManager()
    return _manager


if __name__ == "__main__":
    # 테스트
    import tempfile

    print("=== PendingOrderManager 테스트 ===\n")

    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = os.path.join(tmpdir, "test_pending.json")
        manager = PendingOrderManager(state_file=test_file)

        # 1. 주문 추가
        order1 = manager.add_order(
            uuid="test-001",
            symbol="KRW-BTC",
            side="BUY",
            price=90000000,
            quantity=0.001,
            expire_minutes=60,
            fallback="market",
            track="LONG",
        )
        print(f"추가됨: {order1.uuid}")

        # 2. 대기 주문 확인
        waiting = manager.get_waiting_orders()
        print(f"대기 주문 수: {len(waiting)}")

        # 3. 상태 업데이트
        manager.update_order_state("test-001", "done", executed_volume=0.001)

        # 4. 완료 확인
        order = manager.get_order("test-001")
        print(f"상태: {order.state}, 체결량: {order.executed_volume}")

        # 5. 정리
        removed = manager.cleanup_old_orders(hours=0)
        print(f"정리된 주문 수: {removed}")

    print("\n=== 테스트 완료 ===")
