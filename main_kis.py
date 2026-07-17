# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/main_kis.py

#!/usr/bin/env python3
"""
coinet KIS(한국투자증권, 국내주식) LONG 트랙 v0 - 독립 실행 루프

KIS-EXPANSION-MASTER-R01 W1-3 범위. 코인 봇(main.py)과 완전히 분리된 진입점이며
코인 봇의 상태 파일(short_*, long_*)이나 main.py/src/trader.py/전략 파일은
전혀 건드리지 않는다 (.claude/CLAUDE.md 거래소 추상화 원칙).

실행 방법:
    python main_kis.py            # 1회 사이클 실행
    python main_kis.py --loop     # KIS_CYCLE_INTERVAL_MIN(기본 30분)마다 반복 실행

환경변수:
    KIS_MODE: paper|live (기본 paper, src/adapters/kis/auth.py)
    KIS_DRY_RUN: true/false (기본 true) - 주문 시뮬레이션 여부
    KIS_INITIAL_BALANCE: DRY_RUN 가상 잔고 초기값 (기본 500000)
    KIS_SYMBOLS: 콤마 구분 종목코드 목록 (기본 "069500" = KODEX 200)
    KIS_CYCLE_INTERVAL_MIN: --loop 사이클 간격(분, 기본 30)
    KIS_LONG_*: src/strategies/kis_long_track.py 참고 (RSI/BB/MA/SL/TP 등)

주의:
    - KIS_DRY_RUN=true(기본값)에서도 시세 조회(get_current_price/get_ohlcv)는
      KISAdapter를 통해 실제 API를 호출한다 (키가 없으면 여기서 에러).
      키 없이 로컬 테스트하려면 tests/에서처럼 adapter의 해당 메서드를 monkeypatch할 것.
    - 실제 주문 제출(buy_market/sell_market)은 KIS_DRY_RUN=false일 때만 호출된다.
"""

import argparse
import math
import os
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

# 경로 설정 (main.py와 동일 패턴)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv

from src.adapters.base import AdapterOrderResult
from src.adapters.kis import holiday_service, market_hours
from src.adapters.kis.fees import calc_buy_fee, calc_sell_fee
from src.adapters.kis.kis_adapter import KISAdapter
from src.state import kis_long_state
from src.state.position_history import append_history
from src.strategies.kis_long_track import (
    KISLongAction,
    KISLongTrackStrategy,
    compute_indicators,
    get_kis_long_strategy,
)
from src.utils.telegram_bot import TelegramNotifier

LOG_PREFIX = "[MAIN_KIS]"


# ──────────────────────────────────────────────
# DRY RUN 가상 잔고 원장
# ──────────────────────────────────────────────


class KISDryRunLedger:
    """
    KIS_DRY_RUN=true 전용 가상 잔고 원장

    실제 KIS 주문 API(buy_market/sell_market)를 호출하지 않고, 체결가=현재가로
    가정한 시뮬레이션 체결 결과(AdapterOrderResult)를 만들어 반환한다.
    수수료는 실제 어댑터와 동일하게 src/adapters/kis/fees.py(비대칭)를 사용한다.
    """

    def __init__(self, initial_balance: Optional[float] = None):
        self.balance = (
            initial_balance
            if initial_balance is not None
            else float(os.getenv("KIS_INITIAL_BALANCE", "500000"))
        )

    def simulate_buy(self, symbol: str, price: float, amount_krw: float) -> AdapterOrderResult:
        if price <= 0:
            return self._rejected("BUY", symbol, price, "현재가 조회 실패(0 이하) - 주문 거부")

        quantity = math.floor(amount_krw / price)
        if quantity <= 0:
            return self._rejected("BUY", symbol, price, "매수 가능 수량 0주 - 주문 거부")

        cost = price * quantity
        fee = calc_buy_fee(cost)
        total_cost = cost + fee

        if self.balance < total_cost:
            return self._rejected(
                "BUY",
                symbol,
                price,
                f"가상잔고 부족 (잔고={self.balance:,.0f} < 필요={total_cost:,.0f})",
            )

        self.balance -= total_cost
        return AdapterOrderResult(
            success=True,
            order_type="BUY",
            symbol=symbol,
            price=price,
            quantity=quantity,
            amount=cost,
            fee=fee,
            message="[DRY RUN] 매수 시뮬레이션 완료",
            timestamp=datetime.now(),
            status="FILLED",
        )

    def simulate_sell(self, symbol: str, price: float, quantity: float) -> AdapterOrderResult:
        qty = int(quantity)
        if price <= 0 or qty <= 0:
            return self._rejected("SELL", symbol, price, "매도 수량/가격 오류 - 주문 거부")

        amount = price * qty
        fee = calc_sell_fee(amount)  # 매도 수수료 + 증권거래세 (비대칭)
        net_amount = amount - fee

        self.balance += net_amount
        return AdapterOrderResult(
            success=True,
            order_type="SELL",
            symbol=symbol,
            price=price,
            quantity=qty,
            amount=amount,
            fee=fee,
            message="[DRY RUN] 매도 시뮬레이션 완료",
            timestamp=datetime.now(),
            status="FILLED",
        )

    @staticmethod
    def _rejected(order_type: str, symbol: str, price: float, message: str) -> AdapterOrderResult:
        return AdapterOrderResult(
            success=False,
            order_type=order_type,
            symbol=symbol,
            price=price,
            quantity=0.0,
            amount=0.0,
            fee=0.0,
            message=message,
            timestamp=datetime.now(),
            status="REJECTED",
        )


# ──────────────────────────────────────────────
# 사이클 로직
# ──────────────────────────────────────────────


def run_cycle(
    adapter,
    strategy: KISLongTrackStrategy,
    symbols: List[str],
    dry_run: bool,
    ledger: Optional[KISDryRunLedger] = None,
    notifier: Optional[TelegramNotifier] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    1회 사이클: 장운영시간 체크 -> 심볼별 OHLCV 조회 -> 전략 평가 -> 주문(DRY_RUN 시뮬레이션 or 실주문)

    Args:
        adapter: ExchangeAdapter(KISAdapter) 인스턴스 (테스트에서는 mock 가능)
        strategy: KISLongTrackStrategy 인스턴스
        symbols: 평가할 종목코드 리스트
        dry_run: True면 ledger로 시뮬레이션, False면 adapter로 실주문
        ledger: dry_run=True일 때 사용할 가상 잔고 원장 (dry_run=True면 필수)
        notifier: 텔레그램 알림 (None이면 알림 생략, 실패해도 사이클은 계속됨)
        now: 장운영시간 판정 기준 시각 주입 (테스트용, None이면 현재 시각)

    Returns:
        dict: {"skipped_market_closed": bool, "buys": [...], "sells": [...], "errors": [...]}
    """
    summary: Dict[str, Any] = {
        "skipped_market_closed": False,
        "buys": [],
        "sells": [],
        "errors": [],
    }

    if not market_hours.is_market_open(now):
        print(f"{LOG_PREFIX} 장 운영시간 아님 - 사이클 스킵")
        summary["skipped_market_closed"] = True
        return summary

    if dry_run and ledger is None:
        raise ValueError("dry_run=True인 경우 ledger가 필요합니다")

    for symbol in symbols:
        try:
            _process_symbol(adapter, strategy, symbol, dry_run, ledger, notifier, summary)
        except Exception as e:
            print(f"{LOG_PREFIX}[ERROR] symbol={symbol} error={e}")
            summary["errors"].append({"symbol": symbol, "error": str(e)})

    return summary


def _process_symbol(
    adapter,
    strategy: KISLongTrackStrategy,
    symbol: str,
    dry_run: bool,
    ledger: Optional[KISDryRunLedger],
    notifier: Optional[TelegramNotifier],
    summary: Dict[str, Any],
) -> None:
    position = kis_long_state.get_position(symbol)
    df = adapter.get_ohlcv(symbol, count=strategy.required_ohlcv_count())

    if position:
        indicators = compute_indicators(df, strategy.ma_period)
        rsi = indicators["rsi"] if indicators else None
        current_price = adapter.get_current_price(symbol)
        decision = strategy.evaluate_exit(symbol, position, current_price, rsi)

        if decision.action == KISLongAction.SELL:
            _execute_sell(adapter, symbol, position, decision, current_price, dry_run, ledger, notifier, summary)
        else:
            print(f"{LOG_PREFIX} symbol={symbol} HOLD(exit) reason={decision.reason}")
    else:
        decision = strategy.evaluate_entry(symbol, df)

        if decision.action == KISLongAction.BUY:
            current_price = adapter.get_current_price(symbol)
            _execute_buy(adapter, symbol, decision, current_price, dry_run, ledger, notifier, summary)
        else:
            print(f"{LOG_PREFIX} symbol={symbol} {decision.action.value}(entry) reason={decision.reason}")


def _execute_buy(
    adapter,
    symbol: str,
    decision,
    current_price: float,
    dry_run: bool,
    ledger: Optional[KISDryRunLedger],
    notifier: Optional[TelegramNotifier],
    summary: Dict[str, Any],
) -> None:
    if dry_run:
        result = ledger.simulate_buy(symbol, current_price, decision.amount_krw)
    else:
        result = adapter.buy_market(symbol, decision.amount_krw)

    if not result.success:
        print(f"{LOG_PREFIX} BUY 실패 symbol={symbol} reason={result.message}")
        return

    kis_long_state.add_position(
        symbol=symbol,
        entry_price=result.price,
        quantity=result.quantity,
        entry_reason=decision.reason,
        buy_fee=result.fee,
    )
    summary["buys"].append({"symbol": symbol, "price": result.price, "quantity": result.quantity})
    print(
        f"{LOG_PREFIX} BUY symbol={symbol} qty={result.quantity:g} "
        f"price={result.price:,.0f} fee={result.fee:,.0f} reason={decision.reason}"
    )

    _notify(notifier, "BUY", symbol, result, decision.reason)


def _execute_sell(
    adapter,
    symbol: str,
    position: dict,
    decision,
    current_price: float,
    dry_run: bool,
    ledger: Optional[KISDryRunLedger],
    notifier: Optional[TelegramNotifier],
    summary: Dict[str, Any],
) -> None:
    quantity = position.get("quantity", 0)

    if dry_run:
        result = ledger.simulate_sell(symbol, current_price, quantity)
    else:
        result = adapter.sell_market(symbol, quantity)

    if not result.success:
        print(f"{LOG_PREFIX} SELL 실패 symbol={symbol} reason={result.message}")
        return

    kis_long_state.remove_position(symbol)

    entry_price = position.get("entry_price", 0)
    buy_fee = position.get("buy_fee", 0.0)
    sell_fee = result.fee
    pnl = (result.price - entry_price) * result.quantity - buy_fee - sell_fee
    pnl_pct = (
        pnl / (entry_price * result.quantity) * 100
        if entry_price > 0 and result.quantity > 0
        else 0
    )

    history_record = {
        "track": "KIS_LONG",
        "market": "kis",  # 코인 봇 레코드에는 이 필드가 없음 -> 없으면 upbit로 해석 (하위호환)
        "symbol": symbol,
        "entry_price": entry_price,
        "exit_price": result.price,
        "quantity": result.quantity,
        "entry_time": position.get("entry_time", ""),
        "exit_time": datetime.now().isoformat(),
        "exit_reason": decision.reason,
        "pnl_pct": round(pnl_pct, 4),
        "pnl": round(pnl, 0),
    }
    try:
        append_history(history_record)
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] 히스토리 기록 실패 error={e}")

    summary["sells"].append({"symbol": symbol, "price": result.price, "pnl": pnl})
    print(
        f"{LOG_PREFIX} SELL symbol={symbol} qty={result.quantity:g} "
        f"price={result.price:,.0f} fee={result.fee:,.0f} pnl={pnl:+,.0f}({pnl_pct:+.2f}%) "
        f"reason={decision.reason}"
    )

    _notify(notifier, "SELL", symbol, result, decision.reason, pnl=pnl, pnl_pct=pnl_pct)


def _notify(
    notifier: Optional[TelegramNotifier],
    action: str,
    symbol: str,
    result: AdapterOrderResult,
    reason: str,
    pnl: Optional[float] = None,
    pnl_pct: Optional[float] = None,
) -> None:
    """텔레그램 알림 전송 (실패해도 사이클은 계속되어야 함)"""
    if not notifier:
        return
    try:
        notifier.send_trade_alert(
            action=action,
            symbol=symbol,
            price=result.price,
            quantity=result.quantity,
            amount=result.amount,
            reason=reason,
            pnl=pnl,
            pnl_pct=pnl_pct,
        )
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] 텔레그램 알림 실패 error={e}")


# ──────────────────────────────────────────────
# CLI 진입점
# ──────────────────────────────────────────────


def _parse_bool(value: str) -> bool:
    return str(value).lower() in ("true", "1", "yes", "on")


def _parse_symbols(value: str) -> List[str]:
    if not value:
        return ["069500"]
    return [s.strip() for s in value.split(",") if s.strip()]


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="coinet KIS(국내주식) LONG 트랙 v0")
    parser.add_argument("--loop", action="store_true", help="사이클 반복 실행")
    parser.add_argument(
        "--interval",
        type=int,
        default=int(os.getenv("KIS_CYCLE_INTERVAL_MIN", "30")),
        help="사이클 간격(분, 기본: KIS_CYCLE_INTERVAL_MIN 또는 30)",
    )
    args = parser.parse_args()

    dry_run = _parse_bool(os.getenv("KIS_DRY_RUN", "true"))
    symbols = _parse_symbols(os.getenv("KIS_SYMBOLS", "069500"))

    adapter = KISAdapter()
    strategy = get_kis_long_strategy()
    ledger = KISDryRunLedger() if dry_run else None

    try:
        notifier = TelegramNotifier()
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] 텔레그램 초기화 실패 error={e}")
        notifier = None

    mode_str = "DRY_RUN" if dry_run else "LIVE"
    print(f"{LOG_PREFIX} 시작 mode={mode_str} symbols={symbols} interval={args.interval}m")

    if args.loop:
        while True:
            try:
                holiday_service.refresh_holiday_cache()
            except Exception as e:
                # 휴장일 캐시 갱신 실패는 폴백(stale 캐시/env)으로 흡수되므로 루프는 계속한다
                print(f"{LOG_PREFIX}[WARN] 휴장일 캐시 갱신 실패 error={e}")
            try:
                run_cycle(adapter, strategy, symbols, dry_run, ledger=ledger, notifier=notifier)
            except KeyboardInterrupt:
                print(f"{LOG_PREFIX} 종료됩니다.")
                break
            except Exception as e:
                print(f"{LOG_PREFIX}[ERROR] 사이클 오류: {e}")
                if notifier:
                    try:
                        notifier.send_error_alert(str(e), context="main_kis 사이클")
                    except Exception:
                        pass
            print(f"{LOG_PREFIX} 다음 사이클: {args.interval}분 후")
            time.sleep(args.interval * 60)
    else:
        run_cycle(adapter, strategy, symbols, dry_run, ledger=ledger, notifier=notifier)


if __name__ == "__main__":
    main()
