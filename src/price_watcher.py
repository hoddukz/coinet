# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/price_watcher.py
"""
AUDIT-P0A: SHORT 포지션 보유 중 빠른 가격 감시 스레드

- 포지션 없으면 sleep (5초)
- 포지션 있으면 10초 간격으로 현재가 조회 → check_exit 실행
- 청산 조건 충족 시 즉시 매도 실행
- 메인 사이클과 dup_guard로 중복 매도 방지
"""

import os
import threading
import time

import pyupbit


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
        """즉시 매도 실행"""
        try:
            result = self.order_executor.execute_sell(
                track="SHORT",
                symbol=pos.symbol,
                quantity=pos.quantity,
                exit_reason=str(reason.value) if hasattr(reason, 'value') else str(reason),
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
