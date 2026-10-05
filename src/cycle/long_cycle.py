# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/cycle/long_cycle.py

"""
LONG 트랙 사이클 모듈
P2-REFACTOR Phase 3: main.py의 LONG 트랙 로직 분리

run() 함수가 LONG 트랙의 전체 로직을 실행:
- LONG reconcile
- LONG AI 분석
- LONG EXIT 체크
- LONG ENTRY 체크
"""

import traceback
from datetime import datetime

from src.cycle import CycleContext, TrackResult, CycleResult
from src.ai import TradingDecision, validate_decision
from src.ai.base_provider import Action
from src.market_analyzer import MarketAnalyzer
from src.config import get_min_buy_order_krw
from src.state import long_position_state, ai_throttle_state
from src.state.multi_positions import get_long_manager
from src.strategies.long_track import get_long_strategy, LongAction, LongExitAction, LongExitReason
from src.strategies.multi_position_helper import (
    get_multi_position_context, can_open_new_position,
    calculate_buy_amount_from_decision,
)
from src.order_executor import OrderExecutor
from src.utils.alert_dedup import send_deduped_alert


def _pick_rsi(indicators: dict):
    """지표에서 RSI 값 추출"""
    if not indicators:
        return None
    rsi = indicators.get('RSI')
    if rsi is None or rsi == 'N/A':
        return None
    try:
        return float(rsi)
    except (ValueError, TypeError):
        return None


def run(ctx: CycleContext) -> TrackResult:
    """
    LONG 트랙 사이클 실행

    Returns:
        TrackResult: RETURN이면 사이클 종료, CONTINUE면 다음 트랙 진행
    """
    long_strategy = get_long_strategy(dry_run=ctx.dry_run)

    if not long_strategy.is_enabled():
        print("[LONG_CONFIG] enabled=false")
        return TrackResult(action=CycleResult.CONTINUE)

    print("\n" + "=" * 50)
    print("[LONG_CONFIG] enabled=true")
    print("=" * 50)

    try:
        # LIVE 가드 체크
        live_guard_ok, live_guard_reason = long_strategy.check_live_guard()
        if not live_guard_ok:
            print(f"[LONG_CONFIG][BLOCKED] {live_guard_reason}")
            print("[LONG_CONFIG] LONG 비활성화 → SHORT로 진행")
            print("=" * 50 + "\n")
            return TrackResult(action=CycleResult.CONTINUE)

        # 심볼별 독립 체크
        print(f"[LONG_CONFIG] checking symbols: {long_strategy.symbols}")

        for long_symbol in long_strategy.symbols:
            result = _run_long_symbol(ctx, long_strategy, long_symbol)
            if result.action == CycleResult.RETURN:
                return result

    except Exception as e:
        print(f"[LONG_CONFIG] ❌ 평가 실패: {e}")
        ctx.logger.log_error("LONG 트랙 평가", e)
        traceback.print_exc()

    print("=" * 50 + "\n")
    return TrackResult(action=CycleResult.CONTINUE)


def _run_long_symbol(ctx: CycleContext, long_strategy, long_symbol: str) -> TrackResult:
    """단일 LONG 심볼에 대한 사이클 실행"""
    print(f"\n[LONG] ─────────── {long_symbol} ───────────")

    long_analyzer = MarketAnalyzer(symbol=long_symbol)

    # LONG state 로드 및 노출 계산
    long_state = long_position_state.load_position()
    long_exposure_krw = 0
    if long_state and long_state.get("symbol") == long_symbol:
        state_qty = long_state.get("quantity", 0)
        state_price = long_state.get("entry_price", 0)
        long_exposure_krw = state_qty * state_price

    # Reconcile (state vs 실제 잔고)
    if ctx.dry_run:
        # DRY RUN: 실제 거래소 잔고가 없으므로 reconcile 스킵 (내부 상태만 신뢰)
        reconcile_result = long_position_state.ReconcileResult.KEEP
        reconcile_reason = "dry_run_skip"
        print(f"[LONG_RECONCILE] result=KEEP reason=dry_run_skip")
    else:
        actual_long_qty = ctx.holdings.get(long_symbol, 0) if ctx.holdings else 0
        actual_avg_price = 0
        if ctx.holdings_detail and long_symbol in ctx.holdings_detail:
            actual_avg_price = ctx.holdings_detail[long_symbol].get("avg_buy_price", 0)
        if actual_avg_price == 0 and actual_long_qty > 0:
            actual_avg_price = long_analyzer.get_current_price()

        recent_sell_price = 0.0
        if actual_long_qty == 0 and long_state and long_state.get("symbol") == long_symbol:
            recent_sell_price = ctx.trader.get_recent_sell_price(long_symbol, lookback_hours=24) or 0.0

        reconcile_result, reconcile_reason = long_position_state.reconcile_position(
            actual_qty=actual_long_qty,
            actual_symbol=long_symbol,
            actual_avg_price=actual_avg_price,
            dry_run=ctx.dry_run,
            recent_sell_price=recent_sell_price,
            trading_stats=ctx.trading_stats,
        )

    if reconcile_result != long_position_state.ReconcileResult.KEEP:
        long_state = long_position_state.load_position()
        if long_state:
            long_exposure_krw = long_state.get("quantity", 0) * long_state.get("entry_price", 0)
        else:
            long_exposure_krw = 0

        if reconcile_result == long_position_state.ReconcileResult.ADOPTED:
            print(f"[LONG_RECONCILE] 포지션 이어받기 완료 - 추가 매수 없이 청산 로직 편입")
        elif reconcile_result == long_position_state.ReconcileResult.CLEARED and ctx.notifier:
            send_deduped_alert(
                ctx.notifier,
                scope="LONG",
                symbol=long_symbol,
                case="GHOST_STATE",
                message=f"LONG 포지션 정합성 불일치\nstate=OPEN but actual=0\n자동 CLEARED 처리됨",
                context=reconcile_reason
            )
        elif reconcile_result == long_position_state.ReconcileResult.FIXED and ctx.notifier:
            send_deduped_alert(
                ctx.notifier,
                scope="LONG",
                symbol=long_symbol,
                case="QTY_DIFF",
                message=f"LONG 포지션 수량 불일치\nreason={reconcile_reason}\n자동 FIXED 처리됨",
                context="qty_mismatch"
            )

    # 멀티포지션 reconcile (첫 심볼에서만 실행)
    if long_symbol == long_strategy.symbols[0]:
        long_multi_manager = get_long_manager()
        if long_multi_manager.get_open_positions():
            multi_results = long_multi_manager.reconcile_all(
                holdings=ctx.holdings,
                get_recent_sell_price_func=ctx.trader.get_recent_sell_price,
                trading_stats=ctx.trading_stats,
                dry_run=ctx.dry_run,  # CLEANUP-R02 A1
            )
            for pos_id, result in multi_results.items():
                if result == "CLEARED":
                    print(f"[LONG_MULTI_RECONCILE] CLEARED id={pos_id}")

    # 상태 출력
    long_strategy.print_status(long_symbol, ctx.total_krw, long_exposure_krw)

    # ========================================
    # LONG 전용 AI 분석
    # ========================================
    long_ai_decision = "HOLD"
    long_ai_confidence = 0.0
    long_decision_ai = None
    current_price = long_analyzer.get_current_price()

    _long_pre_context = long_analyzer.get_market_context(
        balance=ctx.balance,
        holdings=ctx.holdings,
        include_news=False,
    )
    _long_rsi = _pick_rsi(_long_pre_context.indicators) if _long_pre_context else None

    run_long_ai, long_ai_reason = ai_throttle_state.should_run_ai(
        "LONG", long_symbol, current_price, _long_rsi
    )

    if run_long_ai:
        try:
            print(f"\n🧠 [LONG_AI] {ctx.ai.name} LONG 분석 요청 중... ({long_symbol}) [{long_ai_reason}]")
            context_long = _long_pre_context
            context_long.strategy = "LONG"

            multi_ctx = get_multi_position_context("LONG", ctx.total_krw)
            context_long.available_budget = multi_ctx["available_budget"]
            context_long.reserve_fund = multi_ctx["reserve_fund"]
            context_long.max_reserve_use = multi_ctx["max_reserve_use"]
            context_long.current_positions = multi_ctx["current_positions"]
            context_long.max_positions = multi_ctx["max_positions"]

            long_decision_ai = ctx.ai.analyze(context_long)
            long_decision_ai = validate_decision(long_decision_ai, balance=ctx.balance, min_order_amount=get_min_buy_order_krw())
            long_ai_decision = long_decision_ai.action.value
            long_ai_confidence = long_decision_ai.confidence * 100

            print(f"[LONG_AI] {long_ai_reason} → action={long_ai_decision} confidence={long_ai_confidence:.0f}% allocation={long_decision_ai.allocation:.0%}")
            if long_decision_ai.use_reserve:
                print(f"[LONG_AI] reserve: use={long_decision_ai.use_reserve} allocation={long_decision_ai.reserve_allocation:.0%}")
            print(f"[LONG_AI] reason: {long_decision_ai.reason}")

            ai_throttle_state.record_ai_call("LONG", long_symbol, current_price, {
                "action": long_ai_decision,
                "confidence": long_decision_ai.confidence,
                "reason": long_decision_ai.reason,
                "allocation": long_decision_ai.allocation,
                "use_reserve": long_decision_ai.use_reserve,
                "reserve_allocation": long_decision_ai.reserve_allocation,
                "expected_gain_pct": long_decision_ai.expected_gain_pct,
                "symbol": long_symbol,
            }, reason=long_ai_reason)

        except Exception as e:
            print(f"[LONG_AI][WARN] AI 분석 실패 - HOLD 폴백: {e}")
            long_ai_decision = "HOLD"
            long_ai_confidence = 0.0
            ctx.logger.log_error("LONG AI 분석", e)
    else:
        cached = ai_throttle_state.get_cached_decision("LONG", long_symbol)
        if cached:
            long_ai_decision = cached.get("action", "HOLD")
            long_ai_confidence = cached.get("confidence", 0.0) * 100
            long_decision_ai = TradingDecision(
                action=Action(cached.get("action", "HOLD")),
                symbol=long_symbol,
                confidence=cached.get("confidence", 0.0),
                reason=f"[CACHED] {cached.get('reason', '')}",
                allocation=cached.get("allocation", 1.0),
                use_reserve=cached.get("use_reserve", False),
                reserve_allocation=cached.get("reserve_allocation", 0.0),
                expected_gain_pct=cached.get("expected_gain_pct"),
            )
            print(f"[LONG_AI_CACHE] ♻️ 캐시 사용 ({long_ai_reason}) → action={long_ai_decision} confidence={long_ai_confidence:.0f}%")
        else:
            print(f"[LONG_AI_CACHE] 캐시 없음 → HOLD ({long_ai_reason})")

    # ========================================
    # LONG_EXIT 체크
    # ========================================
    if long_state and long_state.get("symbol") == long_symbol:
        exit_decision = long_strategy.evaluate_exit(
            long_symbol, current_price,
            ai_decision=long_ai_decision,
            ai_confidence=long_ai_confidence,
        )

        if exit_decision.action == LongExitAction.SELL:
            exit_reason_str = exit_decision.reason.value if exit_decision.reason else "unknown"
            is_partial = exit_decision.partial_sell_pct > 0
            print(f"\n[LONG_EXIT] decision=EXIT reason={exit_reason_str} partial={is_partial}")
            print(f"[LONG_EXIT] {exit_decision.reason_str}")
            print(f"[LONG_EXIT] profit_pct={exit_decision.profit_pct*100:+.2f}% hold_min={exit_decision.hold_minutes}")

            _sell_qty = long_state.get("quantity", 0) if long_state else 0

            if is_partial:
                # POST-7: 부분 매도 (TP1, TP2)
                partial_qty = _sell_qty * exit_decision.partial_sell_pct
                if partial_qty <= 0:
                    print(f"[LONG_EXIT][WARN] partial_qty=0, skip partial sell (qty={_sell_qty})")
                    return TrackResult(action=CycleResult.CONTINUE, reason="partial_qty_zero")
                print(f"[LONG_EXIT] partial sell: {exit_decision.partial_sell_pct*100:.0f}% = {partial_qty:.8f} of {_sell_qty:.8f}")

                executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
                long_sell_result = executor.execute_sell(
                    track="LONG",
                    symbol=long_symbol,
                    quantity=partial_qty,
                    sell_all=False,
                    exit_reason=exit_reason_str,
                    entry_price=exit_decision.entry_price,
                    long_strategy=long_strategy,
                    dry_run=ctx.dry_run,
                    exit_decision=exit_decision,
                    partial=True,
                )

                if long_sell_result.success:
                    # 부분 익절 기록 (포지션 유지)
                    _tp_stage_map = {LongExitReason.TP1: 1, LongExitReason.TP2: 2}
                    tp_stage = _tp_stage_map.get(exit_decision.reason)
                    if tp_stage is None:
                        print(f"[LONG_EXIT][WARN] unexpected partial reason={exit_decision.reason}, defaulting stage=1")
                        tp_stage = 1
                    long_position_state.record_partial_tp(
                        stage=tp_stage,
                        price=long_sell_result.price,
                        quantity=long_sell_result.quantity,
                    )
                    long_strategy.update_guardrail(exit_decision.profit_pct, is_sl=False)
                    print(f"\n[LONG_EXIT] TP{tp_stage} 부분 익절 완료 - 포지션 유지")
                    ctx.logger.log_cycle_end(f"LONG TP{tp_stage} partial ({exit_reason_str})")
                    return TrackResult(action=CycleResult.RETURN, reason=f"LONG TP{tp_stage} partial")
                else:
                    print(f"[LONG_EXIT][WARN] partial SELL failed: {long_sell_result.message}, will retry next cycle")
            else:
                # 전량 매도 (SL, TP3, SIGNAL, MaxHold, FORCE_EXIT)
                long_position_state.set_closing(reason=exit_reason_str)

                executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
                long_sell_result = executor.execute_sell(
                    track="LONG",
                    symbol=long_symbol,
                    quantity=_sell_qty if (ctx.dry_run and _sell_qty > 0) else None,
                    sell_all=not (ctx.dry_run and _sell_qty > 0),
                    exit_reason=exit_reason_str,
                    entry_price=exit_decision.entry_price,
                    long_strategy=long_strategy,
                    dry_run=ctx.dry_run,
                    exit_decision=exit_decision,
                )

                if long_sell_result.success:
                    is_sl = exit_decision.reason == LongExitReason.SL if exit_decision.reason else False
                    long_strategy.update_guardrail(exit_decision.profit_pct, is_sl=is_sl)
                    print("\n[LONG_EXIT] 청산 완료 - 이번 사이클 종료")
                    ctx.logger.log_cycle_end(f"LONG EXIT ({exit_reason_str})")
                    return TrackResult(action=CycleResult.RETURN, reason=f"LONG EXIT ({exit_reason_str})")
                else:
                    print(f"[LONG_EXIT][WARN] SELL failed: {long_sell_result.message}, will retry next cycle")
        else:
            print(f"[LONG_EXIT] decision=HOLD profit_pct={exit_decision.profit_pct*100:+.2f}%")

    # ========================================
    # LONG DCA 체크 (포지션 보유 + 미충족 트랜치)
    # ========================================
    if long_state and long_state.get("symbol") == long_symbol and long_strategy.dca_enabled:
        dca_decision = long_strategy.evaluate_dca(
            long_symbol, current_price, long_state,
            ai_decision=long_ai_decision, ai_confidence=long_ai_confidence,
        )
        if dca_decision and dca_decision.action == LongAction.BUY:
            dca_info = long_state.get("dca", {})
            next_tranche = dca_info.get("tranche_filled", 1) + 1

            executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
            dca_buy_result = executor.execute_buy(
                track="LONG",
                symbol=long_symbol,
                amount_krw=dca_decision.amount_krw,
                entry_reason=dca_decision.reason,
                long_strategy=long_strategy,
            )

            # 2026-10-05: 체결은 됐으나 일부 계통 기록이 실패하면 장부·상태가 어긋난다.

            # 롤백은 불가능하므로(이미 체결) **다음 진입을 멈추고 사람에게 알린다.**

            if getattr(dca_buy_result, 'write_failures', None):

                print(f"[ENTRY] 🔴 기록 불일치 {len(dca_buy_result.write_failures)}건 — 신규 진입 중단")

                ctx.entry_blocked = True

                ctx.entry_block_reason = "매수 기록 불일치: " + "; ".join(dca_buy_result.write_failures)


            if dca_buy_result.success:
                long_position_state.record_dca_fill(
                    tranche=next_tranche,
                    price=dca_buy_result.price,
                    quantity=dca_buy_result.quantity,
                    amount_krw=dca_decision.amount_krw,
                )
                print(f"[LONG_DCA] ✅ 트랜치 {next_tranche} 매수 완료")
                ctx.logger.log_cycle_end(f"LONG DCA tranche {next_tranche}")
                return TrackResult(action=CycleResult.RETURN, reason=f"LONG DCA tranche {next_tranche}")
            else:
                print(f"[LONG_DCA] ❌ 트랜치 {next_tranche} 매수 실패: {dca_buy_result.message}")

    # ========================================
    # LONG_ENTRY 체크
    # ========================================
    can_open_long, long_slot_reason = can_open_new_position("LONG", long_symbol)
    if not can_open_long:
        print(f"[LONG_MULTI] 진입 불가: {long_slot_reason}")

    if (not long_state or long_state.get("symbol") != long_symbol) and can_open_long:
        if long_strategy.test_force_enter:
            print(f"\n[LONG_ENTRY] FORCE_ENTER triggered (test flag)")
            long_decision_action = LongAction.BUY
            long_decision_reason = "LONG_TEST_FORCE_ENTER=true"
            long_decision_amount = long_strategy.order_krw
            long_decision_rsi = 0
        else:
            long_decision = long_strategy.evaluate(
                symbol=long_symbol,
                total_krw=ctx.total_krw,
                long_exposure_krw=long_exposure_krw,
                dry_run=ctx.dry_run,
                ai_decision=long_ai_decision,
                ai_confidence=long_ai_confidence,
            )
            long_decision_action = long_decision.action
            long_decision_reason = long_decision.reason
            long_decision_amount = long_decision.amount_krw
            long_decision_rsi = long_decision.rsi_1d

        print(f"\n[LONG_ENTRY] decision={long_decision_action.value}")
        print(f"[LONG_ENTRY] reason={long_decision_reason}")

        # CLEANUP-R02 Phase 2: 불변식 MAJOR면 신규 진입만 막는다.
        # 청산 로직은 이 위에서 이미 실행됐다 — 출구는 막지 않는다.
        if long_decision_action == LongAction.BUY and ctx.entry_blocked:
            print(f"[LONG_ENTRY] 🚫 차단 — 정합성 불변식 위반")
            print(f"[LONG_ENTRY]    {ctx.entry_block_reason}")
            ctx.cycle_summary["entry"] = "BLOCKED_INVARIANT"
            long_decision_action = LongAction.HOLD

        if long_decision_action == LongAction.BUY:
            print(f"\n[LONG_ENTRY] 🟢 매수 트리거 충족!")
            if long_decision_rsi > 0:
                print(f"[LONG_ENTRY] RSI(1D): {long_decision_rsi:.1f}")

            try:
                ai_alloc = long_decision_ai.allocation if long_decision_ai else 1.0
                ai_use_reserve = long_decision_ai.use_reserve if long_decision_ai else False
                ai_reserve_alloc = long_decision_ai.reserve_allocation if long_decision_ai else 0.0
                ai_conf = long_decision_ai.confidence if long_decision_ai else 0.0
            except Exception:
                ai_alloc, ai_use_reserve, ai_reserve_alloc, ai_conf = 1.0, False, 0.0, 0.0

            long_alloc_result = calculate_buy_amount_from_decision(
                track="LONG",
                total_krw=ctx.total_krw,
                allocation=ai_alloc,
                use_reserve=ai_use_reserve,
                reserve_allocation=ai_reserve_alloc,
                ai_confidence=ai_conf,
                min_order_krw=get_min_buy_order_krw(),
            )

            if long_alloc_result.can_buy:
                long_final_amount = long_alloc_result.total_amount
                print(f"[LONG_ALLOC] AI 배분={ai_alloc:.0%} base={long_alloc_result.base_amount:,.0f} reserve={long_alloc_result.reserve_amount:,.0f} total={long_final_amount:,.0f}")
            else:
                retry_result = calculate_buy_amount_from_decision(
                    track="LONG",
                    total_krw=ctx.total_krw,
                    allocation=1.0,
                    use_reserve=False,
                    reserve_allocation=0.0,
                    ai_confidence=ai_conf,
                    min_order_krw=get_min_buy_order_krw(),
                )
                if retry_result.can_buy:
                    long_final_amount = retry_result.total_amount
                    print(f"[LONG_ALLOC] ratio fallback={long_final_amount:,.0f}")
                else:
                    long_final_amount = long_decision_amount
                    print(f"[LONG_ALLOC] ORDER_KRW fallback={long_final_amount:,.0f}")

            print(f"[LONG_ENTRY] 주문 금액: {long_final_amount:,.0f}원")

            executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
            try:
                alloc_pct = long_decision_ai.allocation if long_decision_ai else 1.0
                use_rsv = long_decision_ai.use_reserve if long_decision_ai else False
                rsv_pct = long_decision_ai.reserve_allocation if long_decision_ai else 0.0
            except Exception:
                alloc_pct, use_rsv, rsv_pct = 1.0, False, 0.0

            long_buy_result = executor.execute_buy(
                track="LONG",
                symbol=long_symbol,
                amount_krw=long_final_amount,
                entry_reason=long_decision_reason,
                long_strategy=long_strategy,
                allocation_pct=alloc_pct,
                used_reserve=use_rsv,
                reserve_pct=rsv_pct,
            )

            # 2026-10-05: 체결은 됐으나 일부 계통 기록이 실패하면 장부·상태가 어긋난다.
            # 롤백은 불가능하므로(이미 체결) **다음 진입을 멈추고 사람에게 알린다.**
            if getattr(long_buy_result, 'write_failures', None):
                print(f"[ENTRY] 🔴 기록 불일치 {len(long_buy_result.write_failures)}건 — 신규 진입 중단")
                ctx.entry_blocked = True
                ctx.entry_block_reason = "매수 기록 불일치: " + "; ".join(long_buy_result.write_failures)

            if long_buy_result.success:
                # P2-REFACTOR: DCA 초기화 (DCA 활성 시 트랜치 1 기록)
                if long_strategy.dca_enabled:
                    long_position_state.init_dca_info(
                        total_tranches=long_strategy.dca_tranches,
                        first_price=long_buy_result.price,
                        first_quantity=long_buy_result.quantity,
                        first_amount_krw=long_final_amount,
                    )
                print("\n[LONG_ENTRY] ✅ LONG 매수 완료 - 이번 사이클 종료")
                ctx.logger.log_cycle_end("LONG ENTRY 완료")
                return TrackResult(action=CycleResult.RETURN, reason="LONG ENTRY 완료")
            else:
                print(f"[LONG_ENTRY] ❌ 매수 실패: {long_buy_result.message}")
        elif long_decision_action == LongAction.HOLD:
            print(f"[LONG_ENTRY] ⏸️ HOLD - 다음 심볼 체크")
        else:
            print(f"[LONG_ENTRY] ⏭️ SKIP - 다음 심볼 체크")
    else:
        if long_state and long_state.get("symbol") == long_symbol:
            print(f"[LONG_ENTRY] SKIP - 이미 포지션 보유 중 (symbol={long_symbol})")

    return TrackResult(action=CycleResult.CONTINUE)
