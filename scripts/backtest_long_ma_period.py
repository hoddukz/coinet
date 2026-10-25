#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_long_ma_period.py
"""
LONG 트랙의 **추세 MA 기간**만 바꿔 비교한다 — 시드를 넣고 실제 계좌처럼 돌린다.

왜 이 스크립트인가 (2026-10-11)
  로그는 "200MA"를 찍었지만 실제는 `LONG_MA_PERIOD` 기본값 **50일**이었다.
  어느 쪽이 맞는지 정하려면 숫자가 필요하다.

  병렬 실거래(A/B)로는 답이 안 난다 — LONG은 월 0.9건이고 판정에 수년이 걸린다.
  반면 LONG 진입 조건은 **완전 결정론적**이다 (`LONG_REQUIRE_AI_BUY=false` —
  AI는 참고이고 게이트가 아니다). 그래서 과거 데이터로 100% 재현된다.

재현하는 조건 (2026-10-11 `.env` + 코드 기본값 실측)
  진입 — 아래를 모두 충족한 일봉 종가
      RSI(14) <= 45                       LONG_BUY_RSI_THRESHOLD
      |close - BB하단| / BB하단 <= 2%      BB(20, 2σ)
      close > MA(기간)                     ← **비교 대상**
      24h 변화율 > -8%                     LONG_CRASH_GUARD_24H_PCT
      마지막 진입 후 1일 경과              LONG_BUY_COOLDOWN_HOURS=24
      **동시 보유 1개**                    LONG_MAX_POSITIONS=1
  청산 — 우선순위대로 (long_track.should_exit 순서)
      SL          수익 <= -5%                      LONG_SL_PCT
      TP1         수익 >= +10% → 30% 매도           LONG_TP1_PCT / RATIO
      TP2         수익 >= +20% → 30% 매도           LONG_TP2_PCT / RATIO
      TP3         tp_stage>=1 이고 고점수익>=10%면 무장 →
                  고점 대비 -5% 이탈 시 잔량 전량   LONG_TP3_ARM_PCT / TRAIL_OFF
      MaxHold     60일                              LONG_MAX_HOLD_MINUTES=86400

⚠️ **단순화한 것 — 결과를 읽을 때 반드시 감안할 것**
  1. 수수료·슬리피지 미반영. 두 설정에 동일하게 작용하므로 **상대 비교는 유효**하나
     절대 수익률은 낙관적이다. (코인 왕복 0.1%, 주식 약 0.015~0.3%)
  2. 체결가는 **당일 종가**다. 실제는 다음 틱/호가에 체결된다.
  3. AI 청산(`ai_signal`)은 재현 불가라 제외했다. 실거래에서 2건 발생했다.
  4. 백테스트는 일봉 종가만 보므로 **실거래보다 보수적**이다 (실거래는 장중 판정).

사용:
  venv/bin/python scripts/backtest_long_ma_period.py --data-dir <경로>
  venv/bin/python scripts/backtest_long_ma_period.py --data-dir <경로> --ma 200 --ledger
  venv/bin/python scripts/backtest_long_ma_period.py --data-dir <경로> --order-krw 10000
"""

import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(ROOT, "data", "backtest_cache_survivorship_free")

# ── 운영 설정 실측값 (2026-10-11 .env + 코드 기본값)
RSI_MAX = 45.0
BB_PERIOD, BB_SIGMA, BB_NEAR_PCT = 20, 2.0, 0.02
CRASH_GUARD_24H = -0.08
COOLDOWN_DAYS = 1
SL_PCT = 0.05
TP1_PCT, TP1_RATIO = 0.10, 0.3
TP2_PCT, TP2_RATIO = 0.20, 0.3
TP3_ARM_PCT, TP3_TRAIL_OFF = 0.10, 0.05
MAX_HOLD_DAYS = 60

# ── DCA(분할매수) — long_track.py:181-187 + evaluate_dca() 실측값
#    ⚠️ 코드는 `LONG_DCA_ENABLED`를 읽는데 .env에는 `DCA_ENABLED`가 있다 (접두사 불일치).
#       그래서 **운영에서는 꺼져 있다**. 설계 의도는 3분할이다. (2026-10-11 확인)
DCA_TRANCHES = 3
DCA_RATIOS = (0.4, 0.3, 0.3)        # LONG_DCA_RATIO_1/2/3
DCA_DROPS = {2: 0.02, 3: 0.04}      # LONG_DCA_DROP_PCT_2/3 — **최초 진입가** 기준
DCA_STOP_AVG_DD = 0.15              # 중단②: 평균단가 대비 -15% 초과
DCA_STOP_RSI = 30.0                 # 중단①: RSI<=30 2캔들 연속
DCA_STOP_DAYS, DCA_STOP_MINPROF = 7, 0.03   # 중단③: 7일 내 고점수익 +3% 미달
# 중단④(AI SELL conf>=70)은 재현 불가라 제외한다


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """long_track이 쓰는 것과 같은 Wilder RSI."""
    delta = close.diff()
    ag = delta.clip(lower=0.0).ewm(alpha=1 / period, adjust=False).mean()
    al = (-delta).clip(lower=0.0).ewm(alpha=1 / period, adjust=False).mean()
    rs = ag / al.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50.0)


def prepare(df: pd.DataFrame, ma_period: int) -> pd.DataFrame:
    c = df["Close"].astype(float)
    mid = c.rolling(BB_PERIOD).mean()
    sd = c.rolling(BB_PERIOD).std(ddof=0)   # 코드와 동일하게 모집단 표준편차
    out = pd.DataFrame(index=df.index)
    out["close"] = c
    out["rsi"] = rsi(c)
    out["bb_lower"] = mid - BB_SIGMA * sd
    out["ma"] = c.rolling(ma_period).mean()
    out["chg24"] = c.pct_change()
    return out


def entry_signal(d: pd.DataFrame, i: int):
    """진입 조건을 모두 통과하면 사유 문자열을, 아니면 None."""
    px, r, bl, m, ch = (d["close"].iat[i], d["rsi"].iat[i], d["bb_lower"].iat[i],
                        d["ma"].iat[i], d["chg24"].iat[i])
    if not (np.isfinite(px) and px > 0 and np.isfinite(r)
            and np.isfinite(bl) and np.isfinite(m)):
        return None
    if r > RSI_MAX or bl <= 0:
        return None
    bb_dist = abs(px - bl) / bl
    if bb_dist > BB_NEAR_PCT or px <= m:
        return None
    if np.isfinite(ch) and ch <= CRASH_GUARD_24H:
        return None
    return (f"confluence RSI={r:.1f}≤{RSI_MAX:.0f} "
            f"BB하단{bb_dist * 100:+.1f}% MA위{(px / m - 1) * 100:+.1f}%")


def exit_signal(pos: dict, px: float, held: int, sl_pct: float = SL_PCT):
    """청산 판정. (사유, 매도비중) 또는 None. long_track.should_exit 순서."""
    profit = px / pos["entry"] - 1.0
    peak_profit = pos["peak"] / pos["entry"] - 1.0

    if sl_pct > 0 and profit <= -sl_pct:
        return f"stop_loss ({profit * 100:.2f}% ≤ -{sl_pct * 100:.0f}%)", pos["qty_frac"]
    if pos["tp_stage"] < 1 and profit >= TP1_PCT:
        return f"take_profit_1 ({profit * 100:+.2f}% ≥ +{TP1_PCT * 100:.0f}%)", TP1_RATIO
    if pos["tp_stage"] == 1 and profit >= TP2_PCT:
        return f"take_profit_2 ({profit * 100:+.2f}% ≥ +{TP2_PCT * 100:.0f}%)", TP2_RATIO
    if pos["tp_stage"] >= 1:
        if not pos["armed"] and peak_profit >= TP3_ARM_PCT:
            pos["armed"] = True
        if pos["armed"] and pos["peak"] > 0:
            drop = (pos["peak"] - px) / pos["peak"]
            if drop >= TP3_TRAIL_OFF:
                return (f"take_profit_3 (고점-{drop * 100:.2f}% ≥ "
                        f"-{TP3_TRAIL_OFF * 100:.0f}%)", pos["qty_frac"])
    if held >= MAX_HOLD_DAYS:
        return f"max_hold_timeout ({held}일 ≥ {MAX_HOLD_DAYS}일)", pos["qty_frac"]
    return None


def dca_signal(pos: dict, d: pd.DataFrame, i: int, px: float, held: int):
    """다음 트랜치를 사야 하면 (트랜치번호, 사유)를, 아니면 None.

    long_track.evaluate_dca()를 그대로 옮긴다. 핵심 두 가지:
      · 트랜치 발동은 **최초 진입가** 기준 하락률로 본다 (평단이 아니다)
      · 손익 판정은 **평단** 기준이다 (중단 조건②)
    """
    nxt = pos["tranche"] + 1
    if nxt > DCA_TRANCHES or nxt not in DCA_DROPS:
        return None

    # 중단② 평균단가 대비 -15% 초과
    if px / pos["entry"] - 1.0 < -DCA_STOP_AVG_DD:
        return None
    # 중단① RSI<=30 2캔들 연속
    if i >= 1:
        r0, r1 = d["rsi"].iat[i], d["rsi"].iat[i - 1]
        if np.isfinite(r0) and np.isfinite(r1) and r0 <= DCA_STOP_RSI and r1 <= DCA_STOP_RSI:
            return None
    # 중단③ 7일 경과 + 고점수익 +3% 미달
    if held >= DCA_STOP_DAYS and (pos["peak"] / pos["first_entry"] - 1.0) < DCA_STOP_MINPROF:
        return None

    drop = px / pos["first_entry"] - 1.0      # 최초 진입가 기준
    if drop <= -DCA_DROPS[nxt]:
        return nxt, f"DCA tranche {nxt} (drop={drop * 100:+.2f}%)"
    return None


def run_portfolio(data: dict, ma_period: int, seed: float, order_krw: float,
                  sl_pct: float = SL_PCT, dca: bool = False):
    """시드를 넣고 실제 계좌처럼 돌린다. 동시 보유 1개(LONG_MAX_POSITIONS=1).

    order_krw <= 0 이면 **가용 현금 전액**을 투입한다 (전략 자체의 수익률).
    order_krw > 0 이면 그 금액만 투입한다 (실제 LONG_ORDER_KRW 반영).
    """
    prep = {s: prepare(df, ma_period) for s, df in data.items()}
    dates = sorted(set().union(*[set(d.index) for d in prep.values()]))
    # 🔴 상폐 대응 — 종목별 마지막 날짜와 그 종가를 미리 잡아둔다.
    #    이게 없으면 상폐 종목을 보유한 채 데이터가 끝나 **포지션이 영원히 갇히고**
    #    평가액이 0이 된다 (2026-10-11 실측: 주식 MA100/200이 -100%로 나왔다).
    #    현실에서는 정리매매로 마지막 가격 근처에 청산된다.
    last_bar = {s: (d.index[-1], d["close"].iat[-1]) for s, d in prep.items() if len(d)}

    cash = seed
    in_market = [0]       # 포지션을 들고 있던 날 수 — 단순보유 대비 구조적 열위의 크기
    pos = None            # {sym, entry, krw, qty_frac, peak, tp_stage, armed, entry_date, entry_i}
    ledger, equity = [], []
    last_exit_date = None

    for dt in dates:
        # ── 1) 보유 중이면 청산 판정
        if pos is not None and dt in prep[pos["sym"]].index:
            d = prep[pos["sym"]]
            i = d.index.get_loc(dt)
            px = d["close"].iat[i]
            if np.isfinite(px) and px > 0:
                pos["peak"] = max(pos["peak"], px)
                held = (dt - pos["entry_date"]).days
                while True:
                    sig = exit_signal(pos, px, held, sl_pct)
                    if sig is None:
                        break
                    reason, sell_frac = sig
                    sell_frac = min(sell_frac, pos["qty_frac"])
                    profit = px / pos["entry"] - 1.0
                    realized = pos["krw"] * sell_frac * (1 + profit)
                    cash += realized
                    ledger.append(dict(
                        종목=pos["sym"], 진입일=pos["entry_date"].date(),
                        청산일=dt.date(), 보유일=held,
                        투입원=round(pos["krw"] * sell_frac),
                        회수원=round(realized), 손익원=round(realized - pos["krw"] * sell_frac),
                        손익률=profit * 100, 진입사유=pos["reason"], 청산사유=reason,
                    ))
                    pos["qty_frac"] -= sell_frac
                    if reason.startswith("take_profit_1"):
                        pos["tp_stage"] = 1
                    elif reason.startswith("take_profit_2"):
                        pos["tp_stage"] = 2
                    if pos["qty_frac"] <= 1e-9:
                        last_exit_date = dt
                        pos = None
                        break

        # ── 1-a) DCA 추가 매수 — 청산 판정을 통과한 뒤에만 본다
        #     (손절이 우선이다. 손절 가격에서 물타면 안 된다)
        if dca and pos is not None and dt in prep[pos["sym"]].index:
            d = prep[pos["sym"]]
            i = d.index.get_loc(dt)
            px = d["close"].iat[i]
            if np.isfinite(px) and px > 0:
                sig = dca_signal(pos, d, i, px, (dt - pos["entry_date"]).days)
                if sig:
                    nxt, why = sig
                    add = min(pos["budget"] * DCA_RATIOS[nxt - 1], cash)
                    if add >= 1000:
                        cash -= add
                        # 평단 재계산: 기존 수량 + 신규 수량
                        old_qty = pos["krw"] * pos["qty_frac"] / pos["entry"]
                        new_qty = add / px
                        pos["krw"] = pos["krw"] * pos["qty_frac"] + add
                        pos["qty_frac"] = 1.0
                        pos["entry"] = pos["krw"] / (old_qty + new_qty)   # 새 평단
                        pos["tranche"] = nxt
                        pos["reason"] = pos["reason"] + f" + {why}"
                        pos["peak"] = max(pos["peak"], px)

        # ── 1-b) 보유 종목의 데이터가 끝났으면 마지막 종가로 강제 청산 (상폐)
        if pos is not None:
            ld, lpx = last_bar.get(pos["sym"], (None, None))
            if ld is not None and dt > ld and np.isfinite(lpx) and lpx > 0:
                profit = lpx / pos["entry"] - 1.0
                realized = pos["krw"] * pos["qty_frac"] * (1 + profit)
                cash += realized
                ledger.append(dict(
                    종목=pos["sym"], 진입일=pos["entry_date"].date(), 청산일=ld.date(),
                    보유일=(ld - pos["entry_date"]).days,
                    투입원=round(pos["krw"] * pos["qty_frac"]), 회수원=round(realized),
                    손익원=round(realized - pos["krw"] * pos["qty_frac"]),
                    손익률=profit * 100, 진입사유=pos["reason"],
                    청산사유=f"delisted ({profit * 100:+.2f}%, 데이터 종료)",
                ))
                last_exit_date = ld
                pos = None

        # ── 2) 미보유면 진입 판정 (종목 순서대로 첫 신호를 잡는다)
        if pos is None:
            if last_exit_date is None or (dt - last_exit_date).days >= COOLDOWN_DAYS:
                for sym in sorted(prep):
                    d = prep[sym]
                    if dt not in d.index:
                        continue
                    i = d.index.get_loc(dt)
                    reason = entry_signal(d, i)
                    if reason is None:
                        continue
                    px = d["close"].iat[i]
                    budget = cash if order_krw <= 0 else min(order_krw, cash)
                    # DCA면 1차 트랜치(40%)만 넣고 나머지는 현금으로 남긴다
                    krw = budget * DCA_RATIOS[0] if dca else budget
                    if krw < 1000:
                        break
                    cash -= krw
                    pos = dict(sym=sym, entry=px, first_entry=px, krw=krw, qty_frac=1.0,
                               peak=px, tp_stage=0, armed=False, entry_date=dt,
                               reason=reason, tranche=1, budget=budget)
                    break

        # ── 3) 자산 평가 (현금 + 포지션 시가)
        if pos is not None:
            in_market[0] += 1
        val = cash
        if pos is not None and pos["sym"] in prep and dt in prep[pos["sym"]].index:
            px = prep[pos["sym"]]["close"].iat[prep[pos["sym"]].index.get_loc(dt)]
            if np.isfinite(px):
                val += pos["krw"] * pos["qty_frac"] * (px / pos["entry"])
        equity.append((dt, val))

    eq = pd.Series(dict(equity)).sort_index()
    final = float(eq.iloc[-1]) if len(eq) else seed
    mdd = float(((eq / eq.cummax()) - 1).min() * 100) if len(eq) else 0.0
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9) if len(eq) else 1.0
    cagr = ((final / seed) ** (1 / years) - 1) * 100 if seed > 0 and final > 0 else 0.0

    # 벤치마크: 전 종목 동일비중 단순보유 — **MDD도 함께 잰다**
    # (MDD를 비교하지 않으면 "수익률만" 보게 된다. 북극성은 낙폭이 기준이다)
    bh, curves = [], []
    for s, df in data.items():
        c = df["Close"].astype(float).dropna()
        if len(c) > 1:
            bh.append(c.iloc[-1] / c.iloc[0])
            curves.append(c / c.iloc[0])
    bh_ret = (float(np.mean(bh)) - 1) * 100 if bh else 0.0
    bh_mdd = 0.0
    if curves:
        port = pd.concat(curves, axis=1).sort_index().ffill().mean(axis=1).dropna()
        if len(port):
            bh_mdd = float(((port / port.cummax()) - 1).min() * 100)

    led = pd.DataFrame(ledger)
    entries = led["진입일"].nunique() if len(led) else 0
    return dict(ma=ma_period, final=final, ret=(final / seed - 1) * 100, cagr=cagr,
                mdd=mdd, entries=entries, closes=len(led), years=years,
                bh_ret=bh_ret, bh_mdd=bh_mdd, ledger=led, equity=eq, sl=sl_pct, dca=dca,
                in_market=in_market[0] / max(len(dates), 1) * 100)


def load(data_dir: str, min_bars: int, split=None, bucket=None, kind=None) -> dict:
    """pkl을 읽는다. split/bucket이 주어지면 그 명단만 읽는다.

    🔒 봉인(hold)은 `--i-am-opening-the-holdout` 없이는 열리지 않는다.
       실수로 여는 것을 막는 장치다 — 한 번 보면 되돌릴 수 없다.
    """
    allow = None
    if split and bucket:
        names = set(split[kind][bucket])
        allow = names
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
        out[os.path.basename(f).replace(".pkl", "")] = df
    return out


def load_split(root: str):
    p = os.path.join(root, "archive", "splits", "split_v1.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="LONG 추세 MA 기간 비교 (시드 투입 시뮬레이션)")
    ap.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    ap.add_argument("--ma", default="50,200", help="쉼표구분 MA 기간")
    ap.add_argument("--min-bars", type=int, default=400)
    ap.add_argument("--seed", type=float, default=5_000_000, help="시드 (기본 500만원)")
    ap.add_argument("--order-krw", type=float, default=0,
                    help="주문당 금액. 0이면 가용 현금 전액 (기본 0)")
    ap.add_argument("--sl", default=str(SL_PCT),
                    help="손절 비율. 쉼표구분 다중 가능. 0이면 OFF (기본 0.05)")
    ap.add_argument("--dca", default="off",
                    help="분할매수. off | on | both (3분할 40/30/30, -2%/-4%)")
    ap.add_argument("--ledger", action="store_true", help="거래 원장 전체 출력")
    ap.add_argument("--ledger-max", type=int, default=40)
    ap.add_argument("--split", choices=["dev", "val", "hold"],
                    help="분할 버킷으로 종목을 거른다 (archive/splits/split_v1.json)")
    ap.add_argument("--kind", choices=["stock", "coin"], default="stock")
    ap.add_argument("--split-root", default=os.path.dirname(ROOT) if False else ROOT)
    ap.add_argument("--i-am-opening-the-holdout", action="store_true",
                    help="🔒 봉인을 연다. 후보가 1~2개로 좁혀진 뒤 단 1회만.")
    a = ap.parse_args()

    split = None
    if a.split:
        split = load_split(a.split_root)
        if split is None:
            print(f"❌ 분할 파일이 없다 — scripts/make_holdout_split.py 를 먼저 돌릴 것")
            return 1
        if a.split == "hold" and not getattr(a, "i_am_opening_the_holdout"):
            print("=" * 72)
            print("🔒 봉인(hold)은 그냥 열 수 없다.")
            print("   · 후보 전략이 1~2개로 좁혀졌는가?")
            print("   · 결과가 나쁘면 '없다'로 끝낼 각오가 됐는가?")
            print("   · 한 번 보면 되돌릴 수 없다 — 보고 나서 고치면 봉인이 소멸한다")
            print("   정말 열려면: --i-am-opening-the-holdout")
            print("=" * 72)
            return 1

    data = load(a.data_dir, a.min_bars, split, a.split, a.kind)
    if not data:
        print(f"❌ 데이터 없음: {a.data_dir}")
        return 1

    order_desc = ("가용 현금 전액" if a.order_krw <= 0
                  else f"{a.order_krw:,.0f}원 고정 (시드의 {a.order_krw / a.seed * 100:.2f}%)")
    print("=" * 96)
    print("LONG 추세 MA 기간 비교 — 진입/청산 조건은 2026-10-11 운영 설정과 동일")
    bucket_tag = ""
    if a.split:
        bucket_tag = f"  [{'🔒봉인' if a.split == 'hold' else a.split.upper()}]"
    print(f"데이터: {os.path.relpath(a.data_dir, ROOT)}  종목 {len(data)}개 "
          f"(최소 {a.min_bars}봉){bucket_tag}")
    print(f"시드: {a.seed:,.0f}원   주문: {order_desc}   동시 보유: 1개 (LONG_MAX_POSITIONS=1)")
    print("⚠️ 수수료·슬리피지 미반영 · 체결가=당일 종가 · AI청산 제외")
    print("=" * 96)

    dca_modes = [False, True] if a.dca == "both" else [a.dca == "on"]
    rows = [run_portfolio(data, int(p), a.seed, a.order_krw, float(sl), dc)
            for p in a.ma.split(",") for sl in a.sl.split(",") for dc in dca_modes]

    print(f"\n{'MA':>5} {'손절':>6} {'DCA':>4} {'진입':>5} {'최종자본':>14} {'수익률':>10} "
          f"{'연환산':>8} {'MDD':>8} {'체류':>7} {'단순보유':>11} {'보유MDD':>9} {'MDD판정':>8}")
    print("-" * 104)
    for r in rows:
        sl = "OFF" if r["sl"] <= 0 else f"{r['sl'] * 100:.0f}%"
        # 🔴 판정은 수익률이 아니라 **MDD 상한**이 먼저다 (사용자 지정: 30% 합격 / 20% 선호)
        m = abs(r["mdd"])
        verdict = "✅선호" if m <= 20 else ("✅합격" if m <= 30 else "❌초과")
        print(f"{r['ma']:>5} {sl:>6} {'ON' if r['dca'] else 'off':>4} {r['entries']:>5} {r['final']:>13,.0f}원 "
              f"{r['ret']:>+9.1f}% {r['cagr']:>+7.1f}% {r['mdd']:>7.1f}% "
              f"{r['in_market']:>6.1f}% {r['bh_ret']:>+10.1f}% {r['bh_mdd']:>8.1f}% {verdict:>8}")

    for r in rows:
        led = r["ledger"]
        if not len(led):
            print(f"\n[MA{r['ma']}] 거래 0건")
            continue
        print("\n" + "=" * 96)
        print(f"[MA{r['ma']}]  진입 {r['entries']}회 / 청산 이벤트 {r['closes']}건  "
              f"→ {a.seed:,.0f}원 → {r['final']:,.0f}원 ({r['ret']:+.1f}%)")
        print("=" * 96)

        if a.ledger or len(led) <= a.ledger_max:
            show = led if a.ledger else led.head(a.ledger_max)
            print(f"\n── 거래 원장 ({len(show)}/{len(led)}건) ──")
            for _, t in show.iterrows():
                print(f"  {t['진입일']} → {t['청산일']} ({t['보유일']:>3}일) {t['종목']:<16} "
                      f"{t['투입원']:>10,}원 → {t['회수원']:>10,}원  "
                      f"{t['손익원']:>+9,}원 ({t['손익률']:+6.2f}%)")
                print(f"      진입: {t['진입사유']}")
                print(f"      청산: {t['청산사유']}")
        else:
            print(f"\n── 거래 원장 {len(led)}건 (--ledger 로 전체 출력) ──")

        print("\n── 진입 사유 통계 ──")
        ent = led.drop_duplicates("진입일")
        print(f"  총 진입 {len(ent)}회 — 전부 `POST-7 confluence` (유일한 진입 경로)")
        rs = ent["진입사유"].str.extract(r"RSI=([\d.]+)")[0].astype(float)
        bb = ent["진입사유"].str.extract(r"BB하단([+-][\d.]+)%")[0].astype(float)
        mm = ent["진입사유"].str.extract(r"MA위([+-][\d.]+)%")[0].astype(float)
        print(f"  진입 시 RSI      중앙 {rs.median():.1f}  범위 {rs.min():.1f}~{rs.max():.1f}")
        print(f"  진입 시 BB하단거리 중앙 {bb.median():+.2f}%  범위 {bb.min():+.2f}~{bb.max():+.2f}%")
        print(f"  진입 시 MA 이격   중앙 {mm.median():+.2f}%  범위 {mm.min():+.2f}~{mm.max():+.2f}%")

        print("\n── 청산 사유 통계 ──")
        kind = led["청산사유"].str.split(" ").str[0]
        g = led.groupby(kind).agg(건수=("손익원", "size"), 손익합=("손익원", "sum"),
                                  평균손익률=("손익률", "mean"))
        g = g.sort_values("손익합", ascending=False)
        for k, row in g.iterrows():
            print(f"  {k:<18} {int(row['건수']):>4}건  {row['손익합']:>+12,.0f}원  "
                  f"평균 {row['평균손익률']:+6.2f}%")
        print(f"  {'─' * 54}")
        print(f"  {'합계':<18} {len(led):>4}건  {led['손익원'].sum():>+12,.0f}원")

        print("\n── 종목별 ──")
        bysym = led.groupby("종목").agg(건수=("손익원", "size"), 손익합=("손익원", "sum"))
        for k, row in bysym.sort_values("손익합", ascending=False).iterrows():
            print(f"  {k:<20} {int(row['건수']):>4}건  {row['손익합']:>+12,.0f}원")

    print("\n" + "=" * 96)
    print("※ '단순보유'는 전 종목 동일비중 Buy&Hold 수익률 — 북극성의 기준선이다")
    print("※ 수수료 미반영이므로 절대 수익률은 낙관적이다. 상대 비교에 쓸 것")
    print("=" * 96)
    return 0


if __name__ == "__main__":
    sys.exit(main())
