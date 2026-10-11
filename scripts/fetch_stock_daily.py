#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/fetch_stock_daily.py
"""
KRX 전종목 **일봉**을 받아 기존 백테스트 캐시와 같은 스키마로 저장한다.

스키마를 맞추는 이유
  `backtest_long_ma_period.py`를 **수정 없이** 재사용하기 위해서다.
  Open/High/Low/Close/Volume/Change + DatetimeIndex. fdr이 이미 이 컬럼을 준다.

🔴 **생존편향 경고 — 이 데이터만으로 판단하면 안 된다**
  `fdr.StockListing("KRX")`는 **지금 상장된 종목만** 준다.
  `KRX-DELISTING`은 0행을 돌려준다(2026-10-11 확인) — 상폐 목록을 못 받는다.
  그래서 이 데이터로 12년을 백테스트하면 **"살아남은 종목만" 보게 되어
  수익률이 과대평가된다.**

  → 기존 `data/backtest_cache_survivorship_free/` 89종목(상폐 83개 포함)을
    **편향 없는 소표본**으로 함께 유지한다. 두 결과가 다르면 편향의 크기다.

  → 단 **봉인(holdout) 용도로는 유효하다.** 생존편향은 개발 구간과 봉인 구간에
    동일하게 작용하므로 "이 전략이 안 본 종목에서도 사나"는 여전히 답이 된다.

⚠️ **기간 제약**: fdr은 **3,000행 하드캡**이다. 종료일을 지정해도 과거로 못 간다
   (2026-10-11 확인). 삼성전자 기준 2014-07-16 ~ 현재, 약 12.2년이 최대다.

사용:
  venv/bin/python scripts/fetch_stock_daily.py --out archive/stock/daily
  venv/bin/python scripts/fetch_stock_daily.py --out <경로> --market KOSPI --limit 200
"""

import argparse
import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLS = ["Open", "High", "Low", "Close", "Volume", "Change"]


def main():
    ap = argparse.ArgumentParser(description="KRX 전종목 일봉 수집 (기존 캐시와 동일 스키마)")
    ap.add_argument("--out", default=os.path.join(ROOT, "archive", "stock", "daily"))
    ap.add_argument("--market", default="KRX", help="KRX | KOSPI | KOSDAQ")
    ap.add_argument("--start", default="2010-01-01", help="요청 시작일 (3000행 캡이 우선한다)")
    ap.add_argument("--min-bars", type=int, default=400, help="이보다 짧으면 저장하지 않는다")
    ap.add_argument("--limit", type=int, default=0, help="0이면 전체")
    ap.add_argument("--sleep", type=float, default=0.05)
    a = ap.parse_args()

    import FinanceDataReader as fdr

    os.makedirs(a.out, exist_ok=True)
    lst = fdr.StockListing(a.market)
    # 유니버스 메타를 함께 저장 — 나중에 시총·시장 필터에 쓴다
    keep = [c for c in ("Code", "Name", "Market", "Dept", "Close", "Marcap", "Stocks")
            if c in lst.columns]
    lst[keep].to_csv(os.path.join(a.out, "_universe.csv"), index=False, encoding="utf-8")
    codes = list(lst["Code"])
    if a.limit:
        codes = codes[:a.limit]
    names = dict(zip(lst["Code"], lst["Name"]))

    print(f"대상 {len(codes)}종목 ({a.market})   출력 {os.path.relpath(a.out, ROOT)}")
    print("🔴 생존편향: 지금 상장된 종목만이다. 상폐 목록은 받을 수 없다 (docstring 참조)")

    ok = short = fail = 0
    t0 = time.time()
    for i, code in enumerate(codes, 1):
        path = os.path.join(a.out, f"{code}.pkl")
        if os.path.exists(path):          # 이어받기
            ok += 1
            continue
        try:
            d = fdr.DataReader(code, a.start)
        except Exception:
            fail += 1
            continue
        if d is None or len(d) < a.min_bars or not set(COLS) <= set(d.columns):
            short += 1
            continue
        d = d[COLS].copy()
        d.index.name = "Date"
        d.to_pickle(path)
        ok += 1
        if i % 200 == 0:
            el = time.time() - t0
            print(f"  {i}/{len(codes)}  저장 {ok} / 짧음 {short} / 실패 {fail}  "
                  f"({el:.0f}초, 남은 예상 {el / i * (len(codes) - i):.0f}초)")
        time.sleep(a.sleep)

    print(f"\n완료: 저장 {ok} / 데이터부족 {short} / 실패 {fail}  ({time.time() - t0:.0f}초)")
    print(f"유니버스 메타: {os.path.join(os.path.relpath(a.out, ROOT), '_universe.csv')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
