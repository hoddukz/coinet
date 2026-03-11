# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/cycle/general_cycle.py

"""
GENERAL 트랙 사이클 모듈
P2-REFACTOR Phase 3: main.py의 GENERAL 트랙 로직 분리

Task 2-A-2: BUY/SELL 핸들러 제거, 사이클 요약 출력만 담당.
4H 캔들 가드는 short_cycle.py로 이동됨.
"""

from src.cycle import CycleContext, TrackResult, CycleResult, print_cycle_summary
from src.config import LIVE_TEST_PARAMS, get_min_buy_order_krw


def run(ctx: CycleContext) -> TrackResult:
    """
    GENERAL 트랙 사이클 실행 (HOLD + 사이클 요약 출력)

    ctx.decision, ctx.indicators는 SHORT 트랙에서 이미 설정된 상태.

    Returns:
        TrackResult: CONTINUE (항상 정상 종료)
    """
    decision = ctx.decision
    indicators = ctx.indicators
    ai_failed = ctx.ai_failed
    symbol = ctx.symbol

    if decision is None:
        print("[GENERAL] decision이 None - SKIP")
        return TrackResult(action=CycleResult.CONTINUE)

    _handle_hold(ctx, decision, indicators, ai_failed, symbol)

    # 사이클 요약 출력
    print_cycle_summary(ctx.cycle_summary)
    ctx.logger.log_cycle_end()
    print("\n✅ 사이클 완료")
    ctx.trading_stats.print_daily_summary()

    return TrackResult(action=CycleResult.CONTINUE)


def _handle_hold(ctx: CycleContext, decision, indicators: dict, ai_failed: bool, symbol: str):
    """GENERAL HOLD 처리"""
    ma5 = indicators.get('MA5')
    ma20 = indicators.get('MA20')
    ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"

    print("\n" + "=" * 50)
    print("[DecisionContext]")
    print(f"  mode={'DRY' if ctx.dry_run else 'LIVE'}")
    print(f"  trend={indicators.get('trend', 'N/A')}")
    print(f"  ma_alignment={ma_alignment}")
    print(f"  rsi={indicators.get('RSI', 0):.1f}")
    print(f"  ai_action=HOLD")
    print("=" * 50)

    # BudgetContext 참고 로그
    max_buy_ratio = LIVE_TEST_PARAMS.get('max_buy_ratio', 0.5) if LIVE_TEST_PARAMS.get('enabled', False) else 0.5
    max_buy_krw = LIVE_TEST_PARAMS.get('max_buy_krw', ctx.total_krw) if LIVE_TEST_PARAMS.get('enabled', False) else ctx.total_krw
    min_order = get_min_buy_order_krw()
    effective_buy = min(ctx.total_krw * max_buy_ratio, max_buy_krw)
    limit_applied = "RATIO" if (ctx.total_krw * max_buy_ratio) < max_buy_krw else "ABSOLUTE"
    can_buy = effective_buy >= min_order

    print("\n[BudgetContext]")
    print(f"  total_krw={ctx.total_krw:,.0f}")
    print(f"  max_buy_ratio={max_buy_ratio}")
    print(f"  max_buy_krw={max_buy_krw:,.0f}")
    print(f"  effective_buy_krw={effective_buy:,.0f}")
    print(f"  min_order_krw={min_order:,.0f}")
    print(f"  limit_applied={limit_applied}")
    print(f"  can_buy={can_buy}")

    # HOLD 사유 분석
    hold_reasons = []
    trend = indicators.get('trend', 'N/A')
    if trend == 'DOWNTREND':
        hold_reasons.append("TREND_DOWN")
    if ma_alignment == 'BEARISH':
        hold_reasons.append("MA_BEARISH")
    rsi_val = indicators.get('RSI', 50)
    if rsi_val > 70:
        hold_reasons.append("RSI_OVERBOUGHT")
    elif rsi_val < 30:
        hold_reasons.append("RSI_OVERSOLD")
    if ai_failed:
        hold_reasons.append("AI_FALLBACK")
    if not can_buy:
        hold_reasons.append(f"INSUFFICIENT_KRW(<{min_order})")
    if not hold_reasons:
        hold_reasons.append("AI_DECISION")

    print("\n[HOLD_SUMMARY]")
    print(f"  reason={' + '.join(hold_reasons)}")
    print(f"  confidence={decision.confidence:.0%}")
    print()

    print("⏸️ 관망 (HOLD) - 거래 없음")
    ctx.cycle_summary["entry"] = "SKIP(hold)"
    ctx.cycle_summary["reason"] = "ai_hold"
