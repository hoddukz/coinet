# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/analyze_entry_freshness.py

"""
STRATEGY-REBUILD Phase C - 후보 (3) "무장 대기 진입(armed-wait entry)" 채택 근거 검증

목적:
    SHORT 진입이 30분 사이클 경계에서만 일어나 "식은 신호"에 진입하는 비용
    (신선도 세금)을 과거 거래 + 1분봉 데이터로 측정한다. 진입가가 진입 직전
    30분 창의 최적가(최저 low) 대비 얼마나 비쌌는지를 계산하고, 신선하게(낮은
    프리미엄) 진입한 거래가 실제로 더 잘됐는지 교차분석한다.

사용법:
    python scripts/analyze_entry_freshness.py <position_history.json 경로> [옵션]

옵션:
    --min-entry-time ISO   이 시각 이후 진입한 거래만 포함 (기본 2026-05-27)
    --window-min N         진입 직전 창 크기(분) (기본 30)
    --sleep-sec F          pyupbit 호출 간 sleep (기본 0.15)
    --verify-symbol SYM    수기 대조용으로 해당 심볼의 첫 거래 원본 캔들을 덤프

데이터 원본 (NAS, 로컬 복사 필요 - 이 스크립트는 로컬 복사본 경로를 인자로 받는다):
    ssh vpn_hodduk "cat /volume2/data1/my_project/coinet-phase3/archive/db/position_history.json" \
        > <로컬경로>

필터 (position_history.json records):
    - track == "SHORT"
    - exit_reason 가 "closed_" 로 시작하지 않음 (컨테이너 재시작 시 생기는 유령 레코드 제외)
    - market != "kis" (KIS 주식 거래 제외 - 이 프로젝트는 거래소 무관 설계이나
      이 스크립트는 업비트 1분봉으로만 검증하므로 kis 레코드는 애초에 대상 아님)
    - entry_time >= --min-entry-time

시각대 처리 (중요):
    position_history.json의 entry_time은 "컨테이너 시스템 시각" 이며, 이는
    UTC-naive 문자열이다 (NAS 호스트 자체는 KST 이지만, `docker exec coinet-phase3
    date` 확인 결과 컨테이너 내부는 UTC로 동작 - 2026-07-17 확인).
    pyupbit.get_ohlcv()의 to= 파라미터는 문자열 그대로 업비트 공개 API에 전달되고
    업비트는 타임존 표기가 없는 문자열을 UTC로 해석한다. 따라서 entry_time 문자열은
    변환 없이 그대로 to= 값으로 쓸 수 있다.
    다만 pyupbit가 반환하는 DataFrame의 인덱스는 응답의 candle_date_time_kst
    필드를 그대로 쓰므로 항상 KST(UTC+9) 라벨이 붙는다. 이 스크립트는 인덱스에서
    9시간을 빼 entry_time과 동일한 (UTC-naive) 기준으로 정렬한 뒤 비교한다.
    (검증: to="2026-05-27 00:17:53"으로 조회 시 반환 인덱스 마지막 값이
    "2026-05-27 09:17:00" KST 였고, 9시간을 빼면 "2026-05-27 00:17:00" UTC로
    to의 분 단위와 정확히 일치함을 확인했다.)

윈도우 정의:
    entry_time 직전에 "닫힌" window_min개의 1분봉. entry가 발생한 분(진행 중이던
    캔들)은 창에서 제외한다 - 그 캔들은 진입 시점 이후의 가격 변동도 포함할 수
    있어 "진입 직전 신호"로 보기 부적절하기 때문. 즉 창 = [entry_minute - N분,
    entry_minute - 1분] 의 N개 완결 캔들.

지표 (거래별):
    premium_vs_low  = (entry_price - 창내 최저 low) / 최저 low * 100
                       (창 최적가 대비 얼마나 비싸게 샀나 - 상한 추정치. SHORT는
                       비쌀 때 진입해야 유리하므로, 이 값이 클수록 "신선하지 않은"
                       진입이 아니라 오히려 진입가 자체는 유리했다는 뜻이 아니라
                       단순히 창 최저가 대비 괴리를 보는 지표임에 유의 - 작업
                       명세서 정의를 그대로 따름)
    premium_vs_open = (entry_price - 창 시작가) / 창 시작가 * 100
                       (창이 시작된 이후 가격이 얼마나 이미 움직였는지)
    low_minutes_before_entry = 창 내 최저 low가 찍힌 캔들이 entry_time 몇 분
                       전이었는지 (동률이면 시간상 더 이른 캔들 채택 - pandas
                       idxmin 기본 동작)

집계:
    - 지표별 분포 (평균/중앙값/사분위)
    - premium_vs_low 기준 3분위(tercile) 그룹별 최종 pnl%/MFE%/승률 비교
    - "신선도 세금" 총량 추정치 = premium_vs_low 중앙값 * 거래 수 (해석 주의)

한계:
    - entry_price는 실제 체결가, 1분봉 open/low는 그 시점 시세의 근사치이므로
      완전히 같은 기준이 아니다 (호가 스프레드/슬리피지 미반영).
    - mfe_pct 필드는 2026-07-05 이후 거래부터 기록되기 시작했다 (그 이전 거래는
      MFE 비교에서 N/A 처리, 별도 카운트로 명시).
    - 1분봉 자체가 30분 이내 급변을 다 담지 못할 수 있음 (분 내 저점/고점 순간
      스파이크는 근접치).
    - 읽기 전용, 파일 쓰기 없음.
"""

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timedelta

import pyupbit


def load_trades(path, min_entry_time):
    """position_history.json 로드 후 SHORT/실거래/기간 필터 적용."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    records = data.get("records", [])
    trades = []
    for r in records:
        if r.get("track") != "SHORT":
            continue
        exit_reason = str(r.get("exit_reason", ""))
        if exit_reason.startswith("closed_"):
            continue
        if r.get("market") == "kis":
            continue
        entry_time = datetime.fromisoformat(r["entry_time"])
        if entry_time < min_entry_time:
            continue
        trades.append(r)

    trades.sort(key=lambda r: r["entry_time"])
    return trades


def fetch_pre_entry_window(symbol, entry_dt, window_min, cache, sleep_sec):
    """entry_dt 직전 닫힌 window_min개의 1분봉을 UTC-naive 인덱스로 정렬해 반환.

    캐시 키는 (symbol, entry_minute_floor) - 같은 심볼이 같은 분에 재진입하는
    경우(드묾)만 캐시 히트가 나고, 그 외에는 사실상 매 거래 1회 호출된다.
    """
    entry_minute_floor = entry_dt.replace(second=0, microsecond=0)
    cache_key = (symbol, entry_minute_floor)
    if cache_key in cache:
        return cache[cache_key]

    # 업비트 candles API의 to= 는 "candle_start < to" (strict) 로 필터링된다
    # (실측 확인: to="00:17:00" -> 마지막 캔들 00:16:00 반환, to="00:17:01" ->
    # 마지막 캔들 00:17:00 반환). 따라서 to=entry_minute_floor(초=00) 를 그대로
    # 쓰면 entry가 발생한 분(진행 중이던 캔들)은 제외되고, 그 직전 분까지의
    # "닫힌" 캔들만 정확히 window_min개 반환된다.
    to_str = entry_minute_floor.strftime("%Y-%m-%d %H:%M:%S")

    df = None
    try:
        df = pyupbit.get_ohlcv(symbol, interval="minute1", to=to_str, count=window_min)
    except Exception as e:
        print(f"경고: {symbol} @ {to_str} 조회 예외: {e}", file=sys.stderr)
    time.sleep(sleep_sec)

    if df is None or df.empty:
        cache[cache_key] = None
        return None

    df = df.copy()
    df.index = df.index - timedelta(hours=9)  # KST 라벨 -> entry_time과 동일한 UTC-naive 기준
    cache[cache_key] = df
    return df


def score_trade(trade, window_min, cache, sleep_sec):
    """거래 1건에 신선도 지표를 계산해 딕셔너리로 반환. 조회 실패 시 scorable=False."""
    symbol = trade["symbol"]
    entry_dt = datetime.fromisoformat(trade["entry_time"])
    entry_price = trade["entry_price"]

    df = fetch_pre_entry_window(symbol, entry_dt, window_min, cache, sleep_sec)

    result = {
        "symbol": symbol,
        "entry_time": trade["entry_time"],
        "entry_price": entry_price,
        "exit_reason": trade.get("exit_reason"),
        "pnl_pct": trade.get("pnl_pct"),
        "mfe_pct": trade.get("mfe_pct"),
        "scorable": False,
    }

    if df is None or len(df) < window_min:
        result["n_candles"] = 0 if df is None else len(df)
        return result

    window_low = df["low"].min()
    window_open = df["open"].iloc[0]
    low_time = df["low"].idxmin()
    low_minutes_before_entry = (entry_dt - low_time).total_seconds() / 60.0

    result.update(
        {
            "scorable": True,
            "n_candles": len(df),
            "window_low": float(window_low),
            "window_open": float(window_open),
            "premium_vs_low": (entry_price - window_low) / window_low * 100.0,
            "premium_vs_open": (entry_price - window_open) / window_open * 100.0,
            "low_minutes_before_entry": low_minutes_before_entry,
        }
    )
    return result


def describe(values, label):
    """평균/중앙값/사분위 출력."""
    values = sorted(values)
    n = len(values)
    if n == 0:
        print(f"  {label}: 데이터 없음")
        return
    mean_v = statistics.mean(values)
    median_v = statistics.median(values)
    if n >= 4:
        q1, q2, q3 = statistics.quantiles(values, n=4)
    else:
        q1 = q2 = q3 = median_v
    print(
        f"  {label}: n={n} 평균={mean_v:+.3f} 중앙값={median_v:+.3f} "
        f"Q1={q1:+.3f} Q3={q3:+.3f} min={values[0]:+.3f} max={values[-1]:+.3f}"
    )


def win_rate(pnls):
    pnls = [p for p in pnls if p is not None]
    if not pnls:
        return None
    wins = sum(1 for p in pnls if p > 0)
    return wins / len(pnls) * 100.0


def print_trade_table(scored):
    print("=" * 130)
    print("거래별 상세")
    print("=" * 130)
    header = [
        "symbol", "entry_time", "entry_price", "exit_reason", "pnl%", "mfe%",
        "premium_vs_low%", "premium_vs_open%", "low_min_before",
    ]
    print(" | ".join(f"{h:>15}" for h in header))
    for s in scored:
        if not s["scorable"]:
            row = [
                s["symbol"], s["entry_time"][:19], f"{s['entry_price']:.4g}",
                s["exit_reason"] or "N/A",
                f"{s['pnl_pct']:+.3f}" if s["pnl_pct"] is not None else "N/A",
                f"{s['mfe_pct']:+.3f}" if s.get("mfe_pct") is not None else "N/A",
                "UNSCORABLE", "UNSCORABLE", "UNSCORABLE",
            ]
        else:
            row = [
                s["symbol"], s["entry_time"][:19], f"{s['entry_price']:.4g}",
                s["exit_reason"] or "N/A",
                f"{s['pnl_pct']:+.3f}" if s["pnl_pct"] is not None else "N/A",
                f"{s['mfe_pct']:+.3f}" if s.get("mfe_pct") is not None else "N/A",
                f"{s['premium_vs_low']:+.4f}",
                f"{s['premium_vs_open']:+.4f}",
                f"{s['low_minutes_before_entry']:.1f}",
            ]
        print(" | ".join(f"{c:>15}" for c in row))
    print()


def print_distribution_report(scorable):
    print("=" * 130)
    print("지표별 분포")
    print("=" * 130)
    describe([s["premium_vs_low"] for s in scorable], "premium_vs_low%")
    describe([s["premium_vs_open"] for s in scorable], "premium_vs_open%")
    describe([s["low_minutes_before_entry"] for s in scorable], "low_minutes_before_entry(분)")
    print()


def print_tercile_report(scorable):
    print("=" * 130)
    print("핵심 교차분석: premium_vs_low 3분위 그룹별 최종 pnl%/MFE%/승률")
    print("(신선하게(낮은 프리미엄) 진입한 거래가 실제로 더 잘됐는가?)")
    print("=" * 130)

    ordered = sorted(scorable, key=lambda s: s["premium_vs_low"])
    n = len(ordered)
    if n < 3:
        print("  거래 수 부족 (n<3) - 3분위 분석 생략")
        print()
        return

    size = n // 3
    remainder = n % 3
    groups = []
    idx = 0
    for i in range(3):
        group_size = size + (1 if i < remainder else 0)
        groups.append(ordered[idx: idx + group_size])
        idx += group_size

    labels = ["T1 (신선/저프리미엄)", "T2 (중간)", "T3 (식음/고프리미엄)"]
    for label, group in zip(labels, groups):
        premiums = [g["premium_vs_low"] for g in group]
        pnls = [g["pnl_pct"] for g in group if g["pnl_pct"] is not None]
        mfes = [g["mfe_pct"] for g in group if g.get("mfe_pct") is not None]
        wr = win_rate(pnls)
        print(f"\n--- {label}: n={len(group)}, premium_vs_low 범위 [{min(premiums):+.3f}%, {max(premiums):+.3f}%] ---")
        print(f"  premium_vs_low 평균: {statistics.mean(premiums):+.4f}%")
        if pnls:
            print(f"  최종 pnl% 평균: {statistics.mean(pnls):+.4f}%  중앙값: {statistics.median(pnls):+.4f}%")
        else:
            print("  최종 pnl%: 데이터 없음")
        print(f"  승률(pnl%>0): {f'{wr:.1f}%' if wr is not None else 'N/A'}")
        if mfes:
            print(f"  MFE% 평균: {statistics.mean(mfes):+.4f}% (n={len(mfes)}, mfe_pct 필드 존재 거래만)")
        else:
            print("  MFE%: 데이터 없음 (해당 그룹 거래는 모두 2026-07-05 이전 - mfe_pct 미기록)")
    print()


def print_freshness_tax_estimate(scorable):
    print("=" * 130)
    print("신선도 세금 총량 추정")
    print("=" * 130)
    premiums = [s["premium_vs_low"] for s in scorable]
    median_premium = statistics.median(premiums)
    n = len(scorable)
    total = median_premium * n
    print(f"  premium_vs_low 중앙값 = {median_premium:+.4f}%, 거래 수 = {n}")
    print(f"  추정 총량 = 중앙값 * 거래 수 = {total:+.4f} (단위: %p 합계, 금액 아님)")
    print(
        "  [해석 주의] 이 값은 '거래당 평균 프리미엄 * 건수'의 단순 합으로, 실제 손익에\n"
        "  직접 더해지는 비용이 아니다. premium_vs_low는 진입가와 창 내 이론적 최적가의\n"
        "  괴리를 볼 뿐, 그 차이가 그대로 pnl%에 전가된다는 보장은 없다 (SHORT 특성상\n"
        "  진입가가 창 저점보다 높다고 해서 반드시 나쁜 진입이라 할 수 없음 - tercile\n"
        "  교차분석의 pnl%/승률 비교가 이 값의 실질적 의미를 판단하는 근거가 되어야 한다).\n"
        "  또한 unscorable 거래는 이 추정에서 제외되어 과소/과대 추정 가능성이 있다."
    )
    print()


def dump_verify_window(scored, symbol):
    """수기 대조용: 지정 심볼의 첫 거래 원본 창 데이터를 통째로 출력."""
    for s in scored:
        if s["symbol"] == symbol:
            print("=" * 130)
            print(f"수기 대조용 덤프: {symbol} (entry_time={s['entry_time']}, entry_price={s['entry_price']})")
            print("=" * 130)
            print(json.dumps(s, indent=2, ensure_ascii=False, default=str))
            print()
            return
    print(f"경고: --verify-symbol {symbol} 에 해당하는 거래를 찾지 못함", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(
        description="SHORT 진입 신선도 세금 측정 (STRATEGY-REBUILD Phase C 후보 (3) 검증)"
    )
    parser.add_argument("position_history_path", help="로컬에 복사한 position_history.json 경로")
    parser.add_argument("--min-entry-time", type=str, default="2026-05-27T00:00:00", help="이 시각 이후 진입 거래만 포함 (ISO)")
    parser.add_argument("--window-min", type=int, default=30, help="진입 직전 창 크기(분, 기본 30)")
    parser.add_argument("--sleep-sec", type=float, default=0.15, help="pyupbit 호출 간 sleep (기본 0.15)")
    parser.add_argument("--verify-symbol", type=str, default=None, help="수기 대조용 원본 창 데이터 덤프할 심볼")
    args = parser.parse_args()

    min_entry_time = datetime.fromisoformat(args.min_entry_time)

    trades = load_trades(args.position_history_path, min_entry_time)
    print(f"필터 결과: {len(trades)}건 (track=SHORT, exit_reason not closed_*, market!=kis, entry_time>={args.min_entry_time})")
    print()

    cache = {}
    scored = []
    for i, trade in enumerate(trades, 1):
        s = score_trade(trade, args.window_min, cache, args.sleep_sec)
        scored.append(s)
        if i % 20 == 0 or i == len(trades):
            print(f"  진행: {i}/{len(trades)}", file=sys.stderr)

    scorable = [s for s in scored if s["scorable"]]
    unscorable = [s for s in scored if not s["scorable"]]
    print(f"조회 결과: scorable={len(scorable)}건, unscorable={len(unscorable)}건")
    if unscorable:
        print("  unscorable 거래 목록:")
        for s in unscorable:
            print(f"    - {s['symbol']} @ {s['entry_time']} (n_candles={s.get('n_candles', 0)})")
    print()

    print_trade_table(scored)

    if scorable:
        print_distribution_report(scorable)
        print_tercile_report(scorable)
        print_freshness_tax_estimate(scorable)
    else:
        print("scorable 거래가 없어 분포/교차분석/세금추정을 생략함")

    if args.verify_symbol:
        dump_verify_window(scored, args.verify_symbol)


if __name__ == "__main__":
    main()
