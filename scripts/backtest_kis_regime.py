# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_kis_regime.py

"""
KIS LONG 트랙 "국면별 파라미터 최적화" 백테스트 (전략재건 국면분리 가설 검증용)

배경: scripts/backtest_kis_long.py 로 KIS LONG 전략(BB/RSI/MA)을 11년 백테스트한
결과, 현행(BB2%/RSI40/MA100)이 전체 성적으로는 최선(232건, 승률53.5%, MDD5.6%)이나
국면별로는 크게 갈린다(상승장 승률55%/총수익+234% vs 하락장 승률39%/총수익-33%).
"국면별로 다른 전략을 쓰면 더 낫지 않은가"라는 가설을, 국면별 파라미터 스윕과
"국면 적응형 전략"의 실제 시뮬레이션(사후 조합이 아닌 봉 단위 실시간 국면 판정)으로
검증하고, in-sample/out-of-sample 분할로 과적합 여부를 판정한다.

재사용(중복 방지, backtest_kis_long.py를 모듈로 import):
  - compute_indicators, classify_regime(고정 ±2%), simulate_symbol, summarize,
    compute_mdd, fmt, combo_label, BASELINE, BB_SWEEP, RSI_SWEEP, MA_SWEEP,
    DEFAULT_SYMBOLS, SYMBOL_NAMES, POSITION_KRW, SL_PCT, TP_PCT, SELL_RSI,
    BUY_FEE_RATE, SELL_FEE_RATE, TAX_RATE 를 그대로 가져다 쓴다.
  - 메인 분석(국면별 스윕/랭킹/적응형 전략)의 국면 판정은 반드시 이 원본의
    classify_regime()(KOSPI 종가/MA200 ±2% 고정)을 그대로 사용한다.

중복 구현(명시): classify_regime_band() 만 이 파일에 새로 구현했다. 원본
classify_regime()은 ±2%를 하드코딩하고 있어 "실행 가능성 체크"의 국면 경계
민감도(±1%/±3%) 검증에 파라미터화된 버전이 필요하기 때문이다. 공식은 원본과
동일(종가/MA200 비율, band 임계값만 인자화).

"국면 적응형 전략"의 정의(핵심, 체리피킹 방지):
  사후에 국면별 최적 조합의 거래를 이어붙이는 방식이 아니라, simulate_adaptive()가
  하루하루 실제로 그 시점의 KOSPI 국면(regime_key로 지정한 배열)을 조회해 그
  국면에 배정된 (BB%, RSI상한, MA기간)로 진입 조건을 실시간 판정하는 완전한
  순차 시뮬레이션이다(청산 규칙 SL-5%/TP+10%/RSI>70은 스윕 대상이 아니라 국면
  무관 고정값이므로 그대로 둔다). 따라서 적응형 vs 현행 비교는 항상 "같은 원본
  일별 시세/지표 위에서 각자 독립적으로 판정한 거래 집합" 간 비교이며, 이미
  계산된 조합별 결과에서 국면별로 잘라 붙인 것이 아니다.

in-sample/out-of-sample 분할(과적합 검증):
  국면별 "1위 조합" 선정을 in-sample(2015-01-01~2020-12-31) 거래만으로 수행하고,
  그렇게 고른 조합 배정으로 적응형 전략을 전체 기간에 걸쳐 다시 시뮬레이션한 뒤
  out-of-sample(2021-01-01~현재) 구간 성적만 현행(고정 단일 전략)과 비교한다.
  현행 전략은 애초에 국면 적합 과정이 없으므로 참조선(fitting bias 없음)이다.

FinanceDataReader 의존(백테스트 전용, backtest_kis_long.py와 동일). 사용 후
`venv/bin/pip uninstall finance-datareader` 로 제거 가능.

CLI:
  python scripts/backtest_kis_regime.py [--start 2015-01-01] [--symbols 069500,005930,...]
  (선택) [--oos-start 2021-01-01] [--min-trades 30] [--transition-window 10]

읽기 전용: 파일 쓰기 없음, 표준출력/표준에러만 사용.
"""

import argparse
import itertools
import os
import sys
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import backtest_kis_long as kbl  # noqa: E402  (재사용 대상 원본, 동일 디렉터리)

Combo = Tuple[Optional[float], int, Optional[int]]

REGIME_NAMES = ("bull", "bear", "sideways")
REGIME_LABEL_KO = {"bull": "상승", "bear": "하락", "sideways": "횡보", "unknown": "미분류(워밍업)"}

SENSITIVITY_BANDS = (0.01, 0.02, 0.03)
NEAR_TIE_TOL = 0.10  # EV 10% 이내 차이 -> "구분 실익 낮음"


# ──────────────────────────────────────────────
# 국면 분류 (파라미터화 버전 — 민감도 분석 전용, 메인 분석은 kbl.classify_regime 사용)
# ──────────────────────────────────────────────


def classify_regime_band(kospi: pd.DataFrame, band: float) -> pd.Series:
    """kbl.classify_regime과 동일 공식, band만 인자화(원본은 0.02 하드코딩).
    band=0.02일 때 kbl.classify_regime()과 결과가 동일함(공식 대조로 확인)."""
    close = kospi["Close"]
    ma200 = close.rolling(window=200).mean()
    ratio = close / ma200

    regime = pd.Series(index=close.index, dtype=object)
    regime[ratio >= 1 + band] = "bull"
    regime[ratio <= 1 - band] = "bear"
    regime[regime.isna() & ratio.notna()] = "sideways"
    regime[ratio.isna()] = "unknown"
    return regime


def align_regime(regime_series: pd.Series, close_index: pd.Index) -> np.ndarray:
    return regime_series.reindex(close_index, method="ffill").fillna("unknown").to_numpy()


def transition_dates_from_regime(regime_series: pd.Series) -> pd.DatetimeIndex:
    """unknown을 제외한 구간에서 국면이 바뀐 날짜들(최초 값은 전환이 아님)."""
    s = regime_series[regime_series != "unknown"]
    if s.empty:
        return pd.DatetimeIndex([])
    changed = s.ne(s.shift(1))
    changed.iloc[0] = False
    return s.index[changed]


# ──────────────────────────────────────────────
# 국면 적응형 전략 시뮬레이션 (봉 단위 실시간 국면 판정, 사후 조합 아님)
# ──────────────────────────────────────────────


def simulate_adaptive(
    symbol_data: Dict[str, Dict],
    regime_combo_map: Dict[str, Combo],
    default_combo: Combo,
    regime_key: str = "regime02",
) -> List[Dict]:
    """
    매 봉마다 그 시점의 국면(regime_key 배열)을 조회해 해당 국면에 배정된
    (bb_pct, rsi_thresh, ma_period)로 진입 조건을 실시간 판정하는 순차 시뮬레이션.
    'unknown'(MA200 워밍업)은 default_combo(현행 기준선)로 대체.
    청산 규칙(SL/TP/RSI과열)은 kbl과 동일 고정값 — 국면/조합에 무관.
    """
    all_trades: List[Dict] = []

    for sym, d in symbol_data.items():
        dates = d["dates"]
        close = d["close"]
        rsi = d["rsi"]
        bb_lower = d["bb_lower"]
        ma100 = d["ma100"]
        ma60 = d["ma60"]
        regime_arr = d[regime_key]
        n = len(close)

        position = None
        for i in range(n):
            c = close[i]
            r = rsi[i]

            if position is None:
                if np.isnan(c) or np.isnan(r):
                    continue

                reg = regime_arr[i]
                combo = regime_combo_map.get(reg, default_combo)
                bb_pct, rsi_thresh, ma_period = combo

                rsi_ok = r < rsi_thresh

                if bb_pct is None:
                    near_bb = True
                else:
                    bl = bb_lower[i]
                    near_bb = (not np.isnan(bl)) and bl > 0 and (abs(c - bl) / bl <= bb_pct)

                if ma_period is None:
                    above_ma = True
                else:
                    m_arr = ma100 if ma_period == 100 else ma60
                    m = m_arr[i]
                    above_ma = (not np.isnan(m)) and c > m

                if rsi_ok and near_bb and above_ma:
                    position = {
                        "entry_idx": i,
                        "entry_date": dates[i],
                        "entry_price": c,
                        "entry_regime": reg,
                        "entry_combo": combo,
                    }
            else:
                entry_price = position["entry_price"]
                if np.isnan(c):
                    continue
                profit_pct = (c - entry_price) / entry_price

                reason = None
                if profit_pct <= -kbl.SL_PCT:
                    reason = "SL"
                elif profit_pct >= kbl.TP_PCT:
                    reason = "TP"
                elif (not np.isnan(r)) and r > kbl.SELL_RSI:
                    reason = "RSI"

                if reason is not None:
                    eff_entry = entry_price * (1 + kbl.BUY_FEE_RATE)
                    eff_exit = c * (1 - kbl.SELL_FEE_RATE - kbl.TAX_RATE)
                    net_return = eff_exit / eff_entry - 1

                    all_trades.append(
                        {
                            "symbol": sym,
                            "entry_date": position["entry_date"],
                            "exit_date": dates[i],
                            "entry_price": entry_price,
                            "exit_price": c,
                            "reason": reason,
                            "holding_days": i - position["entry_idx"],
                            "gross_return": profit_pct,
                            "net_return": net_return,
                            "regime": position["entry_regime"],
                            "entry_combo": position["entry_combo"],
                        }
                    )
                    position = None

    return all_trades


# ──────────────────────────────────────────────
# 랭킹/보조 유틸
# ──────────────────────────────────────────────


def rank_combos_by_regime(
    all_trades_by_combo: Dict[Combo, List[Dict]],
    regime_name: str,
    key: str,
    entry_filter: Optional[Callable] = None,
) -> List[Tuple[Combo, Dict]]:
    rows = []
    for combo, trades in all_trades_by_combo.items():
        sub = [
            t for t in trades
            if t["regime"] == regime_name and (entry_filter is None or entry_filter(t["entry_date"]))
        ]
        s = kbl.summarize(sub)
        rows.append((combo, s))
    rows.sort(key=lambda item: (item[1][key] if item[1][key] is not None else -1e18), reverse=True)
    return rows


def first_combo_with_trades(ranking: List[Tuple[Combo, Dict]]) -> Optional[Combo]:
    for combo, s in ranking:
        if s["trades"] and s["trades"] > 0:
            return combo
    return None


def is_near_tie(ranking: List[Tuple[Combo, Dict]], key: str = "ev_krw", tol: float = NEAR_TIE_TOL) -> bool:
    liquid = [(c, s) for c, s in ranking if s["trades"] and s["trades"] > 0]
    if len(liquid) < 2:
        return False
    top_val = liquid[0][1][key]
    if top_val is None:
        return False
    for combo, s in liquid[1:3]:
        val = s[key]
        if val is None:
            continue
        denom = abs(top_val) if top_val != 0 else max(abs(val), 1e-9)
        if abs(top_val - val) / denom <= tol:
            return True
    return False


def build_idx_lookup(symbol_data: Dict[str, Dict]) -> Dict[str, Dict]:
    lookup = {}
    for sym, d in symbol_data.items():
        lookup[sym] = {date: i for i, date in enumerate(d["dates"])}
    return lookup


def retag_trades(trades: List[Dict], symbol_data: Dict[str, Dict], idx_lookup: Dict, regime_key: str) -> List[Dict]:
    """진입 신호(거래) 자체는 국면 판정 기준(band)과 무관 — 태깅만 재계산."""
    out = []
    for t in trades:
        i = idx_lookup[t["symbol"]][t["entry_date"]]
        new_regime = symbol_data[t["symbol"]][regime_key][i]
        nt = dict(t)
        nt["regime"] = new_regime
        out.append(nt)
    return out


def compute_gap_trading_days(trans_dates_arr: np.ndarray, entry_date, calendar_arr: np.ndarray) -> Optional[int]:
    """entry_date가 직전 국면전환일로부터 몇 거래일 뒤인지. 전환 이력이 없으면 None."""
    entry_ts = np.datetime64(pd.Timestamp(entry_date))
    prior = trans_dates_arr[trans_dates_arr <= entry_ts]
    if prior.size == 0:
        return None
    last_trans = prior.max()
    i_trans = int(np.searchsorted(calendar_arr, last_trans, side="right"))
    i_entry = int(np.searchsorted(calendar_arr, entry_ts, side="right"))
    return max(i_entry - i_trans, 0)


def fmt_combo_map(regime_map: Dict[str, Combo]) -> str:
    return " / ".join(f"{REGIME_LABEL_KO[r]}:[{kbl.combo_label(*regime_map[r])}]" for r in REGIME_NAMES if r in regime_map)


def print_regime_summary_line(prefix: str, s: Dict):
    print(
        f"{prefix} 거래수={s['trades']:>4}  승률={kbl.fmt(s['win_rate'], '%'):>7}  "
        f"평균수익={kbl.fmt(s['avg_return_pct'], '%'):>7}  총수익={kbl.fmt(s['total_return_pct'], '%'):>8}  "
        f"MDD={kbl.fmt(s['mdd_pct'], '%'):>7}  EV/거래={kbl.fmt(s['ev_krw'], '원', 0):>10}"
    )


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="KIS LONG 트랙 국면별 파라미터 최적화 백테스트")
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--symbols", default=",".join(kbl.DEFAULT_SYMBOLS))
    parser.add_argument("--oos-start", default="2021-01-01", help="in-sample/out-of-sample 분할 기준일")
    parser.add_argument("--min-trades", type=int, default=30, help="표본 부족 판정 임계 거래건수")
    parser.add_argument("--transition-window", type=int, default=10, help="'전환 직후'로 볼 진입 기준 거래일수")
    args = parser.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    oos_start_ts = pd.Timestamp(args.oos_start)
    min_trades = args.min_trades

    def is_is_period(d) -> bool:
        return pd.Timestamp(d) < oos_start_ts

    def is_oos_period(d) -> bool:
        return pd.Timestamp(d) >= oos_start_ts

    print(f"[INFO] 대상 종목: {symbols}", file=sys.stderr)
    print(f"[INFO] 기간: {args.start} ~ 현재 (IS/OOS 분할: {args.oos_start})", file=sys.stderr)

    # ---- KOSPI 국면 분류 (메인 ±2% + 민감도용 ±1%/±3%) ----
    print("[INFO] KOSPI(KS11) 조회 중...", file=sys.stderr)
    kospi = kbl.fdr.DataReader("KS11", args.start)
    regime_by_band = {band: (kbl.classify_regime(kospi) if band == 0.02 else classify_regime_band(kospi, band))
                       for band in SENSITIVITY_BANDS}
    trans_dates_by_band = {band: transition_dates_from_regime(regime_by_band[band]) for band in SENSITIVITY_BANDS}
    calendar_arr = kospi.index.to_numpy()

    # ---- 종목별 데이터 조회 + 지표/국면(3종 band) 계산 ----
    symbol_data = {}
    failed = []
    for sym in symbols:
        print(f"[INFO] {sym} 조회 중...", file=sys.stderr)
        try:
            df = kbl.fdr.DataReader(sym, args.start)
            if df is None or df.empty:
                raise ValueError("empty dataframe")
        except Exception as e:
            print(f"[WARN] {sym} 조회 실패: {e} -> 건너뜀", file=sys.stderr)
            failed.append(sym)
            continue

        close = df["Close"].astype(float)
        ind = kbl.compute_indicators(close)

        symbol_data[sym] = {
            "dates": close.index.to_numpy(),
            "close": close.to_numpy(),
            "rsi": ind["rsi"].to_numpy(),
            "bb_lower": ind["bb_lower"].to_numpy(),
            "ma100": ind["ma100"].to_numpy(),
            "ma60": ind["ma60"].to_numpy(),
            "regime01": align_regime(regime_by_band[0.01], close.index),
            "regime02": align_regime(regime_by_band[0.02], close.index),
            "regime03": align_regime(regime_by_band[0.03], close.index),
            "n_bars": len(close),
        }
        print(f"[INFO] {sym}: {len(close)}봉 로드 완료", file=sys.stderr)

    if failed:
        print(f"[INFO] 조회 실패 종목: {failed}", file=sys.stderr)

    n_ok = len(symbol_data)
    if n_ok == 0:
        print("[ERROR] 유효한 종목 데이터가 없습니다. 종료.", file=sys.stderr)
        sys.exit(1)

    kbl._N_SYMBOLS_LOADED = n_ok

    # ---- 전체 54개 조합 스윕 (국면 태깅은 regime02=고정 ±2%) ----
    all_results: Dict[Combo, List[Dict]] = {}
    combos = list(itertools.product(kbl.BB_SWEEP, kbl.RSI_SWEEP, kbl.MA_SWEEP))
    for combo_i, combo in enumerate(combos, 1):
        bb_pct, rsi_thresh, ma_period = combo
        print(f"[INFO] 조합 {combo_i}/{len(combos)}: {kbl.combo_label(*combo)} 시뮬레이션 중...", file=sys.stderr)
        combo_trades = []
        for sym, d in symbol_data.items():
            ma_arr = None
            if ma_period == 100:
                ma_arr = d["ma100"]
            elif ma_period == 60:
                ma_arr = d["ma60"]
            trades = kbl.simulate_symbol(
                symbol=sym,
                dates=d["dates"],
                close=d["close"],
                rsi=d["rsi"],
                bb_lower=d["bb_lower"],
                ma=ma_arr,
                regime=d["regime02"],
                bb_pct=bb_pct,
                rsi_thresh=rsi_thresh,
                ma_period=ma_period,
            )
            combo_trades.extend(trades)
        all_results[combo] = combo_trades

    baseline_trades = all_results[kbl.BASELINE]
    idx_lookup = build_idx_lookup(symbol_data)

    print("[INFO] 시뮬레이션 완료. 결과 출력.", file=sys.stderr)

    # ══════════════════════════════════════════
    # 헤더
    # ══════════════════════════════════════════
    print("=" * 100)
    print("KIS LONG 트랙 국면별 파라미터 최적화 백테스트")
    print("=" * 100)
    print(f"기간: {args.start} ~ 현재  (IS: ~{args.oos_start} 이전 / OOS: {args.oos_start} 이후)")
    print(f"대상 종목({n_ok}/{len(symbols)}): " + ", ".join(f"{s}({kbl.SYMBOL_NAMES.get(s, s)})" for s in symbol_data))
    if failed:
        print(f"조회 실패(건너뜀): {failed}")
    print("국면 분류(메인): KOSPI 종가/MA200 >= 1.02 -> 상승 / <= 0.98 -> 하락 / 그 외 -> 횡보 (kbl.classify_regime 재사용)")
    regime_counts = regime_by_band[0.02].value_counts()
    print(f"국면 일수 분포(±2%, KOSPI 캘린더 기준): {dict(regime_counts)}")
    base_s = kbl.summarize(baseline_trades)
    print()
    print_regime_summary_line("[현행 전체기간 전체국면 기준선(BB2%/RSI40/MA100)]", base_s)
    print()

    # ══════════════════════════════════════════
    # 1. 국면별 파라미터 스윕 — 국면별 상위 5 (총수익 기준 / EV 기준) + 현행 성적
    # ══════════════════════════════════════════
    print("=" * 100)
    print("[1] 국면별 파라미터 스윕 — 국면별 상위 5개 조합 (전체 기간, 국면 태깅=±2%)")
    print("=" * 100)

    full_ranking_total: Dict[str, List[Tuple[Combo, Dict]]] = {}
    full_ranking_ev: Dict[str, List[Tuple[Combo, Dict]]] = {}

    for regime_name in REGIME_NAMES:
        ranking_total = rank_combos_by_regime(all_results, regime_name, "total_return_pct")
        ranking_ev = rank_combos_by_regime(all_results, regime_name, "ev_krw")
        full_ranking_total[regime_name] = ranking_total
        full_ranking_ev[regime_name] = ranking_ev

        base_regime_s = kbl.summarize([t for t in baseline_trades if t["regime"] == regime_name])

        print(f"\n  ■ {REGIME_LABEL_KO[regime_name]} 국면")
        print(f"    현행(BB2%/RSI40/MA100):")
        print_regime_summary_line("      ", base_regime_s)

        print(f"    상위 5 (총수익 기준):")
        for rank_i, (combo, s) in enumerate(ranking_total[:5], 1):
            warn = " [표본부족<%d건]" % min_trades if (s["trades"] or 0) < min_trades else ""
            mark = " ★현행" if combo == kbl.BASELINE else ""
            print(f"      {rank_i}. {kbl.combo_label(*combo)}", end="")
            print_regime_summary_line("", s)
            if warn or mark:
                print(f"         {warn.strip()}{mark}")

        print(f"    상위 5 (EV/거래 기준):")
        for rank_i, (combo, s) in enumerate(ranking_ev[:5], 1):
            warn = " [표본부족<%d건]" % min_trades if (s["trades"] or 0) < min_trades else ""
            mark = " ★현행" if combo == kbl.BASELINE else ""
            print(f"      {rank_i}. {kbl.combo_label(*combo)}", end="")
            print_regime_summary_line("", s)
            if warn or mark:
                print(f"         {warn.strip()}{mark}")

        if is_near_tie(ranking_ev):
            print(f"    [판정] EV 기준 1위~3위 차이 {NEAR_TIE_TOL*100:.0f}% 이내 -> 구분 실익 낮음")

    # ══════════════════════════════════════════
    # 2. "국면별 최적"이 실제로 다른가 + 적응형 vs 현행 (전체 기간, 총수익 기준 1위로 배정)
    # ══════════════════════════════════════════
    print()
    print("=" * 100)
    print("[2] 국면별 1위 조합이 실제로 다른가 + 적응형 전략 vs 현행 (전체 기간)")
    print("=" * 100)

    full_best_map: Dict[str, Combo] = {}
    for regime_name in REGIME_NAMES:
        best = first_combo_with_trades(full_ranking_total[regime_name])
        full_best_map[regime_name] = best if best is not None else kbl.BASELINE
        s = dict(full_ranking_total[regime_name])[full_best_map[regime_name]]
        print(f"  {REGIME_LABEL_KO[regime_name]} 1위(총수익 기준): {kbl.combo_label(*full_best_map[regime_name])}  (표본 {s['trades']}건)")

    distinct = len(set(full_best_map.values()))
    print(f"\n  국면별 1위 조합 서로 다른가: {'예 (3개 모두 다름)' if distinct == 3 else f'아니오 (서로 다른 조합 {distinct}개)'}")
    print(f"  배정: {fmt_combo_map(full_best_map)}")

    adaptive_full_trades = simulate_adaptive(symbol_data, full_best_map, kbl.BASELINE, regime_key="regime02")
    adaptive_full_summary = kbl.summarize(adaptive_full_trades)

    print(f"\n  [적응형 전략] (봉 단위 실시간 국면 판정, 위 배정 적용, 전체 기간)")
    print_regime_summary_line("    ", adaptive_full_summary)
    print(f"  [현행 단일 전략] (BB2%/RSI40/MA100, 전체 기간)")
    print_regime_summary_line("    ", base_s)

    def verdict(a, b, key="total_return_pct"):
        if a[key] is None or b[key] is None:
            return "비교불가"
        return "적응형 우위" if a[key] > b[key] else ("현행 우위" if a[key] < b[key] else "동률")

    print(f"\n  판정(총수익 기준): {verdict(adaptive_full_summary, base_s)}  "
          f"(적응형 {kbl.fmt(adaptive_full_summary['total_return_pct'], '%')} vs 현행 {kbl.fmt(base_s['total_return_pct'], '%')})")
    print(f"  판정(승률 기준): {verdict(adaptive_full_summary, base_s, 'win_rate')}  "
          f"(적응형 {kbl.fmt(adaptive_full_summary['win_rate'], '%')} vs 현행 {kbl.fmt(base_s['win_rate'], '%')})")
    print(f"  판정(MDD 기준, 낮을수록 좋음): "
          f"적응형 {kbl.fmt(adaptive_full_summary['mdd_pct'], '%')} vs 현행 {kbl.fmt(base_s['mdd_pct'], '%')}")

    # ══════════════════════════════════════════
    # 3. 과적합 경계 — IS(~2020) 최적화 -> OOS(2021~) 적용
    # ══════════════════════════════════════════
    print()
    print("=" * 100)
    print(f"[3] 과적합 경계 — IS(~{args.oos_start} 이전) 국면별 1위를 OOS({args.oos_start}~)에 그대로 적용")
    print("=" * 100)

    is_ranking_total: Dict[str, List[Tuple[Combo, Dict]]] = {}
    is_best_map: Dict[str, Combo] = {}
    for regime_name in REGIME_NAMES:
        ranking = rank_combos_by_regime(all_results, regime_name, "total_return_pct", entry_filter=is_is_period)
        is_ranking_total[regime_name] = ranking
        best = first_combo_with_trades(ranking)
        is_best_map[regime_name] = best if best is not None else kbl.BASELINE
        s = dict(ranking)[is_best_map[regime_name]]
        warn = f" [표본부족<{min_trades}건]" if (s["trades"] or 0) < min_trades else ""
        print(f"  {REGIME_LABEL_KO[regime_name]} IS 1위: {kbl.combo_label(*is_best_map[regime_name])} (IS 표본 {s['trades']}건){warn}")

    same_as_full = {r: (is_best_map[r] == full_best_map[r]) for r in REGIME_NAMES}
    print(f"\n  IS 1위 == 전체기간 1위 일치 여부: {same_as_full}")

    adaptive_is_trades = simulate_adaptive(symbol_data, is_best_map, kbl.BASELINE, regime_key="regime02")
    adaptive_is_IS = kbl.summarize([t for t in adaptive_is_trades if is_is_period(t["entry_date"])])
    adaptive_is_OOS = kbl.summarize([t for t in adaptive_is_trades if is_oos_period(t["entry_date"])])
    baseline_IS = kbl.summarize([t for t in baseline_trades if is_is_period(t["entry_date"])])
    baseline_OOS = kbl.summarize([t for t in baseline_trades if is_oos_period(t["entry_date"])])

    print(f"\n  [IS 구간 성적] (참고, 적응형은 IS로 적합했으므로 당연히 유리할 수 있음)")
    print_regime_summary_line("    적응형(IS적합) IS성적:", adaptive_is_IS)
    print_regime_summary_line("    현행           IS성적:", baseline_IS)

    print(f"\n  [OOS 구간 성적] (핵심 — IS로 고른 조합을 미래에 그대로 썼을 때)")
    print_regime_summary_line("    적응형(IS적합) OOS성적:", adaptive_is_OOS)
    print_regime_summary_line("    현행           OOS성적:", baseline_OOS)

    oos_verdict = verdict(adaptive_is_OOS, baseline_OOS)
    print(f"\n  [판정] OOS에서 적응형이 현행보다 나은가: {oos_verdict}")
    if oos_verdict != "적응형 우위":
        print("  -> OOS에서 우위가 유지되지 않음 = IS 최적화가 과적합이었을 가능성 높음")
    else:
        print("  -> OOS에서도 우위 유지 = 과적합이 아닐 가능성 (단, 표본수 확인 필요, 아래)")

    print(f"\n  국면×기간 표본수(거래 건수, {min_trades}건 미만은 표본부족):")
    for regime_name in REGIME_NAMES:
        is_n = dict(is_ranking_total[regime_name])[is_best_map[regime_name]]["trades"] or 0
        full_n = dict(full_ranking_total[regime_name])[full_best_map[regime_name]]["trades"] or 0
        oos_trades_for_full_combo = kbl.summarize(
            [t for t in all_results[full_best_map[regime_name]] if t["regime"] == regime_name and is_oos_period(t["entry_date"])]
        )["trades"] or 0
        flag_is = " [표본부족]" if is_n < min_trades else ""
        flag_full = " [표본부족]" if full_n < min_trades else ""
        print(f"    {REGIME_LABEL_KO[regime_name]}: IS 1위 표본={is_n}{flag_is}  전체기간 1위 표본={full_n}{flag_full}  "
              f"(전체기간 1위 조합의 OOS 표본={oos_trades_for_full_combo})")

    # ══════════════════════════════════════════
    # 4. 실행 가능성 — 국면 전환 빈도 / 전환 직후 성적 / 경계 민감도
    # ══════════════════════════════════════════
    print()
    print("=" * 100)
    print("[4] 실행 가능성 — 국면 전환 빈도 / 전환 직후 성적 / 경계(±1%~±3%) 민감도")
    print("=" * 100)

    trans_02 = trans_dates_by_band[0.02]
    print(f"\n  국면 전환 횟수(±2%, 전체 기간): 총 {len(trans_02)}회")
    if len(trans_02) > 0:
        by_year = pd.Series(trans_02).dt.year.value_counts().sort_index()
        years_span = max(by_year.index.max() - by_year.index.min() + 1, 1)
        print(f"  연도별 전환 횟수: {dict(by_year)}")
        print(f"  연평균 전환 횟수: {len(trans_02) / years_span:.2f}회/년")

    window = args.transition_window
    calendar_arr_dt = calendar_arr
    gap_immediate = []
    gap_stable = []
    for t in baseline_trades:
        gap = compute_gap_trading_days(trans_02.to_numpy(), t["entry_date"], calendar_arr_dt)
        if gap is not None and gap <= window:
            gap_immediate.append(t)
        else:
            gap_stable.append(t)

    s_immediate = kbl.summarize(gap_immediate)
    s_stable = kbl.summarize(gap_stable)
    print(f"\n  국면 전환 직후(진입 시점 기준 {window}거래일 이내) vs 안정 구간 성적 (현행 조합 거래 기준):")
    print_regime_summary_line("    전환직후:", s_immediate)
    print_regime_summary_line("    안정구간:", s_stable)
    if s_immediate["trades"] and s_stable["trades"] and s_immediate["win_rate"] is not None and s_stable["win_rate"] is not None:
        if s_immediate["win_rate"] < s_stable["win_rate"] - 5:
            print("  -> 전환 직후 구간 성적이 눈에 띄게 나쁨(국면 오판 리스크 존재)")
        else:
            print("  -> 전환 직후와 안정 구간 성적 차이 뚜렷하지 않음")

    print(f"\n  경계 민감도(±1%/±2%/±3%) — 국면별 1위 조합(총수익 기준)이 바뀌는가:")
    sensitivity_best: Dict[float, Dict[str, Combo]] = {}
    for band in SENSITIVITY_BANDS:
        regime_key = {0.01: "regime01", 0.02: "regime02", 0.03: "regime03"}[band]
        retagged_all = {combo: retag_trades(trades, symbol_data, idx_lookup, regime_key) for combo, trades in all_results.items()}
        band_best = {}
        for regime_name in REGIME_NAMES:
            ranking = rank_combos_by_regime(retagged_all, regime_name, "total_return_pct")
            best = first_combo_with_trades(ranking)
            band_best[regime_name] = best if best is not None else kbl.BASELINE
        sensitivity_best[band] = band_best
        print(f"    ±{band*100:.0f}%: {fmt_combo_map(band_best)}")

    flips = any(sensitivity_best[0.02][r] != sensitivity_best[band][r] for band in (0.01, 0.03) for r in REGIME_NAMES)
    print(f"  -> 결론 뒤집힘(1위 조합 변경) 여부: {'예 (경계 선택에 민감)' if flips else '아니오 (경계 선택에 안정적)'}")

    print(f"\n  경계 민감도 — 적응형 전략(전체기간 배정 고정)을 '실시간 국면 판정 기준'만 바꿔 재시뮬레이션:")
    for band in SENSITIVITY_BANDS:
        regime_key = {0.01: "regime01", 0.02: "regime02", 0.03: "regime03"}[band]
        adaptive_band_trades = simulate_adaptive(symbol_data, full_best_map, kbl.BASELINE, regime_key=regime_key)
        s = kbl.summarize(adaptive_band_trades)
        mark = " (메인)" if band == 0.02 else ""
        print(f"    ±{band*100:.0f}% 판정 사용 시{mark}:", end="")
        print_regime_summary_line("", s)

    # ══════════════════════════════════════════
    # 결론
    # ══════════════════════════════════════════
    print()
    print("=" * 100)
    print("[결론 요약]")
    print("=" * 100)
    print(f"  1. 국면별 1위 조합이 서로 다른가: {'예' if distinct == 3 else f'부분적 ({distinct}종류)'}  ({fmt_combo_map(full_best_map)})")
    print(f"  2. 적응형(전체기간 적합) vs 현행, 전체 기간: {verdict(adaptive_full_summary, base_s)} "
          f"(총수익 {kbl.fmt(adaptive_full_summary['total_return_pct'], '%')} vs {kbl.fmt(base_s['total_return_pct'], '%')})")
    print(f"  3. OOS 검증(IS로 고른 조합을 미래에 적용): {oos_verdict} "
          f"(OOS 총수익 {kbl.fmt(adaptive_is_OOS['total_return_pct'], '%')} vs {kbl.fmt(baseline_OOS['total_return_pct'], '%')})")
    low_sample_regimes = [
        REGIME_LABEL_KO[r] for r in REGIME_NAMES
        if (dict(is_ranking_total[r])[is_best_map[r]]["trades"] or 0) < min_trades
    ]
    print(f"  4. 표본 부족(<{min_trades}건) 국면(IS 기준): {low_sample_regimes if low_sample_regimes else '없음'}")
    print(f"  5. 국면 전환 빈도: {len(trans_02)}회/전체기간, 경계 민감도 뒤집힘: {'예' if flips else '아니오'}")
    if oos_verdict == "적응형 우위" and not low_sample_regimes and not flips:
        print("  -> 종합: 국면 적응형 전략에 근거 있음(OOS 유지 + 표본 충분 + 경계에 안정적)")
    else:
        reasons = []
        if oos_verdict != "적응형 우위":
            reasons.append("OOS 우위 미유지")
        if low_sample_regimes:
            reasons.append("일부 국면 표본 부족")
        if flips:
            reasons.append("경계 임계값에 민감")
        print(f"  -> 종합: 국면 적응형 전략을 채택하기엔 근거 불충분(과적합 가능성) — 사유: {', '.join(reasons)}")
    print("=" * 100)


if __name__ == "__main__":
    main()
