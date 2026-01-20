# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_p0_105.py

"""
P0-105 테스트: 지표 계산 NaN/inf 방어 및 신호 생성 안전화

테스트 케이스:
1. 데이터 부족 케이스 - HOLD 반환
2. RSI loss=0 케이스 - inf 없이 계산 완료
3. volume_ma=0 케이스 - inf 없이 계산 완료
4. NaN/inf 전파 차단 케이스 - HOLD 반환 + 플래그
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from src.strategy import Strategy


def create_test_df(n_rows: int, pattern: str = "normal") -> pd.DataFrame:
    """테스트용 OHLCV 데이터 생성"""
    base_time = datetime(2025, 1, 1)
    base_price = 100_000_000  # 1억원

    data = []
    for i in range(n_rows):
        if pattern == "normal":
            # 정상 데이터: 약간의 변동
            close = base_price * (1 + 0.001 * np.sin(i * 0.5))
        elif pattern == "always_up":
            # 연속 상승: loss=0 유도
            close = base_price * (1 + 0.001 * i)
        elif pattern == "always_down":
            # 연속 하락: gain=0 유도
            close = base_price * (1 - 0.001 * i)
        elif pattern == "zero_volume":
            # 거래량 0
            close = base_price
        else:
            close = base_price

        data.append({
            'timestamp': (base_time + timedelta(hours=4*i)).isoformat(),
            'open': close * 0.999,
            'high': close * 1.001,
            'low': close * 0.998,
            'close': close,
            'volume': 1000 if pattern != "zero_volume" else 0,
        })

    return pd.DataFrame(data)


def test_1_insufficient_data():
    """테스트 1: 데이터 부족 시 HOLD 반환"""
    print("\n" + "=" * 60)
    print("테스트 1: 데이터 부족 케이스")
    print("=" * 60)

    strategy = Strategy(ma_period=20)

    # MA 기간보다 적은 데이터 (10개)
    df = create_test_df(10, "normal")
    df = strategy.calculate_indicators(df)

    signal, indicators = strategy.check_signal(df, symbol="KRW-BTC")

    print(f"데이터 길이: {len(df)}")
    print(f"필요 길이: {strategy.ma_period + 1}")
    print(f"신호: {signal}")
    print(f"indicators: {indicators}")

    assert signal == "HOLD", f"Expected HOLD, got {signal}"
    assert indicators.get('reason') == 'insufficient_data', f"Expected insufficient_data reason"

    print("✅ 테스트 1 통과: 데이터 부족 시 HOLD 반환")
    return True


def test_2_rsi_loss_zero():
    """테스트 2: RSI loss=0 (연속 상승) 시 inf 없이 계산"""
    print("\n" + "=" * 60)
    print("테스트 2: RSI loss=0 케이스 (연속 상승)")
    print("=" * 60)

    strategy = Strategy(ma_period=20)

    # 100봉 연속 상승 데이터 (loss=0 유도)
    df = create_test_df(100, "always_up")
    df = strategy.calculate_indicators(df)

    # RSI 값 확인
    last_rsi = df.iloc[-1]['RSI']
    print(f"마지막 RSI: {last_rsi}")
    print(f"RSI에 inf 있음: {np.any(np.isinf(df['RSI'].dropna()))}")
    print(f"RSI에 NaN 있음 (rolling 초기 제외): {np.any(pd.isna(df['RSI'].iloc[14:]))}")

    # inf가 없어야 함
    assert not np.isinf(last_rsi), f"RSI should not be inf, got {last_rsi}"
    # 연속 상승 시 RSI는 높은 값 (또는 100)이어야 함
    assert last_rsi >= 50, f"RSI should be high for continuous rise, got {last_rsi}"

    # check_signal 호출 시 예외 없어야 함
    signal, indicators = strategy.check_signal(df, symbol="KRW-BTC")
    print(f"신호: {signal}")
    print(f"RSI in indicators: {indicators.get('rsi') if indicators else 'N/A'}")

    # 신호가 정상적으로 반환되어야 함 (BUY/SELL/HOLD 중 하나)
    assert signal in ["BUY", "SELL", "HOLD"], f"Invalid signal: {signal}"

    print("✅ 테스트 2 통과: RSI loss=0 시 inf 없이 정상 계산")
    return True


def test_3_volume_ma_zero():
    """테스트 3: volume_ma=0 시 inf 없이 계산"""
    print("\n" + "=" * 60)
    print("테스트 3: volume_ma=0 케이스")
    print("=" * 60)

    strategy = Strategy(ma_period=20)

    # 거래량 0 데이터
    df = create_test_df(100, "zero_volume")
    df = strategy.calculate_indicators(df)

    # volume_ratio 값 확인
    last_volume_ratio = df.iloc[-1]['volume_ratio']
    print(f"마지막 volume_ratio: {last_volume_ratio}")
    print(f"volume_ratio에 inf 있음: {np.any(np.isinf(df['volume_ratio'].dropna()))}")

    # inf가 없어야 함
    assert not np.isinf(last_volume_ratio), f"volume_ratio should not be inf, got {last_volume_ratio}"

    # check_signal 호출 시 예외 없어야 함
    signal, indicators = strategy.check_signal(df, symbol="KRW-BTC")
    print(f"신호: {signal}")

    assert signal in ["BUY", "SELL", "HOLD"], f"Invalid signal: {signal}"

    print("✅ 테스트 3 통과: volume_ma=0 시 inf 없이 정상 계산")
    return True


def test_4_nan_inf_propagation_block():
    """테스트 4: NaN/inf 전파 차단 (HOLD + 플래그)"""
    print("\n" + "=" * 60)
    print("테스트 4: NaN/inf 전파 차단 케이스")
    print("=" * 60)

    strategy = Strategy(ma_period=20)

    # 정상 데이터 생성 후 마지막 행에 NaN 주입
    df = create_test_df(100, "normal")
    df = strategy.calculate_indicators(df)

    # 마지막 행의 RSI를 NaN으로 강제 설정
    df.loc[df.index[-1], 'RSI'] = np.nan
    print(f"마지막 RSI (NaN 주입): {df.iloc[-1]['RSI']}")

    signal, indicators = strategy.check_signal(df, symbol="KRW-BTC")

    print(f"신호: {signal}")
    print(f"indicators: {indicators}")

    assert signal == "HOLD", f"Expected HOLD for NaN indicator, got {signal}"
    assert indicators.get('reason') == 'invalid_indicators', f"Expected invalid_indicators reason"
    assert 'RSI' in indicators.get('invalid', []), f"RSI should be in invalid list"

    # inf 주입 테스트
    df.loc[df.index[-1], 'RSI'] = 50  # RSI 복원
    df.loc[df.index[-1], 'volume_ratio'] = np.inf  # volume_ratio에 inf 주입
    print(f"\nvolume_ratio (inf 주입): {df.iloc[-1]['volume_ratio']}")

    signal2, indicators2 = strategy.check_signal(df, symbol="KRW-BTC")

    print(f"신호: {signal2}")
    print(f"indicators: {indicators2}")

    assert signal2 == "HOLD", f"Expected HOLD for inf indicator, got {signal2}"
    assert 'volume_ratio' in indicators2.get('invalid', []), f"volume_ratio should be in invalid list"

    print("✅ 테스트 4 통과: NaN/inf 시 HOLD 반환 + 플래그 기록")
    return True


def test_5_regression_normal_data():
    """테스트 5: 회귀 테스트 - 정상 데이터에서 기존 동작 유지"""
    print("\n" + "=" * 60)
    print("테스트 5: 회귀 테스트 (정상 데이터)")
    print("=" * 60)

    strategy = Strategy(ma_period=20)

    # 충분한 정상 데이터
    df = create_test_df(100, "normal")
    df = strategy.calculate_indicators(df)

    # 예외 없이 신호 생성
    signal, indicators = strategy.check_signal(df, symbol="KRW-BTC")

    print(f"신호: {signal}")
    print(f"indicators keys: {list(indicators.keys()) if indicators else 'None'}")

    # 신호가 정상적으로 반환되어야 함
    assert signal in ["BUY", "SELL", "HOLD"], f"Invalid signal: {signal}"

    # indicators에 reason 키가 없어야 함 (정상 동작)
    if indicators:
        has_error_reason = indicators.get('reason') in ['insufficient_data', 'invalid_indicators']
        assert not has_error_reason, f"Should not have error reason for normal data"

    print("✅ 테스트 5 통과: 정상 데이터에서 기존 동작 유지")
    return True


def main():
    """모든 테스트 실행"""
    print("=" * 60)
    print("P0-105 테스트: 지표 계산 NaN/inf 방어")
    print("=" * 60)

    results = []

    try:
        results.append(("데이터 부족", test_1_insufficient_data()))
    except Exception as e:
        print(f"❌ 테스트 1 실패: {e}")
        results.append(("데이터 부족", False))

    try:
        results.append(("RSI loss=0", test_2_rsi_loss_zero()))
    except Exception as e:
        print(f"❌ 테스트 2 실패: {e}")
        results.append(("RSI loss=0", False))

    try:
        results.append(("volume_ma=0", test_3_volume_ma_zero()))
    except Exception as e:
        print(f"❌ 테스트 3 실패: {e}")
        results.append(("volume_ma=0", False))

    try:
        results.append(("NaN/inf 차단", test_4_nan_inf_propagation_block()))
    except Exception as e:
        print(f"❌ 테스트 4 실패: {e}")
        results.append(("NaN/inf 차단", False))

    try:
        results.append(("회귀 테스트", test_5_regression_normal_data()))
    except Exception as e:
        print(f"❌ 테스트 5 실패: {e}")
        results.append(("회귀 테스트", False))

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
