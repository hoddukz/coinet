# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/strategies_v1.py
"""
후보 전략 5종 — 2026-10-25 라운드 1.

왜 이 5개인가
  인터넷에서 가져온 전략이 아니다. **2026-10-11~25 측정에서 나온 결함과
  사용자 가설**에서 뽑았다. 공개 전략은 대부분 효과가 소진됐고, 내가 골라
  오는 것 자체가 선택 편향이다.

  | 근거 | → 전략 |
  |---|---|
  | 진입 시 MA 이격 중앙 +14.8%, 최대 +83% — "눌림목"이 아니라 급등 후 조정 | S1 |
  | 복잡한 게 단순한 걸 못 이기면 복잡할 이유가 없다 | S2 (기준선) |
  | 사용자 가설 — "단타는 거래량 많고 상승추세에 있는 것" | S3 |
  | 사용자 가설 — "장기는 우량주가 눌렸을 때" | S4 |
  | MDD는 전략이 아니라 포지션 크기가 정한다 (10-25 실측) | S5 |

판정 기준 (사용자 지정 + 제안)
  MDD ≤ 30% 합격 / ≤ 20% 선호     ← 사용자 지정
  연환산 ≥ 5%                      ← 제안 (예금 3% + 여유)
  수익/MDD 비율이 단순보유보다 높을 것
  봉인 구간 최소 거래 30건

공통 규약
  · 모든 지표는 **당일 종가까지만** 쓴다 (미래 참조 금지)
  · 체결가 = 당일 종가
  · `size()`는 **투입 금액**을 돌려준다. equity 대비 비율로 계산한다
"""

import numpy as np
import pandas as pd


# ──────────────────────────────────────────────────────────────
# 공통 지표
# ──────────────────────────────────────────────────────────────
def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    d = close.diff()
    ag = d.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    al = (-d).clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    return (100 - 100 / (1 + ag / al.replace(0, np.nan))).fillna(50.0)


def base_indicators(df: pd.DataFrame) -> pd.DataFrame:
    c = df["Close"].astype(float)
    v = df["Volume"].astype(float) if "Volume" in df else pd.Series(0.0, index=df.index)
    o = pd.DataFrame(index=df.index)
    o["close"] = c
    o["rsi"] = rsi(c)
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    o["bb_lower"] = mid - 2 * sd
    o["ma50"] = c.rolling(50).mean()
    o["ma200"] = c.rolling(200).mean()
    o["chg"] = c.pct_change()
    o["vol_ma20"] = v.rolling(20).mean()
    o["vol"] = v
    o["hi60"] = c.rolling(60).max()
    # 변동성 — 20일 수익률 표준편차(연율화 아님, 상대 비교용)
    o["vola20"] = c.pct_change().rolling(20).std(ddof=0)

    # 🔴 거래 가능성 — **없으면 백테스트가 거짓말한다** (2026-10-25 실측)
    #   093230은 2024-03~2025-08 18개월간 주가가 1,392원에 **얼어 있었다**(거래정지).
    #   가격이 멈추니 MA200이 따라 내려와 1,391에 수렴했고, 1원 차이로
    #   "MA200 상향돌파" 신호가 떴다. 그 종목을 사서 거래재개(33원, -97.6%)까지
    #   들고 있은 것으로 계산돼 **전략 MDD가 -80.8%가 됐다.**
    #   현실에서는 거래정지 종목을 **살 수 없다.** 그 거래는 존재할 수 없었다.
    #   → 최근 20일 중 가격이 한 번도 안 변했거나 거래량이 0이면 진입 금지.
    o["tradable"] = (
        (v.rolling(20).sum() > 0)
        & (c.pct_change().abs().rolling(20).sum() > 1e-9)
    ).fillna(False)
    return o


def _ok(*vals) -> bool:
    return all(v is not None and np.isfinite(v) for v in vals)


# ──────────────────────────────────────────────────────────────
# 공통 청산 규칙들 (전략이 골라 쓴다)
# ──────────────────────────────────────────────────────────────
def exit_sl_tp_trail(pos, px, held, sl, tp1, tp2, arm, trail, max_hold):
    """현 운영과 같은 계단식 청산: SL → TP1(30%) → TP2(30%) → TP3 트레일 → MaxHold."""
    profit = px / pos["entry"] - 1.0
    peak_profit = pos["peak"] / pos["entry"] - 1.0
    if sl > 0 and profit <= -sl:
        return f"stop_loss ({profit * 100:.2f}%)", pos["qty_frac"]
    if tp1 > 0 and pos["tp_stage"] < 1 and profit >= tp1:
        return f"take_profit_1 ({profit * 100:+.2f}%)", 0.3
    if tp2 > 0 and pos["tp_stage"] == 1 and profit >= tp2:
        return f"take_profit_2 ({profit * 100:+.2f}%)", 0.3
    if pos["tp_stage"] >= 1 or tp1 <= 0:
        if not pos["armed"] and peak_profit >= arm:
            pos["armed"] = True
        if pos["armed"] and pos["peak"] > 0:
            drop = (pos["peak"] - px) / pos["peak"]
            if drop >= trail:
                return f"trail_stop (고점-{drop * 100:.2f}%)", pos["qty_frac"]
    if max_hold > 0 and held >= max_hold:
        return f"max_hold ({held}일)", pos["qty_frac"]
    return None


# ══════════════════════════════════════════════════════════════
# S1 — 이격 상한 (현 전략의 결함 수정)
# ══════════════════════════════════════════════════════════════
class S1_GapCap:
    """현 POST-7 진입에 **MA 이격 상한**만 더한다.

    근거: 코인 MA200 진입 41회의 MA 이격이 중앙 +14.8%, 최대 +83.4%였다.
          MA 위로 83% 떠 있는데 BB 하단에 닿은 것은 눌림목이 아니라 **급등 후 조정**이고,
          그게 손절로 이어졌다. 이격을 제한하면 진짜 눌림목만 남는다.
    변경점은 이 한 줄뿐이다 — 다른 것과 섞으면 무엇이 효과를 냈는지 알 수 없다.
    """
    name = "S1_이격상한"
    params = dict(ma=200, gap_max=0.07, rsi_max=45, bb_near=0.02,
                  sl=0.10, tp1=0.10, tp2=0.20, arm=0.10, trail=0.05, max_hold=60,
                  size_pct=0.5)

    def entry(self, d, i, p):
        if not d["tradable"].iat[i]:      # 거래정지/무거래 종목은 살 수 없다
            return None
        c, r, bl = d["close"].iat[i], d["rsi"].iat[i], d["bb_lower"].iat[i]
        m = d[f"ma{p['ma']}"].iat[i]
        if not _ok(c, r, bl, m) or bl <= 0 or m <= 0:
            return None
        gap = c / m - 1.0
        if r > p["rsi_max"] or abs(c - bl) / bl > p["bb_near"]:
            return None
        if gap <= 0 or gap > p["gap_max"]:          # ← 핵심: 이격 상한
            return None
        return f"눌림목 RSI={r:.0f} BB±{abs(c - bl) / bl * 100:.1f}% 이격+{gap * 100:.1f}%"

    def exit(self, pos, d, i, px, held, p):
        return exit_sl_tp_trail(pos, px, held, p["sl"], p["tp1"], p["tp2"],
                                p["arm"], p["trail"], p["max_hold"])

    def size(self, equity, cash, d, i, p):
        return equity * p["size_pct"]


# ══════════════════════════════════════════════════════════════
# S2 — 단순 추세추종 (기준선)
# ══════════════════════════════════════════════════════════════
class S2_TrendOnly:
    """MA 위면 보유, 아래로 깨지면 전량. 그것뿐이다.

    근거: 가장 단순한 규칙. **복잡한 전략이 이걸 못 이기면 복잡할 이유가 없다.**
          체류율이 높아 단순보유에 가깝되, 큰 하락장은 피한다 — 단순보유의
          MDD(코인 −90.7% / 주식 −37.2%)를 낮추는 것이 목적이다.
    """
    name = "S2_추세추종"
    params = dict(ma=200, sl=0, tp1=0, tp2=0, arm=9.9, trail=9.9, max_hold=0,
                  size_pct=0.5)

    def entry(self, d, i, p):
        if not d["tradable"].iat[i]:      # 거래정지/무거래 종목은 살 수 없다
            return None
        c, m = d["close"].iat[i], d[f"ma{p['ma']}"].iat[i]
        if not _ok(c, m) or m <= 0 or c <= m:
            return None
        # 막 올라온 것만 (이미 한참 위면 늦었다)
        if i >= 1 and _ok(d["close"].iat[i - 1], d[f"ma{p['ma']}"].iat[i - 1]):
            if d["close"].iat[i - 1] > d[f"ma{p['ma']}"].iat[i - 1]:
                return None                      # 어제도 위였으면 신규 아님
        return f"MA{p['ma']} 상향돌파 (이격+{(c / m - 1) * 100:.1f}%)"

    def exit(self, pos, d, i, px, held, p):
        m = d[f"ma{p['ma']}"].iat[i]
        if _ok(m) and px < m:
            return f"MA{p['ma']} 하향이탈 ({px / pos['entry'] * 100 - 100:+.2f}%)", pos["qty_frac"]
        return None

    def size(self, equity, cash, d, i, p):
        return equity * p["size_pct"]


# ══════════════════════════════════════════════════════════════
# S3 — 모멘텀 단타 (사용자 가설: 거래량 + 상승추세)
# ══════════════════════════════════════════════════════════════
class S3_Momentum:
    """거래량이 터지고 60일 신고가 부근, 상승추세인 것만. 짧게 들고 짧게 끊는다.

    근거: 사용자 가설 — *"단타를 치려면 거래량이 많고 비교적 상승추세에 있는
          애들을 들어가야 된다"*. 현 SHORT가 정확히 반대(하락추세+과매도+저변동)로
          세팅돼 219건 −63,526원을 잃었다. 그 반대편을 시험한다.
    """
    name = "S3_모멘텀"
    params = dict(ma=50, vol_mult=2.0, hi_near=0.03,
                  sl=0.07, tp1=0, tp2=0, arm=0.05, trail=0.06, max_hold=20,
                  size_pct=0.5)

    def entry(self, d, i, p):
        if not d["tradable"].iat[i]:      # 거래정지/무거래 종목은 살 수 없다
            return None
        c, m = d["close"].iat[i], d[f"ma{p['ma']}"].iat[i]
        v, vm, hi = d["vol"].iat[i], d["vol_ma20"].iat[i], d["hi60"].iat[i]
        if not _ok(c, m, v, vm, hi) or m <= 0 or vm <= 0 or hi <= 0:
            return None
        if c <= m:                                   # 상승추세
            return None
        if v < vm * p["vol_mult"]:                   # 거래량 급증
            return None
        if (hi - c) / hi > p["hi_near"]:             # 60일 신고가 부근
            return None
        return f"모멘텀 거래량x{v / vm:.1f} 신고가-{(hi - c) / hi * 100:.1f}% MA{p['ma']}위"

    def exit(self, pos, d, i, px, held, p):
        return exit_sl_tp_trail(pos, px, held, p["sl"], p["tp1"], p["tp2"],
                                p["arm"], p["trail"], p["max_hold"])

    def size(self, equity, cash, d, i, p):
        return equity * p["size_pct"]


# ══════════════════════════════════════════════════════════════
# S4 — 우량주 눌림목 장기보유 (사용자 가설)
# ══════════════════════════════════════════════════════════════
class S4_QualityDip:
    """장기 우상향(MA200 위, 그리고 MA200 자체가 우상향)인 것이 눌렸을 때 사서 오래 든다.

    근거: 사용자 가설 — *"장기보유는 우량주인데 떨어진 것(삼전·하이닉스처럼
          꾸준히 우상향할 만한데 가격이 눌렸을 때)을 사는 게 맞다"*.
    S1과 다른 점: ① MA200의 **기울기**를 본다(진짜 우상향인지) ② 손절을 넓게,
    보유를 길게 가져간다. 눌림목을 사면서 손절이 빡빡하면 노이즈에 털린다.
    """
    name = "S4_우량눌림"
    params = dict(ma=200, slope_days=60, gap_max=0.10, rsi_max=40,
                  sl=0.15, tp1=0, tp2=0, arm=0.15, trail=0.10, max_hold=0,
                  size_pct=0.5)

    def entry(self, d, i, p):
        if not d["tradable"].iat[i]:      # 거래정지/무거래 종목은 살 수 없다
            return None
        c, r, m = d["close"].iat[i], d["rsi"].iat[i], d["ma200"].iat[i]
        if not _ok(c, r, m) or m <= 0:
            return None
        j = i - p["slope_days"]
        if j < 0 or not _ok(d["ma200"].iat[j]) or d["ma200"].iat[j] <= 0:
            return None
        if d["ma200"].iat[i] <= d["ma200"].iat[j]:   # MA200이 우상향이어야 한다
            return None
        gap = c / m - 1.0
        if gap <= 0 or gap > p["gap_max"]:
            return None
        if r > p["rsi_max"]:                         # 눌렸을 때
            return None
        slope = d["ma200"].iat[i] / d["ma200"].iat[j] - 1.0
        return f"우량눌림 MA200기울기+{slope * 100:.1f}% RSI={r:.0f} 이격+{gap * 100:.1f}%"

    def exit(self, pos, d, i, px, held, p):
        m = d["ma200"].iat[i]
        if _ok(m) and px < m * 0.95:                 # 장기추세가 깨지면 나온다
            return f"MA200 이탈 ({px / pos['entry'] * 100 - 100:+.2f}%)", pos["qty_frac"]
        return exit_sl_tp_trail(pos, px, held, p["sl"], p["tp1"], p["tp2"],
                                p["arm"], p["trail"], p["max_hold"])

    def size(self, equity, cash, d, i, p):
        return equity * p["size_pct"]


# ══════════════════════════════════════════════════════════════
# S5 — 변동성 타게팅 (진입은 S2와 동일, 크기만 다르다)
# ══════════════════════════════════════════════════════════════
class S5_VolTarget:
    """진입·청산은 S2와 똑같이 두고 **포지션 크기만** 변동성으로 조절한다.

    근거: 2026-10-25 실측 — 같은 진입 로직에서 주문 크기만 바꿨더니
          MDD가 −67.8% → −11.2%로 변했다. **MDD는 전략이 아니라 크기가 정한다.**
          그렇다면 크기를 "변동성에 반비례"로 두면 MDD를 목표치에 고정할 수 있다.
    S2와의 차이가 곧 '사이징의 효과'다 — 둘을 비교하려고 진입을 일부러 같게 뒀다.
    """
    name = "S5_변동성타게팅"
    params = dict(ma=200, target_vola=0.02, max_pct=0.6, min_pct=0.05,
                  sl=0, tp1=0, tp2=0, arm=9.9, trail=9.9, max_hold=0)

    def entry(self, d, i, p):
        return S2_TrendOnly().entry(d, i, p)

    def exit(self, pos, d, i, px, held, p):
        return S2_TrendOnly().exit(pos, d, i, px, held, p)

    def size(self, equity, cash, d, i, p):
        v = d["vola20"].iat[i]
        if not _ok(v) or v <= 0:
            return equity * p["min_pct"]
        # 목표 변동성 / 실제 변동성 — 변동성이 2배면 크기를 절반으로
        pct = min(p["max_pct"], max(p["min_pct"], p["target_vola"] / v))
        return equity * pct


# ══════════════════════════════════════════════════════════════
# S3V — S3에 변동성 타게팅 사이징만 붙인다 (진입·청산 동일)
# ══════════════════════════════════════════════════════════════
class S3V_MomentumVolTarget(S3_Momentum):
    """S3의 진입·청산을 **한 글자도 바꾸지 않고** 크기 계산만 교체한다.

    왜 (2026-10-25 라운드1에서 드러난 유일한 미해결 문제)
      S3는 네 데이터셋 전부에서 단순보유를 이겼지만 **MDD가 −12%~−55%로 흔들렸다.**
        코인 DEV(메이저 12종)  −12.1%
        주식 DEV(78종)         −26.4%
        주식 VAL(1,352종)      −34.8%
        코인 VAL(알트 106종)   −54.8%
      원인은 유니버스마다 **종목 변동성이 다르기** 때문이다. 같은 비중을 넣으면
      변동성 큰 알트가 MDD를 다 만든다.
      → 크기를 변동성에 **반비례**시키면 어느 종목이든 계좌에 주는 충격이 비슷해진다.
         DEV에서 정한 값이 봉인에서도 맞을 가능성이 생긴다.

    S3와의 차이가 곧 '사이징의 효과'다 — 비교하려고 진입을 일부러 같게 뒀다.
    """
    name = "S3V_모멘텀+변동성"
    params = dict(S3_Momentum.params)
    params.update(
        target_vola=0.025,   # 목표 일간 변동성. 이 값으로 MDD를 맞춘다
        max_pct=0.35,        # 한 종목 상한 (운영 track_budget 30% 근처)
        min_pct=0.02,
    )

    def size(self, equity, cash, d, i, p):
        v = d["vola20"].iat[i]
        if not _ok(v) or v <= 0:
            return equity * p["min_pct"]
        # 변동성이 목표의 2배면 크기를 절반으로
        pct = min(p["max_pct"], max(p["min_pct"], p["target_vola"] / v))
        return equity * pct


ALL = [S1_GapCap, S2_TrendOnly, S3_Momentum, S4_QualityDip, S5_VolTarget,
       S3V_MomentumVolTarget]
