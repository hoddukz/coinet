# Tag: debug (삭제 가능 - 청산 분석 완료 후 제거)
# Path: /Users/hodduk/Documents/git/coinet/src/signal_analysis.py

"""
SIGNAL 청산 분석 스크립트
- "안 팔았으면 어땠을까?" 시뮬레이션
- 청산 후 5봉/10봉 가격 추적
"""

import pandas as pd
import pyupbit
from datetime import datetime, timedelta


def analyze_signal_exits():
    """SIGNAL 청산 후 가격 변화 분석"""

    # 2024년 데이터 수집
    print("📊 2024년 BTC 데이터 수집 중...")

    end_dt = datetime(2025, 1, 1)
    all_data = []

    df = pyupbit.get_ohlcv('KRW-BTC', interval="minute240", count=200, to=end_dt)
    if df is not None:
        all_data.append(df)

    # 추가 데이터 수집
    for _ in range(15):  # 약 2000봉
        if not all_data:
            break
        oldest = all_data[0].index[0]
        more = pyupbit.get_ohlcv('KRW-BTC', interval="minute240", count=200, to=oldest)
        if more is None or more.empty:
            break
        all_data.insert(0, more)

    df = pd.concat(all_data)
    df = df[~df.index.duplicated(keep='last')]
    df = df.sort_index()

    # 2024년만 필터링
    df = df[(df.index >= '2024-01-01') & (df.index < '2025-01-01')]
    print(f"✅ {len(df)}개 봉 데이터 로드 완료\n")

    # SIGNAL 청산 시점들 (이전 백테스트 결과에서 추출)
    # 실제로는 백테스터를 수정해서 청산 시점을 저장해야 함
    # 여기서는 간단히 전략 시뮬레이션으로 SIGNAL 청산 시점 찾기

    from strategy import Strategy
    from risk_manager import RiskManager

    strategy = Strategy(ma_period=20, ma_slope_threshold=0.001)
    rm = RiskManager(slippage=0.001)

    df_ind = strategy.calculate_indicators(df.reset_index().rename(columns={'index': 'timestamp'}))
    df_ind['timestamp'] = pd.to_datetime(df_ind['timestamp'])

    # SIGNAL 청산 시점 찾기 (포지션 있을 때 SELL 신호)
    signal_exits = []
    in_position = False
    entry_idx = None
    entry_price = None

    for i in range(len(df_ind)):
        if i < 60:  # MA60 계산을 위해 최소 60봉 필요
            continue

        temp_df = df_ind.iloc[:i+1].copy()
        signal, indicators = strategy.check_signal(temp_df)

        current_price = df_ind.iloc[i]['close']

        if not in_position and signal == "BUY":
            in_position = True
            entry_idx = i
            entry_price = current_price * (1 + rm.slippage)  # 슬리피지 적용

        elif in_position:
            current_pnl = (current_price - entry_price) / entry_price

            # 손절/익절 체크
            if current_pnl <= -rm.stop_loss_pct:
                in_position = False
                continue
            if current_pnl >= rm.take_profit_pct:
                in_position = False
                continue

            # 트레일링 스탑은 +2% 이상일 때만
            if current_pnl >= rm.trailing_start_pct:
                continue  # 트레일링 영역에서는 SIGNAL 무시

            # SIGNAL 청산
            if signal == "SELL":
                signal_exits.append({
                    'exit_idx': i,
                    'exit_time': df_ind.iloc[i]['timestamp'],
                    'entry_price': entry_price,
                    'exit_price': current_price * (1 - rm.slippage),
                    'pnl_at_exit': current_pnl
                })
                in_position = False

    print(f"📋 SIGNAL 청산 {len(signal_exits)}건 발견\n")
    print("=" * 80)

    # 각 SIGNAL 청산 후 가격 변화 분석
    results = []

    for exit in signal_exits:
        exit_idx = exit['exit_idx']
        exit_price = exit['exit_price']
        entry_price = exit['entry_price']

        # 청산 후 5봉, 10봉 가격
        price_after_5 = df_ind.iloc[exit_idx + 5]['close'] if exit_idx + 5 < len(df_ind) else None
        price_after_10 = df_ind.iloc[exit_idx + 10]['close'] if exit_idx + 10 < len(df_ind) else None

        # 청산 후 최고가/최저가 (10봉 내)
        if exit_idx + 10 < len(df_ind):
            future_slice = df_ind.iloc[exit_idx+1:exit_idx+11]
            max_price = future_slice['high'].max()
            min_price = future_slice['low'].min()
        else:
            max_price = None
            min_price = None

        # 수익률 계산
        pnl_at_exit = (exit_price - entry_price) / entry_price
        pnl_if_held_5 = (price_after_5 - entry_price) / entry_price if price_after_5 else None
        pnl_if_held_10 = (price_after_10 - entry_price) / entry_price if price_after_10 else None
        pnl_at_max = (max_price - entry_price) / entry_price if max_price else None
        pnl_at_min = (min_price - entry_price) / entry_price if min_price else None

        results.append({
            'exit_time': exit['exit_time'],
            'pnl_at_exit': pnl_at_exit,
            'pnl_if_held_5': pnl_if_held_5,
            'pnl_if_held_10': pnl_if_held_10,
            'pnl_at_max_10': pnl_at_max,
            'pnl_at_min_10': pnl_at_min,
            'better_if_held_5': pnl_if_held_5 > pnl_at_exit if pnl_if_held_5 else None,
            'better_if_held_10': pnl_if_held_10 > pnl_at_exit if pnl_if_held_10 else None,
        })

    # 결과 출력
    print(f"{'시간':<20} {'청산시':<10} {'5봉후':<10} {'10봉후':<10} {'최고':<10} {'최저':<10} {'판정'}")
    print("-" * 80)

    better_5 = 0
    better_10 = 0
    worse_5 = 0
    worse_10 = 0

    for r in results:
        exit_pnl = f"{r['pnl_at_exit']*100:+.2f}%"
        held_5 = f"{r['pnl_if_held_5']*100:+.2f}%" if r['pnl_if_held_5'] is not None else "N/A"
        held_10 = f"{r['pnl_if_held_10']*100:+.2f}%" if r['pnl_if_held_10'] is not None else "N/A"
        max_10 = f"{r['pnl_at_max_10']*100:+.2f}%" if r['pnl_at_max_10'] is not None else "N/A"
        min_10 = f"{r['pnl_at_min_10']*100:+.2f}%" if r['pnl_at_min_10'] is not None else "N/A"

        if r['better_if_held_5']:
            better_5 += 1
            judgment = "홀딩이 나음"
        elif r['better_if_held_5'] is False:
            worse_5 += 1
            judgment = "청산이 나음"
        else:
            judgment = "-"

        if r['better_if_held_10']:
            better_10 += 1
        elif r['better_if_held_10'] is False:
            worse_10 += 1

        print(f"{str(r['exit_time']):<20} {exit_pnl:<10} {held_5:<10} {held_10:<10} {max_10:<10} {min_10:<10} {judgment}")

    # 요약
    total = len(results)
    print("\n" + "=" * 80)
    print(f"📊 SIGNAL 청산 분석 요약 ({total}건)")
    print("=" * 80)
    print(f"5봉 후 홀딩이 나았던 경우: {better_5}건 ({better_5/total*100:.1f}%)")
    print(f"5봉 후 청산이 나았던 경우: {worse_5}건 ({worse_5/total*100:.1f}%)")
    print(f"10봉 후 홀딩이 나았던 경우: {better_10}건 ({better_10/total*100:.1f}%)")
    print(f"10봉 후 청산이 나았던 경우: {worse_10}건 ({worse_10/total*100:.1f}%)")

    # 평균 손익 비교
    avg_exit = sum(r['pnl_at_exit'] for r in results) / total * 100
    avg_held_5 = sum(r['pnl_if_held_5'] for r in results if r['pnl_if_held_5']) / len([r for r in results if r['pnl_if_held_5']]) * 100
    avg_held_10 = sum(r['pnl_if_held_10'] for r in results if r['pnl_if_held_10']) / len([r for r in results if r['pnl_if_held_10']]) * 100

    print(f"\n평균 손익:")
    print(f"  청산 시점: {avg_exit:+.2f}%")
    print(f"  5봉 홀딩: {avg_held_5:+.2f}%")
    print(f"  10봉 홀딩: {avg_held_10:+.2f}%")

    if avg_held_5 > avg_exit:
        print(f"\n💡 결론: 5봉 더 홀딩했으면 평균 {avg_held_5 - avg_exit:+.2f}%p 더 벌었음")
    else:
        print(f"\n💡 결론: 청산 타이밍이 적절했음 (홀딩 시 {avg_held_5 - avg_exit:+.2f}%p)")


if __name__ == '__main__':
    analyze_signal_exits()
