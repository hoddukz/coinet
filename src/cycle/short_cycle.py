# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/cycle/short_cycle.py

"""
SHORT 트랙 사이클 모듈
P2-REFACTOR Phase 3: main.py의 SHORT 트랙 로직 분리

run() 함수가 SHORT 트랙의 전체 로직을 실행:
- 시장 데이터 수집 → ctx.market_context, ctx.indicators에 저장
- SHORT 엔진 reconcile + 청산 체크
- AI 분석 (스로틀 + 캐시) → ctx.decision에 저장
- SHORT 엔진 진입 체크
"""

import traceback

from src.cycle import CycleContext, TrackResult, CycleResult, print_cycle_summary
from src.ai import TradingDecision, validate_decision, create_fallback_decision
from src.ai.base_provider import Action
from src.config import get_min_buy_order_krw
from src.state import short_position_state, ai_throttle_state, short_scan_state
from src.state.multi_positions import get_short_manager
from src.strategies.short_track import ExitReason as ShortExitReason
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
    for k in ("RSI", "rsi", "rsi_14", "RSI_14", "RSI14"):
        v = indicators.get(k)
        if v is not None:
            try:
                return float(v)
            except (ValueError, TypeError):
                continue
    return None


def _norm_expected_gain(x) -> float:
    """expected_gain_pct 정규화 (0.0 ~ 0.2 범위로)"""
    if x is None:
        return None
    try:
        v = float(x)
    except (ValueError, TypeError):
        return None
    if v > 1.0:
        v = v / 100.0
    if v <= 0 or v > 0.2:
        return None
    return round(v, 4)


def run(ctx: CycleContext) -> TrackResult:
    """
    SHORT 트랙 사이클 실행

    1. 시장 데이터 수집 → ctx.market_context, ctx.indicators 설정
    2. SHORT 엔진 reconcile + 청산 체크
    3. AI 분석 → ctx.decision, ctx.ai_failed 설정
    4. SHORT 엔진 진입 체크

    Returns:
        TrackResult: RETURN이면 사이클 종료, CONTINUE면 GENERAL 트랙 진행
    """
    symbol = ctx.symbol
    short_engine = ctx.short_engine

    # ========================================
    # 1. 시장 데이터 수집
    # ========================================
    print("📊 시장 데이터 분석 중...")
    try:
        context = ctx.analyzer.get_market_context(
            balance=ctx.balance,
            holdings=ctx.holdings,
            include_news=False,
        )

        short_total_krw = ctx.total_krw
        multi_ctx_short = get_multi_position_context("SHORT", short_total_krw)
        context.available_budget = multi_ctx_short["available_budget"]
        context.reserve_fund = multi_ctx_short["reserve_fund"]
        context.max_reserve_use = multi_ctx_short["max_reserve_use"]
        context.current_positions = multi_ctx_short["current_positions"]
        context.max_positions = multi_ctx_short["max_positions"]

    except Exception as e:
        print(f"❌ 시장 데이터 수집 실패: {e}")
        ctx.logger.log_error("시장 데이터 수집", e)
        return TrackResult(action=CycleResult.RETURN, reason="market_data_fail")

    # 지표 요약
    indicators = context.indicators
    print(f"  현재가: {context.current_price:,.0f}원")
    print(f"  RSI: {indicators.get('RSI', 'N/A'):.1f}")
    print(f"  추세: {indicators.get('trend', 'N/A')}")
    print(f"  24시간 변화: {indicators.get('price_change_24h', 0)*100:+.2f}%")
    print()

    ctx.logger.log_market_data(
        symbol,
        context.current_price,
        indicators.get('RSI', 50),
        indicators.get('trend', 'N/A'),
        indicators.get('price_change_24h', 0),
    )

    # ctx에 저장 (GENERAL 트랙에서 사용)
    ctx.market_context = context
    ctx.indicators = indicators

    # ========================================
    # 2. SHORT 엔진 설정 + reconcile
    # ========================================
    guard_result = short_engine.apply_live_guard(is_live=not ctx.dry_run)
    if guard_result == "EXIT_TEST_FLAGS":
        import sys
        sys.exit(1)
    short_engine.print_status_oneline()

    # 레짐 업데이트
    short_engine.update_regime()

    # 포지션 정합성 체크
    if short_engine.enabled:
        if ctx.dry_run:
            # DRY RUN: 실제 거래소 잔고가 없으므로 reconcile 스킵 (내부 상태만 신뢰)
            ctx.holdings = {}
            ctx.holdings_detail = {}
            print("[SHORT_RECONCILE] decision=KEEP reason=dry_run_skip")
        else:
            holdings = ctx.trader.get_holdings()
            holdings_detail = ctx.trader.get_holdings_detail()
            ctx.holdings = holdings
            ctx.holdings_detail = holdings_detail

            recent_sell_price_short = 0.0
            short_state = short_position_state.load_position()
            short_state_symbol = short_state.get("symbol") if short_state else None
            if short_state_symbol and holdings.get(short_state_symbol, 0) == 0:
                recent_sell_price_short = ctx.trader.get_recent_sell_price(short_state_symbol, lookback_hours=24) or 0.0
                print(f"[P1-619] short recent_sell_price lookup: symbol={short_state_symbol} price={recent_sell_price_short}")

            reconcile_result = short_engine.reconcile_position(
                holdings, dry_run=ctx.dry_run, notifier=ctx.notifier, holdings_detail=holdings_detail,
                recent_sell_price=recent_sell_price_short
            )
            if reconcile_result == "CLEARED":
                ctx.trading_stats.record_short_reconcile_clear()
            if reconcile_result == "ADOPTED":
                print(f"[SHORT_RECONCILE] 포지션 이어받기 완료 - 추가 매수 없이 청산 로직 편입")

            # SHORT 멀티포지션 reconcile
            short_multi_manager = get_short_manager()
            if short_multi_manager.get_open_positions():
                multi_results = short_multi_manager.reconcile_all(
                    holdings=holdings,
                    get_recent_sell_price_func=ctx.trader.get_recent_sell_price,
                )
                for pos_id, result in multi_results.items():
                    if result == "CLEARED":
                        ctx.trading_stats.record_short_reconcile_clear()
                        print(f"[SHORT_MULTI_RECONCILE] CLEARED id={pos_id}")

    # 포지션 상태 업데이트
    if short_engine.has_position():
        ctx.cycle_summary["pos"] = "OPEN"

    # ========================================
    # 2b. SHORT 청산 체크 (포지션 보유 시)
    # ========================================
    if short_engine.enabled:
        short_engine.print_status()

        if short_engine.has_position():
            exit_result = _check_short_exit(ctx, short_engine, context, symbol)
            if exit_result.action == CycleResult.RETURN:
                return exit_result

    # ========================================
    # 3. AI 분석 (스로틀 + 캐시)
    # ========================================
    decision, ai_failed = _run_short_ai(ctx, context, indicators, symbol)

    # ctx에 저장 (GENERAL 트랙에서 사용)
    ctx.decision = decision
    ctx.ai_failed = ai_failed

    # ========================================
    # 4. SHORT 엔진 독립 진입 체크
    # ========================================
    entry_result = _check_short_entry(ctx, short_engine, decision, indicators, context, symbol)
    if entry_result.action == CycleResult.RETURN:
        return entry_result

    # ========================================
    # 5. P2-REFACTOR Phase 5: SHORT 멀티심볼 분산 진입
    # ========================================
    diversify_result = _check_diversified_entry(ctx, short_engine, symbol)
    if diversify_result.action == CycleResult.RETURN:
        return diversify_result

    return TrackResult(action=CycleResult.CONTINUE)


def _check_short_exit(ctx: CycleContext, short_engine, context, symbol: str) -> TrackResult:
    """SHORT 포지션 청산 체크 (지정가 익절 + 시장가 청산)"""

    # 지정가 익절 체결 확인 (최우선)
    limit_tp_info = short_engine.get_limit_tp_info()
    if limit_tp_info["has_order"]:
        limit_filled, limit_fill_price = short_engine.check_limit_order_fill(ctx.trader)
        if limit_filled:
            executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
            limit_tp_result = executor.handle_limit_tp_fill(
                symbol=short_engine.get_position().symbol if short_engine.get_position() else symbol,
                short_engine=short_engine,
                fill_price=limit_fill_price,
            )
            if limit_tp_result.success:
                ctx.cycle_summary["exit"] = "LIMIT_TP"
                ctx.cycle_summary["reason"] = "limit_take_profit"
                ctx.cycle_summary["pos"] = "CLOSED"
                print_cycle_summary(ctx.cycle_summary)
                return TrackResult(action=CycleResult.RETURN, reason="LIMIT_TP")

    # 크로스 심볼 가드
    pos_for_guard = short_engine.get_position()
    if pos_for_guard and pos_for_guard.symbol != symbol:
        print(f"[SHORT_EXIT] CROSS_SYMBOL_GUARD state={pos_for_guard.symbol} cycle={symbol} → EXIT 스킵")
        should_exit = False
        exit_reason = ShortExitReason.NONE
        exit_msg = f"cross_symbol_guard state={pos_for_guard.symbol} cycle={symbol}"
    else:
        should_exit, exit_reason, exit_msg = short_engine.check_exit(
            current_price=context.current_price,
            ai_decision="HOLD",
        )

    if should_exit:
        print(f"\n[SHORT_ENGINE] 청산 신호: {exit_reason.value}")
        print(f"  상세: {exit_msg}")

        pos = short_engine.get_position()
        sell_qty = ctx.position if ctx.position > 0 else (pos.quantity if pos else 0)
        if pos and sell_qty > 0:
            print(f"🔴 SHORT 엔진 청산 실행: {sell_qty:.8f}")

            # 지정가 익절 주문 취소 (시장가 청산 전)
            limit_tp_info = short_engine.get_limit_tp_info()
            if limit_tp_info["has_order"]:
                print(f"[SHORT_LIMIT_TP] 시장가 청산 전 지정가 취소")
                short_engine.cancel_limit_order(ctx.trader)

            # CLOSING 상태 전환
            short_position_state.set_closing(reason=exit_reason.value)

            executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
            short_sell_result = executor.execute_sell(
                track="SHORT",
                symbol=symbol,
                quantity=sell_qty if ctx.position <= 0 else None,
                sell_all=ctx.position > 0,
                exit_reason=exit_reason.value,
                entry_price=pos.entry_price,
                short_engine=short_engine,
                short_exit_reason=exit_reason,
                dry_run=ctx.dry_run,
            )

            if short_sell_result.success:
                ctx.cycle_summary["exit"] = "EXIT"
                ctx.cycle_summary["reason"] = exit_reason.value
                ctx.cycle_summary["pos"] = "CLOSED"
                print_cycle_summary(ctx.cycle_summary)
                return TrackResult(action=CycleResult.RETURN, reason=f"SHORT EXIT ({exit_reason.value})")
            else:
                # SELL 재시도 정책
                print(f"[SHORT_TRADE][ERR] side=SELL code=FAIL msg={short_sell_result.message}")
                retry_status = short_engine.mark_sell_failed()
                retry_info = short_engine.get_sell_retry_info()
                ctx.trading_stats.record_short_sell_retry()
                if retry_status == "SAFE_HOLD":
                    print(f"[SHORT_SELL_RETRY] SAFE_HOLD activated - manual intervention required")
                    ctx.cycle_summary["exit"] = "SAFE_HOLD"
                    ctx.cycle_summary["reason"] = "sell_retry_exhausted"
                    if ctx.notifier:
                        send_deduped_alert(
                            ctx.notifier,
                            scope="SHORT",
                            symbol=symbol,
                            case="SAFE_HOLD",
                            message=f"SHORT SELL 재시도 초과\nsymbol={symbol}\nretry={retry_info['retry_count']}/{retry_info['max_retries']}\n수동 확인 필요",
                            context="SHORT_SELL_SAFE_HOLD"
                        )
                else:
                    print(f"[SHORT_SELL_RETRY] will retry next cycle (backoff={retry_info['backoff_sec']}s)")
                    ctx.cycle_summary["exit"] = "RETRY_PENDING"
                    ctx.cycle_summary["reason"] = f"sell_fail_retry_{retry_info['retry_count']}"
                    if ctx.notifier:
                        send_deduped_alert(
                            ctx.notifier,
                            scope="SHORT",
                            symbol=symbol,
                            case="SELL_RETRY",
                            message=short_sell_result.message,
                            context="SHORT 엔진 청산 실패 (재시도 예정)"
                        )

    return TrackResult(action=CycleResult.CONTINUE)


def _run_short_ai(ctx: CycleContext, context, indicators: dict, symbol: str):
    """SHORT AI 분석 (스로틀 + 캐시)"""
    _short_rsi = _pick_rsi(indicators) if indicators else None
    _short_price = context.current_price

    run_short_ai, short_ai_reason = ai_throttle_state.should_run_ai(
        "SHORT", symbol, _short_price, _short_rsi
    )

    ai_failed = False
    decision = None

    if run_short_ai:
        print(f"🧠 {ctx.ai.name} 분석 요청 중... [{short_ai_reason}]")
        try:
            decision = ctx.ai.analyze(context)
            decision = validate_decision(decision, balance=ctx.balance, min_order_amount=get_min_buy_order_krw())

            ai_throttle_state.record_ai_call("SHORT", symbol, _short_price, {
                "action": decision.action.value,
                "confidence": decision.confidence,
                "reason": decision.reason,
                "allocation": decision.allocation,
                "use_reserve": decision.use_reserve,
                "reserve_allocation": decision.reserve_allocation,
                "expected_gain_pct": decision.expected_gain_pct,
                "symbol": symbol,
            }, reason=short_ai_reason)

        except Exception as e:
            error_type = type(e).__name__
            decision = create_fallback_decision(
                symbol=symbol,
                error_type=error_type,
                error_msg=str(e),
                provider=ctx.ai.name,
            )
            ctx.logger.log_error("AI 분석", e)
            ai_failed = True

            if ctx.notifier:
                send_deduped_alert(
                    ctx.notifier,
                    scope="SYNC",
                    symbol=symbol,
                    case="AI_FAIL",
                    message=f"AI 분석 실패 ({error_type})",
                    context=f"{symbol} - HOLD로 처리됨"
                )
    else:
        cached = ai_throttle_state.get_cached_decision("SHORT", symbol)
        if cached:
            decision = TradingDecision(
                action=Action(cached.get("action", "HOLD")),
                symbol=symbol,
                confidence=cached.get("confidence", 0.0),
                reason=f"[CACHED] {cached.get('reason', '')}",
                allocation=cached.get("allocation", 1.0),
                use_reserve=cached.get("use_reserve", False),
                reserve_allocation=cached.get("reserve_allocation", 0.0),
                expected_gain_pct=cached.get("expected_gain_pct"),
            )
            print(f"[SHORT_AI_CACHE] ♻️ 캐시 사용 ({short_ai_reason}) → action={decision.action.value} confidence={decision.confidence:.0%}")
        else:
            decision = create_fallback_decision(
                symbol=symbol,
                error_type="NO_CACHE",
                error_msg="캐시 없음 - HOLD 폴백",
                provider=ctx.ai.name,
            )
            print(f"[SHORT_AI_CACHE] 캐시 없음 → HOLD ({short_ai_reason})")

    ctx.logger.log_ai_decision(
        ctx.ai.name,
        decision.action.value,
        decision.confidence,
        decision.reason,
    )

    # AI 판단 결과 출력
    print("\n" + "-" * 60)
    print("📋 AI 판단 결과")
    print("-" * 60)
    print(f"  액션: {decision.action.value}")
    print(f"  확신도: {decision.confidence:.0%}")
    print(f"  배분: {decision.allocation:.0%}")
    if decision.use_reserve:
        print(f"  예비자금: 사용 ({decision.reserve_allocation:.0%})")
    print(f"  이유: {decision.reason}")
    if decision.analysis and isinstance(decision.analysis, str):
        print(f"\n  [상세 분석]\n  {decision.analysis[:500]}...")
    print("-" * 60 + "\n")

    # 품질 추적
    ai_confidence_pct = decision.confidence * 100 if decision.confidence else 0
    price_is_zero = context.current_price == 0 or context.current_price is None
    if price_is_zero or ai_confidence_pct < 30:
        short_scan_state.increment_low_quality()
        if price_is_zero:
            print(f"[SHORT_SCAN_QUALITY] low quality: price=0")
        else:
            print(f"[SHORT_SCAN_QUALITY] low quality: confidence={ai_confidence_pct:.0f}%")
    else:
        short_scan_state.reset_low_quality()

    return decision, ai_failed


def _check_short_entry(ctx: CycleContext, short_engine, decision, indicators: dict, context, symbol: str) -> TrackResult:
    """SHORT 엔진 독립 진입 체크"""
    can_open_short, short_slot_reason = can_open_new_position("SHORT", symbol)
    if not can_open_short:
        print(f"[SHORT_MULTI] 진입 불가: {short_slot_reason}")

    if short_engine.enabled and not short_engine.has_position() and can_open_short:
        # 4H 캔들 가드 체크 (general_cycle에서 이동)
        candle_key = None
        if ctx.entry_guard_fn:
            can_enter, guard_reason, candle_key = ctx.entry_guard_fn(symbol, ctx.position_manager)
            if not can_enter:
                print(f"⏸️ 진입 가드에 의해 매수 차단됨: {guard_reason}")
                ctx.logger.log_policy_block("EntryGuard", guard_reason, f"candle_key={candle_key}")
                return TrackResult(action=CycleResult.CONTINUE, reason=f"entry_guard: {guard_reason}")

        ma5 = indicators.get('MA5')
        ma20 = indicators.get('MA20')
        ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"
        volatility_pct = abs(indicators.get('price_change_24h', 0)) * 100

        should_enter, engine_amount, entry_reason = short_engine.should_enter(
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

        if should_enter:
            alloc_result = calculate_buy_amount_from_decision(
                track="SHORT",
                total_krw=ctx.total_krw,
                allocation=decision.allocation,
                use_reserve=decision.use_reserve,
                reserve_allocation=decision.reserve_allocation,
                ai_confidence=decision.confidence,
                min_order_krw=get_min_buy_order_krw(),
            )

            if alloc_result.can_buy:
                final_amount = alloc_result.total_amount
                print(f"\n🟢 SHORT 진입 (AI 배분 {decision.allocation:.0%})")
                print(f"[SHORT_ALLOC] base={alloc_result.base_amount:,.0f} reserve={alloc_result.reserve_amount:,.0f} total={final_amount:,.0f}")
            else:
                retry_result = calculate_buy_amount_from_decision(
                    track="SHORT",
                    total_krw=ctx.total_krw,
                    allocation=1.0,
                    use_reserve=False,
                    reserve_allocation=0.0,
                    ai_confidence=decision.confidence,
                    min_order_krw=get_min_buy_order_krw(),
                )
                if retry_result.can_buy:
                    final_amount = retry_result.total_amount
                    print(f"[SHORT_ALLOC] ratio fallback={final_amount:,.0f}")
                else:
                    final_amount = engine_amount
                    print(f"[SHORT_ALLOC] ORDER_KRW fallback={final_amount:,.0f}")

            _rsi = _pick_rsi(indicators)
            _egp = _norm_expected_gain(decision.expected_gain_pct)
            entry_meta = {
                "rsi": _rsi,
                "rsi_slope": None,
                "expected_gain_pct": _egp,
                "ai_confidence": decision.confidence,
                "volatility_pct": volatility_pct,
            }
            print(f"[SHORT][META_DEBUG] raw_rsi={indicators.get('RSI')} raw_egp={decision.expected_gain_pct}")
            print(f"[SHORT][META_DEBUG] norm_rsi={_rsi} norm_egp={_egp}")

            executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
            short_buy_result = executor.execute_buy(
                track="SHORT",
                symbol=symbol,
                amount_krw=final_amount,
                entry_reason=entry_reason,
                short_engine=short_engine,
                entry_meta=entry_meta,
                allocation_pct=decision.allocation,
                used_reserve=decision.use_reserve,
                reserve_pct=decision.reserve_allocation,
                expected_gain_pct=decision.expected_gain_pct,
            )

            if short_buy_result.success:
                if ctx.entry_record_fn and candle_key:
                    ctx.entry_record_fn(symbol, candle_key, success=True)
                ctx.cycle_summary["entry"] = "ENTER"
                ctx.cycle_summary["pos"] = "OPEN"
                ctx.cycle_summary["reason"] = "short_engine_entry"
                print_cycle_summary(ctx.cycle_summary)
                return TrackResult(action=CycleResult.RETURN, reason="SHORT ENTRY 완료")
            else:
                if ctx.entry_record_fn and candle_key:
                    ctx.entry_record_fn(symbol, candle_key, success=False)
                ctx.cycle_summary["entry"] = "SKIP(buy_fail)"
                ctx.cycle_summary["reason"] = "short_engine_buy_fail"

    return TrackResult(action=CycleResult.CONTINUE)


# ========================================
# P2-REFACTOR Phase 5: SHORT 멀티심볼 분산 진입
# ========================================

def _check_diversified_entry(ctx: CycleContext, short_engine, primary_symbol: str) -> TrackResult:
    """
    SHORT 멀티심볼 분산 진입

    배치 AI에서 캐시된 BUY 신호가 있는 다른 심볼에 분산 진입.
    SHORT_DIVERSIFY_ENABLED=true 일 때만 동작.

    Args:
        ctx: 사이클 컨텍스트
        short_engine: SHORT 엔진
        primary_symbol: 이미 체크한 메인 심볼

    Returns:
        TrackResult: RETURN이면 진입 완료, CONTINUE면 다음 단계
    """
    import os

    diversify_enabled = os.getenv("SHORT_DIVERSIFY_ENABLED", "false").lower() in ("true", "1", "yes")
    if not diversify_enabled:
        return TrackResult(action=CycleResult.CONTINUE)

    try:
        top_n = int(os.getenv("SHORT_DIVERSIFY_TOP_N", "2"))
    except (ValueError, TypeError):
        top_n = 2

    candidates = ctx.short_candidates[:top_n] if ctx.short_candidates else []
    if not candidates:
        return TrackResult(action=CycleResult.CONTINUE)

    print(f"\n[SHORT_DIVERSIFY] checking {len(candidates)} candidates (top_n={top_n})")

    for cand_symbol in candidates:
        # 메인 심볼은 이미 체크 완료
        if cand_symbol == primary_symbol:
            continue

        # 슬롯 체크
        can_open, slot_reason = can_open_new_position("SHORT", cand_symbol)
        if not can_open:
            print(f"[SHORT_DIVERSIFY] {cand_symbol} SKIP: {slot_reason}")
            continue

        # 캐시된 AI 결정 조회
        cached = ai_throttle_state.get_cached_decision("SHORT", cand_symbol)
        if not cached:
            print(f"[SHORT_DIVERSIFY] {cand_symbol} SKIP: no cached decision")
            continue

        cached_action = cached.get("action", "HOLD")
        cached_confidence = cached.get("confidence", 0)

        if cached_action != "BUY":
            print(f"[SHORT_DIVERSIFY] {cand_symbol} SKIP: cached={cached_action}")
            continue

        if cached_confidence < 0.5:
            print(f"[SHORT_DIVERSIFY] {cand_symbol} SKIP: confidence={cached_confidence:.0%} < 50%")
            continue

        # 예산 계산: AI 배분을 TOP_N으로 분산
        alloc_result = calculate_buy_amount_from_decision(
            track="SHORT",
            total_krw=ctx.total_krw,
            allocation=cached.get("allocation", 1.0) / top_n,
            use_reserve=cached.get("use_reserve", False),
            reserve_allocation=cached.get("reserve_allocation", 0.0),
            ai_confidence=cached_confidence,
            min_order_krw=get_min_buy_order_krw(),
        )

        if not alloc_result.can_buy:
            print(f"[SHORT_DIVERSIFY] {cand_symbol} SKIP: insufficient budget")
            continue

        final_amount = alloc_result.total_amount

        _rsi_val = None  # 캐시 기반이므로 실시간 RSI 불가
        _egp = _norm_expected_gain(cached.get("expected_gain_pct"))
        entry_meta = {
            "rsi": _rsi_val,
            "rsi_slope": None,
            "expected_gain_pct": _egp,
            "ai_confidence": cached_confidence,
            "volatility_pct": 0,
        }

        print(f"\n[SHORT_DIVERSIFY] 🟢 {cand_symbol} 분산 진입 (confidence={cached_confidence:.0%})")
        print(f"[SHORT_DIVERSIFY] amount={final_amount:,.0f}")

        executor = OrderExecutor(ctx.trader, ctx.trading_stats, ctx.position_manager, ctx.notifier)
        buy_result = executor.execute_buy(
            track="SHORT",
            symbol=cand_symbol,
            amount_krw=final_amount,
            entry_reason=f"diversified_entry (AI BUY conf={cached_confidence:.0%})",
            short_engine=short_engine,
            entry_meta=entry_meta,
            allocation_pct=cached.get("allocation", 1.0) / top_n,
            used_reserve=cached.get("use_reserve", False),
            reserve_pct=cached.get("reserve_allocation", 0.0),
            expected_gain_pct=cached.get("expected_gain_pct"),
        )

        if buy_result.success:
            ctx.cycle_summary["entry"] = f"ENTER(diversify:{cand_symbol})"
            ctx.cycle_summary["pos"] = "OPEN"
            ctx.cycle_summary["reason"] = f"short_diversify_{cand_symbol}"
            print_cycle_summary(ctx.cycle_summary)
            return TrackResult(action=CycleResult.RETURN, reason=f"SHORT DIVERSIFY ENTRY {cand_symbol}")
        else:
            print(f"[SHORT_DIVERSIFY] {cand_symbol} 매수 실패: {buy_result.message}")

    return TrackResult(action=CycleResult.CONTINUE)
