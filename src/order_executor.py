# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/order_executor.py

"""
OrderExecutor - 매수/매도 공통 실행기
P2-REFACTOR Phase 2: 7개 매수/매도 경로를 1개로 통합

매수 실행 후:
  1. trader.execute_buy()
  2. trading_stats.record_buy()
  3. 트랙별 상태 저장 (long_position_state / short_engine)
  4. position_manager 등록 (해당 시)
  5. multi_position 기록
  6. position_history 기록
  7. 텔레그램 알림

매도 실행 후:
  1. trader.execute_sell()
  2. trading_stats.record_trade()
  3. 트랙별 상태 정리
  4. position_manager 정리
  5. multi_position 정리
  6. 텔레그램 알림
"""

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from src.utils.logger import get_logger
from src.trading.pnl import compute_pnl, compute_pnl_pct  # X-08: 손익 계산 단일 진입점


@dataclass
class BuyResult:
    """매수 실행 결과"""
    success: bool
    symbol: str = ""
    price: float = 0
    quantity: float = 0
    amount: float = 0
    fee: float = 0
    message: str = ""
    uuid: Optional[str] = None
    # 2026-10-05: 체결은 성공했으나 일부 계통 기록이 실패한 경우.
    # 비어있지 않으면 **장부·상태가 어긋난 상태**이므로 호출부가 신규 진입을 멈춰야 한다.
    # (체결 롤백은 불가능하므로 success=False로 만들지 않는다 — 포지션은 실재한다)
    write_failures: list = field(default_factory=list)


@dataclass
class SellResult:
    """매도 실행 결과"""
    success: bool
    symbol: str = ""
    price: float = 0
    quantity: float = 0
    amount: float = 0
    fee: float = 0
    pnl: float = 0
    pnl_pct: float = 0
    message: str = ""
    exit_reason: str = ""


class OrderExecutor:
    """매수/매도 공통 실행기 - 모든 트랙(LONG/SHORT/GENERAL/HALT)에서 사용"""

    def __init__(self, trader, trading_stats, position_manager, notifier=None):
        """
        Args:
            trader: Trader 인스턴스
            trading_stats: TradingStats 인스턴스
            position_manager: PositionManager 인스턴스
            notifier: TelegramNotifier 인스턴스 (선택)
        """
        self.trader = trader
        self.trading_stats = trading_stats
        self.position_manager = position_manager
        self.notifier = notifier
        self.logger = get_logger()

    # ========================================
    # 매수 실행
    # ========================================
    def execute_buy(
        self,
        *,
        track: str,
        symbol: str,
        amount_krw: float,
        entry_reason: str = "",
        # LONG 전용
        long_strategy=None,
        # SHORT 전용
        short_engine=None,
        entry_meta: dict = None,
        ai_decision=None,
        # 멀티포지션 기록용
        allocation_pct: float = 1.0,
        used_reserve: bool = False,
        reserve_pct: float = 0.0,
        # 지정가 익절 (SHORT)
        expected_gain_pct: float = None,
    ) -> BuyResult:
        """
        통합 매수 실행

        Args:
            track: "LONG" | "SHORT" | "GENERAL"
            symbol: 종목 심볼
            amount_krw: 매수 금액 (원)
            entry_reason: 진입 사유
            long_strategy: LongStrategy 인스턴스 (LONG 트랙 전용)
            short_engine: ShortEngine 인스턴스 (SHORT 트랙 전용)
            entry_meta: SHORT 진입 메타데이터
            ai_decision: AI TradingDecision (GENERAL 트랙 등)
            allocation_pct: AI 배분율
            used_reserve: 예비자금 사용 여부
            reserve_pct: 예비자금 배분율
            expected_gain_pct: AI 예측 상승률 (SHORT 지정가 익절용)
        """
        track = track.upper()

        # GENERAL 트랙의 실제 포지션 타입 결정 (multi_position, position_history 기록용)
        effective_track = track
        if track == "GENERAL":
            effective_track = "SHORT" if (short_engine and short_engine.enabled) else "LONG"

        # 1. trader.execute_buy()
        result = self.trader.execute_buy(symbol, amount_krw)

        if not result.success:
            print(f"[OrderExecutor][{track}] BUY FAILED: {result.message}")
            self.logger.log_trade_execution(
                "BUY", symbol, 0, 0, amount_krw, False,
                f"[{track}] {result.message}"
            )
            if self.notifier:
                self.notifier.send_error_alert(result.message, f"{track} 매수 실패")
            return BuyResult(success=False, symbol=symbol, message=result.message)

        fee = getattr(result, 'fee', 0) or 0
        order_id = getattr(result, 'order_id', 'N/A') or 'N/A'
        print(f"[OrderExecutor][{track}] BUY OK symbol={symbol} qty={result.quantity:.8f} price={result.price:,.0f} krw={amount_krw:,.0f} fee={fee:.0f}")

        # ════════════════════════════════════════════════════════
        # 매수 기록 — 전부 반영 보장 + 실패 시 즉시 중단
        #
        # 2026-10-05: 체결은 이미 거래소에서 끝났으므로 **롤백이 불가능하다.**
        # 따라서 "원자성"이 아니라 **"전 계통 반영 보장 + 실패를 숨기지 않기"**가 해법이다.
        #
        # 기존 문제:
        #   - 장부·단일계통은 try 없음 → 실패 시 예외가 위로 터져 BuyResult 미반환
        #   - position_manager·멀티계통은 `except: 계속` → **조용히 어긋난 채 진행**
        #     (A1 버그가 정확히 이 형태였다)
        #   - 불일치를 다음 사이클(최대 30분)에야 발견
        #
        # 수정:
        #   - 각 쓰기의 성공/실패를 수집한다 (중간에 끊지 않는다 — 포지션은 실재하므로
        #     최대한 많은 계통에 반영하는 것이 안전하다)
        #   - 끝에서 **즉시 검증**하고, 실패가 있으면 경고 + BuyResult에 표시
        #   - 조용히 넘어가지 않는다
        # ════════════════════════════════════════════════════════
        _write_failures = []

        # 2. trading_stats.record_buy() — 장부
        try:
            self.trading_stats.record_buy(symbol, result.amount)
        except Exception as e:
            _write_failures.append(f"ledger: {e}")
            print(f"[OrderExecutor][{track}][ERROR] 장부 기록 실패: {e}")

        # 2b. trades/ 기록 — 매수 (2026-11-07, 섀도 모드)
        #
        # 기존 장부는 **청산만** 기록한다. 매수는 open_buy_costs 에 금액만 남고
        # 거래 단위 레코드가 없어서 7/31 매수 미차감 같은 사건을 추적하기 어려웠다.
        # 여기서 매수를 남긴다 — side 로 양쪽이 갖춰진다.
        #
        # 장부 갱신 **뒤**에 둔다 (balance_after 가 정확해야 한다).
        # 실패해도 _write_failures 에만 넣고 매수를 되돌리지 않는다 — 포지션은 실재한다.
        try:
            from src.records import write_trade
            write_trade(
                exchange="coin",
                side="BUY",
                symbol=symbol,
                price=result.price,
                quantity=result.quantity,
                amount=result.amount,
                fee=result.fee,
                track=effective_track,
                reason=entry_reason,
                balance_after=self.trading_stats._get_today_stats().get("ending_balance"),
                dry_run=bool(result.is_dry_run),
            )
        except Exception as e:
            _write_failures.append(f"trades_log: {e}")
            print(f"[OrderExecutor][{track}][WARN] trades 기록 실패: {e}")

        # 3. 트랙별 상태 저장 (단일 계통)
        try:
            if track == "LONG":
                self._record_long_buy(symbol, result, entry_reason, long_strategy)
            elif track == "SHORT":
                self._record_short_buy(symbol, result, entry_reason, short_engine, entry_meta)
            elif track == "GENERAL":
                self._record_general_buy(symbol, result, short_engine)
        except Exception as e:
            _write_failures.append(f"single_state: {e}")
            print(f"[OrderExecutor][{track}][ERROR] 단일 계통 기록 실패: {e}")

        # 4. position_manager 등록 (LONG, GENERAL만 — SHORT는 short_engine SSOT)
        if track in ("LONG", "GENERAL"):
            try:
                pos_type = effective_track  # GENERAL → 실제 타입(SHORT/LONG)
                self.position_manager.open_position(
                    symbol=symbol,
                    entry_price=result.price,
                    quantity=result.quantity,
                    position_type=pos_type,
                )
            except Exception as e:
                _write_failures.append(f"position_manager: {e}")
                print(f"[OrderExecutor][{track}][ERROR] PositionManager 등록 실패: {e}")

        # 5. multi_position 기록 (모든 트랙)
        try:
            from src.strategies.multi_position_helper import record_position_opened
            record_position_opened(
                track=effective_track,
                symbol=symbol,
                entry_price=result.price,
                quantity=result.quantity,
                entry_reason=entry_reason,
                allocation_pct=allocation_pct,
                used_reserve=used_reserve,
                reserve_pct=reserve_pct,
            )
        except Exception as e:
            _write_failures.append(f"multi_position: {e}")
            print(f"[OrderExecutor][{track}][ERROR] 멀티 계통 기록 실패: {e}")

        # 5-1. 🔴 즉시 검증 — 다음 사이클(최대 30분)을 기다리지 않는다
        if _write_failures:
            _msg = (f"매수 기록 {len(_write_failures)}건 실패 — "
                    f"{symbol} {result.quantity:.8f} @ {result.price:,.0f}\n"
                    + "\n".join(f"  · {f}" for f in _write_failures)
                    + "\n⚠️ 체결은 완료됐으나 일부 계통에 반영되지 않았습니다. "
                      "수동 확인이 필요합니다.")
            print(f"[OrderExecutor][{track}][🔴 INCONSISTENT]\n{_msg}")
            # 2026-11-07: error.log 연결
            try:
                self.logger.log_critical(f"장부 대조[{track}]", "기록 불일치", _msg)
            except Exception:
                pass
            if self.notifier:
                try:
                    self.notifier.send_error_alert(_msg, f"{track} 매수 기록 불일치")
                except Exception as _e:
                    print(f"[OrderExecutor][WARN] 알림 실패: {_e}")

        # 7. SHORT 통계 기록
        if track == "SHORT":
            self.trading_stats.record_short_entry()

        # 8. 로그 기록
        self.logger.log_trade_execution(
            "BUY", symbol, result.price, result.quantity,
            result.amount, True,
            f"[{track}] {entry_reason}"
        )

        # 9. 텔레그램 알림
        if self.notifier:
            reason_prefix = f"[{track}]" if track != "GENERAL" else ""
            display_reason = f"{reason_prefix} {entry_reason}" if reason_prefix else (ai_decision.reason if ai_decision else entry_reason)
            self.notifier.send_trade_alert(
                action="BUY",
                symbol=symbol,
                price=result.price,
                quantity=result.quantity,
                amount=result.amount,
                reason=display_reason,
            )

        return BuyResult(
            success=True,
            symbol=symbol,
            price=result.price,
            quantity=result.quantity,
            amount=result.amount,
            fee=fee,
            uuid=result.uuid,
            write_failures=_write_failures,  # 2026-10-05: 기록 불일치를 호출부에 전달
        )

    def _record_long_buy(self, symbol, result, entry_reason, long_strategy):
        """LONG 트랙 매수 상태 기록"""
        from src.state import long_position_state

        # long_position_state 저장
        long_position_state.save_position(
            symbol=symbol,
            entry_price=result.price,
            entry_time=datetime.now(),
            quantity=result.quantity,
            entry_reason=entry_reason,
            meta={"uuid_buy": result.uuid or "", "source": "LONG_ENGINE"},
        )

        # long_strategy 매수 기록 (cooldown용)
        if long_strategy:
            long_strategy.record_buy(
                symbol=symbol,
                price=result.price,
                reason=entry_reason,
            )

    def _record_short_buy(self, symbol, result, entry_reason, short_engine, entry_meta):
        """SHORT 트랙 매수 상태 기록"""
        if not short_engine:
            print(f"[OrderExecutor][SHORT][WARN] short_engine is None")
            return

        # short_engine 포지션 등록 (SSOT)
        short_engine.open_position(symbol, result.price, result.quantity, entry_meta=entry_meta)

    def _record_general_buy(self, symbol, result, short_engine):
        """GENERAL 트랙 매수 상태 기록"""
        # SHORT 엔진 포지션 등록 (활성화된 경우)
        if short_engine and short_engine.enabled:
            from src.ai.base_provider import TradingDecision
            entry_meta = {}  # GENERAL 트랙에서는 빈 메타
            short_engine.open_position(symbol, result.price, result.quantity, entry_meta=entry_meta)

    # ========================================
    # 매도 실행
    # ========================================
    def execute_sell(
        self,
        *,
        track: str,
        symbol: str,
        quantity: float = None,
        sell_all: bool = False,
        exit_reason: str = "",
        entry_price: float = 0,
        # 트랙별 상태 정리 대상
        short_engine=None,
        short_exit_reason=None,
        long_strategy=None,
        # DRY RUN 참조
        dry_run: bool = True,
        # 추가 정보
        exit_decision=None,
        # POST-7: 부분 매도
        partial: bool = False,
    ) -> SellResult:
        """
        통합 매도 실행

        Args:
            track: "LONG" | "SHORT" | "GENERAL" | "HALT"
            symbol: 종목 심볼
            quantity: 매도 수량 (None이면 sell_all=True 사용)
            sell_all: 전량 매도 여부
            exit_reason: 청산 사유 문자열
            entry_price: 진입가 (PnL 계산용)
            short_engine: ShortEngine (SHORT 트랙)
            short_exit_reason: ShortExitReason enum (SHORT 트랙)
            long_strategy: LongStrategy (LONG 트랙)
            dry_run: DRY RUN 여부
            exit_decision: LONG exit_decision 객체 (profit_pct 등)
        """
        track = track.upper()

        # 1. trader.execute_sell()
        if sell_all or quantity is None:
            result = self.trader.execute_sell(symbol, sell_all=True)
        else:
            result = self.trader.execute_sell(symbol, quantity=quantity)

        if not result.success:
            print(f"[OrderExecutor][{track}] SELL FAILED: {result.message}")

            # LONG/SHORT: CLOSING → OPEN 롤백 (partial 매도는 set_closing 안 했으므로 스킵)
            if track == "LONG" and not partial:
                from src.state import long_position_state
                long_position_state.rollback_closing()
            elif track == "SHORT":
                from src.state import short_position_state
                short_position_state.rollback_closing()

            return SellResult(
                success=False,
                symbol=symbol,
                message=result.message,
                exit_reason=exit_reason,
            )

        # PnL 계산
        pnl = 0
        pnl_pct = 0
        if entry_price > 0:
            # X-08 (2026-10-05): 손익은 **여기서 딱 한 번** 계산한다.
            # 아래 record_trade / _cleanup_* 로 이 값을 넘겨 재계산을 막는다.
            # `sell_fee`에 거래소가 준 실제 수수료를 쓴다 — LIVE에서 추정과
            # 실제가 어긋나면 장부와 히스토리가 달라지기 때문이다.
            _sell_fee = getattr(result, 'fee', 0) or 0
            pnl = compute_pnl(entry_price, result.price, result.quantity,
                              sell_fee=_sell_fee)
            _cost = entry_price * result.quantity
            pnl_pct = (pnl / _cost * 100) if _cost > 0 else 0
        elif exit_decision and hasattr(exit_decision, 'profit_pct'):
            pnl_pct = exit_decision.profit_pct * 100
            if hasattr(exit_decision, 'entry_price') and exit_decision.entry_price > 0:
                # X-08: 수수료 미반영이었음 → 단일 진입점으로 교체
                pnl = compute_pnl(exit_decision.entry_price, result.price, result.quantity)

        fee = getattr(result, 'fee', 0) or 0
        print(f"[OrderExecutor][{track}] SELL OK symbol={symbol} qty={result.quantity:.8f} price={result.price:,.0f} pnl_pct={pnl_pct:+.2f}% pnl_krw={pnl:+,.0f} fee={fee:.0f}")

        # 2. trading_stats.record_trade()
        effective_entry = entry_price
        if effective_entry <= 0 and exit_decision and hasattr(exit_decision, 'entry_price'):
            effective_entry = exit_decision.entry_price
        if effective_entry > 0:
            self.trading_stats.record_trade(
                symbol=symbol,
                entry_price=effective_entry,
                exit_price=result.price,
                quantity=result.quantity,
                exit_reason=exit_reason,
                sell_fee=fee,
                partial=partial,
                pnl=pnl,  # X-08: 위에서 1회 계산한 값. 장부가 재계산하지 않는다
            )

        # 3. 트랙별 상태 정리
        if track == "LONG":
            self._cleanup_long_sell(symbol, result, exit_reason, long_strategy, pnl, pnl_pct, partial=partial)
        elif track == "SHORT":
            self._cleanup_short_sell(symbol, result, exit_reason, short_engine, short_exit_reason, pnl)
        elif track == "GENERAL":
            self._cleanup_general_sell(symbol, result, exit_reason, pnl, pnl_pct)
        elif track == "HALT":
            self._cleanup_halt_sell(symbol, result, exit_reason)

        # 4. 로그 기록
        self.logger.log_trade_execution(
            "SELL", symbol, result.price, result.quantity,
            result.amount, True,
            f"[{track}] {exit_reason}"
        )

        # 5. 텔레그램 알림
        if self.notifier:
            reason_prefix = f"[{track}]" if track != "GENERAL" else ""
            display_reason = f"{reason_prefix} {exit_reason}" if reason_prefix else (ai_decision.reason if 'ai_decision' in dir() else exit_reason)
            self.notifier.send_trade_alert(
                action="SELL",
                symbol=symbol,
                price=result.price,
                quantity=result.quantity,
                amount=result.amount,
                reason=f"[{track}] {exit_reason}",
                pnl=pnl,
                pnl_pct=pnl_pct,
            )

        return SellResult(
            success=True,
            symbol=symbol,
            price=result.price,
            quantity=result.quantity,
            amount=result.amount,
            fee=fee,
            pnl=pnl,
            pnl_pct=pnl_pct,
            exit_reason=exit_reason,
        )

    def _cleanup_long_sell(self, symbol, result, exit_reason, long_strategy, pnl, pnl_pct, partial: bool = False):
        """LONG 매도 후 상태 정리 (POST-7: partial 지원)"""
        from src.state import long_position_state
        from src.position_manager import ExitReason

        if partial:
            # POST-7: 부분 매도 — record_partial_tp()는 long_cycle.py에서 호출
            # 포지션 유지, state 삭제 안 함 (close_position() 호출 금지)
            print(f"[OrderExecutor][LONG] partial sell cleanup: qty={result.quantity:.8f} price={result.price:,.0f}")

            # fix/partial-tp-and-rule-gate: 부분 익절 히스토리 누락 수정
            # close_position()의 history_record와 동일한 키 구성 + partial=True 추가
            try:
                from src.state.position_history import append_history
                state_data = long_position_state.load_position()
                entry_price_hist = state_data.get("entry_price", 0) if state_data else 0
                entry_time_hist = state_data.get("entry_time", "") if state_data else ""
                entry_reason_hist = state_data.get("entry_reason", "") if state_data else ""
                # HISTORY-SCHEMA-R01 (2026-11-07): 조립은 build_history_record 한 곳에서만
                from src.state.position_history import build_history_record
                history_record = build_history_record(
                    track="LONG",
                    symbol=symbol,
                    entry_price=entry_price_hist,
                    exit_price=result.price,
                    quantity=result.quantity,  # 부분 청산 수량
                    entry_time=entry_time_hist,
                    exit_reason=exit_reason,
                    # pnl/pnl_pct: execute_sell()이 매수+매도 수수료를 차감해 산출한 값
                    pnl=pnl,
                    pnl_pct=pnl_pct,
                    entry_reason=entry_reason_hist,
                    highest_price=(state_data.get("highest_price") if state_data else None),
                    meta=(state_data.get("meta") if state_data else None),
                    extras={"partial": True},
                )
                append_history(history_record)
            except Exception as e:
                print(f"[OrderExecutor][LONG][WARN] partial history append failed: {e}")

            # long_strategy 매도 기록 (통계용)
            if long_strategy:
                long_strategy.state_manager.record_sell(
                    symbol=symbol,
                    price=result.price,
                    reason=exit_reason,
                    pnl=pnl,
                    pnl_pct=pnl_pct,
                )
            return

        # 전량 매도: 기존 로직
        # long_position_state CLOSED + 히스토리
        long_position_state.close_position(
            reason=exit_reason,
            exit_price=result.price,
            exit_quantity=result.quantity,
            pnl=pnl,  # X-08: execute_sell에서 1회 계산한 값 — state가 재계산하지 않는다
        )

        # PositionManager 정리
        pos = self.position_manager.get_position(symbol)
        if pos and pos.is_long:
            self.position_manager.close_position(symbol, ExitReason.TAKE_PROFIT)

        # 멀티 포지션 매니저 정리
        self._close_multi_position("LONG", symbol, result.price, result.quantity, exit_reason)

        # long_strategy 매도 기록
        if long_strategy:
            long_strategy.state_manager.record_sell(
                symbol=symbol,
                price=result.price,
                reason=exit_reason,
                pnl=pnl,
                pnl_pct=pnl_pct,
            )

    def _cleanup_short_sell(self, symbol, result, exit_reason, short_engine, short_exit_reason, pnl):
        """SHORT 매도 후 상태 정리"""
        # short_engine 포지션 정리
        if short_engine:
            pos = short_engine.get_position()
            if pos:
                short_engine.close_position(short_exit_reason or short_engine._get_exit_reason_enum(exit_reason), trader=self.trader, exit_price=result.price)

                # SHORT 청산 통계
                holding_minutes = (datetime.now() - pos.entry_time).total_seconds() / 60
                self.trading_stats.record_short_exit(pnl, holding_minutes)

        # 멀티 포지션 매니저 정리
        self._close_multi_position("SHORT", symbol, result.price, result.quantity, exit_reason)

        # SELL 성공 시 재시도 상태 초기화
        if short_engine:
            short_engine.mark_sell_success()

    def _cleanup_general_sell(self, symbol, result, exit_reason, pnl, pnl_pct):
        """GENERAL 매도 후 상태 정리"""
        from src.state import long_position_state, short_position_state
        from src.position_manager import ExitReason
        from src.state.multi_positions import get_long_manager, get_short_manager

        # LONG 포지션 정리
        if self.position_manager.has_position(symbol):
            pos = self.position_manager.close_position(symbol, ExitReason.AI_SIGNAL)
            if pos and pnl == 0:
                # X-08: 수수료 미반영이었음 → 단일 진입점으로 교체
                pnl = compute_pnl(pos.entry_price, result.price, result.quantity)
                pnl_pct = compute_pnl_pct(pos.entry_price, result.price, result.quantity) * 100

        # LONG position_state 닫기
        long_state = long_position_state.load_position()
        if long_state and long_state.get("status") == "OPEN" and long_state.get("symbol") == symbol:
            long_position_state.close_position(reason="ai_sell", exit_price=result.price, pnl=pnl)  # X-08
            print(f"[OrderExecutor][GENERAL] LONG state 닫힘")
            # LONG 멀티포지션도 닫기
            long_mgr = get_long_manager()
            long_pos_data = long_mgr.get_position_by_symbol(symbol)
            if long_pos_data:
                long_mgr.close_position(long_pos_data.get("id"), "ai_sell", result.price, record_history=False, pnl=pnl)  # X-08

        # SHORT position_state 닫기
        short_state = short_position_state.load_position()
        if short_state and short_state.get("status") == "OPEN" and short_state.get("symbol") == symbol:
            s_entry_price = short_state.get("entry_price", 0)
            if s_entry_price > 0 and pnl == 0:
                # X-08: 수수료 미반영이었음 → 단일 진입점으로 교체
                pnl = compute_pnl(s_entry_price, result.price, result.quantity)
                pnl_pct = compute_pnl_pct(s_entry_price, result.price, result.quantity) * 100
            short_position_state.close_position(reason="ai_sell", exit_price=result.price, pnl=pnl)  # X-08
            print(f"[OrderExecutor][GENERAL] SHORT state 닫힘")
            # SHORT 멀티포지션도 닫기
            short_mgr = get_short_manager()
            pos_data = short_mgr.get_position_by_symbol(symbol)
            if pos_data:
                short_mgr.close_position(pos_data.get("id"), "ai_sell", result.price, record_history=False, pnl=pnl)  # X-08

    def _cleanup_halt_sell(self, symbol, result, exit_reason):
        """HALT(긴급 손절) 매도 후 상태 정리"""
        from src.position_manager import ExitReason
        from src.state import long_position_state, short_position_state

        # PositionManager에서 포지션 타입 확인 후 정리
        exit_enum = ExitReason.STOP_LOSS
        if "trailing" in exit_reason.lower():
            exit_enum = ExitReason.TRAILING_STOP

        pos = self.position_manager.get_position(symbol)
        halt_track = "LONG" if (pos and pos.is_long) else "SHORT"
        self.position_manager.close_position(symbol, exit_enum)

        # 포지션 상태 파일 정리
        long_state = long_position_state.load_position()
        if long_state and long_state.get("symbol") == symbol:
            long_position_state.close_position(reason=exit_reason, exit_price=result.price)
            halt_track = "LONG"

        short_state = short_position_state.load_position()
        if short_state and short_state.get("symbol") == symbol:
            short_position_state.close_position(reason=exit_reason, exit_price=result.price, pnl=pnl)  # X-08
            halt_track = "SHORT"

        # 멀티 포지션 매니저 정리
        self._close_multi_position(halt_track, symbol, result.price, result.quantity, exit_reason)

    def _close_multi_position(self, track, symbol, exit_price, exit_quantity, reason):
        """멀티 포지션 매니저에서 포지션 정리"""
        try:
            from src.strategies.multi_position_helper import (
                get_position_by_symbol, close_position as close_multi_position,
            )
            multi_pos = get_position_by_symbol(track, symbol)
            if multi_pos:
                close_multi_position(
                    track=track,
                    position_id=multi_pos.id,
                    exit_price=exit_price,
                    exit_quantity=exit_quantity,
                    reason=reason,
                    record_history=False,
                )
                print(f"[OrderExecutor][{track}_MULTI] closed id={multi_pos.id} symbol={symbol}")
            else:
                print(f"[OrderExecutor][{track}_MULTI][WARN] position not found for {symbol}")
        except Exception as e:
            print(f"[OrderExecutor][{track}_MULTI][WARN] close failed: {e}")

