# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_long_crisis.py

r"""
주식 LONG 트랙 전략 백테스트 — 1차 결과(scripts/backtest_long_strategies.py)의
미해결 한계 2가지를 다룬다.

배경 (1차 결과, KOSPI 시총상위 74종목 x 12년, 심볼별 지표 "평균" 집계):
    전략              CAGR%   MDD%
    B&H(벤치마크)     10.66   70.41
    눌림목(현행)       0.99   33.55
    적립식 DCA         9.97   69.24
    하락분할 5%         7.26   66.09
    하락분할 10%        6.81   60.50
    혼합                4.38   60.94
    추세추종 MA200      5.57   60.20
  -> 어떤 전략도 B&H를 못 이김(CAGR 기준). 기간 2분할에서도 결론 불변.
  -> 미해결 한계:
     (a) MDD가 "종목별 단독 포지션 지표의 평균"이라 분산 효과 미반영.
     (b) 12년 데이터엔 코로나 폭락만 있고 IMF/닷컴/금융위기가 없음.

이 스크립트는 위 (a)(b)를 다음 3개 분석으로 해소한다:
  [분석1] 포트폴리오 MDD  : 1차와 동일 유니버스/기간/수수료로 74종목을 "동일가중
           단일 포트폴리오"로 합산한 하나의 일별 총자산 곡선에서 CAGR/MDD/샤프
           재계산 (한계 (a) 해결). 대조를 위해 1차와 동일한 "심볼별 지표 평균"도
           같은 실행에서 나란히 출력한다.
  [분석2] KOSPI 지수 31년 위기 검증 : 개별 종목은 2014-06 이전 데이터가 없지만
           KOSPI 지수(KS11)는 1995년부터 존재한다. 지수를 "단일 종목"처럼 취급해
           전략 6종을 31년치에 그대로 적용하고, IMF/닷컴/금융위기/코로나 4개
           위기 구간과 그 외 평시로 나눠 각 전략의 MDD·회복기간을 B&H와 비교한다
           (한계 (b) 해결).
  [분석3] 기간 3분할 교차검증 : 1차 유니버스를 2014~2018 / 2019~2022 / 2023~현재
           3구간으로 나눠 전략 CAGR 순위가 유지되는지, 순위 상관을 본다.

의존성: FinanceDataReader (venv 설치됨, 백테스트 전용).
제거법: `venv/bin/pip uninstall finance-datareader` (프로덕션 코드는 이 패키지에
의존하지 않음 — src/ 하위 어디에서도 import 되지 않음, 백테스트 스크립트 전용).

읽기 전용: 파일 쓰기 없음. 표준출력(결과표)/표준에러(진행상황)만 사용.

─────────────────────────────────────────────────────────────
재사용 (scripts/backtest_long_strategies.py 에서 import, 중복 구현 안 함)
─────────────────────────────────────────────────────────────
  - select_universe() / load_symbol() / prepare_arrays()
  - run_bnh/run_pullback/run_dca/run_dip/run_mixed/run_trend  (6개 전략 시뮬레이션,
    각각 (trades, equity) 반환. equity는 일별 시가평가 자본곡선)
  - summarize_equity() / slice_equity()  (CAGR/MDD/샤프, 구간 슬라이스)
  - 상수: STRATEGY_ORDER/STRATEGY_LABELS/MIXED_DIP_X/NORTH_STAR_MDD_LIMIT,
    수수료 상수(BUY_FEE_RATE 등, backtest_kis_long.py 경유 재사용)
  - bls.bkl.classify_regime() (KOSPI 종가 vs MA200 ±2% 국면 분류, 재귀 재사용
    — backtest_long_strategies.py가 backtest_kis_long.py에서 가져온 것을 다시 가져옴)

이 스크립트에서 새로 구현한 것 (중복 아님, 신규 로직):
  - build_portfolio_equity() : 여러 심볼의 일별 자본곡선을 날짜 기준 outer-join
    합산해 "포트폴리오 전체 자산" 단일 곡선을 만든다. 심볼별 첫 데이터 이전
    구간(아직 편입 전)은 0으로 채우고, 그 심볼이 이미 시작한 이후의 결측일
    (그 심볼만의 임시휴장 등)은 직전값으로 전진채움(ffill)한다. 맨 앞의 "포트폴리오
    합계=0" 구간(어떤 심볼도 아직 시작 안 함)은 절사한다.
  - compute_drawdown_episode() : 지정한 [start, end] 위기 구간 내에서 "구간 진입
    전까지의 러닝피크 대비 최대낙폭"을 구하고(구간 밖에서 시작된 하락이 구간 안에서
    저점을 찍는 경우도 포함), 그 저점 이후 최초로 직전 피크를 재돌파하는 날짜까지의
    "회복기간"을 계산한다. look-ahead 아님 — 전부 사후 관측(과거 데이터 전체를 이미
    갖고 있는 백테스트이므로 "회복까지 걸린 기간"은 정의상 미래 데이터를 봐야
    측정 가능한 지표이고, 이 함수는 실시간 매매신호가 아니라 사후 성과분석 지표를
    산출하는 용도임을 명시).
  - pooled_return_excluding() : 위기구간 4개를 모두 제외한 "그 외 평시" 일자만
    풀링해 누적수익률을 구한다(backtest_long_strategies.py의 regime_breakdown()과
    동일한 방식 — 일별수익률을 마스킹해 곱산).
  - 기간 3분할 순위 상관(Spearman = 값을 순위로 변환 후 피어슨 상관, scipy 미설치
    환경 대응) — 1차 스크립트는 2분할까지만 다루고 순위상관은 계산하지 않았음.

look-ahead 방지: DIP 계열의 "고점"은 backtest_long_strategies.py의
prepare_arrays()에서 이미 shift(1).cummax()로 계산됨(오늘 종가는 고점 계산에서
제외) — 이 스크립트는 그 배열을 그대로 재사용한다.

CLI:
  python scripts/backtest_long_crisis.py
      [--start 2014-06-01] [--top-n 100] [--min-bars 2900]
      [--symbols 005930,000660,...] [--dca-monthly 100000]
      [--index-start 1995-01-01]
"""

import argparse
import os
import sys
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, SCRIPTS_DIR)

import backtest_long_strategies as bls  # noqa: E402  (재사용: 유니버스선정/전략시뮬/집계함수)
import FinanceDataReader as fdr  # noqa: E402

STRATEGY_ORDER = bls.STRATEGY_ORDER
STRATEGY_LABELS = bls.STRATEGY_LABELS
NORTH_STAR_MDD_LIMIT = bls.NORTH_STAR_MDD_LIMIT
fmt = bls.fmt

INDEX_SYMBOL = "KS11"

CRISIS_PERIODS = [
    ("IMF", "1997-07-01", "1998-12-31"),
    ("닷컴", "2000-01-01", "2002-12-31"),
    ("금융위기", "2007-10-01", "2009-03-31"),
    ("코로나", "2020-01-01", "2020-12-31"),
]

PERIOD_SPLITS_3 = [
    ("2014~2018", None, pd.Timestamp("2018-12-31")),
    ("2019~2022", pd.Timestamp("2019-01-01"), pd.Timestamp("2022-12-31")),
    ("2023~현재", pd.Timestamp("2023-01-01"), None),
]


# ──────────────────────────────────────────────
# 공통: 심볼 1개에 전략 6종 전부 실행
# ──────────────────────────────────────────────


def run_all_strategies(d: Dict, dca_monthly: float) -> Dict[str, Tuple[List[Dict], np.ndarray]]:
    """bls의 전략 함수 6개를 한 심볼(또는 지수)에 전부 실행. STRATEGY_ORDER와 동일 키."""
    dates, close = d["dates"], d["close"]
    rsi, bb_lower, ma100, ma200 = d["rsi"], d["bb_lower"], d["ma100"], d["ma200"]
    running_high, regime = d["running_high"], d["regime"]

    out = {}
    out["BH"] = bls.run_bnh(dates, close)
    out["PULLBACK"] = bls.run_pullback(dates, close, rsi, bb_lower, ma100, regime)
    out["DCA"] = bls.run_dca(dates, close, dca_monthly)
    out["DIP5"] = bls.run_dip(dates, close, running_high, regime, 0.05)
    out["DIP10"] = bls.run_dip(dates, close, running_high, regime, 0.10)
    out["MIXED"] = bls.run_mixed(dates, close, rsi, bb_lower, ma100, running_high, regime, bls.MIXED_DIP_X)
    out["TREND"] = bls.run_trend(dates, close, ma200, regime)
    return out


# ──────────────────────────────────────────────
# 분석1: 포트폴리오 MDD
# ──────────────────────────────────────────────


def build_portfolio_equity(
    sym_equities: Dict[str, Tuple[np.ndarray, np.ndarray]]
) -> Tuple[Optional[pd.DatetimeIndex], Optional[np.ndarray]]:
    """심볼별 (dates, equity)를 날짜 기준 outer-join 합산해 단일 포트폴리오 자본곡선을 만든다.

    - 아직 편입 전(그 심볼의 첫 데이터 이전) 구간은 0으로 채운다(=아직 그 심볼에
      배정된 100만원이 존재하지 않는 시점이므로 합계에 기여하지 않는 것이 맞음).
    - 이미 시작한 뒤의 결측일(개별 종목 임시휴장 등)은 직전 평가액으로 전진채움.
    - 맨 앞의 "합계=0"(어떤 심볼도 아직 시작 안 함) 구간은 절사한다.
    """
    series_list = []
    for sym, (dates, equity) in sym_equities.items():
        s = pd.Series(np.asarray(equity, dtype=float), index=pd.DatetimeIndex(dates), name=sym)
        series_list.append(s)
    if not series_list:
        return None, None
    df = pd.concat(series_list, axis=1).sort_index()
    df = df.ffill()
    df = df.fillna(0.0)
    portfolio = df.sum(axis=1)
    nonzero = portfolio[portfolio > 0]
    if nonzero.empty:
        return None, None
    start_pos = portfolio.index.get_indexer([nonzero.index[0]])[0]
    portfolio = portfolio.iloc[start_pos:]
    return portfolio.index, portfolio.values


# ──────────────────────────────────────────────
# 분석2: KOSPI 지수 31년 위기 검증
# ──────────────────────────────────────────────


def compute_drawdown_episode(dates_ts: pd.DatetimeIndex, equity: np.ndarray, start: str, end: str) -> Optional[Dict]:
    """[start, end] 구간 내 최대낙폭과 그 이후 최초 회복 시점을 계산.

    사후 성과분석 지표(회복기간 산출에 구간 이후 데이터를 사용) — 실시간 매매신호가
    아니므로 look-ahead 문제 아님(이미 보유한 과거 전체 시계열에서 사후 집계).
    """
    dates_ts = pd.DatetimeIndex(dates_ts)
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    mask_window = (dates_ts >= start_ts) & (dates_ts <= end_ts)
    if not mask_window.any():
        return None

    running_peak = np.maximum.accumulate(equity)
    dd = np.where(running_peak > 0, (running_peak - equity) / running_peak, 0.0)

    idxs = np.where(mask_window)[0]
    trough_idx = int(idxs[np.argmax(dd[idxs])])
    mdd_pct = float(dd[trough_idx]) * 100
    peak_value = running_peak[trough_idx]
    peak_idx = int(np.searchsorted(running_peak, peak_value, side="left"))
    peak_date = dates_ts[peak_idx]
    trough_date = dates_ts[trough_idx]

    post = equity[trough_idx:]
    ge_mask = post >= peak_value
    if ge_mask.any():
        rel = int(np.argmax(ge_mask))
        recovery_idx = trough_idx + rel
        recovery_date = dates_ts[recovery_idx]
        recovery_days = (recovery_date - peak_date).days
    else:
        recovery_date = None
        recovery_days = None

    return dict(
        mdd_pct=mdd_pct,
        peak_date=peak_date,
        trough_date=trough_date,
        recovery_date=recovery_date,
        recovery_days=recovery_days,
    )


def crisis_mask_for_dates(dates_ts: pd.DatetimeIndex, crisis_periods) -> np.ndarray:
    dates_ts = pd.DatetimeIndex(dates_ts)
    mask = np.zeros(len(dates_ts), dtype=bool)
    for _, start, end in crisis_periods:
        mask |= (dates_ts >= pd.Timestamp(start)) & (dates_ts <= pd.Timestamp(end))
    return mask


def pooled_return_excluding(dates_ts: pd.DatetimeIndex, equity: np.ndarray, exclude_mask: np.ndarray) -> Optional[Dict]:
    """exclude_mask=True인 날(위기구간)을 뺀 나머지("그 외 평시") 일자만 풀링해 누적수익률 계산."""
    if len(equity) < 2:
        return None
    rets = equity[1:] / equity[:-1] - 1
    keep = ~exclude_mask[1:]
    if keep.sum() == 0:
        return None
    total_return = float(np.prod(1 + rets[keep]) - 1) * 100
    n_days = int(keep.sum())
    cagr = (float(np.prod(1 + rets[keep]))) ** (252 / n_days) - 1 if n_days > 0 else np.nan
    return dict(total_return_pct=total_return, n_days=n_days, cagr_pct=cagr * 100 if not np.isnan(cagr) else None)


def fmt_date(d) -> str:
    return d.strftime("%Y-%m-%d") if isinstance(d, pd.Timestamp) else "미회복(데이터종료까지)"


def analysis2_kospi_crisis(index_start: str, dca_monthly: float) -> None:
    print("=" * 110)
    print(f"[분석2] KOSPI 지수({INDEX_SYMBOL}) 31년 위기 검증 — 지수를 단일 종목처럼 취급해 전략 6종 적용")
    print("=" * 110)
    print(f"[INFO] KOSPI 지수 조회 중 (start={index_start})...", file=sys.stderr)
    kospi = fdr.DataReader(INDEX_SYMBOL, index_start)
    print(f"[INFO] 지수 데이터 {len(kospi)}봉 확보 ({kospi.index[0].date()} ~ {kospi.index[-1].date()})", file=sys.stderr)

    regime_series = bls.bkl.classify_regime(kospi)
    d = bls.prepare_arrays(kospi, regime_series)
    dates_ts = d["dates_ts"]

    results = run_all_strategies(d, dca_monthly)

    n_bars = len(kospi)
    years = (kospi.index[-1] - kospi.index[0]).days / 365.25
    idx_start_price = float(kospi["Close"].iloc[0])
    idx_end_price = float(kospi["Close"].iloc[-1])
    idx_total_return = idx_end_price / idx_start_price - 1
    idx_cagr = (1 + idx_total_return) ** (1 / years) - 1
    print()
    print("[검증] KOSPI 지수 자체 상식성 대조 (기대: 1995년 ~1000 -> 현재 ~6000~7000대)")
    print(
        f"  봉수={n_bars}  시작가={idx_start_price:.2f}  현재가={idx_end_price:.2f}  "
        f"총수익={idx_total_return*100:.1f}%  CAGR={idx_cagr*100:.2f}%  기간={years:.1f}년"
    )
    print()

    # ---- 전체 31년 요약 ----
    print("-" * 110)
    print("[출력2-1] 31년 전체 요약 (전략별 CAGR/MDD/샤프, B&H와 직접 비교)")
    print("-" * 110)
    header = f"{'전략':<32} {'CAGR%':>8} {'MDD%':>8} {'샤프':>7} {'거래수':>7}"
    print(header)
    print("-" * len(header))
    overall_summary = {}
    for strat in STRATEGY_ORDER:
        trades, equity = results[strat]
        sm = bls.summarize_equity(dates_ts, equity)
        overall_summary[strat] = sm
        print(f"{STRATEGY_LABELS[strat]:<32} {fmt(sm['cagr_pct']):>8} {fmt(sm['mdd_pct']):>8} {fmt(sm['sharpe'], nd=2):>7} {len(trades):>7}")
    print()

    # ---- 위기 구간별 MDD/회복기간 ----
    print("-" * 110)
    print("[출력2-2] 위기 구간별 MDD·회복기간 (B&H vs 각 전략)")
    print("-" * 110)
    for name, start, end in CRISIS_PERIODS:
        print(f"\n  === {name} ({start} ~ {end}) ===")
        header3 = f"  {'전략':<32} {'구간내MDD%':>10} {'저점일':>12} {'직전피크일':>12} {'회복일':>22} {'회복소요일':>10}"
        print(header3)
        for strat in STRATEGY_ORDER:
            trades, equity = results[strat]
            ep = compute_drawdown_episode(dates_ts, equity, start, end)
            if ep is None:
                print(f"  {STRATEGY_LABELS[strat]:<32} (해당 구간 데이터 없음)")
                continue
            recov_str = fmt_date(ep["recovery_date"])
            recov_days = ep["recovery_days"] if ep["recovery_days"] is not None else None
            print(
                f"  {STRATEGY_LABELS[strat]:<32} {fmt(ep['mdd_pct']):>10} "
                f"{ep['trough_date'].strftime('%Y-%m-%d'):>12} {ep['peak_date'].strftime('%Y-%m-%d'):>12} "
                f"{recov_str:>22} {(str(recov_days) + '일') if recov_days is not None else 'N/A':>10}"
            )
    print()

    # ---- 그 외 평시 ----
    print("-" * 110)
    print("[출력2-3] 그 외 평시 (4개 위기구간을 제외한 나머지 일자 풀링) 성적")
    print("-" * 110)
    exclude_mask = crisis_mask_for_dates(dates_ts, CRISIS_PERIODS)
    header4 = f"{'전략':<32} {'평시누적수익%':>14} {'평시환산CAGR%':>14} {'평시일수':>9}"
    print(header4)
    for strat in STRATEGY_ORDER:
        trades, equity = results[strat]
        pr = pooled_return_excluding(dates_ts, equity, exclude_mask)
        if pr is None:
            print(f"{STRATEGY_LABELS[strat]:<32} (평시 데이터 없음)")
            continue
        print(f"{STRATEGY_LABELS[strat]:<32} {fmt(pr['total_return_pct']):>14} {fmt(pr['cagr_pct']):>14} {pr['n_days']:>9}")
    print()


# ──────────────────────────────────────────────
# 분석3: 기간 3분할 교차검증
# ──────────────────────────────────────────────


def analysis3_period_split3(symbol_arrays: Dict[str, Dict], results: Dict[str, Dict[str, Tuple[List[Dict], np.ndarray]]]) -> None:
    print("=" * 110)
    print("[분석3] 기간 3분할 교차검증 (2014~2018 / 2019~2022 / 2023~현재) — 전략 순위가 유지되는가")
    print("=" * 110)

    univ_symbols = list(symbol_arrays.keys())
    period_cagr_avg: Dict[str, Dict[str, Optional[float]]] = {}  # period_label -> strat -> avg cagr

    for label, start, end in PERIOD_SPLITS_3:
        print(f"\n  === {label} ===")
        print(f"  {'전략':<32} {'CAGR%':>8} {'MDD%':>8} {'순위(CAGR)':>10}")
        cagr_by_strat = {}
        mdd_by_strat = {}
        for strat in STRATEGY_ORDER:
            cagrs, mdds = [], []
            for sym in univ_symbols:
                trades, equity = results[strat][sym]
                dts, eq = bls.slice_equity(symbol_arrays[sym]["dates_ts"], equity, start, end)
                if dts is None:
                    continue
                sm = bls.summarize_equity(dts, eq)
                if sm["cagr_pct"] is not None:
                    cagrs.append(sm["cagr_pct"])
                if sm["mdd_pct"] is not None:
                    mdds.append(sm["mdd_pct"])
            cagr_by_strat[strat] = float(np.mean(cagrs)) if cagrs else None
            mdd_by_strat[strat] = float(np.mean(mdds)) if mdds else None
        # 순위 매기기 (CAGR 내림차순, None은 최하위)
        ranked = sorted(
            STRATEGY_ORDER,
            key=lambda s: (cagr_by_strat[s] is None, -(cagr_by_strat[s] or 0)),
        )
        rank_of = {s: i + 1 for i, s in enumerate(ranked)}
        for strat in STRATEGY_ORDER:
            print(f"  {STRATEGY_LABELS[strat]:<32} {fmt(cagr_by_strat[strat]):>8} {fmt(mdd_by_strat[strat]):>8} {rank_of[strat]:>10}")
        period_cagr_avg[label] = cagr_by_strat

    print()
    print("-" * 110)
    print("[출력3-1] 구간간 CAGR 순위 상관 (Spearman, 1에 가까울수록 순위 유지)")
    print("-" * 110)
    labels = [lbl for lbl, _, _ in PERIOD_SPLITS_3]
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            l1, l2 = labels[i], labels[j]
            s1 = pd.Series({s: period_cagr_avg[l1][s] for s in STRATEGY_ORDER})
            s2 = pd.Series({s: period_cagr_avg[l2][s] for s in STRATEGY_ORDER})
            valid = s1.notna() & s2.notna()
            if valid.sum() < 2:
                corr = None
            else:
                # scipy 미설치 환경 대응: Spearman = 값을 순위로 변환한 뒤 피어슨 상관
                # (pandas.Series.corr(method="spearman")은 내부적으로 scipy.stats.spearmanr을
                # 요구해 ModuleNotFoundError가 나므로, 수학적으로 동일한 방식으로 직접 계산)
                corr = s1[valid].rank().corr(s2[valid].rank())
            print(f"  {l1} vs {l2}: 순위상관 = {fmt(corr, nd=3) if corr is not None else 'N/A'}")
    print()


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="주식 LONG 전략 백테스트 — 포트폴리오 MDD / KOSPI 31년 위기 / 기간3분할")
    parser.add_argument("--start", default="2014-06-01")
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--min-bars", type=int, default=2900)
    parser.add_argument("--symbols", default=None, help="쉼표구분 코드로 유니버스 선정을 대체(디버깅용)")
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--index-start", default="1995-01-01", help="분석2(KOSPI 지수 31년) 시작일")
    args = parser.parse_args()

    print(f"[INFO] 유니버스 기간: {args.start} ~ 현재  /  지수 기간: {args.index_start} ~ 현재", file=sys.stderr)

    # ---- 유니버스 선정 (분석1, 분석3 공용) ----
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
    skipped_fetch_fail, skipped_short = [], []
    for i, code in enumerate(codes):
        df = bls.load_symbol(code, args.start)
        if df is None:
            skipped_fetch_fail.append(code)
            continue
        if len(df) < args.min_bars:
            skipped_short.append((code, len(df)))
            continue
        symbol_arrays[code] = bls.prepare_arrays(df, regime_series)
        if (i + 1) % 20 == 0:
            print(f"[INFO] {i + 1}/{len(codes)} 종목 로드 진행...", file=sys.stderr)

    print(
        f"[INFO] 유니버스 확정: {len(symbol_arrays)}/{len(codes)}종목 사용 "
        f"(조회실패 {len(skipped_fetch_fail)}, 상장이력부족 {len(skipped_short)})",
        file=sys.stderr,
    )
    if not symbol_arrays:
        print("[ERROR] 유효 종목 없음. 종료.", file=sys.stderr)
        sys.exit(1)

    print()
    print("#" * 110)
    print("# 주식 LONG 전략 — 포트폴리오 MDD / KOSPI 31년 위기 / 기간3분할 종합 검증")
    print("#" * 110)
    print(f"유니버스: {len(symbol_arrays)}종목  (min_bars={args.min_bars}, start={args.start})")
    print()

    # ---- 분석1 (심볼별 시뮬레이션 결과를 분석3에서도 재사용) ----
    results_full: Dict[str, Dict[str, Tuple[List[Dict], np.ndarray]]] = {s: {} for s in STRATEGY_ORDER}
    for idx, (sym, d) in enumerate(symbol_arrays.items()):
        r = run_all_strategies(d, args.dca_monthly)
        for strat in STRATEGY_ORDER:
            results_full[strat][sym] = r[strat]
        if (idx + 1) % 20 == 0:
            print(f"[INFO] 유니버스 시뮬레이션 {idx + 1}/{len(symbol_arrays)} 종목 완료...", file=sys.stderr)
    print("[INFO] 유니버스 시뮬레이션 완료.", file=sys.stderr)

    _print_analysis1_from_results(symbol_arrays, results_full)

    # ---- 분석2 ----
    analysis2_kospi_crisis(args.index_start, args.dca_monthly)

    # ---- 분석3 (분석1과 동일 results_full 재사용, 재시뮬레이션 안 함) ----
    analysis3_period_split3(symbol_arrays, results_full)

    # ---- 종합 ----
    print("=" * 110)
    print("[종합]")
    print("=" * 110)
    print(
        "위 [분석1]/[분석2]/[분석3] 표를 직접 확인해 다음을 판단할 것:\n"
        "  1) [분석1] 포트폴리오 합산 MDD가 15% 이내로 내려온 전략이 있는가\n"
        "     (있다면 한계(a)가 뒤집혀 1차의 '전부 실패' 결론이 무효화됨).\n"
        "  2) [분석2] 4개 위기구간 각각에서 B&H MDD 대비 더 낮은 MDD·더 짧은 회복기간을\n"
        "     동시에 보이는 전략이 있는가(있다면 '위기에 안 녹는 전략' 후보).\n"
        "  3) [분석3] 구간간 CAGR 순위상관이 1에 가까운 전략 순서가 3구간 내내\n"
        "     유지되는가, 아니면 구간마다 승자가 바뀌는가.\n"
        "  네 조건(1차 CAGR 우위, 1의 MDD 통과, 2의 위기방어, 3의 순위안정)을 모두\n"
        "  동시에 만족하는 전략이 있으면 그것이 '세 관점 일관 우수'이고, 없으면 그\n"
        "  사실(엇갈림) 자체가 결론이다 — 표에 없는 답을 이 섹션에서 지어내지 않는다."
    )
    print("=" * 110)


def _print_analysis1_from_results(symbol_arrays, results_full):
    """analysis1_portfolio_mdd()와 동일 출력이지만, main()에서 이미 만든 results_full을
    재사용해 시뮬레이션 중복 실행을 피한다."""
    print("=" * 110)
    print("[분석1] 포트폴리오 MDD — 유니버스를 단일 동일가중 포트폴리오로 합산")
    print("=" * 110)
    print(f"유니버스: {len(symbol_arrays)}종목 (1차와 동일 선정 기준/기간/수수료)")
    print()

    univ_symbols = list(symbol_arrays.keys())

    print("-" * 110)
    print("[대조] 심볼별 지표 평균 (1차 방식 재현 — 종목당 단독 포지션 지표의 평균)")
    print("-" * 110)
    header = f"{'전략':<32} {'CAGR%':>8} {'MDD%':>8} {'샤프':>7}"
    print(header)
    print("-" * len(header))
    symbol_avg_mdd: Dict[str, Optional[float]] = {}
    for strat in STRATEGY_ORDER:
        cagrs, mdds, sharpes = [], [], []
        for sym in univ_symbols:
            trades, equity = results_full[strat][sym]
            dates_ts = symbol_arrays[sym]["dates_ts"]
            sm = bls.summarize_equity(dates_ts, equity)
            if sm["cagr_pct"] is not None:
                cagrs.append(sm["cagr_pct"])
            if sm["mdd_pct"] is not None:
                mdds.append(sm["mdd_pct"])
            if sm["sharpe"] is not None:
                sharpes.append(sm["sharpe"])
        cagr_avg = float(np.mean(cagrs)) if cagrs else None
        mdd_avg = float(np.mean(mdds)) if mdds else None
        sharpe_avg = float(np.mean(sharpes)) if sharpes else None
        symbol_avg_mdd[strat] = mdd_avg
        print(f"{STRATEGY_LABELS[strat]:<32} {fmt(cagr_avg):>8} {fmt(mdd_avg):>8} {fmt(sharpe_avg, nd=2):>7}")
    print()

    print("-" * 110)
    print(f"[신규] 포트폴리오 합산 지표 (유니버스 일별 총자산 합계 하나의 곡선, 북극성 MDD≤{NORTH_STAR_MDD_LIMIT:.0f}% 판정)")
    print("-" * 110)
    header2 = f"{'전략':<32} {'CAGR%':>8} {'MDD%':>8} {'샤프':>7} {'MDD변화(대조대비)':>18} {'북극성':>8}"
    print(header2)
    print("-" * len(header2))
    for strat in STRATEGY_ORDER:
        sym_equities = {sym: (symbol_arrays[sym]["dates_ts"], results_full[strat][sym][1]) for sym in univ_symbols}
        p_dates, p_equity = build_portfolio_equity(sym_equities)
        if p_dates is None:
            print(f"{STRATEGY_LABELS[strat]:<32} 포트폴리오 곡선 생성 실패")
            continue
        sm = bls.summarize_equity(p_dates, p_equity)
        verdict = "PASS" if (sm["mdd_pct"] is not None and sm["mdd_pct"] <= NORTH_STAR_MDD_LIMIT) else "FAIL"
        mdd_delta = None
        if sm["mdd_pct"] is not None and symbol_avg_mdd[strat] is not None:
            mdd_delta = sm["mdd_pct"] - symbol_avg_mdd[strat]
        print(
            f"{STRATEGY_LABELS[strat]:<32} {fmt(sm['cagr_pct']):>8} {fmt(sm['mdd_pct']):>8} "
            f"{fmt(sm['sharpe'], nd=2):>7} {fmt(mdd_delta):>18} {verdict:>8}"
        )
    print()


if __name__ == "__main__":
    main()
