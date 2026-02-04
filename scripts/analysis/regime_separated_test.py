# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/regime_separated_test.py
"""
레짐 분리 테스트

BTC 가격 기반으로 시장 레짐(상승/횡보/하락)을 분류하고
각 레짐별 전략 성과를 비교 분석
"""

import os
import sys
from datetime import datetime, timedelta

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


def classify_regime(btc_df: pd.DataFrame, lookback_days: int = 14) -> pd.DataFrame:
    """
    BTC 가격 기반 레짐 분류
    - UPTREND: 14일 수익률 > 5%
    - DOWNTREND: 14일 수익률 < -5%
    - SIDEWAYS: 그 외
    """
    df = btc_df.copy()
    lookback_bars = lookback_days * 48  # 30분봉 기준

    df["return_14d"] = df["close"].pct_change(lookback_bars) * 100

    def get_regime(ret):
        if pd.isna(ret):
            return "UNKNOWN"
        if ret > 5:
            return "UPTREND"
        elif ret < -5:
            return "DOWNTREND"
        else:
            return "SIDEWAYS"

    df["regime"] = df["return_14d"].apply(get_regime)
    return df[["timestamp", "regime", "return_14d"]]


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """RSI 계산"""
    delta = prices.diff()
    gain = delta.where(delta > 0, 0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def simulate_trades(df: pd.DataFrame, symbol: str, regime_df: pd.DataFrame,
                    tp_pct=0.05, sl_pct=0.02, max_hold=240):
    """단일 심볼 거래 시뮬레이션 (레짐 정보 포함)"""
    trades = []
    df = df.copy()
    df["rsi"] = calculate_rsi(df["close"])

    # 레짐 매핑
    regime_map = dict(zip(regime_df["timestamp"], regime_df["regime"]))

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

        # 진입 시점의 레짐 확인
        regime = regime_map.get(entry_time, "UNKNOWN")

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
            "regime": regime,
        })

        i = i + max_hold // 30 + 1

    return trades


def analyze_by_regime(trades: list) -> dict:
    """레짐별 분석"""
    if not trades:
        return {}

    df = pd.DataFrame(trades)
    results = {}

    for regime in ["UPTREND", "SIDEWAYS", "DOWNTREND", "UNKNOWN"]:
        regime_df = df[df["regime"] == regime]
        if len(regime_df) == 0:
            continue

        total = len(regime_df)
        wins = len(regime_df[regime_df["pnl_pct"] > 0])
        win_rate = wins / total * 100
        avg_pnl = regime_df["pnl_pct"].mean() * 100

        tp_count = len(regime_df[regime_df["exit_reason"] == "TAKE_PROFIT"])
        sl_count = len(regime_df[regime_df["exit_reason"] == "STOP_LOSS"])
        timeout_count = len(regime_df[regime_df["exit_reason"] == "TIMEOUT"])

        tp_rate = tp_count / total * 100
        sl_rate = sl_count / total * 100
        timeout_rate = timeout_count / total * 100

        # TIMEOUT 세부 분류
        timeouts = regime_df[regime_df["exit_reason"] == "TIMEOUT"]
        bad_entry = len(timeouts[timeouts["timeout_class"] == "BAD_ENTRY"])
        bad_entry_rate = bad_entry / len(timeouts) * 100 if len(timeouts) > 0 else 0

        results[regime] = {
            "total": total,
            "win_rate": win_rate,
            "avg_pnl": avg_pnl,
            "tp_rate": tp_rate,
            "sl_rate": sl_rate,
            "timeout_rate": timeout_rate,
            "bad_entry_rate": bad_entry_rate,
        }

    return results


def main():
    print("=" * 70)
    print("레짐 분리 테스트 (상승/횡보/하락 구간별 성과 분석)")
    print("=" * 70)

    # 심볼 목록
    symbols = ["BTC", "ETH", "SOL", "AVAX", "NEAR", "APT", "SUI", "SEI",
               "LINK", "DOGE", "SHIB", "XRP", "TRX", "ADA", "BCH"]

    # BTC 데이터로 레짐 분류
    print("\nBTC 데이터로 레짐 분류 중...")
    btc_df = load_ohlcv("BTC")
    if btc_df is None:
        print("BTC 데이터 로드 실패")
        return

    regime_df = classify_regime(btc_df)

    # 레짐 분포 출력
    regime_counts = regime_df["regime"].value_counts()
    print("\n레짐 분포:")
    for regime, count in regime_counts.items():
        pct = count / len(regime_df) * 100
        print(f"  {regime}: {count} bars ({pct:.1f}%)")

    # 데이터 로드
    print("\n데이터 로드 중...")
    dfs = {}
    for symbol in symbols:
        df = load_ohlcv(symbol)
        if df is not None and len(df) > 100:
            dfs[symbol] = df
            print(f"  {symbol}: {len(df)} rows")

    print(f"\n총 {len(dfs)}개 심볼 로드됨")

    # 전체 거래 시뮬레이션
    print("\n거래 시뮬레이션 중...")
    all_trades = []
    for symbol, df in dfs.items():
        trades = simulate_trades(df, symbol, regime_df)
        all_trades.extend(trades)
        print(f"  {symbol}: {len(trades)} trades")

    print(f"\n총 {len(all_trades)}건 거래")

    # 레짐별 분석
    print("\n" + "=" * 70)
    print("레짐별 성과 분석")
    print("=" * 70)

    results = analyze_by_regime(all_trades)

    print("\n{:<12} {:>6} {:>8} {:>8} {:>8} {:>8} {:>10} {:>10}".format(
        "Regime", "N", "Win%", "PNL%", "TP%", "SL%", "TIMEOUT%", "BAD_ENT%"
    ))
    print("-" * 80)

    for regime in ["UPTREND", "SIDEWAYS", "DOWNTREND"]:
        if regime not in results:
            continue
        r = results[regime]
        print("{:<12} {:>6} {:>7.1f}% {:>+7.2f}% {:>7.1f}% {:>7.1f}% {:>9.1f}% {:>9.1f}%".format(
            regime,
            r["total"],
            r["win_rate"],
            r["avg_pnl"],
            r["tp_rate"],
            r["sl_rate"],
            r["timeout_rate"],
            r["bad_entry_rate"],
        ))

    # 레짐별 권장 사항
    print("\n" + "=" * 70)
    print("레짐별 권장 사항")
    print("=" * 70)

    for regime in ["UPTREND", "SIDEWAYS", "DOWNTREND"]:
        if regime not in results:
            continue
        r = results[regime]

        print(f"\n[{regime}]")

        if r["win_rate"] >= 50 and r["avg_pnl"] > 0:
            print(f"  ✅ 양호 - 승률 {r['win_rate']:.1f}%, PNL {r['avg_pnl']:+.2f}%")
            if regime == "UPTREND":
                print("  → ATTACK 모드 적합: 적극적 진입 권장")
        else:
            print(f"  ⚠️ 주의 - 승률 {r['win_rate']:.1f}%, PNL {r['avg_pnl']:+.2f}%")
            if r["bad_entry_rate"] > 40:
                print(f"  → BAD_ENTRY 비율 높음 ({r['bad_entry_rate']:.1f}%): 진입 조건 강화 필요")
            if r["timeout_rate"] > 40:
                print(f"  → TIMEOUT 비율 높음 ({r['timeout_rate']:.1f}%): TP 조정 또는 HOLD 연장 고려")
            if regime == "DOWNTREND":
                print("  → DEFENSE 모드 유지: 보수적 접근 권장")

    # 종합 결론
    print("\n" + "=" * 70)
    print("종합 결론")
    print("=" * 70)

    if "UPTREND" in results and "DOWNTREND" in results:
        up = results["UPTREND"]
        down = results["DOWNTREND"]

        up_better = up["avg_pnl"] > down["avg_pnl"]

        print(f"\n상승장 vs 하락장 PNL 차이: {up['avg_pnl'] - down['avg_pnl']:+.2f}%p")

        if up_better:
            print("✅ 상승장에서 성과가 더 좋음 → 레짐 기반 ATTACK/DEFENSE 스위칭 유효")
        else:
            print("⚠️ 하락장 성과가 더 좋음 → 역추세 전략 특성, 레짐 스위칭 재검토 필요")


if __name__ == "__main__":
    main()
