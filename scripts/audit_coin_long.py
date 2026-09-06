# Tag: util (삭제 가능 - 1회성 감사 스크립트, 결론은 docs/work_order/COIN-AUDIT-R01.md에 기록)
# Path: /Users/hodduk/Documents/git/coinet/scripts/audit_coin_long.py

r"""
Coin Audit R01 — 코인 LONG 트랙 Layer 3~4 감사

배경: 2026-09-06 주식 전략 연구(HOLD 종료) 과정에서 만든 검증 도구
(동일 노출 벤치마크 / 노출도 / 실행 가능성)를 코인에 이식한다.
주식은 Layer 1(신호) 통과 후 Layer 3~5(포트폴리오·벤치마크·실행)에서 실패했는데,
코인은 Layer 1~2를 충분히 검증한 반면 Layer 3~4를 본 적이 없다.

감사 항목 (범위 고정 — 이 4개가 전부):
  1. 동적 동일노출 벤치마크 — 일별 노출 경로를 재현. 평균 곱셈 금지
  2. 노출도 3종 — Time / Capital / 포지션 수
  3. Exit Attribution — TP가 상승을 잘라먹었는가 (MFE / 청산 후 가격)
  4. 실행 가능성 — 최소 주문금액 미달 비율

금지 (드리프트 방지):
  - SHORT 분석 (북극성 관측모드 규칙 ①)
  - 파라미터 변경·재최적화
  - 원인 단정 (Audit은 사실 확정까지)

사용: venv/bin/python scripts/audit_coin_long.py
"""

import json
import sys
from datetime import datetime, timedelta

import pyupbit

HISTORY = "/private/tmp/claude-501/-Users-hodduk-Documents-git-coinet/ecfe4310-d164-491b-bb97-dd64925e3daf/scratchpad/coinet-phase3.json"
INITIAL_BALANCE = 500_000
LONG_TRACK_RATIO = 0.30
MIN_ORDER_KRW = 5_000
GHOST = ("closed_", "reconcile_")


def _dt(s):
    return datetime.fromisoformat(str(s).replace("Z", ""))


def load_long_trades():
    """실거래(유령 레코드 제외) + 진입 시 원래 수량 복원.

    주의: 2026-08-23 이전 거래는 TP1/TP2 히스토리가 누락돼 있다(당시 버그).
    `reconcile_cleared` 레코드에 진입 시점 수량이 남아 있어 이를 진입액으로 쓴다.
    """
    d = json.load(open(HISTORY))
    recs = [x for x in d["records"] if x.get("track") == "LONG"]

    # 유령 레코드에서 (symbol, entry_price) -> 진입 시 수량 복원
    entry_qty = {}
    for x in recs:
        if str(x.get("exit_reason", "")).startswith(GHOST):
            key = (x["symbol"], round(x.get("entry_price", 0)))
            entry_qty[key] = max(entry_qty.get(key, 0), x.get("quantity", 0))

    trades = []
    for x in recs:
        if str(x.get("exit_reason", "")).startswith(GHOST):
            continue
        key = (x["symbol"], round(x.get("entry_price", 0)))
        q_open = entry_qty.get(key, x.get("quantity", 0))
        pnl = x.get("pnl", 0)
        # 2026-08-23 이전 분할익절 거래는 TP1/TP2 pnl이 누락됐다.
        # 진입 수량 대비 청산 수량 비율로 누락분을 복원(가중평균 수익률 동일 가정).
        q_exit = x.get("quantity", 0)
        partial = q_open > 0 and q_exit > 0 and q_exit < q_open * 0.99
        if partial:
            pnl_recorded_only = pnl
            pnl = pnl * (q_open / q_exit)  # 전량 기준으로 환산
        else:
            pnl_recorded_only = pnl

        trades.append({
            "pnl_recorded": pnl_recorded_only,
            "partial": partial,
            "symbol": x["symbol"],
            "entry": _dt(x["entry_time"]),
            "exit": _dt(x["exit_time"]),
            "entry_price": x["entry_price"],
            "exit_price": x["exit_price"],
            "qty_exit": q_exit,
            "qty_open": q_open,
            "cost_open": q_open * x["entry_price"],
            "cost_exit": q_exit * x["entry_price"],
            "pnl": pnl,
            "pnl_pct": x.get("pnl_pct", 0),
            "reason": x.get("exit_reason", ""),
        })
    return sorted(trades, key=lambda t: t["entry"])


def daily_close(symbol, count=250):
    df = pyupbit.get_ohlcv(symbol, interval="day", count=count)
    return {d.date(): float(v) for d, v in zip(df.index, df["close"])}, df


def main():
    trades = load_long_trades()
    if not trades:
        print("LONG 실거래 없음")
        return

    start = min(t["entry"] for t in trades).date()
    end = datetime.now().date()
    days = (end - start).days + 1

    btc, btc_df = daily_close("KRW-BTC")
    eth, eth_df = daily_close("KRW-ETH")
    px = {"KRW-BTC": btc, "KRW-ETH": eth}

    print("=" * 78)
    print("Coin Audit R01 — 코인 LONG 트랙 (Layer 3~4)")
    print(f"기간: {start} ~ {end} ({days}일) / 초기자본 {INITIAL_BALANCE:,}원")
    print(f"LONG 트랙 배분: {LONG_TRACK_RATIO:.0%} = {INITIAL_BALANCE*LONG_TRACK_RATIO:,.0f}원")
    print("=" * 78)

    print("\n[거래 내역]")
    for t in trades:
        held = (t["exit"] - t["entry"]).total_seconds() / 86400
        note = f" [TP1/TP2 복원: 기록 {t['pnl_recorded']:+,.0f} → 전량 {t['pnl']:+,.0f}]" if t["partial"] else ""
        print(f"  {t['symbol']:8s} {t['entry'].date()}~{t['exit'].date()} {held:5.1f}일 "
              f"진입 {t['cost_open']:>8,.0f}원 → {t['reason']:14s} {t['pnl']:>+7,.0f}원 ({t['pnl_pct']:+.2f}%)")
        if note:
            print(f"           {note.strip()}")
    total_pnl = sum(t["pnl"] for t in trades)
    print(f"  {'합계':8s} {total_pnl:+,.0f}원 = 초기자본 대비 {total_pnl/INITIAL_BALANCE*100:+.3f}%")

    # ── 감사 2: 노출도 3종 ──────────────────────────────────────────
    # 일별 노출 경로 구축. TP1/TP2 기록 누락 → 상한/하한 두 시나리오
    dates = [start + timedelta(days=i) for i in range(days)]
    exp_hi, exp_lo, pos_cnt = {}, {}, {}
    for d in dates:
        hi = lo = 0.0
        n = 0
        for t in trades:
            if t["entry"].date() <= d <= t["exit"].date():
                hi += t["cost_open"]          # 상한: 진입액 유지 가정
                lo += t["cost_exit"]          # 하한: 최종 청산 수량 기준
                n += 1
        exp_hi[d], exp_lo[d], pos_cnt[d] = hi / INITIAL_BALANCE, lo / INITIAL_BALANCE, n

    held_days = sum(1 for d in dates if pos_cnt[d] > 0)
    time_exp = held_days / days
    cap_hi = sum(exp_hi.values()) / days
    cap_lo = sum(exp_lo.values()) / days
    avg_n = sum(pos_cnt.values()) / days
    max_n = max(pos_cnt.values())

    print("\n[감사 2] 노출도 3종")
    print(f"  Time Exposure    : {time_exp*100:5.1f}%  ({held_days}일 / {days}일)")
    print(f"  Capital Exposure : {cap_lo*100:5.2f}% ~ {cap_hi*100:5.2f}%  (TP1/TP2 기록 누락으로 범위)")
    print(f"    └ LONG 예산 기준: {cap_lo/LONG_TRACK_RATIO*100:5.2f}% ~ {cap_hi/LONG_TRACK_RATIO*100:5.2f}%")
    print(f"  평균 포지션 수   : {avg_n:.2f}개 (최대 {max_n}개)")

    # ── 감사 1: 동적 동일노출 벤치마크 ──────────────────────────────
    # 전략이 자산 X를 E(t) 비중으로 들고 있으면, 벤치마크도 같은 시점 같은 비중으로 X를 든다.
    # 평균 노출을 전체 수익률에 곱하지 않는다(타이밍 효과가 지워지므로).
    print("\n[감사 1] 동적 동일노출 벤치마크")

    def benchmark(scenario):
        """scenario: 'actual'=실제 자본비중, 'full'=보유 시 100% 노출"""
        eq = 1.0
        for i in range(1, len(dates)):
            d0, d1 = dates[i - 1], dates[i]
            r = 0.0
            for t in trades:
                if not (t["entry"].date() <= d0 <= t["exit"].date()):
                    continue
                p = px[t["symbol"]]
                if d0 not in p or d1 not in p:
                    continue
                w = 1.0 if scenario == "full" else t["cost_open"] / INITIAL_BALANCE
                r += w * (p[d1] / p[d0] - 1)
            eq *= (1 + r)
        return (eq - 1) * 100

    bench_actual = benchmark("actual")
    bench_full = benchmark("full")
    strat_actual = total_pnl / INITIAL_BALANCE * 100
    # 'full' 대응 전략 수익률 = 거래별 수익률을 노출 100% 가정으로 환산
    strat_full = sum(t["pnl"] / t["cost_open"] * 100 for t in trades)

    print(f"  ① 실제 자본비중 기준 (노출 {cap_hi*100:.2f}%)")
    print(f"     전략      : {strat_actual:+7.3f}%  (계좌 전체 대비)")
    print(f"     벤치마크  : {bench_actual:+7.3f}%  (같은 시점·같은 비중으로 같은 코인 보유)")
    print(f"     차이      : {strat_actual - bench_actual:+7.3f}%p")
    print(f"  ② 보유 시 100% 노출 가정 (타이밍 능력만 비교)")
    print(f"     전략      : {strat_full:+7.2f}%")
    print(f"     벤치마크  : {bench_full:+7.2f}%")
    print(f"     차이      : {strat_full - bench_full:+7.2f}%p")

    # 참고: 단순 B&H (100% 노출, 전 기간)
    print(f"  [참고] 전 기간 100% 단순보유")
    for s, p in px.items():
        a, b = p.get(start), p.get(max(k for k in p if k <= end))
        if a and b:
            print(f"     {s}: {(b/a-1)*100:+.2f}%")

    # ── 감사 3: Exit Attribution ────────────────────────────────────
    print("\n[감사 3] Exit Attribution — TP가 상승을 잘라먹었는가")
    for t in trades:
        p = px[t["symbol"]]
        hold = [v for d, v in p.items() if t["entry"].date() <= d <= t["exit"].date()]
        if not hold:
            continue
        mfe = (max(hold) / t["entry_price"] - 1) * 100
        mae = (min(hold) / t["entry_price"] - 1) * 100
        realized = t["pnl_pct"]
        after = {}
        for n in (7, 14, 30):
            d = t["exit"].date() + timedelta(days=n)
            if d in p:
                after[n] = (p[d] / t["exit_price"] - 1) * 100
        now_p = p[max(p.keys())]
        after["now"] = (now_p / t["exit_price"] - 1) * 100
        print(f"  {t['symbol']} ({t['reason']})")
        print(f"    실현 {realized:+.2f}%  |  MFE(보유중 최고) {mfe:+.2f}%  |  MAE(보유중 최저) {mae:+.2f}%")
        print(f"    미실현 상승분: {mfe - realized:+.2f}%p")
        s = "  ".join(f"+{k}일 {v:+.2f}%" if k != "now" else f"현재 {v:+.2f}%" for k, v in after.items())
        print(f"    청산 후 가격: {s}")

    # ── 감사 4: 실행 가능성 ─────────────────────────────────────────
    print("\n[감사 4] 실행 가능성 — 최소 주문금액 5,000원")
    below = [t for t in trades if t["cost_open"] < MIN_ORDER_KRW]
    print(f"  진입 주문 {len(trades)}건 중 미달 {len(below)}건 ({len(below)/len(trades)*100:.0f}%)")
    print(f"  최소 진입액: {min(t['cost_open'] for t in trades):,.0f}원")
    # 분할익절 3단계 → 각 단계 주문액이 최소금액을 넘는지
    print(f"  분할익절(3단계) 시 단계별 주문액 추정:")
    for t in trades:
        step = t["cost_open"] / 3
        ok = "OK" if step >= MIN_ORDER_KRW else "미달"
        print(f"    {t['symbol']}: {t['cost_open']:,.0f}원 / 3 = {step:,.0f}원 → {ok}")

    print("\n" + "=" * 78)
    print("※ Audit은 사실 확정까지. 전략 수정은 백로그로.")
    print("=" * 78)


if __name__ == "__main__":
    main()
