# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/walkforward_rolling.py
"""
Walk-forward 롤링 테스트

3개월 Train / 1개월 Val 창을 롤링하며 일관성 검증
"""

import os
import sys
from datetime import datetime
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import numpy as np


def load_ohlcv(symbol: str) -> pd.DataFrame:
    """OHLCV 데이터 로드"""
    paths = [
        f"archive/ohlcv/{symbol}_30m_202402-202512.csv",
        f"archive/ohlcv/{symbol}_30m_12mo.csv",
    ]
    for path in paths:
        if os.path.exists(path):
            df = pd.read_csv(path, index_col=0)
            df.index = pd.to_datetime(df.index)
            df = df.reset_index()
            df.columns = ["timestamp"] + list(df.columns[1:])
            df["timestamp"] = pd.to_datetime(df["timestamp"])
            return df
    return None


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """RSI 계산"""
    delta = prices.diff()
    gain = delta.where(delta > 0, 0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def simulate_trades(df: pd.DataFrame, symbol: str, tp_pct=0.05, sl_pct=0.02, max_hold=240):
    """단일 심볼 거래 시뮬레이션"""
    trades = []
    df = df.copy()
    df["rsi"] = calculate_rsi(df["close"])

    i = 0
    while i < len(df) - max_hold // 30:
        row = df.iloc[i]

        # 진입 조건: RSI < 35
        if pd.isna(row["rsi"]) or row["rsi"] >= 35:
            i += 1
            continue

        entry_price = row["close"]
        entry_time = row["timestamp"]
        entry_rsi = row["rsi"]

        tp_price = entry_price * (1 + tp_pct)
        sl_price = entry_price * (1 - sl_pct)

        exit_price = None
        exit_reason = None
        mfe = 0

        for j in range(1, max_hold // 30 + 1):
            if i + j >= len(df):
                break

            candle = df.iloc[i + j]
            high = candle["high"]
            low = candle["low"]

            current_mfe = (high - entry_price) / entry_price
            mfe = max(mfe, current_mfe)

            if high >= tp_price:
                exit_price = tp_price
                exit_reason = "TAKE_PROFIT"
                break

            if low <= sl_price:
                exit_price = sl_price
                exit_reason = "STOP_LOSS"
                break

        if exit_price is None:
            exit_price = df.iloc[min(i + max_hold // 30, len(df) - 1)]["close"]
            exit_reason = "TIMEOUT"

        pnl_pct = (exit_price - entry_price) / entry_price

        timeout_class = None
        if exit_reason == "TIMEOUT":
            if mfe < 0.005:
                timeout_class = "BAD_ENTRY"
            elif mfe < 0.015:
                timeout_class = "PARTIAL"
            else:
                timeout_class = "MISS_BY_TIME"

        trades.append({
            "symbol": symbol,
            "entry_time": entry_time,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "pnl_pct": pnl_pct,
            "exit_reason": exit_reason,
            "mfe": mfe,
            "timeout_class": timeout_class,
            "rsi": entry_rsi,
        })

        i = i + max_hold // 30 + 1

    return trades


def analyze_period(trades: list) -> dict:
    """기간 분석"""
    if not trades:
        return None

    df = pd.DataFrame(trades)
    total = len(df)
    wins = len(df[df["pnl_pct"] > 0])
    win_rate = wins / total * 100 if total > 0 else 0
    avg_pnl = df["pnl_pct"].mean() * 100

    timeouts = df[df["exit_reason"] == "TIMEOUT"]
    timeout_rate = len(timeouts) / total * 100 if total > 0 else 0

    bad_entry = len(df[df["timeout_class"] == "BAD_ENTRY"])
    bad_entry_rate = bad_entry / len(timeouts) * 100 if len(timeouts) > 0 else 0

    return {
        "total": total,
        "win_rate": win_rate,
        "avg_pnl": avg_pnl,
        "timeout_rate": timeout_rate,
        "bad_entry_rate": bad_entry_rate,
    }


def main():
    print("=" * 70)
    print("Walk-forward 롤링 테스트 (3개월 Train / 1개월 Val × 4회)")
    print("=" * 70)

    # 심볼 목록
    symbols = ["BTC", "ETH", "SOL", "AVAX", "NEAR", "APT", "SUI", "SEI",
               "LINK", "DOGE", "SHIB", "XRP", "TRX", "ADA", "BCH"]

    # 롤링 윈도우 정의
    windows = [
        ("2024-02-01", "2024-04-30", "2024-05-01", "2024-05-31"),  # Window 1
        ("2024-05-01", "2024-07-31", "2024-08-01", "2024-08-31"),  # Window 2
        ("2024-08-01", "2024-10-31", "2024-11-01", "2024-11-30"),  # Window 3
        ("2024-11-01", "2025-01-31", "2025-02-01", "2025-02-28"),  # Window 4
    ]

    # 데이터 로드
    print("\n데이터 로드 중...")
    dfs = {}
    for symbol in symbols:
        df = load_ohlcv(symbol)
        if df is not None and len(df) > 100:
            dfs[symbol] = df
            print(f"  {symbol}: {len(df)} rows")

    print(f"\n총 {len(dfs)}개 심볼 로드됨")

    # 롤링 테스트
    results = []

    for idx, (train_start, train_end, val_start, val_end) in enumerate(windows, 1):
        print(f"\n{'='*70}")
        print(f"Window {idx}: Train {train_start}~{train_end} / Val {val_start}~{val_end}")
        print("=" * 70)

        train_trades = []
        val_trades = []

        for symbol, df in dfs.items():
            # Train 기간
            train_df = df[(df["timestamp"] >= train_start) & (df["timestamp"] <= train_end)]
            if len(train_df) >= 100:
                train_trades.extend(simulate_trades(train_df, symbol))

            # Val 기간
            val_df = df[(df["timestamp"] >= val_start) & (df["timestamp"] <= val_end)]
            if len(val_df) >= 50:
                val_trades.extend(simulate_trades(val_df, symbol))

        train_result = analyze_period(train_trades)
        val_result = analyze_period(val_trades)

        if train_result and val_result:
            print(f"\n[Train] 거래:{train_result['total']} 승률:{train_result['win_rate']:.1f}% "
                  f"PNL:{train_result['avg_pnl']:+.2f}% TIMEOUT:{train_result['timeout_rate']:.1f}% "
                  f"BAD_ENTRY:{train_result['bad_entry_rate']:.1f}%")

            print(f"[Val]   거래:{val_result['total']} 승률:{val_result['win_rate']:.1f}% "
                  f"PNL:{val_result['avg_pnl']:+.2f}% TIMEOUT:{val_result['timeout_rate']:.1f}% "
                  f"BAD_ENTRY:{val_result['bad_entry_rate']:.1f}%")

            # 일관성 체크
            win_diff = abs(train_result['win_rate'] - val_result['win_rate'])
            pnl_diff = abs(train_result['avg_pnl'] - val_result['avg_pnl'])
            be_diff = abs(train_result['bad_entry_rate'] - val_result['bad_entry_rate'])

            consistency = "✅" if win_diff < 10 and pnl_diff < 0.3 and be_diff < 15 else "⚠️"
            print(f"\n일관성: {consistency} (승률차:{win_diff:.1f}%p PNL차:{pnl_diff:.2f}%p BAD_ENTRY차:{be_diff:.1f}%p)")

            results.append({
                "window": idx,
                "train_start": train_start,
                "val_end": val_end,
                "train_trades": train_result['total'],
                "val_trades": val_result['total'],
                "train_win_rate": train_result['win_rate'],
                "val_win_rate": val_result['win_rate'],
                "train_pnl": train_result['avg_pnl'],
                "val_pnl": val_result['avg_pnl'],
                "train_bad_entry": train_result['bad_entry_rate'],
                "val_bad_entry": val_result['bad_entry_rate'],
                "consistent": consistency == "✅",
            })

    # 최종 요약
    print("\n" + "=" * 70)
    print("최종 요약")
    print("=" * 70)

    if results:
        df_results = pd.DataFrame(results)
        consistent_count = df_results['consistent'].sum()
        print(f"\n일관성 통과: {consistent_count}/{len(results)} 윈도우")

        print(f"\n평균 Train 승률: {df_results['train_win_rate'].mean():.1f}%")
        print(f"평균 Val 승률: {df_results['val_win_rate'].mean():.1f}%")
        print(f"평균 Train PNL: {df_results['train_pnl'].mean():+.2f}%")
        print(f"평균 Val PNL: {df_results['val_pnl'].mean():+.2f}%")

        if consistent_count >= 3:
            print("\n✅ 전략 일관성 양호 (3/4 이상 통과)")
        else:
            print("\n⚠️ 전략 일관성 부족 (오버피팅 가능성)")


if __name__ == "__main__":
    main()
