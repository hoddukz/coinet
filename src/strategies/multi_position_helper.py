# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/multi_position_helper.py
"""
P1-610: 멀티 포지션 헬퍼 함수

기존 main.py의 사이클 함수와 통합하기 위한 헬퍼 모듈.
단계적으로 기능을 추가하여 기존 코드와 호환성을 유지함.

사용 예시:
    from src.strategies.multi_position_helper import (
        prepare_multi_position_context,
        calculate_buy_amount_from_decision,
        record_multi_position,
    )
"""

import os
from typing import Optional, Dict, Any, List
from dataclasses import asdict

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
    Position,
)
from src.portfolio.multi_allocator import (
    MultiAllocator,
    AllocationResult,
)


def get_multi_position_context(
    track: str,
    total_krw: float,
) -> Dict[str, Any]:
    """
    AI에게 전달할 멀티 포지션 컨텍스트 생성

    Args:
        track: "LONG" 또는 "SHORT"
        total_krw: 전체 자산

    Returns:
        dict: MarketContext에 추가할 필드들
    """
    track = track.upper()

    # 설정 로드
    reserve_ratio = get_reserve_ratio()
    max_reserve_use = get_reserve_max_use_per_track()

    if track == "LONG":
        track_ratio = float(os.getenv("LONG_TRACK_RATIO", "0.30"))
        max_positions = get_long_max_positions()
        manager = get_long_manager()
    else:
        track_ratio = float(os.getenv("SHORT_TRACK_RATIO", "0.40"))
        max_positions = get_short_max_positions()
        manager = get_short_manager()

    # 예산 계산
    track_budget = total_krw * track_ratio
    reserve_fund = total_krw * reserve_ratio

    # 현재 포지션
    positions = manager.get_open_positions() + manager.get_closing_positions()
    current_exposure = sum(p.entry_price * p.quantity for p in positions)
    available_budget = max(0, track_budget - current_exposure)

    # 포지션 정보
    current_positions = [
        {
            "id": p.id,
            "symbol": p.symbol,
            "status": p.status,
            "entry_price": p.entry_price,
            "quantity": p.quantity,
            "allocation_pct": p.allocation_pct,
            "used_reserve": p.used_reserve,
        }
        for p in positions
    ]

    return {
        "available_budget": available_budget,
        "reserve_fund": reserve_fund,
        "max_reserve_use": max_reserve_use,
        "current_positions": current_positions,
        "max_positions": max_positions,
    }


def can_open_new_position(track: str, symbol: str = None) -> tuple:
    """
    새 포지션 오픈 가능 여부 체크

    Returns:
        tuple: (can_open: bool, reason: str)
    """
    track = track.upper()

    if track == "LONG":
        max_positions = get_long_max_positions()
        manager = get_long_manager()
    else:
        max_positions = get_short_max_positions()
        manager = get_short_manager()

    current_count = manager.count_positions()

    if current_count >= max_positions:
        return False, f"max_positions reached ({current_count}/{max_positions})"

    if symbol and manager.has_position(symbol):
        return False, f"position already exists for {symbol}"

    return True, f"slots available ({current_count}/{max_positions})"


def calculate_buy_amount_from_decision(
    track: str,
    total_krw: float,
    allocation: float,
    use_reserve: bool,
    reserve_allocation: float,
    ai_confidence: float,
    min_order_krw: float = 5000,
) -> AllocationResult:
    """
    AI 결정을 실제 매수 금액으로 변환

    Args:
        track: "LONG" 또는 "SHORT"
        total_krw: 전체 자산
        allocation: AI가 결정한 가용 예산 비율 (0.0~1.0)
        use_reserve: AI가 결정한 예비자금 사용 여부
        reserve_allocation: AI가 결정한 예비자금 비율 (0.0~0.15)
        ai_confidence: AI 확신도 (0.0~1.0)
        min_order_krw: 최소 주문 금액

    Returns:
        AllocationResult: 계산된 매수 금액 정보
    """
    allocator = MultiAllocator(track, total_krw)
    return allocator.calculate_buy_amount(
        allocation=allocation,
        use_reserve=use_reserve,
        reserve_allocation=reserve_allocation,
        ai_confidence=ai_confidence,
        min_order=min_order_krw,
    )


def record_position_opened(
    track: str,
    symbol: str,
    entry_price: float,
    quantity: float,
    entry_reason: str,
    allocation_pct: float = 1.0,
    used_reserve: bool = False,
    reserve_pct: float = 0.0,
) -> Optional[Position]:
    """
    새 포지션 기록 (멀티 포지션 매니저 사용)

    Returns:
        Position: 생성된 포지션, 실패 시 None
    """
    track = track.upper()

    if track == "LONG":
        manager = get_long_manager()
    else:
        manager = get_short_manager()

    return manager.add_position(
        symbol=symbol,
        entry_price=entry_price,
        quantity=quantity,
        entry_reason=entry_reason,
        allocation_pct=allocation_pct,
        used_reserve=used_reserve,
        reserve_pct=reserve_pct,
    )


def set_position_closing(track: str, position_id: str, reason: str) -> bool:
    """
    포지션을 CLOSING 상태로 변경 (매도 주문 전)

    Returns:
        bool: 성공 여부
    """
    track = track.upper()

    if track == "LONG":
        manager = get_long_manager()
    else:
        manager = get_short_manager()

    return manager.set_closing(position_id, reason)


def rollback_position_closing(track: str, position_id: str) -> bool:
    """
    CLOSING 상태를 OPEN으로 롤백 (매도 실패 시)
    """
    track = track.upper()

    if track == "LONG":
        manager = get_long_manager()
    else:
        manager = get_short_manager()

    return manager.rollback_closing(position_id)


def close_position(
    track: str,
    position_id: str,
    exit_price: float,
    exit_quantity: float = 0,
    reason: str = "closed",
) -> bool:
    """
    포지션 청산 완료 처리

    Returns:
        bool: 성공 여부
    """
    track = track.upper()

    if track == "LONG":
        manager = get_long_manager()
    else:
        manager = get_short_manager()

    return manager.close_position(
        position_id=position_id,
        exit_price=exit_price,
        exit_quantity=exit_quantity,
        reason=reason,
    )


def get_positions_for_exit_check(track: str) -> List[Position]:
    """
    청산 체크가 필요한 포지션 목록

    Returns:
        List[Position]: OPEN + CLOSING 상태 포지션들
    """
    track = track.upper()

    if track == "LONG":
        manager = get_long_manager()
    else:
        manager = get_short_manager()

    return manager.get_open_positions() + manager.get_closing_positions()


def get_position_by_symbol(track: str, symbol: str) -> Optional[Position]:
    """
    심볼로 포지션 조회

    Returns:
        Position or None
    """
    track = track.upper()

    if track == "LONG":
        manager = get_long_manager()
    else:
        manager = get_short_manager()

    return manager.get_position_by_symbol(symbol)


def print_multi_position_status(track: str, total_krw: float):
    """멀티 포지션 상태 출력"""
    track = track.upper()
    ctx = get_multi_position_context(track, total_krw)

    print(f"\n{'='*50}")
    print(f"[{track}_MULTI] Position Status")
    print(f"{'='*50}")
    print(f"  가용 예산: {ctx['available_budget']:,.0f}원")
    print(f"  예비자금: {ctx['reserve_fund']:,.0f}원 (최대 {ctx['max_reserve_use']*100:.0f}% 사용 가능)")
    print(f"  포지션: {len(ctx['current_positions'])}개 / 최대 {ctx['max_positions']}개")

    for pos in ctx['current_positions']:
        print(f"    - {pos['symbol']}: 진입가 {pos['entry_price']:,.0f}, "
              f"배분 {pos['allocation_pct']:.0%}, "
              f"예비자금 {'사용' if pos['used_reserve'] else '미사용'}")

    print(f"{'='*50}\n")


# ============================================
# 마이그레이션 헬퍼
# ============================================

def migrate_single_to_multi(track: str, dry_run: bool = True) -> str:
    """
    기존 단일 포지션 파일을 멀티 포지션으로 마이그레이션

    Args:
        track: "LONG" 또는 "SHORT"
        dry_run: True면 시뮬레이션만

    Returns:
        str: 마이그레이션 결과 메시지
    """
    track = track.upper()
    import os

    if track == "LONG":
        manager = get_long_manager()
        old_file = os.path.join(
            os.path.dirname(__file__), "../../data/long_position_state.json"
        )
    else:
        manager = get_short_manager()
        old_file = os.path.join(
            os.path.dirname(__file__), "../../data/short_position_state.json"
        )

    old_file = os.path.normpath(old_file)

    if not os.path.exists(old_file):
        return f"[{track}_MIGRATE] no old file found at {old_file}"

    if dry_run:
        return f"[{track}_MIGRATE] DRY_RUN - would migrate from {old_file}"

    success = manager.migrate_from_single(old_file)
    if success:
        return f"[{track}_MIGRATE] migrated from {old_file}"
    else:
        return f"[{track}_MIGRATE] migration failed from {old_file}"
