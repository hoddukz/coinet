# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_final_verdict.py

r"""
주식 전략 연구 최종 백테스트(Research Stop Rule 적용) — 로컬 CSV 전용, 네트워크
호출 0건, 읽기 전용.

배경: 외부 AI 리뷰가 "연구 프로세스가 안정되지 않았다(결론 4회 번복)"고 지적해
Research Stop Rule을 적용한다. 이 스크립트의 결과로 GO/HOLD/STOP을 결정하고
추가 백테스트는 하지 않는다(판단 자체는 이 스크립트가 하지 않음 — 사실만 출력).

직전 결과(생존편향 제거, 최악창MDD, 0bp, N=30/40/50)가 남긴 결정적 의문:
"추세추종(MA200)의 낮은 MDD가 위험관리 능력인가, 단지 자본의 30%만 투자해서
(노출도 30~34%)인가?" — 이 스크립트는 이 의문에 Test A로 답하고, 추가로
Test B(정수 주식 실행가능성), Test C(비용 민감도)를 수행한다.

─────────────────────────────────────────────────────────────
[재사용] backtest_survivorship_free.py(bsf) / backtest_n_final.py(bnf)에서
그대로 import (한 줄도 수정 안 함)
─────────────────────────────────────────────────────────────
  bsf:
    - load_universe_csv/load_symbol_csv/build_pool/prepare_symbol_arrays/
      build_reference_calendar/build_rebalance_dates          : 로컬 CSV 로드 + 지표
    - build_membership_segments                                : 유니버스B(Point-in-Time)
      멤버십 구간 구축(N별) + membership_by_date 랭킹 스냅샷
    - slice_arrays/build_symbol_chained_curve/build_portfolio_curves_for_universe/
      evaluate_portfolio_curves/finalize_segment_equity/patched_fees
                                                                : 전략 시뮬레이터(소수점
      주식 가정, BH/PULLBACK/TREND) + 상폐 처리 + 포트폴리오 합산 + 슬리피지
    - eligible_at/_entry_ok/_exit_ok/_pullback_entry_signal/_pullback_exit_reason
                                                                : 유동성 게이팅 + 신호
      판정 — [신규구현 2] Test B 시뮬레이터가 그대로 호출
    - STRATEGY_LABELS/FEES/fmt/bls/bto/blc
  bnf(backtest_n_final.py):
    - build_total_and_invested_curves/compute_exposure_stats    : 전략별 평균
      노출도(exposure) 실측 — Test A의 x(노출 매칭 비율)를 여기서 그대로 가져옴
    - worst_window_mdd                                          : 최악의 창(3년
      보유, 20거래일 이동) MDD — Test A/B 평가에 공통 사용
    - build_invested_flags_chained/track_invested_on_slice/_track_bh/_track_trend
                                                                : "이 전략이 이 날
      투자중이길 원하는가"를 나타내는 불리언 플래그 — Test B(정수 주식) 시뮬레이터가
      "언제 사고 언제 파는가"의 신호원(source)으로 그대로 재사용(직접 매매를
      실행하진 않음 — 신호만 빌려쓰고 정수 주식/공유 현금 체결은 아래
      [신규구현 2]가 새로 함)
    - analyze_affordability                                     : 스냅샷 기준(연 1회
      리밸런싱 시점) "1주도 못 사는 종목" 비율 — Test B의 시뮬레이션 기반 실측치와
      교차검증용 참고 지표로 병기

  이 두 모듈 import는 네트워크를 타지 않는다(패키지 로드일 뿐, 순수함수만 호출).

─────────────────────────────────────────────────────────────
[신규구현 1] Test A — 노출도 매칭 벤치마크(A1/A2)
─────────────────────────────────────────────────────────────
  build_exposure_matched_curve(bh_equity, x): B&H 자본곡선의 일별 수익률에 x(0~1)를
  곱하고 나머지 (1-x)는 0% 수익(현금)으로 고정한 새 자본곡선을 합성한다.
  blended_return[i] = x * bh_return[i] + (1-x) * 0 = x * bh_return[i].
  x=1.0이면 수학적으로 원본 B&H와 완전히 같아야 한다([검증1]에서 실측 대조).
  x는 bnf.compute_exposure_stats()가 실측한 "해당 N에서 그 전략의 평균 노출도"를
  그대로 쓴다 — 노출도는 신호(가격/지표)로만 결정되므로 슬리피지와 무관, 슬리피지
  0bp 시점에 1회만 측정해 비용 격자 전체에서 재사용한다(bnf 모듈 docstring의
  "노출당수익" 절과 동일 근거).

  판정 로직(diff = 전략 CAGR중앙값 - 벤치마크 CAGR중앙값, 임계값 --edge-threshold
  기본 1.0%p): diff > 임계값이면 "예(엣지 존재)", diff < -임계값이면
  "아니오(벤치마크보다 열등)", 그 사이면 "불분명(노출효과, 전략 엣지 불분명)".

─────────────────────────────────────────────────────────────
[신규구현 2] Test B — 정수 주식(1주 단위) 실행 시뮬레이터
─────────────────────────────────────────────────────────────
  기존 bsf 시뮬레이터(run_bnh_v/run_trend_v)는 "종목마다 독립적으로 100만원을
  배정해 소수점 주식으로 항상 정확히 그 금액만큼 산다"고 가정한다(포트폴리오
  합산은 사후에 단순 합). 이는 실전 정수 주식 매매(공유 계좌 하나, 목표금액을
  주가로 나눈 몫만큼만 매수, 나머지는 현금)와 다르다. 이 절은 그 실전 체결을
  재현하는 신규 시뮬레이터다.

  설계(작업 지시서 의사코드의 일반화 — 아래 [설계 결정] 참조):
    1) 신호원: bnf.build_invested_flags_chained(strat, ...)가 만드는 "이 종목을
       이 날 보유하고 싶은가"(멤버십 구간 내에서만 True 가능 — 랭킹 이탈/상폐 시
       자동으로 False) 불리언 플래그를 그대로 신호로 쓴다. 플래그가 False->True로
       바뀌는 날이 "매수 신호일", True->False로 바뀌는 날이 "매도(강제청산 포함)
       신호일"이다.
    2) 하나의 공유 현금 계좌(initial_cash)와 종목별 보유주식수(정수)만 상태로
       추적한다(개별 100만원 슬롯이 없음 — 이것이 기존 시뮬레이터와의 핵심 차이).
    3) 그날 청산 신호가 난 종목을 먼저 전량 매도(수수료+세금 차감, 현금 회수) ->
       그 다음 portfolio_value = 현금 + 잔여 보유분 시가평가 계산 ->
       target_value = portfolio_value / N(목표 유니버스 크기) -> 그날 매수 신호가
       난 종목마다 qty = floor(target_value / (가격*(1+매수수수료))), qty==0이면
       매수 스킵(그 시도는 "1주도 못 삼"으로 집계) -> 매수 대금만큼 현금 차감.
    4) 그날 최종 자본 = 현금 + 잔여 보유분 시가평가.
  [설계 결정] 작업 지시서 의사코드는 "매 리밸런싱 시점"이라고만 돼 있어 문자
  그대로면 연 1회 시점에만 실행하는 것으로도 읽히지만, 그러면 TREND(추세추종)는
  "연 1회만 종목을 갈아타는 B&H"가 되어 원래 전략(매일 MA200 돌파/이탈을 감시)과
  달라진다. 이 스크립트는 "리밸런싱 시점"을 "그 전략의 매매 신호가 발생하는 시점"
  으로 일반화해 실행한다(전략 고유의 매매 타이밍은 보존하고, 체결 방식만 정수
  주식+공유 현금으로 바꾼 것) — 새 가정이 아니라 의사코드의 자명한 일반화이며,
  이 사실을 결과 보고에 명시한다.
  [범위] 지시서가 명시한 두 전략(추세추종/B&H)만 구현한다(눌림목은 Test B 범위
  밖 — 지시서 "N=20/30/40/50, 전략=추세추종/B&H" 그대로).

  집계 지표: 실제 보유 종목수(일별 평균, 목표 N 대비 비율) / 평균 현금비율(=
  현금/총자본의 일별 평균) / 실제 투자 노출도(=100%-평균현금비율) / 고가주 제외율
  (매수 시도 중 qty==0으로 스킵된 비율, "unaffordable/총매수시도"). CAGR/MDD는
  bnf.worst_window_mdd + bto.rolling_window_cagrs로 소수점 가정판과 동일하게
  평가해 직접 비교한다.

  [실행가능 판정 기준 — 신규 정의, --exec-min-holdings-ratio(기본0.8)/
  --exec-max-cash-ratio(기본20.0%)] "실제 보유 종목수 평균이 목표 N의 80% 이상"
  그리고 "평균 현금비율이 20% 이하"를 모두 만족하면 PASS. 이 두 임계값은 이
  스크립트가 새로 정의한 것(지시서에 수치가 없어 편의상 도입) — 최종 판정
  요약에 그 사실과 임계값을 명시한다(엄밀한 기준이 아니라 참고용 이분류).

CLI:
  python scripts/backtest_final_verdict.py
      [--data-dir ...] [--start 2015-01-01]
      [--test-a-n-list 30,40,50] [--test-b-n-list 20,30,40,50]
      [--liquidity-floor-krw 500000000] [--dca-monthly 100000]
      [--holding-years 3] [--slippage-bps 0,10,20,30]
      [--account-krw-list 10000000,30000000,100000000]
      [--edge-threshold 1.0] [--exec-min-holdings-ratio 0.8] [--exec-max-cash-ratio 20.0]

읽기 전용: 로컬 CSV 파일 쓰기 없음. 표준출력(결과)/표준에러(진행상황)만 사용.
네트워크 호출 없음(bsf/bnf도 이 스크립트도 로컬 파일만 읽음).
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
import backtest_n_final as bnf  # noqa: E402  (재사용: 노출도/최악창MDD/고가주, 순수함수만 호출)

fmt = bsf.fmt
bls = bsf.bls
bto = bsf.bto
blc = bsf.blc


# ══════════════════════════════════════════════════════════════
# 공통 평가 헬퍼 (소수점판/Test A 벤치마크/Test B 정수판이 전부 동일 방식으로
# 평가되도록 통일 — bls.summarize_equity + bto.rolling_window_cagrs +
# bnf.worst_window_mdd를 조합해 하나의 결과 dict를 만든다)
# ══════════════════════════════════════════════════════════════


def evaluate_generic_curve(dts, eq, holding_years: int, step: int) -> Dict:
    dts = pd.DatetimeIndex(dts)
    eq = np.asarray(eq, dtype=float)
    sm = bls.summarize_equity(dts, eq)
    windows = bto.rolling_window_cagrs(dts, eq, holding_years, step)
    cagrs = [c for _, _, c in windows]
    dist = bto.summarize_cagr_distribution(cagrs)
    dist["port_mdd_pct"] = sm["mdd_pct"]
    dist["port_cagr_pct"] = sm["cagr_pct"]
    dist["n_windows"] = len(cagrs)
    wmdd, n_w = bnf.worst_window_mdd(dts, eq, holding_years, step)
    dist["worst_window_mdd"] = wmdd
    dist["worst_window_n"] = n_w
    return dist


# ══════════════════════════════════════════════════════════════
# [신규구현 1] Test A — 노출도 매칭 벤치마크
# ══════════════════════════════════════════════════════════════


def build_exposure_matched_curve(bh_equity: np.ndarray, exposure_frac: float) -> np.ndarray:
    """x% B&H + (100-x)% 현금(0% 수익). B&H 일별 수익률에 x를 곱해 복리로
    재구성한다. x=1.0이면 수학적으로 원본과 동일([검증1]에서 실측 대조)."""
    eq = np.asarray(bh_equity, dtype=float)
    n = len(eq)
    out = np.empty(n)
    if n == 0:
        return out
    out[0] = eq[0]
    if n > 1:
        rets = eq[1:] / eq[:-1] - 1.0
        scaled = rets * exposure_frac
        out[1:] = out[0] * np.cumprod(1.0 + scaled)
    return out


def classify_edge(diff: Optional[float], threshold: float) -> str:
    if diff is None:
        return "N/A"
    if diff > threshold:
        return "예(엣지 존재)"
    if diff < -threshold:
        return "아니오(벤치마크보다 열등)"
    return "불분명(노출효과)"


# ══════════════════════════════════════════════════════════════
# [신규구현 2] Test B — 정수 주식(1주 단위) 실행 시뮬레이터
# ══════════════════════════════════════════════════════════════


def chain_dates_close(d: Dict, segs: List[Dict]) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    dates_list, close_list = [], []
    for seg in segs:
        s = bsf.slice_arrays(d, seg["start_idx"], seg["end_idx"])
        dates_list.append(s["dates"])
        close_list.append(s["close"])
    if not dates_list:
        return None, None
    return np.concatenate(dates_list), np.concatenate(close_list)


def build_flags_price_frames(
    strat: str, symbol_arrays: Dict[str, Dict], segments_by_symbol: Dict[str, List[Dict]],
    floor_krw: float, master_calendar: pd.DatetimeIndex
) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame], List[str]]:
    """전략별 "그 날 투자중이길 원하는가" 플래그(신호원)와 종가를 종목별로
    만들어 master_calendar에 정렬한다(멤버십 구간 밖은 flags=False, price=ffill).
    신호 계산 자체는 bnf.track_invested_on_slice(=bsf._track_bh/_track_trend 대응)를
    그대로 호출 — 이 함수가 새로 하는 일은 "여러 종목을 하나의 날짜축에 정렬"뿐."""
    flags_cols: Dict[str, pd.Series] = {}
    price_cols: Dict[str, pd.Series] = {}
    for sym, segs in segments_by_symbol.items():
        if not segs:
            continue
        d = symbol_arrays[sym]
        chain_dates, chain_close = chain_dates_close(d, segs)
        if chain_dates is None:
            continue
        chain_flags = bnf.build_invested_flags_chained(strat, d, segs, floor_krw)
        idx = pd.DatetimeIndex(chain_dates)
        flags_cols[sym] = pd.Series(chain_flags, index=idx)
        price_cols[sym] = pd.Series(chain_close, index=idx)
    if not flags_cols:
        return None, None, []
    symbols = list(flags_cols.keys())
    flags_df = pd.DataFrame(flags_cols).reindex(master_calendar).fillna(False).infer_objects(copy=False).astype(bool)
    price_df = pd.DataFrame(price_cols).reindex(master_calendar).ffill().fillna(0.0)
    return flags_df, price_df, symbols


def simulate_integer_shares(
    dates: pd.DatetimeIndex, symbols: List[str], flags_df: pd.DataFrame, price_df: pd.DataFrame,
    initial_cash: float, n_target: int, buy_fee: float, sell_fee_tax: float,
) -> Dict:
    """공유 현금 계좌 + 정수 보유주식수로 신호를 체결한다(모듈 docstring
    [신규구현 2] 절 참조). flags_df/price_df는 build_flags_price_frames()가
    만든, 이미 동일한 날짜축(dates)에 정렬된 (T x S) 프레임."""
    flags_arr = flags_df[symbols].to_numpy(dtype=bool)
    price_arr = price_df[symbols].to_numpy(dtype=float)
    T, S = flags_arr.shape

    shares = np.zeros(S, dtype=np.int64)
    cash = float(initial_cash)
    equity = np.empty(T)
    holdings_count = np.empty(T, dtype=np.int64)
    cash_ratio = np.empty(T)
    total_attempts = 0
    unaffordable = 0
    prev_flags = np.zeros(S, dtype=bool)

    for t in range(T):
        cur_flags = flags_arr[t]
        price_row = price_arr[t]
        valid_price = np.where(np.isnan(price_row), 0.0, price_row)

        # 1) 청산: 어제까지 보유(shares>0) + 오늘 플래그 False(랭킹이탈/상폐/추세이탈 포함)
        held_mask = shares > 0
        exit_mask = held_mask & (~cur_flags)
        if np.any(exit_mask):
            for i in np.nonzero(exit_mask)[0]:
                p = valid_price[i]
                if p > 0:
                    cash += shares[i] * p * (1.0 - sell_fee_tax)
                shares[i] = 0

        # 2) 청산 반영 후 포트폴리오 가치 -> 종목당 목표 배분액
        port_val = cash + float(np.sum(shares * valid_price))
        target_value = port_val / n_target if n_target > 0 else 0.0

        # 3) 매수: 어제 False -> 오늘 True(신규 신호), 아직 미보유인 종목만
        # 같은 날 매수신호가 N개보다 많이 몰리면(=[설계 결정]에서 "리밸런싱 시점"을
        # "신호 발생 시점"으로 일반화한 데 따른 자연스러운 결과) target_value 합계가
        # 그날 실제 현금을 초과할 수 있다 — 각 매수 시도마다 "그 시점 실제 잔여
        # 현금"으로도 다시 한 번 상한을 걸어 현금이 음수가 되는 것을 막는다(실전
        # 계좌가 마이너스가 될 수 없는 것과 동일한 제약, 새 가정이 아니라 버그
        # 수정 — 최초 구현은 이 상한이 없어 현금이 음수로 내려가는 결함이 있었음).
        entry_mask = cur_flags & (~prev_flags) & (shares == 0)
        if np.any(entry_mask):
            idxs = np.nonzero(entry_mask)[0]
            total_attempts += len(idxs)
            for i in idxs:
                p = valid_price[i]
                if p <= 0:
                    continue
                unit_cost = p * (1.0 + buy_fee)
                qty = int(target_value // unit_cost)
                qty = min(qty, int(cash // unit_cost))
                if qty <= 0:
                    unaffordable += 1
                    continue
                cash -= qty * unit_cost
                shares[i] = qty

        mtm = float(np.sum(shares * valid_price))
        equity[t] = cash + mtm
        holdings_count[t] = int(np.sum(shares > 0))
        cash_ratio[t] = (cash / equity[t]) if equity[t] > 0 else 1.0
        prev_flags = cur_flags

    return {
        "dates": dates, "equity": equity, "holdings_count": holdings_count, "cash_ratio": cash_ratio,
        "total_attempts": total_attempts, "unaffordable": unaffordable,
    }


def classify_executable(avg_holdings: float, n_target: int, avg_cash_ratio_pct: float,
                         min_holdings_ratio: float, max_cash_ratio_pct: float) -> Tuple[str, float]:
    ratio = avg_holdings / n_target if n_target else 0.0
    ok = (ratio >= min_holdings_ratio) and (avg_cash_ratio_pct <= max_cash_ratio_pct)
    return ("PASS" if ok else "FAIL"), ratio


# ══════════════════════════════════════════════════════════════
# 메인
# ══════════════════════════════════════════════════════════════


def main():
    parser = argparse.ArgumentParser(description="주식 전략 연구 최종 백테스트 — Test A(노출매칭 벤치마크)/B(정수주식)/C(비용)")
    parser.add_argument("--data-dir", default=bsf.DEFAULT_DATA_DIR)
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--test-a-n-list", default="30,40,50")
    parser.add_argument("--test-b-n-list", default="20,30,40,50")
    parser.add_argument("--liquidity-floor-krw", type=float, default=bsf.LIQUIDITY_FLOOR_KRW_DEFAULT)
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--holding-years", type=int, default=3)
    parser.add_argument("--slippage-bps", default="0,10,20,30")
    parser.add_argument("--account-krw-list", default="10000000,30000000,100000000")
    parser.add_argument("--edge-threshold", type=float, default=1.0, help="Test A 판정 임계값(%%p)")
    parser.add_argument("--exec-min-holdings-ratio", type=float, default=0.8)
    parser.add_argument("--exec-max-cash-ratio", type=float, default=20.0)
    args = parser.parse_args()

    test_a_n_list = sorted(set(int(x) for x in args.test_a_n_list.split(",") if x.strip() != ""))
    test_b_n_list = sorted(set(int(x) for x in args.test_b_n_list.split(",") if x.strip() != ""))
    slippage_list = [float(x) for x in args.slippage_bps.split(",") if x.strip() != ""]
    account_list = [float(x) for x in args.account_krw_list.split(",") if x.strip() != ""]
    baseline_bps = slippage_list[0]
    step = bto.STEP_TRADING_DAYS
    all_n_list = sorted(set(test_a_n_list) | set(test_b_n_list))

    t0 = time.time()
    print(f"[INFO] 시작: data_dir={args.data_dir}, start={args.start}, "
          f"Test-A N={test_a_n_list}, Test-B N={test_b_n_list}, slippage_bps={slippage_list}, "
          f"accounts={account_list}", file=sys.stderr)
    print("[INFO] 네트워크 호출 없음 — 로컬 CSV만 읽음 (bsf/bnf 재사용, 소스 수정 없음)", file=sys.stderr)

    # ---- 유니버스/후보풀/가격데이터/캘린더 — 전부 N과 무관, 1회만 로드 ----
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
    master_calendar = calendar[calendar >= start_ts]
    print(f"[INFO] 리밸런싱 시점 {len(rebalance_dates)}개, master_calendar {len(master_calendar)}거래일", file=sys.stderr)

    print("=" * 140)
    print("주식 전략 연구 최종 백테스트 (Research Stop Rule) — Test A(노출매칭)/B(정수주식)/C(비용), 로컬 CSV, 네트워크 0건")
    print("=" * 140)
    print(f"기간: {args.start} ~ 각 종목 로컬데이터 마지막일  |  후보풀: {len(pool)}종목  |  로드성공 {len(symbol_arrays)}종목")
    print(f"Test A N목록: {test_a_n_list}  |  Test B N목록: {test_b_n_list}  |  슬리피지 격자: {slippage_list}bp  "
          f"|  Test B 계좌목록: {[f'{a:,.0f}' for a in account_list]}원")
    print()

    # ---- N별 멤버십 구간 캐시(Test A/B 공유) ----
    segs_cache: Dict[int, Tuple[Dict[str, List[Dict]], Dict[pd.Timestamp, List[str]]]] = {}
    for n_val in all_n_list:
        print(f"[INFO] N={n_val} 멤버십 구간 구축...", file=sys.stderr)
        segs, membership = bsf.build_membership_segments(symbol_arrays, rebalance_dates, n_val)
        segs_cache[n_val] = (segs, membership)
        n_members_ever = sum(1 for s in segs.values() if s)
        print(f"[INFO] N={n_val}: {n_members_ever}종목이 한 번 이상 멤버", file=sys.stderr)

    # ══════════════════════════════════════════════════════════
    # Test A — 노출도 매칭 벤치마크
    # ══════════════════════════════════════════════════════════
    print("=" * 140)
    print("[Test A] 노출도 매칭 벤치마크 — 추세추종 vs A1(x%B&H+현금), 눌림목 vs A2(y%B&H+현금)")
    print("=" * 140)

    test_a_results: Dict[int, Dict[float, Dict[str, Dict]]] = {}
    test_a_exposure: Dict[int, Dict[str, float]] = {}
    verify_bh_curve: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}

    for n_val in test_a_n_list:
        segs, _ = segs_cache[n_val]
        print(f"[INFO] N={n_val} 노출도 실측(슬리피지 무관, 1회)...", file=sys.stderr)
        total_curves, invested_curves = bnf.build_total_and_invested_curves(
            symbol_arrays, segs, args.dca_monthly, args.liquidity_floor_krw
        )
        exposure_stats = bnf.compute_exposure_stats(total_curves, invested_curves)
        x_trend = exposure_stats["TREND"]["avg_exposure_pct"]
        x_pullback = exposure_stats["PULLBACK"]["avg_exposure_pct"]
        test_a_exposure[n_val] = {"TREND": x_trend, "PULLBACK": x_pullback}
        print(f"[INFO] N={n_val} 노출도: 추세추종={fmt(x_trend)}%, 눌림목={fmt(x_pullback)}%", file=sys.stderr)

        by_bps: Dict[float, Dict[str, Dict]] = {}
        for bps in slippage_list:
            with bsf.patched_fees(bps):
                portfolio = bsf.build_portfolio_curves_for_universe(
                    symbol_arrays, segs, args.dca_monthly, args.liquidity_floor_krw
                )
            bh_dts, bh_eq = portfolio["BH"]
            a1_eq = build_exposure_matched_curve(bh_eq, x_trend / 100.0)
            a2_eq = build_exposure_matched_curve(bh_eq, x_pullback / 100.0)
            if bps == baseline_bps:
                verify_bh_curve[n_val] = (bh_dts, bh_eq)

            by_bps[bps] = {
                "TREND": evaluate_generic_curve(*portfolio["TREND"], args.holding_years, step),
                "PULLBACK": evaluate_generic_curve(*portfolio["PULLBACK"], args.holding_years, step),
                "A1": evaluate_generic_curve(bh_dts, a1_eq, args.holding_years, step),
                "A2": evaluate_generic_curve(bh_dts, a2_eq, args.holding_years, step),
                "BH": evaluate_generic_curve(bh_dts, bh_eq, args.holding_years, step),
            }
            print(f"[INFO] N={n_val} Test A 슬리피지 {bps}bp 완료. (경과 {time.time()-t0:.0f}초)", file=sys.stderr)
        test_a_results[n_val] = by_bps

    # [출력A-1] N별 상세 결과표 (베이스라인 bps)
    for n_val in test_a_n_list:
        d = test_a_results[n_val][baseline_bps]
        exp = test_a_exposure[n_val]
        print(f"  --- N={n_val}, 슬리피지 {baseline_bps}bp, {args.holding_years}년 보유 시작시점 무작위화 ---")
        print(f"  실측 평균노출도: 추세추종={fmt(exp['TREND'])}%(A1 x값)  눌림목={fmt(exp['PULLBACK'])}%(A2 x값)")
        header = (f"    {'대상':<28} {'CAGR중앙%':>10} {'하위10%':>9} {'손실확률%':>9} "
                  f"{'포트MDD%':>9} {'최악창MDD%':>10} {'윈도우수':>7}")
        print(header)
        rows = [("추세추종(MA200)", "TREND"), (f"A1({fmt(exp['TREND'])}%B&H+현금)", "A1"),
                ("눌림목(현행)", "PULLBACK"), (f"A2({fmt(exp['PULLBACK'])}%B&H+현금)", "A2"),
                ("B&H(100%, 참고)", "BH")]
        for label, key in rows:
            r = d[key]
            print(f"    {label:<28} {fmt(r['median']):>10} {fmt(r['p10']):>9} {fmt(r['loss_prob']):>9} "
                  f"{fmt(r['port_mdd_pct']):>9} {fmt(r['worst_window_mdd']):>10} {r['n_windows']:>7}")
        diff_trend = (d["TREND"]["median"] - d["A1"]["median"]) if d["TREND"]["median"] is not None and d["A1"]["median"] is not None else None
        diff_pb = (d["PULLBACK"]["median"] - d["A2"]["median"]) if d["PULLBACK"]["median"] is not None and d["A2"]["median"] is not None else None
        print(f"    -> 추세추종-A1 CAGR중앙값 차이: {fmt(diff_trend)}%p  판정: {classify_edge(diff_trend, args.edge_threshold)}")
        print(f"    -> 눌림목-A2   CAGR중앙값 차이: {fmt(diff_pb)}%p  판정: {classify_edge(diff_pb, args.edge_threshold)}")
        print()

    # [검증A-1] x=100%일 때 A1==B&H 정합성
    print("-" * 140)
    print("[검증1] build_exposure_matched_curve(x=100%)이 원본 B&H와 일치하는가 (구현 정합성)")
    print("-" * 140)
    for n_val in test_a_n_list:
        bh_dts, bh_eq = verify_bh_curve[n_val]
        full_eq = build_exposure_matched_curve(bh_eq, 1.0)
        match = bool(np.allclose(full_eq, bh_eq, rtol=1e-9, atol=1e-6))
        print(f"  N={n_val}: {'PASS' if match else 'FAIL(불일치)'} (max abs diff={float(np.max(np.abs(full_eq - bh_eq))):.6f})")
    print()

    # [출력A-2] Test C(비용) — Test A 판정이 슬리피지에 얼마나 강건한가
    print("=" * 140)
    print(f"[Test C] Test A 판정 — 슬리피지별 강건성 (임계값 {args.edge_threshold}%p)")
    print("=" * 140)
    header = f"  {'N':>5} {'비교':<20}" + "".join(f"{f'{bps}bp':>10}" for bps in slippage_list)
    print(header)
    for n_val in test_a_n_list:
        row_trend = f"  {n_val:>5} {'추세추종 vs A1':<20}"
        row_pb = f"  {n_val:>5} {'눌림목 vs A2':<20}"
        for bps in slippage_list:
            d = test_a_results[n_val][bps]
            dt = (d["TREND"]["median"] - d["A1"]["median"]) if d["TREND"]["median"] is not None and d["A1"]["median"] is not None else None
            dp = (d["PULLBACK"]["median"] - d["A2"]["median"]) if d["PULLBACK"]["median"] is not None and d["A2"]["median"] is not None else None
            row_trend += f"{classify_edge(dt, args.edge_threshold):>10}"
            row_pb += f"{classify_edge(dp, args.edge_threshold):>10}"
        print(row_trend)
        print(row_pb)
    print()

    # ══════════════════════════════════════════════════════════
    # Test B — 정수 주식 실행가능성
    # ══════════════════════════════════════════════════════════
    print("=" * 140)
    print("[Test B] 정수 주식(1주 단위) 실행 가능성 — 추세추종/B&H, N x 계좌규모 매트릭스")
    print("=" * 140)

    strat_list_b = ["BH", "TREND"]
    test_b_results: Dict[int, Dict[str, Dict[float, Dict[float, Dict]]]] = {}
    test_b_fractional: Dict[int, Dict[str, Dict]] = {}
    test_b_afford: Dict[int, Dict[float, List[Dict]]] = {}

    for n_val in test_b_n_list:
        segs, membership = segs_cache[n_val]
        test_b_results[n_val] = {}
        test_b_fractional[n_val] = {}
        test_b_afford[n_val] = {}

        # 소수점 가정 기준선(베이스라인 bps) — 정수판과 직접 비교용
        with bsf.patched_fees(baseline_bps):
            portfolio_frac = bsf.build_portfolio_curves_for_universe(
                symbol_arrays, segs, args.dca_monthly, args.liquidity_floor_krw
            )
        for strat in strat_list_b:
            test_b_fractional[n_val][strat] = evaluate_generic_curve(*portfolio_frac[strat], args.holding_years, step)

        # 고가주 실행가능성 스냅샷(계좌별) — bnf.analyze_affordability 재사용
        for acc in account_list:
            test_b_afford[n_val][acc] = bnf.analyze_affordability(symbol_arrays, membership, acc, n_val)

        for strat in strat_list_b:
            print(f"[INFO] N={n_val} strat={strat} 신호 플래그/가격 프레임 구축...", file=sys.stderr)
            flags_df, price_df, symbols = build_flags_price_frames(
                strat, symbol_arrays, segs, args.liquidity_floor_krw, master_calendar
            )
            test_b_results[n_val][strat] = {}
            if flags_df is None:
                continue
            for bps in slippage_list:
                with bsf.patched_fees(bps):
                    buy_fee = bsf.FEES["buy"]
                    sell_fee_tax = bsf.FEES["sell"] + bsf.FEES["tax"]
                test_b_results[n_val][strat][bps] = {}
                for acc in account_list:
                    sim = simulate_integer_shares(
                        master_calendar, symbols, flags_df, price_df, acc, n_val, buy_fee, sell_fee_tax
                    )
                    perf = evaluate_generic_curve(sim["dates"], sim["equity"], args.holding_years, step)
                    avg_holdings = float(np.mean(sim["holdings_count"]))
                    avg_cash_ratio_pct = float(np.mean(sim["cash_ratio"])) * 100
                    unaffordable_pct = (sim["unaffordable"] / sim["total_attempts"] * 100) if sim["total_attempts"] else None
                    mark, ratio = classify_executable(
                        avg_holdings, n_val, avg_cash_ratio_pct, args.exec_min_holdings_ratio, args.exec_max_cash_ratio
                    )
                    test_b_results[n_val][strat][bps][acc] = {
                        "perf": perf, "avg_holdings": avg_holdings, "holdings_ratio": ratio,
                        "avg_cash_ratio_pct": avg_cash_ratio_pct, "avg_exposure_pct": 100 - avg_cash_ratio_pct,
                        "unaffordable_pct": unaffordable_pct, "total_attempts": sim["total_attempts"],
                        "executable": mark,
                    }
            print(f"[INFO] N={n_val} strat={strat} Test B 완료. (경과 {time.time()-t0:.0f}초)", file=sys.stderr)

    # [출력B-1] 상세표 (베이스라인 bps)
    print(f"  [상세표 — 슬리피지 {baseline_bps}bp 기준, 실행가능 판정 = 보유종목수>=목표N의 "
          f"{args.exec_min_holdings_ratio*100:.0f}% AND 평균현금비율<={args.exec_max_cash_ratio:.0f}%]")
    header = (f"  {'N':>5} {'전략':<12} {'계좌(원)':>14} {'평균보유종목수':>12} {'목표N대비%':>9} "
              f"{'평균현금비율%':>11} {'실투자노출도%':>11} {'1주도못삼%':>10} {'CAGR중앙(정수)%':>13} "
              f"{'CAGR중앙(소수점)%':>15} {'MDD(정수)%':>10} {'실행가능':>8}")
    print(header)
    for n_val in test_b_n_list:
        for strat in strat_list_b:
            frac = test_b_fractional[n_val][strat]
            for acc in account_list:
                r = test_b_results[n_val].get(strat, {}).get(baseline_bps, {}).get(acc)
                if r is None:
                    continue
                print(f"  {n_val:>5} {bsf.STRATEGY_LABELS[strat].split('(')[0]:<12} {acc:>14,.0f} "
                      f"{r['avg_holdings']:>12.1f} {r['holdings_ratio']*100:>9.1f} "
                      f"{fmt(r['avg_cash_ratio_pct']):>11} {fmt(r['avg_exposure_pct']):>11} "
                      f"{fmt(r['unaffordable_pct']):>10} {fmt(r['perf']['median']):>13} "
                      f"{fmt(frac['median']):>15} {fmt(r['perf']['port_mdd_pct']):>10} {r['executable']:>8}")
    print()

    # [출력B-2] 고가주 실행가능성 스냅샷(참고, bnf.analyze_affordability)
    print("  [참고: 리밸런싱 시점 스냅샷 기준 '1주도 못 사는 종목' 비율(bnf.analyze_affordability, 계좌별 연평균)]")
    for n_val in test_b_n_list:
        for acc in account_list:
            rows = test_b_afford[n_val][acc]
            avg_pct = float(np.mean([r["pct_unaffordable"] for r in rows])) if rows else None
            print(f"    N={n_val:>3} 계좌={acc:>14,.0f}원 -> 연평균 {fmt(avg_pct)}%")
    print()

    # [출력B-3] Test C(비용) — Test B 실행가능 판정 매트릭스
    print("=" * 140)
    print(f"[Test C] Test B 실행가능 판정 — 슬리피지별 매트릭스(N x 전략 x 계좌, {slippage_list}bp)")
    print("=" * 140)
    header2 = f"  {'N':>5} {'전략':<12} {'계좌(원)':>14}" + "".join(f"{f'{bps}bp':>8}" for bps in slippage_list)
    print(header2)
    for n_val in test_b_n_list:
        for strat in strat_list_b:
            for acc in account_list:
                row = f"  {n_val:>5} {bsf.STRATEGY_LABELS[strat].split('(')[0]:<12} {acc:>14,.0f}"
                for bps in slippage_list:
                    r = test_b_results[n_val].get(strat, {}).get(bps, {}).get(acc)
                    row += f"{(r['executable'] if r else 'N/A'):>8}"
                print(row)
    print()

    # [검증B-1] N=20 정수판이 소수점 가정판보다 나쁜지(상식체크)
    print("-" * 140)
    print("[검증2] 정수 주식 CAGR중앙값이 소수점 가정보다 낮거나 비슷한지 (상식체크, 최소N/베이스라인bps 기준)")
    print("-" * 140)
    check_n = min(test_b_n_list) if test_b_n_list else None
    if check_n is not None:
        for strat in strat_list_b:
            frac_med = test_b_fractional[check_n][strat]["median"]
            for acc in account_list:
                r = test_b_results[check_n].get(strat, {}).get(baseline_bps, {}).get(acc)
                if r is None:
                    continue
                int_med = r["perf"]["median"]
                worse_or_similar = (int_med is not None and frac_med is not None and int_med <= frac_med + 0.5)
                verdict = "정상(소수점 대비 낮거나 비슷)" if worse_or_similar else "확인 필요(정수판이 소수점판보다 유의하게 높음)"
                print(f"  N={check_n} {strat} 계좌={acc:,.0f}원: 정수={fmt(int_med)}% 소수점={fmt(frac_med)}% -> {verdict}")
    print()

    # ══════════════════════════════════════════════════════════
    # [최종 판정 요약] — 사실만 기술, GO/HOLD/STOP 판단은 하지 않음
    # ══════════════════════════════════════════════════════════
    print("=" * 140)
    print("[최종 판정 요약] (사실 기술만 — GO/HOLD/STOP 판단은 감독자 몫)")
    print("=" * 140)

    print("  1) 추세추종에 노출로 설명되지 않는 엣지가 있는가? (베이스라인 슬리피지 기준, N별)")
    for n_val in test_a_n_list:
        d = test_a_results[n_val][baseline_bps]
        exp = test_a_exposure[n_val]["TREND"]
        diff = (d["TREND"]["median"] - d["A1"]["median"]) if d["TREND"]["median"] is not None and d["A1"]["median"] is not None else None
        print(f"     N={n_val}: 추세추종 CAGR중앙={fmt(d['TREND']['median'])}%  A1(노출{fmt(exp)}%매칭) CAGR중앙={fmt(d['A1']['median'])}%  "
              f"차이={fmt(diff)}%p  -> {classify_edge(diff, args.edge_threshold)}")
    print()

    print(f"  2) 1천만원 정수 주식으로 실행 가능한가? (N별, 판정기준: 보유종목수>=목표N의"
          f" {args.exec_min_holdings_ratio*100:.0f}%, 평균현금비율<={args.exec_max_cash_ratio:.0f}%, 베이스라인 슬리피지 기준)")
    ten_m = account_list[0] if account_list else None
    for n_val in test_b_n_list:
        for strat in strat_list_b:
            r = test_b_results[n_val].get(strat, {}).get(baseline_bps, {}).get(ten_m)
            if r is None:
                continue
            print(f"     N={n_val} {bsf.STRATEGY_LABELS[strat].split('(')[0]}: "
                  f"보유종목수 {r['avg_holdings']:.1f}/{n_val}({r['holdings_ratio']*100:.0f}%), "
                  f"평균현금비율 {fmt(r['avg_cash_ratio_pct'])}% -> {r['executable']}")
    print()

    print("  3) 계좌 규모를 얼마로 키우면 실행 가능한가? (테스트한 계좌 목록 내에서만 사실 기술, 외삽 없음)")
    for n_val in test_b_n_list:
        for strat in strat_list_b:
            passing_accs = [acc for acc in account_list
                            if (test_b_results[n_val].get(strat, {}).get(baseline_bps, {}).get(acc) or {}).get("executable") == "PASS"]
            if passing_accs:
                print(f"     N={n_val} {bsf.STRATEGY_LABELS[strat].split('(')[0]}: "
                      f"테스트한 계좌 중 {[f'{a:,.0f}' for a in passing_accs]}원에서 PASS")
            else:
                print(f"     N={n_val} {bsf.STRATEGY_LABELS[strat].split('(')[0]}: "
                      f"테스트한 계좌({[f'{a:,.0f}' for a in account_list]}원) 전부 FAIL")
    print()

    print("  4) 비용(슬리피지) 영향: 위 [Test C] 매트릭스 참조 — 0bp 판정이 30bp까지 유지되는지 그대로 대조")
    print()

    elapsed = time.time() - t0
    print(f"[INFO] 전체 완료. 총 소요시간 {elapsed:.0f}초", file=sys.stderr)
    print("=" * 140)


if __name__ == "__main__":
    main()
