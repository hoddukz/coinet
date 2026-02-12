# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/cycle/general_cycle.py

"""
GENERAL 트랙 사이클 모듈
P2-REFACTOR Phase 3: main.py의 GENERAL 트랙 로직 분리

run() 함수가 GENERAL 트랙의 전체 로직을 실행:
- 뉴스 필터 체크
- 진입 가드 체크
- BUY/SELL/HOLD 실행
- 사이클 요약 출력
"""

import re

from src.cycle import CycleContext, TrackResult, CycleResult, print_cycle_summary
from src.ai.base_provider import Action
from src.config import LIVE_TEST_PARAMS, RISK_PARAMS, get_min_buy_order_krw
from src.order_executor import OrderExecutor
from src.utils.news_block_tracker import get_news_block_tracker


def run(ctx: CycleContext) -> TrackResult:
    """
    GENERAL 트랙 사이클 실행 (AI BUY/SELL/HOLD)

    ctx.decision, ctx.indicators, ctx.market_context는
    SHORT 트랙에서 이미 설정된 상태.

    Returns:
        TrackResult: RETURN이면 사이클 종료 (요약 미출력),
                     CONTINUE면 정상 종료 (요약 출력됨)
    """
    decision = ctx.decision
    indicators = ctx.indicators
    context = ctx.market_context
    short_engine = ctx.short_engine
    ai_failed = ctx.ai_failed
    symbol = ctx.symbol

    if decision is None or context is None:
        print("[GENERAL] decision 또는 context가 None - SKIP")
        return TrackResult(action=CycleResult.CONTINUE)

    # ========================================
    # BUY
    # ========================================
    if decision.action == Action.BUY:
        result = _handle_buy(ctx, decision, indicators, context, short_engine, symbol)
        if result.action == CycleResult.RETURN:
            return result

    # ========================================
    # SELL
    # ========================================
    elif decision.action == Action.SELL:
        _handle_sell(ctx, symbol)

    # ========================================
    # HOLD
    # ========================================
    else:
        _handle_hold(ctx, decision, indicators, ai_failed, symbol)

    # 정상 종료 - 사이클 요약 출력
    print_cycle_summary(ctx.cycle_summary)
    ctx.logger.log_cycle_end()
    print("\n✅ 사이클 완료")
    ctx.trading_stats.print_daily_summary()

    return TrackResult(action=CycleResult.CONTINUE)


def _handle_buy(ctx: CycleContext, decision, indicators: dict, context, short_engine, symbol: str) -> TrackResult:
    """GENERAL BUY 처리"""

    # 1. 뉴스 필터 체크
    news_blocked = False
    news_result = None
    print("\n📰 뉴스 필터 확인 중...")
    try:
        news_result = ctx.analyzer.check_news_filter(hours=6)
        if news_result.should_block:
            print(f"⚠️ 뉴스 필터 발동: {news_result.reason}")
            if news_result.news_items:
                print("  관련 뉴스:")
                for item in news_result.news_items[:3]:
                    print(f"  - {item.title[:50]}...")
            news_blocked = True
            ctx.logger.log_news_filter(True, news_result.reason, len(news_result.news_items))
        else:
            print("✅ 뉴스 필터 통과 - 진입 가능")
            ctx.logger.log_news_filter(False, "통과", 0)
    except Exception as e:
        print(f"[뉴스 필터 오류: {e}] 필터 무시하고 진행")
        ctx.logger.log_error("뉴스 필터", e)

    if news_blocked:
        print("⏸️ 뉴스 필터에 의해 매수 차단됨")
        _record_news_block(ctx, decision, indicators, news_result, symbol)
        if ctx.notifier:
            ctx.notifier.send_message(
                f"📰 [뉴스 필터 발동]\n\n"
                f"AI 매수 신호가 발생했으나 뉴스 필터에 의해 차단되었습니다.\n"
                f"이유: {news_result.reason}"
            )
        return TrackResult(action=CycleResult.RETURN, reason="news_blocked")

    # 2. 진입 가드 체크
    candle_key = None
    if ctx.entry_guard_fn:
        can_enter, guard_reason, candle_key = ctx.entry_guard_fn(symbol, ctx.position_manager)
        if not can_enter:
            print(f"⏸️ 진입 가드에 의해 매수 차단됨: {guard_reason}")
            ctx.logger.log_policy_block("EntryGuard", guard_reason, f"candle_key={candle_key}")
            return TrackResult(action=CycleResult.RETURN, reason=f"entry_guard: {guard_reason}")

    # 3. SHORT 엔진 진입 체크 (GENERAL BUY 경로)
    ma5 = indicators.get('MA5')
    ma20 = indicators.get('MA20')
    ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"
    volatility_pct = abs(indicators.get('price_change_24h', 0)) * 100

    engine_buy_amount = None
    if short_engine and short_engine.enabled:
        should_buy, engine_buy_amount, entry_reason = short_engine.should_enter(
            symbol=symbol,
            current_price=context.current_price,
            available_krw=ctx.balance,
            ai_decision=decision.action.value,
            ai_confidence=decision.confidence * 100 if decision.confidence else 0,
            min_order_krw=get_min_buy_order_krw(),
            trend=indicators.get('trend', 'NEUTRAL'),
            ma_alignment=ma_alignment,
            rsi=indicators.get('RSI', 50),
            volatility_pct=volatility_pct,
            change_24h_pct=indicators.get('price_change_24h', 0) * 100,
            volume_24h_krw=indicators.get('volume_24h_krw', 0),
        )
        if not should_buy:
            print(f"⏸️ SHORT 엔진에 의해 매수 차단됨: {entry_reason}")
            ctx.logger.log_policy_block("ShortEngine", entry_reason, f"symbol={symbol}")
            return TrackResult(action=CycleResult.RETURN, reason=f"short_engine_block: {entry_reason}")

    # 4. DecisionContext 로그
    print("\n" + "=" * 50)
    print("[DecisionContext]")
    print(f"  mode={'DRY' if ctx.dry_run else 'LIVE'}")
    print(f"  trend={indicators.get('trend', 'N/A')}")
    print(f"  ma_alignment={ma_alignment}")
    print(f"  rsi={indicators.get('RSI', 0):.1f}")
    print(f"  news_block={False}")
    print(f"  entry_guard=ALLOW")
    print("=" * 50)

    # 5. 매수 금액 결정
    if engine_buy_amount and engine_buy_amount > 0:
        amount = engine_buy_amount
        print(f"[SHORT_ENGINE] 매수 금액: {amount:,.0f}원 (SHORT_ORDER_KRW)")
    else:
        amount = decision.amount
        if not amount:
            amount = ctx.balance * 0.5

    # 소액 테스트 상한 클램프
    if LIVE_TEST_PARAMS.get('enabled', False):
        max_buy_ratio = LIVE_TEST_PARAMS.get('max_buy_ratio', 0.2)
        max_buy_krw = LIVE_TEST_PARAMS.get('max_buy_krw', 50000)
        min_order = get_min_buy_order_krw()

        max_buy_by_ratio = ctx.balance * max_buy_ratio
        max_buy = min(max_buy_by_ratio, max_buy_krw)

        if amount > max_buy:
            print(f"[P1-107] 매수 금액 클램프: {amount:,.0f}원 → {max_buy:,.0f}원 (잔고 {max_buy_ratio*100:.0f}% 또는 절대상한)")
            amount = max_buy

        if amount < min_order:
            print(f"⏸️ 매수 금액 부족: {amount:,.0f}원 < {min_order:,.0f}원")
            return TrackResult(action=CycleResult.RETURN, reason="insufficient_amount")
    else:
        max_buy_ratio = 0.5
        max_buy_krw = ctx.balance
        min_order = get_min_buy_order_krw()
        if amount < min_order:
            print(f"⏸️ 매수 금액 부족: {amount:,.0f}원 < {min_order:,.0f}원")
            return TrackResult(action=CycleResult.RETURN, reason="insufficient_amount")

    # 6. BudgetContext 로그
    effective_limit = "RATIO" if (ctx.total_krw * max_buy_ratio) < max_buy_krw else "ABSOLUTE"
    print("\n[BudgetContext]")
    print(f"  total_krw={ctx.total_krw:,.0f}")
    print(f"  max_buy_ratio={max_buy_ratio}")
    print(f"  max_buy_krw={max_buy_krw:,.0f}")
    print(f"  effective_buy_krw={amount:,.0f}")
    print(f"  limit_applied={effective_limit}")

    # 7. BUY_PREVIEW 로그
    current_price = context.current_price
    expected_qty = amount / current_price if current_price > 0 else 0
    stop_loss_pct = RISK_PARAMS.get('stop_loss_pct', 0.02)
    take_profit_pct = RISK_PARAMS.get('take_profit_pct', 0.05)
    print("\n[BUY_PREVIEW]")
    print(f"  price={current_price:,.0f}")
    print(f"  qty={expected_qty:.8f}")
    print(f"  krw={amount:,.0f}")
    print(f"  stop_loss=-{stop_loss_pct*100:.0f}%")
    print(f"  take_profit=+{take_profit_pct*100:.0f}%")
    print()

    # 8. 매수 실행
    print(f"🟢 매수 실행: {amount:,.0f}원")

    executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
    general_buy_result = executor.execute_buy(
        track="GENERAL",
        symbol=symbol,
        amount_krw=amount,
        entry_reason=decision.reason if decision else "general_ai",
        ai_decision=decision,
        short_engine=short_engine,
    )

    if general_buy_result.success:
        if ctx.entry_record_fn and candle_key:
            ctx.entry_record_fn(symbol, candle_key, success=True)
        ctx.position_manager.print_status(symbol, general_buy_result.price)
    else:
        if ctx.entry_record_fn and candle_key:
            ctx.entry_record_fn(symbol, candle_key, success=False)

    return TrackResult(action=CycleResult.CONTINUE)


def _handle_sell(ctx: CycleContext, symbol: str):
    """GENERAL SELL 처리"""
    if ctx.position <= 0:
        print("⏸️ 매도할 포지션이 없습니다.")
        return

    print(f"🔴 매도 실행: {ctx.position:.8f}")

    gen_entry_price = 0
    pos = ctx.position_manager.get_position(symbol)
    if pos:
        gen_entry_price = pos.entry_price

    executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
    general_sell_result = executor.execute_sell(
        track="GENERAL",
        symbol=symbol,
        sell_all=True,
        exit_reason="ai_sell",
        entry_price=gen_entry_price,
        dry_run=ctx.dry_run,
    )

    if general_sell_result.success:
        print(f"✅ 매도 완료: {general_sell_result.quantity:.8f} @ {general_sell_result.price:,.0f}원")
    else:
        print(f"❌ 매도 실패: {general_sell_result.message}")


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


def _record_news_block(ctx: CycleContext, decision, indicators: dict, news_result, symbol: str):
    """뉴스 차단 이벤트 계측"""
    try:
        blocked_amount = decision.amount if decision.amount else ctx.balance * 0.5
        if LIVE_TEST_PARAMS.get('enabled', False):
            max_buy_ratio = LIVE_TEST_PARAMS.get('max_buy_ratio', 0.2)
            max_buy_krw = LIVE_TEST_PARAMS.get('max_buy_krw', 50000)
            blocked_amount = min(blocked_amount, ctx.balance * max_buy_ratio, max_buy_krw)
        min_order_krw = get_min_buy_order_krw()

        ma5 = indicators.get('MA5')
        ma20 = indicators.get('MA20')
        ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"

        news_count_total = len(news_result.news_items) if news_result.news_items else 0
        neg_match = re.search(r'(\d+)건', news_result.reason)
        news_count_negative = int(neg_match.group(1)) if neg_match else news_count_total

        tracker = get_news_block_tracker()
        tracker.record_block(
            symbol=symbol,
            effective_buy_krw=blocked_amount,
            min_order_krw=min_order_krw,
            news_count_total=news_count_total,
            news_count_negative=news_count_negative,
            decision_confidence=decision.confidence if decision.confidence else 0,
            trend=indicators.get('trend', 'N/A'),
            rsi=indicators.get('RSI', 0),
            ma_alignment=ma_alignment,
            block_reason=news_result.reason,
        )
    except Exception as e:
        print(f"[P1-509] 뉴스 차단 계측 실패 (무시): {e}")
