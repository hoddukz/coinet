# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/orders/conditional_engine.py

"""
P1-610 Phase5: 조건부 주문 엔진

기능:
- 조건 평가 (가격 변동, 시간 기반 등)
- 조건 충족 시 주문 실행
- 메인 루프에서 매 사이클 조건 체크

조건 유형:
- price_drop_N%: 현재가가 기준가 대비 N% 하락 시
- price_rise_N%: 현재가가 기준가 대비 N% 상승 시
- price_below_N: 현재가가 N원 이하일 때
- price_above_N: 현재가가 N원 이상일 때
- time_after_Nm: N분 후 (planned_order 제출 시점 기준)

사용 예시:
    from src.orders.conditional_engine import ConditionalOrderEngine

    engine = ConditionalOrderEngine()

    # 조건부 주문 추가
    engine.add_conditional_order(
        order_id="cond-001",
        symbol="KRW-BTC",
        side="BUY",
        condition="price_drop_5%",
        allocation=0.2,
        price_type="limit",
        target_price=95000000,
        track="LONG",
    )

    # 매 사이클에서 평가
    triggered = engine.evaluate_all(current_prices={"KRW-BTC": 94000000})
"""

import os
import re
import json
from typing import Optional, List, Dict, Any, Tuple, Callable
from dataclasses import dataclass, asdict, field
from datetime import datetime, timedelta

from src.config.paths import get_state_path

# 상태 파일 경로 (archive/state/conditional_orders.json)
DEFAULT_STATE_FILE = get_state_path("conditional_orders.json")


@dataclass
class ConditionalOrder:
    """조건부 주문"""
    order_id: str
    symbol: str
    side: str  # BUY / SELL
    condition: str  # 조건 문자열
    allocation: float  # 가용 예산 비율 (0.0 ~ 1.0)
    price_type: str = "limit"  # market / limit
    target_price: Optional[float] = None  # 지정가 (limit 시)
    track: str = ""  # LONG / SHORT
    position_id: str = ""  # 연관 포지션 ID
    reference_price: Optional[float] = None  # 기준가 (% 조건 평가용)
    created_at: str = ""  # 생성 시간
    triggered_at: Optional[str] = None  # 트리거 시간
    status: str = "pending"  # pending / triggered / executed / cancelled
    reason: str = ""  # 주문 사유
    metadata: Dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat()


class ConditionEvaluator:
    """조건 평가기"""

    @staticmethod
    def parse_condition(condition: str) -> Tuple[str, float]:
        """
        조건 문자열 파싱

        Args:
            condition: "price_drop_5%", "price_rise_10%", "price_below_90000000" 등

        Returns:
            (condition_type, value)
        """
        # price_drop_N% 패턴
        match = re.match(r"price_drop_(\d+(?:\.\d+)?)%", condition)
        if match:
            return "price_drop_pct", float(match.group(1))

        # price_rise_N% 패턴
        match = re.match(r"price_rise_(\d+(?:\.\d+)?)%", condition)
        if match:
            return "price_rise_pct", float(match.group(1))

        # price_below_N 패턴
        match = re.match(r"price_below_(\d+(?:\.\d+)?)", condition)
        if match:
            return "price_below", float(match.group(1))

        # price_above_N 패턴
        match = re.match(r"price_above_(\d+(?:\.\d+)?)", condition)
        if match:
            return "price_above", float(match.group(1))

        # time_after_Nm 패턴 (N분 후)
        match = re.match(r"time_after_(\d+)m", condition)
        if match:
            return "time_after_minutes", float(match.group(1))

        # time_after_Nh 패턴 (N시간 후)
        match = re.match(r"time_after_(\d+)h", condition)
        if match:
            return "time_after_minutes", float(match.group(1)) * 60

        return "unknown", 0

    @staticmethod
    def evaluate(
        order: ConditionalOrder,
        current_price: float,
        now: datetime = None,
    ) -> bool:
        """
        조건 평가

        Args:
            order: 조건부 주문
            current_price: 현재가
            now: 현재 시간 (기본: datetime.now())

        Returns:
            bool: 조건 충족 여부
        """
        if now is None:
            now = datetime.now()

        cond_type, value = ConditionEvaluator.parse_condition(order.condition)

        if cond_type == "price_drop_pct":
            if order.reference_price is None or order.reference_price == 0:
                return False
            drop_pct = (order.reference_price - current_price) / order.reference_price * 100
            return drop_pct >= value

        elif cond_type == "price_rise_pct":
            if order.reference_price is None or order.reference_price == 0:
                return False
            rise_pct = (current_price - order.reference_price) / order.reference_price * 100
            return rise_pct >= value

        elif cond_type == "price_below":
            return current_price <= value

        elif cond_type == "price_above":
            return current_price >= value

        elif cond_type == "time_after_minutes":
            created = datetime.fromisoformat(order.created_at)
            elapsed = (now - created).total_seconds() / 60
            return elapsed >= value

        return False


class ConditionalOrderEngine:
    """조건부 주문 엔진"""

    def __init__(self, state_file: str = None):
        self.state_file = state_file or os.path.normpath(DEFAULT_STATE_FILE)
        self._orders: Dict[str, ConditionalOrder] = {}
        self._load()

    def _load(self):
        """상태 파일 로드"""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for oid, order_data in data.get("orders", {}).items():
                        self._orders[oid] = ConditionalOrder(**order_data)
            except Exception as e:
                print(f"[COND_ENGINE] load error: {e}")
                self._orders = {}
        else:
            self._orders = {}

    def _save(self):
        """상태 파일 저장"""
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            data = {
                "updated_at": datetime.now().isoformat(),
                "orders": {oid: asdict(order) for oid, order in self._orders.items()},
            }
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[COND_ENGINE] save error: {e}")

    def add_conditional_order(
        self,
        order_id: str,
        symbol: str,
        side: str,
        condition: str,
        allocation: float,
        price_type: str = "limit",
        target_price: float = None,
        track: str = "",
        position_id: str = "",
        reference_price: float = None,
        reason: str = "",
        metadata: Dict = None,
    ) -> ConditionalOrder:
        """
        조건부 주문 추가

        Args:
            order_id: 주문 ID
            symbol: 종목 심볼
            side: BUY / SELL
            condition: 조건 문자열 (price_drop_5%, price_rise_10% 등)
            allocation: 가용 예산 비율
            price_type: market / limit
            target_price: 지정가
            track: LONG / SHORT
            position_id: 연관 포지션 ID
            reference_price: 기준가 (% 조건 평가용)
            reason: 주문 사유
            metadata: 추가 메타데이터

        Returns:
            ConditionalOrder: 생성된 조건부 주문
        """
        order = ConditionalOrder(
            order_id=order_id,
            symbol=symbol,
            side=side.upper(),
            condition=condition,
            allocation=allocation,
            price_type=price_type,
            target_price=target_price,
            track=track.upper() if track else "",
            position_id=position_id,
            reference_price=reference_price,
            reason=reason,
            metadata=metadata or {},
        )

        self._orders[order_id] = order
        self._save()

        print(f"[COND_ENGINE] ADD id={order_id} symbol={symbol} side={side} "
              f"condition={condition} allocation={allocation:.0%}")

        return order

    def get_order(self, order_id: str) -> Optional[ConditionalOrder]:
        """주문 조회"""
        return self._orders.get(order_id)

    def get_pending_orders(self) -> List[ConditionalOrder]:
        """대기 중인 조건부 주문 목록"""
        return [o for o in self._orders.values() if o.status == "pending"]

    def get_orders_by_symbol(self, symbol: str) -> List[ConditionalOrder]:
        """심볼별 조건부 주문"""
        return [o for o in self._orders.values() if o.symbol == symbol]

    def get_orders_by_position(self, position_id: str) -> List[ConditionalOrder]:
        """포지션별 조건부 주문"""
        return [o for o in self._orders.values() if o.position_id == position_id]

    def evaluate_all(
        self,
        current_prices: Dict[str, float],
        now: datetime = None,
    ) -> List[ConditionalOrder]:
        """
        모든 대기 주문의 조건 평가

        Args:
            current_prices: {symbol: price} 현재가 딕셔너리
            now: 현재 시간

        Returns:
            List[ConditionalOrder]: 트리거된 주문 목록
        """
        if now is None:
            now = datetime.now()

        triggered = []

        for order in self.get_pending_orders():
            current_price = current_prices.get(order.symbol)
            if current_price is None:
                continue

            if ConditionEvaluator.evaluate(order, current_price, now):
                order.status = "triggered"
                order.triggered_at = now.isoformat()
                triggered.append(order)

                print(f"[COND_ENGINE] TRIGGERED id={order.order_id} "
                      f"symbol={order.symbol} condition={order.condition} "
                      f"price={current_price:,.0f}")

        if triggered:
            self._save()

        return triggered

    def mark_as_executed(self, order_id: str) -> bool:
        """주문 실행 완료 처리"""
        order = self._orders.get(order_id)
        if not order:
            return False

        order.status = "executed"
        self._save()

        print(f"[COND_ENGINE] EXECUTED id={order_id}")
        return True

    def cancel_order(self, order_id: str) -> bool:
        """주문 취소"""
        order = self._orders.get(order_id)
        if not order:
            return False

        order.status = "cancelled"
        self._save()

        print(f"[COND_ENGINE] CANCELLED id={order_id}")
        return True

    def remove_order(self, order_id: str) -> bool:
        """주문 삭제"""
        if order_id in self._orders:
            del self._orders[order_id]
            self._save()
            print(f"[COND_ENGINE] REMOVED id={order_id}")
            return True
        return False

    def cancel_orders_by_position(self, position_id: str) -> int:
        """포지션 관련 모든 조건부 주문 취소"""
        cancelled = 0
        for order in self.get_orders_by_position(position_id):
            if order.status == "pending":
                order.status = "cancelled"
                cancelled += 1

        if cancelled:
            self._save()
            print(f"[COND_ENGINE] CANCELLED {cancelled} orders for position {position_id}")

        return cancelled

    def cleanup_old_orders(self, hours: int = 72) -> int:
        """
        오래된 완료/취소 주문 정리

        Args:
            hours: 유지 시간 (기본 72시간)

        Returns:
            int: 삭제된 주문 수
        """
        cutoff = datetime.now() - timedelta(hours=hours)
        to_remove = []

        for oid, order in self._orders.items():
            if order.status in ("executed", "cancelled"):
                created = datetime.fromisoformat(order.created_at)
                if created < cutoff:
                    to_remove.append(oid)

        for oid in to_remove:
            del self._orders[oid]

        if to_remove:
            self._save()
            print(f"[COND_ENGINE] CLEANUP removed {len(to_remove)} old orders")

        return len(to_remove)

    def count_pending(self) -> int:
        """대기 중인 주문 수"""
        return len(self.get_pending_orders())


# 싱글턴 인스턴스
_engine: Optional[ConditionalOrderEngine] = None


def get_conditional_engine() -> ConditionalOrderEngine:
    """전역 ConditionalOrderEngine 인스턴스 반환"""
    global _engine
    if _engine is None:
        _engine = ConditionalOrderEngine()
    return _engine


if __name__ == "__main__":
    # 테스트
    import tempfile

    print("=== ConditionalOrderEngine 테스트 ===\n")

    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = os.path.join(tmpdir, "test_cond.json")
        engine = ConditionalOrderEngine(state_file=test_file)

        # 1. 조건부 주문 추가 (5% 하락 시 매수)
        order1 = engine.add_conditional_order(
            order_id="cond-001",
            symbol="KRW-BTC",
            side="BUY",
            condition="price_drop_5%",
            allocation=0.2,
            price_type="limit",
            target_price=95000000,
            reference_price=100000000,  # 기준가 1억
            track="LONG",
            reason="물타기",
        )
        print(f"추가됨: {order1.order_id}")

        # 2. 조건 평가 (4% 하락 - 트리거 안 됨)
        triggered = engine.evaluate_all({"KRW-BTC": 96000000})
        print(f"4% 하락 시 트리거: {len(triggered)}개")

        # 3. 조건 평가 (6% 하락 - 트리거 됨)
        triggered = engine.evaluate_all({"KRW-BTC": 94000000})
        print(f"6% 하락 시 트리거: {len(triggered)}개")

        if triggered:
            print(f"  - {triggered[0].order_id}: {triggered[0].condition}")

        # 4. 실행 완료 처리
        engine.mark_as_executed("cond-001")

        # 5. 상태 확인
        order = engine.get_order("cond-001")
        print(f"최종 상태: {order.status}")

        # 6. 시간 기반 조건 테스트
        order2 = engine.add_conditional_order(
            order_id="cond-002",
            symbol="KRW-ETH",
            side="SELL",
            condition="time_after_0m",  # 즉시 트리거
            allocation=0.5,
            price_type="market",
            track="SHORT",
        )

        triggered = engine.evaluate_all({"KRW-ETH": 5000000})
        print(f"시간 조건 트리거: {len(triggered)}개")

    print("\n=== 테스트 완료 ===")
