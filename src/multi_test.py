# Tag: debug (삭제 가능 - 멀티 상황 테스트 완료 후 제거)
# Path: /Users/hodduk/Documents/git/coinet/src/multi_test.py

"""
다양한 상황 백테스트
1. BTC 2023년 - 바닥 → 회복
2. ETH 2024년 - 다른 코인
3. BTC 2022년 - 대폭락장
"""

import pandas as pd
import pyupbit
from datetime import datetime
from strategy import Strategy
from risk_manager import RiskManager


def fetch_data(symbol, start_year, end_year):
    """데이터 수집"""
    print(f"📊 {symbol} {start_year}년 데이터 수집 중...")

    end_dt = datetime(end_year + 1, 1, 1)
    all_data = []

    df = pyupbit.get_ohlcv(symbol, interval="minute240", count=200, to=end_dt)
    if df is not None:
        all_data.append(df)

    # 충분한 데이터 수집 (약 3년치)
    for _ in range(20):
        if not all_data:
            break
        oldest = all_data[0].index[0]
        more = pyupbit.get_ohlcv(symbol, interval="minute240", count=200, to=oldest)
        if more is None or more.empty:
            break
        all_data.insert(0, more)

    if not all_data:
        print(f"❌ {symbol} 데이터 없음")
        return pd.DataFrame()

    df = pd.concat(all_data)
    df = df[~df.index.duplicated(keep='last')]
    df = df.sort_index()

    # 해당 연도만 필터링
    start_date = f'{start_year}-01-01'
    end_date = f'{end_year + 1}-01-01'
    df = df[(df.index >= start_date) & (df.index < end_date)]

    if len(df) > 0:
        print(f"✅ {len(df)}개 봉 로드 ({df.index[0].strftime('%Y-%m-%d')} ~ {df.index[-1].strftime('%Y-%m-%d')})")
    else:
        print(f"❌ 해당 기간 데이터 없음")

    return df


def run_backtest(df, rsi_threshold=35, volume_threshold=0.8, test_name=""):
    """RSI<35 조건으로 백테스트"""
    if df.empty:
        return None

    strategy = Strategy(ma_period=20, ma_slope_threshold=0.001)
    rm = RiskManager(initial_balance=500000, slippage=0.001)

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

        if position > 0:
            current_pnl = (price - entry_price) / entry_price

            if current_pnl <= -0.02:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'STOP_LOSS'})
                position = 0
                continue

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

            if current_pnl >= 0.05:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'TAKE_PROFIT'})
                position = 0
                continue

            if rsi > 70 and current_pnl < 0.02:
                sell_price = price * (1 - rm.slippage)
                sell_amount = position * sell_price
                fee = rm.calculate_fee(sell_amount)
                balance += (sell_amount - fee)
                trades.append({'pnl': current_pnl, 'reason': 'SIGNAL'})
                position = 0
                continue

        else:
            recent = df_test.iloc[max(0, i-6):i+1]
            if len(recent) >= 6:
                recent_high = recent['high'].max()
                drop_rate = (price - recent_high) / recent_high
                if drop_rate < -0.05:
                    continue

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

    if position > 0:
        sell_price = df_test.iloc[-1]['close'] * (1 - rm.slippage)
        sell_amount = position * sell_price
        fee = rm.calculate_fee(sell_amount)
        balance += (sell_amount - fee)
        current_pnl = (sell_price - entry_price) / entry_price
        trades.append({'pnl': current_pnl, 'reason': 'END'})

    total_trades = len(trades)
    if total_trades == 0:
        return {
            'name': test_name,
            'trades': 0,
            'win_rate': 0,
            'return': 0,
            'mdd': 0,
            'stop_loss': 0,
            'take_profit': 0,
            'trailing': 0,
            'signal': 0
        }

    wins = sum(1 for t in trades if t['pnl'] > 0)
    win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
    total_return = ((balance - 500000) / 500000) * 100

    peak = equity_curve[0]
    max_dd = 0
    for value in equity_curve:
        if value > peak:
            peak = value
        dd = (peak - value) / peak * 100
        max_dd = max(max_dd, dd)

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
    tests = [
        ('KRW-BTC', 2023, 2023, 'BTC 2023년 (바닥→회복)'),
        ('KRW-ETH', 2024, 2024, 'ETH 2024년 (다른 코인)'),
        ('KRW-BTC', 2022, 2022, 'BTC 2022년 (대폭락장)'),
    ]

    results = []

    for symbol, start_year, end_year, name in tests:
        print(f"\n{'='*60}")
        df = fetch_data(symbol, start_year, end_year)
        if not df.empty:
            result = run_backtest(df, rsi_threshold=35, volume_threshold=0.8, test_name=name)
            if result:
                results.append(result)
        print()

    print("\n" + "=" * 90)
    print("📊 다양한 상황 백테스트 결과 (RSI < 35 조건)")
    print("=" * 90)
    print(f"{'테스트':<30} {'거래':<8} {'승률':<10} {'수익률':<12} {'MDD':<10} {'판정'}")
    print("-" * 90)

    for r in results:
        if r['trades'] == 0:
            judgment = "거래없음"
        elif r['return'] > 5 and r['win_rate'] > 40:
            judgment = "✅ 통과"
        elif r['return'] > 0:
            judgment = "⚠️ 보통"
        elif r['return'] > -10 and r['mdd'] < 20:
            judgment = "⚠️ 방어"
        else:
            judgment = "❌ 탈락"

        print(f"{r['name']:<30} {r['trades']:<8} {r['win_rate']:.1f}%{'':<4} {r['return']:+.2f}%{'':<5} {r['mdd']:.2f}%{'':<4} {judgment}")

    print("-" * 90)

    print("\n📋 청산 사유 분석")
    print("-" * 90)
    print(f"{'테스트':<30} {'손절':<8} {'익절':<8} {'트레일링':<10} {'신호':<8}")
    print("-" * 90)

    for r in results:
        print(f"{r['name']:<30} {r['stop_loss']:<8} {r['take_profit']:<8} {r['trailing']:<10} {r['signal']:<8}")

    print("=" * 90)

    # 종합 판정
    print("\n🎯 종합 판정")
    print("-" * 90)

    passed = sum(1 for r in results if r['return'] > 0)
    total = len(results)

    if passed == total:
        print(f"✅ {passed}/{total} 통과 - 전략 검증 완료! 실전 투입 가능")
    elif passed >= total * 0.6:
        print(f"⚠️ {passed}/{total} 통과 - 대부분 상황에서 작동, 일부 주의 필요")
    else:
        print(f"❌ {passed}/{total} 통과 - 추가 검토 필요")


if __name__ == '__main__':
    main()
