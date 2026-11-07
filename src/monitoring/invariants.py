# Tag: core (CLEANUP-R02 Phase 0 — 정합성 불변식 감시)
# Path: /Users/hodduk/Documents/git/coinet/src/monitoring/invariants.py

r"""
CLEANUP-R02 Phase 0 — 정합성 불변식 A / B / C

설계: docs/work_order/CLEANUP-R02-MASTER.md §3-2

배경: 2026-04~05에 발생한 장부 손상(-223,467원)을 2026-09-12에 발견했다. 5개월이 걸렸다.
      아무도 대조하지 않았기 때문이다. 이 모듈이 그 역할을 한다.

원칙 (반드시 지킬 것):
  1. **읽기 전용.** 어떤 상태도 변경하지 않는다.
  2. **자동 수정하지 않는다.** 감지·보고만. 자동 보정은 새 버그의 온상이다.
  3. **위반 시 신규 진입만 차단하고 청산은 항상 허용한다.**
     출구를 막으면 손실 포지션이 갇혀 계좌가 녹는다 — 북극성 1순위 위반.

불변식:
  A. 현금 보존   ending_balance + Σ(open_buy_costs) == initial + Σ(실현손익)
       ⚠️ 맹점: pnl·수량이 틀리면 양변이 같이 틀려 등식이 성립한다. B·C가 보완한다.
  B. 포지션 수량  단일 계통(long/short_position_state) == 멀티 계통(multi_positions)
  C. 기록 대조    Σ position_history.pnl == Σ all_trades.pnl
  D. 거래소 대조  LIVE 전용 — DRY_RUN에서는 대조할 실잔고가 없어 구현 불가 (§3-2)
"""

import json
import os
from dataclasses import dataclass, field
from typing import List, Optional

# 허용 오차 — 부동소수점·수수료 반올림 흡수
TOL_KRW = 1.0
TOL_QTY = 1e-8

GHOST_PREFIXES = ("closed_", "reconcile_")


class Severity:
    OK = "OK"
    MINOR = "MINOR"      # 로그만
    MAJOR = "MAJOR"      # 텔레그램 경고 + 신규 진입 차단 (청산은 허용)


@dataclass
class InvariantResult:
    name: str
    severity: str
    message: str
    detail: dict = field(default_factory=dict)

    @property
    def violated(self) -> bool:
        return self.severity != Severity.OK

    def __str__(self) -> str:
        icon = {"OK": "✅", "MINOR": "⚠️", "MAJOR": "🚨"}[self.severity]
        return f"{icon} [{self.name}] {self.message}"


# "파일 없음"은 다른 실패와 구분해야 한다 — 계통마다 의미가 다르다.
#   단일 계통(long/short_position_state.json): 청산 시 os.remove 한다 → 부재 = 포지션 없음 (정상)
#   멀티 계통(long/short_positions.json):       빈 배열로 남는다      → 부재 = 유실 (사고)
REASON_MISSING = "파일 없음"


class _Unreadable:
    """파일이 없거나 깨져서 읽지 못한 상태.

    '내용이 비어 있음'과 반드시 구분해야 한다. 둘을 같게 취급하면
    파일이 유실돼도 감시가 조용히 '통과'를 보고한다 (감사 V-R01과 동일한 함정).
    """
    __slots__ = ("reason",)

    def __init__(self, reason: str):
        self.reason = reason


def _load(path: str):
    """성공 시 dict/list, 실패 시 _Unreadable을 돌려준다. None을 쓰지 않는다."""
    if not os.path.exists(path):
        return _Unreadable(REASON_MISSING)
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        if not text.strip():
            return _Unreadable("빈 파일(0바이트)")
        return json.loads(text)
    except OSError as e:
        return _Unreadable(f"읽기 실패: {e}")
    except json.JSONDecodeError as e:
        return _Unreadable(f"JSON 파손: {e}")


def _positions_of(data) -> list:
    """다양한 상태 파일 형태에서 포지션 리스트를 꺼낸다."""
    if data is None or isinstance(data, _Unreadable):
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        if "positions" in data:
            p = data["positions"]
            if isinstance(p, dict):
                p = list(p.values())
            return [x for x in p if isinstance(x, dict)]
        # 단일 포지션 파일 (long_position_state.json 형태)
        if data.get("symbol"):
            return [data]
    return []


def _is_open(pos: dict) -> bool:
    return str(pos.get("status", "")).upper() in ("OPEN", "CLOSING")


# ──────────────────────────────────────────────────────────────
# A. 현금 보존
# ──────────────────────────────────────────────────────────────
def check_cash_conservation(stats_path: str, initial_balance: float) -> InvariantResult:
    """ending_balance + Σ(open_buy_costs) == initial + Σ(실현손익)

    매수는 현금을 줄이고 open_buy_costs를 같은 만큼 늘리므로 좌변이 불변이다.
    매도는 양변을 pnl만큼 늘린다. 따라서 복원 누락·과잉 복원이 즉시 드러난다.
    """
    data = _load(stats_path)
    if isinstance(data, _Unreadable):
        return InvariantResult("A:현금보존", Severity.MINOR,
                               f"장부 검증 불가 — {data.reason} ({stats_path})")

    daily = data.get("daily_stats", {})
    trades = data.get("all_trades", [])
    if not daily:
        return InvariantResult("A:현금보존", Severity.MINOR, "daily_stats가 비어 있다")

    today = daily[sorted(daily.keys())[-1]]
    ending = today.get("ending_balance", 0)
    # CLEANUP-R02 A2/R-08: open_buy_costs가 최상위로 이동했다.
    # 구버전 파일 호환을 위해 양쪽을 본다. 값 0은 톰스톤(정산됨)이므로 합산에서 제외된다.
    _oc = data.get("open_buy_costs")
    if _oc is None:
        _oc = today.get("open_buy_costs", {})
    open_costs = sum(v for v in _oc.values() if v > 0)
    realized = sum(t.get("pnl", 0) for t in trades)

    lhs = ending + open_costs
    rhs = initial_balance + realized
    gap = lhs - rhs

    detail = {
        "ending_balance": ending, "open_buy_costs": open_costs,
        "initial": initial_balance, "realized_pnl": realized, "gap": gap,
    }
    if abs(gap) <= TOL_KRW:
        return InvariantResult("A:현금보존", Severity.OK, f"통과 (오차 {gap:+,.2f}원)", detail)

    direction = "장부가 부족 (복원 누락 의심)" if gap < 0 else "장부가 과다 (이중 복원 의심)"
    return InvariantResult(
        "A:현금보존", Severity.MAJOR,
        f"{gap:+,.0f}원 불일치 — {direction} | 좌변 {lhs:,.0f} vs 우변 {rhs:,.0f}",
        detail,
    )


# ──────────────────────────────────────────────────────────────
# B. 포지션 수량 일치
# ──────────────────────────────────────────────────────────────
def check_position_consistency(state_dir: str) -> InvariantResult:
    """단일 계통과 멀티 계통이 같은 포지션을 말하는가.

    Phase 3에서 4계통을 통합할 때 이 검사가 "구 계통 == 신규 Store"를 감시한다.
    2026-09-12 현재 실제로 어긋나 있다: long_position_state는 OPEN,
    long_positions는 빈 배열.
    """
    pairs = [
        ("LONG", "long_position_state.json", "long_positions.json"),
        ("SHORT", "short_position_state.json", "short_positions.json"),
    ]
    problems = []
    unreadable = []
    detail = {}

    for track, single_f, multi_f in pairs:
        sides = {}
        # absent_ok: 파일 부재가 정상인가
        #   단일 계통은 청산 시 os.remove 한다 (long_position_state.py:319) → 부재 = 포지션 없음
        #   멀티 계통은 positions:[] 로 남는다                              → 부재 = 유실
        # ⚠️ 부재만 면제한다. 빈 파일(0바이트)·JSON 파손·읽기 실패는 **그대로 보고**한다
        #    (감사 V-R01: 읽지 못함을 비어 있음으로 처리하면 유실이 조용히 통과한다)
        for side, fname, absent_ok in (
            ("single", single_f, True),
            ("multi", multi_f, False),
        ):
            raw = _load(os.path.join(state_dir, fname))
            if isinstance(raw, _Unreadable):
                if not (absent_ok and raw.reason == REASON_MISSING):
                    unreadable.append(f"{track}/{side}({fname}): {raw.reason}")
            agg = {}
            for p in _positions_of(raw):
                if _is_open(p) and p.get("symbol"):
                    agg[p["symbol"]] = agg.get(p["symbol"], 0) + p.get("quantity", 0)
            sides[side] = agg

        single, multi = sides["single"], sides["multi"]
        detail[track] = {"single": single, "multi": multi}

        for sym in set(single) | set(multi):
            a, b = single.get(sym, 0), multi.get(sym, 0)
            if abs(a - b) > TOL_QTY:
                problems.append(f"{track}/{sym}: 단일={a:.8f} 멀티={b:.8f}")

    detail["unreadable"] = unreadable

    if problems:
        msg = f"{len(problems)}건 불일치 — " + " / ".join(problems[:4])
        if unreadable:
            msg += f" | ⚠️ 검증 불가 {len(unreadable)}건"
        return InvariantResult("B:포지션일치", Severity.MAJOR, msg, detail)

    if unreadable:
        # 🔴 "읽지 못함"을 "포지션 없음"으로 처리하면 파일 유실 시 조용히 통과한다.
        #    감사 V-R01이 지적한 구조적 취약성과 동일하므로 명시적으로 보고한다.
        return InvariantResult(
            "B:포지션일치", Severity.MINOR,
            f"검증 불가 {len(unreadable)}건 — " + " / ".join(unreadable[:3]),
            detail,
        )

    return InvariantResult("B:포지션일치", Severity.OK, "통과 (계통 간 수량 일치)", detail)


# ──────────────────────────────────────────────────────────────
# C. 기록 대조
# ──────────────────────────────────────────────────────────────
def check_record_consistency(stats_path: str, history_path: str) -> InvariantResult:
    """position_history와 all_trades가 같은 거래를 말하는가.

    2026-08-23 부분익절 기록 누락(수익 43% 미기록)을 잡았을 검사다.
    두 파일이 서로 다른 코드 경로에서 쓰이므로 한쪽만 빠질 수 있다.
    """
    stats = _load(stats_path)
    hist = _load(history_path)
    for name, obj in (("trading_stats", stats), ("position_history", hist)):
        if isinstance(obj, _Unreadable):
            return InvariantResult("C:기록대조", Severity.MINOR,
                                   f"검증 불가 — {name}: {obj.reason}")

    trades = stats.get("all_trades", [])
    records = hist.get("records", hist) if isinstance(hist, dict) else hist
    real = [
        r for r in records
        if isinstance(r, dict)
        and r.get("track") in ("LONG", "SHORT")
        and not str(r.get("exit_reason", "")).startswith(GHOST_PREFIXES)
    ]

    pnl_ts = sum(t.get("pnl", 0) for t in trades)
    pnl_ph = sum(r.get("pnl", 0) for r in real)
    gap_pnl = pnl_ts - pnl_ph
    gap_cnt = len(trades) - len(real)

    detail = {
        "all_trades_count": len(trades), "history_count": len(real),
        "all_trades_pnl": pnl_ts, "history_pnl": pnl_ph,
        "gap_count": gap_cnt, "gap_pnl": gap_pnl,
    }

    # ── 알려진 역사적 괴리(기준선) ────────────────────────────────
    # 2026-11-07 재측정: **두 원인 모두 수정됐고, 기준선은 과거 데이터 잔재다.**
    # 0으로 되돌리라는 이전 주석은 **따르지 않는다** — 과거 레코드를 고칠 수 없어
    # 0으로 두면 영구히 MAJOR가 난다. 대신 **실측값으로 동결**하고 구성을 명시한다.
    #
    # 기준선의 구성 (2026-11-07 실측)
    #   건수 +2  : KRW-ETH 08-19 take_profit_1 / 08-20 take_profit_2 가
    #              all_trades 에만 있다. 2026-08-23 `a9eabba` 로 고친 히스토리
    #              누락 버그의 잔재다. **진행 중인 누락은 0건이다.**
    #   손익 +4,277원
    #     ├ 4,250원  X-08 수수료 기준 불일치 (2026-10-03 `6f982f7` 수정)
    #     │          position_history ← 계산값 fees=(entry+exit)*qty*rate
    #     │          all_trades       ← 거래소 실제 수수료 sell_fee=result.fee
    #     └    27원  반올림 불일치 (2026-11-07 수정)
    #                position_history 만 round(pnl,0) 했다. 건당 ±0.5원
    #
    # 수정 효과 실측 (10-03 경계로 분할)
    #   수정 전  건수 +2  손익 +4,250원
    #   수정 후  건수 +0  손익    +27원  ← 전부 반올림. 그것도 오늘 없앴다
    #
    # → **기준선은 이제 늘지 않아야 한다. 늘면 그것이 새 사고다.**
    #   늘었을 때 이 블록을 고쳐 덮지 말 것. 원인을 찾을 것.
    base_cnt = int(os.getenv("INVARIANT_C_BASELINE_COUNT", "2"))
    base_pnl = float(os.getenv("INVARIANT_C_BASELINE_PNL", "4277"))
    drift_cnt = gap_cnt - base_cnt
    drift_pnl = gap_pnl - base_pnl
    detail.update({"baseline_count": base_cnt, "baseline_pnl": base_pnl,
                   "drift_count": drift_cnt, "drift_pnl": drift_pnl})

    summary = (f"all_trades {len(trades)}건 {pnl_ts:+,.0f} vs "
               f"history {len(real)}건 {pnl_ph:+,.0f}")

    if gap_cnt == 0 and abs(gap_pnl) <= TOL_KRW:
        return InvariantResult("C:기록대조", Severity.OK, "통과 (건수·손익 일치)", detail)

    # 기준선 범위 안이면 **과거 데이터 잔재** → 경고만.
    # 원인(X-08 수수료 기준·반올림)은 둘 다 수정됐다. 과거 레코드를 못 고칠 뿐이다.
    if drift_cnt == 0 and abs(drift_pnl) <= max(TOL_KRW, abs(base_pnl) * 0.02):
        return InvariantResult(
            "C:기록대조", Severity.MINOR,
            f"과거 잔재 유지 (원인 수정됨 — 2026-10-03 X-08 / 11-07 반올림) "
            f"건수 {gap_cnt:+d} / 손익 {gap_pnl:+,.0f}원 — 기준선 대비 변동 없음 | {summary}",
            detail,
        )

    return InvariantResult(
        "C:기록대조", Severity.MAJOR,
        f"🚨 기준선을 벗어났다 — 건수 {drift_cnt:+d}건 / 손익 {drift_pnl:+,.0f}원 추가 괴리 "
        f"(현재 {gap_cnt:+d}건 {gap_pnl:+,.0f}원, 기준선 {base_cnt}건 {base_pnl:,.0f}원) | {summary}",
        detail,
    )


# ──────────────────────────────────────────────────────────────
# 통합 실행
# ──────────────────────────────────────────────────────────────
def check_all(db_dir: str, state_dir: str, initial_balance: float) -> List[InvariantResult]:
    return [
        check_cash_conservation(os.path.join(db_dir, "trading_stats.json"), initial_balance),
        check_position_consistency(state_dir),
        check_record_consistency(
            os.path.join(db_dir, "trading_stats.json"),
            os.path.join(db_dir, "position_history.json"),
        ),
    ]


def entry_allowed(results: List[InvariantResult]) -> bool:
    """신규 진입 허용 여부. **청산은 이 함수와 무관하게 항상 허용된다.**"""
    return not any(r.severity == Severity.MAJOR for r in results)


def format_report(results: List[InvariantResult]) -> str:
    lines = [str(r) for r in results]
    if not entry_allowed(results):
        lines.append("🔴 신규 진입 차단 (청산·손절은 계속 허용)")
    return "\n".join(lines)
