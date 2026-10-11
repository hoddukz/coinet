#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_long_ma_period.py
"""
LONG 트랙의 **추세 MA 기간**만 바꿔 비교한다 (기본 50 vs 200).

왜 이 스크립트인가 (2026-10-11)
  로그는 "200MA"를 찍었지만 실제는 `LONG_MA_PERIOD` 기본값 **50일**이었다.
  어느 쪽이 맞는지 정하려면 숫자가 필요하다.

  병렬 실거래(A/B)로는 답이 안 난다 — LONG은 월 0.9건이고 200일로 바꾸면 더 줄어든다.
  SHORT A/B가 "표본 부족, 우열 판정에 2.9년"으로 끝난 벽과 같다.
  반면 LONG 진입 조건은 **완전 결정론적**이다 (`LONG_REQUIRE_AI_BUY=false` —
  AI는 참고이고 게이트가 아니다). 그래서 과거 데이터로 100% 재현된다.

재현하는 조건 (2026-10-11 `.env` + 코드 기본값 실측)
  진입 — 아래를 모두 충족한 일봉 종가
      RSI(14) <= 45                       LONG_BUY_RSI_THRESHOLD
      |close - BB하단| / BB하단 <= 2%      BB(20, 2σ)
      close > MA(기간)                     ← **비교 대상**
      24h 변화율 > -8%                     LONG_CRASH_GUARD_24H_PCT
      마지막 진입 후 1일 경과              LONG_BUY_COOLDOWN_HOURS=24
  청산 — 우선순위대로 (long_track.should_exit 순서)
      SL          수익 <= -5%                      LONG_SL_PCT
      TP1         수익 >= +10% → 30% 매도           LONG_TP1_PCT / RATIO
      TP2         수익 >= +20% → 30% 매도           LONG_TP2_PCT / RATIO
      TP3         tp_stage>=1 이고 고점수익>=10%면 무장 →
                  고점 대비 -5% 이탈 시 잔량 전량   LONG_TP3_ARM_PCT / TRAIL_OFF
      MaxHold     60일                              LONG_MAX_HOLD_MINUTES=86400

⚠️ **단순화한 것 — 결과를 읽을 때 반드시 감안할 것**
  1. **종목별 독립 시뮬레이션**이다. 실제는 `LONG_MAX_POSITIONS=1`로 전 종목에서
     동시 1개만 보유한다. 포트폴리오 차원을 넣으면 "어느 종목을 먼저 잡나"가
     결과를 지배해 **MA 기간의 효과가 묻힌다.** 여기서는 MA 효과만 분리한다.
  2. 수수료·슬리피지 미반영 (주식 왕복 약 0.015~0.3%). 두 설정에 동일하게 작용하므로
     **상대 비교는 유효**하나 절대 수익률은 낙관적이다.
  3. 체결가는 **당일 종가**다. 실제는 다음 틱/호가에 체결된다.
  4. AI 청산(`ai_signal`)은 재현 불가라 제외했다. 실거래에서 2건 발생했다.

사용:
  venv/bin/python scripts/backtest_long_ma_period.py
  venv/bin/python scripts/backtest_long_ma_period.py --ma 50,100,200 --min-bars 600
"""

import argparse
import glob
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


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """long_track이 쓰는 것과 같은 Wilder RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    ag = gain.ewm(alpha=1 / period, adjust=False).mean()
    al = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = ag / al.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50.0)


def prepare(df: pd.DataFrame, ma_period: int) -> pd.DataFrame:
    c = df["Close"].astype(float)
    mid = c.rolling(BB_PERIOD).mean()
    sd = c.rolling(BB_PERIOD).std(ddof=0)   # 코드와 동일하게 모집단 표준편차
    out = pd.DataFrame(index=df.index)
    out["close"] = c
    out["high"] = df["High"].astype(float)
    out["low"] = df["Low"].astype(float)
    out["rsi"] = rsi(c)
    out["bb_lower"] = mid - BB_SIGMA * sd
    out["ma"] = c.rolling(ma_period).mean()
    out["chg24"] = c.pct_change()
    return out


def simulate(d: pd.DataFrame) -> list:
    """한 종목을 순회하며 거래 목록을 돌려준다. 체결가는 당일 종가."""
    trades = []
    pos = None            # {entry, qty, peak, tp_stage, armed, entry_i}
    last_entry_i = -10**9
    n = len(d)
    close = d["close"].to_numpy()
    rsi_a = d["rsi"].to_numpy()
    bbl = d["bb_lower"].to_numpy()
    ma = d["ma"].to_numpy()
    chg = d["chg24"].to_numpy()

    for i in range(n):
        px = close[i]
        if not np.isfinite(px) or px <= 0:
            continue

        # ── 보유 중이면 청산 판정 (long_track.should_exit 우선순위)
        if pos is not None:
            profit = px / pos["entry"] - 1.0
            pos["peak"] = max(pos["peak"], px)
            peak_profit = pos["peak"] / pos["entry"] - 1.0
            held = i - pos["entry_i"]
            exited = None

            if profit <= -SL_PCT:
                exited = "stop_loss"
            elif pos["tp_stage"] < 1 and profit >= TP1_PCT:
                trades.append(dict(reason="take_profit_1", pnl_pct=profit,
                                   weight=TP1_RATIO, held=held))
                pos["qty"] -= TP1_RATIO
                pos["tp_stage"] = 1
            elif pos["tp_stage"] == 1 and profit >= TP2_PCT:
                trades.append(dict(reason="take_profit_2", pnl_pct=profit,
                                   weight=TP2_RATIO, held=held))
                pos["qty"] -= TP2_RATIO
                pos["tp_stage"] = 2

            if exited is None and pos is not None and pos["tp_stage"] >= 1:
                # TP3 무장: 고점 수익률 >= 10% (코드의 _arm_by_profit)
                if not pos["armed"] and peak_profit >= TP3_ARM_PCT:
                    pos["armed"] = True
                if pos["armed"] and pos["peak"] > 0:
                    if (pos["peak"] - px) / pos["peak"] >= TP3_TRAIL_OFF:
                        exited = "take_profit_3"

            if exited is None and held >= MAX_HOLD_DAYS:
                exited = "max_hold_timeout"

            if exited:
                trades.append(dict(reason=exited, pnl_pct=profit,
                                   weight=pos["qty"], held=held))
                pos = None
                last_entry_i = i
                continue

        # ── 미보유면 진입 판정
        if pos is None:
            if i - last_entry_i < COOLDOWN_DAYS:
                continue
            if not (np.isfinite(rsi_a[i]) and np.isfinite(bbl[i]) and np.isfinite(ma[i])):
                continue
            if rsi_a[i] > RSI_MAX:
                continue
            if bbl[i] <= 0 or abs(px - bbl[i]) / bbl[i] > BB_NEAR_PCT:
                continue
            if px <= ma[i]:
                continue
            if np.isfinite(chg[i]) and chg[i] <= CRASH_GUARD_24H:
                continue
            pos = dict(entry=px, qty=1.0, peak=px, tp_stage=0, armed=False, entry_i=i)
            last_entry_i = i

    return trades


def run(data_dir: str, ma_period: int, min_bars: int) -> dict:
    files = sorted(glob.glob(os.path.join(data_dir, "*.pkl")))
    all_trades, used, skipped = [], 0, 0
    for f in files:
        try:
            df = pd.read_pickle(f)
        except Exception:
            skipped += 1
            continue
        if len(df) < max(min_bars, ma_period + BB_PERIOD + 20):
            skipped += 1
            continue
        used += 1
        all_trades += simulate(prepare(df, ma_period))

    if not all_trades:
        return dict(ma=ma_period, symbols=used, skipped=skipped, trades=0)

    t = pd.DataFrame(all_trades)
    # 부분 매도를 반영한 가중 손익 (1 포지션 = weight 합 1.0)
    t["w_pnl"] = t["pnl_pct"] * t["weight"]
    wins = t[t["pnl_pct"] > 0]
    losses = t[t["pnl_pct"] <= 0]
    entries = len(t[t["reason"].isin(["stop_loss", "take_profit_3", "max_hold_timeout"])])
    aw = wins["pnl_pct"].mean() if len(wins) else 0.0
    al = losses["pnl_pct"].mean() if len(losses) else 0.0
    return dict(
        ma=ma_period, symbols=used, skipped=skipped,
        trades=len(t), entries=entries,
        win_rate=len(wins) / len(t) * 100,
        avg_pnl_pct=t["pnl_pct"].mean() * 100,
        total_w_pnl_pct=t["w_pnl"].sum() * 100,
        per_entry_pct=(t["w_pnl"].sum() / entries * 100) if entries else 0.0,
        avg_win=aw * 100, avg_loss=al * 100,
        payoff=(aw / abs(al)) if al else float("inf"),
        med_hold=t["held"].median(),
        reasons=t["reason"].value_counts().to_dict(),
    )


def main():
    ap = argparse.ArgumentParser(description="LONG 추세 MA 기간 비교 (50 vs 200)")
    ap.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    ap.add_argument("--ma", default="50,200", help="쉼표구분 MA 기간")
    ap.add_argument("--min-bars", type=int, default=400)
    a = ap.parse_args()

    periods = [int(x) for x in a.ma.split(",")]
    print("=" * 78)
    print("LONG 추세 MA 기간 비교 — 진입/청산 조건은 2026-10-11 운영 설정과 동일")
    print(f"데이터: {os.path.relpath(a.data_dir, ROOT)}  (최소 {a.min_bars}봉)")
    print("⚠️ 종목별 독립 시뮬레이션 · 수수료 미반영 · 체결가=당일 종가 · AI청산 제외")
    print("=" * 78)

    rows = [run(a.data_dir, p, a.min_bars) for p in periods]

    print(f"\n{'MA':>5} {'종목':>5} {'진입':>5} {'체결':>5} {'승률':>7} "
          f"{'평균손익':>9} {'승평균':>8} {'패평균':>8} {'손익비':>7} {'진입당':>9} {'보유':>6}")
    print("-" * 78)
    for r in rows:
        if not r.get("trades"):
            print(f"{r['ma']:>5} {r['symbols']:>5}  — 거래 0건")
            continue
        print(f"{r['ma']:>5} {r['symbols']:>5} {r['entries']:>5} {r['trades']:>5} "
              f"{r['win_rate']:>6.1f}% {r['avg_pnl_pct']:>+8.2f}% {r['avg_win']:>+7.2f}% "
              f"{r['avg_loss']:>+7.2f}% {r['payoff']:>7.2f} {r['per_entry_pct']:>+8.2f}% "
              f"{r['med_hold']:>5.0f}일")

    print("\n── 청산 사유 분포 ──")
    for r in rows:
        if r.get("trades"):
            tot = r["trades"]
            s = "  ".join(f"{k} {v}({v/tot*100:.0f}%)" for k, v in sorted(
                r["reasons"].items(), key=lambda x: -x[1]))
            print(f"  MA{r['ma']}: {s}")

    print("\n" + "=" * 78)
    print("※ '진입당'이 핵심 지표다 — 한 번 진입해서 전량 청산까지의 가중 손익.")
    print("※ 진입 횟수가 크게 다르면 승률·손익비만으로 비교하면 안 된다.")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
