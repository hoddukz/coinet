# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/price_watcher.py
"""
AUDIT-P0A: SHORT 포지션 보유 중 빠른 가격 감시 스레드

- 포지션 없으면 sleep (5초)
- 포지션 있으면 10초 간격으로 현재가 조회 → check_exit 실행
- 청산 조건 충족 시 즉시 매도 실행
- 메인 사이클과 set_closing() 기반 중복 매도 방지
"""

import os
import threading
import time

import pyupbit
from src.state import short_position_state


class PriceWatcher:
    """SHORT 포지션 실시간 가격 감시"""

    def __init__(self, short_engine, order_executor, trader, trading_stats=None, notifier=None, dry_run=True):
        self.short_engine = short_engine
        self.order_executor = order_executor
        self.trader = trader
        self.trading_stats = trading_stats
        self.notifier = notifier
        self.dry_run = dry_run
        self._running = False
        self._thread = None
        self.poll_interval = int(os.getenv("SHORT_WATCH_INTERVAL_SEC", "10"))

    def start(self):
        """감시 스레드 시작"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._watch_loop, daemon=True)
        self._thread.start()
        print(f"[PriceWatcher] started (interval={self.poll_interval}s)")

    def stop(self):
        """감시 스레드 중지"""
        self._running = False
        if self._thread:
            self._thread.join(timeout=30)
        print("[PriceWatcher] stopped")

    def _watch_loop(self):
        """메인 감시 루프"""
        while self._running:
            try:
                if not self.short_engine.has_position():
                    time.sleep(5)
                    continue

                pos = self.short_engine.get_position()
                if not pos or not pos.is_valid:
                    time.sleep(5)
                    continue

                # 현재가 조회
                current_price = pyupbit.get_current_price(pos.symbol)
                if not current_price:
                    time.sleep(self.poll_interval)
                    continue

                # 메인 사이클이 이미 매도 중이면 스킵
                if short_position_state.is_closing():
                    time.sleep(self.poll_interval)
                    continue

                # TUNING-SHORT-T2: Break-even SL 활성화 체크
                activated, be_sl_price = self.short_engine.try_activate_t2_breakeven(current_price)
                if activated:
                    pnl_pct = (pos.entry_price - current_price) / pos.entry_price * 100
                    print(f"[PriceWatcher] BREAKEVEN symbol={pos.symbol} pnl=+{pnl_pct:.2f}% → SL 이동: {pos.entry_price:,.0f} → {be_sl_price:,.0f}")

                # 청산 조건 체크 (AI 없이 규칙 기반만)
                should_exit, reason, detail = self.short_engine.check_exit(
                    current_price=current_price,
                    ai_decision="HOLD",
                )

                if should_exit:
                    print(f"[PriceWatcher] EXIT triggered! reason={reason} detail={detail}")
                    self._execute_exit(pos, reason, detail)

                time.sleep(self.poll_interval)

            except Exception as e:
                print(f"[PriceWatcher] error: {e}")
                time.sleep(self.poll_interval)

    def _execute_exit(self, pos, reason, detail):
        """즉시 매도 실행 (set_closing 기반 중복 방지)"""
        try:
            # set_closing()으로 선점 — 실패하면 메인 사이클이 이미 처리 중
            reason_str = str(reason.value) if hasattr(reason, 'value') else str(reason)
            if not short_position_state.set_closing(reason=f"watcher_{reason_str}"):
                print(f"[PriceWatcher] SKIP: set_closing failed (메인 사이클 처리 중)")
                return

            result = self.order_executor.execute_sell(
                track="SHORT",
                symbol=pos.symbol,
                quantity=pos.quantity,
                exit_reason=reason_str,
                entry_price=pos.entry_price,
                short_engine=self.short_engine,
                short_exit_reason=reason,
                dry_run=self.dry_run,
            )
            if result.success:
                print(f"[PriceWatcher] SELL OK symbol={pos.symbol} pnl={result.pnl:+,.0f} ({result.pnl_pct:+.2f}%)")
            else:
                print(f"[PriceWatcher] SELL FAILED: {result.message}")
        except Exception as e:
            print(f"[PriceWatcher] sell error: {e}")
