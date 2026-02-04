# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/cooldown_effect_test.py
"""
Phase 4: 쿨다운 효과 측정

BAD_ENTRY 발생 시 심볼 쿨다운 적용 전/후 성과 비교
"""

import os
import sys
from datetime import datetime, timedelta
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import numpy as np


def load_ohlcv(symbol: str) -> pd.DataFrame:
    """OHLCV 데이터 로드"""
    # 다양한 파일 형식 시도
    paths = [
        f"archive/ohlcv/{symbol}_30m_202402-202512.csv",
        f"archive/ohlcv/{symbol}_30m_12mo.csv",
        f"archive/ohlcv/{symbol}_30m_23mo.parquet",
    ]

    for path in paths:
        if os.path.exists(path):
            if path.endswith(".parquet"):
                df = pd.read_parquet(path)
            else:
                df = pd.read_csv(path, index_col=0)
                df.index = pd.to_datetime(df.index)
                df = df.reset_index()
                df.columns = ["timestamp"] + list(df.columns[1:])

            if "timestamp" not in df.columns and df.index.name == "timestamp":
                df = df.reset_index()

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
    df["volatility"] = df["close"].pct_change().rolling(48).std() * 100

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

        # 청산 시뮬레이션
        tp_price = entry_price * (1 + tp_pct)
        sl_price = entry_price * (1 - sl_pct)

        exit_price = None
        exit_reason = None
        mfe = 0  # Maximum Favorable Excursion

        for j in range(1, max_hold // 30 + 1):
            if i + j >= len(df):
                break

            candle = df.iloc[i + j]
            high = candle["high"]
            low = candle["low"]
            close = candle["close"]

            # MFE 업데이트
            current_mfe = (high - entry_price) / entry_price
            mfe = max(mfe, current_mfe)

            # 익절
            if high >= tp_price:
                exit_price = tp_price
                exit_reason = "TAKE_PROFIT"
                break

            # 손절
            if low <= sl_price:
                exit_price = sl_price
                exit_reason = "STOP_LOSS"
                break

        # 타임아웃
        if exit_price is None:
            exit_price = df.iloc[min(i + max_hold // 30, len(df) - 1)]["close"]
            exit_reason = "TIMEOUT"

        pnl_pct = (exit_price - entry_price) / entry_price

        # TIMEOUT 분류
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

        # 다음 진입은 청산 후
        i = i + max_hold // 30 + 1

    return trades


def apply_cooldown(trades: list, cooldown_hours: float = 2.0) -> list:
    """쿨다운 적용하여 거래 필터링"""
    # 시간순 정렬
    trades_sorted = sorted(trades, key=lambda x: x["entry_time"])

    # 심볼별 쿨다운 상태
    cooldowns = {}  # symbol -> cooldown_until

    filtered = []
    blocked_count = 0

    for trade in trades_sorted:
        symbol = trade["symbol"]
        entry_time = trade["entry_time"]

        # 쿨다운 체크
        if symbol in cooldowns:
            if entry_time < cooldowns[symbol]:
                blocked_count += 1
                continue  # 쿨다운 중 - 진입 차단

        filtered.append(trade)

        # BAD_ENTRY면 쿨다운 설정
        if trade["timeout_class"] == "BAD_ENTRY":
            cooldowns[symbol] = entry_time + timedelta(hours=cooldown_hours)

    return filtered, blocked_count


def analyze_results(trades: list, label: str):
    """결과 분석"""
    if not trades:
        print(f"\n[{label}] 거래 없음")
        return {}

    df = pd.DataFrame(trades)

    total = len(df)
    wins = len(df[df["pnl_pct"] > 0])
    win_rate = wins / total * 100
    avg_pnl = df["pnl_pct"].mean() * 100
    total_pnl = df["pnl_pct"].sum() * 100

    # TIMEOUT 분석
    timeouts = df[df["exit_reason"] == "TIMEOUT"]
    timeout_rate = len(timeouts) / total * 100 if total > 0 else 0

    bad_entry = len(df[df["timeout_class"] == "BAD_ENTRY"])
    partial = len(df[df["timeout_class"] == "PARTIAL"])
    miss = len(df[df["timeout_class"] == "MISS_BY_TIME"])

    print(f"\n[{label}]")
    print(f"  거래 수: {total}")
    print(f"  승률: {win_rate:.1f}%")
    print(f"  평균 PNL: {avg_pnl:+.2f}%")
    print(f"  누적 PNL: {total_pnl:+.1f}%")
    print(f"  TIMEOUT 비율: {timeout_rate:.1f}%")
    print(f"    - BAD_ENTRY: {bad_entry} ({bad_entry/total*100:.1f}%)")
    print(f"    - PARTIAL: {partial} ({partial/total*100:.1f}%)")
    print(f"    - MISS_BY_TIME: {miss} ({miss/total*100:.1f}%)")

    return {
        "total": total,
        "win_rate": win_rate,
        "avg_pnl": avg_pnl,
        "total_pnl": total_pnl,
        "timeout_rate": timeout_rate,
        "bad_entry": bad_entry,
        "partial": partial,
        "miss": miss,
    }


def simulate_multi_symbol(symbols: list, val_start: str, val_end: str, cooldown_hours: float = 0):
    """
    멀티심볼 시간순 시뮬레이션 (현실적 쿨다운 테스트)

    - 30분마다 모든 심볼 체크
    - 진입 조건 맞는 심볼 중 첫 번째 진입
    - 쿨다운 적용 시 해당 심볼 차단
    """
    # 데이터 로드
    dfs = {}
    for symbol in symbols:
        df = load_ohlcv(symbol)
        if df is not None:
            df = df[(df["timestamp"] >= val_start) & (df["timestamp"] <= val_end)]
            if len(df) >= 100:
                df = df.copy()
                df["rsi"] = calculate_rsi(df["close"])
                df = df.set_index("timestamp")
                dfs[symbol] = df

    if not dfs:
        return [], 0

    # 모든 타임스탬프 수집
    all_times = set()
    for df in dfs.values():
        all_times.update(df.index.tolist())
    all_times = sorted(all_times)

    # 시뮬레이션
    trades = []
    blocked_count = 0
    cooldowns = {}  # symbol -> cooldown_until
    current_position = None  # (symbol, entry_time, entry_price)

    tp_pct = 0.05
    sl_pct = 0.02
    max_hold_candles = 8  # 4시간

    for i, ts in enumerate(all_times):
        # 포지션 청산 체크
        if current_position:
            pos_symbol = current_position[0]
            entry_time = current_position[1]
            entry_price = current_position[2]
            mfe = current_position[3] if len(current_position) > 3 else 0

            if pos_symbol in dfs and ts in dfs[pos_symbol].index:
                row = dfs[pos_symbol].loc[ts]
                hold_time = (ts - entry_time).total_seconds() / 1800  # 30분 단위

                # MFE 추적
                current_mfe = (row["high"] - entry_price) / entry_price
                mfe = max(mfe, current_mfe)
                current_position = (pos_symbol, entry_time, entry_price, mfe)

                exit_reason = None
                exit_price = None

                # 익절
                if row["high"] >= entry_price * (1 + tp_pct):
                    exit_price = entry_price * (1 + tp_pct)
                    exit_reason = "TAKE_PROFIT"
                # 손절
                elif row["low"] <= entry_price * (1 - sl_pct):
                    exit_price = entry_price * (1 - sl_pct)
                    exit_reason = "STOP_LOSS"
                # 타임아웃
                elif hold_time >= max_hold_candles:
                    exit_price = row["close"]
                    exit_reason = "TIMEOUT"

                if exit_reason:
                    pnl_pct = (exit_price - entry_price) / entry_price

                    timeout_class = None
                    if exit_reason == "TIMEOUT":
                        if mfe < 0.005:
                            timeout_class = "BAD_ENTRY"
                        elif mfe < 0.015:
                            timeout_class = "PARTIAL"
                        else:
                            timeout_class = "MISS_BY_TIME"

                        # BAD_ENTRY 시 쿨다운 설정
                        if cooldown_hours > 0 and timeout_class == "BAD_ENTRY":
                            cooldowns[pos_symbol] = ts + timedelta(hours=cooldown_hours)

                    trades.append({
                        "symbol": pos_symbol,
                        "entry_time": entry_time,
                        "entry_price": entry_price,
                        "exit_price": exit_price,
                        "pnl_pct": pnl_pct,
                        "exit_reason": exit_reason,
                        "mfe": mfe,
                        "timeout_class": timeout_class,
                    })

                    current_position = None

        # 포지션 없으면 진입 체크
        if current_position is None:
            for symbol in symbols:
                if symbol not in dfs or ts not in dfs[symbol].index:
                    continue

                row = dfs[symbol].loc[ts]

                # 쿨다운 체크
                if cooldown_hours > 0 and symbol in cooldowns:
                    if ts < cooldowns[symbol]:
                        blocked_count += 1
                        continue

                # 진입 조건: RSI < 35
                if pd.notna(row["rsi"]) and row["rsi"] < 35:
                    current_position = (symbol, ts, row["close"], 0)
                    break  # 첫 번째 심볼만 진입

    return trades, blocked_count


def main():
    print("=" * 60)
    print("Phase 4: 쿨다운 효과 측정 (멀티심볼 시뮬레이션)")
    print("=" * 60)

    symbols = ["SHIB", "TRX", "MANA", "BCH", "DOGE", "XRP", "AVAX", "XLM",
               "APT", "SOL", "SUI", "SEI", "AXS", "HBAR", "NEAR"]

    val_start = "2025-02-01"
    val_end = "2025-12-31"

    print(f"\n기간: {val_start} ~ {val_end}")
    print(f"심볼: {len(symbols)}개")

    # 쿨다운 없이 시뮬레이션
    print("\n시뮬레이션 중 (쿨다운 없음)...")
    trades_no_cd, _ = simulate_multi_symbol(symbols, val_start, val_end, cooldown_hours=0)
    result_before = analyze_results(trades_no_cd, "쿨다운 적용 전")

    # 쿨다운 적용 시뮬레이션
    print("\n시뮬레이션 중 (쿨다운 2시간)...")
    trades_with_cd, blocked = simulate_multi_symbol(symbols, val_start, val_end, cooldown_hours=2.0)
    result_after = analyze_results(trades_with_cd, "쿨다운 적용 후 (2시간)")

    # 비교
    print("\n" + "=" * 60)
    print("효과 비교")
    print("=" * 60)

    if result_before and result_after:
        print(f"\n  쿨다운으로 스킵된 진입 체크: {blocked}회")
        print(f"  거래 수 변화: {result_before['total']} → {result_after['total']} ({result_after['total'] - result_before['total']:+d})")
        print(f"  승률 변화: {result_before['win_rate']:.1f}% → {result_after['win_rate']:.1f}% ({result_after['win_rate'] - result_before['win_rate']:+.1f}%p)")
        print(f"  평균 PNL 변화: {result_before['avg_pnl']:+.2f}% → {result_after['avg_pnl']:+.2f}% ({result_after['avg_pnl'] - result_before['avg_pnl']:+.2f}%p)")
        print(f"  누적 PNL 변화: {result_before['total_pnl']:+.1f}% → {result_after['total_pnl']:+.1f}%")
        print(f"  BAD_ENTRY 변화: {result_before['bad_entry']} → {result_after['bad_entry']} ({result_after['bad_entry'] - result_before['bad_entry']:+d})")

        print("\n" + "-" * 40)
        if result_after['avg_pnl'] > result_before['avg_pnl']:
            improvement = result_after['avg_pnl'] - result_before['avg_pnl']
            print(f"✅ 쿨다운 적용 시 평균 PNL +{improvement:.2f}%p 개선")
        elif result_after['avg_pnl'] == result_before['avg_pnl']:
            print("➡️ 평균 PNL 변화 없음")
        else:
            print("⚠️ 쿨다운 적용 시 평균 PNL 감소")

        if result_after['bad_entry'] < result_before['bad_entry']:
            reduction = (result_before['bad_entry'] - result_after['bad_entry']) / result_before['bad_entry'] * 100
            print(f"✅ BAD_ENTRY {reduction:.1f}% 감소")


if __name__ == "__main__":
    main()
