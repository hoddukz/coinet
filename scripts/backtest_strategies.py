#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_strategies.py
"""
전략 교체형 포트폴리오 백테스트 — 시드를 넣고 실제 계좌처럼 돌린다.

`backtest_long_ma_period.py`가 현 운영 로직 하나만 돌리는 것과 달리,
이쪽은 `strategies_v1.py`의 전략을 갈아끼워 **같은 조건에서 비교**한다.

엔진 규약
  · 동시 보유 1개 (LONG_MAX_POSITIONS=1 — 현 운영과 같다)
  · 체결가 = 당일 종가
  · 포지션 크기는 전략의 `size(equity, ...)`가 정한다 — **자산 비례**다.
    (고정액이면 자본이 커질수록 비중이 줄어 MDD가 자동으로 낮아진다.
     그건 전략의 실력이 아니므로 비례 투입으로 정직하게 잰다)
  · 상폐/데이터 종료 시 마지막 종가로 강제 청산한다
  · 수수료를 반영한다 (기본 왕복 0.1% — 코인 기준. 주식은 --fee 0.0015 권장)

출력
  전략별 요약표 + 거래 원장 + 진입/청산 사유 통계

사용:
  venv/bin/python scripts/backtest_strategies.py --data-dir <경로> --split dev --kind stock
  venv/bin/python scripts/backtest_strategies.py --data-dir <경로> --strategies S1,S2 --ledger
"""

import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from strategies_v1 import ALL, base_indicators  # noqa: E402

# 판정 기준 — MDD는 사용자 지정(2026-10-25), 나머지는 제안값
MDD_PREF, MDD_PASS = 20.0, 30.0
CAGR_MIN = 5.0
MIN_TRADES = 30


def load(data_dir, min_bars, split=None, bucket=None, kind=None):
    allow = set(split[kind][bucket]) if (split and bucket) else None
    out = {}
    for f in sorted(glob.glob(os.path.join(data_dir, "*.pkl"))):
        stem = os.path.basename(f)[:-4].replace("_daily", "")
        if allow is not None and stem not in allow:
            continue
        try:
            df = pd.read_pickle(f)
        except Exception:
            continue
        if len(df) < min_bars or "Close" not in df.columns:
            continue
        out[stem] = df
    return out


def run(data, strat_cls, seed, fee, overrides=None, max_pos=1):
    st = strat_cls()
    p = dict(st.params)
    if overrides:
        p.update(overrides)

    prep = {s: base_indicators(df) for s, df in data.items()}
    prep = {s: d for s, d in prep.items() if len(d)}
    if not prep:
        return None
    dates = sorted(set().union(*[set(d.index) for d in prep.values()]))
    last_bar = {s: (d.index[-1], d["close"].iat[-1]) for s, d in prep.items()}

    cash = seed
    positions = {}            # sym -> pos   (max_pos개까지 동시 보유)
    ledger, equity, in_mkt = [], [], 0

    def close_out(pos, px, reason, frac, dt, held):
        """부분/전량 청산을 장부에 남기고 현금을 회수한다."""
        nonlocal cash
        frac = min(frac, pos["qty_frac"])
        profit = px / pos["entry"] - 1.0
        gross = pos["krw"] * frac * (1 + profit)
        net = gross * (1 - fee / 2)                 # 매도 수수료
        cash += net
        ledger.append(dict(종목=pos["sym"], 진입일=pos["entry_date"].date(), 청산일=dt.date(),
                           보유일=held, 투입원=round(pos["krw"] * frac), 회수원=round(net),
                           손익원=round(net - pos["krw"] * frac), 손익률=profit * 100,
                           진입사유=pos["reason"], 청산사유=reason))
        pos["qty_frac"] -= frac
        if reason.startswith("take_profit_1"):
            pos["tp_stage"] = 1
        elif reason.startswith("take_profit_2"):
            pos["tp_stage"] = 2
        if pos["qty_frac"] <= 1e-9:
            positions.pop(pos["sym"], None)
            return True
        return False

    for dt in dates:
        # ── 1) 청산 (보유 전부 점검)
        for sym in list(positions):
            pos = positions[sym]
            d = prep[sym]
            if dt not in d.index:
                continue
            i = d.index.get_loc(dt)
            px = d["close"].iat[i]
            if not (np.isfinite(px) and px > 0):
                continue
            pos["peak"] = max(pos["peak"], px)
            held = (dt - pos["entry_date"]).days
            for _ in range(4):                   # 한 봉에 다단 청산 허용
                if sym not in positions:
                    break
                sig = st.exit(pos, d, i, px, held, p)
                if sig is None:
                    break
                if close_out(pos, px, sig[0], sig[1], dt, held):
                    break

        # ── 2) 데이터 종료(상폐) 강제 청산
        for sym in list(positions):
            pos = positions[sym]
            ld, lpx = last_bar[sym]
            if dt > ld and np.isfinite(lpx) and lpx > 0:
                close_out(pos, lpx, f"delisted ({lpx / pos['entry'] * 100 - 100:+.2f}%)",
                          pos["qty_frac"], ld, (ld - pos["entry_date"]).days)

        # ── 3) 평가 (진입 전에 계산해 size()에 넘긴다)
        def equity_now():
            v = cash
            for sm, ps in positions.items():
                dd = prep[sm]
                if dt in dd.index:
                    q = dd["close"].iat[dd.index.get_loc(dt)]
                    if np.isfinite(q):
                        v += ps["krw"] * ps["qty_frac"] * (q / ps["entry"])
            return v
        val = equity_now()

        # ── 4) 진입 (빈 슬롯만큼)
        if len(positions) < max_pos:
            for sym in sorted(prep):
                if len(positions) >= max_pos:
                    break
                if sym in positions:
                    continue
                d = prep[sym]
                if dt not in d.index:
                    continue
                i = d.index.get_loc(dt)
                reason = st.entry(d, i, p)
                if reason is None:
                    continue
                px = d["close"].iat[i]
                if not (np.isfinite(px) and px > 0):
                    continue
                # 슬롯 수로 나눠 담는다 — 1개일 때는 기존과 같다
                krw = min(st.size(val, cash, d, i, p) / max_pos, cash)
                if krw < 1000:
                    break
                cash -= krw
                krw_net = krw * (1 - fee / 2)        # 매수 수수료
                positions[sym] = dict(sym=sym, entry=px, krw=krw_net, qty_frac=1.0,
                                      peak=px, tp_stage=0, armed=False,
                                      entry_date=dt, reason=reason)
        val = equity_now()
        if positions:
            in_mkt += 1
        equity.append((dt, val))

    eq = pd.Series(dict(equity)).sort_index()
    final = float(eq.iloc[-1]) if len(eq) else seed
    mdd = float(((eq / eq.cummax()) - 1).min() * 100) if len(eq) else 0.0
    yrs = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9) if len(eq) else 1.0
    cagr = ((final / seed) ** (1 / yrs) - 1) * 100 if final > 0 else -100.0

    curves = []
    for s, df in data.items():
        c = df["Close"].astype(float).dropna()
        if len(c) > 1:
            curves.append(c / c.iloc[0])
    bh_ret = bh_mdd = 0.0
    if curves:
        port = pd.concat(curves, axis=1).sort_index().ffill().mean(axis=1).dropna()
        if len(port):
            bh_ret = (float(port.iloc[-1]) - 1) * 100
            bh_mdd = float(((port / port.cummax()) - 1).min() * 100)

    led = pd.DataFrame(ledger)
    return dict(name=st.name, final=final, ret=(final / seed - 1) * 100, cagr=cagr,
                mdd=mdd, yrs=yrs, bh_ret=bh_ret, bh_mdd=bh_mdd, ledger=led,
                entries=len(led.drop_duplicates(["종목", "진입일"])) if len(led) else 0,
                closes=len(led), in_market=in_mkt / max(len(dates), 1) * 100,
                params=p)


def verdict(r):
    """판정 — MDD가 먼저다. 수익률만 보면 북극성에서 멀어진다."""
    m = abs(r["mdd"])
    if r["entries"] < MIN_TRADES:
        return f"표본부족({r['entries']})"
    if m > MDD_PASS:
        return "❌MDD초과"
    if r["cagr"] < CAGR_MIN:
        return "△수익부족"
    return "✅선호" if m <= MDD_PREF else "✅합격"


def main():
    ap = argparse.ArgumentParser(description="전략 5종 비교 백테스트")
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--kind", choices=["stock", "coin"], default="stock")
    ap.add_argument("--split", choices=["dev", "val", "hold"])
    ap.add_argument("--split-root", default=ROOT)
    ap.add_argument("--i-am-opening-the-holdout", action="store_true")
    ap.add_argument("--strategies", default="all", help="S1,S2,... 또는 all")
    ap.add_argument("--seed", type=float, default=5_000_000)
    ap.add_argument("--fee", type=float, default=0.001, help="왕복 수수료 (코인 0.001 / 주식 0.0015)")
    ap.add_argument("--min-bars", type=int, default=400)
    ap.add_argument("--ledger", action="store_true")
    ap.add_argument("--ledger-max", type=int, default=15)
    ap.add_argument("--max-pos", type=int, default=1,
                    help="동시 보유 종목 수 (현 운영 LONG_MAX_POSITIONS=1)")
    a = ap.parse_args()

    split = None
    if a.split:
        sp = os.path.join(a.split_root, "archive", "splits", "split_v1.json")
        if not os.path.exists(sp):
            print("❌ 분할 파일이 없다 — scripts/make_holdout_split.py 먼저")
            return 1
        split = json.load(open(sp, encoding="utf-8"))
        if a.split == "hold" and not a.i_am_opening_the_holdout:
            print("=" * 72)
            print("🔒 봉인은 그냥 열 수 없다. 후보가 1~2개로 좁혀졌는가?")
            print("   나쁘면 '없다'로 끝낼 각오가 됐는가? 한 번 보면 되돌릴 수 없다.")
            print("   정말 열려면: --i-am-opening-the-holdout")
            print("=" * 72)
            return 1

    data = load(a.data_dir, a.min_bars, split, a.split, a.kind)
    if not data:
        print(f"❌ 데이터 없음: {a.data_dir}")
        return 1

    want = [c for c in ALL] if a.strategies == "all" else \
           [c for c in ALL if c.__name__.split("_")[0] in a.strategies.split(",")]
    if not want:
        print(f"❌ 전략을 못 찾았다: {a.strategies}")
        return 1

    tag = f"  [{'🔒봉인' if a.split == 'hold' else (a.split or '전체').upper()}]"
    print("=" * 104)
    print(f"전략 비교 백테스트{tag}   데이터 {os.path.relpath(a.data_dir, ROOT)}  "
          f"종목 {len(data)}개")
    print(f"시드 {a.seed:,.0f}원 · 동시보유 {a.max_pos}개 · 자산비례 투입 · 수수료 왕복 {a.fee * 100:.2f}% · "
          f"체결=당일종가")
    print(f"판정: MDD ≤{MDD_PASS:.0f}% 합격 / ≤{MDD_PREF:.0f}% 선호 · 연환산 ≥{CAGR_MIN:.0f}% · "
          f"최소 {MIN_TRADES}거래")
    print("=" * 104)

    rows = []
    for cls in want:
        r = run(data, cls, a.seed, a.fee, max_pos=a.max_pos)
        if r:
            rows.append(r)

    print(f"\n{'전략':<18} {'진입':>5} {'최종자본':>14} {'수익률':>10} {'연환산':>8} "
          f"{'MDD':>8} {'체류':>7} {'수익/MDD':>9} {'판정':>12}")
    print("-" * 104)
    for r in rows:
        ratio = r["cagr"] / abs(r["mdd"]) if r["mdd"] else 0
        print(f"{r['name']:<18} {r['entries']:>5} {r['final']:>13,.0f}원 {r['ret']:>+9.1f}% "
              f"{r['cagr']:>+7.1f}% {r['mdd']:>7.1f}% {r['in_market']:>6.1f}% "
              f"{ratio:>9.3f} {verdict(r):>12}")
    if rows:
        b = rows[0]
        bh_ratio = (((1 + b["bh_ret"] / 100) ** (1 / b["yrs"]) - 1) * 100 / abs(b["bh_mdd"])
                    if b["bh_mdd"] else 0)
        print("-" * 104)
        print(f"{'단순보유(벤치마크)':<18} {'—':>5} {'—':>14} {b['bh_ret']:>+9.1f}% "
              f"{((1 + b['bh_ret'] / 100) ** (1 / b['yrs']) - 1) * 100:>+7.1f}% "
              f"{b['bh_mdd']:>7.1f}% {100.0:>6.1f}% {bh_ratio:>9.3f}")

    for r in rows:
        led = r["ledger"]
        print("\n" + "=" * 104)
        print(f"[{r['name']}]  진입 {r['entries']}회 / 청산 {r['closes']}건")
        if not len(led):
            print("  거래 없음")
            continue
        if a.ledger:
            print(f"\n── 거래 원장 (앞 {a.ledger_max}건) ──")
            for _, t in led.head(a.ledger_max).iterrows():
                print(f"  {t['진입일']} → {t['청산일']} ({t['보유일']:>4}일) {t['종목']:<10} "
                      f"{t['투입원']:>11,}원 → {t['회수원']:>11,}원 {t['손익원']:>+10,}원 "
                      f"({t['손익률']:+6.2f}%)")
                print(f"      진입: {t['진입사유']}")
                print(f"      청산: {t['청산사유']}")
        print("\n── 청산 사유별 ──")
        kind = led["청산사유"].str.split(" ").str[0]
        g = led.groupby(kind).agg(건수=("손익원", "size"), 손익합=("손익원", "sum"),
                                  평균률=("손익률", "mean")).sort_values("손익합", ascending=False)
        for k, row in g.iterrows():
            print(f"  {k:<20} {int(row['건수']):>5}건 {row['손익합']:>+14,.0f}원  "
                  f"평균 {row['평균률']:+6.2f}%")
        print(f"  {'─' * 60}")
        print(f"  {'합계':<20} {len(led):>5}건 {led['손익원'].sum():>+14,.0f}원  "
              f"승률 {(led['손익률'] > 0).mean() * 100:.1f}%")

    print("\n" + "=" * 104)
    print("※ '수익/MDD'가 핵심이다 — 연환산을 MDD로 나눈 값. 높을수록 덜 녹으며 번다")
    print("※ 이 결과는 DEV/VAL 용이다. 봉인은 후보가 1~2개로 좁혀진 뒤 단 1회")
    print("=" * 104)
    return 0


if __name__ == "__main__":
    sys.exit(main())
