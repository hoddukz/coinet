# Tag: temp
# Path: /Users/hodduk/Documents/git/coinet/scripts/collect_30m_data.py

"""
30분봉 데이터 수집기 (고해상도 백테스트용)

3개월치 30분봉 데이터 수집
"""

import os
import sys
import time
from datetime import datetime

import pandas as pd
import pyupbit

# 프로젝트 루트 설정
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# 출력 디렉토리
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "archive", "backtest")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 대상 코인
COINS = [
    "KRW-BTC", "KRW-ETH",  # LONG
    "KRW-SOL", "KRW-SEI", "KRW-PEPE", "KRW-SUI", "KRW-AVAX",  # HIGH_VOL
    "KRW-LINK", "KRW-NEAR", "KRW-APT", "KRW-OP", "KRW-POL",   # MID_VOL
    "KRW-ADA", "KRW-BCH", "KRW-XLM", "KRW-TRX", "KRW-ETC"     # LOW_VOL
]


def fetch_ohlcv_all(symbol: str, interval: str, days: int) -> pd.DataFrame:
    """장기간 OHLCV 데이터 수집"""
    all_data = []

    candles_per_day = {"minute30": 48, "minute60": 24}
    total_candles = days * candles_per_day.get(interval, 48)

    print(f"  [{symbol}] {interval} 수집 중... (약 {total_candles}개)")

    to_date = None
    collected = 0

    while collected < total_candles:
        try:
            if to_date:
                df = pyupbit.get_ohlcv(symbol, interval=interval, count=200, to=to_date)
            else:
                df = pyupbit.get_ohlcv(symbol, interval=interval, count=200)

            if df is None or df.empty:
                break

            all_data.append(df)
            collected += len(df)
            to_date = df.index[0]

            time.sleep(0.15)

        except Exception as e:
            print(f"    오류: {e}")
            break

    if not all_data:
        return pd.DataFrame()

    result = pd.concat(all_data)
    result = result[~result.index.duplicated(keep='first')]
    result = result.sort_index()

    print(f"    → {len(result)}개 봉 수집 완료")
    return result


def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """기술적 지표 계산"""
    if df.empty:
        return df

    # MA
    df['ma20'] = df['close'].rolling(20).mean()
    df['ma60'] = df['close'].rolling(60).mean()

    # RSI
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
    rs = gain / loss
    df['rsi'] = 100 - (100 / (1 + rs))

    # 변동률
    df['change_pct'] = df['close'].pct_change() * 100

    # 추세 필터
    df['uptrend'] = (df['ma20'] >= df['ma60']).astype(int)

    # 거래량 MA
    df['volume_ma20'] = df['volume'].rolling(20).mean()

    return df


def main():
    print("=" * 60)
    print("📊 30분봉 데이터 수집 (고해상도 백테스트용)")
    print("=" * 60)
    print(f"수집 기간: 3개월 (약 {90 * 48}개 봉)")
    print()

    for i, symbol in enumerate(COINS, 1):
        print(f"\n[{i}/{len(COINS)}] {symbol}")

        df = fetch_ohlcv_all(symbol, "minute30", days=90)

        if not df.empty:
            df = calculate_indicators(df)
            filename = f"{symbol.replace('KRW-', '')}_30m.csv"
            filepath = os.path.join(OUTPUT_DIR, filename)
            df.to_csv(filepath)
            print(f"    저장: {filename} ({len(df)}개)")

        time.sleep(0.3)

    print("\n" + "=" * 60)
    print("✅ 30분봉 데이터 수집 완료")
    print("=" * 60)


if __name__ == "__main__":
    main()
