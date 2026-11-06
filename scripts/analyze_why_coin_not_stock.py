#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/analyze_why_coin_not_stock.py
"""
🔒봉인 결과 해부 — S3는 왜 코인에서 되고 한국 주식에서 안 되는가.

2026-10-25 봉인 결과:
  주식 1,351종  연 -1.65%  MDD -37.0%   ❌
  코인    63종  연 +8.27%  MDD -29.5%   ✅

승률은 비슷한데(주식 39.1% / 코인 33.8%) 결과가 반대다.
→ **차이는 승률이 아니라 "이기는 거래의 크기"** 로 보인다. 그것을 확인한다.

보는 것 (전부 진입 신호 **이후**의 가격 경로 — 전략 성적이 아니라 시장 성질)
  ① 신호 후 N일 수익률 분포       모멘텀이 지속되는가
  ② 상방/하방 꼬리 비교            이기는 거래가 얼마나 크게 가는가
  ③ 손절 도달 vs 익절 도달 선후    어느 쪽이 먼저 오는가
  ④ 추세 지속성 (자기상관)         시장 자체가 추세적인가 평균회귀인가

출력: archive/holdout_results/analysis_<시각>/ (REPORT.md, DONE)
"""

import json
import os
import sys
import traceback
from datetime import datetime

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
DATA = "/Users/hodduk/Documents/git/coinet"
OUT = os.path.join(DATA, "archive", "holdout_results",
                   f"analysis_{datetime.now():%Y%m%d_%H%M}")


def main():
    os.makedirs(OUT, exist_ok=True)
    from backtest_strategies import load
    from strategies_v1 import base_indicators, S3_Momentum

    sp = json.load(open(f"{DATA}/archive/splits/split_v1.json", encoding="utf-8"))
    st = S3_Momentum()
    p = st.params
    lines = []

    def emit(s=""):
        print(s, flush=True)
        lines.append(s)

    emit("=" * 88)
    emit(f"S3는 왜 코인에서 되고 주식에서 안 되는가   {datetime.now():%Y-%m-%d %H:%M}")
    emit("※ 전략 성적이 아니라 **시장 자체의 성질**을 본다 (신호 이후 가격 경로)")
    emit("=" * 88)

    sets = [("한국주식", f"{DATA}/archive/stock/daily", "stock", "hold"),
            ("코인",     f"{DATA}/archive/ohlcv/daily", "coin",  "hold")]
    store = {}

    for name, path, kind, bucket in sets:
        data = load(path, 400, sp, bucket, kind)
        fwd = {h: [] for h in (5, 10, 20, 40)}
        hit = {"손절먼저": 0, "익절먼저": 0, "둘다아님": 0}
        ac = []
        for sym, df in data.items():
            d = base_indicators(df)
            n = len(d)
            # 진입 신호 위치
            sigs = [i for i in range(60, n - 41) if st.entry(d, i, p)]
            c = d["close"].to_numpy()
            for i in sigs:
                for h in fwd:
                    fwd[h].append(c[i + h] / c[i] - 1.0)
                # 손절(-7%) vs 트레일 발동(+5%) 중 무엇이 먼저 오나
                peak = c[i]
                res = "둘다아님"
                for j in range(i + 1, min(i + 41, n)):
                    peak = max(peak, c[j])
                    if c[j] / c[i] - 1 <= -p["sl"]:
                        res = "손절먼저"; break
                    if peak / c[i] - 1 >= p["arm"]:
                        res = "익절먼저"; break
                hit[res] += 1
            # 추세 지속성: 일간 수익률 자기상관(lag1)
            r = pd.Series(c).pct_change().dropna()
            if len(r) > 100:
                ac.append(r.autocorr(1))
        store[name] = (fwd, hit, ac, len(data), sum(len(v) for v in fwd.values()) // 4)

    emit("")
    emit("① 진입 신호 **이후** 수익률 분포  (전략 개입 없이 그냥 들고 있었다면)")
    emit(f"  {'시장':<8} {'신호수':>7} {'5일':>9} {'10일':>9} {'20일':>9} {'40일':>9}")
    for name, (fwd, _, _, nsym, nsig) in store.items():
        row = "  ".join(f"{np.median(fwd[h]) * 100:+7.2f}%" for h in (5, 10, 20, 40))
        emit(f"  {name:<8} {nsig:>7} {row}   (중앙값)")
    for name, (fwd, _, _, _, _) in store.items():
        row = "  ".join(f"{np.mean(fwd[h]) * 100:+7.2f}%" for h in (5, 10, 20, 40))
        emit(f"  {name:<8} {'':>7} {row}   (평균)")

    emit("")
    emit("② 상방·하방 꼬리  — 이기는 거래가 얼마나 크게 가는가 (20일 기준)")
    emit(f"  {'시장':<8} {'하위10%':>9} {'하위25%':>9} {'상위75%':>9} {'상위90%':>9} {'상위99%':>9}")
    for name, (fwd, _, _, _, _) in store.items():
        a = np.array(fwd[20])
        q = [np.percentile(a, x) * 100 for x in (10, 25, 75, 90, 99)]
        emit(f"  {name:<8} " + "  ".join(f"{v:+8.2f}%" for v in q))

    emit("")
    emit("③ 손절(-7%)과 익절무장(+5%) 중 무엇이 먼저 오나 (40일 내)")
    emit(f"  {'시장':<8} {'손절먼저':>9} {'익절먼저':>9} {'둘다아님':>9}")
    for name, (_, hit, _, _, _) in store.items():
        t = sum(hit.values()) or 1
        emit(f"  {name:<8} {hit['손절먼저'] / t * 100:>8.1f}% "
             f"{hit['익절먼저'] / t * 100:>8.1f}% {hit['둘다아님'] / t * 100:>8.1f}%")

    emit("")
    emit("④ 시장 자체의 성질 — 일간 수익률 자기상관 (양수=추세, 음수=평균회귀)")
    for name, (_, _, ac, nsym, _) in store.items():
        a = np.array([x for x in ac if np.isfinite(x)])
        emit(f"  {name:<8} 종목 {nsym:>5}  자기상관 중앙 {np.median(a):+.4f}  "
             f"양수 비율 {(a > 0).mean() * 100:.1f}%")

    emit("")
    emit("=" * 88)
    with open(f"{OUT}/REPORT.md", "w", encoding="utf-8") as f:
        f.write("```\n" + "\n".join(lines) + "\n```\n")
    with open(f"{OUT}/DONE", "w") as f:
        f.write(datetime.now().isoformat())
    print(f"\n✅ 저장: {OUT}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        os.makedirs(OUT, exist_ok=True)
        with open(f"{OUT}/FAILED", "w") as f:
            f.write(traceback.format_exc())
        raise
