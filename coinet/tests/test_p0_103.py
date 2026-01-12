# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_p0_103.py
"""
P0-103 중복 매수 방지 Live 테스트

테스트 항목:
- A: 정상 진입 (Baseline)
- B: 포지션 보유 중 BUY 차단
- C: 동일 4시간봉 재진입 차단
- D: 다음 4시간봉 진입 허용
- E: 프로세스 재시작 내구성
- F: 주문 실패 후 재시도 정책
"""

import os
import sys
import json
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.position_manager import PositionManager
from src.trader import Trader
from main import (
    get_4h_candle_key,
    load_entry_state,
    save_entry_state,
    can_enter_trade,
    record_entry_attempt,
    ENTRY_STATE_FILE,
)

# 테스트용 별도 파일
TEST_POSITIONS_FILE = "data/test_p0103_positions.json"
TEST_ENTRY_STATE_FILE = "data/test_p0103_entry_state.json"

SYMBOL = "KRW-BTC"


def clear_test_state():
    """테스트 상태 초기화"""
    for f in [TEST_POSITIONS_FILE, TEST_ENTRY_STATE_FILE, ENTRY_STATE_FILE]:
        if os.path.exists(f):
            os.remove(f)
            print(f"  [삭제] {f}")


def print_test_header(test_name: str, description: str):
    """테스트 헤더 출력"""
    print("\n" + "=" * 60)
    print(f"테스트 {test_name}: {description}")
    print("=" * 60)


def test_a_normal_entry():
    """
    테스트 A: 정상 진입 (Baseline)
    - 조건: 내부 포지션 없음, 진입 기록 없음
    - 기대: can_enter_trade() = True
    """
    print_test_header("A", "정상 진입 (Baseline)")

    # 상태 초기화
    clear_test_state()
    pm = PositionManager(data_file=TEST_POSITIONS_FILE)

    print("\n[조건]")
    print(f"  - 내부 포지션: 없음")
    print(f"  - entry_state: 없음")

    # 진입 가드 체크
    can_enter, reason, candle_key = can_enter_trade(SYMBOL, pm)

    print("\n[결과]")
    print(f"  - can_enter: {can_enter}")
    print(f"  - reason: '{reason}'")
    print(f"  - candle_key: {candle_key}")

    if can_enter and reason == "":
        print("\n✅ 테스트 A 통과: 정상 진입 가능")
        return True
    else:
        print("\n❌ 테스트 A 실패: 진입이 차단됨")
        return False


def test_b_position_exists():
    """
    테스트 B: 포지션 보유 중 BUY 차단
    - 조건: 내부 포지션 존재
    - 기대: can_enter_trade() = False, reason = ALREADY_IN_POSITION
    """
    print_test_header("B", "포지션 보유 중 BUY 차단")

    # 상태 초기화
    clear_test_state()
    pm = PositionManager(data_file=TEST_POSITIONS_FILE)

    # 포지션 생성
    pm.open_position(SYMBOL, entry_price=50000000, quantity=0.0001)

    print("\n[조건]")
    print(f"  - 내부 포지션: 있음 (0.0001 BTC @ 50,000,000)")
    print(f"  - entry_state: 없음")

    # 진입 가드 체크
    can_enter, reason, candle_key = can_enter_trade(SYMBOL, pm)

    print("\n[결과]")
    print(f"  - can_enter: {can_enter}")
    print(f"  - reason: '{reason}'")
    print(f"  - candle_key: {candle_key}")

    if not can_enter and reason == "ALREADY_IN_POSITION":
        print("\n✅ 테스트 B 통과: 포지션 보유 시 진입 차단됨")
        return True
    else:
        print("\n❌ 테스트 B 실패: 차단되지 않음")
        return False


def test_c_same_candle():
    """
    테스트 C: 동일 4시간봉 재진입 차단
    - 조건: 포지션 없음, 동일 4시간봉에 진입 기록 있음
    - 기대: can_enter_trade() = False, reason = SAME_CANDLE
    """
    print_test_header("C", "동일 4시간봉 재진입 차단")

    # 상태 초기화
    clear_test_state()
    pm = PositionManager(data_file=TEST_POSITIONS_FILE)

    # 현재 candle_key로 진입 기록 생성
    current_candle_key = get_4h_candle_key()
    entry_state = {
        SYMBOL: {
            "last_entry_candle_key": current_candle_key,
            "last_entry_time": datetime.now().isoformat(),
        }
    }
    save_entry_state(entry_state)

    print("\n[조건]")
    print(f"  - 내부 포지션: 없음")
    print(f"  - entry_state: 있음 (candle_key={current_candle_key})")

    # 진입 가드 체크
    can_enter, reason, candle_key = can_enter_trade(SYMBOL, pm)

    print("\n[결과]")
    print(f"  - can_enter: {can_enter}")
    print(f"  - reason: '{reason}'")
    print(f"  - candle_key: {candle_key}")

    if not can_enter and reason == "SAME_CANDLE":
        print("\n✅ 테스트 C 통과: 동일 4시간봉 재진입 차단됨")
        return True
    else:
        print("\n❌ 테스트 C 실패: 차단되지 않음")
        return False


def test_d_next_candle():
    """
    테스트 D: 다음 4시간봉 진입 허용
    - 조건: 포지션 없음, 이전 4시간봉에 진입 기록 있음
    - 기대: can_enter_trade() = True
    """
    print_test_header("D", "다음 4시간봉 진입 허용")

    # 상태 초기화
    clear_test_state()
    pm = PositionManager(data_file=TEST_POSITIONS_FILE)

    # 이전 candle_key로 진입 기록 생성 (4시간 전)
    past_time = datetime.now() - timedelta(hours=4)
    past_candle_key = get_4h_candle_key(past_time)
    current_candle_key = get_4h_candle_key()

    entry_state = {
        SYMBOL: {
            "last_entry_candle_key": past_candle_key,
            "last_entry_time": past_time.isoformat(),
        }
    }
    save_entry_state(entry_state)

    print("\n[조건]")
    print(f"  - 내부 포지션: 없음")
    print(f"  - entry_state: 있음 (candle_key={past_candle_key})")
    print(f"  - 현재 candle_key: {current_candle_key}")

    # 진입 가드 체크
    can_enter, reason, candle_key = can_enter_trade(SYMBOL, pm)

    print("\n[결과]")
    print(f"  - can_enter: {can_enter}")
    print(f"  - reason: '{reason}'")
    print(f"  - candle_key: {candle_key}")

    if can_enter and reason == "":
        print("\n✅ 테스트 D 통과: 다음 4시간봉에서 진입 허용됨")
        return True
    else:
        print("\n❌ 테스트 D 실패: 진입이 차단됨")
        return False


def test_e_restart_durability():
    """
    테스트 E: 프로세스 재시작 내구성
    - 조건: entry_state.json에 현재 candle_key 기록 후 새 PositionManager 인스턴스 생성
    - 기대: 재시작 후에도 동일 4시간봉 재진입 차단
    """
    print_test_header("E", "프로세스 재시작 내구성")

    # 상태 초기화
    clear_test_state()

    # 1단계: 진입 기록 생성
    print("\n[1단계] 진입 기록 생성")
    pm1 = PositionManager(data_file=TEST_POSITIONS_FILE)
    current_candle_key = get_4h_candle_key()
    record_entry_attempt(SYMBOL, current_candle_key, success=True)
    print(f"  - 저장된 candle_key: {current_candle_key}")

    # 2단계: "재시작" 시뮬레이션 - 새 인스턴스 생성
    print("\n[2단계] 프로세스 재시작 시뮬레이션")
    pm2 = PositionManager(data_file=TEST_POSITIONS_FILE)

    # 3단계: 진입 가드 체크
    print("\n[3단계] 재시작 후 진입 시도")
    can_enter, reason, candle_key = can_enter_trade(SYMBOL, pm2)

    print("\n[결과]")
    print(f"  - can_enter: {can_enter}")
    print(f"  - reason: '{reason}'")
    print(f"  - candle_key: {candle_key}")

    if not can_enter and reason == "SAME_CANDLE":
        print("\n✅ 테스트 E 통과: 재시작 후에도 동일 4시간봉 재진입 차단됨")
        return True
    else:
        print("\n❌ 테스트 E 실패: 재시작 후 차단되지 않음")
        return False


def test_f_order_failure_retry():
    """
    테스트 F: 주문 실패 후 재시도 정책
    - 조건: 진입 실패(success=False)로 기록 후 재진입 시도
    - 기대: 재시도 허용됨 (candle_key 기록 안함)
    """
    print_test_header("F", "주문 실패 후 재시도 정책")

    # 상태 초기화
    clear_test_state()
    pm = PositionManager(data_file=TEST_POSITIONS_FILE)

    # 1단계: 진입 실패 기록
    print("\n[1단계] 진입 실패 기록 (success=False)")
    current_candle_key = get_4h_candle_key()
    record_entry_attempt(SYMBOL, current_candle_key, success=False)

    # 2단계: entry_state 확인 (기록되지 않아야 함)
    print("\n[2단계] entry_state 확인")
    entry_state = load_entry_state()
    print(f"  - entry_state: {entry_state}")

    # 3단계: 재진입 가드 체크
    print("\n[3단계] 재진입 시도")
    can_enter, reason, candle_key = can_enter_trade(SYMBOL, pm)

    print("\n[결과]")
    print(f"  - can_enter: {can_enter}")
    print(f"  - reason: '{reason}'")
    print(f"  - candle_key: {candle_key}")

    if can_enter and reason == "":
        print("\n✅ 테스트 F 통과: 주문 실패 후 재시도 허용됨")
        return True
    else:
        print("\n❌ 테스트 F 실패: 재시도가 차단됨")
        return False


def run_all_tests():
    """모든 테스트 실행"""
    print("\n" + "=" * 60)
    print("P0-103 중복 매수 방지 테스트 시작")
    print("=" * 60)

    results = {}

    # 테스트 실행
    results['A'] = test_a_normal_entry()
    results['B'] = test_b_position_exists()
    results['C'] = test_c_same_candle()
    results['D'] = test_d_next_candle()
    results['E'] = test_e_restart_durability()
    results['F'] = test_f_order_failure_retry()

    # 결과 요약
    print("\n" + "=" * 60)
    print("테스트 결과 요약")
    print("=" * 60)

    for test_id, passed in results.items():
        status = "✅ 통과" if passed else "❌ 실패"
        print(f"  테스트 {test_id}: {status}")

    passed_count = sum(results.values())
    total_count = len(results)

    print("\n" + "-" * 60)
    print(f"전체: {passed_count}/{total_count} 통과")

    if passed_count == total_count:
        print("\n🎉 모든 테스트 통과!")
    else:
        print("\n⚠️ 일부 테스트 실패")

    # 정리
    print("\n[정리] 테스트 파일 삭제")
    clear_test_state()

    return passed_count == total_count


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="P0-103 테스트")
    parser.add_argument("--test", "-t", type=str, help="특정 테스트만 실행 (A/B/C/D/E/F)")
    args = parser.parse_args()

    if args.test:
        test_map = {
            'A': test_a_normal_entry,
            'B': test_b_position_exists,
            'C': test_c_same_candle,
            'D': test_d_next_candle,
            'E': test_e_restart_durability,
            'F': test_f_order_failure_retry,
        }

        test_func = test_map.get(args.test.upper())
        if test_func:
            clear_test_state()
            result = test_func()
            clear_test_state()
            sys.exit(0 if result else 1)
        else:
            print(f"알 수 없는 테스트: {args.test}")
            sys.exit(1)
    else:
        success = run_all_tests()
        sys.exit(0 if success else 1)
