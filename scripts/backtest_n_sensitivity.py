# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_n_sensitivity.py

r"""
N(유니버스 크기) 민감도 분석 — 로컬 CSV 전용, 네트워크 호출 0건, 읽기 전용.

배경: scripts/backtest_survivorship_free.py(생존편향 제거 백테스트, N=100)로 얻은
"추세추종MA200이 혼합50:50·B&H·눌림목보다 우수"라는 결론이 있으나, 외부 AI 리뷰가
"실전 모의계좌(1천만원)로는 100종목이 비현실적 — N=10~20으로 줄여야 하는데, N=100
백테스트를 N=10~20 실전의 근거로 쓰는 것은 부적절"이라 지적했다. 이 스크립트는
N=10/15/20/30/50/100 각각에서 4대 전략(B&H/눌림목/추세추종MA200/혼합50:50)의
우열이 유지되는지, 거래 횟수·종목당 배분액이 실전에서 현실적인지, 슬리피지가
얼마나 오르면 추세추종과 혼합50:50의 순위가 뒤집히는지를 검증한다.

이 스크립트는 새 로직을 최소한으로만 추가한다 — 유니버스B 구성(멤버십 랭킹/
리밸런싱), 전략 시뮬레이터(run_*_v), 상폐 처리(classify_delisting_reason/
build_membership_segments/finalize_segment_equity), 유동성 필터(_entry_ok/
_exit_ok), Volume>0 조건은 전부 backtest_survivorship_free.py(bsf)를 그대로
import해서 재사용한다(아래 [재사용] 절). 이 스크립트가 새로 구현하는 것은
(1) N을 인자로 받아 bsf.build_membership_segments를 반복 호출하는 루프,
(2) 거래 횟수(총 진입 수/완결 라운드트립 수) 집계 — bsf에는 없는 지표라 아래
[신규구현 - 거래횟수 집계] 절의 카운팅 함수를 추가했다. 이 카운팅 함수들도 신호
판정 자체는 bsf의 조건 함수(_entry_ok/_exit_ok/_pullback_entry_signal/
_pullback_exit_reason)를 그대로 호출해 재사용하고, 진입/청산 "횟수를 세는
제어흐름"만 새로 작성했다(PnL 계산은 하지 않음 — bsf.run_*_v가 이미 계산).

─────────────────────────────────────────────────────────────
[재사용] backtest_survivorship_free.py(bsf)에서 그대로 import (한 줄도 수정 안 함)
─────────────────────────────────────────────────────────────
  - load_universe_csv/load_symbol_csv/build_pool          : 로컬 CSV 로드 + 후보풀
  - prepare_symbol_arrays/build_reference_calendar/
    build_rebalance_dates                                  : 지표 계산 + 리밸런싱 캘린더
  - build_membership_segments                              : 유니버스B(Point-in-Time)
    멤버십 구간 구축 — membership_top_n 인자를 N으로 바꿔가며 그대로 재사용
  - slice_arrays/run_strategy_on_slice/finalize_segment_equity/
    build_symbol_chained_curve/build_mixed_5050/
    build_portfolio_curves_for_universe/evaluate_portfolio_curves
                                                             : 전략 시뮬레이터 +
    상폐 처리(finalize_segment_equity의 DELIST_BANKRUPT_NODATA 전손 처리 등) +
    포트폴리오 합산 + 분포 통계, 전부 그대로 호출
  - patched_fees                                            : 슬리피지(bps) 임시 인상
  - _entry_ok/_exit_ok/_pullback_entry_signal/_pullback_exit_reason
                                                             : 유동성 게이팅 +
    Volume>0 조건 + 눌림목 신호 판정 — 거래횟수 카운팅 함수가 그대로 호출
  - STRATEGY_ORDER/STRATEGY_LABELS/BASE_STRATEGY_ORDER/fmt/bls/bto

  bsf import 시 네트워크 호출 없음(패키지 로드일 뿐) — bsf 자체가 네트워크 함수를
  전혀 호출하지 않는 모듈이므로 이 스크립트도 안전하다.

─────────────────────────────────────────────────────────────
[신규구현 - 거래횟수 집계] bsf에 없는 지표(총 진입 수/완결 라운드트립 수)
─────────────────────────────────────────────────────────────
  bsf의 run_*_v 함수들은 자본곡선(equity)만 반환하고 개별 체결 이벤트를 기록하지
  않는다. 여기서는 동일한 신호 판정 함수(bsf._entry_ok 등)를 그대로 호출하되,
  PnL 대신 "진입/청산이 몇 번 발생했는가"만 세는 대응 함수를 각 전략별로
  작성했다(run_bnh_v/run_pullback_v/run_trend_v/run_dca_v/run_dip_weighted_v의
  제어흐름과 1:1 대응 — 로직 자체를 바꾸지 않았음을 손으로 대조 확인).

  정의:
    총 진입 수    = 매수 체결이 실제로 일어난 횟수(월별 적립은 매월 1회 매수를
                    "진입 1건"으로 카운트 — 실전에서 매월 실제 주문이 나가므로).
    완결 라운드트립 = "진입 → 청산"이 쌍으로 완결된 횟수. 전략 자체 신호로 청산한
                    경우(눌림목 SL/TP/RSI, 추세추종 MA200 하향이탈)뿐 아니라,
                    구간 종료 시점에 포지션을 보유한 채로 강제청산된 경우
                    (RANK_DROP/DELIST_MERGER/DELIST_BANKRUPT_*)도 "포지션이
                    종료됐다"는 사실은 동일하므로 라운드트립 1건으로 센다(단
                    exit_type=STILL_MEMBER, 즉 관측기간 끝까지 포지션이 열려있는
                    경우는 청산이 없었으므로 라운드트립에 포함하지 않는다 — bsf의
                    finalize_segment_equity와 동일한 exit_type 분기를 그대로 사용).
    MIXED5050    = 두 하위 포트폴리오(BH 절반+TREND 절반)를 동시에 운용하는
                    구조이므로 그 아래 BH/TREND 거래 수를 단순 합산해 근사한다.
                    단, 연 1회 목표비중 재조정(bdc.build_blend_curve)은 "비중
                    재계산"일 뿐 실제 매매 주문을 이 스크립트가 모델링하지
                    않으므로(원본 bsf도 마찬가지) 그 재조정 매매 횟수는
                    포함되지 않는다 — 출력에 이 한계를 명시한다.

  종목당 배분액(실전 모의계좌 1천만원 가정)은 새 계산이 아니라 단순 나눗셈
  (account_krw / N)이며, 백테스트 시뮬레이션 자체와는 무관한 정보성 수치다
  (bsf의 개별 슬롯 시뮬레이션은 종목당 bls.POSITION_KRW=100만원 고정 그대로 사용
  — N을 바꿔도 슬롯 자본금 자체는 바꾸지 않는다. 이는 원본 스크립트의 설계를
  그대로 유지하기 위함이며, "종목당 배분액" 표는 그 결과에 실전 제약을 겹쳐보기
  위한 별도 참고 수치일 뿐이다).

CLI:
  python scripts/backtest_n_sensitivity.py
      [--data-dir ...] [--start 2015-01-01] [--n-list 10,15,20,30,50,100]
      [--liquidity-floor-krw 500000000] [--dca-monthly 100000]
      [--holding-years 3] [--slippage-bps 0,5,10,15,20,30,50]
      [--account-krw 10000000]

읽기 전용: 로컬 CSV 파일 쓰기 없음. 표준출력(결과)/표준에러(진행상황)만 사용.
네트워크 호출 없음(bsf도 이 스크립트도 로컬 파일만 읽음).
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

import backtest_survivorship_free as bsf  # noqa: E402  (재사용: 유니버스 구성/전략 시뮬레이터/상폐처리/유동성필터, 순수함수만 호출)

fmt = bsf.fmt

# 이 스크립트가 표로 강조 출력하는 4대 전략(작업 지시서 명시). DCA/DIP_WEIGHTED는
# bsf.build_portfolio_curves_for_universe가 어차피 내부에서 같이 계산하므로(스킵
# 불가 — bsf 수정 금지) 부록 표로만 곁들인다.
REPORT_STRATS = ["BH", "PULLBACK", "TREND", "MIXED5050"]
APPENDIX_STRATS = ["DCA", "DIP_WEIGHTED"]

# 종합 매트릭스([출력2])는 bsf.STRATEGY_LABELS(최장 34자)를 그대로 쓰면 열이
# 겹쳐 보여 이 스크립트 전용 짧은 표기만 별도로 둔다(내용 동일, 표시 폭만 축소).
MATRIX_SHORT_LABELS = {
    "BH": "B&H", "PULLBACK": "눌림목", "TREND": "추세추종MA200", "MIXED5050": "혼합50:50",
}

# N=100/슬리피지0bp 교차검증 기준값 — backtest_survivorship_free.py를 동일 기본값
# (--start 2015-01-01 --membership-top-n 100 --liquidity-floor-krw 5억
# --dca-monthly 100000 --holding-years 3)으로 직접 실행해 얻은 [출력2] 실측값
# (2026-09-06 실행, 로컬 데이터 987종목 스냅샷 기준). 표본 데이터가 바뀌지 않는 한
# 이 스크립트의 N=100/0bp 결과와 소수점까지 정확히 일치해야 한다(완전히 같은 함수를
# 같은 인자로 호출하므로).
EXPECTED_N100_BASELINE = {
    "BH":        {"median": 12.54, "p10": 6.08, "port_mdd_pct": 27.34},
    "PULLBACK":  {"median": 11.07, "p10": 7.56, "port_mdd_pct": 2.05},
    "TREND":     {"median": 13.19, "p10": 8.32, "port_mdd_pct": 16.00},
    "MIXED5050": {"median": 13.07, "p10": 7.21, "port_mdd_pct": 22.06},
}


# ──────────────────────────────────────────────
# [신규구현] 거래횟수 카운팅 — bsf의 조건 함수를 그대로 호출, 카운트만 새로 계산
# ──────────────────────────────────────────────


def _count_bh(volume: np.ndarray, turnover_ma20: np.ndarray, floor_krw: float) -> Tuple[int, int, bool]:
    n = len(volume)
    entered = False
    for i in range(n):
        if not entered and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
            entered = True
    return (1 if entered else 0), 0, entered


def _count_pullback(close, rsi, bb_lower, ma100, volume, turnover_ma20, floor_krw: float) -> Tuple[int, int, bool]:
    n = len(close)
    entries = 0
    exits = 0
    position_open = False
    entry_price = None
    for i in range(n):
        c = close[i]
        r = rsi[i]
        if not position_open:
            if bsf._pullback_entry_signal(r, bb_lower[i], ma100[i], c) and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
                position_open = True
                entry_price = c
                entries += 1
        else:
            profit_pct = (c - entry_price) / entry_price
            reason = bsf._pullback_exit_reason(profit_pct, r)
            if reason and bsf._exit_ok(volume, i):
                exits += 1
                position_open = False
                entry_price = None
    return entries, exits, position_open


def _count_trend(close, ma200, volume, turnover_ma20, floor_krw: float) -> Tuple[int, int, bool]:
    n = len(close)
    entries = 0
    exits = 0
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
                    entries += 1
                    pending_entry = False
        else:
            if not warm:
                crossed_down = pc >= pm and c < m
                if crossed_down:
                    pending_exit = True
                elif pending_exit and c >= m:
                    pending_exit = False
                if pending_exit and bsf._exit_ok(volume, i):
                    position_open = False
                    exits += 1
                    pending_exit = False
    return entries, exits, position_open


def _count_monthly(dates, volume, turnover_ma20, floor_krw: float) -> Tuple[int, int, bool]:
    """DCA/DIP_WEIGHTED 공용 — 월별 매수 타이밍은 두 전략이 동일(금액만 다름,
    카운팅에는 금액이 필요 없음)."""
    dates_ts = pd.DatetimeIndex(dates)
    n = len(dates_ts)
    entries = 0
    bought_month = None
    any_shares = False
    for i in range(n):
        ym = (dates_ts[i].year, dates_ts[i].month)
        if ym != bought_month and bsf._entry_ok(volume, turnover_ma20, i, floor_krw):
            entries += 1
            bought_month = ym
            any_shares = True
    return entries, 0, any_shares


def count_trades_on_slice(strat: str, s: Dict, floor_krw: float) -> Tuple[int, int, bool]:
    volume, turnover_ma20 = s["volume"], s["turnover_ma20"]
    if strat == "BH":
        return _count_bh(volume, turnover_ma20, floor_krw)
    if strat == "PULLBACK":
        return _count_pullback(s["close"], s["rsi"], s["bb_lower"], s["ma100"], volume, turnover_ma20, floor_krw)
    if strat == "TREND":
        return _count_trend(s["close"], s["ma200"], volume, turnover_ma20, floor_krw)
    if strat in ("DCA", "DIP_WEIGHTED"):
        return _count_monthly(s["dates"], volume, turnover_ma20, floor_krw)
    raise ValueError(f"unknown strategy for counting: {strat}")


def count_trades_for_universe(symbol_arrays: Dict[str, Dict], segments_by_symbol: Dict[str, List[Dict]],
                               floor_krw: float) -> Dict[str, Dict[str, int]]:
    totals = {s: {"entries": 0, "round_trips": 0} for s in bsf.BASE_STRATEGY_ORDER}
    for sym, segs in segments_by_symbol.items():
        if not segs:
            continue
        d = symbol_arrays[sym]
        for strat in bsf.BASE_STRATEGY_ORDER:
            for seg in segs:
                s = bsf.slice_arrays(d, seg["start_idx"], seg["end_idx"])
                entries, vol_exits, holding_at_end = count_trades_on_slice(strat, s, floor_krw)
                totals[strat]["entries"] += entries
                totals[strat]["round_trips"] += vol_exits
                if holding_at_end and seg["exit_type"] != "STILL_MEMBER":
                    totals[strat]["round_trips"] += 1  # 강제청산도 라운드트립 완결로 카운트([신규구현] 절 참조)
    totals["MIXED5050"] = {
        "entries": totals["BH"]["entries"] + totals["TREND"]["entries"],
        "round_trips": totals["BH"]["round_trips"] + totals["TREND"]["round_trips"],
    }
    return totals


# ──────────────────────────────────────────────
# 출력 헬퍼
# ──────────────────────────────────────────────


def print_result_table_n(n_val: int, results: Dict[str, Dict], strats: List[str]) -> None:
    header = (f"  {'전략':<40} {'CAGR중앙값%':>11} {'하위10%':>9} {'손실확률%':>9} "
              f"{'B&H상회율%':>10} {'포트MDD%':>9} {'포트전체CAGR%':>12} {'윈도우수':>7}")
    print(header)
    print("  " + "-" * (len(header) - 2))
    for strat in strats:
        d = results[strat]
        print(
            f"  {bsf.STRATEGY_LABELS[strat]:<40} {fmt(d['median']):>11} {fmt(d['p10']):>9} {fmt(d['loss_prob']):>9} "
            f"{fmt(d['beat_bh_pct']):>10} {fmt(d['port_mdd_pct']):>9} {fmt(d['port_cagr_pct']):>12} {d['n_windows']:>7}"
        )


def print_trade_count_table(trade_counts: Dict[str, Dict[str, int]]) -> None:
    header = f"  {'전략':<40} {'총진입수':>10} {'완결라운드트립':>14}"
    print(header)
    print("  " + "-" * (len(header) - 2))
    for strat in bsf.STRATEGY_ORDER:
        tc = trade_counts.get(strat)
        if tc is None:
            continue
        note = "  (BH+TREND 합산, 연1회 리밸런싱 매매 미포함)" if strat == "MIXED5050" else ""
        print(f"  {bsf.STRATEGY_LABELS[strat]:<40} {tc['entries']:>10} {tc['round_trips']:>14}{note}")


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="N(유니버스 크기) 민감도 분석 — 로컬 CSV 전용")
    parser.add_argument("--data-dir", default=bsf.DEFAULT_DATA_DIR)
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--n-list", default="10,15,20,30,50,100")
    parser.add_argument("--liquidity-floor-krw", type=float, default=bsf.LIQUIDITY_FLOOR_KRW_DEFAULT)
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--holding-years", type=int, default=3)
    parser.add_argument("--slippage-bps", default="0,5,10,15,20,30,50")
    parser.add_argument("--account-krw", type=float, default=10_000_000.0, help="실전 모의계좌 총액(종목당 배분액 계산용)")
    args = parser.parse_args()

    n_list = sorted(set(int(x) for x in args.n_list.split(",") if x.strip() != ""))
    slippage_list = [float(x) for x in args.slippage_bps.split(",") if x.strip() != ""]

    t0 = time.time()
    print(f"[INFO] 시작: data_dir={args.data_dir}, start={args.start}, N={n_list}, "
          f"slippage_bps={slippage_list}, account_krw={args.account_krw:,.0f}", file=sys.stderr)
    print("[INFO] 네트워크 호출 없음 — 로컬 CSV만 읽음 (backtest_survivorship_free.py 재사용, 소스 수정 없음)", file=sys.stderr)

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

    print("=" * 130)
    print("N(유니버스 크기) 민감도 분석 — 로컬 CSV 전용(네트워크 호출 0건), backtest_survivorship_free.py 순수함수 재사용")
    print("=" * 130)
    print(f"기간: {args.start} ~ 각 종목 로컬데이터 마지막일  |  후보풀: {len(pool)}종목  |  로드성공 {len(symbol_arrays)}종목")
    print(f"N 목록: {n_list}  |  슬리피지 격자: {slippage_list}bp  |  모의계좌: {args.account_krw:,.0f}원")
    print()

    # ──────────────────────────────────────────
    # N별 계산 — 멤버십 구간 재구축 + 거래횟수 집계 + 슬리피지 격자 전체 평가
    # ──────────────────────────────────────────
    all_results: Dict[int, Dict] = {}

    for n_val in n_list:
        print(f"[INFO] N={n_val} 멤버십 구간 구축 시작...", file=sys.stderr)
        segments_by_symbol, _ = bsf.build_membership_segments(symbol_arrays, rebalance_dates, n_val)
        n_members_ever = sum(1 for s in segments_by_symbol.values() if s)
        n_segments = sum(len(s) for s in segments_by_symbol.values())
        print(f"[INFO] N={n_val}: {n_members_ever}종목이 한 번 이상 멤버, 총 {n_segments}개 구간", file=sys.stderr)

        trade_counts = count_trades_for_universe(symbol_arrays, segments_by_symbol, args.liquidity_floor_krw)

        results_by_bps: Dict[float, Dict[str, Dict]] = {}
        for bps in slippage_list:
            with bsf.patched_fees(bps):
                portfolio = bsf.build_portfolio_curves_for_universe(
                    symbol_arrays, segments_by_symbol, args.dca_monthly, args.liquidity_floor_krw
                )
                results = bsf.evaluate_portfolio_curves(portfolio, args.holding_years, bsf.bto.STEP_TRADING_DAYS)
            results_by_bps[bps] = results
            print(f"[INFO] N={n_val} 슬리피지 {bps}bp 완료. (경과 {time.time()-t0:.0f}초)", file=sys.stderr)

        all_results[n_val] = {
            "n_members_ever": n_members_ever,
            "n_segments": n_segments,
            "trade_counts": trade_counts,
            "results_by_bps": results_by_bps,
        }

    baseline_bps = slippage_list[0]

    # ──────────────────────────────────────────
    # [출력1] N별 상세 결과표 (베이스라인 슬리피지 기준) + 거래횟수 + 배분액
    # ──────────────────────────────────────────
    for n_val in n_list:
        r = all_results[n_val]
        alloc = args.account_krw / n_val
        print("-" * 130)
        print(f"[N={n_val}] 실제 편입 종목수(누적) {r['n_members_ever']}, 구간수 {r['n_segments']}  |  "
              f"모의계좌 {args.account_krw:,.0f}원 기준 종목당 배분액 {alloc:,.0f}원")
        print(f"          결과(슬리피지 {baseline_bps}bp 기준, {args.holding_years}년 보유 시작시점 무작위화)")
        print("-" * 130)
        print_result_table_n(n_val, r["results_by_bps"][baseline_bps], REPORT_STRATS)
        print(f"  [부록: 요청 4종 외 참고 전략(bsf 내부에서 어차피 같이 계산됨)]")
        print_result_table_n(n_val, r["results_by_bps"][baseline_bps], APPENDIX_STRATS)
        print(f"  [거래 횟수 — 슬리피지와 무관(신호는 가격/지표로만 결정, N={n_val} 전체 구간 누적)]")
        print_trade_count_table(r["trade_counts"])
        print()

    # ──────────────────────────────────────────
    # [출력2] N × 전략 종합 매트릭스 (CAGR중앙값 / 포트MDD / 총진입수 / 라운드트립)
    # ──────────────────────────────────────────
    print("=" * 130)
    print(f"[출력2] N × 전략 종합 매트릭스 (슬리피지 {baseline_bps}bp 기준)")
    print("=" * 130)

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

    print_matrix("CAGR중앙값%", lambda n, s: fmt(all_results[n]["results_by_bps"][baseline_bps][s]["median"]))
    print_matrix("포트MDD%", lambda n, s: fmt(all_results[n]["results_by_bps"][baseline_bps][s]["port_mdd_pct"]))
    print_matrix("총진입수", lambda n, s: str(all_results[n]["trade_counts"][s]["entries"]))
    print_matrix("완결라운드트립", lambda n, s: str(all_results[n]["trade_counts"][s]["round_trips"]))

    # ──────────────────────────────────────────
    # [출력3] 종목당 배분액 현실성 표
    # ──────────────────────────────────────────
    print("=" * 130)
    print(f"[출력3] 종목당 배분액 (모의계좌 {args.account_krw:,.0f}원 기준)")
    print("=" * 130)
    print(f"  {'N':>5} {'종목당 배분액(원)':>18}")
    for n_val in n_list:
        print(f"  {n_val:>5} {args.account_krw / n_val:>18,.0f}")
    print()

    # ──────────────────────────────────────────
    # [출력4] N별 슬리피지 민감도 — 추세추종 vs 혼합50:50 CAGR중앙값 + 순위 역전 임계값
    # ──────────────────────────────────────────
    print("=" * 130)
    print(f"[출력4] N별 슬리피지 민감도 — 추세추종(MA200) vs 혼합50:50 CAGR중앙값 ({slippage_list}bp)")
    print("=" * 130)
    threshold_rows = []
    for n_val in n_list:
        r = all_results[n_val]["results_by_bps"]
        print(f"  [N={n_val}]")
        header = f"    {'전략':<30}" + "".join(f"{f'{bps}bp':>10}" for bps in slippage_list)
        print(header)
        for strat in ["TREND", "MIXED5050"]:
            row = f"    {bsf.STRATEGY_LABELS[strat]:<30}"
            for bps in slippage_list:
                row += f"{fmt(r[bps][strat]['median']):>10}"
            print(row)

        # 순위 역전 지점 탐색: TREND median - MIXED median 부호가 바뀌는 첫 구간
        diffs = []
        for bps in slippage_list:
            tm = r[bps]["TREND"]["median"]
            mm = r[bps]["MIXED5050"]["median"]
            diffs.append((bps, None if (tm is None or mm is None) else tm - mm))
        flip_bps_range = None
        prev_bps, prev_diff = diffs[0]
        for bps, diff in diffs[1:]:
            if prev_diff is not None and diff is not None and (prev_diff > 0) != (diff > 0):
                flip_bps_range = (prev_bps, bps)
                break
            prev_bps, prev_diff = bps, diff
        if flip_bps_range:
            print(f"    -> 순위 역전 구간: {flip_bps_range[0]}bp ~ {flip_bps_range[1]}bp 사이 (추세추종-혼합50:50 CAGR중앙값차 부호 전환)")
        else:
            sign = "추세추종 우위 유지" if (diffs[-1][1] is not None and diffs[-1][1] > 0) else \
                   ("혼합50:50 우위 유지" if diffs[-1][1] is not None else "판정불가(데이터 부족)")
            print(f"    -> 격자 {slippage_list}bp 범위 내 순위 역전 없음 ({sign}, {slippage_list[0]}bp~{slippage_list[-1]}bp 전 구간)")
        threshold_rows.append((n_val, flip_bps_range))
        print()

    print("  [N별 역전 임계값 요약]")
    for n_val, flip in threshold_rows:
        label = f"{flip[0]}bp~{flip[1]}bp 사이" if flip else "격자 범위 내 없음"
        print(f"    N={n_val:>4}: {label}")
    print()

    # ──────────────────────────────────────────
    # [출력5] N 의존성 — N=최소 vs N=최대 CAGR중앙값 차이
    # ──────────────────────────────────────────
    n_min, n_max = n_list[0], n_list[-1]
    print("=" * 130)
    print(f"[출력5] N 의존성 — N={n_min} vs N={n_max} CAGR중앙값 차이 (슬리피지 {baseline_bps}bp 기준)")
    print("=" * 130)
    header = f"  {'전략':<40} {f'N={n_min}':>10} {f'N={n_max}':>10} {'차이(N최대-N최소)':>18}"
    print(header)
    for strat in REPORT_STRATS:
        v_min = all_results[n_min]["results_by_bps"][baseline_bps][strat]["median"]
        v_max = all_results[n_max]["results_by_bps"][baseline_bps][strat]["median"]
        diff = None if (v_min is None or v_max is None) else v_max - v_min
        print(f"  {bsf.STRATEGY_LABELS[strat]:<40} {fmt(v_min):>10} {fmt(v_max):>10} {fmt(diff):>18}")
    print()

    # ──────────────────────────────────────────
    # [출력6] N=100/베이스라인 슬리피지 교차검증 — backtest_survivorship_free.py 자체 실행 결과와 일치 확인
    # ──────────────────────────────────────────
    print("=" * 130)
    print("[출력6] 교차검증 — N=100, 슬리피지 0bp 결과가 backtest_survivorship_free.py 유니버스B 결과와 일치하는가")
    print("=" * 130)
    if 100 in all_results and 0.0 in slippage_list:
        r100 = all_results[100]["results_by_bps"][0.0]
        all_match = True
        for strat, exp in EXPECTED_N100_BASELINE.items():
            act = r100[strat]
            for key in ("median", "p10", "port_mdd_pct"):
                a, e = act[key], exp[key]
                match = (a is not None) and abs(a - e) < 0.01
                all_match = all_match and match
                mark = "OK" if match else "MISMATCH"
                print(f"  {bsf.STRATEGY_LABELS[strat]:<40} {key:<14} 실측={fmt(a):>10} 기대={fmt(e):>10}  [{mark}]")
        print(f"  종합 판정: {'전부 일치' if all_match else '불일치 발견 — 원인 규명 필요'}")
    else:
        print("  N=100 또는 슬리피지 0bp가 --n-list/--slippage-bps에 없어 교차검증 생략")
    print()

    elapsed = time.time() - t0
    print(f"[INFO] 전체 완료. 총 소요시간 {elapsed:.0f}초", file=sys.stderr)
    print("=" * 130)


if __name__ == "__main__":
    main()
