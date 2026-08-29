# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_long_strategies.py

r"""
주식 LONG 트랙 전략 대규모 비교 백테스트 — "단순보유(B&H) 대비 우위가 있는가"

배경: 북극성("안 녹고 느린 우상향")은 "연 단위로 단순보유 대비 열위가 아닐 것"을
요구하는데, 지금까지 이 비교를 한 적이 없다. 이 스크립트는 KOSPI 시총 상위
100종목(+KODEX200 ETF)에 대해 12년 데이터로 6개 후보 전략을 B&H와 동시에
비교하여 근거를 만든다.

의존성: FinanceDataReader (venv 설치됨, 백테스트 전용).
제거법: `venv/bin/pip uninstall finance-datareader` (프로덕션 코드는 이 패키지에
의존하지 않음 — src/ 하위 어디에서도 import 되지 않음, 백테스트 스크립트 전용).

읽기 전용: 파일 쓰기 없음. 표준출력(결과표)/표준에러(진행상황)만 사용.

─────────────────────────────────────────────────────────────
재사용 (scripts/backtest_kis_long.py 에서 import, 중복 구현 안 함)
─────────────────────────────────────────────────────────────
  - compute_indicators()      : RSI(14)/BB(20,2std)/MA100/MA60
  - classify_regime()         : KOSPI 종가 vs MA200 ±2% 국면 분류
  - 수수료 상수 BUY_FEE_RATE/SELL_FEE_RATE/TAX_RATE, SL_PCT/TP_PCT/SELL_RSI,
    POSITION_KRW(=100만원), RSI_PERIOD/BB_PERIOD/BB_STD_DEV

이 스크립트에서 새로 구현한 것 (중복 아님, 신규 로직):
  - MA200 (compute_indicators엔 없음 — 추세추종/혼합 전략에 필요해 별도 계산)
  - 일별 시가평가(mark-to-market) 자본곡선 추적 — backtest_kis_long.py의
    compute_mdd()는 "실현손익만" 누적하는 근사치라 미실현 구간 드로다운을
    과소평가하는 한계가 문서화돼 있음. 이 스크립트는 6개 전략(B&H/DCA 포함)을
    "동일 기준"으로 비교해야 하므로, 포지션 보유 중에도 매일 종가로 평가한
    자본곡선을 직접 만들어 그 위에서 CAGR/MDD/샤프를 계산한다. 그래서
    눌림목(PULLBACK) 진입/청산 조건 자체(RSI<40 AND BB하단 2% 이내 AND
    종가>MA100 / SL-5%,TP+10%,RSI>70)는 backtest_kis_long.py의
    simulate_symbol()과 동일한 상수·조건을 그대로 쓰지만, 하루 단위 루프는
    자본곡선 추적을 위해 이 파일 안에 재작성했다.

─────────────────────────────────────────────────────────────
유니버스: KOSPI 시총 상위 100종목 (우선주 제외) + KODEX200(069500) 별도 비교
─────────────────────────────────────────────────────────────
우선주 판별: fdr.StockListing('KOSPI')의 Name이 정규식
  r'.*[0-9]?우(\(B\))?B?$'  (예: "삼성전자우", "현대차2우B", "두산퓨얼셀1우")
에 매칭되면 우선주로 간주해 제외한다. 검증: 매칭된 108종목 전부 종목코드
마지막 자리가 0이 아님(우선주는 관례상 코드 끝자리가 5/7/9/K/L 등, 보통주는
0으로 끝남) — 코드 끝자리 기준 교차검증으로 오탐(false positive) 0건 확인함.
정규식만으로 걸러 ISU_CD 파싱은 불필요했음.

상장 이력이 짧아 --min-bars 미만인 종목은 "백필 없이" 스킵한다 (스킵된
자리를 101위, 102위 종목으로 대체하지 않음 — 유니버스가 실행 시점마다
바뀌는 걸 막기 위해 "시총 상위 100위 랭킹 그 자체"를 고정 기준으로 삼음).

─────────────────────────────────────────────────────────────
전략별 자본/포지션 규칙 (모두 "심볼당 1슬롯, 매도 후 재투자로 복리" 가정)
─────────────────────────────────────────────────────────────
  1. B&H       : 시작일 종가에 100만원 전량 매수, 끝까지 보유(매도 없음 = 수수료
                 없음, 자본곡선은 미실현 시가평가).
  2. PULLBACK  : 현행 눌림목 그대로 (RSI<40 AND BB하단 2%이내 AND 종가>MA100 /
                 SL-5%,TP+10%,RSI>70). 청산 후 전액 재진입 대기.
  3. DCA       : 매월 첫 거래일에 10만원씩 매수, 매도 없음(문서화된 가정 —
                 100만원 1회 투입 기준과 스케일이 다르므로 CAGR/MDD만 비교).
                 자본곡선은 "시가평가금액 / 누적투입원금 × 100만원"으로 정규화
                 (매도 없는 전략의 통상적 드로다운 정규화 방식 — 계속 들어오는
                 신규 납입금이 자본곡선을 왜곡하지 않도록).
  4. DIP5/DIP10: 하락 분할매수. X=5%, X=10% 두 버전. look-ahead 방지: "고점"은
                 shift(1).cummax() 즉 "전일까지의" 과거 종가 최고치만 사용(오늘
                 종가는 고점 계산에 포함하지 않음). 1차 진입 트리거 시점의 고점을
                 anchor_high로 고정해 2차(-2X%)/3차(-3X%) 판단 기준으로 계속 쓴다
                 (진입 후 새 고점이 생겨도 anchor는 갱신하지 않음 — "그 하락에서
                 분할매수"라는 원 취지 반영). 3분할 각 100만원/3, 평단 대비 -20%
                 총손절 / +15% 익절 또는 anchor_high(전고점) 회복 중 먼저 오는
                 조건으로 전량 청산.
  5. MIXED     : 평시(KOSPI 종가 > MA200×0.98, 즉 classify_regime()의 bear 아님)엔
                 PULLBACK 진입규칙, KOSPI bear 국면(종가<=MA200×0.98)일 땐 DIP(X=5%,
                 문서화된 가정 — 스펙에 X값 미지정) 진입규칙을 쓴다. 일단 진입한
                 포지션은 국면이 바뀌어도 원래 방식의 청산 규칙을 그대로 따른다.
  6. TREND     : 종가가 MA200을 상향돌파하면 매수, 하향이탈하면 매도.

수수료: 매수 0.015%, 매도 0.015%+거래세 0.15% (BUY_FEE_RATE/SELL_FEE_RATE/
TAX_RATE, backtest_kis_long.py와 동일 값 재사용). 매수 시 shares =
capital/(price*(1+BUY_FEE_RATE)), 매도 시 proceeds =
shares*price*(1-SELL_FEE_RATE-TAX_RATE) — backtest_kis_long.py의
eff_entry/eff_exit 공식과 동일.

─────────────────────────────────────────────────────────────
CAGR/MDD/샤프 산출 방법 (6개 전략 동일 기준 — 이 스크립트의 핵심 설계 포인트)
─────────────────────────────────────────────────────────────
심볼별로 "일별 시가평가 자본곡선"(현금 유휴시 그대로, 포지션 보유중이면
그날 종가로 재평가, 매도수수료는 실제 매도가 발생한 날에만 1회 반영 — 마지막
날까지 포지션이 열려 있으면 미실현 평가액 그대로 사용하고 가상 매도수수료를
빼지 않음, 모든 전략에 동일 적용)을 만들고,
  CAGR = (equity[-1]/equity[0]) ** (365/days) - 1
  MDD  = max((peak-equity)/peak) * 100
  샤프근사 = CAGR / (일별수익률 표준편차 * sqrt(252))   (스펙 지시 공식)
을 계산한다. 전체 유니버스 결과는 "심볼별 지표의 평균"으로 집계한다(포트폴리오
전체를 하나로 합친 자본곡선이 아니라 심볼별 독립 슬롯의 평균 — 명시적 단순화).
거래수/승률/평균보유일은 전 심볼의 거래를 풀링(pool)해서 집계한다(이건
자본곡선이 아니라 개별 거래 기준이라 풀링이 더 적절).
기간분할(2014~2020/2021~현재)과 국면별 성적은 위에서 만든 "전체 기간
자본곡선"을 날짜/국면으로 슬라이스해서 계산한다(각 구간을 처음부터 다시
시뮬레이션하지 않음 — 구간 경계에 걸친 포지션은 그 구간 끝 시점의 미실현
평가액을 그대로 반영).

CLI:
  python scripts/backtest_long_strategies.py [--start 2014-06-01] [--top-n 100]
      [--min-bars 2900] [--symbols 005930,000660,...] [--dca-monthly 100000]
"""

import argparse
import contextlib
import io
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, SCRIPTS_DIR)

# backtest_kis_long -> src.analysis.technical_indicators -> src.filters 임포트 체인에서
# src/filters/trend_filter.py의 모듈 레벨 TrendFilter 인스턴스 생성 시 상태 로드 print가
# 표준출력으로 한 줄 섞여 들어온다(프로덕션 코드, 수정 금지). 이 스크립트는 표준출력을
# 결과표 전용으로 쓰므로 임포트 시점의 부수효과 출력만 무해하게 흡수한다.
with contextlib.redirect_stdout(io.StringIO()):
    import backtest_kis_long as bkl  # noqa: E402  (재사용: compute_indicators/classify_regime/수수료 상수)
import FinanceDataReader as fdr  # noqa: E402


# ──────────────────────────────────────────────
# 상수
# ──────────────────────────────────────────────

BUY_FEE_RATE = bkl.BUY_FEE_RATE
SELL_FEE_RATE = bkl.SELL_FEE_RATE
TAX_RATE = bkl.TAX_RATE
SL_PCT = bkl.SL_PCT
TP_PCT = bkl.TP_PCT
SELL_RSI = bkl.SELL_RSI
POSITION_KRW = bkl.POSITION_KRW

PULLBACK_BB_PCT = 0.02
PULLBACK_RSI_THRESH = 40
PULLBACK_MA_PERIOD = 100

DIP_X_LIST = [0.05, 0.10]
MIXED_DIP_X = 0.05

PREFERRED_NAME_PATTERN = re.compile(r".*[0-9]?우(\(B\))?B?$")

ETF_SYMBOL = "069500"
ETF_NAME = "KODEX200"

PERIOD_SPLITS = [
    ("2014~2020", None, pd.Timestamp("2020-12-31")),
    ("2021~현재", pd.Timestamp("2021-01-01"), None),
]

STRATEGY_ORDER = ["BH", "PULLBACK", "DCA", "DIP5", "DIP10", "MIXED", "TREND"]
STRATEGY_LABELS = {
    "BH": "B&H(벤치마크)",
    "PULLBACK": "눌림목(현행)",
    "DCA": "적립식 DCA",
    "DIP5": "하락분할매수(X=5%)",
    "DIP10": "하락분할매수(X=10%)",
    "MIXED": "혼합(평시눌림목/bear국면 DIP5%)",
    "TREND": "추세추종(MA200 돌파)",
}

NORTH_STAR_MDD_LIMIT = 15.0


# ──────────────────────────────────────────────
# 유니버스 선정
# ──────────────────────────────────────────────


def select_universe(top_n: int) -> Tuple[List[str], Dict[str, str]]:
    """KOSPI 시총 상위 top_n 종목 코드 리스트(우선주 제외)와 이름 매핑을 반환."""
    listing = fdr.StockListing("KOSPI")
    is_preferred = listing["Name"].astype(str).str.match(PREFERRED_NAME_PATTERN)
    common = listing[~is_preferred].copy()
    common = common.sort_values("Marcap", ascending=False)
    top = common.head(top_n)
    codes = top["Code"].tolist()
    names = dict(zip(top["Code"], top["Name"]))
    return codes, names


# ──────────────────────────────────────────────
# 데이터 로드 + 지표 준비
# ──────────────────────────────────────────────


def load_symbol(symbol: str, start: str) -> Optional[pd.DataFrame]:
    try:
        df = fdr.DataReader(symbol, start)
        if df is None or df.empty or "Close" not in df.columns:
            return None
        return df
    except Exception:
        return None


def prepare_arrays(df: pd.DataFrame, regime_series: pd.Series) -> Dict:
    close_s = df["Close"].astype(float).ffill()
    ind = bkl.compute_indicators(close_s)
    ma200 = close_s.rolling(window=200).mean()
    running_high = close_s.shift(1).cummax()  # look-ahead 방지: "오늘"은 고점 계산에서 제외

    regime_aligned = regime_series.reindex(close_s.index, method="ffill").fillna("unknown")

    return {
        "dates": close_s.index.to_numpy(),
        "dates_ts": close_s.index,
        "close": close_s.to_numpy(),
        "rsi": ind["rsi"].to_numpy(),
        "bb_lower": ind["bb_lower"].to_numpy(),
        "ma100": ind["ma100"].to_numpy(),
        "ma200": ma200.to_numpy(),
        "running_high": running_high.to_numpy(),
        "regime": regime_aligned.to_numpy(),
    }


# ──────────────────────────────────────────────
# 전략 시뮬레이션 — 각각 (trades, equity) 반환. equity는 dates와 같은 길이,
# 시작값 근처가 POSITION_KRW(=100만원) 스케일이 되도록 정규화.
# ──────────────────────────────────────────────


def run_bnh(dates, close) -> Tuple[List[Dict], np.ndarray]:
    n = len(close)
    shares = POSITION_KRW / (close[0] * (1 + BUY_FEE_RATE))
    equity = shares * close
    trades = [
        {
            "entry_date": dates[0],
            "exit_date": dates[-1],
            "net_return": equity[-1] / POSITION_KRW - 1,
            "holding_days": n - 1,
            "regime": None,
            "reason": "HOLD_TO_END",
        }
    ]
    return trades, equity


def _pullback_entry_signal(r, bl, m, c) -> bool:
    if np.isnan(r):
        return False
    rsi_ok = r < PULLBACK_RSI_THRESH
    near_bb = (not np.isnan(bl)) and bl > 0 and abs(c - bl) / bl <= PULLBACK_BB_PCT
    above_ma = (not np.isnan(m)) and c > m
    return rsi_ok and near_bb and above_ma


def _pullback_exit_reason(profit_pct, r) -> Optional[str]:
    if profit_pct <= -SL_PCT:
        return "SL"
    if profit_pct >= TP_PCT:
        return "TP"
    if (not np.isnan(r)) and r > SELL_RSI:
        return "RSI"
    return None


def run_pullback(dates, close, rsi, bb_lower, ma100, regime) -> Tuple[List[Dict], np.ndarray]:
    n = len(close)
    equity = np.empty(n)
    cash = POSITION_KRW
    position = None
    trades: List[Dict] = []

    for i in range(n):
        c = close[i]
        r = rsi[i]
        if position is None:
            equity[i] = cash
            if _pullback_entry_signal(r, bb_lower[i], ma100[i], c):
                shares = cash / (c * (1 + BUY_FEE_RATE))
                position = {
                    "entry_idx": i, "entry_date": dates[i], "entry_price": c,
                    "shares": shares, "entry_regime": regime[i], "capital": cash,
                }
                equity[i] = shares * c
                cash = 0.0
        else:
            profit_pct = (c - position["entry_price"]) / position["entry_price"]
            reason = _pullback_exit_reason(profit_pct, r)
            if reason:
                proceeds = position["shares"] * c * (1 - SELL_FEE_RATE - TAX_RATE)
                net_return = proceeds / position["capital"] - 1
                trades.append({
                    "entry_date": position["entry_date"], "exit_date": dates[i],
                    "net_return": net_return, "holding_days": i - position["entry_idx"],
                    "regime": position["entry_regime"], "reason": reason,
                })
                cash = proceeds
                equity[i] = cash
                position = None
            else:
                equity[i] = position["shares"] * c
    return trades, equity


def run_dca(dates, close, monthly_krw: float) -> Tuple[List[Dict], np.ndarray]:
    n = len(close)
    equity = np.empty(n)
    dates_ts = pd.DatetimeIndex(dates)
    shares_total = 0.0
    total_invested = 0.0
    n_buys = 0
    last_month = None

    for i in range(n):
        ym = (dates_ts[i].year, dates_ts[i].month)
        if ym != last_month:
            c = close[i]
            shares = monthly_krw / (c * (1 + BUY_FEE_RATE))
            shares_total += shares
            total_invested += monthly_krw
            n_buys += 1
            last_month = ym
        market_value = shares_total * close[i]
        equity[i] = POSITION_KRW * (market_value / total_invested) if total_invested > 0 else POSITION_KRW

    final_liquidation = shares_total * close[-1] * (1 - SELL_FEE_RATE - TAX_RATE)
    net_return = final_liquidation / total_invested - 1 if total_invested > 0 else 0.0
    trades = [{
        "entry_date": dates[0], "exit_date": dates[-1], "net_return": net_return,
        "holding_days": n - 1, "regime": None, "reason": f"DCA_{n_buys}회_적립",
    }]
    return trades, equity


def _dip_avg_cost(tranches: List[Dict]) -> Optional[float]:
    total_shares = sum(t["shares"] for t in tranches)
    if total_shares <= 0:
        return None
    total_cost = sum(t["shares"] * t["price"] for t in tranches)
    return total_cost / total_shares


def run_dip(dates, close, running_high, regime, x_pct: float) -> Tuple[List[Dict], np.ndarray]:
    n = len(close)
    equity = np.empty(n)
    cash = POSITION_KRW
    tranches: List[Dict] = []
    anchor_high = None
    tranche_unit = None
    cycle_entry_idx = None
    cycle_entry_regime = None
    trades: List[Dict] = []

    for i in range(n):
        c = close[i]
        just_exited = False

        if tranches:
            avg_cost = _dip_avg_cost(tranches)
            reason = None
            if avg_cost is not None:
                if c <= avg_cost * (1 - 0.20):
                    reason = "SL"
                elif c >= avg_cost * 1.15:
                    reason = "TP"
                elif anchor_high is not None and c >= anchor_high:
                    reason = "RECOVER"
            if reason:
                total_shares = sum(t["shares"] for t in tranches)
                proceeds = total_shares * c * (1 - SELL_FEE_RATE - TAX_RATE)
                invested = tranche_unit * len(tranches)
                net_return = proceeds / invested - 1
                trades.append({
                    "entry_date": dates[cycle_entry_idx], "exit_date": dates[i],
                    "net_return": net_return, "holding_days": i - cycle_entry_idx,
                    "regime": cycle_entry_regime, "reason": reason, "n_tranches": len(tranches),
                })
                cash += proceeds
                tranches = []
                anchor_high = None
                tranche_unit = None
                just_exited = True

        if not tranches and not just_exited:
            rh = running_high[i]
            if not np.isnan(rh) and rh > 0:
                drop = (c - rh) / rh
                if drop <= -x_pct:
                    tranche_unit = cash / 3.0
                    shares = tranche_unit / (c * (1 + BUY_FEE_RATE))
                    tranches = [{"price": c, "shares": shares}]
                    anchor_high = rh
                    cash -= tranche_unit
                    cycle_entry_idx = i
                    cycle_entry_regime = regime[i]
        elif len(tranches) == 1 and not just_exited:
            drop2 = (c - anchor_high) / anchor_high
            if drop2 <= -2 * x_pct:
                shares = tranche_unit / (c * (1 + BUY_FEE_RATE))
                tranches.append({"price": c, "shares": shares})
                cash -= tranche_unit
        elif len(tranches) == 2 and not just_exited:
            drop3 = (c - anchor_high) / anchor_high
            if drop3 <= -3 * x_pct:
                shares = tranche_unit / (c * (1 + BUY_FEE_RATE))
                tranches.append({"price": c, "shares": shares})
                cash -= tranche_unit

        mtm = sum(t["shares"] * c for t in tranches) if tranches else 0.0
        equity[i] = cash + mtm

    return trades, equity


def run_mixed(dates, close, rsi, bb_lower, ma100, running_high, regime, x_pct: float) -> Tuple[List[Dict], np.ndarray]:
    n = len(close)
    equity = np.empty(n)
    cash = POSITION_KRW
    mode = None  # None / 'pullback' / 'dip'
    position = None
    tranches: List[Dict] = []
    anchor_high = None
    tranche_unit = None
    cycle_entry_idx = None
    cycle_entry_regime = None
    trades: List[Dict] = []

    for i in range(n):
        c = close[i]
        r = rsi[i]
        just_exited = False

        if mode == "pullback":
            profit_pct = (c - position["entry_price"]) / position["entry_price"]
            reason = _pullback_exit_reason(profit_pct, r)
            if reason:
                proceeds = position["shares"] * c * (1 - SELL_FEE_RATE - TAX_RATE)
                net_return = proceeds / position["capital"] - 1
                trades.append({
                    "entry_date": position["entry_date"], "exit_date": dates[i],
                    "net_return": net_return, "holding_days": i - position["entry_idx"],
                    "regime": position["entry_regime"], "reason": reason, "mode": "pullback",
                })
                cash = proceeds
                position = None
                mode = None
                just_exited = True
        elif mode == "dip":
            avg_cost = _dip_avg_cost(tranches)
            reason = None
            if avg_cost is not None:
                if c <= avg_cost * (1 - 0.20):
                    reason = "SL"
                elif c >= avg_cost * 1.15:
                    reason = "TP"
                elif anchor_high is not None and c >= anchor_high:
                    reason = "RECOVER"
            if reason:
                total_shares = sum(t["shares"] for t in tranches)
                proceeds = total_shares * c * (1 - SELL_FEE_RATE - TAX_RATE)
                invested = tranche_unit * len(tranches)
                net_return = proceeds / invested - 1
                trades.append({
                    "entry_date": dates[cycle_entry_idx], "exit_date": dates[i],
                    "net_return": net_return, "holding_days": i - cycle_entry_idx,
                    "regime": cycle_entry_regime, "reason": reason, "mode": "dip",
                    "n_tranches": len(tranches),
                })
                cash += proceeds
                tranches = []
                anchor_high = None
                tranche_unit = None
                mode = None
                just_exited = True

        if mode is None and not just_exited:
            if regime[i] == "bear":
                rh = running_high[i]
                if not np.isnan(rh) and rh > 0:
                    drop = (c - rh) / rh
                    if drop <= -x_pct:
                        tranche_unit = cash / 3.0
                        shares = tranche_unit / (c * (1 + BUY_FEE_RATE))
                        tranches = [{"price": c, "shares": shares}]
                        anchor_high = rh
                        cash -= tranche_unit
                        cycle_entry_idx = i
                        cycle_entry_regime = regime[i]
                        mode = "dip"
            else:
                if _pullback_entry_signal(r, bb_lower[i], ma100[i], c):
                    shares = cash / (c * (1 + BUY_FEE_RATE))
                    position = {
                        "entry_idx": i, "entry_date": dates[i], "entry_price": c,
                        "shares": shares, "entry_regime": regime[i], "capital": cash,
                    }
                    cash = 0.0
                    mode = "pullback"
        elif mode == "dip" and not just_exited and len(tranches) == 1:
            drop2 = (c - anchor_high) / anchor_high
            if drop2 <= -2 * x_pct:
                shares = tranche_unit / (c * (1 + BUY_FEE_RATE))
                tranches.append({"price": c, "shares": shares})
                cash -= tranche_unit
        elif mode == "dip" and not just_exited and len(tranches) == 2:
            drop3 = (c - anchor_high) / anchor_high
            if drop3 <= -3 * x_pct:
                shares = tranche_unit / (c * (1 + BUY_FEE_RATE))
                tranches.append({"price": c, "shares": shares})
                cash -= tranche_unit

        if mode == "pullback":
            equity[i] = position["shares"] * c
        elif mode == "dip":
            equity[i] = cash + sum(t["shares"] * c for t in tranches)
        else:
            equity[i] = cash

    return trades, equity


def run_trend(dates, close, ma200, regime) -> Tuple[List[Dict], np.ndarray]:
    n = len(close)
    equity = np.empty(n)
    cash = POSITION_KRW
    position = None
    trades: List[Dict] = []
    equity[0] = cash

    for i in range(1, n):
        c = close[i]
        pc = close[i - 1]
        m = ma200[i]
        pm = ma200[i - 1]
        warm = np.isnan(m) or np.isnan(pm)

        if position is None:
            equity[i] = cash
            if not warm and pc <= pm and c > m:
                shares = cash / (c * (1 + BUY_FEE_RATE))
                position = {
                    "entry_idx": i, "entry_date": dates[i], "entry_price": c,
                    "shares": shares, "capital": cash, "entry_regime": regime[i],
                }
                equity[i] = shares * c
                cash = 0.0
        else:
            equity[i] = position["shares"] * c
            if not warm and pc >= pm and c < m:
                proceeds = position["shares"] * c * (1 - SELL_FEE_RATE - TAX_RATE)
                net_return = proceeds / position["capital"] - 1
                trades.append({
                    "entry_date": position["entry_date"], "exit_date": dates[i],
                    "net_return": net_return, "holding_days": i - position["entry_idx"],
                    "regime": position["entry_regime"], "reason": "MA200_DOWN",
                })
                cash = proceeds
                equity[i] = cash
                position = None
    return trades, equity


# ──────────────────────────────────────────────
# 집계 헬퍼
# ──────────────────────────────────────────────


def summarize_equity(dates_ts: pd.DatetimeIndex, equity: np.ndarray) -> Dict:
    if len(equity) < 2 or equity[0] <= 0:
        return dict(total_return_pct=None, cagr_pct=None, mdd_pct=None, sharpe=None, years=None)

    total_days = (dates_ts[-1] - dates_ts[0]).days
    years = total_days / 365.25
    total_return = equity[-1] / equity[0] - 1
    cagr = (equity[-1] / equity[0]) ** (1 / years) - 1 if years > 0 else np.nan

    peak = np.maximum.accumulate(equity)
    dd = np.where(peak > 0, (peak - equity) / peak, 0.0)
    mdd = float(np.max(dd)) * 100

    rets = equity[1:] / equity[:-1] - 1
    ann_vol = float(np.std(rets)) * np.sqrt(252)
    sharpe = cagr / ann_vol if ann_vol > 1e-9 else None

    return dict(
        total_return_pct=total_return * 100,
        cagr_pct=cagr * 100 if not np.isnan(cagr) else None,
        mdd_pct=mdd,
        sharpe=sharpe,
        years=years,
    )


def slice_equity(dates_ts: pd.DatetimeIndex, equity: np.ndarray, start, end):
    mask = np.ones(len(dates_ts), dtype=bool)
    if start is not None:
        mask &= dates_ts >= start
    if end is not None:
        mask &= dates_ts <= end
    if mask.sum() < 2:
        return None, None
    return dates_ts[mask], equity[mask]


def regime_breakdown(dates_ts: pd.DatetimeIndex, equity: np.ndarray, regime: np.ndarray) -> Dict:
    if len(equity) < 2:
        return {}
    rets = equity[1:] / equity[:-1] - 1
    reg = regime[1:]
    out = {}
    for name in ("bull", "bear", "sideways", "unknown"):
        m = reg == name
        n_days = int(m.sum())
        if n_days == 0:
            continue
        total_ret = float(np.prod(1 + rets[m]) - 1) * 100
        avg_ret = float(np.mean(rets[m])) * 100
        out[name] = dict(days=n_days, total_return_pct=total_ret, avg_daily_return_pct=avg_ret)
    return out


def summarize_trades(trades: List[Dict]) -> Dict:
    n = len(trades)
    if n == 0:
        return dict(trades=0, win_rate=None, avg_return_pct=None, avg_holding_days=None)
    rets = [t["net_return"] for t in trades]
    holds = [t["holding_days"] for t in trades]
    wins = sum(1 for r in rets if r > 0)
    return dict(
        trades=n,
        win_rate=wins / n * 100,
        avg_return_pct=float(np.mean(rets)) * 100,
        avg_holding_days=float(np.mean(holds)),
    )


def fmt(v, suffix="", nd=2):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "N/A"
    return f"{v:.{nd}f}{suffix}"


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="주식 LONG 전략 대규모 백테스트 (B&H 벤치마크 비교)")
    parser.add_argument("--start", default="2014-06-01")
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--min-bars", type=int, default=2900)
    parser.add_argument("--symbols", default=None, help="쉼표구분 코드로 유니버스 선정을 대체(디버깅용)")
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    args = parser.parse_args()

    print(f"[INFO] 기간: {args.start} ~ 현재", file=sys.stderr)

    # ---- 유니버스 ----
    if args.symbols:
        codes = [s.strip() for s in args.symbols.split(",") if s.strip()]
        names = {c: c for c in codes}
        print(f"[INFO] --symbols 로 유니버스 대체: {len(codes)}종목", file=sys.stderr)
    else:
        print("[INFO] KOSPI 시총 상위 종목 선정 중 (우선주 제외)...", file=sys.stderr)
        codes, names = select_universe(args.top_n)
        print(f"[INFO] 유니버스 후보: {len(codes)}종목 (시총 상위 {args.top_n}, 우선주 제외)", file=sys.stderr)

    # ---- KOSPI 국면 ----
    print("[INFO] KOSPI(KS11) 조회 중...", file=sys.stderr)
    kospi = fdr.DataReader("KS11", args.start)
    regime_series = bkl.classify_regime(kospi)
    kospi_bnh_return = kospi["Close"].iloc[-1] / kospi["Close"].iloc[0] - 1
    kospi_years = (kospi.index[-1] - kospi.index[0]).days / 365.25
    kospi_cagr = (1 + kospi_bnh_return) ** (1 / kospi_years) - 1

    # ---- 데이터 로드 ----
    symbol_arrays = {}
    skipped_fetch_fail = []
    skipped_short = []
    for i, code in enumerate(codes):
        df = load_symbol(code, args.start)
        if df is None:
            skipped_fetch_fail.append(code)
            continue
        if len(df) < args.min_bars:
            skipped_short.append((code, len(df)))
            continue
        symbol_arrays[code] = prepare_arrays(df, regime_series)
        if (i + 1) % 20 == 0:
            print(f"[INFO] {i + 1}/{len(codes)} 종목 로드 진행...", file=sys.stderr)

    print(
        f"[INFO] 유니버스 확정: {len(symbol_arrays)}/{len(codes)}종목 사용 "
        f"(조회실패 {len(skipped_fetch_fail)}, 상장이력부족 {len(skipped_short)})",
        file=sys.stderr,
    )

    # ---- ETF(KODEX200) 별도 로드 ----
    etf_df = load_symbol(ETF_SYMBOL, args.start)
    etf_arrays = prepare_arrays(etf_df, regime_series) if etf_df is not None else None

    n_ok = len(symbol_arrays)
    if n_ok == 0:
        print("[ERROR] 유효 종목 없음. 종료.", file=sys.stderr)
        sys.exit(1)

    # ---- 전략 실행 ----
    all_symbols_for_run = dict(symbol_arrays)
    if etf_arrays is not None:
        all_symbols_for_run[ETF_SYMBOL] = etf_arrays

    results = {s: {} for s in STRATEGY_ORDER}  # strategy -> symbol -> {trades, equity, dates_ts}

    for idx, (sym, d) in enumerate(all_symbols_for_run.items()):
        dates, close = d["dates"], d["close"]
        dates_ts = d["dates_ts"]
        rsi, bb_lower, ma100, ma200 = d["rsi"], d["bb_lower"], d["ma100"], d["ma200"]
        running_high, regime = d["running_high"], d["regime"]

        t, e = run_bnh(dates, close)
        results["BH"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        t, e = run_pullback(dates, close, rsi, bb_lower, ma100, regime)
        results["PULLBACK"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        t, e = run_dca(dates, close, args.dca_monthly)
        results["DCA"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        t, e = run_dip(dates, close, running_high, regime, 0.05)
        results["DIP5"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        t, e = run_dip(dates, close, running_high, regime, 0.10)
        results["DIP10"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        t, e = run_mixed(dates, close, rsi, bb_lower, ma100, running_high, regime, MIXED_DIP_X)
        results["MIXED"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        t, e = run_trend(dates, close, ma200, regime)
        results["TREND"][sym] = {"trades": t, "equity": e, "dates_ts": dates_ts, "regime": regime}

        if (idx + 1) % 20 == 0:
            print(f"[INFO] 시뮬레이션 {idx + 1}/{len(all_symbols_for_run)} 종목 완료...", file=sys.stderr)

    print("[INFO] 시뮬레이션 완료. 결과 집계 중...", file=sys.stderr)

    # ──────────────────────────────────────────
    # 집계: 전략별 심볼별 지표 (ETF 제외한 유니버스만 평균 집계 대상)
    # ──────────────────────────────────────────
    univ_symbols = list(symbol_arrays.keys())

    per_symbol_metrics = {s: {} for s in STRATEGY_ORDER}
    for strat in STRATEGY_ORDER:
        for sym in univ_symbols:
            r = results[strat][sym]
            per_symbol_metrics[strat][sym] = summarize_equity(r["dates_ts"], r["equity"])

    def agg_metric(strat, key):
        vals = [per_symbol_metrics[strat][s][key] for s in univ_symbols if per_symbol_metrics[strat][s][key] is not None]
        return float(np.mean(vals)) if vals else None

    def agg_metric_list(strat, key):
        return [(s, per_symbol_metrics[strat][s][key]) for s in univ_symbols if per_symbol_metrics[strat][s][key] is not None]

    pooled_trade_summary = {}
    for strat in STRATEGY_ORDER:
        all_trades = []
        for sym in univ_symbols:
            all_trades.extend(results[strat][sym]["trades"])
        pooled_trade_summary[strat] = summarize_trades(all_trades)

    # ──────────────────────────────────────────
    # 출력 0: 헤더
    # ──────────────────────────────────────────
    print("=" * 110)
    print("주식 LONG 트랙 전략 대규모 백테스트 (B&H 벤치마크 비교)")
    print("=" * 110)
    print(f"기간: {args.start} ~ 현재")
    print(f"유니버스: KOSPI 시총 상위 {args.top_n}종목 중 우선주 제외 후보 {len(codes)}종목")
    print(f"  -> 사용 가능: {n_ok}종목 (min_bars={args.min_bars})")
    print(f"  -> 조회 실패로 스킵: {len(skipped_fetch_fail)}종목  {skipped_fetch_fail if skipped_fetch_fail else ''}")
    print(f"  -> 상장이력 부족(< {args.min_bars}봉)으로 스킵: {len(skipped_short)}종목")
    for code, nbars in sorted(skipped_short, key=lambda x: x[1]):
        print(f"       {code}({names.get(code, code)}): {nbars}봉")
    print(f"별도 비교 ETF: {ETF_SYMBOL}({ETF_NAME}) - {'로드성공' if etf_arrays else '로드실패'}")
    print()
    print("[검증] KOSPI(KS11) 지수 자체 단순보유 수익률(상식성 대조용):")
    print(f"  총수익 {kospi_bnh_return*100:.2f}%  CAGR {kospi_cagr*100:.2f}%  기간 {kospi_years:.1f}년")
    print()

    # ──────────────────────────────────────────
    # 출력 1: 전략별 종합표
    # ──────────────────────────────────────────
    print("-" * 110)
    print("[출력1] 전략별 종합표 (유니버스 심볼별 지표 평균 집계, 거래통계는 전 심볼 풀링)")
    print("-" * 110)
    header = f"{'전략':<32} {'총수익%':>9} {'CAGR%':>8} {'MDD%':>8} {'샤프':>7} {'거래수':>7} {'승률%':>7} {'평균보유일':>9}"
    print(header)
    print("-" * len(header))
    for strat in STRATEGY_ORDER:
        tr = agg_metric(strat, "total_return_pct")
        cagr = agg_metric(strat, "cagr_pct")
        mdd = agg_metric(strat, "mdd_pct")
        sharpe_vals = [per_symbol_metrics[strat][s]["sharpe"] for s in univ_symbols if per_symbol_metrics[strat][s]["sharpe"] is not None]
        sharpe = float(np.mean(sharpe_vals)) if sharpe_vals else None
        pt = pooled_trade_summary[strat]
        print(
            f"{STRATEGY_LABELS[strat]:<32} {fmt(tr):>9} {fmt(cagr):>8} {fmt(mdd):>8} {fmt(sharpe, nd=2):>7} "
            f"{pt['trades']:>7} {fmt(pt['win_rate']):>7} {fmt(pt['avg_holding_days'], nd=1):>9}"
        )
    print()
    if etf_arrays is not None:
        print(f"[참고] {ETF_NAME}({ETF_SYMBOL}) 개별 성적 (유니버스 평균에 미포함, 지수 추종 참고용):")
        for strat in STRATEGY_ORDER:
            e = summarize_equity(results[strat][ETF_SYMBOL]["dates_ts"], results[strat][ETF_SYMBOL]["equity"])
            print(f"  {STRATEGY_LABELS[strat]:<32} 총수익={fmt(e['total_return_pct'])}%  CAGR={fmt(e['cagr_pct'])}%  MDD={fmt(e['mdd_pct'])}%")
    print()

    # ──────────────────────────────────────────
    # 출력 2: B&H 대비 초과수익
    # ──────────────────────────────────────────
    print("-" * 110)
    print("[출력2] B&H 대비 초과수익 (심볼별 페어 비교: 전략CAGR - 해당 심볼 B&H CAGR)")
    print("-" * 110)
    bh_cagr_by_symbol = {s: per_symbol_metrics["BH"][s]["cagr_pct"] for s in univ_symbols}
    for strat in STRATEGY_ORDER:
        if strat == "BH":
            continue
        diffs = []
        beat = 0
        cnt = 0
        for s in univ_symbols:
            c1 = per_symbol_metrics[strat][s]["cagr_pct"]
            c0 = bh_cagr_by_symbol[s]
            if c1 is None or c0 is None:
                continue
            cnt += 1
            diffs.append(c1 - c0)
            if c1 > c0:
                beat += 1
        avg_excess = float(np.mean(diffs)) if diffs else None
        beat_pct = beat / cnt * 100 if cnt else None
        verdict = "B&H 우위" if (avg_excess is not None and avg_excess > 0) else "B&H 열위"
        print(
            f"  {STRATEGY_LABELS[strat]:<32} 평균초과CAGR={fmt(avg_excess)}%p  "
            f"B&H를 이긴 종목비율={fmt(beat_pct)}%  판정={verdict}"
        )
    print()

    # ──────────────────────────────────────────
    # 출력 3: 국면별 성적
    # ──────────────────────────────────────────
    print("-" * 110)
    print("[출력3] 국면별 성적 (KOSPI 종가 vs MA200: >=1.02 상승 / <=0.98 하락 / 그외 횡보)")
    print("-" * 110)
    for strat in STRATEGY_ORDER:
        print(f"\n  {STRATEGY_LABELS[strat]}")
        agg = {"bull": [], "bear": [], "sideways": [], "unknown": []}
        for sym in univ_symbols:
            r = results[strat][sym]
            bd = regime_breakdown(r["dates_ts"], r["equity"], r["regime"])
            for name, v in bd.items():
                agg[name].append(v["total_return_pct"])
        for name, label in (("bull", "상승"), ("bear", "하락"), ("sideways", "횡보"), ("unknown", "미분류")):
            vals = agg[name]
            if not vals:
                continue
            print(f"    {label:<6} 평균 누적수익(심볼평균)={fmt(float(np.mean(vals)))}%  (n={len(vals)}종목)")
    print()

    # ──────────────────────────────────────────
    # 출력 4: 기간분할
    # ──────────────────────────────────────────
    print("-" * 110)
    print("[출력4] 기간분할 (2014~2020 / 2021~현재) — 전체 시뮬레이션 자본곡선을 구간별로 슬라이스")
    print("-" * 110)
    for label, start, end in PERIOD_SPLITS:
        print(f"\n  === {label} ===")
        print(f"  {'전략':<32} {'CAGR%':>8} {'MDD%':>8} {'B&H대비초과CAGR%p':>18}")
        bh_period_cagr = {}
        for sym in univ_symbols:
            r = results["BH"][sym]
            dts, eq = slice_equity(r["dates_ts"], r["equity"], start, end)
            if dts is None:
                continue
            bh_period_cagr[sym] = summarize_equity(dts, eq)["cagr_pct"]
        for strat in STRATEGY_ORDER:
            cagrs = []
            mdds = []
            excesses = []
            for sym in univ_symbols:
                r = results[strat][sym]
                dts, eq = slice_equity(r["dates_ts"], r["equity"], start, end)
                if dts is None:
                    continue
                sm = summarize_equity(dts, eq)
                if sm["cagr_pct"] is not None:
                    cagrs.append(sm["cagr_pct"])
                    if strat != "BH" and sym in bh_period_cagr and bh_period_cagr[sym] is not None:
                        excesses.append(sm["cagr_pct"] - bh_period_cagr[sym])
                if sm["mdd_pct"] is not None:
                    mdds.append(sm["mdd_pct"])
            cagr_avg = float(np.mean(cagrs)) if cagrs else None
            mdd_avg = float(np.mean(mdds)) if mdds else None
            excess_avg = float(np.mean(excesses)) if excesses else None
            print(f"  {STRATEGY_LABELS[strat]:<32} {fmt(cagr_avg):>8} {fmt(mdd_avg):>8} {fmt(excess_avg):>18}")
    print()

    # ──────────────────────────────────────────
    # 출력 5: 종목 분산
    # ──────────────────────────────────────────
    print("-" * 110)
    print("[출력5] 종목 분산 (전략별 CAGR% 기준 상위5/하위5, 특정종목 지배력 점검)")
    print("-" * 110)
    for strat in STRATEGY_ORDER:
        pairs = agg_metric_list(strat, "cagr_pct")
        if not pairs:
            continue
        pairs_sorted = sorted(pairs, key=lambda kv: kv[1], reverse=True)
        top5 = pairs_sorted[:5]
        bottom5 = pairs_sorted[-5:]
        mean_all = float(np.mean([v for _, v in pairs]))
        mean_excl_top1 = float(np.mean([v for _, v in pairs if _ != pairs_sorted[0][0]])) if len(pairs) > 1 else None
        print(f"\n  {STRATEGY_LABELS[strat]}")
        print(f"    상위5: " + ", ".join(f"{names.get(s, s)}({s}) {v:+.1f}%" for s, v in top5))
        print(f"    하위5: " + ", ".join(f"{names.get(s, s)}({s}) {v:+.1f}%" for s, v in bottom5))
        print(
            f"    전체평균 CAGR={mean_all:+.2f}%  vs  1위종목 제외 평균={fmt(mean_excl_top1)}%  "
            f"(차이 {fmt(mean_all - mean_excl_top1 if mean_excl_top1 is not None else None)}%p, 클수록 특정종목 의존)"
        )
    print()

    # ──────────────────────────────────────────
    # 출력 6: 북극성 판정 (MDD 15% 이내)
    # ──────────────────────────────────────────
    print("-" * 110)
    print(f"[출력6] 북극성 판정: 유니버스 평균 MDD가 {NORTH_STAR_MDD_LIMIT:.0f}% 이내인가")
    print("-" * 110)
    for strat in STRATEGY_ORDER:
        mdd_avg = agg_metric(strat, "mdd_pct")
        mdd_list = [v for _, v in agg_metric_list(strat, "mdd_pct")]
        pct_within = (sum(1 for v in mdd_list if v <= NORTH_STAR_MDD_LIMIT) / len(mdd_list) * 100) if mdd_list else None
        verdict = "PASS" if (mdd_avg is not None and mdd_avg <= NORTH_STAR_MDD_LIMIT) else "FAIL"
        print(
            f"  {STRATEGY_LABELS[strat]:<32} 평균MDD={fmt(mdd_avg)}%  "
            f"개별종목 15%이내 비율={fmt(pct_within)}%  판정={verdict}"
        )
    print()
    print("=" * 110)


if __name__ == "__main__":
    main()
