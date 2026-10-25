#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/run_holdout_s3.py
"""
🔒 봉인 개봉 — S3 최종 검증. **단 1회 실행용.**

2026-10-25. 결과를 전부 파일로 남긴다(대화가 끊겨도 확인 가능하도록).

【잠근 설정 — 결과를 보고 바꾸지 않는다】
  전략    S3_모멘텀 (거래량 2배↑ + 60일 신고가 3% 이내 + MA50 위)
  사이징  고정 25% / 8슬롯   ← 운영 실측 비중 21~24%와 같은 수준
  수수료  주식 0.20%(거래세 포함) · 코인 0.10%
  시드    500만원

【미리 선언한 3개 컷 — 이것만 본다】
  ① 주식 🔒HOLD 1,351종
  ② 코인 🔒HOLD (400봉 이상)
  ③ 코인 🔒HOLD 중 유동성 상위 (BTC·ETH 일평균 거래대금의 1% 이상)

【판정】MDD ≤30% · 연환산 ≥4% · 수익/MDD > 단순보유
【기대 범위】주식 연 3~5%/MDD 18~25%, 코인 연 3~6%/MDD 28~38%
  크게 벗어나면(마이너스 또는 MDD 45%+) S3를 버린다.

출력: archive/holdout_results/<날짜>/  (SUMMARY.md, result.json, ledger_*.csv, DONE)
"""

import json
import os
import sys
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

DATA = "/Users/hodduk/Documents/git/coinet"
OUT = os.path.join(DATA, "archive", "holdout_results",
                   datetime.now().strftime("%Y%m%d_%H%M"))

SEED, SIZE_PCT, SLOTS = 5_000_000, 0.25, 8
FEE_STOCK, FEE_COIN = 0.002, 0.001


def main():
    os.makedirs(OUT, exist_ok=True)
    from backtest_strategies import run, load
    from strategies_v1 import S3_Momentum
    import pandas as pd

    sp = json.load(open(f"{DATA}/archive/splits/split_v1.json", encoding="utf-8"))
    results, lines = {}, []

    def emit(s=""):
        print(s, flush=True)
        lines.append(s)

    emit("=" * 92)
    emit(f"🔒 봉인 개봉 — S3 최종 검증   {datetime.now():%Y-%m-%d %H:%M}")
    emit(f"설정(잠금): S3 / {SIZE_PCT:.0%} / {SLOTS}슬롯 / 시드 {SEED:,}원 / "
         f"수수료 주식 {FEE_STOCK:.1%}·코인 {FEE_COIN:.1%}")
    emit("판정: MDD ≤30% · 연환산 ≥4% · 수익/MDD > 단순보유")
    emit("=" * 92)

    # ③용 유동성 명단은 **미리** 만든다 (결과를 보고 고르지 않기 위해)
    liq = []
    base = []
    for s in ("BTC", "ETH"):
        d = pd.read_pickle(f"{DATA}/archive/ohlcv/daily/{s}_daily.pkl").tail(730)
        base.append(float((d["Close"] * d["Volume"]).median()))
    thr = min(base) / 100
    for s in sp["coin"]["hold"]:
        f = f"{DATA}/archive/ohlcv/daily/{s}_daily.pkl"
        if not os.path.exists(f):
            continue
        d = pd.read_pickle(f)
        if len(d) < 400:
            continue
        r = d.tail(730)
        if float((r["Close"] * r["Volume"]).median()) >= thr:
            liq.append(s)

    cuts = [
        ("① 주식 HOLD", f"{DATA}/archive/stock/daily", "stock", "hold", FEE_STOCK, None),
        ("② 코인 HOLD 전체", f"{DATA}/archive/ohlcv/daily", "coin", "hold", FEE_COIN, None),
        ("③ 코인 HOLD 유동성상위", f"{DATA}/archive/ohlcv/daily", "coin", "hold", FEE_COIN, set(liq)),
    ]

    for name, path, kind, bucket, fee, only in cuts:
        emit("")
        emit("─" * 92)
        emit(f"{name}")
        try:
            data = load(path, 400, sp, bucket, kind)
            if only is not None:
                data = {k: v for k, v in data.items() if k in only}
            if not data:
                emit("  데이터 없음"); continue
            r = run(data, S3_Momentum, SEED, fee,
                    overrides={"size_pct": SIZE_PCT}, max_pos=SLOTS)
            led = r["ledger"]
            ratio = r["cagr"] / abs(r["mdd"]) if r["mdd"] else 0
            bhc = ((1 + r["bh_ret"] / 100) ** (1 / r["yrs"]) - 1) * 100
            bhr = bhc / abs(r["bh_mdd"]) if r["bh_mdd"] else 0
            m = abs(r["mdd"])
            verdict = ("❌MDD초과" if m > 30 else
                       ("△수익부족" if r["cagr"] < 4 else
                        ("✅선호" if m <= 20 else "✅합격")))
            if ratio <= bhr:
                verdict += " / 단순보유 열위"

            emit(f"  종목 {len(data)}  진입 {r['entries']}  청산 {r['closes']}  기간 {r['yrs']:.1f}년")
            emit(f"  최종자본 {r['final']:,.0f}원   수익률 {r['ret']:+.1f}%   "
                 f"연환산 {r['cagr']:+.2f}%   MDD {r['mdd']:.1f}%")
            emit(f"  수익/MDD {ratio:.3f}   체류 {r['in_market']:.1f}%")
            emit(f"  단순보유 {r['bh_ret']:+.1f}% (연 {bhc:+.2f}%) MDD {r['bh_mdd']:.1f}% "
                 f"수익/MDD {bhr:.3f}")
            emit(f"  ▶ 판정: {verdict}")

            if len(led):
                k = led["청산사유"].str.split(" ").str[0]
                g = led.groupby(k).agg(건수=("손익원", "size"), 손익합=("손익원", "sum"),
                                       평균률=("손익률", "mean")).sort_values("손익합", ascending=False)
                emit("  ── 청산 사유별 ──")
                for kk, row in g.iterrows():
                    emit(f"    {kk:<18} {int(row['건수']):>5}건 {row['손익합']:>+13,.0f}원  "
                         f"평균 {row['평균률']:+6.2f}%")
                emit(f"    {'승률':<18} {(led['손익률'] > 0).mean() * 100:.1f}%")
                tag = name.split()[0]
                led.to_csv(f"{OUT}/ledger_{tag}.csv", index=False, encoding="utf-8-sig")
                r["equity"].to_csv(f"{OUT}/equity_{tag}.csv", encoding="utf-8-sig")

            results[name] = {k2: v for k2, v in r.items()
                             if k2 not in ("ledger", "equity")}
            results[name].update(ratio=ratio, bh_cagr=bhc, bh_ratio=bhr,
                                 verdict=verdict, symbols=len(data))
        except Exception:
            emit("  🔴 실행 실패:")
            for ln in traceback.format_exc().split("\n"):
                emit("    " + ln)

    emit("")
    emit("=" * 92)
    emit("※ 이 결과를 보고 설정을 바꾸지 않는다. 나쁘면 S3를 버린다.")
    emit("=" * 92)

    with open(f"{OUT}/SUMMARY.md", "w", encoding="utf-8") as f:
        f.write("```\n" + "\n".join(lines) + "\n```\n")
    with open(f"{OUT}/result.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1, default=str)
    with open(f"{OUT}/DONE", "w") as f:
        f.write(datetime.now().isoformat())
    print(f"\n✅ 저장 완료: {OUT}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        os.makedirs(OUT, exist_ok=True)
        with open(f"{OUT}/FAILED", "w") as f:
            f.write(traceback.format_exc())
        raise
