# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_n_final.py

r"""
N(유니버스 크기) 최종 판정 — 로컬 CSV 전용, 네트워크 호출 0건, 읽기 전용.

배경: scripts/backtest_n_sensitivity.py(N=10/20/30/50/100 민감도)로 "N=50 추세추종
(CAGR 14.57%/MDD 13.7%)이 유일하게 MDD 15% 이내를 통과하는 후보"라는 잠정 결론을
얻었으나, 외부 AI 리뷰가 4가지를 추가로 요구했다:
  1) N=40이 격자에 없음 -> N=20/30/40/50/70 전체 재계산 필요
  2) 눌림목의 낮은 MDD(3%대)가 "안전해서"인지 "투자를 거의 안 해서"인지 불명
     -> 자본 노출도(exposure) 측정 필수
  3) N=50이면 종목당 20만원인데 고가주는 1주도 못 삼 -> 유니버스 실제 주가 분포 확인
  4) 전체기간 MDD만으로는 최악의 시작 시점을 못 잡음 -> 최악의 창(worst window) MDD 필요
이 스크립트는 이 4가지에 전부 답한다.

이 스크립트는 새 로직을 최소한으로만 추가한다 — 유니버스B 구성(멤버십 랭킹/
리밸런싱), 전략 시뮬레이터(run_*_v), 상폐 처리, 유동성 필터, MDD/CAGR 계산,
시작시점 무작위화, 거래횟수 집계는 전부 backtest_survivorship_free.py(bsf)와
backtest_n_sensitivity.py(bns)에서 그대로 import해서 재사용한다(아래 [재사용] 절).
이 스크립트가 새로 구현하는 것은 (1) 최악의 창 MDD, (2) 자본 노출도, (3) 고가주
실행가능성, (4) 이 세 가지를 종합한 판정표 — 4가지 전부 bsf/bns에 없는 지표라
아래 [신규구현] 절에서 구현했다.

─────────────────────────────────────────────────────────────
[재사용] backtest_survivorship_free.py(bsf) / backtest_n_sensitivity.py(bns)에서
그대로 import (한 줄도 수정 안 함)
─────────────────────────────────────────────────────────────
  bsf:
    - load_universe_csv/load_symbol_csv/build_pool/prepare_symbol_arrays/
      build_reference_calendar/build_rebalance_dates       : 로컬 CSV 로드 + 지표
    - build_membership_segments                             : 유니버스B(Point-in-Time)
      멤버십 구간 구축 + 랭킹 스냅샷(membership_by_date) — N/랭킹은 그대로, 랭킹
      스냅샷을 [신규구현-고가주] 절에서 재사용
    - slice_arrays/build_symbol_chained_curve/build_mixed_5050/
      build_portfolio_curves_for_universe/evaluate_portfolio_curves/finalize_segment_equity
                                                              : 전략 시뮬레이터 + 상폐
      처리 + 포트폴리오 합산 + CAGR/MDD/분포 통계, 전부 그대로 호출
    - patched_fees                                           : 슬리피지(bps) 임시 인상
    - _entry_ok/_exit_ok/_pullback_entry_signal/_pullback_exit_reason/eligible_at
                                                              : 유동성 게이팅 + 눌림목
      신호 판정 + 랭킹 시점 종가 조회 — [신규구현] 절 함수들이 그대로 호출
    - bls/bto/blc/bdc(내부 서브모듈), STRATEGY_ORDER/STRATEGY_LABELS/
      BASE_STRATEGY_ORDER/fmt
  bns:
    - count_trades_for_universe                              : 총 진입수/완결
      라운드트립 집계(신호 판정 함수 재사용, PnL과 무관 — bns 모듈 docstring 참조)
    - REPORT_STRATS/MATRIX_SHORT_LABELS

  이 두 모듈 import는 네트워크를 타지 않는다(패키지 로드일 뿐, 순수함수만 호출).

─────────────────────────────────────────────────────────────
[신규구현 1] 최악의 창(worst window) MDD
─────────────────────────────────────────────────────────────
  bto.rolling_window_cagrs()가 이미 "시작시점을 20거래일 간격으로 이동, 3년 보유"
  창을 만들어 CAGR 분포를 낸다. rolling_window_mdds()는 그 창 경계를 만드는 루프
  (start_idx 이동/target_end 계산/searchsorted/스킵조건)를 정확히 동일하게
  재현하되, 각 창 안에서 CAGR 대신 그 창의 MDD(창 시작을 새 피크 기준점으로 삼은
  낙폭)를 계산한다. 창 경계 로직이 bto.rolling_window_cagrs와 1:1 대응하므로
  n_windows(창 개수)가 항상 일치해야 하고, [검증] 절에서 이를 실측 대조한다.
  전체기간 MDD(bls.summarize_equity)는 "가장 낮았던 저점"만 보므로 회복 후 재차
  물릴 위험이나 특정 진입 시점의 불운을 못 잡는다 — worst_window_mdd = max(그
  107개 창 각각의 MDD)가 "최악의 타이밍에 진입했을 때 실제로 겪을 낙폭"의 더
  보수적인 추정치다.

─────────────────────────────────────────────────────────────
[신규구현 2] 자본 노출도(exposure) — 눌림목의 낮은 MDD 원인 판정
─────────────────────────────────────────────────────────────
  bsf의 run_*_v는 최종 자본곡선(equity)만 반환하고 "그날 주식을 들고 있었는지
  현금이었는지"를 별도로 기록하지 않는다. track_*_on_slice() 함수들은 run_*_v와
  완전히 동일한 제어흐름(진입/청산 조건, entry_ok/exit_ok 게이팅)을 그대로
  호출하되, equity[i] 대입 시점마다 그 값이 "포지션 평가액"(shares*price)인지
  "현금"인지를 함께 기록한다(run_bnh_v/run_pullback_v/run_trend_v/run_dca_v/
  run_dip_weighted_v와 대조 확인 — 아래 각 함수 docstring에 대응 관계 명시).

  종목별 "투자중 평가액" 시계열(=equity[i] if invested[i] else 0)을 만든 뒤,
  bsf가 포트폴리오 합산에 쓰는 것과 동일한 방식(blc.build_portfolio_equity와
  같은 outer-join + ffill + fillna(0) + sum, 단 "0으로 시작하는 구간 절사"는
  생략 — 노출도는 리밸런싱 편입 전/매수 전 0%도 유효한 값이므로 절사하면 안 됨)
  으로 합산한 뒤, bsf가 실제로 리포트하는 포트폴리오 자본곡선(총자본)의 날짜
  인덱스에 재정렬(reindex)한다. "평균 노출도" = 일별(투자중 평가액/총자본)의
  평균, "무포지션 일수 비율" = 그 비율이 0인 날의 비율.

  MIXED5050(B&H 50%+추세추종 50%)은 포트폴리오 레벨에서 블렌딩되므로(개별
  종목이 아니라 이미 합산된 BH/TREND 포트폴리오 곡선을 섞음) 노출도도
  0.5*BH노출도 + 0.5*TREND노출도로 근사한다 — 연 1회 리밸런싱으로 실제 목표
  비중이 0.5/0.5에서 미세하게 drift하는 부분은 무시(bns가 MIXED5050 거래횟수를
  BH+TREND 단순합으로 근사한 것과 동일한 한계, 문서화된 근사).

  DCA/DIP_WEIGHTED(월별 정액/하락가중 매수)는 run_dca_v/run_dip_weighted_v의
  수식 자체가 "그 시점까지 모은 돈 전액이 항상 주식으로 전환된 상태"를
  가정한다(현금이 남아 대기하는 상태를 모델링하지 않음 — equity[i] =
  POSITION_KRW*(시가평가액/누적투자액)). 따라서 이 두 전략은 "첫 매수 이후로는
  항상 100% 투자중"으로 취급한다(track_monthly_on_slice 참조) — 이는 새 가정이
  아니라 run_dca_v/run_dip_weighted_v의 기존 설계를 그대로 반영한 것뿐이다.

  노출당 수익 = CAGR중앙값 / 평균노출도(0~1) — "실제로 시장에 있었던 자본
  기준으로는 수익률이 얼마인가"를 보기 위한 참고 지표(노출도가 0에 가까우면
  분모가 작아져 극단값이 나올 수 있으므로 평균노출도 1%p 미만이면 계산하지 않음).

─────────────────────────────────────────────────────────────
[신규구현 3] 고가주 실행 가능성
─────────────────────────────────────────────────────────────
  build_membership_segments가 이미 반환하는 membership_by_date(리밸런싱 시점별
  실제 편입 종목 리스트, 연 1회)를 그대로 사용해, 각 리밸런싱 시점에 eligible_at
  으로 그 시점 인덱스를 구하고 close[idx]로 그 시점 종가를 조회한다(랭킹에 쓴
  것과 동일한 시점/동일한 함수 — 새 랭킹 로직 없음). 종목당 배분액
  (account_krw/N)보다 종가가 높아 1주도 못 사는 종목의 비율을 연도별로 집계한다.

CLI:
  python scripts/backtest_n_final.py
      [--data-dir ...] [--start 2015-01-01] [--n-list 20,30,40,50,70]
      [--liquidity-floor-krw 500000000] [--dca-monthly 100000]
      [--holding-years 3] [--slippage-bps 0,10,20,30] [--account-krw 10000000]
      [--mdd-limit 15.0]

읽기 전용: 로컬 CSV 파일 쓰기 없음. 표준출력(결과)/표준에러(진행상황)만 사용.
네트워크 호출 없음(bsf/bns도 이 스크립트도 로컬 파일만 읽음).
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

import backtest_survivorship_free as bsf  # noqa: E402  (재사용, 순수함수만 호출)
import backtest_n_sensitivity as bns  # noqa: E402  (재사용: 거래횟수 집계, 순수함수만 호출)

fmt = bsf.fmt
bls = bsf.bls
bto = bsf.bto
blc = bsf.blc

REPORT_STRATS = bns.REPORT_STRATS  # ["BH", "PULLBACK", "TREND", "MIXED5050"]
MATRIX_SHORT_LABELS = bns.MATRIX_SHORT_LABELS

# 배경(작업 지시서)에 제시된 기존 backtest_n_sensitivity.py 결과 — N=10/100은
# 재계산하지 않고 참고용으로만 표시(작업 지시서 "10과 100은 기존 결과 있으므로
# 참조만" 명시). 값 출처: 이 작업 지시서 본문 표(생존편향 제거 유니버스B, 0bp).
REFERENCE_N_TABLE = {
    10: {"BH": (17.01, 35.0), "PULLBACK": (10.41, 3.2), "TREND": (13.20, 21.4), "MIXED5050": (15.11, 29.1)},
    100: {"BH": (12.54, 27.3), "PULLBACK": (11.07, 2.1), "TREND": (13.19, 16.0), "MIXED5050": (13.07, 22.1)},
}

# [검증] N=20/30/50 @0bp 교차검증 기준값 — 작업 지시서 배경 표(=
# backtest_n_sensitivity.py 실측치)에서 그대로 채택. (median_cagr_pct, port_mdd_pct)
EXPECTED_N_SENSITIVITY_BASELINE = {
    20: {"BH": (16.04, 32.5), "PULLBACK": (11.01, 2.7), "TREND": (11.74, 15.4), "MIXED5050": (14.20, 25.1)},
    30: {"BH": (14.47, 28.5), "PULLBACK": (12.18, 2.0), "TREND": (13.59, 12.5), "MIXED5050": (14.05, 21.3)},
    50: {"BH": (14.26, 26.4), "PULLBACK": (12.93, 2.2), "TREND": (14.57, 13.7), "MIXED5050": (14.83, 20.6)},
}


# ══════════════════════════════════════════════════════════════
# [신규구현 1] 최악의 창(worst window) MDD
# ══════════════════════════════════════════════════════════════


def rolling_window_mdds(dates_ts: pd.DatetimeIndex, equity: np.ndarray, holding_years: int, step: int
                         ) -> List[Tuple[pd.Timestamp, pd.Timestamp, float]]:
    """bto.rolling_window_cagrs()와 완전히 동일한 창 경계 로직(스킵조건 포함) —
    CAGR 대신 그 창 내부의 MDD를 계산한다. 창 개수(n_windows)가 항상
    rolling_window_cagrs와 일치해야 함([검증] 절에서 실측 대조)."""
    n = len(dates_ts)
    out = []
    for start_idx in range(0, n, step):
        start_date = dates_ts[start_idx]
        target_end = start_date + pd.DateOffset(years=holding_years)
        end_idx = dates_ts.searchsorted(target_end)
        if end_idx >= n:
            break
        end_date = dates_ts[end_idx]
        e0 = equity[start_idx]
        if e0 <= 0:
            continue
        actual_years = (end_date - start_date).days / 365.25
        if actual_years <= 0:
            continue
        window_eq = equity[start_idx:end_idx + 1]
        peak = np.maximum.accumulate(window_eq)
        dd = np.where(peak > 0, (peak - window_eq) / peak, 0.0)
        mdd = float(np.max(dd)) * 100
        out.append((start_date, end_date, mdd))
    return out


def worst_window_mdd(dates, equity, holding_years: int, step: int) -> Tuple[Optional[float], int]:
    windows = rolling_window_mdds(pd.DatetimeIndex(dates), np.asarray(equity, dtype=float), holding_years, step)
    if not windows:
        return None, 0
    return max(m for _, _, m in windows), len(windows)


# ══════════════════════════════════════════════════════════════
# [신규구현 2] 자본 노출도(exposure) — run_*_v와 1:1 대응하는 포지션 추적
# ══════════════════════════════════════════════════════════════


def _track_bh(volume: np.ndarray, turnover_ma20: np.ndarray, floor_krw: float) -> np.ndarray:
    """run_bnh_v 대응: entry_idx 이전엔 equity=POSITION_KRW(현금), 이후엔 계속
    shares*close(투자중) — 청산은 구간 끝 강제청산 1회뿐이라 이후 계속 True."""
    n = len(volume)
    flags = np.zeros(n, dtype=bool)
    entered = False
    for i in range(n):
        if not entered and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
            entered = True
        flags[i] = entered
    return flags


def _track_pullback(close, rsi, bb_lower, ma100, volume, turnover_ma20, floor_krw: float) -> np.ndarray:
    """run_pullback_v 대응: equity[i]가 shares*c(투자중)로 대입되는 날만 True —
    진입일은 True(그날 이미 매수), 청산일은 False(그날 이미 현금화)."""
    n = len(close)
    flags = np.zeros(n, dtype=bool)
    position_open = False
    entry_price = None
    for i in range(n):
        c = close[i]
        r = rsi[i]
        if not position_open:
            if bsf._pullback_entry_signal(r, bb_lower[i], ma100[i], c) and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
                position_open = True
                entry_price = c
                flags[i] = True
        else:
            profit_pct = (c - entry_price) / entry_price
            reason = bsf._pullback_exit_reason(profit_pct, r)
            if reason and bsf._exit_ok(volume, i):
                position_open = False
                entry_price = None
                flags[i] = False
            else:
                flags[i] = True
    return flags


def _track_trend(close, ma200, volume, turnover_ma20, floor_krw: float) -> np.ndarray:
    """run_trend_v 대응: pending_entry/pending_exit 대기 로직까지 그대로 재현."""
    n = len(close)
    flags = np.zeros(n, dtype=bool)
    position_open = False
    pending_entry = False
    pending_exit = False
    for i in range(1, n):
        c = close[i]
        pc = close[i - 1]
        m = ma200[i]
        pm = ma200[i - 1]
        warm = np.isnan(m) or np.isnan(pm)
        if not position_open:
            if not warm:
                crossed_up = pc <= pm and c > m
                if crossed_up:
                    pending_entry = True
                elif pending_entry and c <= m:
                    pending_entry = False
                if pending_entry and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
                    position_open = True
                    pending_entry = False
                    flags[i] = True
        else:
            flags[i] = True
            if not warm:
                crossed_down = pc >= pm and c < m
                if crossed_down:
                    pending_exit = True
                elif pending_exit and c >= m:
                    pending_exit = False
                if pending_exit and bsf._exit_ok(volume, i):
                    position_open = False
                    pending_exit = False
                    flags[i] = False
    return flags


def _track_monthly(dates, volume, turnover_ma20, floor_krw: float) -> np.ndarray:
    """run_dca_v/run_dip_weighted_v 대응: 첫 매수 이후로는 계속 투자중으로 취급
    (두 함수 모두 "현금 대기" 상태를 모델링하지 않음 — 모듈 docstring
    [신규구현 2] 절 참조)."""
    dates_ts = pd.DatetimeIndex(dates)
    n = len(dates_ts)
    flags = np.zeros(n, dtype=bool)
    bought_month = None
    started = False
    for i in range(n):
        ym = (dates_ts[i].year, dates_ts[i].month)
        if ym != bought_month and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
            bought_month = ym
            started = True
        flags[i] = started
    return flags


def track_invested_on_slice(strat: str, s: Dict, floor_krw: float) -> np.ndarray:
    volume, turnover_ma20 = s["volume"], s["turnover_ma20"]
    if strat == "BH":
        return _track_bh(volume, turnover_ma20, floor_krw)
    if strat == "PULLBACK":
        return _track_pullback(s["close"], s["rsi"], s["bb_lower"], s["ma100"], volume, turnover_ma20, floor_krw)
    if strat == "TREND":
        return _track_trend(s["close"], s["ma200"], volume, turnover_ma20, floor_krw)
    if strat in ("DCA", "DIP_WEIGHTED"):
        return _track_monthly(s["dates"], volume, turnover_ma20, floor_krw)
    raise ValueError(f"unknown strategy for exposure tracking: {strat}")


def build_invested_flags_chained(strat: str, d: Dict, segments: List[Dict], floor_krw: float) -> np.ndarray:
    """build_symbol_chained_curve와 동일하게 구간별로 순회하며 이어붙인다
    (동일한 세그먼트 순서 -> 동일한 길이/날짜의 배열이 나옴이 보장됨)."""
    flags_list = []
    for seg in segments:
        s = bsf.slice_arrays(d, seg["start_idx"], seg["end_idx"])
        flags_list.append(track_invested_on_slice(strat, s, floor_krw))
    if not flags_list:
        return np.array([], dtype=bool)
    return np.concatenate(flags_list)


def _combine_symbol_series_no_truncate(sym_dict: Dict[str, Tuple[np.ndarray, np.ndarray]]) -> Optional[pd.Series]:
    """blc.build_portfolio_equity와 동일한 outer-join+ffill+fillna(0)+sum이지만,
    "합계가 0인 선두 구간 절사"는 하지 않는다 — 노출도는 0%도 유효한 관측값이라
    절사하면 안 됨(수정 아님, blc.build_portfolio_equity를 호출하지 않고 그
    합산 로직만 새로 재현한 것)."""
    if not sym_dict:
        return None
    series_list = [pd.Series(np.asarray(eq, dtype=float), index=pd.DatetimeIndex(dates), name=sym)
                   for sym, (dates, eq) in sym_dict.items()]
    df = pd.concat(series_list, axis=1).sort_index()
    df = df.ffill().fillna(0.0)
    return df.sum(axis=1)


def build_total_and_invested_curves(
    symbol_arrays: Dict[str, Dict], segments_by_symbol: Dict[str, List[Dict]],
    dca_monthly: float, floor_krw: float
) -> Tuple[Dict[str, Tuple[Optional[np.ndarray], Optional[np.ndarray]]], Dict[str, Tuple[Optional[np.ndarray], Optional[np.ndarray]]]]:
    """BASE_STRATEGY_ORDER 5개 전략에 대해 (총자본곡선, 투자중평가액곡선)을
    동일한 세그먼트에서 함께 만든다. 총자본곡선은 blc.build_portfolio_equity를
    그대로 호출하므로 bsf.build_portfolio_curves_for_universe가 만드는 것과
    (같은 입력이면) 완전히 동일하다 — 이 함수가 하는 추가 작업은 투자중평가액
    곡선뿐이다."""
    per_symbol_total: Dict[str, Dict[str, Tuple[np.ndarray, np.ndarray]]] = {s: {} for s in bsf.BASE_STRATEGY_ORDER}
    per_symbol_invested: Dict[str, Dict[str, Tuple[np.ndarray, np.ndarray]]] = {s: {} for s in bsf.BASE_STRATEGY_ORDER}

    for sym, segs in segments_by_symbol.items():
        if not segs:
            continue
        d = symbol_arrays[sym]
        for strat in bsf.BASE_STRATEGY_ORDER:
            dts, eq = bsf.build_symbol_chained_curve(strat, d, segs, dca_monthly, floor_krw)
            if dts is None:
                continue
            inv_flags = build_invested_flags_chained(strat, d, segs, floor_krw)
            per_symbol_total[strat][sym] = (dts, eq)
            per_symbol_invested[strat][sym] = (dts, eq * inv_flags.astype(float))

    total_curves: Dict[str, Tuple[Optional[np.ndarray], Optional[np.ndarray]]] = {}
    invested_curves: Dict[str, Tuple[Optional[np.ndarray], Optional[np.ndarray]]] = {}
    for strat in bsf.BASE_STRATEGY_ORDER:
        t_dates, t_eq = blc.build_portfolio_equity(per_symbol_total[strat])
        total_curves[strat] = (t_dates, t_eq)
        inv_raw = _combine_symbol_series_no_truncate(per_symbol_invested[strat])
        if t_dates is None or inv_raw is None:
            invested_curves[strat] = (None, None)
            continue
        inv_aligned = inv_raw.reindex(t_dates).ffill().fillna(0.0)
        invested_curves[strat] = (t_dates, inv_aligned.to_numpy())
    return total_curves, invested_curves


def compute_exposure_stats(
    total_curves: Dict[str, Tuple[Optional[np.ndarray], Optional[np.ndarray]]],
    invested_curves: Dict[str, Tuple[Optional[np.ndarray], Optional[np.ndarray]]],
) -> Dict[str, Dict]:
    stats: Dict[str, Dict] = {}
    for strat, (t_dates, t_eq) in total_curves.items():
        if t_dates is None:
            stats[strat] = {"avg_exposure_pct": None, "zero_days_pct": None, "n_days": 0}
            continue
        _, i_eq = invested_curves[strat]
        t_arr = np.asarray(t_eq, dtype=float)
        i_arr = np.asarray(i_eq, dtype=float)
        ratio = np.where(t_arr > 0, i_arr / np.where(t_arr > 0, t_arr, 1.0), 0.0)
        stats[strat] = {
            "avg_exposure_pct": float(np.mean(ratio)) * 100,
            "zero_days_pct": float(np.mean(ratio < 1e-9)) * 100,
            "n_days": len(ratio),
        }

    # MIXED5050 근사: 0.5*BH노출도 + 0.5*TREND노출도 (BH/TREND 총자본곡선 교집합 날짜에서)
    bh_t_dates, bh_t_eq = total_curves.get("BH", (None, None))
    tr_t_dates, tr_t_eq = total_curves.get("TREND", (None, None))
    if bh_t_dates is not None and tr_t_dates is not None:
        _, bh_i_eq = invested_curves["BH"]
        _, tr_i_eq = invested_curves["TREND"]
        bh_ratio = pd.Series(np.asarray(bh_i_eq, dtype=float), index=pd.DatetimeIndex(bh_t_dates)) / \
            pd.Series(np.asarray(bh_t_eq, dtype=float), index=pd.DatetimeIndex(bh_t_dates)).replace(0.0, np.nan)
        tr_ratio = pd.Series(np.asarray(tr_i_eq, dtype=float), index=pd.DatetimeIndex(tr_t_dates)) / \
            pd.Series(np.asarray(tr_t_eq, dtype=float), index=pd.DatetimeIndex(tr_t_dates)).replace(0.0, np.nan)
        joined = pd.concat([bh_ratio, tr_ratio], axis=1, join="inner").fillna(0.0)
        mixed_ratio = 0.5 * joined.iloc[:, 0] + 0.5 * joined.iloc[:, 1]
        stats["MIXED5050"] = {
            "avg_exposure_pct": float(mixed_ratio.mean()) * 100,
            "zero_days_pct": float((mixed_ratio.to_numpy() < 1e-9).mean()) * 100,
            "n_days": len(mixed_ratio),
        }
    else:
        stats["MIXED5050"] = {"avg_exposure_pct": None, "zero_days_pct": None, "n_days": 0}
    return stats


# ══════════════════════════════════════════════════════════════
# [신규구현 3] 고가주 실행 가능성 — membership_by_date 재사용
# ══════════════════════════════════════════════════════════════


def analyze_affordability(symbol_arrays: Dict[str, Dict], membership_by_date: Dict[pd.Timestamp, List[str]],
                           account_krw: float, n_val: int) -> List[Dict]:
    alloc = account_krw / n_val
    rows = []
    for r_date in sorted(membership_by_date.keys()):
        members = membership_by_date[r_date]
        prices = []
        n_unaffordable = 0
        for sym in members:
            d = symbol_arrays[sym]
            ok, idx = bsf.eligible_at(d, r_date)
            if not ok:
                continue
            price = float(d["close"][idx])
            prices.append(price)
            if price > alloc:
                n_unaffordable += 1
        if not prices:
            continue
        arr = np.array(prices)
        rows.append({
            "year": r_date.year, "date": r_date, "n_members": len(prices),
            "median_price": float(np.median(arr)), "max_price": float(np.max(arr)), "min_price": float(np.min(arr)),
            "n_unaffordable": n_unaffordable, "pct_unaffordable": n_unaffordable / len(prices) * 100,
            "n_remaining": len(prices) - n_unaffordable, "alloc": alloc,
        })
    return rows


# ══════════════════════════════════════════════════════════════
# 출력 헬퍼
# ══════════════════════════════════════════════════════════════


def print_extended_result_table(results: Dict[str, Dict], worst_wmdd: Dict[str, Optional[float]], strats: List[str]) -> None:
    header = (f"  {'전략':<40} {'CAGR중앙값%':>11} {'하위10%':>9} {'손실확률%':>9} "
              f"{'B&H상회율%':>10} {'포트MDD%':>9} {'최악창MDD%':>10} {'윈도우수':>7}")
    print(header)
    print("  " + "-" * (len(header) - 2))
    for strat in strats:
        d = results[strat]
        print(
            f"  {bsf.STRATEGY_LABELS[strat]:<40} {fmt(d['median']):>11} {fmt(d['p10']):>9} {fmt(d['loss_prob']):>9} "
            f"{fmt(d['beat_bh_pct']):>10} {fmt(d['port_mdd_pct']):>9} {fmt(worst_wmdd.get(strat)):>10} {d['n_windows']:>7}"
        )


def print_exposure_turnover_table(trade_counts: Dict[str, Dict[str, int]], exposure_stats: Dict[str, Dict],
                                   turnover_per_year: Dict[str, Optional[float]], strats: List[str]) -> None:
    header = (f"  {'전략':<40} {'총진입수':>9} {'라운드트립':>10} {'연간회전율':>10} "
              f"{'평균노출도%':>10} {'무포지션일수%':>12}")
    print(header)
    print("  " + "-" * (len(header) - 2))
    for strat in strats:
        tc = trade_counts.get(strat, {"entries": 0, "round_trips": 0})
        exp = exposure_stats.get(strat, {})
        note = "  (BH+TREND 근사, 연1회 리밸런싱 매매/비중drift 미반영)" if strat == "MIXED5050" else ""
        print(f"  {bsf.STRATEGY_LABELS[strat]:<40} {tc['entries']:>9} {tc['round_trips']:>10} "
              f"{fmt(turnover_per_year.get(strat)):>10} {fmt(exp.get('avg_exposure_pct')):>10} "
              f"{fmt(exp.get('zero_days_pct')):>12}{note}")


# ══════════════════════════════════════════════════════════════
# 메인
# ══════════════════════════════════════════════════════════════


def main():
    parser = argparse.ArgumentParser(description="N(유니버스 크기) 최종 판정 — 최악창MDD/노출도/고가주 실행가능성")
    parser.add_argument("--data-dir", default=bsf.DEFAULT_DATA_DIR)
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--n-list", default="20,30,40,50,70")
    parser.add_argument("--liquidity-floor-krw", type=float, default=bsf.LIQUIDITY_FLOOR_KRW_DEFAULT)
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--holding-years", type=int, default=3)
    parser.add_argument("--slippage-bps", default="0,10,20,30")
    parser.add_argument("--account-krw", type=float, default=10_000_000.0)
    parser.add_argument("--mdd-limit", type=float, default=15.0)
    parser.add_argument("--afford-n-list", default="20,30,40,50", help="고가주 실행가능성 분석 대상 N(작업 지시서 명시)")
    args = parser.parse_args()

    n_list = sorted(set(int(x) for x in args.n_list.split(",") if x.strip() != ""))
    slippage_list = [float(x) for x in args.slippage_bps.split(",") if x.strip() != ""]
    afford_n_list = sorted(set(int(x) for x in args.afford_n_list.split(",") if x.strip() != ""))
    baseline_bps = slippage_list[0]
    step = bto.STEP_TRADING_DAYS

    t0 = time.time()
    print(f"[INFO] 시작: data_dir={args.data_dir}, start={args.start}, N={n_list}, "
          f"slippage_bps={slippage_list}, account_krw={args.account_krw:,.0f}, mdd_limit={args.mdd_limit}%", file=sys.stderr)
    print("[INFO] 네트워크 호출 없음 — 로컬 CSV만 읽음 (bsf/bns 재사용, 소스 수정 없음)", file=sys.stderr)

    # ---- 유니버스/후보풀/가격데이터 — N/슬리피지와 무관하게 1회만 로드(공유) ----
    universe = bsf.load_universe_csv(args.data_dir)
    pool = bsf.build_pool(universe, args.data_dir, None)
    print(f"[INFO] 후보풀(우선주/SPAC 제외 후): {len(pool)}종목", file=sys.stderr)

    symbol_arrays: Dict[str, Dict] = {}
    skipped = []
    for i, (_, row) in enumerate(pool.iterrows()):
        code = row["Symbol"]
        df = bsf.load_symbol_csv(args.data_dir, code)
        if df is None or df.empty:
            skipped.append(code)
            continue
        symbol_arrays[code] = bsf.prepare_symbol_arrays(df, row)
        if (i + 1) % 200 == 0:
            print(f"[INFO] {i + 1}/{len(pool)} 종목 로드 진행... (경과 {time.time()-t0:.0f}초)", file=sys.stderr)
    print(f"[INFO] 로드 완료: {len(symbol_arrays)}/{len(pool)}종목 사용 (파일없음/빈파일 {len(skipped)})", file=sys.stderr)

    calendar = bsf.build_reference_calendar(args.data_dir, pool)
    start_ts = pd.Timestamp(args.start)
    if calendar[0] > start_ts:
        start_ts = calendar[0]
    rebalance_dates = bsf.build_rebalance_dates(calendar, start_ts)
    print(f"[INFO] 리밸런싱 시점 {len(rebalance_dates)}개 (N과 무관, 1회만 계산)", file=sys.stderr)

    print("=" * 140)
    print("N(유니버스 크기) 최종 판정 — 최악창MDD / 자본노출도 / 고가주 실행가능성 (로컬 CSV, 네트워크 0건)")
    print("=" * 140)
    print(f"기간: {args.start} ~ 각 종목 로컬데이터 마지막일  |  후보풀: {len(pool)}종목  |  로드성공 {len(symbol_arrays)}종목")
    print(f"N 목록: {n_list}  |  슬리피지 격자: {slippage_list}bp  |  모의계좌: {args.account_krw:,.0f}원  |  MDD 판정기준: {args.mdd_limit}%")
    print()

    # ──────────────────────────────────────────
    # N별 계산
    # ──────────────────────────────────────────
    all_results: Dict[int, Dict] = {}
    all_worst_wmdd: Dict[int, Dict[float, Dict[str, Optional[float]]]] = {}
    all_exposure: Dict[int, Dict] = {}
    all_trade_counts: Dict[int, Dict] = {}
    all_turnover: Dict[int, Dict[str, Optional[float]]] = {}
    all_membership_by_date: Dict[int, Dict[pd.Timestamp, List[str]]] = {}

    for n_val in n_list:
        print(f"[INFO] N={n_val} 멤버십 구간 구축 시작...", file=sys.stderr)
        segments_by_symbol, membership_by_date = bsf.build_membership_segments(symbol_arrays, rebalance_dates, n_val)
        all_membership_by_date[n_val] = membership_by_date
        n_members_ever = sum(1 for s in segments_by_symbol.values() if s)
        n_segments = sum(len(s) for s in segments_by_symbol.values())
        print(f"[INFO] N={n_val}: {n_members_ever}종목이 한 번 이상 멤버, 총 {n_segments}개 구간", file=sys.stderr)

        trade_counts = bns.count_trades_for_universe(symbol_arrays, segments_by_symbol, args.liquidity_floor_krw)
        all_trade_counts[n_val] = trade_counts

        # ---- 노출도(슬리피지 무관 — 신호는 가격/지표로만 결정) ----
        print(f"[INFO] N={n_val} 노출도(exposure) 계산 시작...", file=sys.stderr)
        total_curves, invested_curves = build_total_and_invested_curves(
            symbol_arrays, segments_by_symbol, args.dca_monthly, args.liquidity_floor_krw
        )
        exposure_stats = compute_exposure_stats(total_curves, invested_curves)
        all_exposure[n_val] = exposure_stats
        print(f"[INFO] N={n_val} 노출도 계산 완료. (경과 {time.time()-t0:.0f}초)", file=sys.stderr)

        # ---- 슬리피지 격자별 결과 + 최악창MDD ----
        results_by_bps: Dict[float, Dict[str, Dict]] = {}
        worst_wmdd_by_bps: Dict[float, Dict[str, Optional[float]]] = {}
        turnover_years: Dict[str, Optional[float]] = {}
        for bps in slippage_list:
            with bsf.patched_fees(bps):
                portfolio = bsf.build_portfolio_curves_for_universe(
                    symbol_arrays, segments_by_symbol, args.dca_monthly, args.liquidity_floor_krw
                )
                results = bsf.evaluate_portfolio_curves(portfolio, args.holding_years, step)
            results_by_bps[bps] = results

            wmdd_this_bps: Dict[str, Optional[float]] = {}
            for strat in bsf.STRATEGY_ORDER:
                dts, eq = portfolio[strat]
                if dts is None:
                    wmdd_this_bps[strat] = None
                    continue
                wmdd, n_w = worst_window_mdd(dts, eq, args.holding_years, step)
                wmdd_this_bps[strat] = wmdd
                if bps == baseline_bps and n_w != results[strat]["n_windows"]:
                    print(f"[WARN] N={n_val} {strat} bps={bps}: 최악창MDD 윈도우수({n_w}) != CAGR분포 윈도우수"
                          f"({results[strat]['n_windows']}) — 창 경계 로직 불일치 의심", file=sys.stderr)
                if bps == baseline_bps:
                    sm = bls.summarize_equity(pd.DatetimeIndex(dts), np.asarray(eq, dtype=float))
                    turnover_years[strat] = (
                        trade_counts[strat]["round_trips"] / sm["years"]
                        if strat in trade_counts and sm["years"] and sm["years"] > 0 else None
                    )
            worst_wmdd_by_bps[bps] = wmdd_this_bps
            print(f"[INFO] N={n_val} 슬리피지 {bps}bp 완료. (경과 {time.time()-t0:.0f}초)", file=sys.stderr)

        all_results[n_val] = results_by_bps
        all_worst_wmdd[n_val] = worst_wmdd_by_bps
        all_turnover[n_val] = turnover_years

    # ──────────────────────────────────────────
    # [출력1] N별 상세 결과표(전략4종, 슬리피지 격자 전체) + 거래횟수/회전율/노출도
    # ──────────────────────────────────────────
    for n_val in n_list:
        alloc = args.account_krw / n_val
        print("=" * 140)
        print(f"[N={n_val}] 모의계좌 {args.account_krw:,.0f}원 기준 종목당 배분액 {alloc:,.0f}원")
        print("=" * 140)
        for bps in slippage_list:
            print(f"  --- 슬리피지 {bps}bp, {args.holding_years}년 보유 시작시점 무작위화 ---")
            print_extended_result_table(all_results[n_val][bps], all_worst_wmdd[n_val][bps], REPORT_STRATS)
            print()
        print(f"  [거래횟수/회전율/노출도 — 전부 슬리피지와 무관(신호는 가격/지표로만 결정)]")
        print_exposure_turnover_table(all_trade_counts[n_val], all_exposure[n_val], all_turnover[n_val], REPORT_STRATS)
        print()

    # ──────────────────────────────────────────
    # [출력2] N × 전략 종합 매트릭스 (베이스라인 슬리피지 기준)
    # ──────────────────────────────────────────
    print("=" * 140)
    print(f"[출력2] N × 전략 종합 매트릭스 (슬리피지 {baseline_bps}bp 기준)")
    print("=" * 140)

    def print_matrix(title: str, value_fn) -> None:
        print(f"  [{title}]")
        header = f"    {'N':>5} " + "".join(f"{MATRIX_SHORT_LABELS[s]:>16}" for s in REPORT_STRATS)
        print(header)
        for n_val in n_list:
            row = f"    {n_val:>5} "
            for s in REPORT_STRATS:
                row += f"{value_fn(n_val, s):>16}"
            print(row)
        print()

    print_matrix("CAGR중앙값%", lambda n, s: fmt(all_results[n][baseline_bps][s]["median"]))
    print_matrix("포트MDD%(전체기간)", lambda n, s: fmt(all_results[n][baseline_bps][s]["port_mdd_pct"]))
    print_matrix("최악창MDD%", lambda n, s: fmt(all_worst_wmdd[n][baseline_bps].get(s)))
    print_matrix("평균노출도%", lambda n, s: fmt(all_exposure[n][s].get("avg_exposure_pct")))
    print_matrix("무포지션일수%", lambda n, s: fmt(all_exposure[n][s].get("zero_days_pct")))
    print_matrix("완결라운드트립", lambda n, s: str(all_trade_counts[n][s]["round_trips"]))
    print_matrix("연간회전율", lambda n, s: fmt(all_turnover[n].get(s)))

    def exposure_normalized_return(n_val: int, strat: str) -> str:
        median = all_results[n_val][baseline_bps][strat]["median"]
        exp_pct = all_exposure[n_val][strat].get("avg_exposure_pct")
        if median is None or exp_pct is None or exp_pct < 1.0:
            return fmt(None)
        return fmt(median / (exp_pct / 100.0))

    print_matrix("노출당수익(CAGR/노출도)", exposure_normalized_return)

    print("  [참고: backtest_n_sensitivity.py 기존 결과, 이 스크립트에서 재계산 안 함(0bp 기준)]")
    for n_val, row in REFERENCE_N_TABLE.items():
        print(f"    N={n_val}: " + ", ".join(f"{MATRIX_SHORT_LABELS[s]}={row[s][0]}%/MDD{row[s][1]}%" for s in REPORT_STRATS))
    print()

    # ──────────────────────────────────────────
    # [출력3] 고가주 실행 가능성
    # ──────────────────────────────────────────
    print("=" * 140)
    print(f"[출력3] 고가주 실행 가능성 — 모의계좌 {args.account_krw:,.0f}원 기준 종목당 배분액으로 1주도 못 사는 종목 비율")
    print("=" * 140)
    for n_val in afford_n_list:
        if n_val not in all_membership_by_date:
            print(f"  [N={n_val}] --n-list에 없어 멤버십 스냅샷이 없음(별도 계산 필요) — 건너뜀")
            continue
        rows = analyze_affordability(symbol_arrays, all_membership_by_date[n_val], args.account_krw, n_val)
        alloc = args.account_krw / n_val
        print(f"  [N={n_val}] 종목당 배분액 {alloc:,.0f}원")
        header = (f"    {'연도':>6} {'편입종목수':>9} {'중앙값(원)':>12} {'최대(원)':>12} {'최소(원)':>10} "
                  f"{'1주도못삼(개)':>12} {'1주도못삼(%)':>12} {'제외후남는종목수':>14}")
        print(header)
        for r in rows:
            print(f"    {r['year']:>6} {r['n_members']:>9} {r['median_price']:>12,.0f} {r['max_price']:>12,.0f} "
                  f"{r['min_price']:>10,.0f} {r['n_unaffordable']:>12} {r['pct_unaffordable']:>11.1f}% "
                  f"{r['n_remaining']:>14}")
        avg_pct = np.mean([r["pct_unaffordable"] for r in rows]) if rows else None
        print(f"    -> 연평균 '1주도 못 사는 종목' 비율: {fmt(avg_pct)}%")
        print()

    # ──────────────────────────────────────────
    # [출력4] 종합 판정표 (베이스라인 슬리피지 기준, 최악창MDD로 판정)
    # ──────────────────────────────────────────
    print("=" * 140)
    print(f"[출력4] 종합 판정표 (슬리피지 {baseline_bps}bp 기준, 판정 = 최악창MDD <= {args.mdd_limit}%)")
    print("=" * 140)
    header = (f"  {'N':>5} {'전략':<32} {'CAGR중앙%':>10} {'하위10%':>9} {'포트MDD%':>9} "
              f"{'최악창MDD%':>10} {'평균노출도%':>10} {'라운드트립':>9} {f'MDD<={args.mdd_limit:.0f}%':>10}")
    print(header)
    passing_rows = []
    for n_val in n_list:
        for strat in REPORT_STRATS:
            d = all_results[n_val][baseline_bps][strat]
            wmdd = all_worst_wmdd[n_val][baseline_bps].get(strat)
            exp_pct = all_exposure[n_val][strat].get("avg_exposure_pct")
            rt = all_trade_counts[n_val][strat]["round_trips"]
            passed = wmdd is not None and wmdd <= args.mdd_limit
            mark = "PASS" if passed else "FAIL"
            print(f"  {n_val:>5} {bsf.STRATEGY_LABELS[strat]:<32} {fmt(d['median']):>10} {fmt(d['p10']):>9} "
                  f"{fmt(d['port_mdd_pct']):>9} {fmt(wmdd):>10} {fmt(exp_pct):>10} {rt:>9} {mark:>10}")
            if passed:
                passing_rows.append((n_val, strat, d['median'], d['p10'], d['port_mdd_pct'], wmdd, exp_pct, rt))
    print()

    print(f"  [MDD {args.mdd_limit}% 이내 통과 조합 — CAGR중앙값 순 정렬]")
    if passing_rows:
        passing_rows.sort(key=lambda r: -(r[2] if r[2] is not None else -999))
        header2 = (f"    {'순위':>4} {'N':>5} {'전략':<32} {'CAGR중앙%':>10} {'하위10%':>9} "
                   f"{'포트MDD%':>9} {'최악창MDD%':>10} {'평균노출도%':>10} {'라운드트립':>9}")
        print(header2)
        for i, (n_val, strat, med, p10, pmdd, wmdd, exp_pct, rt) in enumerate(passing_rows):
            print(f"    {i+1:>4} {n_val:>5} {bsf.STRATEGY_LABELS[strat]:<32} {fmt(med):>10} {fmt(p10):>9} "
                  f"{fmt(pmdd):>9} {fmt(wmdd):>10} {fmt(exp_pct):>10} {rt:>9}")
    else:
        print(f"    통과 조합 없음 (베이스라인 {baseline_bps}bp, 최악창MDD 기준)")
    print()

    # ──────────────────────────────────────────
    # [출력5] 슬리피지별 판정 매트릭스 — 위 판정이 슬리피지에 얼마나 강건한가
    # ──────────────────────────────────────────
    print("=" * 140)
    print(f"[출력5] 슬리피지별 판정 매트릭스 (최악창MDD <= {args.mdd_limit}% 기준, PASS/FAIL)")
    print("=" * 140)
    header3 = f"  {'N':>5} {'전략':<32}" + "".join(f"{f'{bps}bp':>8}" for bps in slippage_list)
    print(header3)
    for n_val in n_list:
        for strat in REPORT_STRATS:
            row = f"  {n_val:>5} {bsf.STRATEGY_LABELS[strat]:<32}"
            for bps in slippage_list:
                wmdd = all_worst_wmdd[n_val][bps].get(strat)
                mark = "PASS" if (wmdd is not None and wmdd <= args.mdd_limit) else "FAIL"
                row += f"{mark:>8}"
            print(row)
    print()

    # ──────────────────────────────────────────
    # [검증1] N=20/30/50 @0bp 교차검증 — backtest_n_sensitivity.py 실측치와 일치하는가
    # ──────────────────────────────────────────
    print("=" * 140)
    print("[검증1] N=20/30/50, 슬리피지 0bp 결과가 backtest_n_sensitivity.py 실측치(작업 지시서 배경 표)와 일치하는가")
    print("=" * 140)
    if 0.0 in slippage_list:
        all_match = True
        for n_val, exp_by_strat in EXPECTED_N_SENSITIVITY_BASELINE.items():
            if n_val not in all_results:
                print(f"  N={n_val}: --n-list에 없어 생략")
                continue
            for strat, (exp_median, exp_mdd) in exp_by_strat.items():
                # 기대값(작업 지시서 배경 표)은 소수점 1자리로 반올림된 값이라
                # 허용오차를 0.06(반올림 오차 상한 0.05 + 부동소수 여유)으로 둔다.
                act = all_results[n_val][0.0][strat]
                m_match = act["median"] is not None and abs(act["median"] - exp_median) < 0.06
                d_match = act["port_mdd_pct"] is not None and abs(act["port_mdd_pct"] - exp_mdd) < 0.06
                match = m_match and d_match
                all_match = all_match and match
                mark = "OK" if match else "MISMATCH"
                print(f"  N={n_val:>3} {bsf.STRATEGY_LABELS[strat]:<32} "
                      f"CAGR중앙 실측={fmt(act['median']):>8} 기대={exp_median:>8}  "
                      f"포트MDD 실측={fmt(act['port_mdd_pct']):>8} 기대={exp_mdd:>8}  [{mark}]")
        print(f"  종합 판정: {'전부 일치' if all_match else '불일치 발견 — 원인 규명 필요'}")
    else:
        print("  슬리피지 0bp가 --slippage-bps에 없어 교차검증 생략")
    print()

    # ──────────────────────────────────────────
    # [검증2] 노출도 상식 검증 — B&H는 100%에 가까워야 하고, 눌림목은 현저히 낮아야 함
    # ──────────────────────────────────────────
    print("=" * 140)
    print("[검증2] 노출도 상식 검증 (B&H 평균노출도가 높아야 하고, 눌림목이 B&H보다 현저히 낮아야 정상)")
    print("=" * 140)
    for n_val in n_list:
        bh_exp = all_exposure[n_val]["BH"].get("avg_exposure_pct")
        pb_exp = all_exposure[n_val]["PULLBACK"].get("avg_exposure_pct")
        bh_ok = bh_exp is not None and bh_exp >= 70.0
        gap_ok = (bh_exp is not None and pb_exp is not None and pb_exp < bh_exp - 20.0)
        verdict = "정상(가정과 부합)" if (bh_ok and gap_ok) else "확인 필요(가정과 어긋남 — 원인 조사 필요)"
        print(f"  N={n_val:>3}  B&H노출도={fmt(bh_exp)}%(>=70% 기대)  눌림목노출도={fmt(pb_exp)}%  -> {verdict}")
    print()

    elapsed = time.time() - t0
    print(f"[INFO] 전체 완료. 총 소요시간 {elapsed:.0f}초", file=sys.stderr)
    print("=" * 140)


if __name__ == "__main__":
    main()
