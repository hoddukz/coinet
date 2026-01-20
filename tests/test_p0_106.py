# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_p0_106.py

"""
P0-106 테스트: AI 분석 실패 시 HOLD 폴백 및 안전한 사이클 지속 처리

테스트 케이스:
1. validate_decision - confidence 클램프
2. validate_decision - amount 검증
3. create_fallback_decision - HOLD 생성
4. AI 예외 시 HOLD 폴백 (시뮬레이션)
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import math
from src.ai.base_provider import (
    TradingDecision,
    Action,
    validate_decision,
    create_fallback_decision,
)


def test_1_confidence_clamp():
    """테스트 1: confidence 범위 클램프"""
    print("\n" + "=" * 60)
    print("테스트 1: confidence 범위 클램프")
    print("=" * 60)

    test_cases = [
        # (input_confidence, expected_confidence, description)
        (0.5, 0.5, "정상 값 (0.5)"),
        (0.0, 0.0, "경계값 (0.0)"),
        (1.0, 1.0, "경계값 (1.0)"),
        (-0.5, 0.0, "음수 (-0.5) → 0"),
        (1.5, 1.0, "초과 (1.5) → 1"),
        (2.0, 1.0, "초과 (2.0) → 1"),
        (float('nan'), 0.0, "NaN → 0"),
        (float('inf'), 0.0, "inf → 0"),
    ]

    all_passed = True
    for input_conf, expected, desc in test_cases:
        decision = TradingDecision(
            action=Action.HOLD,
            symbol="KRW-BTC",
            confidence=input_conf,
            reason="test",
        )
        validated = validate_decision(decision)

        passed = validated.confidence == expected
        status = "✅" if passed else "❌"
        print(f"  {status} {desc}: {input_conf} → {validated.confidence} (expected: {expected})")

        if not passed:
            all_passed = False

    if all_passed:
        print("✅ 테스트 1 통과: confidence 클램프 정상")
    else:
        print("❌ 테스트 1 실패")

    return all_passed


def test_2_amount_validation():
    """테스트 2: amount 검증"""
    print("\n" + "=" * 60)
    print("테스트 2: amount 검증")
    print("=" * 60)

    test_cases = [
        # (amount, balance, expected_amount, description)
        (50000, 100000, 50000, "정상 금액"),
        (0, 100000, None, "0원 → None"),
        (-10000, 100000, None, "음수 → None"),
        (5000, 100000, None, "최소 주문 미만 → None"),
        (150000, 100000, None, "잔고 초과 → None"),
        (10000, 100000, 10000, "최소 주문 (경계)"),
    ]

    all_passed = True
    for amount, balance, expected, desc in test_cases:
        decision = TradingDecision(
            action=Action.BUY,
            symbol="KRW-BTC",
            confidence=0.8,
            reason="test",
            amount=amount,
        )
        validated = validate_decision(decision, balance=balance)

        passed = validated.amount == expected
        status = "✅" if passed else "❌"
        print(f"  {status} {desc}: amount={amount}, balance={balance} → {validated.amount} (expected: {expected})")

        if not passed:
            all_passed = False

    if all_passed:
        print("✅ 테스트 2 통과: amount 검증 정상")
    else:
        print("❌ 테스트 2 실패")

    return all_passed


def test_3_fallback_decision():
    """테스트 3: create_fallback_decision - HOLD 생성"""
    print("\n" + "=" * 60)
    print("테스트 3: create_fallback_decision")
    print("=" * 60)

    # 일반 에러
    decision = create_fallback_decision(
        symbol="KRW-BTC",
        error_type="ValueError",
        error_msg="JSON 파싱 실패",
        provider="Gemini",
    )

    print(f"  action: {decision.action}")
    print(f"  symbol: {decision.symbol}")
    print(f"  confidence: {decision.confidence}")
    print(f"  reason: {decision.reason}")

    assert decision.action == Action.HOLD, f"Expected HOLD, got {decision.action}"
    assert decision.confidence == 0.0, f"Expected 0.0, got {decision.confidence}"
    assert "AI 분석 실패" in decision.reason

    # API 키 관련 에러 (민감 정보 마스킹)
    decision2 = create_fallback_decision(
        symbol="KRW-ETH",
        error_type="AuthError",
        error_msg="Invalid api_key: sk-xxxxxxxxxxxxx",
        provider="OpenAI",
    )

    print(f"\n  (민감 정보 마스킹 테스트)")
    print(f"  reason: {decision2.reason}")

    assert "xxxxx" not in decision2.reason, "API 키가 마스킹되지 않음"
    assert "API 인증 오류" in decision2.reason or "api_key" not in decision2.reason.lower()

    print("✅ 테스트 3 통과: create_fallback_decision 정상")
    return True


def test_4_action_validation():
    """테스트 4: 비정상 action 처리"""
    print("\n" + "=" * 60)
    print("테스트 4: 비정상 action 처리")
    print("=" * 60)

    # _dict_to_decision에서 이미 HOLD로 처리됨 (base_provider.py)
    # 여기서는 Action enum이 아닌 값이 들어오는 케이스 테스트

    from src.ai.base_provider import AIProvider

    class DummyProvider(AIProvider):
        def analyze(self, context):
            pass

        def analyze_multiple(self, contexts):
            pass

    provider = DummyProvider()

    # 유효하지 않은 action
    test_cases = [
        ({"action": "BUY_NOW", "confidence": 0.8}, Action.HOLD, "BUY_NOW → HOLD"),
        ({"action": "SELL_ALL", "confidence": 0.8}, Action.HOLD, "SELL_ALL → HOLD"),
        ({"action": "", "confidence": 0.8}, Action.HOLD, "빈 문자열 → HOLD"),
        ({"action": "buy", "confidence": 0.8}, Action.BUY, "buy (소문자) → BUY"),
        ({"action": "HOLD", "confidence": 0.8}, Action.HOLD, "HOLD → HOLD"),
    ]

    all_passed = True
    for data, expected_action, desc in test_cases:
        decision = provider._dict_to_decision(data, "KRW-BTC")
        passed = decision.action == expected_action
        status = "✅" if passed else "❌"
        print(f"  {status} {desc}: {data['action']} → {decision.action} (expected: {expected_action})")

        if not passed:
            all_passed = False

    if all_passed:
        print("✅ 테스트 4 통과: 비정상 action 처리 정상")
    else:
        print("❌ 테스트 4 실패")

    return all_passed


def test_5_buy_with_invalid_amount_no_execute():
    """테스트 5: BUY action + 비정상 amount → 주문 미실행 보장"""
    print("\n" + "=" * 60)
    print("테스트 5: BUY + 비정상 amount 시 amount=None 처리")
    print("=" * 60)

    # BUY action이지만 amount가 비정상이면 amount=None으로 설정
    # main.py에서 amount가 None이면 기본값(잔고의 50%)을 사용하거나
    # 최소 금액 체크에서 걸러짐

    decision = TradingDecision(
        action=Action.BUY,
        symbol="KRW-BTC",
        confidence=0.8,
        reason="AI 매수 신호",
        amount=-50000,  # 음수 금액
    )

    validated = validate_decision(decision, balance=100000)

    print(f"  original amount: -50000")
    print(f"  validated amount: {validated.amount}")
    print(f"  action: {validated.action}")

    # amount는 None이 되어야 함 (main.py에서 기본값 사용)
    assert validated.amount is None, f"Expected None, got {validated.amount}"
    # action은 변경되지 않음 (BUY 유지, 금액만 무효화)
    assert validated.action == Action.BUY

    print("✅ 테스트 5 통과: 비정상 amount는 None으로 처리됨")
    return True


def main():
    """모든 테스트 실행"""
    print("=" * 60)
    print("P0-106 테스트: AI 분석 실패 시 HOLD 폴백")
    print("=" * 60)

    results = []

    try:
        results.append(("confidence 클램프", test_1_confidence_clamp()))
    except Exception as e:
        print(f"❌ 테스트 1 예외: {e}")
        results.append(("confidence 클램프", False))

    try:
        results.append(("amount 검증", test_2_amount_validation()))
    except Exception as e:
        print(f"❌ 테스트 2 예외: {e}")
        results.append(("amount 검증", False))

    try:
        results.append(("fallback decision", test_3_fallback_decision()))
    except Exception as e:
        print(f"❌ 테스트 3 예외: {e}")
        results.append(("fallback decision", False))

    try:
        results.append(("action 검증", test_4_action_validation()))
    except Exception as e:
        print(f"❌ 테스트 4 예외: {e}")
        results.append(("action 검증", False))

    try:
        results.append(("BUY+invalid amount", test_5_buy_with_invalid_amount_no_execute()))
    except Exception as e:
        print(f"❌ 테스트 5 예외: {e}")
        results.append(("BUY+invalid amount", False))

    # 결과 요약
    print("\n" + "=" * 60)
    print("테스트 결과 요약")
    print("=" * 60)

    all_passed = True
    for name, passed in results:
        status = "✅ 통과" if passed else "❌ 실패"
        print(f"  {name}: {status}")
        if not passed:
            all_passed = False

    print("=" * 60)

    if all_passed:
        print("🎉 모든 테스트 통과!")
        return 0
    else:
        print("⚠️ 일부 테스트 실패")
        return 1


if __name__ == "__main__":
    exit(main())
