# Tag: debug (삭제 가능 - 멀티 상황 테스트 완료 후 제거)
# Path: /Users/hodduk/Documents/git/coinet/src/multi_test2.py

"""
다양한 상황 백테스트 v2
- pyupbit 데이터 제한으로 최근 데이터 위주
- 2024년 구간별 + ETH + 다른 코인
"""

import pandas as pd
import pyupbit
from datetime import datetime, timedelta
from strategy import Strategy
from risk_manager import RiskManager
import time


def fetch_recent_data(symbol, days=365):
    """최근 N일 데이터 수집"""
    print(f"📊 {symbol} 최근 {days}일 데이터 수집 중...")

    all_data = []
    count_needed = days * 6  # 4시간봉

    df = pyupbit.get_ohlcv(symbol, interval="minute240", count=min(200, count_needed))
    if df is not None and not df.empty:
        all_data.append(df)

    while len(pd.concat(all_data) if all_data else pd.DataFrame()) < count_needed:
        if not all_data:
            break
        oldest = all_data[0].index[0]
        time.sleep(0.2)  # API 제한 방지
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

    print(f"✅ {len(df)}개 봉 로드 ({df.index[0].strftime('%Y-%m-%d')} ~ {df.index[-1].strftime('%Y-%m-%d')})")
    return df


def filter_by_period(df, start_date, end_date, name):
    """특정 기간 필터링"""
    filtered = df[(df.index >= start_date) & (df.index < end_date)]
    if len(filtered) > 60:
        return filtered, name
    return pd.DataFrame(), name


def run_backtest(df, test_name=""):
    """RSI<35 조건으로 백테스트"""
    if df.empty or len(df) < 100:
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

            if trend in ['UPTREND', 'NEUTRAL'] and rsi < 35 and volume_ratio > 0.8:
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
        return {'name': test_name, 'trades': 0, 'win_rate': 0, 'return': 0, 'mdd': 0,
                'stop_loss': 0, 'take_profit': 0, 'trailing': 0, 'signal': 0}

    wins = sum(1 for t in trades if t['pnl'] > 0)
    win_rate = (wins / total_trades * 100)
    total_return = ((balance - 500000) / 500000) * 100

    peak = equity_curve[0]
    max_dd = 0
    for value in equity_curve:
        if value > peak:
            peak = value
        dd = (peak - value) / peak * 100
        max_dd = max(max_dd, dd)

    return {
        'name': test_name,
        'trades': total_trades,
        'win_rate': win_rate,
        'return': total_return,
        'mdd': max_dd,
        'stop_loss': sum(1 for t in trades if t['reason'] == 'STOP_LOSS'),
        'take_profit': sum(1 for t in trades if t['reason'] == 'TAKE_PROFIT'),
        'trailing': sum(1 for t in trades if t['reason'] == 'TRAILING_STOP'),
        'signal': sum(1 for t in trades if t['reason'] == 'SIGNAL')
    }


def main():
    results = []

    # 1. BTC 전체 데이터 수집
    btc_df = fetch_recent_data('KRW-BTC', days=730)  # 2년

    if not btc_df.empty:
        # BTC 구간별 테스트
        periods = [
            ('2024-01-01', '2024-04-01', 'BTC 2024 Q1 (상승장)'),
            ('2024-04-01', '2024-08-01', 'BTC 2024 Q2-Q3 (횡보)'),
            ('2024-08-01', '2024-09-01', 'BTC 2024 8월 (급락)'),
            ('2024-09-01', '2025-01-01', 'BTC 2024 Q4 (급등)'),
            ('2023-01-01', '2024-01-01', 'BTC 2023년 전체'),
        ]

        for start, end, name in periods:
            filtered, _ = filter_by_period(btc_df, start, end, name)
            if not filtered.empty:
                result = run_backtest(filtered, name)
                if result:
                    results.append(result)

    # 2. ETH 테스트
    print()
    eth_df = fetch_recent_data('KRW-ETH', days=365)
    if not eth_df.empty:
        result = run_backtest(eth_df, 'ETH 2024년')
        if result:
            results.append(result)

    # 3. SOL 테스트
    print()
    sol_df = fetch_recent_data('KRW-SOL', days=365)
    if not sol_df.empty:
        result = run_backtest(sol_df, 'SOL 2024년')
        if result:
            results.append(result)

    # 결과 출력
    print("\n" + "=" * 95)
    print("📊 다양한 상황 백테스트 결과 (RSI < 35 조건)")
    print("=" * 95)
    print(f"{'테스트':<25} {'거래':<6} {'승률':<8} {'수익률':<10} {'MDD':<8} {'손절':<6} {'익절':<6} {'판정'}")
    print("-" * 95)

    passed = 0
    total = 0

    for r in results:
        total += 1
        if r['trades'] == 0:
            judgment = "⚪ 거래없음"
        elif r['return'] > 5 and r['win_rate'] > 45:
            judgment = "✅ 우수"
            passed += 1
        elif r['return'] > 0:
            judgment = "✅ 통과"
            passed += 1
        elif r['return'] > -5 and r['mdd'] < 15:
            judgment = "⚠️ 방어"
            passed += 0.5
        else:
            judgment = "❌ 탈락"

        print(f"{r['name']:<25} {r['trades']:<6} {r['win_rate']:.1f}%{'':<2} {r['return']:+.2f}%{'':<3} {r['mdd']:.1f}%{'':<3} {r['stop_loss']:<6} {r['take_profit']:<6} {judgment}")

    print("=" * 95)

    # 종합 판정
    print("\n🎯 종합 판정")
    print("-" * 95)

    pass_rate = passed / total if total > 0 else 0

    if pass_rate >= 0.8:
        print(f"✅ {passed:.0f}/{total} 통과 ({pass_rate*100:.0f}%) - 전략 검증 완료! 실전 투입 권장")
    elif pass_rate >= 0.6:
        print(f"⚠️ {passed:.0f}/{total} 통과 ({pass_rate*100:.0f}%) - 대부분 상황에서 작동, BTC 위주 권장")
    else:
        print(f"❌ {passed:.0f}/{total} 통과 ({pass_rate*100:.0f}%) - 추가 검토 필요")


if __name__ == '__main__':
    main()
