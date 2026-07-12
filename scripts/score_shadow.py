# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/score_shadow.py

"""
AI 섀도 비교 채점 스크립트

`archive/db/ai_shadow_log.jsonl`에 기록된 PRIMARY(Groq 등)와 SHADOW(gpt-5.4 등)
모델의 판단을 실제 가격 흐름(pyupbit minute60 캔들)과 비교해 방향 적중률을
계산한다. 파일을 쓰지 않는 읽기 + 표준출력 전용 스크립트다.

레코드 형식 (1줄당 1 JSON):
    {"ts": 1783836307.58, "symbol": "KRW-T", "price": 7.65,
     "primary_model": "Groq", "primary_action": "BUY", "primary_confidence": 0.8,
     "shadow_model": "gpt-5.4", "shadow_action": "HOLD", "shadow_confidence": 0.92}

사용법:
    python scripts/score_shadow.py archive/db/ai_shadow_log.jsonl
    python scripts/score_shadow.py archive/db/ai_shadow_log.jsonl --windows 1,4 --min-move 0.1
"""

import sys
import os
import json
import time
import argparse
from datetime import datetime, timedelta, timezone
from collections import defaultdict, Counter

import pyupbit

KST = timezone(timedelta(hours=9))

SLEEP_BETWEEN_CALLS = 0.2  # pyupbit rate limit 배려
FETCH_BUFFER_HOURS = 5     # 필요 구간보다 넉넉하게 가져오기 위한 여유 캔들 수
LOOKUP_TOLERANCE_HOURS = 1  # 정확한 시각의 캔들이 없을 때 허용할 오차


# ---------------------------------------------------------------------------
# 데이터 로드 / 분류
# ---------------------------------------------------------------------------

def load_records(path: str) -> list:
    """jsonl 파일을 읽어 레코드 리스트로 반환한다. 파싱 실패 라인은 건너뛰고 경고 출력."""
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"[WARN] line {lineno} 파싱 실패, 건너뜀: {e}", file=sys.stderr)
    return records


def is_shadow_error(rec: dict) -> bool:
    """2026-07-12 수정 전 섀도 실패 시 남던 폴백 레코드(confidence=0.0, HOLD)인지 판별."""
    return rec.get("shadow_confidence") == 0.0 and rec.get("shadow_action") == "HOLD"


# ---------------------------------------------------------------------------
# 가격 조회 (심볼당 1회 호출 + 캐시)
# ---------------------------------------------------------------------------

def kst_floor_hour(epoch_ts: float) -> datetime:
    """epoch(초) -> 해당 시각이 속한 60분봉의 시작 시각(KST, naive)."""
    dt_utc = datetime.fromtimestamp(epoch_ts, tz=timezone.utc).replace(tzinfo=None)
    dt_kst = dt_utc + timedelta(hours=9)
    return dt_kst.replace(minute=0, second=0, microsecond=0)


def fetch_ohlcv_range(symbol: str, min_target_ts: float, max_target_ts: float):
    """
    symbol에 대해 [min_target_ts, max_target_ts] 구간을 커버하는 minute60 캔들을
    pyupbit 호출 1회로 가져온다. 실패 시 None 반환.
    """
    hours_range = (max_target_ts - min_target_ts) / 3600.0
    count = int(hours_range) + FETCH_BUFFER_HOURS
    count = max(count, 2)

    # get_ohlcv의 to는 UTC 기준 exclusive 경계이므로 max_target보다 여유있게 뒤로 잡는다.
    to_dt_utc = datetime.fromtimestamp(max_target_ts, tz=timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
    to_str = to_dt_utc.strftime("%Y-%m-%d %H:%M:%S")

    try:
        df = pyupbit.get_ohlcv(symbol, interval="minute60", count=count, to=to_str)
    except Exception as e:
        print(f"[WARN] {symbol} 캔들 조회 예외: {e}", file=sys.stderr)
        return None
    finally:
        time.sleep(SLEEP_BETWEEN_CALLS)

    if df is None or df.empty:
        print(f"[WARN] {symbol} 캔들 조회 실패 (상장폐지/조회불가 가능)", file=sys.stderr)
        return None
    return df


def get_price_at(df, epoch_ts: float):
    """df(minute60 캔들, KST naive index)에서 epoch_ts 시각에 해당하는 종가를 찾는다."""
    if df is None or df.empty:
        return None

    target = kst_floor_hour(epoch_ts)

    if target in df.index:
        return float(df.loc[target, "close"])

    # 정확히 일치하는 캔들이 없으면 허용 오차 내에서 가장 가까운 캔들을 사용
    best_diff = None
    best_close = None
    for idx, row in df.iterrows():
        diff = abs((idx.to_pydatetime() - target).total_seconds())
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_close = float(row["close"])

    if best_diff is not None and best_diff <= LOOKUP_TOLERANCE_HOURS * 3600:
        return best_close
    return None


# ---------------------------------------------------------------------------
# 채점
# ---------------------------------------------------------------------------

def action_hit(action: str, return_pct: float, min_move: float) -> bool:
    """BUY/SELL 방향 적중 여부. HOLD는 호출측에서 별도 처리."""
    if action == "BUY":
        return return_pct > min_move
    if action == "SELL":
        return return_pct < -min_move
    return False


def score(records: list, windows: list, min_move: float):
    """
    레코드를 채점해 (scored_entries, disagreements, summary) 를 반환한다.

    scored_entries: [{symbol, ts, window, entry_price, exit_price, return_pct,
                       primary_action, primary_confidence, shadow_action, shadow_confidence}]
    disagreements: [{symbol, ts, primary_action, shadow_action,
                      windows: {w: {"status": ..., "return_pct": ..., "winner": ...}}}]
    summary: {"total": n, "shadow_error": n, "scored": {w: n}, "pending": {w: n}, "unscorable": {w: n}}
    """
    now = time.time()

    valid_records = []
    shadow_error_count = 0
    for rec in records:
        if is_shadow_error(rec):
            shadow_error_count += 1
            continue
        valid_records.append(rec)

    # 1) 심볼별로 필요한(=pending 아닌) target 시각 수집
    symbol_targets = defaultdict(set)
    status_map = {}  # (rec_index, window) -> "pending" | None(아직 미정)

    for i, rec in enumerate(valid_records):
        ts = rec.get("ts")
        symbol = rec.get("symbol")
        for w in windows:
            target_ts = ts + w * 3600
            if now < target_ts:
                status_map[(i, w)] = "pending"
            else:
                status_map[(i, w)] = None
                symbol_targets[symbol].add(target_ts)

    # 2) 심볼별 캔들 조회 (심볼당 1회)
    df_cache = {}
    for symbol, targets in symbol_targets.items():
        df_cache[symbol] = fetch_ohlcv_range(symbol, min(targets), max(targets))

    # 3) 채점
    scored_entries = []
    scored_lookup = {}  # (rec_index, window) -> entry dict
    pending_count = Counter()
    unscorable_count = Counter()
    scored_count = Counter()

    for i, rec in enumerate(valid_records):
        ts = rec.get("ts")
        symbol = rec.get("symbol")
        entry_price = rec.get("price")

        for w in windows:
            if status_map[(i, w)] == "pending":
                pending_count[w] += 1
                continue

            target_ts = ts + w * 3600
            df = df_cache.get(symbol)
            exit_price = get_price_at(df, target_ts)

            if exit_price is None or not entry_price or entry_price <= 0:
                unscorable_count[w] += 1
                continue

            return_pct = (exit_price - entry_price) / entry_price * 100.0
            entry = {
                "symbol": symbol,
                "ts": ts,
                "window": w,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "return_pct": return_pct,
                "primary_model": rec.get("primary_model"),
                "primary_action": rec.get("primary_action"),
                "primary_confidence": rec.get("primary_confidence"),
                "shadow_model": rec.get("shadow_model"),
                "shadow_action": rec.get("shadow_action"),
                "shadow_confidence": rec.get("shadow_confidence"),
            }
            scored_entries.append(entry)
            scored_lookup[(i, w)] = entry
            scored_count[w] += 1

    # 4) 의견 불일치 테이블
    disagreements = []
    for i, rec in enumerate(valid_records):
        primary_action = rec.get("primary_action")
        shadow_action = rec.get("shadow_action")
        if primary_action == shadow_action:
            continue

        row = {
            "symbol": rec.get("symbol"),
            "ts": rec.get("ts"),
            "primary_model": rec.get("primary_model"),
            "primary_action": primary_action,
            "shadow_model": rec.get("shadow_model"),
            "shadow_action": shadow_action,
            "windows": {},
        }
        for w in windows:
            st = status_map[(i, w)]
            if st == "pending":
                row["windows"][w] = {"status": "pending"}
                continue
            entry = scored_lookup.get((i, w))
            if entry is None:
                row["windows"][w] = {"status": "unscorable"}
                continue

            primary_correct = action_hit(primary_action, entry["return_pct"], min_move)
            shadow_correct = action_hit(shadow_action, entry["return_pct"], min_move)
            # HOLD는 "정체(min_move 이내)"일 때만 정답으로 취급 (불일치 테이블 승자 판정용)
            if primary_action == "HOLD":
                primary_correct = abs(entry["return_pct"]) <= min_move
            if shadow_action == "HOLD":
                shadow_correct = abs(entry["return_pct"]) <= min_move

            if primary_correct and shadow_correct:
                winner = "둘다"
            elif primary_correct:
                winner = rec.get("primary_model") or "primary"
            elif shadow_correct:
                winner = rec.get("shadow_model") or "shadow"
            else:
                winner = "둘다 오답"

            row["windows"][w] = {
                "status": "scored",
                "return_pct": entry["return_pct"],
                "winner": winner,
            }
        disagreements.append(row)

    summary = {
        "total": len(records),
        "shadow_error": shadow_error_count,
        "scored": dict(scored_count),
        "pending": dict(pending_count),
        "unscorable": dict(unscorable_count),
    }

    return scored_entries, disagreements, summary


# ---------------------------------------------------------------------------
# 출력
# ---------------------------------------------------------------------------

def print_header(title: str):
    print()
    print("=" * 78)
    print(f"  {title}")
    print("=" * 78)


def fmt_ts(epoch_ts: float) -> str:
    return datetime.fromtimestamp(epoch_ts, tz=KST).strftime("%Y-%m-%d %H:%M:%S KST")


def resolve_model_labels(records: list) -> list:
    """레코드 전체에서 primary/shadow 모델명을 뽑아낸다 (scored 여부와 무관하게 항상 표시용)."""
    models = []
    for prefix, label_key in (("primary", "primary_model"), ("shadow", "shadow_model")):
        names = [r[label_key] for r in records if r.get(label_key)]
        label = Counter(names).most_common(1)[0][0] if names else prefix
        models.append((prefix, label))
    return models


def print_accuracy_table(scored_entries: list, windows: list, min_move: float, models: list):
    print_header("모델별 x 시간창별 방향 적중률")

    header = f"{'모델':<12}{'시간창':<8}{'표본수':>8}{'적중':>8}{'적중률':>10}"
    print(header)
    print("-" * len(header))

    for prefix, label in models:
        for w in windows:
            subset = [e for e in scored_entries if e["window"] == w and e[f"{prefix}_action"] in ("BUY", "SELL")]
            hits = sum(1 for e in subset if action_hit(e[f"{prefix}_action"], e["return_pct"], min_move))
            n = len(subset)
            rate = f"{hits/n*100:.1f}%" if n else "N/A"
            print(f"{label:<12}{str(w)+'h':<8}{n:>8}{hits:>8}{rate:>10}")


def print_hold_stats(scored_entries: list, windows: list, min_move: float, models: list):
    print_header("HOLD 통계 (모델별)")

    header = f"{'모델':<12}{'시간창':<8}{'HOLD수':>8}{'평균수익률':>12}{'놓친기회비율':>14}"
    print(header)
    print("-" * len(header))

    for prefix, label in models:
        for w in windows:
            holds = [e for e in scored_entries if e["window"] == w and e[f"{prefix}_action"] == "HOLD"]
            n = len(holds)
            if n == 0:
                print(f"{label:<12}{str(w)+'h':<8}{0:>8}{'N/A':>12}{'N/A':>14}")
                continue
            avg_return = sum(e["return_pct"] for e in holds) / n
            missed = sum(1 for e in holds if e["return_pct"] > min_move)
            missed_ratio = missed / n * 100
            print(f"{label:<12}{str(w)+'h':<8}{n:>8}{avg_return:>11.2f}%{missed_ratio:>13.1f}%")


def print_disagreements(disagreements: list, windows: list):
    print_header("의견 불일치 (Primary vs Shadow action 상이)")

    if not disagreements:
        print("불일치 레코드 없음")
        return

    win_cols = "".join(f"{('W'+str(w)+'h_수익률'):>14}{('W'+str(w)+'h_승자'):>16}" for w in windows)
    header = f"{'심볼':<12}{'판단시각(KST)':<22}{'Primary':<10}{'Shadow':<10}{win_cols}"
    print(header)
    print("-" * len(header))

    for row in disagreements:
        line = f"{row['symbol']:<12}{fmt_ts(row['ts']):<22}{row['primary_action']:<10}{row['shadow_action']:<10}"
        for w in windows:
            info = row["windows"][w]
            if info["status"] == "pending":
                line += f"{'pending':>14}{'-':>16}"
            elif info["status"] == "unscorable":
                line += f"{'unscorable':>14}{'-':>16}"
            else:
                line += f"{info['return_pct']:>13.2f}%{info['winner']:>16}"
        print(line)


def print_summary(summary: dict, windows: list):
    print_header("분류 요약")
    print(f"전체 레코드: {summary['total']}건")
    print(f"shadow_error(폴백) 제외: {summary['shadow_error']}건")
    print()
    header = f"{'시간창':<8}{'scored':>8}{'pending':>8}{'unscorable':>12}"
    print(header)
    print("-" * len(header))
    for w in windows:
        s = summary["scored"].get(w, 0)
        p = summary["pending"].get(w, 0)
        u = summary["unscorable"].get(w, 0)
        print(f"{str(w)+'h':<8}{s:>8}{p:>8}{u:>12}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_windows(raw: str) -> list:
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def main():
    parser = argparse.ArgumentParser(description="AI 섀도 비교 채점 스크립트")
    parser.add_argument("jsonl_path", help="ai_shadow_log.jsonl 경로")
    parser.add_argument("--windows", default="1,4", help="채점 시간창(시간 단위), 콤마 구분 (기본: 1,4)")
    parser.add_argument("--min-move", type=float, default=0.1, help="적중 판정 최소 변동률(%%, 기본: 0.1)")
    args = parser.parse_args()

    if not os.path.exists(args.jsonl_path):
        print(f"[ERROR] 파일 없음: {args.jsonl_path}", file=sys.stderr)
        sys.exit(1)

    windows = parse_windows(args.windows)
    min_move = args.min_move

    records = load_records(args.jsonl_path)
    print(f"레코드 {len(records)}건 로드: {args.jsonl_path}")
    print(f"시간창: {windows} / min_move: {min_move}%")

    scored_entries, disagreements, summary = score(records, windows, min_move)
    models = resolve_model_labels(records)

    print_accuracy_table(scored_entries, windows, min_move, models)
    print_hold_stats(scored_entries, windows, min_move, models)
    print_disagreements(disagreements, windows)
    print_summary(summary, windows)
    print()


if __name__ == "__main__":
    main()
