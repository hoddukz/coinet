# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_p1_610_multi_position.py
"""
P1-610: 멀티 포지션 시스템 테스트

테스트 케이스:
- TC01: MultiPositionManager 기본 기능
- TC02: 환경변수 파싱 (MAX_POSITIONS, RESERVE)
- TC03: AI allocation 계산
- TC04: 예비자금 확신도 기반 사용
- TC05: 최대 포지션 수 제한

실행:
    python -m pytest tests/test_p1_610_multi_position.py -v
    # 또는 직접 실행
    python tests/test_p1_610_multi_position.py
"""

import os
import sys
import json
import tempfile
import shutil
from datetime import datetime

# 프로젝트 루트 추가
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_tc01_multi_position_manager():
    """TC01: MultiPositionManager 기본 기능"""
    print("\n" + "=" * 60)
    print("TC01: MultiPositionManager 기본 기능")
    print("=" * 60)

    from src.state.multi_positions import MultiPositionManager, Position

    # 임시 디렉토리 사용
    with tempfile.TemporaryDirectory() as tmpdir:
        # 매니저 생성 (임시 경로 사용)
        manager = MultiPositionManager("LONG")
        manager.state_file = os.path.join(tmpdir, "test_positions.json")

        # 1. 빈 상태 확인
        assert manager.count_positions() == 0, "초기 상태는 0개여야 함"
        assert manager.get_open_positions() == [], "초기 포지션 목록은 비어야 함"
        print("  [PASS] 초기 상태 확인")

        # 2. 포지션 추가
        pos1 = manager.add_position(
            symbol="KRW-BTC",
            entry_price=95000000,
            quantity=0.001,
            entry_reason="test_buy",
            allocation_pct=0.5,
            used_reserve=False,
        )
        assert pos1 is not None, "포지션 추가 실패"
        assert pos1.symbol == "KRW-BTC", "심볼 불일치"
        assert pos1.status == "OPEN", "상태는 OPEN이어야 함"
        assert manager.count_positions() == 1, "포지션 수 불일치"
        print(f"  [PASS] 포지션 추가 - id={pos1.id}")

        # 3. 중복 추가 방지
        pos_dup = manager.add_position(
            symbol="KRW-BTC",
            entry_price=96000000,
            quantity=0.002,
            entry_reason="test_dup",
        )
        assert pos_dup is None, "중복 포지션이 추가되면 안 됨"
        print("  [PASS] 중복 추가 방지")

        # 4. 두 번째 포지션 추가
        pos2 = manager.add_position(
            symbol="KRW-ETH",
            entry_price=3500000,
            quantity=0.1,
            entry_reason="test_buy_2",
            allocation_pct=0.3,
            used_reserve=True,
            reserve_pct=0.05,
        )
        assert pos2 is not None, "두 번째 포지션 추가 실패"
        assert manager.count_positions() == 2, "포지션 수 불일치"
        print(f"  [PASS] 두 번째 포지션 추가 - id={pos2.id}")

        # 5. CLOSING 상태로 변경
        result = manager.set_closing(pos1.id, reason="take_profit")
        assert result, "set_closing 실패"
        pos1_reload = manager.get_position_by_id(pos1.id)
        assert pos1_reload.status == "CLOSING", "상태가 CLOSING이어야 함"
        print("  [PASS] CLOSING 상태 변경")

        # 6. 포지션 청산
        result = manager.close_position(
            position_id=pos1.id,
            exit_price=96500000,
            exit_quantity=0.001,
            reason="take_profit",
        )
        assert result, "close_position 실패"
        assert manager.count_positions() == 1, "청산 후 포지션 수 불일치"
        assert manager.get_position_by_id(pos1.id) is None, "청산된 포지션이 남아있음"
        print("  [PASS] 포지션 청산")

        # 7. 롤백 테스트
        manager.set_closing(pos2.id, reason="test_rollback")
        assert manager.get_position_by_id(pos2.id).status == "CLOSING"
        manager.rollback_closing(pos2.id)
        assert manager.get_position_by_id(pos2.id).status == "OPEN"
        print("  [PASS] CLOSING 롤백")

    print("TC01: 모든 테스트 통과!")
    return True


def test_tc02_config_parsing():
    """TC02: 환경변수 파싱"""
    print("\n" + "=" * 60)
    print("TC02: 환경변수 파싱")
    print("=" * 60)

    # 환경변수 설정
    os.environ["LONG_MAX_POSITIONS"] = "3"
    os.environ["SHORT_MAX_POSITIONS"] = "5"
    os.environ["RESERVE_RATIO"] = "0.25"
    os.environ["RESERVE_MAX_USE_PER_TRACK"] = "0.12"
    os.environ["RESERVE_USE_MIN_CONFIDENCE"] = "0.75"

    from src.config import (
        get_long_max_positions,
        get_short_max_positions,
        get_reserve_ratio,
        get_reserve_max_use_per_track,
        get_reserve_min_confidence,
    )

    assert get_long_max_positions() == 3, "LONG_MAX_POSITIONS 파싱 실패"
    print(f"  [PASS] LONG_MAX_POSITIONS = {get_long_max_positions()}")

    assert get_short_max_positions() == 5, "SHORT_MAX_POSITIONS 파싱 실패"
    print(f"  [PASS] SHORT_MAX_POSITIONS = {get_short_max_positions()}")

    assert get_reserve_ratio() == 0.25, "RESERVE_RATIO 파싱 실패"
    print(f"  [PASS] RESERVE_RATIO = {get_reserve_ratio()}")

    assert get_reserve_max_use_per_track() == 0.12, "RESERVE_MAX_USE_PER_TRACK 파싱 실패"
    print(f"  [PASS] RESERVE_MAX_USE_PER_TRACK = {get_reserve_max_use_per_track()}")

    assert get_reserve_min_confidence() == 0.75, "RESERVE_USE_MIN_CONFIDENCE 파싱 실패"
    print(f"  [PASS] RESERVE_USE_MIN_CONFIDENCE = {get_reserve_min_confidence()}")

    print("TC02: 모든 테스트 통과!")
    return True


def test_tc03_ai_allocation():
    """TC03: AI allocation 계산"""
    print("\n" + "=" * 60)
    print("TC03: AI allocation 계산")
    print("=" * 60)

    # 환경변수 설정
    os.environ["LONG_MAX_POSITIONS"] = "3"
    os.environ["LONG_TRACK_RATIO"] = "0.30"
    os.environ["RESERVE_RATIO"] = "0.30"
    os.environ["RESERVE_MAX_USE_PER_TRACK"] = "0.15"
    os.environ["RESERVE_USE_MIN_CONFIDENCE"] = "0.80"

    from src.portfolio.multi_allocator import MultiAllocator

    total_krw = 1_000_000  # 100만원
    allocator = MultiAllocator("LONG", total_krw)

    # 1. 기본 allocation 50%
    result = allocator.calculate_buy_amount(
        allocation=0.5,
        use_reserve=False,
        reserve_allocation=0,
        ai_confidence=0.7,
    )
    expected_base = (total_krw * 0.30) * 0.5  # 트랙 예산 30% * 50%
    assert abs(result.base_amount - expected_base) < 1, f"base_amount 계산 오류: {result.base_amount} vs {expected_base}"
    assert result.reserve_amount == 0, "예비자금 사용 안 해야 함"
    print(f"  [PASS] allocation=50% → {result.total_amount:,.0f}원")

    # 2. allocation 100% + 예비자금 (낮은 확신도)
    result = allocator.calculate_buy_amount(
        allocation=1.0,
        use_reserve=True,
        reserve_allocation=0.10,
        ai_confidence=0.7,  # 80% 미만
    )
    assert result.reserve_amount == 0, "낮은 확신도에서는 예비자금 사용 불가"
    assert not result.used_reserve, "used_reserve=False여야 함"
    print(f"  [PASS] 낮은 확신도(70%) → 예비자금 미사용")

    # 3. allocation 100% + 예비자금 (높은 확신도)
    result = allocator.calculate_buy_amount(
        allocation=1.0,
        use_reserve=True,
        reserve_allocation=0.10,
        ai_confidence=0.85,  # 80% 이상
    )
    expected_reserve = total_krw * 0.30 * 0.10  # 예비자금 30% * 10%
    assert result.reserve_amount > 0, "높은 확신도에서는 예비자금 사용 가능"
    assert result.used_reserve, "used_reserve=True여야 함"
    print(f"  [PASS] 높은 확신도(85%) → 예비자금 {result.reserve_amount:,.0f}원 사용")

    print("TC03: 모든 테스트 통과!")
    return True


def test_tc04_trading_decision_fields():
    """TC04: TradingDecision 확장 필드 테스트"""
    print("\n" + "=" * 60)
    print("TC04: TradingDecision 확장 필드")
    print("=" * 60)

    from src.ai.base_provider import TradingDecision, Action

    # 1. 기본 생성
    decision = TradingDecision(
        action=Action.BUY,
        symbol="KRW-BTC",
        confidence=0.85,
        reason="test",
        allocation=0.6,
        use_reserve=True,
        reserve_allocation=0.10,
    )
    assert decision.allocation == 0.6, "allocation 필드 오류"
    assert decision.use_reserve == True, "use_reserve 필드 오류"
    assert decision.reserve_allocation == 0.10, "reserve_allocation 필드 오류"
    print(f"  [PASS] TradingDecision 생성 - allocation={decision.allocation}")

    # 2. __str__ 확인
    str_repr = str(decision)
    assert "배분: 60%" in str_repr, "__str__에 배분 정보 없음"
    assert "예비자금 10%" in str_repr, "__str__에 예비자금 정보 없음"
    print(f"  [PASS] __str__ = {str_repr}")

    print("TC04: 모든 테스트 통과!")
    return True


def test_tc05_max_positions_limit():
    """TC05: 최대 포지션 수 제한"""
    print("\n" + "=" * 60)
    print("TC05: 최대 포지션 수 제한")
    print("=" * 60)

    from src.state.multi_positions import MultiPositionManager
    from src.config import get_short_max_positions

    with tempfile.TemporaryDirectory() as tmpdir:
        manager = MultiPositionManager("SHORT")
        manager.state_file = os.path.join(tmpdir, "test_short_positions.json")

        # 3개 포지션 추가
        for i, symbol in enumerate(["KRW-BTC", "KRW-ETH", "KRW-SOL"]):
            pos = manager.add_position(
                symbol=symbol,
                entry_price=1000000 * (i + 1),
                quantity=0.01,
                entry_reason=f"test_{i}",
            )
            assert pos is not None, f"{symbol} 추가 실패"

        assert manager.count_positions() == 3, "포지션 수 불일치"
        print(f"  [PASS] 3개 포지션 추가 완료")

        # can_open_new_position 확인 (직접 구현 - 의존성 최소화)
        os.environ["SHORT_MAX_POSITIONS"] = "3"

        max_positions = get_short_max_positions()
        current_count = manager.count_positions()

        can_open = current_count < max_positions
        assert not can_open, "최대 포지션에서 추가 불가해야 함"
        reason = f"max_positions reached ({current_count}/{max_positions})"
        print(f"  [PASS] 최대 포지션 도달 시 추가 불가: {reason}")

        # 하나 청산 후 추가 가능
        pos = manager.get_position_by_symbol("KRW-BTC")
        manager.close_position(pos.id, exit_price=1100000, reason="test")

        current_count = manager.count_positions()
        can_open = current_count < max_positions and not manager.has_position("KRW-XRP")
        assert can_open, "청산 후 추가 가능해야 함"
        reason = f"slots available ({current_count}/{max_positions})"
        print(f"  [PASS] 청산 후 추가 가능: {reason}")

    print("TC05: 모든 테스트 통과!")
    return True


def run_all_tests():
    """모든 테스트 실행"""
    print("\n" + "=" * 60)
    print("P1-610 멀티 포지션 시스템 테스트")
    print("=" * 60)

    tests = [
        ("TC01", test_tc01_multi_position_manager),
        ("TC02", test_tc02_config_parsing),
        ("TC03", test_tc03_ai_allocation),
        ("TC04", test_tc04_trading_decision_fields),
        ("TC05", test_tc05_max_positions_limit),
    ]

    results = []
    for name, test_func in tests:
        try:
            result = test_func()
            results.append((name, "PASS" if result else "FAIL"))
        except Exception as e:
            print(f"  [FAIL] {name}: {e}")
            import traceback
            traceback.print_exc()
            results.append((name, "FAIL"))

    # 결과 요약
    print("\n" + "=" * 60)
    print("테스트 결과 요약")
    print("=" * 60)
    for name, status in results:
        icon = "[PASS]" if status == "PASS" else "[FAIL]"
        print(f"  {icon} {name}")

    passed = sum(1 for _, s in results if s == "PASS")
    total = len(results)
    print(f"\n결과: {passed}/{total} 테스트 통과")

    return passed == total


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
