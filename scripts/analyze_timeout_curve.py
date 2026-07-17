# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/analyze_timeout_curve.py
"""
STRATEGY-REBUILD Phase C - "조기 포기 규칙(dead trade cut)" 후보 검증 스크립트

목적:
    SHORT 포지션이 timeout으로 손실 청산되는 거래를, 보유 초반 N분 시점의
    MFE(최고 favorable pnl%)로 조기에 식별할 수 있는지 데이터로 검증한다.

로그 포맷 조사 결과 (2026-07-17 기준, NAS coinet-phase3):
    1) `archive/logs/trading.log` (+ 일별 로테이션 `trading.log.YYYY-MM-DD`)는
       Python `logging` 모듈이 쓰는 파일이며 타임스탬프가 라인마다 찍힌다.
       단, 여기에는 진입/청산 이벤트(`거래 성공 | BUY|SELL`)만 있고
       PriceWatcher가 10초 간격으로 찍는 [SHORT_EXIT] pnl 하트비트는 **없다**.
       그 이유는 [SHORT_EXIT] 라인들이 `logging`이 아니라 `print()`로 찍히기
       때문이다 (src/strategies/short_track.py의 check_exit()).

    2) [SHORT_EXIT] pnl 하트비트는 컨테이너 stdout에만 존재하며, 이는
       `dump_logs.sh` (매일 23:55 cron)가 `docker logs --since <오늘 00:00>
       <container>` 로 떠서 NAS의 `logs/dumps/phase3_YYYY-MM-DD_nas.txt`에
       저장한다. **이 파일들은 `docker logs -t`가 아니라서 라인 자체에는
       타임스탬프가 전혀 없다.** 유일한 시간 정보는 메인 사이클이 시작할 때
       한 번씩 찍는 배너 `⏰ 시간: YYYY-MM-DD HH:MM:SS` 뿐이고, 이는 PriceWatcher
       10초 tick과는 별개의 스레드/주기라 각 tick에 직접 대응되지 않는다.

    => 대안 (이 스크립트가 실제로 쓰는 방식):
       [SHORT_EXIT] 하트비트는 포지션이 열려있는 동안 매 poll_interval(기본
       10초, SHORT_WATCH_INTERVAL_SEC)마다 정확히 한 번씩 순서대로 찍힌다.
       따라서 "진입 이후 경과 시간"은 실제 wall-clock 타임스탬프 대신
       **해당 세션 내에서 몇 번째 tick인지(0-indexed) × poll_interval** 로
       근사한다. 이는 작업 지시에서 제안한 "진입 이벤트 기준 상대시간" 대안과
       동일한 접근이다.

       추가로, 같은 인자로 `archive/logs/trading.log*` 파일을 함께 넘기면
       (거래 성공 BUY/SELL 라인에는 실타임스탬프가 있으므로) 심볼+진입가로
       매칭해 실제 보유시간/최종pnl/청산사유로 세션 값을 보정한다
       (best-effort, 매칭 실패 시 tick 기반 근사치로 fallback).

    3) [SHORT_EXIT] 각 tick(=check_exit() 1회 호출)은 다음 라인들로 구성된다:
         [SHORT_EXIT] has_position=True
         [SHORT_EXIT] symbol=<SYM> entry=<E> current=<C> pnl=<P>%
         [SHORT_EXIT] breakeven_guard=<bool> trailing=<bool> high=<H>
         [SHORT_EXIT] decision=HOLD reason=no_exit_condition pnl=<P>%
       또는 청산되는 tick의 경우 세 번째 줄 자리에
         [SHORT_EXIT] decision=EXIT reason=<reason> priority=<n>
       이 온다. 이 스크립트는 `symbol=... pnl=...%` 라인과 `decision=EXIT`
       라인만 파싱하며, 다른 라인은 무시한다 (다른 스레드의 로그와 인터리빙
       되어도 안전).

사용법:
    python scripts/analyze_timeout_curve.py <디렉토리 또는 glob 패턴> [옵션]

    <디렉토리 또는 glob>: 로컬에 복사한 로그 파일들의 디렉토리(내부의
    *.log*, *.txt 전부 읽음) 또는 glob 패턴(예: 'tlogs/phase3_2026-07-*.txt').
    trading.log류와 phase3_*_nas.txt류를 섞어서 넣어도 무방하다
    (파일명에서 YYYY-MM-DD를 추출해 시간순 정렬 후 이어붙여 처리).

옵션:
    --interval-sec N   PriceWatcher poll 간격 가정값 (기본 10)
    --n-minutes LIST   MFE 체크포인트 목록, 콤마구분 (기본 30,60,90,120)
    --thresholds LIST  MFE% 임계값 목록, 콤마구분 (기본 0.2,0.3,0.5)
    --tolerance-pct F  trading.log 진입가 매칭 허용오차 %, (기본 1.0)

제약/한계:
    - 읽기 전용, 파일 쓰기 없음, 표준 라이브러리만 사용.
    - tick 기반 경과시간은 근사치다 (poll 간격 지연/에러로 인한 스킵,
      스레드 스케줄링 지연 등은 반영되지 않음). trading.log 매칭이 되면
      실제 보유시간/최종pnl로 대체되어 정확도가 올라간다.
    - trading.log 매칭은 심볼+진입가(허용오차 내) 기준 FIFO 매칭이라,
      동시간대 같은 심볼 재진입이 겹치면 오매칭 가능성이 있다(드묾).
    - 로그 구간 경계에서 시작되거나 끝나는(진입/청산 중 하나가 로그 범위
      밖인) 세션은 INCOMPLETE로 표시하고 집계에서 제외한다.
"""

import argparse
import glob
import os
import re
import sys
from collections import defaultdict

TICK_RE = re.compile(
    r"\[SHORT_EXIT\]\s+symbol=(\S+)\s+entry=([\d,]+)\s+current=([\d,]+)\s+pnl=(-?[\d.]+)%"
)
EXIT_DECISION_RE = re.compile(r"\[SHORT_EXIT\]\s+decision=EXIT\s+reason=(\S+)")
TRADE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*\|\s*INFO\s*\|\s*거래 성공\s*\|\s*"
    r"(BUY|SELL)\s*\|\s*(\S+)\s*\|\s*가격:\s*([\d,]+).*?\[SHORT\]\s*(.+)$"
)
FILENAME_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

DEFAULT_N_MINUTES = [30, 60, 90, 120]
DEFAULT_THRESHOLDS = [0.2, 0.3, 0.5]


def parse_num(s):
    return float(s.replace(",", ""))


def collect_files(target):
    """디렉토리 또는 glob 패턴을 받아 파일 날짜순으로 정렬된 목록 반환."""
    if os.path.isdir(target):
        files = []
        for name in os.listdir(target):
            path = os.path.join(target, name)
            if os.path.isfile(path) and (".log" in name or name.endswith(".txt")):
                files.append(path)
    else:
        files = [p for p in glob.glob(target) if os.path.isfile(p)]

    def sort_key(path):
        m = FILENAME_DATE_RE.search(os.path.basename(path))
        # 날짜 없는 파일(예: 'trading.log', 'debug.log')은 "가장 최근"으로 취급 -> 맨 뒤
        return (0, m.group(1)) if m else (1, os.path.basename(path))

    files.sort(key=sort_key)
    return files


class TickSession:
    """PriceWatcher [SHORT_EXIT] tick들로 재구성한 거래 세션 (근사치)."""

    def __init__(self, symbol, entry_price):
        self.symbol = symbol
        self.entry_price = entry_price
        self.ticks = []  # pnl% 값 리스트 (index = tick 순번)
        self.exit_reason = None  # dump 기준 청산 사유 (decision=EXIT reason=..)
        self.incomplete = False  # decision=EXIT를 못 보고 세션이 끊긴 경우

        # trading.log 매칭 시 채워지는 실측값 (best-effort)
        self.real_hold_min = None
        self.real_final_pnl = None
        self.real_exit_reason = None
        self.real_matched = False

    @property
    def n_ticks(self):
        return len(self.ticks)

    def approx_hold_min(self, interval_sec):
        if self.n_ticks == 0:
            return 0.0
        return (self.n_ticks - 1) * interval_sec / 60.0

    def hold_min(self, interval_sec):
        return self.real_hold_min if self.real_matched else self.approx_hold_min(interval_sec)

    def final_pnl(self):
        if self.real_matched:
            return self.real_final_pnl
        return self.ticks[-1] if self.ticks else None

    def effective_exit_reason(self):
        if self.real_matched and self.real_exit_reason:
            return self.real_exit_reason
        return self.exit_reason or ("incomplete" if self.incomplete else "unknown")

    def mfe_and_pnl_at(self, n_target_min, interval_sec):
        """N분 시점까지의 MFE(최대 pnl%)와, N분 시점(그 직전 tick)의 pnl%.

        세션의 실측/근사 보유시간이 N분 미만이면 (None, None) 반환
        (그 시점까지 관측이 안 됐으므로 판단 불가로 처리).
        """
        hold = self.hold_min(interval_sec)
        if hold < n_target_min or self.n_ticks == 0:
            return None, None
        max_idx = int(n_target_min * 60 / interval_sec)
        idx = min(max_idx, self.n_ticks - 1)
        window = self.ticks[: idx + 1]
        return max(window), self.ticks[idx]


def parse_dump_sessions(all_lines):
    """[SHORT_EXIT] 라인들로부터 세션 목록 재구성 (파일 경계 넘어 이어붙인 라인 순서 기준)."""
    sessions = []
    current = None

    for line in all_lines:
        m = TICK_RE.search(line)
        if m:
            symbol = m.group(1)
            entry = parse_num(m.group(2))
            pnl = float(m.group(4))

            if current is None or current.symbol != symbol or abs(current.entry_price - entry) > 1e-6:
                if current is not None:
                    current.incomplete = True
                    sessions.append(current)
                current = TickSession(symbol, entry)

            current.ticks.append(pnl)
            continue

        m2 = EXIT_DECISION_RE.search(line)
        if m2 and current is not None:
            current.exit_reason = m2.group(1)
            sessions.append(current)
            current = None
            continue

    if current is not None:
        current.incomplete = True
        sessions.append(current)

    return sessions


def parse_trade_events(all_lines):
    """trading.log류에서 실타임스탬프가 있는 BUY/SELL 이벤트 → 심볼별 FIFO 실세션."""
    from datetime import datetime

    pending_buy = defaultdict(lambda: None)
    real_sessions = defaultdict(list)  # symbol -> [ {entry_time, entry_price, exit_time, exit_price, exit_reason} ]

    for line in all_lines:
        m = TRADE_RE.match(line)
        if not m:
            continue
        ts_str, side, symbol, price_str, rest = m.groups()
        ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        price = parse_num(price_str)

        if side == "BUY":
            pending_buy[symbol] = (ts, price)
        else:  # SELL
            buy = pending_buy.get(symbol)
            if buy is None:
                continue  # 로그 범위 밖에서 진입한 포지션의 청산 -> 매칭 불가, 스킵
            entry_ts, entry_price = buy
            hold_min = (ts - entry_ts).total_seconds() / 60.0
            final_pnl = (price - entry_price) / entry_price * 100
            reason = rest.strip().split()[0] if rest.strip() else "unknown"
            real_sessions[symbol].append(
                {
                    "entry_time": entry_ts,
                    "entry_price": entry_price,
                    "exit_time": ts,
                    "hold_min": hold_min,
                    "final_pnl": final_pnl,
                    "exit_reason": reason,
                }
            )
            pending_buy[symbol] = None

    return real_sessions


def match_real_data(sessions, real_sessions, tolerance_pct):
    """dump 기반 세션에 trading.log 실측값을 FIFO + 진입가 허용오차로 매칭."""
    used_idx = defaultdict(set)
    for s in sessions:
        candidates = real_sessions.get(s.symbol, [])
        for i, rs in enumerate(candidates):
            if i in used_idx[s.symbol]:
                continue
            diff_pct = abs(rs["entry_price"] - s.entry_price) / s.entry_price * 100
            if diff_pct <= tolerance_pct:
                s.real_hold_min = rs["hold_min"]
                s.real_final_pnl = rs["final_pnl"]
                s.real_exit_reason = rs["exit_reason"]
                s.real_matched = True
                used_idx[s.symbol].add(i)
                break


def print_trade_table(sessions, n_minutes_list, interval_sec):
    header = ["symbol", "hold_min", "final_pnl%", "exit_reason", "matched"]
    header += [f"MFE@{n}m" for n in n_minutes_list]
    print("=" * 100)
    print("거래별 상세 (tick 기반 근사, trading.log 매칭 시 실측치로 보정)")
    print("=" * 100)
    print(" | ".join(f"{h:>12}" for h in header))
    for s in sessions:
        if s.incomplete and not s.real_matched:
            row = [
                s.symbol,
                f"{s.hold_min(interval_sec):.1f}(~)",
                "N/A",
                "INCOMPLETE",
                "N",
            ]
            row += ["N/A"] * len(n_minutes_list)
            print(" | ".join(f"{c:>12}" for c in row))
            continue

        row = [
            s.symbol,
            f"{s.hold_min(interval_sec):.1f}",
            f"{s.final_pnl():+.3f}",
            s.effective_exit_reason(),
            "Y" if s.real_matched else "N",
        ]
        for n in n_minutes_list:
            mfe, _ = s.mfe_and_pnl_at(n, interval_sec)
            row.append(f"{mfe:+.3f}" if mfe is not None else "N/A")
        print(" | ".join(f"{c:>12}" for c in row))
    print()


def build_matrix(sessions, n_minutes_list, thresholds, interval_sec):
    complete = [s for s in sessions if not s.incomplete or s.real_matched]

    print("=" * 100)
    print("집계 매트릭스: N분 시점 MFE < 임계값 인 거래들의 최종 결과 분포 + 조기청산 순효과")
    print("=" * 100)

    for n in n_minutes_list:
        for th in thresholds:
            candidates = []
            for s in complete:
                mfe, pnl_at_n = s.mfe_and_pnl_at(n, interval_sec)
                if mfe is None:
                    continue
                if mfe < th:
                    candidates.append((s, pnl_at_n))

            n_cand = len(candidates)
            print(f"\n--- N={n}분, MFE threshold={th}% ---")
            if n_cand == 0:
                print("  후보 거래 없음 (해당 조건을 만족하는 N분 이상 보유 세션이 없음)")
                continue

            reason_counts = defaultdict(int)
            timeout_loss = 0
            final_pnls = []
            loss_avoided_sum = 0.0
            gain_forgone_sum = 0.0
            loss_avoided_cnt = 0
            gain_forgone_cnt = 0

            for s, pnl_at_n in candidates:
                reason = s.effective_exit_reason()
                final_pnl = s.final_pnl()
                reason_counts[reason] += 1
                final_pnls.append(final_pnl)
                if reason == "timeout" and final_pnl < 0:
                    timeout_loss += 1

                diff = pnl_at_n - final_pnl
                if diff > 0:
                    loss_avoided_sum += diff
                    loss_avoided_cnt += 1
                elif diff < 0:
                    gain_forgone_sum += -diff
                    gain_forgone_cnt += 1

            avg_final_pnl = sum(final_pnls) / len(final_pnls)
            net_effect = loss_avoided_sum - gain_forgone_sum

            print(f"  후보 수: {n_cand}")
            print(f"  timeout+손실로 종료된 비율: {timeout_loss}/{n_cand} ({timeout_loss / n_cand * 100:.1f}%)")
            print(f"  청산사유 분포: " + ", ".join(f"{k}={v}" for k, v in sorted(reason_counts.items(), key=lambda x: -x[1])))
            print(f"  후보군 평균 최종 pnl%: {avg_final_pnl:+.3f}%")
            print(
                f"  조기청산(N분 시점 컷) 시뮬레이션: "
                f"손실 아낀 거래 {loss_avoided_cnt}건 (합 {loss_avoided_sum:+.3f}%p) / "
                f"이익 놓친 거래 {gain_forgone_cnt}건 (합 -{gain_forgone_sum:.3f}%p)"
            )
            print(f"  순효과(양수=이득): {net_effect:+.3f}%p")


def main():
    parser = argparse.ArgumentParser(
        description="SHORT timeout dead-trade-cut 후보 임계값 검증 (STRATEGY-REBUILD Phase C)"
    )
    parser.add_argument("target", help="로그 파일이 있는 디렉토리 또는 glob 패턴")
    parser.add_argument("--interval-sec", type=float, default=10.0, help="PriceWatcher poll 간격 가정값 (기본 10)")
    parser.add_argument("--n-minutes", type=str, default="30,60,90,120", help="MFE 체크포인트(분), 콤마구분")
    parser.add_argument("--thresholds", type=str, default="0.2,0.3,0.5", help="MFE%% 임계값, 콤마구분")
    parser.add_argument("--tolerance-pct", type=float, default=1.0, help="trading.log 진입가 매칭 허용오차 %%")
    args = parser.parse_args()

    n_minutes_list = [float(x) for x in args.n_minutes.split(",") if x.strip()]
    thresholds = [float(x) for x in args.thresholds.split(",") if x.strip()]

    files = collect_files(args.target)
    if not files:
        print(f"오류: '{args.target}' 에서 읽을 파일을 찾지 못함", file=sys.stderr)
        sys.exit(1)

    print(f"입력 파일 ({len(files)}개, 시간순):")
    for f in files:
        print(f"  - {f}")
    print()

    all_lines = []
    for f in files:
        try:
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                all_lines.extend(fh.readlines())
        except OSError as e:
            print(f"경고: {f} 읽기 실패 ({e})", file=sys.stderr)

    sessions = parse_dump_sessions(all_lines)
    real_sessions = parse_trade_events(all_lines)
    match_real_data(sessions, real_sessions, args.tolerance_pct)

    n_matched = sum(1 for s in sessions if s.real_matched)
    n_incomplete = sum(1 for s in sessions if s.incomplete and not s.real_matched)
    print(
        f"세션 재구성 결과: 총 {len(sessions)}건 "
        f"(trading.log 매칭 {n_matched}건, incomplete {n_incomplete}건)"
    )
    print()

    if not sessions:
        print("경고: [SHORT_EXIT] tick을 찾지 못함. 입력 파일이 stdout dump(phase3_*.txt)가 맞는지 확인할 것.")
        return

    print_trade_table(sessions, n_minutes_list, args.interval_sec)
    build_matrix(sessions, n_minutes_list, thresholds, args.interval_sec)


if __name__ == "__main__":
    main()
