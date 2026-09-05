# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_blend_dca.py

r"""
"혼합 비중"과 "적립식 계열" 두 가지 사용자 질문 검증 — B&H/추세추종/눌림목(현행)
기존 결과 위에 새로 얹는 백테스트.

배경 (scripts/backtest_trend_optimize.py 분석C, 시작시점 무작위화 3년 보유 결과):
    전략                        CAGR중앙값  하위10%  손실확률  B&H상회율  포트MDD  종목민감도
    B&H                         13.35%    -10.35%   30.0%     -        48.3%    1.96
    추세추종MA200                12.74%     -6.03%   31.4%    50.0%     35.9%    0.87
    추세추종최적(MA100/3일확인)   11.04%     -4.38%   27.1%    34.5%     34.5%    1.19
    눌림목(현행)                 -0.26%     -1.66%   55.7%    27.1%      9.4%    0.42
  -> 31년 단일경로에서의 "추세추종이 B&H 상회"는 경로 우연이었음(시작시점을 재샘플링
     하면 B&H가 중앙값 우위). 이 결과를 바탕으로 사용자가 던진 두 질문:
     (1) B&H와 추세추종을 섞으면 위험은 줄고 수익은 유지되는가?
     (2) "토스 모으기류"(주기적 소액 매수) 변형들은 어떤가?
  을 이 스크립트가 검증한다.

의존성: FinanceDataReader (venv 설치됨, 백테스트 전용).
제거법: `venv/bin/pip uninstall finance-datareader` (프로덕션 코드는 이 패키지에
의존하지 않음 — src/ 하위 어디에서도 import 되지 않음, 백테스트 스크립트 전용).

읽기 전용: 파일 쓰기 없음. 표준출력(결과표)/표준에러(진행상황)만 사용.

─────────────────────────────────────────────────────────────
재사용 (기존 스크립트에서 그대로 import, 중복 구현 안 함)
─────────────────────────────────────────────────────────────
  scripts/backtest_long_strategies.py (bls):
    - select_universe() / load_symbol() / prepare_arrays()  : 유니버스 선정,
      종목 로드, RSI/BB/MA100/MA200/러닝하이(shift(1).cummax())/국면 배열 준비
    - run_bnh() / run_pullback() / run_trend()               : B&H/눌림목/추세추종
      (MA200 기본, 스펙 지시대로 "추세추종은 MA200 기본" 사용) 시뮬레이션 그대로 재사용
    - summarize_equity() / slice_equity() / fmt()
    - 상수: BUY_FEE_RATE/SELL_FEE_RATE/TAX_RATE/POSITION_KRW
  scripts/backtest_long_crisis.py (blc):
    - build_portfolio_equity() : 여러 심볼 자본곡선을 outer-join 합산해 단일
      포트폴리오 자본곡선을 만드는 함수. 분석1(혼합)의 "유니버스 B&H/추세추종
      포트폴리오 곡선"과 종목민감도 서브포트폴리오 둘 다 이 함수 재사용.
    - compute_drawdown_episode() / CRISIS_PERIODS / fmt_date()
  scripts/backtest_trend_optimize.py (bto):
    - rolling_window_cagrs() / summarize_cagr_distribution() : 시작시점
      무작위화(분석C 방식) — 1/3/5년 보유, 20거래일 간격 시작점 이동. 재사용.
    - crisis_avg_mdd() : KOSPI31년 단일곡선의 4대 위기 평균 MDD.
    - analysis_d_symbol_sensitivity() : 무작위 10종목 서브포트폴리오 반복 →
      CAGR 표준편차("종목민감도"). B&H/추세추종/눌림목 기준선 3개는 이 함수를
      그대로 호출해 재사용(자체 출력도 겸함). 혼합/적립식은 아래 신규 함수 사용.
    - 상수: STEP_TRADING_DAYS(=20)/HOLDING_YEARS_OPTIONS(=[1,3,5])

이 스크립트에서 새로 구현한 것 (중복 아님, 신규 로직 — 기존 스크립트엔 없음)
─────────────────────────────────────────────────────────────
[분석1: 혼합 비중]
  - build_blend_curve()      : 두 정규화(1.0 시작) 수익률 배열을 목표비중대로
    섞어 "리밸런싱 있음(연 1회, 캘린더 연도 첫 거래일)"/"없음(최초 배분 후 방치)"
    두 버전의 단일 자본곡선을 만든다. 신규(기존에 두 전략을 섞는 로직이 없었음).
  - cagr_distribution_vs_bh(): rolling_window_cagrs()로 만든 (start,end,cagr)
    창을 같은 (start,end) 키로 B&H 창과 매칭해 B&H상회율까지 낸다. bto의
    analysis_c_start_randomization() 내부 로직과 같은 발상이지만 그 함수는
    출력 형식이 고정돼 있어 혼합 10개 조합에 맞게 얇게 재작성함(계산 로직
    자체는 rolling_window_cagrs/summarize_cagr_distribution 그대로 재사용).
  - analysis1_blend_sensitivity(): bto.analysis_d_symbol_sensitivity()와
    같은 방식(무작위 10종목, 고정시드 반복)이지만 "두 전략의 서브포트폴리오를
    만들어 그 위에서 블렌드"해야 해서 신규 작성(단일 전략만 다루는 기존 함수로는
    표현 불가).

[분석2: 적립식 계열]
  - build_price_index()      : 여러 종목의 정규화(각 종목 자기 첫날=1.0) 종가를
    겹치는 날짜(inner-join) 구간에서 동일가중 평균해 "합성 시장가격 지수"를
    만든다. DCA류는 "얼마짜리 종목을 얼마나 사는가"가 아니라 "시장 전체를
    주기적으로 조금씩 사는가"를 묻는 전략이라 74종목 개별 포지션이 아니라
    이 지수 하나에 적립하는 것으로 정의(문서화된 가정). 위기구간(31년)엔 이
    합성 대신 KOSPI 지수(KS11) 실제 종가를 그대로 씀(진짜 지수가 있으므로
    합성할 필요 없음).
  - run_dca_periodic() / run_dca_trend_filter() / run_dca_dip_weighted() /
    run_dca_trend_hybrid() : 4종 신규 적립 전략 시뮬레이터(아래 "적립 전략
    정의" 참조). 전부 (equity, cashflows, total_invested, final_shares) 반환.
    equity는 "그 시점까지 누적투입액 대비 현재가치 배율 × POSITION_KRW"로
    정규화한 자본곡선(bls.run_dca()가 이미 쓰는 방식 그대로 재사용 — 신규
    납입금 유입이 드로다운을 왜곡하지 않게 하는 관례, bls 문서 참조). cashflows는
    XIRR 계산용 원시 (일자인덱스, 금액) 리스트(음수=투입, 마지막 1개=최종청산
    양수) — 이 정규화 자본곡선과는 별개로, "수익률 크기"는 실제 현금흐름 기반
    XIRR로 따로 계산한다(스펙이 요구한 "IRR 또는 투입가중수익률" 명시 요구사항).
  - xirr()                   : 불규칙 현금흐름의 연환산 내부수익률(자체 구현,
    scipy 없이 이분법으로 NPV(r)=0인 r을 탐색). 방법 명시: MDD/포트폴리오 형상은
    위 "누적투입액 대비 배율" 정규화곡선으로 보고, "수익률 크기"(중앙값/하위10%/
    B&H상회율)는 이 XIRR로 본다 — 이유는 정규화곡선의 CAGR(=(마지막배율)^(365/일수)-1)은
    "그 배율이 첫날부터 있었다면"이라는 가상의 시나리오라 실제 자금이 서서히
    들어온 사실을 무시해 연환산이 부풀거나 줄 수 있음(사실 관계, 임의 결론 아님).
  - generate_windows_by_index(): rolling_window_cagrs()와 동일한 "20거래일
    간격 시작점, N년 후 최초 거래일" 창 생성 로직이지만, DCA류는 창마다 상태를
    리셋하고 처음부터 다시 시뮬레이션해야 하므로 (CAGR 값이 아니라) 배열
    인덱스 (start_idx, end_idx)가 필요해 새로 작성함(계산 로직은 동일, 반환
    타입만 다름 — 중복이라기보다 재사용 불가능한 인터페이스 차이).
  - analysis2_dca_sensitivity(): 무작위 10종목으로 build_price_index() 서브
    합성지수를 만들고 그 위에서 각 적립 전략을 전체기간 1회 실행해 XIRR
    표준편차를 구한다(분석1의 서브포트폴리오 민감도와 같은 발상, DCA용으로 신규).

look-ahead 방지: DIP_WEIGHTED의 "고점"은 bls.prepare_arrays()가 만든
running_high(shift(1).cummax(), 즉 "오늘 이전까지의" 과거 최고치)를 그대로
쓰거나(개별 종목 서브민감도용), 합성지수 자체에 대해서도 동일한 공식
(close.shift(1).cummax())을 새로 적용한다(오늘 종가는 고점 계산에 포함 안 함).
TREND_FILTER/HYBRID의 MA200도 반드시 "윈도우 시작 이전 데이터를 포함한 전체
히스토리에서 미리 계산해둔 배열"을 슬라이싱해서 쓴다(윈도우 시작 시점에 MA200이
워밍업 안 된 것처럼 취급하지 않음 — 실제로는 그 이전부터 시장이 존재했으므로
i번째 윈도우 시작일 이전의 실제 과거 MA를 아는 게 사실에 부합하고, 이 값은
전부 "그 날짜 이전"의 종가만으로 계산되므로 look-ahead가 아님).

적립 전략 정의 (문서화된 가정)
─────────────────────────────────────────────────────────────
  DCA_MONTHLY : 매월 첫 거래일에 정액(--dca-monthly) 매수, 매도 없음.
                bls.run_dca()와 동일 로직(교차검증용으로 이 스크립트 안에 재작성
                — bls.run_dca는 (trades,equity) 2-tuple을 반환해 cashflow가
                없으므로 XIRR 계산에 필요한 원시 현금흐름을 얻으려면 재작성이
                불가피함. 정규화 공식은 동일).
  DCA_WEEKLY  : 매주(ISO 주차 기준) 첫 거래일에 정액 매수. 연간 총 투입액을
                DCA_MONTHLY와 맞추기 위해 주당 금액=월액×12/52(문서화된 가정
                — 다른 금액이면 "빈도 효과"와 "투입액 효과"가 섞여 비교가
                불공정해짐).
  DCA_TREND_FILTER : 매월 첫 거래일에 종가>=MA200이면 매수, 미만이면 그 달은
                건너뜀(현금 대기, 그 달 납입 자체를 하지 않음 — "그 달은 현금
                보유"라는 스펙 문구를 "그 달 분의 신규 납입을 안 한다"로 해석,
                이미 보유한 지분은 매도하지 않음). MA200 워밍업 미형성 구간은
                필터 판단 불가하므로 매수함(순수 DCA와 동일하게 행동).
  DCA_DIP_WEIGHTED : 매월 첫 거래일에 기본금액×배율 매수. 배율=
                min(3, 1+하락률×10) — 하락률=(고점-종가)/고점, 고점은
                shift(1).cummax(). 하락률10%→배율2배, 20%→배율3배(스펙 예시와
                정확히 일치하는 선형식), 20% 초과는 3배로 상한.
  DCA_TREND_HYBRID : 매월 첫 거래일에 정액 납입(항상, 시장 상태 무관) — 이미
                시장에 들어가 있으면(in_position) 그 돈으로 즉시 매수, 아니면
                현금 대기. 그와 별도로 "MA200 상향돌파"가 발생한 날 그동안
                쌓인 대기현금을 전량 매수해 진입(in_position=True), "MA200
                하향이탈"이 발생한 날 보유지분 전량 매도해 현금 전환
                (in_position=False). 최초 상태는 관망(in_position=False,
                첫 골든크로스 때까지 납입액이 현금으로 쌓임)로 가정.

비교 기준(스펙 요구사항 "같은 총 투입금액 기준으로 정규화"):
  DCA류의 "수익률 크기" 지표는 전부 XIRR(자금유입출 실제 시점·금액 반영 연환산
  수익률)이다. 같은 창(window)에서 B&H는 "그 창의 시작일에 전액 일시매수"이므로
  CAGR=IRR과 동일(현금흐름이 2건뿐이라 자명). 따라서 "XIRR(DCA) vs CAGR(B&H,
  같은 창)"의 직접 비교는 방법론적으로 정합적이다(둘 다 "그 창에서 실제로
  경험한 연환산 자금가중 수익률").

CLI:
  python scripts/backtest_blend_dca.py
      [--start 2014-06-01] [--top-n 100] [--min-bars 2900]
      [--symbols 005930,000660,...] [--index-start 1995-01-01]
      [--dca-monthly 100000] [--sensitivity-reps 60] [--seed 42]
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
import backtest_trend_optimize as bto  # noqa: E402  (재사용: 시작시점무작위화/종목민감도)
import FinanceDataReader as fdr  # noqa: E402

# ──────────────────────────────────────────────
# 재사용 상수
# ──────────────────────────────────────────────

BUY_FEE_RATE = bls.BUY_FEE_RATE
SELL_FEE_RATE = bls.SELL_FEE_RATE
TAX_RATE = bls.TAX_RATE
POSITION_KRW = bls.POSITION_KRW
fmt = bls.fmt
CRISIS_PERIODS = blc.CRISIS_PERIODS
INDEX_SYMBOL = blc.INDEX_SYMBOL
STEP_TRADING_DAYS = bto.STEP_TRADING_DAYS
HOLDING_YEARS_OPTIONS = bto.HOLDING_YEARS_OPTIONS

# ──────────────────────────────────────────────
# 분석1(혼합) 파라미터
# ──────────────────────────────────────────────

BLEND_WEIGHTS = [(1.0, 0.0), (0.7, 0.3), (0.5, 0.5), (0.3, 0.7), (0.0, 1.0)]
REBALANCE_OPTIONS = [True, False]
REBALANCE_LABELS = {True: "연1회 리밸런싱", False: "리밸런싱없음(초기배분후 방치)"}

BASELINE_ORDER = ["BH", "TREND", "PULLBACK"]
BASELINE_LABELS = {
    "BH": "B&H(벤치마크)",
    "TREND": "추세추종(MA200 기본)",
    "PULLBACK": "눌림목(현행)",
}

# ──────────────────────────────────────────────
# 분석2(적립식) 파라미터
# ──────────────────────────────────────────────

DCA_VARIANT_LABELS = {
    "DCA_MONTHLY": "정액적립(매월)",
    "DCA_WEEKLY": "정액적립(매주)",
    "DCA_TREND_FILTER": "정액적립+추세필터(MA200 아래 스킵)",
    "DCA_DIP_WEIGHTED": "하락가중적립(최대3배)",
    "DCA_TREND_HYBRID": "적립+추세추종 혼합(MA200 이탈시 전량매도/재돌파 재매수)",
}
DCA_VARIANT_ORDER = list(DCA_VARIANT_LABELS.keys())


def combo_key(w_bh: float, rebalance: bool) -> str:
    reb = "REB" if rebalance else "NOREB"
    return f"W{int(w_bh*100)}_{reb}"


def combo_label(w_bh: float, w_trend: float, rebalance: bool) -> str:
    return f"B&H{int(w_bh*100)}:추세{int(w_trend*100)} / {REBALANCE_LABELS[rebalance]}"


# ──────────────────────────────────────────────
# [분석1] 혼합 비중 — 블렌드 곡선 생성
# ──────────────────────────────────────────────


def build_blend_curve(
    dates_ts: pd.DatetimeIndex, ret_a: np.ndarray, ret_b: np.ndarray, w_a: float, w_b: float, rebalance: bool
) -> np.ndarray:
    """두 전략의 일별 수익률(ret_a/ret_b, 인덱스0은 미사용)을 목표비중대로 섞어
    단일 자본곡선(시작값=1.0)을 만든다. rebalance=True면 캘린더 연도가 바뀌는
    첫 거래일마다 목표비중으로 재조정, False면 최초 배분 후 순수 각자 수익률로
    방치(no-rebalance 벤치마크형 혼합)."""
    n = len(dates_ts)
    equity = np.empty(n)
    val_a = w_a
    val_b = w_b
    equity[0] = val_a + val_b
    years = dates_ts.year.to_numpy()
    for i in range(1, n):
        val_a *= 1.0 + ret_a[i]
        val_b *= 1.0 + ret_b[i]
        if rebalance and years[i] != years[i - 1]:
            total = val_a + val_b
            val_a = w_a * total
            val_b = w_b * total
        equity[i] = val_a + val_b
    return equity


def cagr_distribution_vs_bh(
    dts: pd.DatetimeIndex, eq: np.ndarray, bh_dts: pd.DatetimeIndex, bh_eq: np.ndarray, holding_years: int, step: int
) -> Dict:
    """rolling_window_cagrs()(bto 재사용)로 만든 (start,end,cagr) 창을 같은
    (start,end) 키의 B&H 창과 매칭해 분포 통계 + B&H상회율까지 계산."""
    windows = bto.rolling_window_cagrs(dts, eq, holding_years, step)
    bh_map = {(s, e): c for s, e, c in bto.rolling_window_cagrs(bh_dts, bh_eq, holding_years, step)}
    cagrs = [c for _, _, c in windows]
    dist = bto.summarize_cagr_distribution(cagrs)
    beats, cnt = 0, 0
    for s, e, c in windows:
        bc = bh_map.get((s, e))
        if bc is None:
            continue
        cnt += 1
        if c > bc:
            beats += 1
    dist["beat_bh_pct"] = (beats / cnt * 100) if cnt else None
    return dist


def analysis1_blend_sensitivity(
    per_symbol_bh: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]],
    per_symbol_trend: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]],
    n_symbols: int,
    n_reps: int,
    seed: int,
) -> Dict[str, Dict]:
    """무작위 10종목 서브포트폴리오로 B&H/추세추종 각각의 서브포트폴리오 곡선을
    만들고, 그 위에서 5개 비중(리밸런싱 있음 기준)으로 블렌드해 CAGR을 구하는
    것을 n_reps회 반복 — bto.analysis_d_symbol_sensitivity()와 같은 발상을
    "두 전략의 조합"으로 확장한 신규 함수(단일 전략 전용인 원 함수는 재사용
    불가능해 새로 작성)."""
    universe = sorted(per_symbol_bh.keys())
    rng = np.random.default_rng(seed)
    out: Dict[str, List[float]] = {combo_key(w, True): [] for w, _ in BLEND_WEIGHTS}

    for rep in range(n_reps):
        chosen = rng.choice(universe, size=n_symbols, replace=False)
        sub_bh = {sym: per_symbol_bh[sym] for sym in chosen}
        sub_trend = {sym: per_symbol_trend[sym] for sym in chosen}
        p_bh_dts, p_bh_eq = blc.build_portfolio_equity(sub_bh)
        p_tr_dts, p_tr_eq = blc.build_portfolio_equity(sub_trend)
        if p_bh_dts is None or p_tr_dts is None:
            continue
        s_bh = pd.Series(p_bh_eq, index=p_bh_dts)
        s_tr = pd.Series(p_tr_eq, index=p_tr_dts)
        joined = pd.concat([s_bh, s_tr], axis=1, join="inner")
        if len(joined) < 2:
            continue
        dts = joined.index
        eq_bh = joined.iloc[:, 0].to_numpy()
        eq_tr = joined.iloc[:, 1].to_numpy()
        ret_bh = np.empty(len(eq_bh))
        ret_tr = np.empty(len(eq_tr))
        ret_bh[0] = 0.0
        ret_tr[0] = 0.0
        ret_bh[1:] = eq_bh[1:] / eq_bh[:-1] - 1
        ret_tr[1:] = eq_tr[1:] / eq_tr[:-1] - 1
        for w_bh, w_tr in BLEND_WEIGHTS:
            blended = build_blend_curve(dts, ret_bh, ret_tr, w_bh, w_tr, rebalance=True)
            sm = bls.summarize_equity(dts, blended)
            if sm["cagr_pct"] is not None:
                out[combo_key(w_bh, True)].append(sm["cagr_pct"])
        if (rep + 1) % 20 == 0:
            print(f"[INFO] 분석1 종목민감도 {rep + 1}/{n_reps}회 완료...", file=sys.stderr)

    return {
        k: dict(n=len(v), cagr_std=float(np.std(v)) if v else None, cagr_mean=float(np.mean(v)) if v else None)
        for k, v in out.items()
    }


# ──────────────────────────────────────────────
# [분석2] 적립식 계열 — 신규 시뮬레이터
# ──────────────────────────────────────────────


def _period_key(ts: pd.Timestamp, freq: str) -> Tuple[int, int]:
    if freq == "M":
        return (ts.year, ts.month)
    if freq == "W":
        iso = ts.isocalendar()
        return (iso[0], iso[1])
    raise ValueError(f"unknown freq: {freq}")


def build_price_index(symbol_close: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]]) -> Tuple[Optional[pd.DatetimeIndex], Optional[np.ndarray]]:
    """여러 종목의 종가를 각자 첫날=1.0으로 정규화한 뒤, 겹치는 날짜(inner-join)
    구간에서 동일가중 평균해 "합성 시장가격 지수"를 만든다."""
    series_list = []
    for sym, (dts, close) in symbol_close.items():
        s = pd.Series(np.asarray(close, dtype=float), index=pd.DatetimeIndex(dts))
        s = s / s.iloc[0]
        series_list.append(s.rename(sym))
    if not series_list:
        return None, None
    df = pd.concat(series_list, axis=1, join="inner").sort_index()
    if df.empty:
        return None, None
    idx = df.mean(axis=1)
    return idx.index, idx.to_numpy()


def compute_ma200_running_high(close: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    s = pd.Series(close)
    ma200 = s.rolling(window=200).mean().to_numpy()
    running_high = s.shift(1).cummax().to_numpy()
    return ma200, running_high


def run_dca_periodic(dates: np.ndarray, close: np.ndarray, amount: float, freq: str) -> Dict:
    n = len(close)
    dates_ts = pd.DatetimeIndex(dates)
    equity = np.empty(n)
    shares_total = 0.0
    total_invested = 0.0
    cashflows: List[Tuple[int, float]] = []
    last_key = None
    for i in range(n):
        key = _period_key(dates_ts[i], freq)
        if key != last_key:
            last_key = key
            c = close[i]
            shares = amount / (c * (1 + BUY_FEE_RATE))
            shares_total += shares
            total_invested += amount
            cashflows.append((i, -amount))
        mv = shares_total * close[i]
        equity[i] = POSITION_KRW * (mv / total_invested) if total_invested > 0 else POSITION_KRW
    final_liq = shares_total * close[-1] * (1 - SELL_FEE_RATE - TAX_RATE)
    cashflows.append((n - 1, final_liq))
    return dict(equity=equity, cashflows=cashflows, total_invested=total_invested, n_buys=len(cashflows) - 1)


def run_dca_trend_filter(dates: np.ndarray, close: np.ndarray, ma200: np.ndarray, amount: float, freq: str = "M") -> Dict:
    n = len(close)
    dates_ts = pd.DatetimeIndex(dates)
    equity = np.empty(n)
    shares_total = 0.0
    total_invested = 0.0
    cashflows: List[Tuple[int, float]] = []
    last_key = None
    n_skipped = 0
    for i in range(n):
        key = _period_key(dates_ts[i], freq)
        if key != last_key:
            last_key = key
            m = ma200[i]
            c = close[i]
            if np.isnan(m) or c >= m:
                shares = amount / (c * (1 + BUY_FEE_RATE))
                shares_total += shares
                total_invested += amount
                cashflows.append((i, -amount))
            else:
                n_skipped += 1
        mv = shares_total * close[i]
        equity[i] = POSITION_KRW * (mv / total_invested) if total_invested > 0 else POSITION_KRW
    final_liq = shares_total * close[-1] * (1 - SELL_FEE_RATE - TAX_RATE)
    cashflows.append((n - 1, final_liq))
    return dict(equity=equity, cashflows=cashflows, total_invested=total_invested, n_buys=len(cashflows) - 1, n_skipped=n_skipped)


def run_dca_dip_weighted(dates: np.ndarray, close: np.ndarray, running_high: np.ndarray, base_amount: float, freq: str = "M") -> Dict:
    n = len(close)
    dates_ts = pd.DatetimeIndex(dates)
    equity = np.empty(n)
    shares_total = 0.0
    total_invested = 0.0
    cashflows: List[Tuple[int, float]] = []
    last_key = None
    for i in range(n):
        key = _period_key(dates_ts[i], freq)
        if key != last_key:
            last_key = key
            rh = running_high[i]
            c = close[i]
            drop = 0.0
            if (not np.isnan(rh)) and rh > 0:
                drop = max(0.0, (rh - c) / rh)
            multiplier = min(3.0, 1.0 + drop * 10.0)
            amt = base_amount * multiplier
            shares = amt / (c * (1 + BUY_FEE_RATE))
            shares_total += shares
            total_invested += amt
            cashflows.append((i, -amt))
        mv = shares_total * close[i]
        equity[i] = POSITION_KRW * (mv / total_invested) if total_invested > 0 else POSITION_KRW
    final_liq = shares_total * close[-1] * (1 - SELL_FEE_RATE - TAX_RATE)
    cashflows.append((n - 1, final_liq))
    return dict(equity=equity, cashflows=cashflows, total_invested=total_invested, n_buys=len(cashflows) - 1)


def run_dca_trend_hybrid(dates: np.ndarray, close: np.ndarray, ma200: np.ndarray, amount: float, freq: str = "M") -> Dict:
    n = len(close)
    dates_ts = pd.DatetimeIndex(dates)
    equity = np.empty(n)
    shares_total = 0.0
    cash_waiting = 0.0
    total_invested = 0.0
    in_position = False
    cashflows: List[Tuple[int, float]] = []
    last_key = None
    n_regime_switches = 0
    for i in range(n):
        key = _period_key(dates_ts[i], freq)
        if key != last_key:
            last_key = key
            total_invested += amount
            cashflows.append((i, -amount))
            if in_position:
                shares = amount / (close[i] * (1 + BUY_FEE_RATE))
                shares_total += shares
            else:
                cash_waiting += amount
        if i > 0:
            m, pm = ma200[i], ma200[i - 1]
            c, pc = close[i], close[i - 1]
            warm = np.isnan(m) or np.isnan(pm)
            if not warm:
                if (not in_position) and pc <= pm and c > m:
                    if cash_waiting > 0:
                        shares = cash_waiting / (c * (1 + BUY_FEE_RATE))
                        shares_total += shares
                        cash_waiting = 0.0
                    in_position = True
                    n_regime_switches += 1
                elif in_position and pc >= pm and c < m:
                    proceeds = shares_total * c * (1 - SELL_FEE_RATE - TAX_RATE)
                    cash_waiting += proceeds
                    shares_total = 0.0
                    in_position = False
                    n_regime_switches += 1
        mv = cash_waiting + shares_total * close[i]
        equity[i] = POSITION_KRW * (mv / total_invested) if total_invested > 0 else POSITION_KRW
    if in_position:
        final_val = cash_waiting + shares_total * close[-1] * (1 - SELL_FEE_RATE - TAX_RATE)
    else:
        final_val = cash_waiting
    cashflows.append((n - 1, final_val))
    return dict(equity=equity, cashflows=cashflows, total_invested=total_invested, n_regime_switches=n_regime_switches)


DCA_RUNNERS = {
    "DCA_MONTHLY": lambda dates, close, ma200, running_high, amount: run_dca_periodic(dates, close, amount, "M"),
    "DCA_WEEKLY": lambda dates, close, ma200, running_high, amount: run_dca_periodic(dates, close, amount * 12.0 / 52.0, "W"),
    "DCA_TREND_FILTER": lambda dates, close, ma200, running_high, amount: run_dca_trend_filter(dates, close, ma200, amount, "M"),
    "DCA_DIP_WEIGHTED": lambda dates, close, ma200, running_high, amount: run_dca_dip_weighted(dates, close, running_high, amount, "M"),
    "DCA_TREND_HYBRID": lambda dates, close, ma200, running_high, amount: run_dca_trend_hybrid(dates, close, ma200, amount, "M"),
}


def xirr(cashflow_days: List[int], cashflows: List[float], dates_ts: pd.DatetimeIndex) -> Optional[float]:
    """불규칙 현금흐름의 연환산 IRR을 이분법으로 구한다(scipy 미사용).
    cashflow_days: dates_ts 상의 정수 인덱스 리스트. 음수=투입, 양수=회수."""
    if len(cashflows) < 2:
        return None
    t0 = dates_ts[cashflow_days[0]]
    day_offsets = np.array([(dates_ts[d] - t0).days for d in cashflow_days], dtype=float)
    cfs = np.array(cashflows, dtype=float)
    if not (np.any(cfs < 0) and np.any(cfs > 0)):
        return None

    def npv(r):
        return float(np.sum(cfs / (1.0 + r) ** (day_offsets / 365.0)))

    lo, hi = -0.999999, 20.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2.0


def generate_windows_by_index(dates_ts: pd.DatetimeIndex, holding_years: int, step: int) -> List[Tuple[int, int]]:
    """rolling_window_cagrs()(bto)와 동일한 창 생성 로직이지만 CAGR 값이 아니라
    (start_idx, end_idx)를 반환한다 — DCA류는 창마다 처음부터 재시뮬레이션해야
    하므로 배열 인덱스가 필요해 반환 타입만 다르게 새로 작성함."""
    n = len(dates_ts)
    out = []
    for start_idx in range(0, n, step):
        start_date = dates_ts[start_idx]
        target_end = start_date + pd.DateOffset(years=holding_years)
        end_idx = dates_ts.searchsorted(target_end)
        if end_idx >= n:
            break
        out.append((start_idx, end_idx))
    return out


def dca_distribution_vs_bh(
    dates_ts: pd.DatetimeIndex,
    close: np.ndarray,
    ma200: np.ndarray,
    running_high: np.ndarray,
    variant: str,
    amount: float,
    holding_years: int,
    step: int,
) -> Dict:
    """합성지수(또는 KOSPI지수) 위에서 시작점을 옮겨가며 창마다 DCA 변형을
    처음부터 재시뮬레이션 → XIRR 계산 → 같은 창의 B&H CAGR(전액 일시매수,
    bls.run_bnh 재사용)과 비교."""
    windows = generate_windows_by_index(dates_ts, holding_years, step)
    runner = DCA_RUNNERS[variant]
    irrs = []
    beats, cnt = 0, 0
    for start_idx, end_idx in windows:
        sub_dates = dates_ts[start_idx : end_idx + 1].to_numpy()
        sub_close = close[start_idx : end_idx + 1]
        sub_ma200 = ma200[start_idx : end_idx + 1]
        sub_rh = running_high[start_idx : end_idx + 1]
        sub_dts = pd.DatetimeIndex(sub_dates)

        res = runner(sub_dates, sub_close, sub_ma200, sub_rh, amount)
        cf_days = [d for d, _ in res["cashflows"]]
        cf_amts = [a for _, a in res["cashflows"]]
        r = xirr(cf_days, cf_amts, sub_dts)
        if r is None:
            continue
        irr_pct = r * 100

        _, bh_eq = bls.run_bnh(sub_dates, sub_close)
        bh_sm = bls.summarize_equity(sub_dts, bh_eq)
        bh_cagr = bh_sm["cagr_pct"]

        irrs.append(irr_pct)
        if bh_cagr is not None:
            cnt += 1
            if irr_pct > bh_cagr:
                beats += 1

    dist = bto.summarize_cagr_distribution(irrs)
    dist["beat_bh_pct"] = (beats / cnt * 100) if cnt else None
    return dist


def analysis2_dca_sensitivity(
    symbol_arrays: Dict[str, Dict], amount: float, n_symbols: int, n_reps: int, seed: int
) -> Dict[str, Dict]:
    """무작위 10종목으로 합성지수 서브셋을 만들어 각 적립변형을 전체기간 1회
    실행 → XIRR 표준편차(종목민감도)."""
    universe = sorted(symbol_arrays.keys())
    rng = np.random.default_rng(seed)
    out: Dict[str, List[float]] = {v: [] for v in DCA_VARIANT_ORDER}

    for rep in range(n_reps):
        chosen = rng.choice(universe, size=n_symbols, replace=False)
        symbol_close = {sym: (symbol_arrays[sym]["dates_ts"], symbol_arrays[sym]["close"]) for sym in chosen}
        idx_dates, idx_close = build_price_index(symbol_close)
        if idx_dates is None or len(idx_close) < 250:
            continue
        idx_ma200, idx_rh = compute_ma200_running_high(idx_close)
        idx_dates_np = idx_dates.to_numpy()
        for variant in DCA_VARIANT_ORDER:
            runner = DCA_RUNNERS[variant]
            res = runner(idx_dates_np, idx_close, idx_ma200, idx_rh, amount)
            cf_days = [d for d, _ in res["cashflows"]]
            cf_amts = [a for _, a in res["cashflows"]]
            r = xirr(cf_days, cf_amts, idx_dates)
            if r is not None:
                out[variant].append(r * 100)
        if (rep + 1) % 20 == 0:
            print(f"[INFO] 분석2 종목민감도 {rep + 1}/{n_reps}회 완료...", file=sys.stderr)

    return {k: dict(n=len(v), irr_std=float(np.std(v)) if v else None, irr_mean=float(np.mean(v)) if v else None) for k, v in out.items()}


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="혼합 비중(B&H+추세추종) + 적립식 계열 백테스트")
    parser.add_argument("--start", default="2014-06-01")
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--min-bars", type=int, default=2900)
    parser.add_argument("--symbols", default=None, help="쉼표구분 코드로 유니버스 선정을 대체(디버깅용)")
    parser.add_argument("--index-start", default="1995-01-01")
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--sensitivity-reps", type=int, default=60, help="종목민감도 반복횟수(bto 기본 200보다 낮춤 - 혼합10+적립5=15개 조합이라 계산량 큼)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    t0 = time.time()
    print(f"[INFO] 시작. 유니버스={args.start}~현재, 지수={args.index_start}~현재, 종목민감도reps={args.sensitivity_reps}", file=sys.stderr)

    # ---- 유니버스 로드 (bls 재사용) ----
    if args.symbols:
        codes = [s.strip() for s in args.symbols.split(",") if s.strip()]
        names = {c: c for c in codes}
        print(f"[INFO] --symbols 로 유니버스 대체: {len(codes)}종목", file=sys.stderr)
    else:
        print("[INFO] KOSPI 시총 상위 종목 선정 중 (우선주 제외)...", file=sys.stderr)
        codes, names = bls.select_universe(args.top_n)
        print(f"[INFO] 유니버스 후보: {len(codes)}종목", file=sys.stderr)

    print("[INFO] KOSPI(KS11, 국면분류용) 조회 중...", file=sys.stderr)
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
        f"[INFO] 유니버스 확정: {len(symbol_arrays)}/{len(codes)}종목 "
        f"(조회실패 {len(skipped_fetch_fail)}, 상장이력부족 {len(skipped_short)})",
        file=sys.stderr,
    )
    if not symbol_arrays:
        print("[ERROR] 유효 종목 없음. 종료.", file=sys.stderr)
        sys.exit(1)
    univ_symbols = list(symbol_arrays.keys())

    print(f"[INFO] KOSPI 지수({INDEX_SYMBOL}) 31년 조회 중 (start={args.index_start})...", file=sys.stderr)
    kospi31_df = fdr.DataReader(INDEX_SYMBOL, args.index_start)
    regime31 = bls.bkl.classify_regime(kospi31_df)
    idx31 = bls.prepare_arrays(kospi31_df, regime31)
    print(f"[INFO] 지수 데이터 {len(idx31['dates_ts'])}봉 ({idx31['dates_ts'][0].date()} ~ {idx31['dates_ts'][-1].date()})", file=sys.stderr)

    print()
    print("#" * 120)
    print("# 혼합 비중(B&H+추세추종) + 적립식 계열 백테스트")
    print("#" * 120)
    print(f"유니버스: {len(symbol_arrays)}종목 (top_n={args.top_n}, min_bars={args.min_bars}, start={args.start})")
    print(f"KOSPI 지수 31년: {idx31['dates_ts'][0].date()} ~ {idx31['dates_ts'][-1].date()}")
    print()

    # ──────────────────────────────────────────
    # 공통: BH/TREND/PULLBACK 심볼별 곡선(12년 유니버스) + 지수 곡선(31년)
    # ──────────────────────────────────────────
    print("[INFO] BH/TREND(MA200)/PULLBACK 유니버스 시뮬레이션 중...", file=sys.stderr)
    per_symbol_bh: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]] = {}
    per_symbol_trend: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]] = {}
    per_symbol_pullback: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]] = {}
    per_symbol_close: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]] = {}
    for idx, sym in enumerate(univ_symbols):
        d = symbol_arrays[sym]
        dts = d["dates_ts"]
        _, bh_eq = bls.run_bnh(d["dates"], d["close"])
        per_symbol_bh[sym] = (dts, bh_eq)
        _, trend_eq = bls.run_trend(d["dates"], d["close"], d["ma200"], d["regime"])
        per_symbol_trend[sym] = (dts, trend_eq)
        _, pb_eq = bls.run_pullback(d["dates"], d["close"], d["rsi"], d["bb_lower"], d["ma100"], d["regime"])
        per_symbol_pullback[sym] = (dts, pb_eq)
        per_symbol_close[sym] = (dts, d["close"])
        if (idx + 1) % 20 == 0:
            print(f"[INFO] {idx + 1}/{len(univ_symbols)} 종목 완료...", file=sys.stderr)
    print("[INFO] 유니버스 시뮬레이션 완료.", file=sys.stderr)

    port_bh_dts, port_bh_eq = blc.build_portfolio_equity(per_symbol_bh)
    port_trend_dts, port_trend_eq = blc.build_portfolio_equity(per_symbol_trend)
    port_pb_dts, port_pb_eq = blc.build_portfolio_equity(per_symbol_pullback)

    # 지수(31년) BH/TREND/PULLBACK
    _, bh_idx_eq = bls.run_bnh(idx31["dates"], idx31["close"])
    _, trend_idx_eq = bls.run_trend(idx31["dates"], idx31["close"], idx31["ma200"], idx31["regime"])
    _, pb_idx_eq = bls.run_pullback(idx31["dates"], idx31["close"], idx31["rsi"], idx31["bb_lower"], idx31["ma100"], idx31["regime"])

    # ──────────────────────────────────────────
    # 교차검증: 이 스크립트에서 재계산한 BH/TREND 포트폴리오 지표가
    # 기존(bto 분석C) 결과와 일치하는지 — 100:0/0:100 블렌드가 곧 이 곡선이므로
    # 사전 확인해두면 아래 [분석1] 결과의 신뢰도를 바로 검증할 수 있다.
    # ──────────────────────────────────────────
    bh_full_sm = bls.summarize_equity(port_bh_dts, port_bh_eq)
    trend_full_sm = bls.summarize_equity(port_trend_dts, port_trend_eq)
    print("-" * 120)
    print("[검증] 이 스크립트가 재계산한 B&H/추세추종MA200 포트폴리오(12년 전체기간) 지표 — 기존 결과와 대조용")
    print("-" * 120)
    print(f"  B&H          CAGR={fmt(bh_full_sm['cagr_pct'])}%  MDD={fmt(bh_full_sm['mdd_pct'])}%")
    print(f"  추세추종MA200  CAGR={fmt(trend_full_sm['cagr_pct'])}%  MDD={fmt(trend_full_sm['mdd_pct'])}%")
    print("  (배경표의 CAGR중앙값(3년,시작시점무작위화)과는 정의가 다름 — 이 값은 전체기간 단일 CAGR, 아래 [분석1-3]에서 3년 중앙값을 별도로 낸다)")
    print()

    # ══════════════════════════════════════════════════════════════
    # [분석1] 혼합 비중
    # ══════════════════════════════════════════════════════════════
    print("=" * 120)
    print("[분석1] 혼합 비중 — B&H : 추세추종(MA200) = 100:0 / 70:30 / 50:50 / 30:70 / 0:100")
    print("=" * 120)

    # ---- 상관계수 ----
    s_bh = pd.Series(port_bh_eq, index=port_bh_dts)
    s_tr = pd.Series(port_trend_eq, index=port_trend_dts)
    joined = pd.concat([s_bh.rename("BH"), s_tr.rename("TREND")], axis=1, join="inner")
    print(f"[INFO] 12년 포트폴리오 공통구간: {joined.index[0].date()} ~ {joined.index[-1].date()} ({len(joined)}봉)", file=sys.stderr)
    ret_bh_port = joined["BH"].pct_change().to_numpy()
    ret_tr_port = joined["TREND"].pct_change().to_numpy()
    ret_bh_port[0] = 0.0
    ret_tr_port[0] = 0.0
    corr_port = float(np.corrcoef(ret_bh_port[1:], ret_tr_port[1:])[0, 1])

    s_bh_idx = pd.Series(bh_idx_eq, index=idx31["dates_ts"])
    s_tr_idx = pd.Series(trend_idx_eq, index=idx31["dates_ts"])
    ret_bh_idx = s_bh_idx.pct_change().to_numpy()
    ret_tr_idx = s_tr_idx.pct_change().to_numpy()
    ret_bh_idx[0] = 0.0
    ret_tr_idx[0] = 0.0
    corr_idx = float(np.corrcoef(ret_bh_idx[1:], ret_tr_idx[1:])[0, 1])

    print("-" * 120)
    print("[분석1-1] B&H vs 추세추종(MA200) 일별 수익률 상관계수 (분산효과 판단용, -1~1)")
    print("-" * 120)
    print(f"  12년 74종목 포트폴리오 기준: {corr_port:+.4f}")
    print(f"  31년 KOSPI 지수 기준(더 긴 표본):     {corr_idx:+.4f}")
    print("  (상관이 낮을수록/음수일수록 혼합의 분산 이득이 큼)")
    print()

    dts_joined = joined.index

    # ---- 블렌드 곡선(12년 포트폴리오 레벨) + 지수 레벨(31년, 위기용) ----
    blend_curves_port: Dict[str, np.ndarray] = {}
    blend_curves_idx: Dict[str, np.ndarray] = {}
    for w_bh, w_tr in BLEND_WEIGHTS:
        for rebalance in REBALANCE_OPTIONS:
            key = combo_key(w_bh, rebalance)
            blend_curves_port[key] = build_blend_curve(dts_joined, ret_bh_port, ret_tr_port, w_bh, w_tr, rebalance)
            blend_curves_idx[key] = build_blend_curve(idx31["dates_ts"], ret_bh_idx, ret_tr_idx, w_bh, w_tr, rebalance)

    # ---- 분산효과 정량화: 실제 혼합 MDD vs 가중평균 MDD ----
    mdd_bh_alone = bls.summarize_equity(dts_joined, joined["BH"].to_numpy())["mdd_pct"]
    mdd_tr_alone = bls.summarize_equity(dts_joined, joined["TREND"].to_numpy())["mdd_pct"]
    print("-" * 120)
    print("[분석1-2] 분산효과 정량화 — 실제 혼합 포트폴리오 MDD vs 가중평균 MDD (12년, 리밸런싱 있음 기준)")
    print("-" * 120)
    print(f"  B&H 단독 MDD={fmt(mdd_bh_alone)}%   추세추종 단독 MDD={fmt(mdd_tr_alone)}%")
    header_div = f"  {'비중(B&H:추세)':<18} {'가중평균MDD%':>12} {'실제혼합MDD%':>12} {'분산효과(가중평균-실제)%p':>22}"
    print(header_div)
    for w_bh, w_tr in BLEND_WEIGHTS:
        naive_mdd = w_bh * mdd_bh_alone + w_tr * mdd_tr_alone
        key = combo_key(w_bh, True)
        actual_mdd = bls.summarize_equity(dts_joined, blend_curves_port[key])["mdd_pct"]
        diversification_gain = naive_mdd - actual_mdd if actual_mdd is not None else None
        print(f"  {f'{int(w_bh*100)}:{int(w_tr*100)}':<18} {fmt(naive_mdd):>12} {fmt(actual_mdd):>12} {fmt(diversification_gain):>22}")
    print("  (양수=분산효과 있음[실제MDD가 가중평균보다 낮음], 0에 가까우면 분산효과 미미 — 상관계수 참고)")
    print()

    # ---- 시작시점 무작위화 (1/3/5년) ----
    print("-" * 120)
    print("[분석1-3] 시작시점 무작위화 — 12년 74종목 포트폴리오 곡선 위에서 시작일 20거래일 간격 이동")
    print("-" * 120)
    blend_dist: Dict[str, Dict[int, Dict]] = {}
    for w_bh, w_tr in BLEND_WEIGHTS:
        for rebalance in REBALANCE_OPTIONS:
            key = combo_key(w_bh, rebalance)
            blend_dist[key] = {}
            for hy in HOLDING_YEARS_OPTIONS:
                blend_dist[key][hy] = cagr_distribution_vs_bh(
                    dts_joined, blend_curves_port[key], dts_joined, joined["BH"].to_numpy(), hy, STEP_TRADING_DAYS
                )

    for hy in HOLDING_YEARS_OPTIONS:
        print(f"\n  === 보유기간 {hy}년 ===")
        header = f"  {'비중/리밸런싱':<38} {'윈도우수':>7} {'중앙값%':>8} {'하위10%':>8} {'손실확률%':>9} {'B&H상회율%':>10}"
        print(header)
        for w_bh, w_tr in BLEND_WEIGHTS:
            for rebalance in REBALANCE_OPTIONS:
                key = combo_key(w_bh, rebalance)
                d = blend_dist[key][hy]
                label = combo_label(w_bh, w_tr, rebalance)
                print(f"  {label:<38} {d['n']:>7} {fmt(d['median']):>8} {fmt(d['p10']):>8} {fmt(d['loss_prob']):>9} {fmt(d['beat_bh_pct']):>10}")
    print()

    # ---- 위기구간(31년 KOSPI지수) 평균 MDD ----
    print("-" * 120)
    print("[분석1-4] 위기구간 평균 MDD (31년 KOSPI 지수 레벨 블렌드, IMF/닷컴/금융위기/코로나 4개 평균)")
    print("-" * 120)
    crisis_avg_blend: Dict[str, Optional[float]] = {}
    for w_bh, w_tr in BLEND_WEIGHTS:
        for rebalance in REBALANCE_OPTIONS:
            key = combo_key(w_bh, rebalance)
            crisis_avg_blend[key] = bto.crisis_avg_mdd(idx31, blend_curves_idx[key])
            print(f"  {combo_label(w_bh, w_tr, rebalance):<38} 위기평균MDD={fmt(crisis_avg_blend[key])}%")
    print()

    # ---- 종목민감도 ----
    print("-" * 120)
    print(f"[분석1-5] 종목민감도 — 무작위 10종목 서브포트폴리오 {args.sensitivity_reps}회 반복(seed={args.seed}, 리밸런싱 있음 기준)")
    print("-" * 120)
    print("  베이스라인(B&H/추세추종/눌림목) 종목민감도는 bto.analysis_d_symbol_sensitivity() 재사용 결과를 아래 [베이스라인] 절에서 출력한다.")
    blend_sensitivity = analysis1_blend_sensitivity(
        per_symbol_bh, per_symbol_trend, n_symbols=10, n_reps=args.sensitivity_reps, seed=args.seed
    )
    for w_bh, w_tr in BLEND_WEIGHTS:
        key = combo_key(w_bh, True)
        s = blend_sensitivity[key]
        print(f"  {f'{int(w_bh*100)}:{int(w_tr*100)}(연1회리밸런싱)':<30} n={s['n']:>3}  CAGR평균={fmt(s['cagr_mean'])}%  CAGR표준편차(종목민감도)={fmt(s['cagr_std'])}")
    print()

    # ══════════════════════════════════════════════════════════════
    # [분석2] 적립식 계열
    # ══════════════════════════════════════════════════════════════
    print("=" * 120)
    print("[분석2] 적립식 계열 — 정액적립(월/주) / 추세필터 적립 / 하락가중 적립 / 적립+추세추종 혼합")
    print("=" * 120)

    print("[INFO] 합성 시장가격 지수(74종목 동일가중, 각자 첫날=1.0) 생성 중...", file=sys.stderr)
    idx_dates_ts, idx_close_synth = build_price_index(per_symbol_close)
    print(f"[INFO] 합성지수 공통구간: {idx_dates_ts[0].date()} ~ {idx_dates_ts[-1].date()} ({len(idx_dates_ts)}봉)", file=sys.stderr)
    idx_ma200_synth, idx_rh_synth = compute_ma200_running_high(idx_close_synth)
    idx_dates_synth_np = idx_dates_ts.to_numpy()

    # ---- 전체기간(12년) 1회 실행: 포트폴리오 MDD + 참고용 전체기간 XIRR ----
    print("-" * 120)
    print("[분석2-1] 합성지수(12년) 전체기간 1회 실행 — 포트폴리오 MDD + 참고용 전체기간 XIRR")
    print("-" * 120)
    dca_full_results: Dict[str, Dict] = {}
    for variant in DCA_VARIANT_ORDER:
        runner = DCA_RUNNERS[variant]
        res = runner(idx_dates_synth_np, idx_close_synth, idx_ma200_synth, idx_rh_synth, args.dca_monthly)
        dca_full_results[variant] = res
        sm = bls.summarize_equity(idx_dates_ts, res["equity"])
        cf_days = [d for d, _ in res["cashflows"]]
        cf_amts = [a for _, a in res["cashflows"]]
        full_irr = xirr(cf_days, cf_amts, idx_dates_ts)
        print(
            f"  {DCA_VARIANT_LABELS[variant]:<48} 정규화MDD={fmt(sm['mdd_pct'])}%  "
            f"총투입={res['total_invested']:,.0f}원  전체기간XIRR={fmt(full_irr*100 if full_irr is not None else None)}%"
        )
    print()

    # ---- KOSPI 31년 지수: 위기구간 평균 MDD ----
    print("-" * 120)
    print("[분석2-2] KOSPI 지수(31년, 실제 종가) 전체기간 1회 실행 — 위기구간 평균 MDD")
    print("-" * 120)
    dca_idx31_results: Dict[str, Dict] = {}
    crisis_avg_dca: Dict[str, Optional[float]] = {}
    for variant in DCA_VARIANT_ORDER:
        runner = DCA_RUNNERS[variant]
        res = runner(idx31["dates"], idx31["close"], idx31["ma200"], idx31["running_high"], args.dca_monthly)
        dca_idx31_results[variant] = res
        crisis_avg_dca[variant] = bto.crisis_avg_mdd(idx31, res["equity"])
        print(f"  {DCA_VARIANT_LABELS[variant]:<48} 위기평균MDD={fmt(crisis_avg_dca[variant])}%")
    print()

    # ---- 시작시점 무작위화 (1/3/5년), 합성지수 위에서 창마다 재시뮬레이션 ----
    print("-" * 120)
    print("[분석2-3] 시작시점 무작위화 — 합성지수(12년) 위에서 창마다 적립전략 재시뮬레이션 → XIRR 분포")
    print("-" * 120)
    dca_dist: Dict[str, Dict[int, Dict]] = {v: {} for v in DCA_VARIANT_ORDER}
    for variant in DCA_VARIANT_ORDER:
        print(f"[INFO] 분석2-3 {DCA_VARIANT_LABELS[variant]} 시작시점무작위화 계산 중...", file=sys.stderr)
        for hy in HOLDING_YEARS_OPTIONS:
            dca_dist[variant][hy] = dca_distribution_vs_bh(
                idx_dates_ts, idx_close_synth, idx_ma200_synth, idx_rh_synth, variant, args.dca_monthly, hy, STEP_TRADING_DAYS
            )

    for hy in HOLDING_YEARS_OPTIONS:
        print(f"\n  === 보유기간 {hy}년 (지표=XIRR, 비교기준=같은 창의 B&H CAGR) ===")
        header = f"  {'전략':<48} {'윈도우수':>7} {'중앙값%':>8} {'하위10%':>8} {'손실확률%':>9} {'B&H상회율%':>10}"
        print(header)
        for variant in DCA_VARIANT_ORDER:
            d = dca_dist[variant][hy]
            print(f"  {DCA_VARIANT_LABELS[variant]:<48} {d['n']:>7} {fmt(d['median']):>8} {fmt(d['p10']):>8} {fmt(d['loss_prob']):>9} {fmt(d['beat_bh_pct']):>10}")
    print()

    # ---- 종목민감도 ----
    print("-" * 120)
    print(f"[분석2-4] 종목민감도 — 무작위 10종목 합성서브지수 {args.sensitivity_reps}회 반복(seed={args.seed}), 지표=전체기간 XIRR 표준편차")
    print("-" * 120)
    dca_sensitivity = analysis2_dca_sensitivity(symbol_arrays, args.dca_monthly, n_symbols=10, n_reps=args.sensitivity_reps, seed=args.seed)
    for variant in DCA_VARIANT_ORDER:
        s = dca_sensitivity[variant]
        print(f"  {DCA_VARIANT_LABELS[variant]:<48} n={s['n']:>3}  XIRR평균={fmt(s['irr_mean'])}%  XIRR표준편차(종목민감도)={fmt(s['irr_std'])}")
    print()

    # ══════════════════════════════════════════════════════════════
    # [베이스라인] B&H/추세추종MA200/눌림목(현행) — bto 재사용 함수로 종목민감도 산출
    # ══════════════════════════════════════════════════════════════
    print("=" * 120)
    print("[베이스라인] B&H / 추세추종(MA200) / 눌림목(현행) — 종목민감도는 bto.analysis_d_symbol_sensitivity() 재사용")
    print("=" * 120)
    baseline_per_symbol_equities = {"BH": per_symbol_bh, "TREND": per_symbol_trend, "PULLBACK": per_symbol_pullback}
    baseline_sensitivity = bto.analysis_d_symbol_sensitivity(
        baseline_per_symbol_equities, BASELINE_ORDER, BASELINE_LABELS, n_symbols=10, n_reps=args.sensitivity_reps, seed=args.seed
    )

    baseline_dist3: Dict[str, Dict] = {}
    for strat, dts_p, eq_p in (("BH", port_bh_dts, port_bh_eq), ("TREND", port_trend_dts, port_trend_eq), ("PULLBACK", port_pb_dts, port_pb_eq)):
        s = pd.Series(eq_p, index=dts_p)
        # 컬럼명 충돌 방지(strat=="BH"일 때 s_bh와 이름이 겹치므로 항상 별도 이름 사용)
        j = pd.concat([s_bh.rename("__BH__"), s.rename("__STRAT__")], axis=1, join="inner")
        baseline_dist3[strat] = cagr_distribution_vs_bh(
            j.index, j["__STRAT__"].to_numpy(), j.index, j["__BH__"].to_numpy(), 3, STEP_TRADING_DAYS
        )

    baseline_port_mdd = {
        "BH": bls.summarize_equity(port_bh_dts, port_bh_eq)["mdd_pct"],
        "TREND": bls.summarize_equity(port_trend_dts, port_trend_eq)["mdd_pct"],
        "PULLBACK": bls.summarize_equity(port_pb_dts, port_pb_eq)["mdd_pct"],
    }
    baseline_crisis_mdd = {
        "BH": bto.crisis_avg_mdd(idx31, bh_idx_eq),
        "TREND": bto.crisis_avg_mdd(idx31, trend_idx_eq),
        "PULLBACK": bto.crisis_avg_mdd(idx31, pb_idx_eq),
    }

    # ══════════════════════════════════════════════════════════════
    # [종합]
    # ══════════════════════════════════════════════════════════════
    print("=" * 120)
    print("[종합] 기존 기준선(B&H/추세추종/눌림목) + 혼합 10개 조합 + 적립식 5종 — 3년 보유 기준 헤드라인 지표")
    print("=" * 120)
    header = (
        f"{'전략/조합':<48} {'방법':>6} {'중앙값(3년)%':>12} {'하위10%':>9} {'손실확률%':>9} "
        f"{'B&H상회율%':>10} {'포트MDD(12년)%':>14} {'위기평균MDD%':>12} {'종목민감도':>10}"
    )
    print(header)
    print("-" * len(header))

    for strat in BASELINE_ORDER:
        d = baseline_dist3[strat]
        sens = baseline_sensitivity[strat]["cagr_std"]
        print(
            f"{BASELINE_LABELS[strat]:<48} {'CAGR':>6} {fmt(d['median']):>12} {fmt(d['p10']):>9} {fmt(d['loss_prob']):>9} "
            f"{fmt(d['beat_bh_pct']):>10} {fmt(baseline_port_mdd[strat]):>14} {fmt(baseline_crisis_mdd[strat]):>12} {fmt(sens):>10}"
        )

    for w_bh, w_tr in BLEND_WEIGHTS:
        for rebalance in REBALANCE_OPTIONS:
            key = combo_key(w_bh, rebalance)
            d = blend_dist[key][3]
            port_mdd = bls.summarize_equity(dts_joined, blend_curves_port[key])["mdd_pct"]
            sens = blend_sensitivity.get(combo_key(w_bh, True), {}).get("cagr_std") if rebalance else None
            sens_note = fmt(sens) if rebalance else "N/A(리밸없음 미측정)"
            label = combo_label(w_bh, w_tr, rebalance)
            print(
                f"{label:<48} {'CAGR':>6} {fmt(d['median']):>12} {fmt(d['p10']):>9} {fmt(d['loss_prob']):>9} "
                f"{fmt(d['beat_bh_pct']):>10} {fmt(port_mdd):>14} {fmt(crisis_avg_blend[key]):>12} {sens_note:>10}"
            )

    for variant in DCA_VARIANT_ORDER:
        d = dca_dist[variant][3]
        port_mdd = bls.summarize_equity(idx_dates_ts, dca_full_results[variant]["equity"])["mdd_pct"]
        sens = dca_sensitivity[variant]["irr_std"]
        print(
            f"{DCA_VARIANT_LABELS[variant]:<48} {'XIRR':>6} {fmt(d['median']):>12} {fmt(d['p10']):>9} {fmt(d['loss_prob']):>9} "
            f"{fmt(d['beat_bh_pct']):>10} {fmt(port_mdd):>14} {fmt(crisis_avg_dca[variant]):>12} {fmt(sens):>10}"
        )
    print()
    print("(방법=CAGR: 시작시점에 전액 일시매수 후 보유 기준 3년 창 연환산수익률. 방법=XIRR: 그 창 안에서 실제 발생한")
    print(" 불규칙 현금흐름[분할매수/최종청산]의 자금가중 연환산수익률. 포트MDD/위기평균MDD는 '누적투입액 대비 배율'")
    print(" 정규화곡선 기준[DCA류] 또는 실제 자본곡선 기준[그 외]. 종목민감도=무작위 10종목 반복의 헤드라인지표 표준편차.")
    print(" 사실만 기술, 임의 결론 금지.)")
    print("=" * 120)

    elapsed = time.time() - t0
    print(f"[INFO] 전체 완료. 총 소요시간 {elapsed:.0f}초", file=sys.stderr)


if __name__ == "__main__":
    main()
