# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/portfolio/multi_allocator.py
"""
P1-610: 멀티 포지션 예산 할당기

역할:
- 트랙별 가용 예산 계산 (기존 포지션 제외)
- AI allocation 값을 실제 금액으로 변환
- 예비자금 사용 가능 여부 및 금액 계산
- 최대 포지션 수 체크

사용:
    allocator = MultiAllocator("LONG", total_krw=1_000_000)
    result = allocator.calculate_buy_amount(
        allocation=0.5,  # AI가 결정한 비율
        use_reserve=True,
        reserve_allocation=0.1,
        ai_confidence=0.85
    )
"""

import os
from dataclasses import dataclass
from typing import Optional, List, Dict

from src.config import (
    get_long_max_positions,
    get_short_max_positions,
    get_reserve_ratio,
    get_reserve_max_use_per_track,
    get_reserve_min_confidence,
)
from src.state.multi_positions import (
    get_long_manager,
    get_short_manager,
    MultiPositionManager,
    Position,
)


@dataclass
class AllocationResult:
    """예산 할당 결과"""
    can_buy: bool
    reason: str
    base_amount: float = 0  # 기본 예산에서 투입액
    reserve_amount: float = 0  # 예비자금에서 투입액
    total_amount: float = 0  # 총 투입액
    allocation_pct: float = 0  # AI 결정 비율
    used_reserve: bool = False
    reserve_pct: float = 0  # 사용한 예비자금 비율


class MultiAllocator:
    """멀티 포지션 예산 할당기"""

    def __init__(self, track: str, total_krw: float):
        """
        Args:
            track: "LONG" 또는 "SHORT"
            total_krw: 전체 자산 (원화 + 코인 평가액)
        """
        self.track = track.upper()
        self.total_krw = total_krw
        self.log_prefix = f"[{self.track}_ALLOC]"

        # 환경변수에서 설정 로드
        self.reserve_ratio = get_reserve_ratio()
        self.max_reserve_per_track = get_reserve_max_use_per_track()
        self.min_confidence_for_reserve = get_reserve_min_confidence()

        # 트랙별 설정
        if self.track == "LONG":
            self.track_ratio = self._parse_float("LONG_TRACK_RATIO", 0.30)
            self.max_positions = get_long_max_positions()
            self.manager = get_long_manager()
            self.min_order_krw = self._parse_float("LONG_ORDER_KRW", 10000)
        else:  # SHORT
            self.track_ratio = self._parse_float("SHORT_TRACK_RATIO", 0.40)
            self.max_positions = get_short_max_positions()
            self.manager = get_short_manager()
            self.min_order_krw = self._parse_float("SHORT_ORDER_KRW", 10000)

        # 예산 계산
        self._calculate_budgets()

    def _parse_float(self, key: str, default: float) -> float:
        """환경변수 float 파싱"""
        try:
            return float(os.getenv(key, str(default)))
        except ValueError:
            return default

    def _calculate_budgets(self):
        """예산 계산"""
        # 전체 예비자금
        self.total_reserve = self.total_krw * self.reserve_ratio

        # 트랙 예산
        self.track_budget = self.total_krw * self.track_ratio

        # 현재 노출 (포지션 평가액)
        positions = self.manager.get_open_positions()
        self.current_exposure = sum(p.entry_price * p.quantity for p in positions)

        # 가용 예산 (트랙 예산 - 현재 노출)
        self.available_budget = max(0, self.track_budget - self.current_exposure)

        # 트랙당 사용 가능한 예비자금
        self.track_reserve_limit = self.total_reserve * self.max_reserve_per_track

        print(f"{self.log_prefix} total={self.total_krw:,.0f} track_budget={self.track_budget:,.0f} "
              f"exposure={self.current_exposure:,.0f} available={self.available_budget:,.0f}")
        print(f"{self.log_prefix} reserve_total={self.total_reserve:,.0f} "
              f"track_reserve_limit={self.track_reserve_limit:,.0f}")

    def can_open_position(self, symbol: str = None) -> tuple:
        """
        새 포지션 오픈 가능 여부

        Returns:
            tuple: (can_open, reason)
        """
        current_count = self.manager.count_positions()

        # 최대 포지션 수 체크
        if current_count >= self.max_positions:
            return False, f"max_positions reached ({current_count}/{self.max_positions})"

        # 심볼 중복 체크
        if symbol and self.manager.has_position(symbol):
            return False, f"position already exists for {symbol}"

        return True, f"slots available ({current_count}/{self.max_positions})"

    def calculate_buy_amount(
        self,
        allocation: float = 1.0,
        use_reserve: bool = False,
        reserve_allocation: float = 0.0,
        ai_confidence: float = 0.0,
        min_order: float = None,
    ) -> AllocationResult:
        """
        매수 금액 계산

        Args:
            allocation: 가용 예산 대비 투입 비율 (0.0 ~ 1.0)
            use_reserve: 예비자금 사용 여부
            reserve_allocation: 예비자금 투입 비율 (0.0 ~ 0.15)
            ai_confidence: AI 확신도 (0.0 ~ 1.0)
            min_order: 최소 주문 금액 (None이면 기본값 사용)

        Returns:
            AllocationResult
        """
        min_order_krw = min_order or self.min_order_krw

        # allocation 클램프 (0~1)
        allocation = max(0.0, min(1.0, allocation))

        # 기본 예산에서 투입액
        base_amount = self.available_budget * allocation

        # 예비자금 계산
        reserve_amount = 0.0
        actual_reserve_pct = 0.0
        used_reserve = False

        if use_reserve and reserve_allocation > 0:
            # 예비자금 사용 조건: 확신도 80% 이상
            if ai_confidence >= self.min_confidence_for_reserve:
                # reserve_allocation 클램프 (0~15%)
                reserve_allocation = max(0.0, min(self.max_reserve_per_track, reserve_allocation))

                # 예비자금 투입액
                reserve_amount = self.total_reserve * reserve_allocation
                actual_reserve_pct = reserve_allocation
                used_reserve = True

                print(f"{self.log_prefix} reserve_approved: confidence={ai_confidence:.0%} >= "
                      f"{self.min_confidence_for_reserve:.0%}, amount={reserve_amount:,.0f}")
            else:
                print(f"{self.log_prefix} reserve_denied: confidence={ai_confidence:.0%} < "
                      f"{self.min_confidence_for_reserve:.0%}")

        total_amount = base_amount + reserve_amount

        # 최소 주문 금액 체크
        if total_amount < min_order_krw:
            return AllocationResult(
                can_buy=False,
                reason=f"amount too small ({total_amount:,.0f} < {min_order_krw:,.0f})",
                base_amount=base_amount,
                reserve_amount=reserve_amount,
                total_amount=total_amount,
                allocation_pct=allocation,
            )

        print(f"{self.log_prefix} buy_amount: base={base_amount:,.0f} reserve={reserve_amount:,.0f} "
              f"total={total_amount:,.0f} allocation={allocation:.0%}")

        return AllocationResult(
            can_buy=True,
            reason="ok",
            base_amount=base_amount,
            reserve_amount=reserve_amount,
            total_amount=total_amount,
            allocation_pct=allocation,
            used_reserve=used_reserve,
            reserve_pct=actual_reserve_pct,
        )

    def get_positions_for_exit_check(self) -> List[Position]:
        """청산 체크가 필요한 포지션 목록 (OPEN + CLOSING)"""
        return self.manager.get_open_positions() + self.manager.get_closing_positions()

    def get_portfolio_summary(self) -> Dict:
        """포트폴리오 요약"""
        positions = self.manager.get_open_positions()

        return {
            "track": self.track,
            "total_krw": self.total_krw,
            "track_budget": self.track_budget,
            "available_budget": self.available_budget,
            "current_exposure": self.current_exposure,
            "reserve_total": self.total_reserve,
            "reserve_limit_per_track": self.track_reserve_limit,
            "position_count": len(positions),
            "max_positions": self.max_positions,
            "positions": [
                {
                    "id": p.id,
                    "symbol": p.symbol,
                    "entry_price": p.entry_price,
                    "quantity": p.quantity,
                    "allocation_pct": p.allocation_pct,
                    "used_reserve": p.used_reserve,
                }
                for p in positions
            ],
        }


def create_long_allocator(total_krw: float) -> MultiAllocator:
    """LONG 트랙 할당기 생성"""
    return MultiAllocator("LONG", total_krw)


def create_short_allocator(total_krw: float) -> MultiAllocator:
    """SHORT 트랙 할당기 생성"""
    return MultiAllocator("SHORT", total_krw)
