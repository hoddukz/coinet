#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/fetch_coin_daily.py
"""
업비트 **일봉**을 전 기간 받아 주식 백테스트 캐시와 같은 스키마로 저장한다.

왜 일봉인가
  LONG 진입 조건은 일봉 기준이다 (`ohlcv_cache.get(symbol, "day")`).
  `archive/ohlcv/`에 있는 30분봉은 SHORT 단타 분석용이고 기간도 2년뿐이다.
  업비트 일봉은 **2017-09까지** 거슬러가 BTC·ETH 각 3,300일을 준다.

스키마를 주식과 맞추는 이유
  `backtest_long_ma_period.py`를 **수정 없이** 재사용하기 위해서다.
  Open/High/Low/Close/Volume/Change + DatetimeIndex(name="Date").

사용:
  venv/bin/python scripts/fetch_coin_daily.py --out archive/ohlcv/daily
  venv/bin/python scripts/fetch_coin_daily.py --markets KRW-BTC,KRW-ETH,KRW-SOL
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.upbit.com/v1/candles/days"
REN = {
    "opening_price": "Open", "high_price": "High", "low_price": "Low",
    "trade_price": "Close", "candle_acc_trade_volume": "Volume",
    "change_rate": "Change",
}


def fetch_all(market: str, sleep: float = 0.12, hard_cap: int = 6000) -> list:
    """to 파라미터로 과거로 거슬러 가며 전부 받는다. 같은 응답이 오면 멈춘다."""
    rows, to = [], None
    while True:
        url = f"{API}?market={market}&count=200"
        if to:
            url += "&to=" + urllib.parse.quote(to)
        with urllib.request.urlopen(url, timeout=20) as r:
            page = json.load(r)
        if not page:
            break
        rows += page
        oldest = page[-1]["candle_date_time_utc"]
        if to == oldest:        # 더 이상 과거가 없다
            break
        to = oldest
        if len(rows) > hard_cap:
            print(f"  [WARN] {market}: {hard_cap}행 상한 도달 — 중단")
            break
        time.sleep(sleep)       # 공개 API 레이트리밋 여유
    return rows


def to_frame(rows: list) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["Date"] = pd.to_datetime(df["candle_date_time_kst"]).dt.normalize()
    df = df.rename(columns=REN)[["Date", "Open", "High", "Low", "Close", "Volume", "Change"]]
    return df.drop_duplicates("Date").set_index("Date").sort_index()


def main():
    ap = argparse.ArgumentParser(description="업비트 일봉 수집 (주식 캐시와 동일 스키마)")
    ap.add_argument("--markets", default="KRW-BTC,KRW-ETH")
    ap.add_argument("--out", default=os.path.join(ROOT, "archive", "ohlcv", "daily"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    for market in [m.strip() for m in a.markets.split(",") if m.strip()]:
        sym = market.split("-")[-1]
        t0 = time.time()
        try:
            df = to_frame(fetch_all(market))
        except Exception as e:
            print(f"  ❌ {market}: {type(e).__name__} {e}")
            continue
        path = os.path.join(a.out, f"{sym}_daily.pkl")
        df.to_pickle(path)
        print(f"  ✅ {sym:6s} {len(df):5d}일  {df.index.min().date()} ~ "
              f"{df.index.max().date()}  ({time.time() - t0:.1f}초)  → "
              f"{os.path.relpath(path, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
