# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_data_collector.py

"""
Phase 1 백테스트용 데이터 수집기

1년치 OHLCV 데이터를 수집하여 CSV로 저장

사용법:
    python scripts/backtest_data_collector.py

출력:
    archive/backtest/SYMBOL_daily.csv
    archive/backtest/SYMBOL_4h.csv
"""

import os
import sys
import time
from datetime import datetime, timedelta

import pandas as pd
import pyupbit

# 프로젝트 루트 설정
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# 출력 디렉토리
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "archive", "backtest")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 드라이런 대상 코인
BACKTEST_COINS = {
    "LONG": ["KRW-BTC", "KRW-ETH"],
    "HIGH_VOL": ["KRW-SOL", "KRW-SEI", "KRW-PEPE", "KRW-SUI", "KRW-AVAX"],
    "MID_VOL": ["KRW-LINK", "KRW-NEAR", "KRW-APT", "KRW-OP", "KRW-POL"],
    "LOW_VOL": ["KRW-ADA", "KRW-BCH", "KRW-XLM", "KRW-TRX", "KRW-ETC"],
}


def fetch_ohlcv_all(symbol: str, interval: str, days: int = 365) -> pd.DataFrame:
    """
    장기간 OHLCV 데이터 수집 (API 200개 제한 우회)

    Args:
        symbol: 심볼 (예: KRW-BTC)
        interval: 봉 타입 (day, minute240)
        days: 수집할 기간 (일)

    Returns:
        pd.DataFrame: OHLCV 데이터
    """
    all_data = []

    # interval별 하루당 봉 개수
    candles_per_day = {
        "day": 1,
        "minute240": 6,   # 4시간봉
        "minute60": 24,   # 1시간봉
        "minute30": 48,   # 30분봉
        "minute15": 96,   # 15분봉
    }

    total_candles = days * candles_per_day.get(interval, 1)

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

            # 다음 페이지 기준 날짜
            to_date = df.index[0]

            # API 제한 방지
            time.sleep(0.15)

        except Exception as e:
            print(f"    오류: {e}")
            break

    if not all_data:
        return pd.DataFrame()

    # 병합 및 정렬
    result = pd.concat(all_data)
    result = result[~result.index.duplicated(keep='first')]
    result = result.sort_index()

    print(f"    → {len(result)}개 봉 수집 완료")

    return result


def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    기술적 지표 계산 (백테스트용)
    """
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

    # 추세 필터 (MA20 >= MA60)
    df['uptrend'] = (df['ma20'] >= df['ma60']).astype(int)

    return df


def main():
    print("="*60)
    print("📊 Phase 1 백테스트 데이터 수집")
    print("="*60)
    print(f"출력 디렉토리: {OUTPUT_DIR}")
    print(f"수집 기간: 1년 (365일)")
    print()

    all_coins = []
    for group, coins in BACKTEST_COINS.items():
        all_coins.extend(coins)

    print(f"대상 코인: {len(all_coins)}개")
    print(f"  {all_coins}")
    print()

    # 각 코인별 데이터 수집
    for i, symbol in enumerate(all_coins, 1):
        print(f"\n[{i}/{len(all_coins)}] {symbol}")

        # 일봉 데이터
        df_daily = fetch_ohlcv_all(symbol, "day", days=365)
        if not df_daily.empty:
            df_daily = calculate_indicators(df_daily)
            filename = f"{symbol.replace('KRW-', '')}_daily.csv"
            filepath = os.path.join(OUTPUT_DIR, filename)
            df_daily.to_csv(filepath)
            print(f"    저장: {filename}")

        # 4시간봉 데이터
        df_4h = fetch_ohlcv_all(symbol, "minute240", days=365)
        if not df_4h.empty:
            df_4h = calculate_indicators(df_4h)
            filename = f"{symbol.replace('KRW-', '')}_4h.csv"
            filepath = os.path.join(OUTPUT_DIR, filename)
            df_4h.to_csv(filepath)
            print(f"    저장: {filename}")

        # 30분봉 데이터 (고해상도 백테스트용)
        df_30m = fetch_ohlcv_all(symbol, "minute30", days=90)  # 3개월치
        if not df_30m.empty:
            df_30m = calculate_indicators(df_30m)
            filename = f"{symbol.replace('KRW-', '')}_30m.csv"
            filepath = os.path.join(OUTPUT_DIR, filename)
            df_30m.to_csv(filepath)
            print(f"    저장: {filename}")

        # API 부하 방지
        time.sleep(0.5)

    print("\n" + "="*60)
    print("✅ 데이터 수집 완료")
    print("="*60)

    # 수집 결과 요약
    files = os.listdir(OUTPUT_DIR)
    csv_files = [f for f in files if f.endswith('.csv')]
    print(f"\n생성된 파일: {len(csv_files)}개")
    for f in sorted(csv_files):
        filepath = os.path.join(OUTPUT_DIR, f)
        size_kb = os.path.getsize(filepath) / 1024
        print(f"  {f:20s} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
