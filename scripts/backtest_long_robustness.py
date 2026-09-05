# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_long_robustness.py

r"""
주식 LONG 트랙 전략 백테스트 — 결과의 강건성(robustness) 검증: "운인가 실력인가"

배경: backtest_long_strategies.py(74종목×12년, 심볼별 지표 평균)와
backtest_long_crisis.py(포트폴리오 MDD/KOSPI 31년/기간3분할)로 "어떤 전략도
CAGR에서 B&H를 못 이긴다"는 결론을 얻었다. 그런데 이 결론은 특정 시작일·
특정 종료일(2014-06-01~현재)·특정 74종목(오늘 기준 시총상위, 생존편향 가능)
이라는 "단 하나의 시나리오"에서 나온 것이다. 사용자 문제제기: "B&H는 무엇을
언제 사서 얼마나 들고 있느냐에 따라 천차만별 아니냐" — 실제로 기간 2분할에서
B&H CAGR이 2.69%(2014-2020) vs 22.16%(2021-현재)로 8배 차이가 났다(운 개입
가능성의 방증). 이 스크립트는 "시작시점"과 "종목선택"이라는 두 축의 운을
제거했을 때도 기존 결론(B&H 우위)이 유지되는지 검증한다.

의존성: FinanceDataReader (venv 설치됨, 백테스트 전용).
제거법: `venv/bin/pip uninstall finance-datareader` (프로덕션 코드는 이 패키지에
의존하지 않음 — src/ 하위 어디에서도 import 되지 않음, 백테스트 스크립트 전용).

읽기 전용: 파일 쓰기 없음. 표준출력(결과표)/표준에러(진행상황)만 사용.

─────────────────────────────────────────────────────────────
재사용 (중복 구현 없음 — 아래 함수/상수를 그대로 import해서 씀)
─────────────────────────────────────────────────────────────
  from backtest_long_strategies (as bls):
    - select_universe() / load_symbol() / prepare_arrays()  : 유니버스·데이터 준비
    - run_bnh/run_pullback/run_dca/run_dip/run_mixed/run_trend
      : 전략 시뮬레이션 6종 그대로 재사용 (진입/청산 조건, 수수료, look-ahead
        방지 로직 전부 backtest_long_strategies.py와 동일 — 재구현 없음)
    - summarize_equity()  : CAGR/MDD/샤프 산출
    - STRATEGY_ORDER/STRATEGY_LABELS/MIXED_DIP_X/fmt
    - bls.bkl.classify_regime()  (재귀 재사용, backtest_kis_long.py 경유)
  from backtest_long_crisis (as blc):
    - run_all_strategies()     : 심볼 1개에 전략 7종(BH 포함) 전부 실행하는 디스패처.
      분석2(종목 무작위 샘플링)·교차검증 섹션에서 "전체 기간 그대로" 시뮬레이션할 때
      재사용 (분석1의 시작일 슬라이싱에는 안 씀 — 아래 설명)
    - build_portfolio_equity() : 여러 심볼의 일별 자본곡선을 outer-join 합산해
      단일 포트폴리오 곡선을 만드는 함수. 분석2(무작위 10종목 포트폴리오 구성)에 재사용.

이 스크립트에서 새로 구현한 것 (신규 로직, 중복 아님):
  - run_start_date_sweep() : 분석1(시작시점 무작위화)의 핵심. bls의 run_* 함수들은
    그대로 두고, "심볼의 지표 배열을 [start_idx : start_idx+horizon_bars] 구간으로
    슬라이스한 뒤 그 슬라이스를 통째로 run_bnh/run_pullback/... 에 넘긴다"는 방식으로
    "그 날짜에 그 전략을 처음부터 새로 시작했다면"을 재현한다. 이게 look-ahead가
    아닌 이유: RSI/BB/MA100/MA200/running_high는 전부 rolling(과거 N일)이라 슬라이스
    시작일 이전 데이터로 계산된 값이고(즉 "그 날 시점에 실제로 관측 가능했던 값"),
    슬라이스는 "그 값들을 어디서부터 잘라서 쓰느냐"만 바꾼다 — 전략 로직 자체를
    새로 구현하지 않았으므로 원 스크립트의 진입/청산/수수료 조건과 100% 동일하다.
    (전략별 재구현이 아니라 "같은 함수를 다른 구간에 재적용"이라는 점이 이 스크립트의
    유일한 신규 아이디어.)
  - dist_stats() : 리스트의 중앙값/25·75분위/최소/최대/평균/손실확률(<0 비율) 집계.
  - sample_portfolio_universe() : 분석2 — 74종목 중 무작위 N종목을 200회 뽑아
    build_portfolio_equity()로 포트폴리오를 구성하고 CAGR/MDD 분포를 뽑는다.
  - 교차검증 섹션: blc.run_all_strategies()로 "슬라이싱 없이 전체 12년"을 그대로
    돌려 심볼별 평균 CAGR/MDD를 집계 — backtest_long_strategies.py 최초 실행
    결과(작업지시서에 기재된 참고값, REFERENCE_CAGR_12Y/REFERENCE_MDD_12Y)와
    나란히 출력해 "이 스크립트의 재사용 방식이 원 스크립트와 같은 숫자를 내는가"를
    눈으로 확인할 수 있게 한다.

─────────────────────────────────────────────────────────────
분석1(시작시점 무작위화) 샘플링 방식과 계산량 근거
─────────────────────────────────────────────────────────────
유니버스 74종목 × 보유기간(1/3/5년) × 시작일 후보 × 전략 7종을 전부 도는 구조.
시작일 후보를 "모든 거래일"로 하면 심볼당 최대 (전체봉수-호라이즌봉수)개
(예: 3년 보유는 대략 2900-756≈2150개) → 74종목×2150×7전략 ≈ 111만 회 시뮬레이션
(호라이즌 안의 일별 루프까지 포함하면 수억 스텝) → 개인 PC에서 비현실적.
그래서 기본값 --start-stride=20 (20거래일=약 한 달 간격)으로 시작일을 샘플링한다.
20거래일 간격이어도 74종목 × (호라이즌별 약 80~140개 시작일) 조합이 풀링되므로
표본 수는 여전히 수천~1만 단위로 분포(중앙값/사분위/손실확률) 추정에 충분하다.
이 간격은 --start-stride 로 조정 가능(작을수록 정밀·느림, 크면 빠르되 표본 감소 —
CLI에 그대로 노출해 문서화).

CLI:
  python scripts/backtest_long_robustness.py
      [--start 2014-06-01] [--top-n 100] [--min-bars 2900]
      [--symbols 005930,000660,...] [--dca-monthly 100000]
      [--holding-years 1,3,5] [--start-stride 20]
      [--n-samples 200] [--portfolio-size 10] [--seed 42]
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

import backtest_long_strategies as bls  # noqa: E402  (재사용: 유니버스/전략시뮬/집계)
import backtest_long_crisis as blc  # noqa: E402  (재사용: run_all_strategies/build_portfolio_equity)
import FinanceDataReader as fdr  # noqa: E402

STRATEGY_ORDER = bls.STRATEGY_ORDER
STRATEGY_LABELS = bls.STRATEGY_LABELS
fmt = bls.fmt

TRADING_DAYS_PER_YEAR = 252

# 작업지시서(work_order)에 기재된 1차 실행 결과 — 이 스크립트의 "슬라이싱 재사용"
# 방식이 원 스크립트와 동일한 숫자를 내는지 눈으로 대조하기 위한 참고값(재계산 아님).
REFERENCE_CAGR_12Y = {
    "BH": 10.66, "PULLBACK": 0.99, "DCA": 9.97,
    "DIP5": 7.26, "DIP10": 6.81, "MIXED": 4.38, "TREND": 5.57,
}


# ──────────────────────────────────────────────
# 집계 헬퍼 (신규)
# ──────────────────────────────────────────────


def dist_stats(values: List[float]) -> Dict:
    vals = [v for v in values if v is not None and not (isinstance(v, float) and np.isnan(v))]
    n = len(vals)
    if n == 0:
        return dict(n=0, median=None, p10=None, p25=None, p75=None, min=None, max=None, mean=None, loss_prob=None)
    arr = np.asarray(vals, dtype=float)
    return dict(
        n=n,
        median=float(np.median(arr)),
        p10=float(np.percentile(arr, 10)),
        p25=float(np.percentile(arr, 25)),
        p75=float(np.percentile(arr, 75)),
        min=float(np.min(arr)),
        max=float(np.max(arr)),
        mean=float(np.mean(arr)),
        loss_prob=float(np.mean(arr < 0)) * 100,
    )


def print_dist_row(label: str, ds: Dict):
    print(
        f"{label:<32} n={ds['n']:>6}  중앙값={fmt(ds['median']):>8}  p25={fmt(ds['p25']):>8}  "
        f"p75={fmt(ds['p75']):>8}  최소={fmt(ds['min']):>9}  최대={fmt(ds['max']):>9}  "
        f"손실확률={fmt(ds['loss_prob']):>7}%"
    )


# ──────────────────────────────────────────────
# 분석1: 시작시점 무작위화 (신규 — bls의 run_* 함수를 슬라이스에 재적용)
# ──────────────────────────────────────────────


def run_start_date_sweep(
    symbol_arrays: Dict[str, Dict],
    holding_years: List[float],
    stride: int,
    dca_monthly: float,
) -> Tuple[Dict[float, Dict[str, List[float]]], Dict[float, Dict[str, List[int]]]]:
    """(전략별 CAGR% 풀링 딕셔너리, 전략별 B&H상회 여부(0/1) 풀링 딕셔너리)를
    holding_years 별로 반환. 한 (심볼, 시작일) 슬라이스 안에서 7전략을 동시에 계산해
    B&H 페어 비교가 "정확히 같은 구간"끼리 이뤄지게 한다."""
    pooled_cagr: Dict[float, Dict[str, List[float]]] = {hy: {s: [] for s in STRATEGY_ORDER} for hy in holding_years}
    beat_bh: Dict[float, Dict[str, List[int]]] = {hy: {s: [] for s in STRATEGY_ORDER if s != "BH"} for hy in holding_years}

    n_symbols = len(symbol_arrays)
    for sym_idx, (sym, d) in enumerate(symbol_arrays.items()):
        dates, close = d["dates"], d["close"]
        dates_ts = d["dates_ts"]
        rsi, bb_lower, ma100, ma200 = d["rsi"], d["bb_lower"], d["ma100"], d["ma200"]
        running_high, regime = d["running_high"], d["regime"]
        n = len(close)

        for hy in holding_years:
            horizon_bars = round(hy * TRADING_DAYS_PER_YEAR)
            if n <= horizon_bars:
                continue
            for start_idx in range(0, n - horizon_bars, stride):
                end_idx = start_idx + horizon_bars  # 슬라이스 끝(포함) -> [start_idx:end_idx+1]
                sl = slice(start_idx, end_idx + 1)

                s_dates, s_close = dates[sl], close[sl]
                s_dts = dates_ts[sl]
                s_rsi, s_bb, s_ma100, s_ma200 = rsi[sl], bb_lower[sl], ma100[sl], ma200[sl]
                s_rh, s_reg = running_high[sl], regime[sl]

                cagr_by_strat: Dict[str, Optional[float]] = {}
                _, e = bls.run_bnh(s_dates, s_close)
                cagr_by_strat["BH"] = bls.summarize_equity(s_dts, e)["cagr_pct"]
                _, e = bls.run_pullback(s_dates, s_close, s_rsi, s_bb, s_ma100, s_reg)
                cagr_by_strat["PULLBACK"] = bls.summarize_equity(s_dts, e)["cagr_pct"]
                _, e = bls.run_dca(s_dates, s_close, dca_monthly)
                cagr_by_strat["DCA"] = bls.summarize_equity(s_dts, e)["cagr_pct"]
                _, e = bls.run_dip(s_dates, s_close, s_rh, s_reg, 0.05)
                cagr_by_strat["DIP5"] = bls.summarize_equity(s_dts, e)["cagr_pct"]
                _, e = bls.run_dip(s_dates, s_close, s_rh, s_reg, 0.10)
                cagr_by_strat["DIP10"] = bls.summarize_equity(s_dts, e)["cagr_pct"]
                _, e = bls.run_mixed(s_dates, s_close, s_rsi, s_bb, s_ma100, s_rh, s_reg, bls.MIXED_DIP_X)
                cagr_by_strat["MIXED"] = bls.summarize_equity(s_dts, e)["cagr_pct"]
                _, e = bls.run_trend(s_dates, s_close, s_ma200, s_reg)
                cagr_by_strat["TREND"] = bls.summarize_equity(s_dts, e)["cagr_pct"]

                for strat in STRATEGY_ORDER:
                    c = cagr_by_strat[strat]
                    if c is not None and not np.isnan(c):
                        pooled_cagr[hy][strat].append(c)

                bh_c = cagr_by_strat["BH"]
                if bh_c is not None and not np.isnan(bh_c):
                    for strat in STRATEGY_ORDER:
                        if strat == "BH":
                            continue
                        c = cagr_by_strat[strat]
                        if c is not None and not np.isnan(c):
                            beat_bh[hy][strat].append(1 if c > bh_c else 0)

        if (sym_idx + 1) % 10 == 0:
            print(f"[INFO] 분석1 진행: {sym_idx + 1}/{n_symbols}종목 완료...", file=sys.stderr)

    return pooled_cagr, beat_bh


# ──────────────────────────────────────────────
# 분석2: 종목 선택 운 제거 (신규 — blc.build_portfolio_equity 재사용)
# ──────────────────────────────────────────────


def sample_portfolio_universe(
    univ_symbols: List[str],
    full_results: Dict[str, Dict[str, Tuple[List[Dict], np.ndarray]]],
    dates_ts_by_symbol: Dict[str, pd.DatetimeIndex],
    n_samples: int,
    portfolio_size: int,
    seed: int,
) -> Dict[str, Dict]:
    """전략별로 n_samples회, 무작위 portfolio_size종목을 뽑아 동일가중 포트폴리오
    자본곡선(blc.build_portfolio_equity)을 만들고 CAGR/MDD를 집계."""
    rng = np.random.default_rng(seed)
    out: Dict[str, Dict] = {}
    for strat in STRATEGY_ORDER:
        cagrs, mdds = [], []
        for rep in range(n_samples):
            chosen = rng.choice(univ_symbols, size=portfolio_size, replace=False)
            sym_equities = {
                sym: (dates_ts_by_symbol[sym], full_results[sym][strat][1]) for sym in chosen
            }
            p_dates, p_equity = blc.build_portfolio_equity(sym_equities)
            if p_dates is None:
                continue
            sm = bls.summarize_equity(p_dates, p_equity)
            if sm["cagr_pct"] is not None:
                cagrs.append(sm["cagr_pct"])
            if sm["mdd_pct"] is not None:
                mdds.append(sm["mdd_pct"])
        out[strat] = dict(cagr=dist_stats(cagrs), mdd=dist_stats(mdds))
    return out


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="주식 LONG 전략 강건성 검증 — 시작시점/종목선택 운 제거")
    parser.add_argument("--start", default="2014-06-01")
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--min-bars", type=int, default=2900)
    parser.add_argument("--symbols", default=None, help="쉼표구분 코드로 유니버스 선정을 대체(디버깅용)")
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--holding-years", default="1,3,5", help="분석1 보유기간(년), 쉼표구분")
    parser.add_argument("--start-stride", type=int, default=20, help="분석1 시작일 샘플링 간격(거래일)")
    parser.add_argument("--n-samples", type=int, default=200, help="분석2 무작위 포트폴리오 반복횟수")
    parser.add_argument("--portfolio-size", type=int, default=10, help="분석2 포트폴리오 종목수")
    parser.add_argument("--seed", type=int, default=42, help="난수 시드(재현성)")
    args = parser.parse_args()

    holding_years = [float(x.strip()) for x in args.holding_years.split(",") if x.strip()]
    summary_horizon = 3.0 if 3.0 in holding_years else holding_years[0]

    print(f"[INFO] 기간: {args.start} ~ 현재  /  보유기간후보: {holding_years}  /  시작일간격: {args.start_stride}거래일", file=sys.stderr)

    # ---- 유니버스 ----
    if args.symbols:
        codes = [s.strip() for s in args.symbols.split(",") if s.strip()]
        names = {c: c for c in codes}
        print(f"[INFO] --symbols 로 유니버스 대체: {len(codes)}종목", file=sys.stderr)
    else:
        print("[INFO] KOSPI 시총 상위 종목 선정 중 (우선주 제외)...", file=sys.stderr)
        codes, names = bls.select_universe(args.top_n)
        print(f"[INFO] 유니버스 후보: {len(codes)}종목 (시총 상위 {args.top_n}, 우선주 제외)", file=sys.stderr)

    print("[INFO] KOSPI(KS11, 국면분류용) 조회 중...", file=sys.stderr)
    kospi = fdr.DataReader("KS11", args.start)
    regime_series = bls.bkl.classify_regime(kospi)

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

    univ_symbols = list(symbol_arrays.keys())
    dates_ts_by_symbol = {s: symbol_arrays[s]["dates_ts"] for s in univ_symbols}

    print()
    print("#" * 110)
    print("# 주식 LONG 전략 강건성 검증 — 시작시점 무작위화 / 종목선택 운 제거 / 순위 안정성")
    print("#" * 110)
    print(f"유니버스: {len(symbol_arrays)}종목  (min_bars={args.min_bars}, start={args.start})")
    print(f"보유기간 후보: {holding_years}년  시작일 샘플링 간격: {args.start_stride}거래일  난수시드: {args.seed}")
    print()

    # ──────────────────────────────────────────
    # 교차검증: 슬라이싱 없이 "전체 12년"을 blc.run_all_strategies로 그대로 돌려
    # backtest_long_strategies.py 1차 실행 결과(작업지시서 기재값)와 대조
    # ──────────────────────────────────────────
    print("[INFO] 교차검증용 전체기간(무슬라이싱) 시뮬레이션 실행 중...", file=sys.stderr)
    full_results: Dict[str, Dict[str, Tuple[List[Dict], np.ndarray]]] = {}
    for idx, (sym, d) in enumerate(symbol_arrays.items()):
        full_results[sym] = blc.run_all_strategies(d, args.dca_monthly)
        if (idx + 1) % 20 == 0:
            print(f"[INFO] 교차검증 시뮬레이션 {idx + 1}/{len(symbol_arrays)}종목 완료...", file=sys.stderr)

    print("-" * 110)
    print("[교차검증] 전체기간(무슬라이싱) 심볼별 평균 CAGR% — 이 스크립트가 재사용한 run_* 함수가")
    print("           원 스크립트(backtest_long_strategies.py)와 같은 결과를 내는지 대조 (참고값은 작업지시서 기재치)")
    print("-" * 110)
    header = f"{'전략':<32} {'이번실행 CAGR%':>16} {'참고값(1차실행) CAGR%':>22} {'차이%p':>10}"
    print(header)
    for strat in STRATEGY_ORDER:
        cagrs = []
        for sym in univ_symbols:
            sm = bls.summarize_equity(dates_ts_by_symbol[sym], full_results[sym][strat][1])
            if sm["cagr_pct"] is not None:
                cagrs.append(sm["cagr_pct"])
        cur = float(np.mean(cagrs)) if cagrs else None
        ref = REFERENCE_CAGR_12Y.get(strat)
        diff = (cur - ref) if (cur is not None and ref is not None) else None
        print(f"{STRATEGY_LABELS[strat]:<32} {fmt(cur):>16} {fmt(ref):>22} {fmt(diff):>10}")
    print(
        "  (주: 유니버스는 실행 시점의 시가총액 순위로 재선정되므로 74종목 구성 자체가\n"
        "   1차 실행 때와 완전히 같으리라는 보장은 없다 — '대략 일치'가 기준이며,\n"
        "   구성종목이 달라졌다면 차이가 종목 구성 변화 때문인지 로직 문제인지\n"
        "   별도 확인이 필요하다.)"
    )
    print()

    # ──────────────────────────────────────────
    # 분석1: 시작시점 무작위화
    # ──────────────────────────────────────────
    print("=" * 110)
    print("[분석1] 시작시점 무작위화 — 12년 구간 안에서 시작일을 이동시키며 보유기간별 CAGR 분포")
    print("=" * 110)
    print(f"[INFO] 분석1 시뮬레이션 시작 (유니버스 {len(symbol_arrays)}종목 × 보유기간 {holding_years} × 시작일간격 {args.start_stride}거래일)...", file=sys.stderr)
    pooled_cagr, beat_bh = run_start_date_sweep(symbol_arrays, holding_years, args.start_stride, args.dca_monthly)
    print("[INFO] 분석1 시뮬레이션 완료.", file=sys.stderr)

    for hy in holding_years:
        print("-" * 110)
        print(f"[분석1-{hy:g}년] 보유기간 {hy:g}년, 시작일을 이동시킨 CAGR% 분포 (종목×시작일 풀링)")
        print("-" * 110)
        for strat in STRATEGY_ORDER:
            ds = dist_stats(pooled_cagr[hy][strat])
            print_dist_row(STRATEGY_LABELS[strat], ds)
        print()

    # B&H 상회율 (보유기간별)
    print("-" * 110)
    print("[분석1-부가] 보유기간별 B&H 상회율 (같은 종목×같은 시작일 페어 비교, %)")
    print("-" * 110)
    header2 = f"{'전략':<32}" + "".join(f"{f'{hy:g}년':>12}" for hy in holding_years)
    print(header2)
    for strat in STRATEGY_ORDER:
        if strat == "BH":
            continue
        row = f"{STRATEGY_LABELS[strat]:<32}"
        for hy in holding_years:
            pairs = beat_bh[hy][strat]
            rate = (sum(pairs) / len(pairs) * 100) if pairs else None
            row += f"{fmt(rate):>12}"
        print(row)
    print()

    # 중앙값 순위 vs 평균 순위 (summary_horizon 기준)
    print("-" * 110)
    print(f"[분석1-부가] 순위 비교 ({summary_horizon:g}년 보유, 중앙값 기준 순위 vs 평균 기준 순위)")
    print("-" * 110)
    med_of = {s: dist_stats(pooled_cagr[summary_horizon][s])["median"] for s in STRATEGY_ORDER}
    mean_of = {s: dist_stats(pooled_cagr[summary_horizon][s])["mean"] for s in STRATEGY_ORDER}
    rank_med = sorted(STRATEGY_ORDER, key=lambda s: (med_of[s] is None, -(med_of[s] or 0)))
    rank_mean = sorted(STRATEGY_ORDER, key=lambda s: (mean_of[s] is None, -(mean_of[s] or 0)))
    print(f"  중앙값 기준 순위: {' > '.join(STRATEGY_LABELS[s] for s in rank_med)}")
    print(f"  평균값 기준 순위: {' > '.join(STRATEGY_LABELS[s] for s in rank_mean)}")
    print(f"  순위 동일 여부: {'동일' if rank_med == rank_mean else '다름'}")
    print()

    # ──────────────────────────────────────────
    # 분석2: 종목 선택 운 제거
    # ──────────────────────────────────────────
    print("=" * 110)
    print(f"[분석2] 종목 선택 운 제거 — 무작위 {args.portfolio_size}종목 포트폴리오 {args.n_samples}회 반복 (12년 전체기간)")
    print("=" * 110)
    print(f"[INFO] 분석2 무작위 포트폴리오 {args.n_samples}회 반복 실행 중...", file=sys.stderr)
    port_dist = sample_portfolio_universe(
        univ_symbols, full_results, dates_ts_by_symbol, args.n_samples, args.portfolio_size, args.seed
    )
    print("[INFO] 분석2 완료.", file=sys.stderr)

    print("-" * 110)
    print("[분석2] 포트폴리오 CAGR% 분포 (무작위 종목선택 반복)")
    print("-" * 110)
    for strat in STRATEGY_ORDER:
        print_dist_row(STRATEGY_LABELS[strat], port_dist[strat]["cagr"])
    print()
    print("-" * 110)
    print("[분석2] 포트폴리오 MDD% 분포 (무작위 종목선택 반복)")
    print("-" * 110)
    for strat in STRATEGY_ORDER:
        print_dist_row(STRATEGY_LABELS[strat], port_dist[strat]["mdd"])
    print()

    sensitivity = {}
    print("-" * 110)
    print("[분석2] 종목선택 민감도 = 무작위 포트폴리오 CAGR%의 (최대-최소) — 작을수록 '운 좋은 10종목'과")
    print("        '운 나쁜 10종목'의 격차가 작다 = 종목선택에 덜 민감 = 실전 재현 가능성 높음(가정)")
    print("-" * 110)
    for strat in STRATEGY_ORDER:
        ds = port_dist[strat]["cagr"]
        spread = (ds["max"] - ds["min"]) if (ds["max"] is not None and ds["min"] is not None) else None
        sensitivity[strat] = spread
        print(f"  {STRATEGY_LABELS[strat]:<32} 민감도(최대-최소)={fmt(spread)}%p")
    print()

    # ──────────────────────────────────────────
    # [종합]
    # ──────────────────────────────────────────
    print("=" * 110)
    print(f"[종합] {summary_horizon:g}년 보유 기준 분포 + 종목선택 민감도 통합표")
    print("=" * 110)
    header3 = (
        f"{'전략':<32} {f'CAGR중앙값({summary_horizon:g}년)%':>18} {'하위10% CAGR%':>14} "
        f"{'손실확률%':>10} {'B&H상회율%':>11} {'종목선택민감도%p':>16}"
    )
    print(header3)
    print("-" * len(header3))
    for strat in STRATEGY_ORDER:
        ds = dist_stats(pooled_cagr[summary_horizon][strat])
        beat_rate = None
        if strat != "BH":
            pairs = beat_bh[summary_horizon][strat]
            beat_rate = (sum(pairs) / len(pairs) * 100) if pairs else None
        print(
            f"{STRATEGY_LABELS[strat]:<32} {fmt(ds['median']):>18} {fmt(ds['p10']):>14} "
            f"{fmt(ds['loss_prob']):>10} {fmt(beat_rate):>11} {fmt(sensitivity.get(strat)):>16}"
        )
    print()
    print(
        "위 표는 사실만 나열한다 — 어느 전략이 '낫다'는 판단은 이 스크립트가 내리지 않는다.\n"
        "확인할 것: (1) 각 전략의 하위10% CAGR과 손실확률(최악의 경우 방어력),\n"
        "(2) B&H상회율이 50%를 넘는 전략이 있는지(시작시점을 가려도 이기는가),\n"
        "(3) 종목선택민감도가 가장 작은 전략(재현 가능성 관점),\n"
        "(4) 위 [분석1-부가]의 중앙값/평균 순위가 서로 다른지(평균이 소수의 대박 종목에\n"
        "    끌려가는 경우 발생 가능 — 다르다면 어느 쪽을 기준으로 볼지도 사용자 판단 영역."
    )
    print("=" * 110)


if __name__ == "__main__":
    main()
