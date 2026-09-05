# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_trend_optimize.py

r"""
추세추종(MA 상향돌파 매수/하향이탈 매도) 전략 파라미터 최적화 + 강건성 검증.

배경 (scripts/backtest_long_strategies.py + scripts/backtest_long_crisis.py 결과):
    전략              CAGR(12년) CAGR(31년,KOSPI) 포트MDD
    B&H                10.66%     6.64%           51.77%
    눌림목(현행)         0.99%     0.86%            4.88%
    DCA                 9.97%     5.63%           53.43%
    하락분할 5/10%       7.26/6.81% 4.00/4.36%     44/38%
    혼합                 4.38%    -0.36%           40.48%
    추세추종 MA200       5.57%     6.99%           36.10%
  -> 추세추종이 유일하게 31년(KOSPI)에서 B&H를 상회, 4대 위기(IMF/닷컴/금융위기/
     코로나) 전부에서 MDD·회복기간 우위. 그런데 파라미터(MA기간=200 고정, 확인
     필터 없음, 손절 없음)를 한 번도 스윕해본 적이 없어 이 스크립트로 검증한다.

의존성: FinanceDataReader (venv 설치됨, 백테스트 전용).
제거법: `venv/bin/pip uninstall finance-datareader` (프로덕션 코드는 이 패키지에
의존하지 않음 — src/ 하위 어디에서도 import 되지 않음, 백테스트 스크립트 전용).

읽기 전용: 파일 쓰기 없음. 표준출력(결과표)/표준에러(진행상황)만 사용.

─────────────────────────────────────────────────────────────
재사용 (신규 구현 없이 기존 스크립트에서 그대로 import)
─────────────────────────────────────────────────────────────
  scripts/backtest_long_strategies.py (bls):
    - select_universe() / load_symbol() / prepare_arrays()  : 유니버스 선정,
      종목 데이터 로드, RSI/BB/MA100/MA200/러닝하이/국면 배열 준비
    - run_bnh() / run_pullback()                             : B&H, 눌림목(현행)
      전략 시뮬레이션 그대로 재사용 (분석C/D의 비교 대상 4개 전략 중 2개)
    - summarize_equity() / slice_equity() / summarize_trades() / fmt()
    - 상수: BUY_FEE_RATE/SELL_FEE_RATE/TAX_RATE/POSITION_KRW/NORTH_STAR_MDD_LIMIT
    - bls.bkl (=backtest_kis_long 모듈) 경유 classify_regime()
  scripts/backtest_long_crisis.py (blc):
    - build_portfolio_equity() : 여러 심볼 자본곡선을 outer-join 합산해 단일
      포트폴리오 자본곡선을 만드는 함수 — 분석A의 "74종목 포트폴리오 MDD",
      분석C의 "전략별 12년 포트폴리오 곡선", 분석D의 "10종목 무작위 포트폴리오"
      모두 이 함수 하나로 처리(포트폴리오 합산 로직 중복 구현 안 함)
    - compute_drawdown_episode() / crisis_mask_for_dates() / CRISIS_PERIODS
      : 분석B의 4대 위기(IMF/닷컴/금융위기/코로나) 구간 정의와 구간별
      MDD·회복기간 계산 그대로 재사용

이 스크립트에서 새로 구현한 것 (중복 아님, 신규 로직 — 기존 스크립트엔 없음)
─────────────────────────────────────────────────────────────
  - compute_ma_set()      : MA 기간 스윕(60/100/150/200/250)을 위한 범용 롤링평균
    계산. bkl.compute_indicators()가 MA60/MA100을, bls.prepare_arrays()가 MA200을
    이미 계산하지만 각각 다른 소스에 흩어져 있고 150/250은 어디에도 없어(이번
    스윕 전용 신규 기간), 5개 기간을 "동일한 한 함수"로 균일하게 계산한다
    (MA60/100/200 재계산은 기존 것과 공식이 동일함을 확인함 — rolling(N).mean()
    한 줄, 중복이라기보다 5개 기간을 한 인터페이스로 통일하기 위한 것).
  - run_trend_param()     : MA기간·확인필터(즉시/2일연속/3일연속)·손절유무를
    파라미터로 받는 범용 추세추종 시뮬레이터. bls.run_trend()(MA200 고정,
    확인필터 없음, 손절 없음)의 파라미터화 버전 — bls.run_trend()를 호출하지
    않고 새로 작성했지만, 기본값(period=200, confirm=1, stop_loss=None)일 때
    "정확히 동일한 크로스오버 조건"이 되도록 스트릭(streak) 기반으로 설계함
    (아래 "확인 필터 정의"와 "MA200 기본값 수학적 동치 증명" 참조). 스크립트
    실행 시 [검증] 섹션에서 실제로 bls.run_trend()와 동일 유니버스에 대해 직접
    비교해 수치가 일치하는지 확인한다.
  - analysis A/B/C/D 각각의 집계·롤링윈도우·무작위 서브포트폴리오 로직

확인 필터 정의 (문서화된 가정 — 스펙에 "진입"만 언급되나 "휩소 방지"라는 취지상
매도(하향이탈)에도 대칭 적용함, 미적용시 손절 없이 위아래로 휩쏘일 위험이 큼):
  - confirm_days=1(즉시진입): 종가가 MA를 상향/하향 돌파한 "당일" 매매.
    bls.run_trend()의 "pc<=pm and c>m"(매수)/"pc>=pm and c<m"(매도) 크로스오버
    조건과 수학적으로 동치. 증명: "연속 스트릭"이 0에서 1로 바뀌는 날 =
    "어제는 위/아래가 아니었는데 오늘 위/아래로 바뀐 날" = 크로스오버 그 자체.
  - confirm_days=2/3: 종가가 MA 위(또는 아래)에서 N일 "연속 유지"된 날(=스트릭이
    N에 "정확히" 도달한 날, ">="가 아니라 "=="로 판정 — 이유는 아래 참조)에
    매매. 스트릭 자체는 "오늘 MA가 유효한가"만으로 매일 갱신하되(전일 MA
    유효 여부와 무관), 진입/청산 "판정"은 bls.run_trend()와 동일하게 전일 MA도
    유효해야만(warm=False) 수행한다 — 그래야 워밍업 직후 첫 유효일에 이미
    종가가 MA 위/아래인 우연을 크로스오버로 오판하지 않는다.
    스트릭 판정에 ">="가 아니라 "=="를 쓰는 이유(1차 구현 버그, 실측으로 발견
    후 수정): ">="를 쓰면 스트릭이 이미 문턱을 넘어 계속 유지되는 동안(예:
    워밍업 경계일처럼 판정이 한 번 건너뛰어진 직후, 또는 손절로 청산된 뒤
    가격이 여전히 MA 위에 머물러 있는 동안) 포지션이 없는 매일 신호가 반복
    재트리거돼 confirm_days=1일 때 bls.run_trend()와 수치가 어긋남을 실측
    확인함(교차검증 표에서 12년 9.54%(구) vs 9.41%(신) 등 0.1%p대 불일치로
    드러남). "=="로 바꾸면 "그 문턱에 막 도달한 단 하루"만 신호가 나
    confirm_days=1에서 정확히 동치가 되고, 부수효과로 "손절 이후 스트릭이
    이미 문턱을 넘어 있으면 다음날 즉시 재진입"하는 인위적 휩소도 사라진다
    (재진입하려면 가격이 실제로 MA 아래로 갔다가 다시 confirm_days일 연속
    돌파해야 함 — 실거래 관점에서도 이쪽이 맞는 동작).
  - 손절 병용(-10%): MA 신호와 무관하게 진입가 대비 -10% 도달 시 즉시 매도(둘 다
    같은 날 조건을 만족하면 손절을 우선 적용).

분석A 최적조합 선정 기준 (문서화된 가정): KOSPI 31년 CAGR 내림차순 1위.
(근거: 위 배경표에서 "12년보다 31년이 신뢰도 높은 검증"이라는 점이 이미 프로젝트
결론으로 확정돼 있음 — 12년엔 코로나 폭락만 있고 IMF/닷컴/금융위기가 없음).
분석B/C/D의 "추세추종(최적조합)"은 전부 이 1위 조합을 가리킨다.

분석C 대상 자본곡선 (문서화된 가정): "74종목×12년 유니버스를 74종목 동일가중
포트폴리오로 합산한 단일 자본곡선"(blc.build_portfolio_equity 재사용) 위에서
시작일을 슬라이드한다 — 개별 종목이 아니라 "포트폴리오 전체의 시작시점 운"을
묻는 질문이기 때문(종목 선택 민감도는 분석D가 별도로 다룸). 보유기간 1/3/5년은
거래일이 아니라 "달력 기준 N년 후 최초 거래일"(pd.DateOffset(years=N) 이후
첫 데이터)로 정의 — 윤년 등에 의한 며칠 오차는 CAGR 연율화 시 실제 경과일수를
그대로 쓰므로(첫날/마지막날 실제 날짜 차이) 왜곡 없음. look-ahead 아님(전부
이미 확정된 과거 구간을 사후에 슬라이스).

분석D 대상 자본곡선: 74종목 중 무작위 10종목(중복없이)을 뽑아 blc.build_
portfolio_equity로 합산 — "이미 시뮬레이션된 종목별 자본곡선을 재집계"만 하므로
재시뮬레이션 없음(빠름). 난수: numpy.random.default_rng(seed)를 1회 생성해
200회 반복 내내 순차 소비(재현 가능, --seed로 고정 가능).

분석C/D 공통 비교 대상 4개 전략: B&H / 추세추종(분석A 최적조합) / 추세추종
MA200 기본(확인필터없음·손절없음, 즉 기존 결과와 동일 정의) / 눌림목(현행).

CLI:
  python scripts/backtest_trend_optimize.py
      [--start 2014-06-01] [--top-n 100] [--min-bars 2900]
      [--symbols 005930,000660,...] [--index-start 1995-01-01]
      [--analysis-d-reps 200] [--seed 42]
"""

import argparse
import os
import sys
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, SCRIPTS_DIR)

import backtest_long_strategies as bls  # noqa: E402  (재사용: 유니버스/전략시뮬/집계)
import backtest_long_crisis as blc  # noqa: E402  (재사용: 포트폴리오 합산/위기구간)
import FinanceDataReader as fdr  # noqa: E402

# ──────────────────────────────────────────────
# 재사용 상수
# ──────────────────────────────────────────────

BUY_FEE_RATE = bls.BUY_FEE_RATE
SELL_FEE_RATE = bls.SELL_FEE_RATE
TAX_RATE = bls.TAX_RATE
POSITION_KRW = bls.POSITION_KRW
NORTH_STAR_MDD_LIMIT = bls.NORTH_STAR_MDD_LIMIT
fmt = bls.fmt
CRISIS_PERIODS = blc.CRISIS_PERIODS
INDEX_SYMBOL = blc.INDEX_SYMBOL

# ──────────────────────────────────────────────
# 스윕 파라미터
# ──────────────────────────────────────────────

MA_PERIODS = [60, 100, 150, 200, 250]
CONFIRM_DAYS_OPTIONS = [1, 2, 3]
CONFIRM_LABELS = {1: "즉시진입", 2: "2일연속확인", 3: "3일연속확인"}
STOPLOSS_OPTIONS = [None, 0.10]
STOPLOSS_LABELS = {None: "손절없음", 0.10: "-10%손절"}

ALL_COMBOS: List[Tuple[int, int, Optional[float]]] = [
    (ma, cf, sl) for ma in MA_PERIODS for cf in CONFIRM_DAYS_OPTIONS for sl in STOPLOSS_OPTIONS
]

HOLDING_YEARS_OPTIONS = [1, 3, 5]
STEP_TRADING_DAYS = 20

ANALYSIS_D_N_SYMBOLS = 10
ANALYSIS_D_REPS_DEFAULT = 200


def combo_key(ma: int, cf: int, sl: Optional[float]) -> str:
    sl_s = "SL10" if sl else "SLNONE"
    return f"MA{ma}_C{cf}_{sl_s}"


def combo_label(ma: int, cf: int, sl: Optional[float]) -> str:
    return f"MA{ma}/{CONFIRM_LABELS[cf]}/{STOPLOSS_LABELS[sl]}"


# ──────────────────────────────────────────────
# 신규: MA 세트 계산 + 파라미터화 추세추종 시뮬레이터
# ──────────────────────────────────────────────


def compute_ma_set(close_s: pd.Series, periods: List[int]) -> Dict[int, np.ndarray]:
    """5개 MA 기간을 동일한 방식(rolling(N).mean())으로 균일 계산.

    bkl.compute_indicators()의 MA60/MA100, bls.prepare_arrays()의 MA200과 공식은
    동일하지만(둘 다 rolling(N).mean()), 150/250은 기존 어디에도 없고 5개를 한
    인터페이스로 다뤄야 이후 로직이 단순해져 여기서 통일 계산한다.
    """
    return {p: close_s.rolling(window=p).mean().to_numpy() for p in periods}


def run_trend_param(
    dates: np.ndarray,
    close: np.ndarray,
    ma: np.ndarray,
    regime: np.ndarray,
    confirm_days: int,
    stop_loss_pct: Optional[float],
) -> Tuple[List[Dict], np.ndarray]:
    """파라미터화 추세추종: MA 상향돌파(N일 연속 확인) 매수 / 하향이탈(N일 연속 확인)
    매도, 손절(-stop_loss_pct) 병용 옵션.

    confirm_days=1, stop_loss_pct=None 이면 bls.run_trend()과 수학적으로 동치
    (모듈 docstring의 "확인 필터 정의" 증명 참조, main()의 [검증] 섹션에서
    실측 비교).
    """
    n = len(close)
    equity = np.empty(n)
    cash = POSITION_KRW
    position = None
    trades: List[Dict] = []
    equity[0] = cash

    above_streak = 0
    below_streak = 0

    for i in range(1, n):
        c = close[i]
        m = ma[i]
        pm = ma[i - 1]
        warm = np.isnan(m) or np.isnan(pm)

        # 스트릭은 "오늘 MA 자체가 유효한가"만으로 갱신한다(전일 MA 유효 여부와
        # 무관) — 전일 비교가 불가능(warm)해도 오늘 이미 MA 위/아래인 사실 자체는
        # 실재하므로 streak에 반영해야 한다. 워밍업 직후 첫 유효일에 이미 종가가
        # MA 위/아래인 경우를 "크로스오버"로 오판하지 않도록, 진입/청산 판정은
        # 아래에서 별도로 warm 게이트(pm도 유효해야 함)를 통과해야만 수행한다.
        if np.isnan(m):
            above_streak = 0
            below_streak = 0
        elif c > m:
            above_streak += 1
            below_streak = 0
        elif c < m:
            below_streak += 1
            above_streak = 0
        else:
            above_streak = 0
            below_streak = 0

        if position is None:
            equity[i] = cash
            # "=="(초과 아님)를 쓰는 이유: 스트릭이 이미 문턱을 넘어선 채 유지되는
            # 동안(포지션 None 상태가 지속되는 동안) 매일 재트리거되면 안 되고,
            # "그 문턱에 막 도달한 날" 단 하루만 신호가 나야 confirm_days=1일 때
            # bls.run_trend()의 크로스오버 조건(pc<=pm and c>m)과 수학적으로
            # 동치가 된다(모듈 docstring "확인 필터 정의" 참조, [검증] 섹션에서
            # 실측 확인). ">="였다면 워밍업 경계일처럼 전일 비교가 불가능했던
            # 날 이후 스트릭이 조용히 문턱을 넘어가버려 있지도 않은 크로스오버를
            # 계속 신호로 오인하는 버그가 있었음(1차 구현에서 실측으로 발견).
            if not warm and above_streak == confirm_days:
                shares = cash / (c * (1 + BUY_FEE_RATE))
                position = {
                    "entry_idx": i, "entry_date": dates[i], "entry_price": c,
                    "shares": shares, "capital": cash, "entry_regime": regime[i],
                }
                equity[i] = shares * c
                cash = 0.0
        else:
            equity[i] = position["shares"] * c
            profit_pct = (c - position["entry_price"]) / position["entry_price"]
            reason = None
            if stop_loss_pct is not None and profit_pct <= -stop_loss_pct:
                reason = "SL"
            elif not warm and below_streak == confirm_days:
                reason = "MA_DOWN"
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

    return trades, equity


def prepare_ma_set_for_symbol(df: pd.DataFrame, periods: List[int]) -> Dict[int, np.ndarray]:
    close_s = df["Close"].astype(float).ffill()
    return compute_ma_set(close_s, periods)


def turnover_per_year(n_trades: int, years: Optional[float]) -> Optional[float]:
    if years is None or years <= 0:
        return None
    return n_trades / years


# ──────────────────────────────────────────────
# 유니버스/지수 데이터 로드 (bls 함수 재사용, MA셋만 추가)
# ──────────────────────────────────────────────


def load_universe(args) -> Tuple[Dict[str, Dict], List[str], Dict[str, str], List[str], List[Tuple[str, int]]]:
    if args.symbols:
        codes = [s.strip() for s in args.symbols.split(",") if s.strip()]
        names = {c: c for c in codes}
        print(f"[INFO] --symbols 로 유니버스 대체: {len(codes)}종목", file=sys.stderr)
    else:
        print("[INFO] KOSPI 시총 상위 종목 선정 중 (우선주 제외)...", file=sys.stderr)
        codes, names = bls.select_universe(args.top_n)
        print(f"[INFO] 유니버스 후보: {len(codes)}종목 (시총 상위 {args.top_n}, 우선주 제외)", file=sys.stderr)

    print("[INFO] KOSPI(KS11, 유니버스 국면분류용) 조회 중...", file=sys.stderr)
    kospi_for_regime = fdr.DataReader(INDEX_SYMBOL, args.start)
    regime_series = bls.bkl.classify_regime(kospi_for_regime)

    symbol_arrays: Dict[str, Dict] = {}
    skipped_fetch_fail: List[str] = []
    skipped_short: List[Tuple[str, int]] = []
    for i, code in enumerate(codes):
        df = bls.load_symbol(code, args.start)
        if df is None:
            skipped_fetch_fail.append(code)
            continue
        if len(df) < args.min_bars:
            skipped_short.append((code, len(df)))
            continue
        d = bls.prepare_arrays(df, regime_series)
        d["ma_set"] = prepare_ma_set_for_symbol(df, MA_PERIODS)
        symbol_arrays[code] = d
        if (i + 1) % 20 == 0:
            print(f"[INFO] {i + 1}/{len(codes)} 종목 로드 진행...", file=sys.stderr)

    print(
        f"[INFO] 유니버스 확정: {len(symbol_arrays)}/{len(codes)}종목 사용 "
        f"(조회실패 {len(skipped_fetch_fail)}, 상장이력부족 {len(skipped_short)})",
        file=sys.stderr,
    )
    return symbol_arrays, codes, names, skipped_fetch_fail, skipped_short


def load_kospi31(index_start: str) -> Dict:
    print(f"[INFO] KOSPI 지수({INDEX_SYMBOL}) 31년 조회 중 (start={index_start})...", file=sys.stderr)
    kospi = fdr.DataReader(INDEX_SYMBOL, index_start)
    print(f"[INFO] 지수 데이터 {len(kospi)}봉 확보 ({kospi.index[0].date()} ~ {kospi.index[-1].date()})", file=sys.stderr)
    regime_series = bls.bkl.classify_regime(kospi)
    d = bls.prepare_arrays(kospi, regime_series)
    d["ma_set"] = prepare_ma_set_for_symbol(kospi, MA_PERIODS)
    return d


# ──────────────────────────────────────────────
# 분석A: 파라미터 스윕
# ──────────────────────────────────────────────


def run_all_combos_for_series(d: Dict) -> Dict[str, Tuple[List[Dict], np.ndarray]]:
    """한 심볼(또는 지수)에 대해 ALL_COMBOS 30개를 전부 실행."""
    dates, close, regime = d["dates"], d["close"], d["regime"]
    ma_set = d["ma_set"]
    out = {}
    for ma, cf, sl in ALL_COMBOS:
        key = combo_key(ma, cf, sl)
        out[key] = run_trend_param(dates, close, ma_set[ma], regime, cf, sl)
    return out


def aggregate_combo_universe(
    symbol_arrays: Dict[str, Dict],
    combo_results: Dict[str, Dict[str, Tuple[List[Dict], np.ndarray]]],
) -> Dict[str, Dict]:
    """콤보별 74종목 집계: 심볼평균 CAGR/MDD/샤프 + 포트폴리오 합산 CAGR/MDD/샤프 +
    풀링 거래통계 + 평균 연간회전율."""
    univ_symbols = list(symbol_arrays.keys())
    out = {}
    for ma, cf, sl in ALL_COMBOS:
        key = combo_key(ma, cf, sl)
        cagrs, mdds, sharpes, turnovers = [], [], [], []
        all_trades: List[Dict] = []
        sym_equities = {}
        for sym in univ_symbols:
            trades, equity = combo_results[key][sym]
            dts = symbol_arrays[sym]["dates_ts"]
            sm = bls.summarize_equity(dts, equity)
            if sm["cagr_pct"] is not None:
                cagrs.append(sm["cagr_pct"])
            if sm["mdd_pct"] is not None:
                mdds.append(sm["mdd_pct"])
            if sm["sharpe"] is not None:
                sharpes.append(sm["sharpe"])
            tpy = turnover_per_year(len(trades), sm["years"])
            if tpy is not None:
                turnovers.append(tpy)
            all_trades.extend(trades)
            sym_equities[sym] = (dts, equity)

        p_dates, p_equity = blc.build_portfolio_equity(sym_equities)
        port_sm = bls.summarize_equity(p_dates, p_equity) if p_dates is not None else dict(
            cagr_pct=None, mdd_pct=None, sharpe=None
        )
        trade_sm = bls.summarize_trades(all_trades)

        out[key] = dict(
            ma=ma, confirm=cf, sl=sl,
            sym_cagr_avg=float(np.mean(cagrs)) if cagrs else None,
            sym_mdd_avg=float(np.mean(mdds)) if mdds else None,
            sym_sharpe_avg=float(np.mean(sharpes)) if sharpes else None,
            port_cagr=port_sm["cagr_pct"], port_mdd=port_sm["mdd_pct"], port_sharpe=port_sm["sharpe"],
            trades=trade_sm["trades"], win_rate=trade_sm["win_rate"], avg_holding_days=trade_sm["avg_holding_days"],
            avg_turnover_per_year=float(np.mean(turnovers)) if turnovers else None,
        )
    return out


def aggregate_combo_index(
    idx: Dict, combo_results: Dict[str, Tuple[List[Dict], np.ndarray]]
) -> Dict[str, Dict]:
    """콤보별 KOSPI31년 지수(단일 시계열) 집계."""
    out = {}
    dts = idx["dates_ts"]
    for ma, cf, sl in ALL_COMBOS:
        key = combo_key(ma, cf, sl)
        trades, equity = combo_results[key]
        sm = bls.summarize_equity(dts, equity)
        trade_sm = bls.summarize_trades(trades)
        tpy = turnover_per_year(len(trades), sm["years"])
        out[key] = dict(
            ma=ma, confirm=cf, sl=sl,
            cagr=sm["cagr_pct"], mdd=sm["mdd_pct"], sharpe=sm["sharpe"],
            trades=trade_sm["trades"], win_rate=trade_sm["win_rate"], avg_holding_days=trade_sm["avg_holding_days"],
            turnover_per_year=tpy,
        )
    return out


def print_combo_table_universe(agg: Dict[str, Dict], title: str) -> None:
    print("-" * 130)
    print(title)
    print("-" * 130)
    header = (
        f"{'조합':<26} {'심볼CAGR%':>9} {'포트CAGR%':>9} {'포트MDD%':>9} {'포트샤프':>8} "
        f"{'거래수':>7} {'승률%':>7} {'평균보유일':>9} {'연간회전율':>9}"
    )
    print(header)
    print("-" * len(header))
    rows = sorted(agg.items(), key=lambda kv: (kv[1]["port_cagr"] is None, -(kv[1]["port_cagr"] or -999)))
    for key, v in rows:
        label = combo_label(v["ma"], v["confirm"], v["sl"])
        print(
            f"{label:<26} {fmt(v['sym_cagr_avg']):>9} {fmt(v['port_cagr']):>9} {fmt(v['port_mdd']):>9} "
            f"{fmt(v['port_sharpe'], nd=2):>8} {v['trades']:>7} {fmt(v['win_rate']):>7} "
            f"{fmt(v['avg_holding_days'], nd=1):>9} {fmt(v['avg_turnover_per_year'], nd=2):>9}"
        )
    print()


def print_combo_table_index(agg: Dict[str, Dict], title: str) -> None:
    print("-" * 130)
    print(title)
    print("-" * 130)
    header = (
        f"{'조합':<26} {'CAGR%':>8} {'MDD%':>8} {'샤프':>7} {'거래수':>7} {'승률%':>7} "
        f"{'평균보유일':>9} {'연간회전율':>9}"
    )
    print(header)
    print("-" * len(header))
    rows = sorted(agg.items(), key=lambda kv: (kv[1]["cagr"] is None, -(kv[1]["cagr"] or -999)))
    for key, v in rows:
        label = combo_label(v["ma"], v["confirm"], v["sl"])
        print(
            f"{label:<26} {fmt(v['cagr']):>8} {fmt(v['mdd']):>8} {fmt(v['sharpe'], nd=2):>7} "
            f"{v['trades']:>7} {fmt(v['win_rate']):>7} {fmt(v['avg_holding_days'], nd=1):>9} "
            f"{fmt(v['turnover_per_year'], nd=2):>9}"
        )
    print()


# ──────────────────────────────────────────────
# 분석B: 상위5 조합 위기구간 검증
# ──────────────────────────────────────────────


def analysis_b_crisis(
    idx: Dict,
    combo_results_idx: Dict[str, Tuple[List[Dict], np.ndarray]],
    top5_keys: List[str],
    bh_idx_equity: np.ndarray,
    label_map: Dict[str, str],
) -> None:
    print("=" * 130)
    print("[분석B] 분석A 상위5 조합 — KOSPI 31년 4대 위기구간 MDD·회복기간 (B&H 대비)")
    print("=" * 130)
    dts = idx["dates_ts"]

    for name, start, end in CRISIS_PERIODS:
        print(f"\n  === {name} ({start} ~ {end}) ===")
        header = f"  {'전략':<26} {'구간내MDD%':>10} {'저점일':>12} {'직전피크일':>12} {'회복일':>22} {'회복소요일':>10}"
        print(header)

        bh_ep = blc.compute_drawdown_episode(dts, bh_idx_equity, start, end)
        if bh_ep is not None:
            recov_str = blc.fmt_date(bh_ep["recovery_date"])
            recov_days = bh_ep["recovery_days"]
            print(
                f"  {'B&H(벤치마크)':<26} {fmt(bh_ep['mdd_pct']):>10} "
                f"{bh_ep['trough_date'].strftime('%Y-%m-%d'):>12} {bh_ep['peak_date'].strftime('%Y-%m-%d'):>12} "
                f"{recov_str:>22} {(str(recov_days) + '일') if recov_days is not None else 'N/A':>10}"
            )

        for key in top5_keys:
            _, equity = combo_results_idx[key]
            ep = blc.compute_drawdown_episode(dts, equity, start, end)
            label = label_map.get(key, key)
            if ep is None:
                print(f"  {label:<26} (해당 구간 데이터 없음)")
                continue
            recov_str = blc.fmt_date(ep["recovery_date"])
            recov_days = ep["recovery_days"]
            print(
                f"  {label:<26} {fmt(ep['mdd_pct']):>10} "
                f"{ep['trough_date'].strftime('%Y-%m-%d'):>12} {ep['peak_date'].strftime('%Y-%m-%d'):>12} "
                f"{recov_str:>22} {(str(recov_days) + '일') if recov_days is not None else 'N/A':>10}"
            )
    print()


def crisis_avg_mdd(idx: Dict, equity: np.ndarray) -> Optional[float]:
    dts = idx["dates_ts"]
    vals = []
    for _, start, end in CRISIS_PERIODS:
        ep = blc.compute_drawdown_episode(dts, equity, start, end)
        if ep is not None:
            vals.append(ep["mdd_pct"])
    return float(np.mean(vals)) if vals else None


# ──────────────────────────────────────────────
# 분석C: 시작시점 무작위화 (포트폴리오 곡선 위에서 롤링윈도우)
# ──────────────────────────────────────────────


def rolling_window_cagrs(dates_ts: pd.DatetimeIndex, equity: np.ndarray, holding_years: int, step: int) -> List[Tuple[pd.Timestamp, pd.Timestamp, float]]:
    """dates_ts/equity 위에서 step 간격으로 시작일을 옮기며 holding_years 길이
    윈도우의 CAGR을 계산. (start_date, end_date, cagr_pct) 리스트 반환."""
    n = len(dates_ts)
    out = []
    for start_idx in range(0, n, step):
        start_date = dates_ts[start_idx]
        target_end = start_date + pd.DateOffset(years=holding_years)
        end_idx = dates_ts.searchsorted(target_end)
        if end_idx >= n:
            break
        end_date = dates_ts[end_idx]
        e0, e1 = equity[start_idx], equity[end_idx]
        if e0 <= 0:
            continue
        actual_years = (end_date - start_date).days / 365.25
        if actual_years <= 0:
            continue
        cagr = (e1 / e0) ** (1 / actual_years) - 1
        out.append((start_date, end_date, cagr * 100))
    return out


def summarize_cagr_distribution(vals: List[float]) -> Dict:
    if not vals:
        return dict(n=0, median=None, p25=None, p75=None, p10=None, mn=None, mx=None, loss_prob=None)
    arr = np.array(vals)
    return dict(
        n=len(arr),
        median=float(np.median(arr)),
        p25=float(np.percentile(arr, 25)),
        p75=float(np.percentile(arr, 75)),
        p10=float(np.percentile(arr, 10)),
        mn=float(np.min(arr)),
        mx=float(np.max(arr)),
        loss_prob=float(np.mean(arr < 0)) * 100,
    )


def analysis_c_start_randomization(
    strategy_curves: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]],
    strategy_order: List[str],
    strategy_labels: Dict[str, str],
) -> Dict[str, Dict[int, Dict]]:
    """strategy_curves: strategy_key -> (dates_ts, equity), 전부 동일 유니버스에서
    만든 74종목 포트폴리오 곡선이라 날짜 인덱스가 동일함을 전제(inner-join으로
    재확인 후 정렬)."""
    print("=" * 130)
    print("[분석C] 시작시점 무작위화 — 74종목 포트폴리오 곡선 위에서 시작일 20거래일 간격 이동")
    print("=" * 130)

    # 날짜 정렬(동일 유니버스 기반이라 이론상 동일하지만, 안전하게 inner-join)
    series_map = {k: pd.Series(np.asarray(eq, dtype=float), index=pd.DatetimeIndex(dts), name=k) for k, (dts, eq) in strategy_curves.items()}
    joined = pd.concat(series_map.values(), axis=1, join="inner")
    joined.columns = list(series_map.keys())
    print(f"[INFO] 분석C 공통 구간: {joined.index[0].date()} ~ {joined.index[-1].date()} ({len(joined)}봉)", file=sys.stderr)

    result: Dict[str, Dict[int, Dict]] = {k: {} for k in strategy_order}
    bh_windows_by_years: Dict[int, Dict[Tuple, float]] = {}

    for hy in HOLDING_YEARS_OPTIONS:
        bh_dts = joined.index
        bh_eq = joined["BH"].to_numpy()
        bh_windows = rolling_window_cagrs(bh_dts, bh_eq, hy, STEP_TRADING_DAYS)
        bh_windows_by_years[hy] = {(s, e): c for s, e, c in bh_windows}

    for strat in strategy_order:
        dts = joined.index
        eq = joined[strat].to_numpy()
        for hy in HOLDING_YEARS_OPTIONS:
            windows = rolling_window_cagrs(dts, eq, hy, STEP_TRADING_DAYS)
            cagrs = [c for _, _, c in windows]
            dist = summarize_cagr_distribution(cagrs)
            if strat == "BH":
                beat_rate = None
            else:
                bh_map = bh_windows_by_years[hy]
                beats = 0
                cnt = 0
                for s, e, c in windows:
                    bh_c = bh_map.get((s, e))
                    if bh_c is None:
                        continue
                    cnt += 1
                    if c > bh_c:
                        beats += 1
                beat_rate = (beats / cnt * 100) if cnt else None
            dist["beat_bh_pct"] = beat_rate
            result[strat][hy] = dist

    print()
    for hy in HOLDING_YEARS_OPTIONS:
        print(f"  === 보유기간 {hy}년 (윈도우 수는 전략마다 동일: 동일 날짜격자에서 슬라이스) ===")
        header = f"  {'전략':<26} {'윈도우수':>7} {'중앙값%':>8} {'25%ile':>8} {'75%ile':>8} {'하위10%':>8} {'최소':>8} {'최대':>8} {'손실확률%':>9} {'B&H상회율%':>10}"
        print(header)
        for strat in strategy_order:
            d = result[strat][hy]
            print(
                f"  {strategy_labels[strat]:<26} {d['n']:>7} {fmt(d['median']):>8} {fmt(d['p25']):>8} "
                f"{fmt(d['p75']):>8} {fmt(d['p10']):>8} {fmt(d['mn']):>8} {fmt(d['mx']):>8} "
                f"{fmt(d['loss_prob']):>9} {fmt(d['beat_bh_pct']):>10}"
            )
        print()

    return result


# ──────────────────────────────────────────────
# 분석D: 종목 선택 민감도
# ──────────────────────────────────────────────


def analysis_d_symbol_sensitivity(
    per_symbol_equities: Dict[str, Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]]],
    strategy_order: List[str],
    strategy_labels: Dict[str, str],
    n_symbols: int,
    n_reps: int,
    seed: int,
) -> Dict[str, Dict]:
    """per_symbol_equities: strategy -> symbol -> (dates_ts, equity). 무작위 10종목
    서브포트폴리오를 n_reps회(고정 시드) 뽑아 CAGR/MDD 분포를 본다. 이미
    시뮬레이션된 종목별 곡선을 재집계만 하므로 재시뮬레이션 없음."""
    print("=" * 130)
    print(f"[분석D] 종목 선택 민감도 — 무작위 {n_symbols}종목 포트폴리오 {n_reps}회 반복(seed={seed})")
    print("=" * 130)

    universe = sorted(next(iter(per_symbol_equities.values())).keys())
    rng = np.random.default_rng(seed)

    out: Dict[str, Dict] = {}
    for strat in strategy_order:
        cagrs, mdds = [], []
        for rep in range(n_reps):
            chosen = rng.choice(universe, size=n_symbols, replace=False)
            sub = {sym: per_symbol_equities[strat][sym] for sym in chosen}
            p_dates, p_equity = blc.build_portfolio_equity(sub)
            if p_dates is None:
                continue
            sm = bls.summarize_equity(p_dates, p_equity)
            if sm["cagr_pct"] is not None:
                cagrs.append(sm["cagr_pct"])
            if sm["mdd_pct"] is not None:
                mdds.append(sm["mdd_pct"])
            if (rep + 1) % 50 == 0:
                print(f"[INFO] 분석D {strategy_labels[strat]}: {rep + 1}/{n_reps}회 완료...", file=sys.stderr)
        cagr_std = float(np.std(cagrs)) if cagrs else None
        mdd_std = float(np.std(mdds)) if mdds else None
        out[strat] = dict(
            n=len(cagrs),
            cagr_mean=float(np.mean(cagrs)) if cagrs else None,
            cagr_std=cagr_std,
            cagr_min=float(np.min(cagrs)) if cagrs else None,
            cagr_max=float(np.max(cagrs)) if cagrs else None,
            mdd_mean=float(np.mean(mdds)) if mdds else None,
            mdd_std=mdd_std,
        )

    print()
    header = f"  {'전략':<26} {'반복수':>6} {'CAGR평균%':>9} {'CAGR표준편차':>11} {'CAGR최소':>8} {'CAGR최대':>8} {'MDD평균%':>9} {'MDD표준편차':>10}"
    print(header)
    for strat in strategy_order:
        d = out[strat]
        print(
            f"  {strategy_labels[strat]:<26} {d['n']:>6} {fmt(d['cagr_mean']):>9} {fmt(d['cagr_std']):>11} "
            f"{fmt(d['cagr_min']):>8} {fmt(d['cagr_max']):>8} {fmt(d['mdd_mean']):>9} {fmt(d['mdd_std']):>10}"
        )
    print("  (CAGR/MDD 표준편차가 작을수록 종목선택에 덜 민감 = 재현성 높음)")
    print()
    return out


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="추세추종 파라미터 최적화 + 강건성 검증")
    parser.add_argument("--start", default="2014-06-01")
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--min-bars", type=int, default=2900)
    parser.add_argument("--symbols", default=None, help="쉼표구분 코드로 유니버스 선정을 대체(디버깅용)")
    parser.add_argument("--index-start", default="1995-01-01")
    parser.add_argument("--analysis-d-reps", type=int, default=ANALYSIS_D_REPS_DEFAULT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    t0 = time.time()
    print(f"[INFO] 시작. 유니버스 기간={args.start}~현재, 지수 기간={args.index_start}~현재, 조합수={len(ALL_COMBOS)}", file=sys.stderr)

    # ---- 데이터 로드 ----
    symbol_arrays, codes, names, skipped_fetch_fail, skipped_short = load_universe(args)
    if not symbol_arrays:
        print("[ERROR] 유효 종목 없음. 종료.", file=sys.stderr)
        sys.exit(1)
    idx31 = load_kospi31(args.index_start)

    print("=" * 130)
    print("추세추종(MA 상향돌파/하향이탈) 파라미터 최적화 — 분석 A/B/C/D")
    print("=" * 130)
    print(f"유니버스: {len(symbol_arrays)}종목 (min_bars={args.min_bars}, start={args.start})")
    print(f"  조회실패 {len(skipped_fetch_fail)}종목, 상장이력부족 {len(skipped_short)}종목")
    print(f"KOSPI 지수 31년: {idx31['dates_ts'][0].date()} ~ {idx31['dates_ts'][-1].date()} ({len(idx31['dates_ts'])}봉)")
    print(f"스윕 조합: MA{MA_PERIODS} x 확인필터{CONFIRM_DAYS_OPTIONS} x 손절{list(STOPLOSS_LABELS.values())} = {len(ALL_COMBOS)}개")
    print()

    # ---- 분석A: 74종목 유니버스 30콤보 시뮬레이션 ----
    print("[INFO] 분석A: 74종목 유니버스 x 30콤보 시뮬레이션 시작...", file=sys.stderr)
    univ_symbols = list(symbol_arrays.keys())
    combo_results_univ: Dict[str, Dict[str, Tuple[List[Dict], np.ndarray]]] = {combo_key(*c): {} for c in ALL_COMBOS}
    for i, sym in enumerate(univ_symbols):
        d = symbol_arrays[sym]
        r = run_all_combos_for_series(d)
        for key, val in r.items():
            combo_results_univ[key][sym] = val
        if (i + 1) % 10 == 0:
            elapsed = time.time() - t0
            print(f"[INFO] 분석A 유니버스 시뮬레이션 {i + 1}/{len(univ_symbols)}종목 완료 (경과 {elapsed:.0f}초)", file=sys.stderr)
    print("[INFO] 분석A: 유니버스 시뮬레이션 완료. KOSPI31년 콤보 시뮬레이션 시작...", file=sys.stderr)

    combo_results_idx: Dict[str, Tuple[List[Dict], np.ndarray]] = run_all_combos_for_series(idx31)
    print("[INFO] 분석A: 시뮬레이션 전부 완료. 집계 중...", file=sys.stderr)

    agg_univ = aggregate_combo_universe(symbol_arrays, combo_results_univ)
    agg_idx = aggregate_combo_index(idx31, combo_results_idx)

    print_combo_table_universe(agg_univ, "[분석A-1] 74종목x12년 유니버스 — 콤보별 성적 (포트폴리오CAGR 내림차순)")
    print_combo_table_index(agg_idx, "[분석A-2] KOSPI 31년 지수 — 콤보별 성적 (CAGR 내림차순)")

    # ---- 교차검증: MA200/즉시진입/손절없음 == 기존 bls.run_trend() ----
    baseline_key = combo_key(200, 1, None)
    print("-" * 130)
    print("[검증] MA200/확인필터없음/손절없음 조합이 bls.run_trend()(기존 결과)와 일치하는가")
    print("-" * 130)
    bh_style_cagrs_new, bh_style_cagrs_old = [], []
    old_trend_univ: Dict[str, Tuple[List[Dict], np.ndarray]] = {}
    for sym in univ_symbols:
        d = symbol_arrays[sym]
        old_t, old_e = bls.run_trend(d["dates"], d["close"], d["ma_set"][200], d["regime"])
        old_trend_univ[sym] = (old_t, old_e)
        old_sm = bls.summarize_equity(d["dates_ts"], old_e)
        new_t, new_e = combo_results_univ[baseline_key][sym]
        new_sm = bls.summarize_equity(d["dates_ts"], new_e)
        if old_sm["cagr_pct"] is not None:
            bh_style_cagrs_old.append(old_sm["cagr_pct"])
        if new_sm["cagr_pct"] is not None:
            bh_style_cagrs_new.append(new_sm["cagr_pct"])
    old_avg = float(np.mean(bh_style_cagrs_old)) if bh_style_cagrs_old else None
    new_avg = agg_univ[baseline_key]["sym_cagr_avg"]
    old_idx_t, old_idx_e = bls.run_trend(idx31["dates"], idx31["close"], idx31["ma_set"][200], idx31["regime"])
    old_idx_sm = bls.summarize_equity(idx31["dates_ts"], old_idx_e)
    new_idx_cagr = agg_idx[baseline_key]["cagr"]
    print(f"  12년 유니버스 심볼평균 CAGR: 기존(bls.run_trend)={fmt(old_avg)}%  신규(run_trend_param)={fmt(new_avg)}%  (기존 문서화 결과: 5.57%)")
    print(f"  KOSPI31년 CAGR:            기존(bls.run_trend)={fmt(old_idx_sm['cagr_pct'])}%  신규(run_trend_param)={fmt(new_idx_cagr)}%  (기존 문서화 결과: 6.99%)")
    match_ok = (
        old_avg is not None and new_avg is not None and abs(old_avg - new_avg) < 0.05
        and old_idx_sm["cagr_pct"] is not None and new_idx_cagr is not None and abs(old_idx_sm["cagr_pct"] - new_idx_cagr) < 0.05
    )
    print(f"  판정: {'일치(오차<0.05%p)' if match_ok else '불일치 — 원인 규명 필요'}")
    print()

    # ---- 분석A 최적조합 선정 (KOSPI31 CAGR 내림차순 1위) ----
    ranked_by_kospi31 = sorted(agg_idx.items(), key=lambda kv: (kv[1]["cagr"] is None, -(kv[1]["cagr"] or -999)))
    top5_keys = [k for k, _ in ranked_by_kospi31[:5]]
    best_key = top5_keys[0]
    best = agg_idx[best_key]
    print("-" * 130)
    print("[선정] 분석A 최적조합 (기준: KOSPI31년 CAGR 내림차순 1위, 문서화된 가정)")
    print("-" * 130)
    for rank, key in enumerate(top5_keys, start=1):
        v = agg_idx[key]
        univ_v = agg_univ.get(key, {})
        print(
            f"  {rank}위 {combo_label(v['ma'], v['confirm'], v['sl']):<26} "
            f"KOSPI31CAGR={fmt(v['cagr'])}%  12년심볼평균CAGR={fmt(univ_v.get('sym_cagr_avg'))}%  "
            f"12년포트MDD={fmt(univ_v.get('port_mdd'))}%"
        )
    print(f"  -> 최적조합 확정: {combo_label(best['ma'], best['confirm'], best['sl'])} (key={best_key})")
    print()

    # ---- 분석B ----
    bh_idx_trades, bh_idx_equity = bls.run_bnh(idx31["dates"], idx31["close"])
    combo_label_map = {combo_key(*c): combo_label(*c) for c in ALL_COMBOS}
    analysis_b_crisis(idx31, combo_results_idx, top5_keys, bh_idx_equity, combo_label_map)

    # ---- 분석C/D 공통: 4개 비교전략의 유니버스 시뮬레이션 ----
    print("[INFO] 분석C/D 준비: B&H/눌림목(현행)/추세추종MA200기본 유니버스 시뮬레이션...", file=sys.stderr)
    STRAT_ORDER = ["BH", "TREND_BEST", "TREND_MA200", "PULLBACK"]
    STRAT_LABELS = {
        "BH": "B&H(벤치마크)",
        "TREND_BEST": f"추세추종(최적:{combo_label(best['ma'], best['confirm'], best['sl'])})",
        "TREND_MA200": "추세추종MA200기본(확인없음/손절없음)",
        "PULLBACK": "눌림목(현행)",
    }

    per_symbol_equities: Dict[str, Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]]] = {s: {} for s in STRAT_ORDER}
    for sym in univ_symbols:
        d = symbol_arrays[sym]
        dts = d["dates_ts"]
        bh_t, bh_e = bls.run_bnh(d["dates"], d["close"])
        per_symbol_equities["BH"][sym] = (dts, bh_e)
        # TREND_BEST/TREND_MA200은 분석A에서 이미 계산됨(재시뮬레이션 안 함)
        per_symbol_equities["TREND_BEST"][sym] = (dts, combo_results_univ[best_key][sym][1])
        per_symbol_equities["TREND_MA200"][sym] = (dts, combo_results_univ[baseline_key][sym][1])
        pb_t, pb_e = bls.run_pullback(d["dates"], d["close"], d["rsi"], d["bb_lower"], d["ma100"], d["regime"])
        per_symbol_equities["PULLBACK"][sym] = (dts, pb_e)
    print("[INFO] 분석C/D 준비 완료.", file=sys.stderr)

    # ---- 분석C ----
    strategy_curves = {}
    for strat in STRAT_ORDER:
        p_dates, p_equity = blc.build_portfolio_equity(per_symbol_equities[strat])
        strategy_curves[strat] = (p_dates, p_equity)
    analysis_c_start_randomization(strategy_curves, STRAT_ORDER, STRAT_LABELS)

    # ---- 분석D ----
    sensitivity = analysis_d_symbol_sensitivity(
        per_symbol_equities, STRAT_ORDER, STRAT_LABELS,
        ANALYSIS_D_N_SYMBOLS, args.analysis_d_reps, args.seed,
    )

    # ---- 74종목 12년 전체기간 포트폴리오 CAGR/MDD (composite용) ----
    port_full_summary = {}
    for strat in STRAT_ORDER:
        p_dates, p_equity = strategy_curves[strat]
        port_full_summary[strat] = bls.summarize_equity(p_dates, p_equity)

    # ---- 4개전략 KOSPI31년 위기평균 MDD (composite용, PULLBACK은 분석B에 없어 별도계산) ----
    idx_equities = {"BH": bh_idx_equity, "TREND_BEST": combo_results_idx[best_key][1], "TREND_MA200": combo_results_idx[baseline_key][1]}
    pb_idx_t, pb_idx_e = bls.run_pullback(idx31["dates"], idx31["close"], idx31["rsi"], idx31["bb_lower"], idx31["ma100"], idx31["regime"])
    idx_equities["PULLBACK"] = pb_idx_e
    crisis_avg = {strat: crisis_avg_mdd(idx31, idx_equities[strat]) for strat in STRAT_ORDER}

    # ---- 분석C 3년 보유기간 분포(종합표 요구사항) 재계산 ----
    joined_map = {s: pd.Series(np.asarray(eq, dtype=float), index=pd.DatetimeIndex(dts)) for s, (dts, eq) in strategy_curves.items()}
    joined = pd.concat(joined_map.values(), axis=1, join="inner")
    joined.columns = list(joined_map.keys())
    bh_windows_3y = {(s, e): c for s, e, c in rolling_window_cagrs(joined.index, joined["BH"].to_numpy(), 3, STEP_TRADING_DAYS)}
    dist3 = {}
    for strat in STRAT_ORDER:
        windows = rolling_window_cagrs(joined.index, joined[strat].to_numpy(), 3, STEP_TRADING_DAYS)
        cagrs = [c for _, _, c in windows]
        d = summarize_cagr_distribution(cagrs)
        if strat == "BH":
            d["beat_bh_pct"] = None
        else:
            beats, cnt = 0, 0
            for s, e, c in windows:
                bh_c = bh_windows_3y.get((s, e))
                if bh_c is None:
                    continue
                cnt += 1
                if c > bh_c:
                    beats += 1
            d["beat_bh_pct"] = (beats / cnt * 100) if cnt else None
        dist3[strat] = d

    print("=" * 130)
    print("[종합]")
    print("=" * 130)
    header = (
        f"{'전략/조합':<40} {'CAGR중앙값(3년)':>15} {'하위10%CAGR':>12} {'손실확률%':>9} "
        f"{'B&H상회율%':>10} {'포트MDD(12년)%':>14} {'위기평균MDD%':>12} {'종목민감도(CAGR표준편차)':>22}"
    )
    print(header)
    print("-" * len(header))
    for strat in STRAT_ORDER:
        d3 = dist3[strat]
        sens = sensitivity[strat]["cagr_std"]
        print(
            f"{STRAT_LABELS[strat]:<40} {fmt(d3['median']):>15} {fmt(d3['p10']):>12} {fmt(d3['loss_prob']):>9} "
            f"{fmt(d3['beat_bh_pct']):>10} {fmt(port_full_summary[strat]['mdd_pct']):>14} {fmt(crisis_avg[strat]):>12} "
            f"{fmt(sens):>22}"
        )
    print()
    print("(종목민감도 = 분석D 무작위 10종목 포트폴리오 CAGR의 표준편차, 작을수록 종목선택에 덜 민감. 사실만 기술, 임의 결론 금지)")
    print("=" * 130)

    elapsed = time.time() - t0
    print(f"[INFO] 전체 완료. 총 소요시간 {elapsed:.0f}초", file=sys.stderr)


if __name__ == "__main__":
    main()
