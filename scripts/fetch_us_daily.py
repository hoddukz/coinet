#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/fetch_us_daily.py
"""
미국 주식 **일봉**을 받아 기존 캐시와 같은 스키마로 저장한다.

왜 미국인가 (2026-10-25)
  한국은 `fdr` 3,000행 제한으로 **12.2년이 최대**다. 미국은 1980년대까지 간다
  (AAPL 1980-12, JPM 1980-03). 닷컴버블·금융위기·코로나가 전부 들어간다.
  일본·홍콩·독일·영국도 yfinance로 받을 수 있으나 **종목 목록이 지수 구성종목
  (40~100종)뿐**이라 표본이 작고 그 자체가 생존편향이다. 미국만 전체 목록
  (NASDAQ Trader 공개 심볼 디렉터리, 13,299종)을 받을 수 있다.

🔴 **생존편향 경고 — 반드시 읽을 것**
  NASDAQ Trader 목록은 **현재 상장된 종목만** 준다. 상장폐지 종목은
  yfinance·Stooq·pykrx·KRX 어디서도 무료로 받지 못했다(2026-10-25 전수 시도).
  유료(Sharadar $9/월)는 가능하나 **해지 시 30일 내 삭제 의무**가 있어
  "한 달 받고 영구 보관"은 약관 위반이다.

  → 이 데이터로 **절대 수익률을 믿으면 안 된다.**
    망한 종목이 빠져 있어 단순보유가 실제보다 좋아 보인다.
  → 절대 성능 판정은 `data/backtest_cache_survivorship_free/`
    (한국 91종, 그중 81종이 상폐 = 편향 없음)로만 한다.
  → 이 데이터의 쓸모는 **"전략 원리가 시장을 가리지 않는가"**(강건성)와
    **봉인(holdout)** 이다. 둘 다 전략·벤치마크가 같은 편향을 공유하므로 유효하다.

신규 상장은 포함된다 — `--min-bars`를 낮추면 상장 1년 미만도 들어온다.
단 MA200을 쓰는 전략은 워밍업이 안 돼 진입 자체를 못 한다는 점에 주의.

사용:
  venv/bin/python scripts/fetch_us_daily.py --out archive/us/daily
  venv/bin/python scripts/fetch_us_daily.py --out <경로> --limit 500 --min-bars 200
"""

import argparse
import io
import json
import os
import sys
import time
import urllib.request

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLS = ["Open", "High", "Low", "Close", "Volume"]
SYMDIR = "https://www.nasdaqtrader.com/dynamic/symdir/"


def symbol_list():
    """NASDAQ Trader 공개 디렉터리에서 보통주 심볼만 추린다 (ETF·테스트 제외)."""
    def grab(name):
        req = urllib.request.Request(SYMDIR + name, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as f:
            return pd.read_csv(io.StringIO(f.read().decode(errors="ignore")), sep="|")

    nd = grab("nasdaqlisted.txt")
    ot = grab("otherlisted.txt")
    nd = nd[~nd["Symbol"].astype(str).str.startswith("File Creation")]
    ot = ot[~ot["ACT Symbol"].astype(str).str.startswith("File Creation")]
    nd = nd[(nd["ETF"].astype(str) != "Y") & (nd["Test Issue"].astype(str) != "Y")]
    ot = ot[(ot["ETF"].astype(str) != "Y") & (ot["Test Issue"].astype(str) != "Y")]
    raw = [str(x).strip() for x in list(nd["Symbol"]) + list(ot["ACT Symbol"])]
    # 워런트(W)·유닛(U)·우선주 접미사가 붙은 것은 알파벳 5자 이내 규칙으로 대부분 걸러진다
    return sorted({s for s in raw if s.isalpha() and 1 <= len(s) <= 5})


def main():
    ap = argparse.ArgumentParser(description="미국 주식 일봉 수집")
    ap.add_argument("--out", default=os.path.join(ROOT, "archive", "us", "daily"))
    ap.add_argument("--min-bars", type=int, default=200,
                    help="이보다 짧으면 저장하지 않는다 (200=신규 상장도 포함)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=100, help="배치 크기 (개별 호출보다 12배 빠르다)")
    ap.add_argument("--threads", type=int, default=10)
    a = ap.parse_args()

    import yfinance as yf

    os.makedirs(a.out, exist_ok=True)
    syms = symbol_list()
    if a.limit:
        syms = syms[:a.limit]
    todo = [s for s in syms if not os.path.exists(os.path.join(a.out, f"{s}.pkl"))]
    print(f"전체 {len(syms)}종목 / 이미 받음 {len(syms) - len(todo)} / 받을 것 {len(todo)}")
    print(f"출력 {os.path.relpath(a.out, ROOT)}   최소 {a.min_bars}봉")
    print("🔴 생존편향: 현재 상장 종목만이다. 절대 수익률 판정에 쓰지 말 것 (docstring 참조)")

    ok = short = fail = 0
    t0 = time.time()
    for i in range(0, len(todo), a.batch):
        chunk = todo[i:i + a.batch]
        try:
            df = yf.download(chunk, period="max", interval="1d", auto_adjust=False,
                             group_by="ticker", threads=a.threads, progress=False)
        except Exception:
            fail += len(chunk)
            continue
        for s in chunk:
            try:
                d = df[s] if len(chunk) > 1 else df
                d = d[COLS].dropna(how="all")
                if len(d) < a.min_bars:
                    short += 1
                    continue
                d = d.copy()
                d["Change"] = d["Close"].astype(float).pct_change()
                d.index.name = "Date"
                d.to_pickle(os.path.join(a.out, f"{s}.pkl"))
                ok += 1
            except Exception:
                fail += 1
        done = i + len(chunk)
        el = time.time() - t0
        print(f"  {done}/{len(todo)}  저장 {ok} / 짧음 {short} / 실패 {fail}  "
              f"({el:.0f}초, 남은 예상 {el / max(done, 1) * (len(todo) - done):.0f}초)", flush=True)

    print(f"\n완료: 저장 {ok} / 데이터부족 {short} / 실패 {fail}  ({time.time() - t0:.0f}초)")
    with open(os.path.join(a.out, "_symbols.json"), "w") as f:
        json.dump(syms, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
