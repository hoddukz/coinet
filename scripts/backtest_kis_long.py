# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_kis_long.py

"""
KIS LONG 트랙 파라미터 백테스트 (BB 근접 기준 재검증용)

배경: src/strategies/kis_long_track.py (main 브랜치에는 없음. kis/adapter-skeleton
브랜치의 3254a17 커밋에서 확인 — 이 스크립트는 그 파일의 진입/청산 로직을
FinanceDataReader 과거 시세로 정확히 재현한다) 기준, KIS LONG 전략이 6주간 진입
0건을 기록했다. 실측(659회 평가)에서 RSI<40 통과율 27%, BB하단 2% 이내 통과율
5%, 종가>MA100 통과율 18%이며 세 조건을 동시 충족한 사례가 0회였다. 이 스크립트는
BB 근접 기준(및 RSI 상한, MA 기간)을 과거 데이터로 스윕하여 근거 있는 값을 찾는다.

FinanceDataReader 의존(백테스트 전용). 사용 후 `venv/bin/pip uninstall
finance-datareader` 로 제거 가능.

전략 로직 재현 (kis_long_track.py 그대로):
  진입(3조건 AND): RSI(14,일봉) < buy_rsi  AND  |종가-BB하단(20,2std)|/BB하단 <= bb_pct
                    AND  종가 > MA(ma_period)
  청산(우선순위 SL>TP>RSI과열): 손절 -5% / 익절 +10% / RSI(14) > 70
  포지션: 종목당 1개, 동시 보유 심볼 수 제한 없음, 1회 진입금액 100만원 고정(단순화)
  수수료: 매수 0.015%, 매도 0.015%+거래세 0.15% (src/adapters/kis/fees.py 동일 값,
          main 브랜치에는 파일이 없어 kis/adapter-skeleton 커밋 값을 그대로 사용)

지표 재사용 메모: RSI는 src.analysis.technical_indicators._calculate_rsi 를 그대로
import하여 재사용한다(수식이 kis_long_track.py의 _calc_rsi와 동일함을 소스 대조로
확인함). BB/MA는 technical_indicators.py의 대응 함수가 pyupbit 전용
ohlcv_cache.get(symbol, ...)에 결합되어 있어 이 스크립트의 FDR DataFrame에는
재사용할 수 없으므로, kis_long_track.py와 동일한 공식(rolling mean, population
std ddof=0)으로 이 파일 안에 재구현했다.

국면 분류(기계적, 재현 가능): KOSPI(KS11) 종가의 200일 이동평균 대비 괴리율로 분류.
  - 종가 >= MA200 * 1.02  -> 상승(bull)
  - 종가 <= MA200 * 0.98  -> 하락(bear)
  - 그 외 (MA200 ±2% 이내) -> 횡보(sideways)
각 거래는 "진입일" 시점의 국면으로 귀속시킨다.

MDD 산출 한계: 동시보유 무제한(단순화) 가정이라 실시간 미실현 손익을 반영한 진짜
자본곡선을 만들 수 없다. 대신 "실현손익만" 청산일 기준으로 누적한 곡선에
기준자본(심볼수 x 100만원, 즉 전 종목 동시 진입 최악 케이스)을 더해 자본곡선을
근사하고 그 위에서 최대낙폭을 계산한다. 미실현 구간의 드로다운은 과소평가될 수
있음에 유의.

CLI:
  python scripts/backtest_kis_long.py [--start 2015-01-01] [--symbols 069500,005930,...]

읽기 전용: 파일 쓰기 없음, 표준출력/표준에러만 사용.
"""

import argparse
import os
import sys
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from src.analysis.technical_indicators import _calculate_rsi  # noqa: E402  (재사용)

import FinanceDataReader as fdr  # noqa: E402


# ──────────────────────────────────────────────
# 전략 상수 (kis_long_track.py 그대로)
# ──────────────────────────────────────────────

RSI_PERIOD = 14
BB_PERIOD = 20
BB_STD_DEV = 2

SL_PCT = 0.05
TP_PCT = 0.10
SELL_RSI = 70

POSITION_KRW = 1_000_000.0

BUY_FEE_RATE = 0.00015
SELL_FEE_RATE = 0.00015
TAX_RATE = 0.0015

DEFAULT_SYMBOLS = [
    "069500",  # KODEX200
    "005930",  # 삼성전자
    "000660",  # SK하이닉스
    "035420",  # NAVER
    "005380",  # 현대차
    "051910",  # LG화학
    "035720",  # 카카오
    "105560",  # KB금융
    "055550",  # 신한지주
    "012330",  # 현대모비스
]

SYMBOL_NAMES = {
    "069500": "KODEX200",
    "005930": "삼성전자",
    "000660": "SK하이닉스",
    "035420": "NAVER",
    "005380": "현대차",
    "051910": "LG화학",
    "035720": "카카오",
    "105560": "KB금융",
    "055550": "신한지주",
    "012330": "현대모비스",
}

BB_SWEEP = [0.02, 0.04, 0.06, 0.08, 0.10, None]
RSI_SWEEP = [35, 40, 45]
MA_SWEEP = [100, 60, None]

BASELINE = (0.02, 40, 100)

# 실제 로드된 종목 수 (main()에서 채움) - MDD 기준자본 계산에 사용
_N_SYMBOLS_LOADED = len(DEFAULT_SYMBOLS)


# ──────────────────────────────────────────────
# 지표 계산
# ──────────────────────────────────────────────


def compute_indicators(close: pd.Series) -> Dict[str, pd.Series]:
    """RSI(14) / BB(20,2std, population) / MA100 / MA60 을 한 번에 계산 (심볼당 1회)."""
    rsi = _calculate_rsi(close, period=RSI_PERIOD)

    middle = close.rolling(window=BB_PERIOD).mean()
    std = close.rolling(window=BB_PERIOD).std(ddof=0)
    bb_lower = middle - BB_STD_DEV * std
    bb_upper = middle + BB_STD_DEV * std

    ma100 = close.rolling(window=100).mean()
    ma60 = close.rolling(window=60).mean()

    return {
        "rsi": rsi,
        "bb_lower": bb_lower,
        "bb_upper": bb_upper,
        "ma100": ma100,
        "ma60": ma60,
    }


def classify_regime(kospi: pd.DataFrame) -> pd.Series:
    """KOSPI 종가 vs 200일 MA 괴리율로 상승/하락/횡보 분류 (기계적, docstring 기준과 동일)."""
    close = kospi["Close"]
    ma200 = close.rolling(window=200).mean()
    ratio = close / ma200

    regime = pd.Series(index=close.index, dtype=object)
    regime[ratio >= 1.02] = "bull"
    regime[ratio <= 0.98] = "bear"
    regime[regime.isna() & ratio.notna()] = "sideways"
    # MA200 워밍업 구간(첫 199일)은 국면 미정 -> "unknown" (거래가 있다면 별도 집계)
    regime[ratio.isna()] = "unknown"
    return regime


# ──────────────────────────────────────────────
# 거래 시뮬레이션 (단일 심볼, 단일 파라미터 조합)
# ──────────────────────────────────────────────


def simulate_symbol(
    symbol: str,
    dates: np.ndarray,
    close: np.ndarray,
    rsi: np.ndarray,
    bb_lower: np.ndarray,
    ma: Optional[np.ndarray],
    regime: np.ndarray,
    bb_pct: Optional[float],
    rsi_thresh: float,
    ma_period: Optional[int],
) -> List[Dict]:
    """
    kis_long_track.py의 evaluate_entry/evaluate_exit 로직을 그대로 재현한 순차 시뮬레이션.

    진입: rsi < rsi_thresh AND (bb_pct is None OR |close-bb_lower|/bb_lower <= bb_pct)
          AND (ma_period is None OR close > ma)
    청산 우선순위: SL(-5%) > TP(+10%) > RSI 과열(>70)
    """
    trades = []
    position = None  # {'entry_idx','entry_date','entry_price','entry_regime'}
    n = len(close)

    for i in range(n):
        c = close[i]
        r = rsi[i]

        if position is None:
            if np.isnan(c) or np.isnan(r):
                continue

            rsi_ok = r < rsi_thresh

            if bb_pct is None:
                near_bb = True
            else:
                bl = bb_lower[i]
                near_bb = (not np.isnan(bl)) and bl > 0 and (abs(c - bl) / bl <= bb_pct)

            if ma_period is None:
                above_ma = True
            else:
                m = ma[i]
                above_ma = (not np.isnan(m)) and c > m

            if rsi_ok and near_bb and above_ma:
                position = {
                    "entry_idx": i,
                    "entry_date": dates[i],
                    "entry_price": c,
                    "entry_regime": regime[i],
                }
        else:
            entry_price = position["entry_price"]
            if np.isnan(c):
                continue
            profit_pct = (c - entry_price) / entry_price

            reason = None
            if profit_pct <= -SL_PCT:
                reason = "SL"
            elif profit_pct >= TP_PCT:
                reason = "TP"
            elif (not np.isnan(r)) and r > SELL_RSI:
                reason = "RSI"

            if reason is not None:
                gross_return = profit_pct
                # 유효 진입가 = entry*(1+매수수수료), 유효 청산가 = exit*(1-매도수수료-세금)
                eff_entry = entry_price * (1 + BUY_FEE_RATE)
                eff_exit = c * (1 - SELL_FEE_RATE - TAX_RATE)
                net_return = eff_exit / eff_entry - 1

                trades.append(
                    {
                        "symbol": symbol,
                        "entry_date": position["entry_date"],
                        "exit_date": dates[i],
                        "entry_price": entry_price,
                        "exit_price": c,
                        "reason": reason,
                        "holding_days": i - position["entry_idx"],
                        "gross_return": gross_return,
                        "net_return": net_return,
                        "regime": position["entry_regime"],
                        "entry_rsi": rsi[position["entry_idx"]],
                        "entry_bb_lower": bb_lower[position["entry_idx"]],
                        "entry_ma": ma[position["entry_idx"]] if ma is not None else None,
                    }
                )
                position = None

    return trades


# ──────────────────────────────────────────────
# 집계
# ──────────────────────────────────────────────


def summarize(trades: List[Dict]) -> Dict:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0, "win_rate": None, "avg_return_pct": None,
            "total_return_pct": None, "mdd_pct": None, "ev_krw": None,
        }

    returns = [t["net_return"] for t in trades]
    wins = sum(1 for r in returns if r > 0)
    win_rate = wins / n * 100
    avg_return_pct = float(np.mean(returns)) * 100
    total_return_pct = float(np.sum(returns)) * 100
    ev_krw = float(np.mean(returns)) * POSITION_KRW

    mdd_pct = compute_mdd(trades)

    return {
        "trades": n,
        "win_rate": win_rate,
        "avg_return_pct": avg_return_pct,
        "total_return_pct": total_return_pct,
        "mdd_pct": mdd_pct,
        "ev_krw": ev_krw,
    }


def compute_mdd(trades: List[Dict], n_symbols: Optional[int] = None) -> float:
    """실현손익 기준 근사 자본곡선의 최대낙폭(%). docstring '한계' 참조."""
    if not trades:
        return 0.0
    if n_symbols is None:
        n_symbols = _N_SYMBOLS_LOADED
    sorted_trades = sorted(trades, key=lambda t: t["exit_date"])
    baseline_capital = POSITION_KRW * n_symbols
    equity = baseline_capital
    peak = equity
    max_dd_pct = 0.0
    for t in sorted_trades:
        equity += t["net_return"] * POSITION_KRW
        if equity > peak:
            peak = equity
        dd_pct = (peak - equity) / peak * 100
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct
    return max_dd_pct


def fmt(v, suffix="", nd=2):
    if v is None:
        return "N/A"
    return f"{v:.{nd}f}{suffix}"


def combo_label(bb_pct, rsi_thresh, ma_period) -> str:
    bb_s = "제거" if bb_pct is None else f"{bb_pct*100:.0f}%"
    ma_s = "제거" if ma_period is None else str(ma_period)
    return f"BB={bb_s:>4} RSI<{rsi_thresh:>2} MA={ma_s:>3}"


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="KIS LONG 트랙 파라미터 백테스트")
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    args = parser.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]

    print(f"[INFO] 대상 종목: {symbols}", file=sys.stderr)
    print(f"[INFO] 기간: {args.start} ~ 현재", file=sys.stderr)

    # ---- KOSPI 국면 분류 ----
    print("[INFO] KOSPI(KS11) 조회 중...", file=sys.stderr)
    kospi = fdr.DataReader("KS11", args.start)
    regime_series = classify_regime(kospi)

    # ---- 종목별 데이터 조회 + 지표 계산 ----
    symbol_data = {}
    failed = []
    for sym in symbols:
        print(f"[INFO] {sym} 조회 중...", file=sys.stderr)
        try:
            df = fdr.DataReader(sym, args.start)
            if df is None or df.empty:
                raise ValueError("empty dataframe")
        except Exception as e:
            print(f"[WARN] {sym} 조회 실패: {e} -> 건너뜀", file=sys.stderr)
            failed.append(sym)
            continue

        close = df["Close"].astype(float)
        ind = compute_indicators(close)

        # 종목 거래일 캘린더에 KOSPI 국면을 정방향 채움으로 정렬
        regime_aligned = regime_series.reindex(close.index, method="ffill").fillna("unknown")

        symbol_data[sym] = {
            "dates": close.index.to_numpy(),
            "close": close.to_numpy(),
            "rsi": ind["rsi"].to_numpy(),
            "bb_lower": ind["bb_lower"].to_numpy(),
            "ma100": ind["ma100"].to_numpy(),
            "ma60": ind["ma60"].to_numpy(),
            "regime": regime_aligned.to_numpy(),
            "n_bars": len(close),
        }
        print(f"[INFO] {sym}: {len(close)}봉 로드 완료", file=sys.stderr)

    if failed:
        print(f"[INFO] 조회 실패 종목: {failed}", file=sys.stderr)

    n_ok = len(symbol_data)
    if n_ok == 0:
        print("[ERROR] 유효한 종목 데이터가 없습니다. 종료.", file=sys.stderr)
        sys.exit(1)

    global _N_SYMBOLS_LOADED
    _N_SYMBOLS_LOADED = n_ok

    # ---- 전체 조합 스윕 ----
    all_results = {}  # combo -> {"trades": [...], "summary": {...}}
    total_combos = len(BB_SWEEP) * len(RSI_SWEEP) * len(MA_SWEEP)
    combo_i = 0
    for bb_pct in BB_SWEEP:
        for rsi_thresh in RSI_SWEEP:
            for ma_period in MA_SWEEP:
                combo_i += 1
                combo = (bb_pct, rsi_thresh, ma_period)
                print(
                    f"[INFO] 조합 {combo_i}/{total_combos}: {combo_label(*combo)} 시뮬레이션 중...",
                    file=sys.stderr,
                )
                combo_trades = []
                for sym, d in symbol_data.items():
                    ma_arr = None
                    if ma_period == 100:
                        ma_arr = d["ma100"]
                    elif ma_period == 60:
                        ma_arr = d["ma60"]
                    trades = simulate_symbol(
                        symbol=sym,
                        dates=d["dates"],
                        close=d["close"],
                        rsi=d["rsi"],
                        bb_lower=d["bb_lower"],
                        ma=ma_arr,
                        regime=d["regime"],
                        bb_pct=bb_pct,
                        rsi_thresh=rsi_thresh,
                        ma_period=ma_period,
                    )
                    combo_trades.extend(trades)
                all_results[combo] = {
                    "trades": combo_trades,
                    "summary": summarize(combo_trades),
                }

    print("[INFO] 시뮬레이션 완료. 결과 출력.", file=sys.stderr)

    # ──────────────────────────────────────────
    # 출력 1: 헤더
    # ──────────────────────────────────────────
    print("=" * 100)
    print("KIS LONG 트랙 파라미터 백테스트 결과")
    print("=" * 100)
    print(f"기간: {args.start} ~ 현재")
    print(f"대상 종목({n_ok}/{len(symbols)}): " + ", ".join(f"{s}({SYMBOL_NAMES.get(s, s)})" for s in symbol_data))
    if failed:
        print(f"조회 실패(건너뜀): {failed}")
    for sym, d in symbol_data.items():
        first_date = pd.Timestamp(d["dates"][0]).date()
        last_date = pd.Timestamp(d["dates"][-1]).date()
        print(f"  - {sym}({SYMBOL_NAMES.get(sym, sym)}): {d['n_bars']}봉 ({first_date} ~ {last_date})")
    print()
    print("국면 분류 규칙: KOSPI 종가 / MA200 >= 1.02 -> 상승 / <= 0.98 -> 하락 / 그 외 -> 횡보")
    regime_counts = regime_series.value_counts()
    print(f"국면 일수 분포(KOSPI 캘린더 기준): {dict(regime_counts)}")
    print()

    # ──────────────────────────────────────────
    # 출력 2: 현행 설정(기준선) 성적
    # ──────────────────────────────────────────
    print("-" * 100)
    print(f"[기준선] 현행 설정: BB=2% RSI<40 MA=100")
    print("-" * 100)
    base_summary = all_results[BASELINE]["summary"]
    print(
        f"  거래수={base_summary['trades']}  승률={fmt(base_summary['win_rate'], '%')}  "
        f"평균수익={fmt(base_summary['avg_return_pct'], '%')}  총수익={fmt(base_summary['total_return_pct'], '%')}  "
        f"MDD={fmt(base_summary['mdd_pct'], '%')}  EV/거래={fmt(base_summary['ev_krw'], '원', 0)}"
    )
    print()

    # ──────────────────────────────────────────
    # 출력 3: 전체 54개 조합 성적표 (총수익 내림차순)
    # ──────────────────────────────────────────
    print("-" * 100)
    print("[전체 조합 성적표] (총수익% 내림차순, ★=현행 설정)")
    print("-" * 100)
    header = f"{'파라미터':<28} {'거래수':>6} {'승률':>8} {'평균수익':>9} {'총수익':>9} {'MDD':>8} {'EV/거래':>12}"
    print(header)
    print("-" * len(header))

    def sort_key(item):
        combo, res = item
        t = res["summary"]["total_return_pct"]
        return t if t is not None else -1e18

    sorted_combos = sorted(all_results.items(), key=sort_key, reverse=True)
    for combo, res in sorted_combos:
        s = res["summary"]
        mark = " ★" if combo == BASELINE else "  "
        print(
            f"{combo_label(*combo):<28} {s['trades']:>6} {fmt(s['win_rate'], '%'):>8} "
            f"{fmt(s['avg_return_pct'], '%'):>9} {fmt(s['total_return_pct'], '%'):>9} "
            f"{fmt(s['mdd_pct'], '%'):>8} {fmt(s['ev_krw'], '원', 0):>12}{mark}"
        )
    print()

    # ──────────────────────────────────────────
    # 출력 4: 국면별 분할표 (상위 5 + 기준선)
    # ──────────────────────────────────────────
    print("-" * 100)
    print("[국면별 분할표] 상위 5개 조합 + 기준선")
    print("-" * 100)
    top5 = [c for c, _ in sorted_combos[:5] if all_results[c]["summary"]["trades"] > 0]
    combos_for_regime = list(dict.fromkeys(top5 + [BASELINE]))
    for combo in combos_for_regime:
        trades = all_results[combo]["trades"]
        mark = " (현행)" if combo == BASELINE else ""
        print(f"\n  {combo_label(*combo)}{mark}")
        for regime_name in ("bull", "bear", "sideways", "unknown"):
            regime_trades = [t for t in trades if t["regime"] == regime_name]
            if not regime_trades and regime_name == "unknown":
                continue
            s = summarize(regime_trades)
            label_ko = {"bull": "상승", "bear": "하락", "sideways": "횡보", "unknown": "미분류(워밍업)"}[regime_name]
            print(
                f"    {label_ko:<12} 거래수={s['trades']:>4}  승률={fmt(s['win_rate'], '%'):>7}  "
                f"평균수익={fmt(s['avg_return_pct'], '%'):>7}  총수익={fmt(s['total_return_pct'], '%'):>8}  "
                f"MDD={fmt(s['mdd_pct'], '%'):>7}"
            )
    print()

    # ──────────────────────────────────────────
    # 출력 5: 안정성 (인접 파라미터 그리드) — 3축 각각 한 축씩 이동
    # ──────────────────────────────────────────
    print("-" * 100)
    print("[안정성 관점] 한 파라미터만 이동, 나머지는 기준선(BB=2%/RSI<40/MA=100) 고정")
    print("-" * 100)

    print("\n  BB 근접 축 이동 (RSI<40, MA=100 고정):")
    for bb_pct in BB_SWEEP:
        combo = (bb_pct, 40, 100)
        s = all_results[combo]["summary"]
        mark = " ★" if combo == BASELINE else ""
        bb_label = "제거" if bb_pct is None else f"{bb_pct*100:.0f}%"
        print(
            f"    BB={bb_label:>4}  거래수={s['trades']:>4}  승률={fmt(s['win_rate'], '%'):>7}  "
            f"평균수익={fmt(s['avg_return_pct'], '%'):>7}  총수익={fmt(s['total_return_pct'], '%'):>8}  "
            f"MDD={fmt(s['mdd_pct'], '%'):>7}{mark}"
        )

    print("\n  RSI 상한 축 이동 (BB=2%, MA=100 고정):")
    for rsi_thresh in RSI_SWEEP:
        combo = (0.02, rsi_thresh, 100)
        s = all_results[combo]["summary"]
        mark = " ★" if combo == BASELINE else ""
        print(
            f"    RSI<{rsi_thresh:>2}  거래수={s['trades']:>4}  승률={fmt(s['win_rate'], '%'):>7}  "
            f"평균수익={fmt(s['avg_return_pct'], '%'):>7}  총수익={fmt(s['total_return_pct'], '%'):>8}  "
            f"MDD={fmt(s['mdd_pct'], '%'):>7}{mark}"
        )

    print("\n  MA 기간 축 이동 (BB=2%, RSI<40 고정):")
    for ma_period in MA_SWEEP:
        combo = (0.02, 40, ma_period)
        s = all_results[combo]["summary"]
        mark = " ★" if combo == BASELINE else ""
        ma_label = "제거" if ma_period is None else str(ma_period)
        print(
            f"    MA={ma_label:>3}  거래수={s['trades']:>4}  승률={fmt(s['win_rate'], '%'):>7}  "
            f"평균수익={fmt(s['avg_return_pct'], '%'):>7}  총수익={fmt(s['total_return_pct'], '%'):>8}  "
            f"MDD={fmt(s['mdd_pct'], '%'):>7}{mark}"
        )

    # 최상위 실거래 조합 주변 그리드 (trades>=5 필터, 과적합 판별용)
    liquid = [(c, r) for c, r in sorted_combos if r["summary"]["trades"] >= 5]
    if liquid:
        best_combo, _ = liquid[0]
        bb0, rsi0, ma0 = best_combo
        print(f"\n  최상위 실거래(>=5건) 조합 {combo_label(*best_combo)} 주변 그리드:")
        for bb_pct in BB_SWEEP:
            combo = (bb_pct, rsi0, ma0)
            s = all_results[combo]["summary"]
            mark = " <-- 최상위" if combo == best_combo else ""
            bb_label = "제거" if bb_pct is None else f"{bb_pct*100:.0f}%"
            print(
                f"    BB={bb_label:>4} (RSI<{rsi0}, MA={ma0})  거래수={s['trades']:>4}  "
                f"승률={fmt(s['win_rate'], '%'):>7}  총수익={fmt(s['total_return_pct'], '%'):>8}{mark}"
            )
    print()

    # ──────────────────────────────────────────
    # 출력 6: 종목별 분포 (기준선 + 최상위 실거래 조합)
    # ──────────────────────────────────────────
    print("-" * 100)
    print("[종목별 분포]")
    print("-" * 100)

    def print_symbol_dist(combo, label):
        trades = all_results[combo]["trades"]
        print(f"\n  {label} {combo_label(*combo)}: 총 {len(trades)}건")
        if not trades:
            print("    (거래 없음)")
            return
        by_symbol = {}
        for t in trades:
            by_symbol.setdefault(t["symbol"], []).append(t["net_return"])
        for sym, rets in sorted(by_symbol.items(), key=lambda kv: -sum(kv[1])):
            n = len(rets)
            total = sum(rets) * 100
            avg = (sum(rets) / n) * 100
            pct_of_all = n / len(trades) * 100
            print(
                f"    {sym}({SYMBOL_NAMES.get(sym, sym):<8}) 거래수={n:>3}({pct_of_all:>5.1f}%)  "
                f"평균={avg:>+7.2f}%  총합={total:>+8.2f}%"
            )

    print_symbol_dist(BASELINE, "[기준선]")
    if liquid:
        print_symbol_dist(liquid[0][0], "[최상위 실거래(>=5건)]")
    print()

    # ──────────────────────────────────────────
    # 출력 7: 손계산 대조용 거래 1건 상세
    # ──────────────────────────────────────────
    print("-" * 100)
    print("[손계산 대조용 거래 상세]")
    print("-" * 100)
    sample_trades = all_results[BASELINE]["trades"]
    sample_label = "기준선(BB=2%/RSI<40/MA=100)"
    if not sample_trades and liquid:
        sample_trades = all_results[liquid[0][0]]["trades"]
        sample_label = f"최상위 실거래 조합 {combo_label(*liquid[0][0])} (기준선 거래 0건이라 대체)"
    if sample_trades:
        t = sample_trades[0]
        entry_date = pd.Timestamp(t["entry_date"]).date()
        exit_date = pd.Timestamp(t["exit_date"]).date()
        eff_entry = t["entry_price"] * (1 + BUY_FEE_RATE)
        eff_exit = t["exit_price"] * (1 - SELL_FEE_RATE - TAX_RATE)
        print(f"  대상: {sample_label}")
        print(f"  종목: {t['symbol']}({SYMBOL_NAMES.get(t['symbol'], t['symbol'])})")
        print(f"  진입일: {entry_date}  진입가(종가): {t['entry_price']:,.0f}")
        print(f"    진입 시점 RSI(14) = {t['entry_rsi']:.4f}")
        print(f"    진입 시점 BB하단(20,2std) = {t['entry_bb_lower']:,.4f}" if t["entry_bb_lower"] is not None and not np.isnan(t["entry_bb_lower"]) else "    진입 시점 BB하단 = N/A")
        if t["entry_bb_lower"] is not None and not np.isnan(t["entry_bb_lower"]) and t["entry_bb_lower"] > 0:
            dist = abs(t["entry_price"] - t["entry_bb_lower"]) / t["entry_bb_lower"] * 100
            print(f"    BB하단과의 괴리율 = {dist:.4f}%")
        if t["entry_ma"] is not None and not np.isnan(t["entry_ma"]):
            print(f"    진입 시점 MA = {t['entry_ma']:,.4f}")
        print(f"  청산일: {exit_date}  청산가(종가): {t['exit_price']:,.0f}  사유: {t['reason']}")
        print(f"  보유일수: {t['holding_days']}")
        print(f"  진입국면: {t['regime']}")
        print(f"  gross_return = ({t['exit_price']:,.0f}/{t['entry_price']:,.0f}) - 1 = {t['gross_return']*100:.4f}%")
        print(f"  유효진입가 = {t['entry_price']:,.0f} * (1+{BUY_FEE_RATE}) = {eff_entry:,.4f}")
        print(f"  유효청산가 = {t['exit_price']:,.0f} * (1-{SELL_FEE_RATE}-{TAX_RATE}) = {eff_exit:,.4f}")
        print(f"  net_return = {eff_exit:,.4f}/{eff_entry:,.4f} - 1 = {t['net_return']*100:.4f}%")
        print(f"  100만원 기준 손익 = {t['net_return']*POSITION_KRW:,.0f}원")
    else:
        print("  (전체 스윕에서도 대조 가능한 거래를 찾지 못함)")
    print()
    print("=" * 100)


if __name__ == "__main__":
    main()
