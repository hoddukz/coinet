#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/measure_tail_condition.py
"""
**꼬리 조건** 측정 — S3를 쓸 수 있는 시장인지 백테스트 없이 판별한다.

왜 이 지표인가 (2026-10-25 봉인 결과에서 역산)
  S3는 "작게 여러 번 잃고 가끔 크게 번다"는 구조다. 그래서 **중앙값은
  마이너스여도 상관없고**, 상위 10%가 충분히 크면 전체가 플러스가 된다.

  봉인 실측 — 원인이 추세 지속성이 아니라 꼬리 크기였다:
    자기상관          주식 +0.0081 / 코인 +0.0069   거의 같다 (코인이 더 낮다)
    손절vs익절 선후    주식 45.3/49.1 / 코인 50.4/49.1  거의 같다
    신호후20일 중앙    주식 −2.08% / 코인 −2.81%     둘 다 마이너스
    신호후20일 상위10%  주식 +21.6% / 코인 +62.1%     ← **3배. 여기가 갈렸다**
    → 봉인 성적        주식 연 −1.65%  /  코인 연 +8.27%

  즉 **상위10% ≥ +40%** 가 S3의 필요조건으로 보인다 (주식 미달 / 코인 충족).

⚠️ 이 기준선은 **표본 2개(주식·코인)에서 역산한 것**이다. 법칙이 아니다.
   미국이 중간값(+30% 같은)으로 나오면 판정이 애매해진다 — 그때는 실제로
   백테스트를 돌려야 한다. 이 지표는 "가망 없는 시장을 빨리 걸러내는" 용도다.

봉인을 쓰지 않는다 — 진입 신호 **이후의 가격 경로**만 보고, 전략 성적은 계산하지 않는다.

출력: archive/holdout_results/tail_<시각>/ (REPORT.md, result.json, DONE)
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
                   f"tail_{datetime.now():%Y%m%d_%H%M}")

TAIL_THRESHOLD = 40.0   # 상위10% 20일 수익률 하한 (봉인 2표본에서 역산)


def measure(data, st, p, horizons=(5, 10, 20, 40), max_sig_per_sym=400):
    from strategies_v1 import base_indicators
    fwd = {h: [] for h in horizons}
    nsig = nsym = 0
    for sym, df in data.items():
        try:
            d = base_indicators(df)
        except Exception:
            continue
        n = len(d)
        if n < 120:
            continue
        nsym += 1
        c = d["close"].to_numpy()
        cnt = 0
        for i in range(60, n - max(horizons) - 1):
            if cnt >= max_sig_per_sym:
                break
            if st.entry(d, i, p) is None:
                continue
            cnt += 1
            nsig += 1
            for h in horizons:
                v = c[i + h] / c[i] - 1.0
                if np.isfinite(v):
                    fwd[h].append(v)
    return fwd, nsig, nsym


def main():
    os.makedirs(OUT, exist_ok=True)
    from backtest_strategies import load
    from strategies_v1 import S3_Momentum

    st = S3_Momentum()
    p = st.params
    lines, results = [], {}

    def emit(s=""):
        print(s, flush=True)
        lines.append(s)

    emit("=" * 90)
    emit(f"꼬리 조건 측정 — S3 적용 가능 시장 판별   {datetime.now():%Y-%m-%d %H:%M}")
    emit(f"기준: 신호후 20일 **상위10% ≥ +{TAIL_THRESHOLD:.0f}%**")
    emit("  (봉인 실측 역산 — 한국주식 +21.6% 실패 / 코인 +62.1% 성공)")
    emit("  ⚠️ 표본 2개에서 역산한 기준선이다. 중간값이면 백테스트가 필요하다")
    emit("=" * 90)

    us = json.load(open(f"{DATA}/archive/splits/us_split_v1.json", encoding="utf-8"))
    kr = json.load(open(f"{DATA}/archive/splits/split_v1.json", encoding="utf-8"))

    targets = []
    # ── 신규: 미국 DEV (이번에 알고 싶은 것)
    d = load(f"{DATA}/archive/us/daily", 400)
    targets.append(("미국 DEV", {k: v for k, v in d.items() if k in set(us["us"]["dev"])}))
    # ── 대조군: 이미 답을 아는 둘 (기준선 재현 확인용)
    targets.append(("한국주식 DEV", load(f"{DATA}/data/backtest_cache_survivorship_free", 400)))
    dc = load(f"{DATA}/archive/ohlcv/daily", 400)
    targets.append(("코인 DEV(메이저)", {k: v for k, v in dc.items() if k in set(kr["coin"]["dev"])}))

    emit("")
    emit(f"{'시장':<18} {'종목':>5} {'신호':>7} {'중앙20일':>9} {'상위10%':>9} "
         f"{'상위25%':>9} {'하위10%':>9} {'판정':>12}")
    emit("-" * 90)
    for name, data in targets:
        if not data:
            emit(f"{name:<18} 데이터 없음"); continue
        fwd, nsig, nsym = measure(data, st, p)
        if not fwd[20]:
            emit(f"{name:<18} {nsym:>5} {0:>7}  신호 없음"); continue
        a = np.array(fwd[20]) * 100
        med, t10, t25, b10 = (np.median(a), np.percentile(a, 90),
                              np.percentile(a, 75), np.percentile(a, 10))
        v = "✅ 조건충족" if t10 >= TAIL_THRESHOLD else (
            "△ 애매" if t10 >= TAIL_THRESHOLD * 0.7 else "❌ 미달")
        emit(f"{name:<18} {nsym:>5} {nsig:>7} {med:>+8.2f}% {t10:>+8.2f}% "
             f"{t25:>+8.2f}% {b10:>+8.2f}% {v:>12}")
        results[name] = dict(symbols=nsym, signals=nsig, median20=med, top10=t10,
                             top25=t25, bottom10=b10, verdict=v,
                             by_horizon={str(h): dict(
                                 median=float(np.median(np.array(fwd[h]) * 100)),
                                 top10=float(np.percentile(np.array(fwd[h]) * 100, 90)))
                                 for h in fwd if fwd[h]})

    emit("")
    emit("── 보유기간별 상위10% (꼬리가 자라는 속도) ──")
    emit(f"  {'시장':<18} {'5일':>9} {'10일':>9} {'20일':>9} {'40일':>9}")
    for name, r in results.items():
        bh = r["by_horizon"]
        emit(f"  {name:<18} " + "  ".join(
            f"{bh[str(h)]['top10']:>+8.2f}%" if str(h) in bh else f"{'—':>9}"
            for h in (5, 10, 20, 40)))

    emit("")
    emit("=" * 90)
    emit("※ 대조군(한국주식·코인)이 봉인 때 값(+21.6% / +62.1%)과 비슷하게 나오면")
    emit("  측정이 신뢰할 만하다. 크게 다르면 이 측정 자체를 의심해야 한다")
    emit("=" * 90)

    with open(f"{OUT}/REPORT.md", "w", encoding="utf-8") as f:
        f.write("```\n" + "\n".join(lines) + "\n```\n")
    with open(f"{OUT}/result.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1, default=str)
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
