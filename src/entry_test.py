# Tag: debug (삭제 가능 - 백테스트 비교 완료 후 제거)
# Path: /Users/hodduk/Documents/git/coinet/src/entry_test.py

"""
진입 조건 강화 백테스트 비교
- 현재: RSI < 40, volume_ratio > 0.8
- 테스트1: RSI < 35
- 테스트2: RSI < 35 + volume_ratio > 1.5
- 테스트3: RSI < 30 + volume_ratio > 1.5
"""

import pandas as pd
import pyupbit
from datetime import datetime
from strategy import Strategy
from risk_manager import RiskManager


def fetch_data():
    """2024년 BTC 데이터 수집"""
    print("📊 데이터 수집 중...")
    end_dt = datetime(2025, 1, 1)
    all_data = []

    df = pyupbit.get_ohlcv('KRW-BTC', interval="minute240", count=200, to=end_dt)
    if df is not None:
        all_data.append(df)

    for _ in range(15):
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
    df = df[(df.index >= '2024-01-01') & (df.index < '2025-01-01')]
    print(f"✅ {len(df)}개 봉 로드 완료\n")
    return df


def run_backtest(df, rsi_threshold, volume_threshold, test_name):
    """커스텀 조건으로 백테스트 실행"""
    strategy = Strategy(ma_period=20, ma_slope_threshold=0.001)
    rm = RiskManager(initial_balance=500000, slippage=0.001)

    # 지표 계산
    df_test = df.reset_index().rename(columns={'index': 'timestamp'})
    df_test = strategy.calculate_indicators(df_test)

    balance = 500000
    position = 0
    entry_price = 0
    trades = []
    equity_curve = [500000]

    for i in range(60, len(df_test)):
        row = df_test.iloc[i]
        price = row['close']
        rsi = row['RSI']
        volume_ratio = row['volume_ratio']
        trend = row['trend']

        # 포지션 있을 때
        if position > 0:
            current_pnl = (price - entry_price) / entry_price

            # 손절
            if current_pnl <= -0.02:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'STOP_LOSS'})
                position = 0
                continue

            # 트레일링 체크
            trailing_triggered, _ = rm.check_trailing_stop(current_pnl)
            if trailing_triggered:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'TRAILING_STOP'})
                rm.reset_trailing_stop()
                position = 0
                continue

            # 익절
            if current_pnl >= 0.05:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'TAKE_PROFIT'})
                position = 0
                continue

            # 추세역전 (수익구간 아닐때만)
            if rsi > 70 and current_pnl < 0.02:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'SIGNAL'})
                position = 0
                continue

        # 포지션 없을 때 - 진입 조건 체크
        else:
            # 급락 필터
            recent = df_test.iloc[max(0, i-6):i+1]
            if len(recent) >= 6:
                recent_high = recent['high'].max()
                drop_rate = (price - recent_high) / recent_high
                if drop_rate < -0.05:
                    continue

            # 커스텀 진입 조건
            if trend in ['UPTREND', 'NEUTRAL'] and rsi < rsi_threshold and volume_ratio > volume_threshold:
                buy_price = price * (1 + rm.slippage)
                position_size = balance * 0.5
                fee = rm.calculate_fee(position_size)
                quantity = (position_size - fee) / buy_price
                balance -= position_size
                position = quantity
                entry_price = buy_price
                rm.reset_trailing_stop()

        equity_curve.append(balance + (position * price if position > 0 else 0))

    # 마지막 포지션 청산
    if position > 0:
        sell_price = df_test.iloc[-1]['close'] * (1 - rm.slippage)
        sell_amount = position * sell_price
        fee = rm.calculate_fee(sell_amount)
        balance += (sell_amount - fee)
        current_pnl = (sell_price - entry_price) / entry_price
        trades.append({'pnl': current_pnl, 'reason': 'END'})

    # 결과 계산
    total_trades = len(trades)
    wins = sum(1 for t in trades if t['pnl'] > 0)
    win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
    total_return = ((balance - 500000) / 500000) * 100

    # MDD 계산
    peak = equity_curve[0]
    max_dd = 0
    for value in equity_curve:
        if value > peak:
            peak = value
        dd = (peak - value) / peak * 100
        max_dd = max(max_dd, dd)

    # 청산 사유 분석
    stop_loss = sum(1 for t in trades if t['reason'] == 'STOP_LOSS')
    take_profit = sum(1 for t in trades if t['reason'] == 'TAKE_PROFIT')
    trailing = sum(1 for t in trades if t['reason'] == 'TRAILING_STOP')
    signal = sum(1 for t in trades if t['reason'] == 'SIGNAL')

    return {
        'name': test_name,
        'trades': total_trades,
        'win_rate': win_rate,
        'return': total_return,
        'mdd': max_dd,
        'stop_loss': stop_loss,
        'take_profit': take_profit,
        'trailing': trailing,
        'signal': signal
    }


def main():
    df = fetch_data()

    tests = [
        (40, 0.8, "현재 (RSI<40, Vol>0.8)"),
        (35, 0.8, "테스트1 (RSI<35)"),
        (35, 1.5, "테스트2 (RSI<35 + Vol>1.5)"),
        (30, 1.5, "테스트3 (RSI<30 + Vol>1.5)"),
    ]

    results = []
    for rsi_th, vol_th, name in tests:
        result = run_backtest(df, rsi_th, vol_th, name)
        results.append(result)

    # 결과 출력
    print("=" * 80)
    print("📊 진입 조건 강화 백테스트 비교")
    print("=" * 80)
    print(f"{'조건':<30} {'거래':<8} {'승률':<10} {'수익률':<12} {'MDD':<10}")
    print("-" * 80)

    for r in results:
        print(f"{r['name']:<30} {r['trades']:<8} {r['win_rate']:.1f}%{'':<4} {r['return']:+.2f}%{'':<5} {r['mdd']:.2f}%")

    print("-" * 80)
    print("\n📋 청산 사유 분석")
    print("-" * 80)
    print(f"{'조건':<30} {'손절':<8} {'익절':<8} {'트레일링':<10} {'신호':<8}")
    print("-" * 80)

    for r in results:
        print(f"{r['name']:<30} {r['stop_loss']:<8} {r['take_profit']:<8} {r['trailing']:<10} {r['signal']:<8}")

    print("=" * 80)

    # 비용 분석
    print("\n💰 비용 분석 (거래당 0.3%)")
    print("-" * 80)
    for r in results:
        cost = r['trades'] * 0.3
        gross = r['return'] + cost
        print(f"{r['name']:<30} 비용: {cost:.1f}% | 비용제외 수익: {gross:+.1f}%")


if __name__ == '__main__':
    main()
