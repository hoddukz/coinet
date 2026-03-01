# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/trader.py

"""
Trader
- 업비트 API를 통한 실제 주문 실행
- Dry Run 모드 지원
- P1-590: 체결 재확인 + 중복체결/미기록 방지
"""

import os
import time
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field

import pyupbit

from src.utils.sandbox import get_sandbox
from src.config import get_min_buy_order_krw, get_min_sell_order_krw


# P1-590: 체결 상태
class TradeStatus:
    FILLED = "FILLED"       # 체결 완료
    PARTIAL = "PARTIAL"     # 부분 체결
    UNKNOWN = "UNKNOWN"     # 확인 불가
    FAILED = "FAILED"       # 실패


# P1-610 Phase5: 주문 상태 (지정가용)
class OrderState:
    WAIT = "wait"           # 체결 대기
    WATCH = "watch"         # 예약주문 대기
    DONE = "done"           # 전체 체결 완료
    CANCEL = "cancel"       # 주문 취소


@dataclass
class TradeResult:
    """거래 결과"""
    success: bool
    order_type: str  # BUY, SELL
    symbol: str
    price: float          # 실제 평균 체결가 (Live) 또는 조회 시점 가격 (Dry Run)
    quantity: float       # 실제 체결 수량 (Live) 또는 예상 수량 (Dry Run)
    amount: float         # 총 금액
    fee: float
    message: str
    timestamp: datetime
    is_dry_run: bool = False
    uuid: Optional[str] = None  # 주문 UUID (Live 전용)
    status: str = TradeStatus.FILLED  # P1-590: 체결 상태

    def __str__(self):
        status = "[DRY RUN] " if self.is_dry_run else ""
        return f"{status}{self.order_type} {self.symbol}: {self.quantity:.8f} @ {self.price:,.0f}원"


@dataclass
class LimitOrderResult:
    """P1-610 Phase5: 지정가 주문 결과"""
    success: bool
    order_type: str  # BUY, SELL
    symbol: str
    price: float          # 지정가
    quantity: float       # 주문 수량
    amount: float         # 총 금액 (price * quantity)
    message: str
    timestamp: datetime
    is_dry_run: bool = False
    uuid: Optional[str] = None  # 주문 UUID
    state: str = OrderState.WAIT  # 주문 상태
    executed_volume: float = 0  # 체결된 수량
    remaining_volume: float = 0  # 미체결 수량

    def __str__(self):
        status = "[DRY RUN] " if self.is_dry_run else ""
        state_str = f"[{self.state}]" if self.state else ""
        return f"{status}{state_str} LIMIT_{self.order_type} {self.symbol}: {self.quantity:.8f} @ {self.price:,.0f}원"


@dataclass
class OrderStatusResult:
    """P1-610 Phase5: 주문 상태 조회 결과"""
    success: bool
    uuid: str
    symbol: str
    side: str  # bid(매수) / ask(매도)
    ord_type: str  # limit / price / market
    price: float  # 주문 가격
    state: str  # wait / watch / done / cancel
    volume: float  # 주문 수량
    remaining_volume: float  # 미체결 수량
    executed_volume: float  # 체결 수량
    avg_price: float  # 평균 체결가
    created_at: Optional[datetime] = None
    message: str = ""

    @property
    def is_filled(self) -> bool:
        return self.state == OrderState.DONE

    @property
    def is_waiting(self) -> bool:
        return self.state == OrderState.WAIT

    @property
    def is_cancelled(self) -> bool:
        return self.state == OrderState.CANCEL


class Trader:
    """
    트레이더

    환경변수:
        UPBIT_ACCESS_KEY: 업비트 Access Key
        UPBIT_SECRET_KEY: 업비트 Secret Key
        DRY_RUN: true/false (기본: true)
    """

    def __init__(
        self,
        access_key: str = None,
        secret_key: str = None,
        dry_run: bool = None,
    ):
        self.access_key = access_key or os.getenv("UPBIT_ACCESS_KEY")
        self.secret_key = secret_key or os.getenv("UPBIT_SECRET_KEY")

        # dry_run 설정 (기본값: True - 안전을 위해)
        if dry_run is None:
            dry_run_env = os.getenv("DRY_RUN", "true").lower()
            self.dry_run = dry_run_env in ("true", "1", "yes")
        else:
            self.dry_run = dry_run

        # 업비트 객체 초기화
        self.upbit = None
        if not self.dry_run:
            if not self.access_key or not self.secret_key:
                raise ValueError("실거래 모드에서는 UPBIT_ACCESS_KEY와 UPBIT_SECRET_KEY가 필요합니다.")
            self.upbit = pyupbit.Upbit(self.access_key, self.secret_key)

        # 거래 기록
        self.trade_history = []

        # 설정 (P1-538: 환경변수에서 로드)
        self.min_buy_amount = get_min_buy_order_krw()
        self.min_sell_amount = get_min_sell_order_krw()
        self.fee_rate = 0.0005  # 수수료 0.05%

        # P1-590: 체결 확인 설정 (환경변수에서 로드)
        self.fill_timeout = float(os.getenv("TRADE_CONFIRM_TIMEOUT_SEC", "20"))
        self.fill_poll_interval = float(os.getenv("TRADE_CONFIRM_POLL_INTERVAL_SEC", "2"))
        self.fill_max_retries = int(os.getenv("TRADE_CONFIRM_MAX_RETRIES", "10"))

        # P1-590: 중복 주문 방지 설정
        self.dup_guard_sec = float(os.getenv("TRADE_DUP_GUARD_SEC", "15"))
        self._last_order_time: Dict[str, datetime] = {}  # "BUY:symbol" -> timestamp

        # P1-590-R01: 테스트 모드 (DRY_RUN에서도 주문 흐름 시뮬레이션)
        self.test_mode = os.getenv("TRADER_TEST_MODE", "").lower() in ("1", "true", "yes")

        # P2-REFACTOR: DRY RUN 잔고 추적 (매수/매도 시 실시간 차감/복원)
        self._dry_run_balance = float(os.getenv("INITIAL_BALANCE", os.getenv("DRY_RUN_BALANCE", 500000))) if self.dry_run else 0

    def _simulate_buy(
        self,
        symbol: str,
        amount: float,
        current_price: float,
        quantity: float,
        fee: float,
        timestamp: datetime,
    ) -> TradeResult:
        """
        P1-590-R01: 테스트 모드용 BUY 시뮬레이션
        - 주문 흐름(TRADE_SUBMIT, dup_guard, confirm)을 시뮬레이션
        - 실제 API 호출 없음
        """
        import uuid as uuid_module

        # 주문 시간 기록 (dup guard용)
        self._record_order_time("BUY", symbol)

        # 모의 UUID 생성
        mock_uuid = f"TEST-{uuid_module.uuid4().hex[:8]}"
        print(f"[TRADE_SUBMIT] side=BUY symbol={symbol} amount={amount:,.0f} uuid={mock_uuid}")

        # 체결 확인 시뮬레이션
        print(f"[TRADE_CONFIRM] uuid={mock_uuid} status=FILLED tries=1 "
              f"price={current_price:,.0f} qty={quantity:.8f} latency=0ms (test_mode)")

        result = TradeResult(
            success=True,
            order_type="BUY",
            symbol=symbol,
            price=current_price,
            quantity=quantity,
            amount=amount,
            fee=fee,
            message=f"[TEST MODE] 매수 시뮬레이션 완료 (uuid={mock_uuid})",
            timestamp=timestamp,
            is_dry_run=True,
            uuid=mock_uuid,
            status=TradeStatus.FILLED,
        )
        self._log_trade(result)
        return result

    def _simulate_sell(
        self,
        symbol: str,
        quantity: float,
        current_price: float,
        amount: float,
        fee: float,
        timestamp: datetime,
    ) -> TradeResult:
        """
        P1-590-R01: 테스트 모드용 SELL 시뮬레이션
        """
        import uuid as uuid_module

        # 주문 시간 기록 (dup guard용)
        self._record_order_time("SELL", symbol)

        # 모의 UUID 생성
        mock_uuid = f"TEST-{uuid_module.uuid4().hex[:8]}"
        print(f"[TRADE_SUBMIT] side=SELL symbol={symbol} qty={quantity:.8f} uuid={mock_uuid}")

        # 체결 확인 시뮬레이션
        print(f"[TRADE_CONFIRM] uuid={mock_uuid} status=FILLED tries=1 "
              f"price={current_price:,.0f} qty={quantity:.8f} latency=0ms (test_mode)")

        result = TradeResult(
            success=True,
            order_type="SELL",
            symbol=symbol,
            price=current_price,
            quantity=quantity,
            amount=amount,
            fee=fee,
            message=f"[TEST MODE] 매도 시뮬레이션 완료 (uuid={mock_uuid})",
            timestamp=timestamp,
            is_dry_run=True,
            uuid=mock_uuid,
            status=TradeStatus.FILLED,
        )
        self._log_trade(result)
        return result

    def _check_dup_guard(self, side: str, symbol: str) -> Optional[str]:
        """
        P1-590: 중복 주문 방지 체크

        Returns:
            None if OK, error message if blocked
        """
        # P1-590-R01: 테스트 모드에서는 dup guard 활성화
        if self.dry_run and not self.test_mode:
            return None

        key = f"{side}:{symbol}"
        now = datetime.now()

        if key in self._last_order_time:
            elapsed = (now - self._last_order_time[key]).total_seconds()
            if elapsed < self.dup_guard_sec:
                msg = f"[TRADE_GUARD] skip duplicate side={side} symbol={symbol} within={self.dup_guard_sec}s (elapsed={elapsed:.1f}s)"
                print(msg)
                return msg

        return None

    def _record_order_time(self, side: str, symbol: str):
        """P1-590: 주문 시간 기록"""
        key = f"{side}:{symbol}"
        self._last_order_time[key] = datetime.now()

    def _check_recent_fills(
        self,
        symbol: str,
        side: str,
        since_seconds: float = 60.0,
    ) -> Tuple[Optional[float], Optional[float], Optional[str]]:
        """
        P1-590: 최근 체결 내역에서 해당 심볼/side 체결 확인

        uuid 없이 주문이 실패로 보이지만 실제로는 체결됐을 수 있는 경우 사용

        Returns:
            (avg_price, filled_qty, uuid) or (None, None, None)
        """
        if self.dry_run or not self.upbit:
            return (None, None, None)

        try:
            # 최근 체결 내역 조회
            # pyupbit에서는 get_order_completed()로 완료된 주문 조회 가능
            orders = self.upbit.get_order(symbol, state="done")
            if not orders:
                return (None, None, None)

            # 최근 since_seconds 내의 주문 찾기
            now = datetime.now()
            cutoff = now - timedelta(seconds=since_seconds)

            target_side = "bid" if side == "BUY" else "ask"

            for order in orders[:10]:  # 최근 10개만 확인
                order_side = order.get("side", "")
                if order_side != target_side:
                    continue

                # 주문 시간 확인
                created_at = order.get("created_at", "")
                if created_at:
                    try:
                        # 업비트 API는 KST(+09:00) 또는 UTC(Z) 반환
                        order_time = datetime.fromisoformat(created_at)
                        # timezone-aware → naive 변환 (로컬 시간 기준)
                        if order_time.tzinfo is not None:
                            order_time = order_time.replace(tzinfo=None)
                            # UTC(Z)이면 +9시간 보정 (로컬이 KST 기준)
                            if "+09:00" not in created_at and "Z" in created_at:
                                order_time = order_time + timedelta(hours=9)
                        if order_time < cutoff:
                            continue
                    except Exception as parse_err:
                        print(f"[TRADE_CONFIRM][WARN] time parse failed: {created_at} err={parse_err}")

                # 체결된 주문 발견
                filled_qty = float(order.get("executed_volume", 0))
                if filled_qty > 0:
                    trades = order.get("trades", [])
                    if trades:
                        total_funds = sum(float(t.get("funds", 0)) for t in trades)
                        avg_price = total_funds / filled_qty if filled_qty > 0 else 0
                    else:
                        exec_funds = float(order.get("executed_funds", 0))
                        avg_price = exec_funds / filled_qty if exec_funds > 0 and filled_qty > 0 else 0

                    if avg_price > 0:
                        uuid = order.get("uuid", "")
                        # 이중 체크: 우리 봇이 주문한 시간 범위 내인지
                        key = f"{side}:{symbol}"
                        if key in self._last_order_time:
                            our_order_time = self._last_order_time[key]
                            if (now - our_order_time).total_seconds() > since_seconds * 2:
                                print(f"[TRADE_CONFIRM][WARN] recovered fill too old for our order, skipping uuid={uuid}")
                                continue
                        print(f"[TRADE_CONFIRM] recovered from recent fills: uuid={uuid} price={avg_price:,.0f} qty={filled_qty:.8f}")
                        return (avg_price, filled_qty, uuid)

            return (None, None, None)

        except Exception as e:
            print(f"[TRADE_CONFIRM][WARN] recent fills check failed: {e}")
            return (None, None, None)

    def _fetch_fill_info(
        self,
        uuid: str,
        side: str,
        symbol: str = "",
    ) -> Tuple[Optional[float], Optional[float], Optional[str], str]:
        """
        P1-590: 주문 UUID 기반 체결 내역 조회 (폴링 + 재확인)

        Args:
            uuid: 주문 UUID
            side: 'BUY' 또는 'SELL'
            symbol: 심볼 (최근 체결 조회용)

        Returns:
            (avg_price, filled_qty, fail_reason, status)
            - 성공 시: (평균 체결가, 체결 수량, None, FILLED)
            - 실패 시: (None, None, 실패 사유, UNKNOWN/FAILED)
        """
        start_time = time.time()
        retries = 0

        while retries < self.fill_max_retries:
            elapsed = time.time() - start_time
            if elapsed >= self.fill_timeout:
                break

            try:
                order_info = self.upbit.get_order(uuid)

                if order_info is None:
                    retries += 1
                    time.sleep(self.fill_poll_interval)
                    continue

                state = order_info.get('state', '')

                # 체결 완료 상태 확인
                if state in ['done', 'cancel']:
                    filled_qty = float(order_info.get('executed_volume', 0))

                    # trades 배열에서 체결 금액 합계 계산
                    trades = order_info.get('trades', [])
                    if trades:
                        total_funds = sum(float(t.get('funds', 0)) for t in trades)
                        avg_price = total_funds / filled_qty if filled_qty > 0 else 0
                    else:
                        # trades가 없으면 executed_funds 시도 (fallback)
                        exec_funds = float(order_info.get('executed_funds', 0))
                        if exec_funds > 0 and filled_qty > 0:
                            avg_price = exec_funds / filled_qty
                        else:
                            avg_price = 0

                    if filled_qty > 0 and avg_price > 0:
                        latency_ms = int((time.time() - start_time) * 1000)
                        print(f"[TRADE_CONFIRM] uuid={uuid} status=FILLED tries={retries+1} "
                              f"price={avg_price:,.0f} qty={filled_qty:.8f} latency={latency_ms}ms")
                        return (avg_price, filled_qty, None, TradeStatus.FILLED)
                    else:
                        return (None, None, f"체결 수량 또는 가격 없음 (state={state})", TradeStatus.FAILED)

                # 아직 체결 중 - wait 상태
                if state == 'wait':
                    retries += 1
                    time.sleep(self.fill_poll_interval)
                    continue

                # 기타 상태
                retries += 1
                time.sleep(self.fill_poll_interval)

            except Exception as e:
                print(f"[TRADE_CONFIRM][WARN] poll exception: {e}")
                retries += 1
                time.sleep(self.fill_poll_interval)

        # 타임아웃/재시도 초과 → 최근 체결 내역에서 확인 시도
        if symbol:
            recovered_price, recovered_qty, recovered_uuid = self._check_recent_fills(symbol, side)
            if recovered_price and recovered_qty:
                print(f"[TRADE_CONFIRM] recovered via recent fills after timeout")
                return (recovered_price, recovered_qty, None, TradeStatus.FILLED)

        # 최종 실패
        total_elapsed = time.time() - start_time
        fail_msg = f"체결 확인 실패 (timeout={total_elapsed:.1f}s, retries={retries})"
        print(f"[TRADE_CONFIRM][WARN] uuid={uuid} status=UNKNOWN timeout={total_elapsed:.1f}s retries={retries}")
        return (None, None, fail_msg, TradeStatus.UNKNOWN)

    def execute_buy(self, symbol: str, amount: float) -> TradeResult:
        """
        시장가 매수

        Args:
            symbol: 종목 (예: "KRW-BTC")
            amount: 매수 금액 (원화)

        Returns:
            TradeResult: 거래 결과
        """
        timestamp = datetime.now()

        # P1-590: 중복 주문 방지 가드
        dup_msg = self._check_dup_guard("BUY", symbol)
        if dup_msg:
            return TradeResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=amount,
                fee=0,
                message=dup_msg,
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                status=TradeStatus.FAILED,
            )

        # P1-536: 샌드박스 주문 차단
        sandbox = get_sandbox()
        if sandbox.should_block_order() and not self.dry_run:
            print(f"[SANDBOX][BLOCK] BUY order blocked (LIVE + sandbox)")
            return TradeResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=amount,
                fee=0,
                message="[SANDBOX] 샌드박스 모드에서 실주문 차단됨",
                timestamp=timestamp,
                is_dry_run=False,
                status=TradeStatus.FAILED,
            )

        # 최소 금액 체크
        if amount < self.min_buy_amount:
            return TradeResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=amount,
                fee=0,
                message=f"최소 매수 금액 미달: {amount:,.0f}원 < {self.min_buy_amount:,}원",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                status=TradeStatus.FAILED,
            )

        # 현재가 조회
        current_price = pyupbit.get_current_price(symbol)
        if not current_price:
            return TradeResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=amount,
                fee=0,
                message=f"현재가 조회 실패: {symbol}",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
            )

        # 수수료 계산
        fee = amount * self.fee_rate
        actual_amount = amount - fee
        quantity = actual_amount / current_price

        if self.dry_run and not self.test_mode:
            # Dry Run 모드 (테스트 모드 아님)
            # P2-REFACTOR: 잔고 차감
            self._dry_run_balance -= amount
            result = TradeResult(
                success=True,
                order_type="BUY",
                symbol=symbol,
                price=current_price,
                quantity=quantity,
                amount=amount,
                fee=fee,
                message=f"[DRY RUN] 매수 시뮬레이션 완료 (잔고: {self._dry_run_balance:,.0f}원)",
                timestamp=timestamp,
                is_dry_run=True,
            )
            self._log_trade(result)
            return result

        # P1-590-R01: 테스트 모드 시뮬레이션
        if self.dry_run and self.test_mode:
            return self._simulate_buy(symbol, amount, current_price, quantity, fee, timestamp)

        # 실제 주문
        try:
            # P1-590: 주문 시간 기록
            self._record_order_time("BUY", symbol)

            order = self.upbit.buy_market_order(symbol, amount)

            if order and 'uuid' in order:
                order_uuid = order['uuid']
                print(f"[TRADE_SUBMIT] side=BUY symbol={symbol} amount={amount:,.0f} uuid={order_uuid}")

                # P1-590: 체결 정보 조회 (재확인 로직 포함)
                avg_price, filled_qty, fail_reason, status = self._fetch_fill_info(order_uuid, 'BUY', symbol)

                if avg_price is None or filled_qty is None:
                    # 체결 조회 실패 → 매매 실패로 처리 (포지션 기록 방지)
                    result = TradeResult(
                        success=False,
                        order_type="BUY",
                        symbol=symbol,
                        price=current_price,  # 폴백용 조회가
                        quantity=0,
                        amount=amount,
                        fee=0,
                        message=f"매수 주문 후 체결 확인 실패: {fail_reason}",
                        timestamp=timestamp,
                        is_dry_run=False,
                        uuid=order_uuid,
                        status=status,
                    )
                    self._log_trade(result)
                    return result

                # 체결 성공: 실제 체결가/수량 사용
                actual_amount = avg_price * filled_qty
                actual_fee = actual_amount * self.fee_rate

                result = TradeResult(
                    success=True,
                    order_type="BUY",
                    symbol=symbol,
                    price=avg_price,       # 실제 평균 체결가
                    quantity=filled_qty,   # 실제 체결 수량
                    amount=actual_amount,
                    fee=actual_fee,
                    message=f"매수 완료 (주문번호: {order_uuid})",
                    timestamp=timestamp,
                    is_dry_run=False,
                    uuid=order_uuid,
                    status=status,
                )
            else:
                # uuid 없이 주문 실패 → 최근 체결에서 복구 시도
                print(f"[TRADE_SUBMIT][WARN] BUY order returned no uuid: {order}")
                recovered_price, recovered_qty, recovered_uuid = self._check_recent_fills(symbol, "BUY")
                if recovered_price and recovered_qty:
                    actual_amount = recovered_price * recovered_qty
                    actual_fee = actual_amount * self.fee_rate
                    result = TradeResult(
                        success=True,
                        order_type="BUY",
                        symbol=symbol,
                        price=recovered_price,
                        quantity=recovered_qty,
                        amount=actual_amount,
                        fee=actual_fee,
                        message=f"매수 완료 (복구됨, uuid={recovered_uuid})",
                        timestamp=timestamp,
                        is_dry_run=False,
                        uuid=recovered_uuid,
                        status=TradeStatus.FILLED,
                    )
                else:
                    result = TradeResult(
                        success=False,
                        order_type="BUY",
                        symbol=symbol,
                        price=current_price,
                        quantity=0,
                        amount=amount,
                        fee=0,
                        message=f"매수 실패: {order}",
                        timestamp=timestamp,
                        is_dry_run=False,
                        status=TradeStatus.FAILED,
                    )

            self._log_trade(result)
            return result

        except Exception as e:
            # P1-590: 예외 발생 시에도 최근 체결 확인 시도
            print(f"[TRADE_SUBMIT][WARN] BUY exception: {e}")
            recovered_price, recovered_qty, recovered_uuid = self._check_recent_fills(symbol, "BUY")
            if recovered_price and recovered_qty:
                actual_amount = recovered_price * recovered_qty
                actual_fee = actual_amount * self.fee_rate
                return TradeResult(
                    success=True,
                    order_type="BUY",
                    symbol=symbol,
                    price=recovered_price,
                    quantity=recovered_qty,
                    amount=actual_amount,
                    fee=actual_fee,
                    message=f"매수 완료 (예외 후 복구됨, uuid={recovered_uuid})",
                    timestamp=timestamp,
                    is_dry_run=False,
                    uuid=recovered_uuid,
                    status=TradeStatus.FILLED,
                )

            return TradeResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=current_price,
                quantity=0,
                amount=amount,
                fee=0,
                message=f"매수 오류: {str(e)}",
                timestamp=timestamp,
                is_dry_run=False,
                status=TradeStatus.UNKNOWN,
            )

    def execute_sell(self, symbol: str, quantity: float = None, sell_all: bool = False) -> TradeResult:
        """
        시장가 매도

        Args:
            symbol: 종목 (예: "KRW-BTC")
            quantity: 매도 수량 (None이면 전량 매도)
            sell_all: 전량 매도 여부

        Returns:
            TradeResult: 거래 결과
        """
        timestamp = datetime.now()

        # P1-590: 중복 주문 방지 가드
        dup_msg = self._check_dup_guard("SELL", symbol)
        if dup_msg:
            return TradeResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=0,
                fee=0,
                message=dup_msg,
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                status=TradeStatus.FAILED,
            )

        # P1-536: 샌드박스 주문 차단
        sandbox = get_sandbox()
        if sandbox.should_block_order() and not self.dry_run:
            print(f"[SANDBOX][BLOCK] SELL order blocked (LIVE + sandbox)")
            return TradeResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=0,
                fee=0,
                message="[SANDBOX] 샌드박스 모드에서 실주문 차단됨",
                timestamp=timestamp,
                is_dry_run=False,
                status=TradeStatus.FAILED,
            )

        # 현재가 조회
        current_price = pyupbit.get_current_price(symbol)
        if not current_price:
            return TradeResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=0,
                quantity=0,
                amount=0,
                fee=0,
                message=f"현재가 조회 실패: {symbol}",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
            )

        # 보유 수량 확인
        if sell_all or quantity is None:
            quantity = self.get_position(symbol)

        if quantity <= 0:
            return TradeResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=current_price,
                quantity=0,
                amount=0,
                fee=0,
                message=f"매도할 수량이 없습니다: {symbol}",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
            )

        # 금액 계산
        amount = quantity * current_price
        fee = amount * self.fee_rate

        # 최소 금액 체크
        if amount < self.min_sell_amount:
            return TradeResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=current_price,
                quantity=quantity,
                amount=amount,
                fee=0,
                message=f"최소 매도 금액 미달: {amount:,.0f}원 < {self.min_sell_amount:,}원",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
            )

        if self.dry_run and not self.test_mode:
            # Dry Run 모드 (테스트 모드 아님)
            # P2-REFACTOR: 매도 금액(수수료 제외) 잔고 복원
            net_amount = amount - fee
            self._dry_run_balance += net_amount
            result = TradeResult(
                success=True,
                order_type="SELL",
                symbol=symbol,
                price=current_price,
                quantity=quantity,
                amount=amount,
                fee=fee,
                message=f"[DRY RUN] 매도 시뮬레이션 완료 (잔고: {self._dry_run_balance:,.0f}원)",
                timestamp=timestamp,
                is_dry_run=True,
            )
            self._log_trade(result)
            return result

        # P1-590-R01: 테스트 모드 시뮬레이션
        if self.dry_run and self.test_mode:
            return self._simulate_sell(symbol, quantity, current_price, amount, fee, timestamp)

        # 실제 주문
        try:
            # P1-590: 주문 시간 기록
            self._record_order_time("SELL", symbol)

            order = self.upbit.sell_market_order(symbol, quantity)

            if order and 'uuid' in order:
                order_uuid = order['uuid']
                print(f"[TRADE_SUBMIT] side=SELL symbol={symbol} qty={quantity:.8f} uuid={order_uuid}")

                # P1-590: 체결 정보 조회 (재확인 로직 포함)
                avg_price, filled_qty, fail_reason, status = self._fetch_fill_info(order_uuid, 'SELL', symbol)

                if avg_price is None or filled_qty is None:
                    # 체결 조회 실패 → 매매 실패로 처리
                    result = TradeResult(
                        success=False,
                        order_type="SELL",
                        symbol=symbol,
                        price=current_price,  # 폴백용 조회가
                        quantity=quantity,
                        amount=0,
                        fee=0,
                        message=f"매도 주문 후 체결 확인 실패: {fail_reason}",
                        timestamp=timestamp,
                        is_dry_run=False,
                        uuid=order_uuid,
                        status=status,
                    )
                    self._log_trade(result)
                    return result

                # 체결 성공: 실제 체결가/수량 사용
                actual_amount = avg_price * filled_qty
                actual_fee = actual_amount * self.fee_rate

                result = TradeResult(
                    success=True,
                    order_type="SELL",
                    symbol=symbol,
                    price=avg_price,       # 실제 평균 체결가
                    quantity=filled_qty,   # 실제 체결 수량
                    amount=actual_amount,
                    fee=actual_fee,
                    message=f"매도 완료 (주문번호: {order_uuid})",
                    timestamp=timestamp,
                    is_dry_run=False,
                    uuid=order_uuid,
                    status=status,
                )
            else:
                # uuid 없이 주문 실패 → 최근 체결에서 복구 시도
                print(f"[TRADE_SUBMIT][WARN] SELL order returned no uuid: {order}")
                recovered_price, recovered_qty, recovered_uuid = self._check_recent_fills(symbol, "SELL")
                if recovered_price and recovered_qty:
                    actual_amount = recovered_price * recovered_qty
                    actual_fee = actual_amount * self.fee_rate
                    result = TradeResult(
                        success=True,
                        order_type="SELL",
                        symbol=symbol,
                        price=recovered_price,
                        quantity=recovered_qty,
                        amount=actual_amount,
                        fee=actual_fee,
                        message=f"매도 완료 (복구됨, uuid={recovered_uuid})",
                        timestamp=timestamp,
                        is_dry_run=False,
                        uuid=recovered_uuid,
                        status=TradeStatus.FILLED,
                    )
                else:
                    result = TradeResult(
                        success=False,
                        order_type="SELL",
                        symbol=symbol,
                        price=current_price,
                        quantity=quantity,
                        amount=0,
                        fee=0,
                        message=f"매도 실패: {order}",
                        timestamp=timestamp,
                        is_dry_run=False,
                        status=TradeStatus.FAILED,
                    )

            self._log_trade(result)
            return result

        except Exception as e:
            # P1-590: 예외 발생 시에도 최근 체결 확인 시도
            print(f"[TRADE_SUBMIT][WARN] SELL exception: {e}")
            recovered_price, recovered_qty, recovered_uuid = self._check_recent_fills(symbol, "SELL")
            if recovered_price and recovered_qty:
                actual_amount = recovered_price * recovered_qty
                actual_fee = actual_amount * self.fee_rate
                return TradeResult(
                    success=True,
                    order_type="SELL",
                    symbol=symbol,
                    price=recovered_price,
                    quantity=recovered_qty,
                    amount=actual_amount,
                    fee=actual_fee,
                    message=f"매도 완료 (예외 후 복구됨, uuid={recovered_uuid})",
                    timestamp=timestamp,
                    is_dry_run=False,
                    uuid=recovered_uuid,
                    status=TradeStatus.FILLED,
                )

            return TradeResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=current_price,
                quantity=quantity,
                amount=0,
                fee=0,
                message=f"매도 오류: {str(e)}",
                timestamp=timestamp,
                is_dry_run=False,
                status=TradeStatus.UNKNOWN,
            )

    # ============================================
    # P1-610 Phase5: 지정가 주문
    # ============================================

    def execute_limit_buy(
        self,
        symbol: str,
        price: float,
        amount: float = None,
        volume: float = None,
    ) -> LimitOrderResult:
        """
        P1-610 Phase5: 지정가 매수

        Args:
            symbol: 종목 (예: "KRW-BTC")
            price: 지정가 (원화)
            amount: 매수 금액 (원화) - volume 미지정 시 사용
            volume: 매수 수량 - 직접 지정 시 사용

        Note:
            amount 또는 volume 중 하나만 지정. volume 우선.

        Returns:
            LimitOrderResult: 주문 결과
        """
        timestamp = datetime.now()

        # 수량 계산
        if volume is not None:
            quantity = volume
        elif amount is not None:
            quantity = amount / price
        else:
            return LimitOrderResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=price,
                quantity=0,
                amount=0,
                message="amount 또는 volume 중 하나는 필수입니다",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                state=OrderState.CANCEL,
            )

        total_amount = price * quantity

        # 최소 금액 체크
        if total_amount < self.min_buy_amount:
            return LimitOrderResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=f"최소 매수 금액 미달: {total_amount:,.0f}원 < {self.min_buy_amount:,}원",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                state=OrderState.CANCEL,
            )

        # P1-590: 중복 주문 방지 가드
        dup_msg = self._check_dup_guard("BUY", symbol)
        if dup_msg:
            return LimitOrderResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=dup_msg,
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                state=OrderState.CANCEL,
            )

        # P1-536: 샌드박스 주문 차단
        sandbox = get_sandbox()
        if sandbox.should_block_order() and not self.dry_run:
            print(f"[SANDBOX][BLOCK] LIMIT_BUY order blocked (LIVE + sandbox)")
            return LimitOrderResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message="[SANDBOX] 샌드박스 모드에서 실주문 차단됨",
                timestamp=timestamp,
                is_dry_run=False,
                state=OrderState.CANCEL,
            )

        if self.dry_run:
            import uuid as uuid_module
            mock_uuid = f"LIMIT-{uuid_module.uuid4().hex[:8]}"
            print(f"[LIMIT_BUY] DRY_RUN symbol={symbol} price={price:,.0f} qty={quantity:.8f} uuid={mock_uuid}")
            return LimitOrderResult(
                success=True,
                order_type="BUY",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=f"[DRY RUN] 지정가 매수 주문 제출 완료",
                timestamp=timestamp,
                is_dry_run=True,
                uuid=mock_uuid,
                state=OrderState.WAIT,
                remaining_volume=quantity,
            )

        # 실제 지정가 주문
        try:
            self._record_order_time("BUY", symbol)
            order = self.upbit.buy_limit_order(symbol, price, quantity)

            if order and 'uuid' in order:
                order_uuid = order['uuid']
                print(f"[LIMIT_BUY] SUBMIT symbol={symbol} price={price:,.0f} qty={quantity:.8f} uuid={order_uuid}")

                return LimitOrderResult(
                    success=True,
                    order_type="BUY",
                    symbol=symbol,
                    price=price,
                    quantity=quantity,
                    amount=total_amount,
                    message=f"지정가 매수 주문 제출 완료 (uuid={order_uuid})",
                    timestamp=timestamp,
                    is_dry_run=False,
                    uuid=order_uuid,
                    state=OrderState.WAIT,
                    remaining_volume=quantity,
                )
            else:
                print(f"[LIMIT_BUY][WARN] order returned no uuid: {order}")
                return LimitOrderResult(
                    success=False,
                    order_type="BUY",
                    symbol=symbol,
                    price=price,
                    quantity=quantity,
                    amount=total_amount,
                    message=f"지정가 매수 실패: {order}",
                    timestamp=timestamp,
                    is_dry_run=False,
                    state=OrderState.CANCEL,
                )

        except Exception as e:
            print(f"[LIMIT_BUY][ERROR] {e}")
            return LimitOrderResult(
                success=False,
                order_type="BUY",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=f"지정가 매수 오류: {str(e)}",
                timestamp=timestamp,
                is_dry_run=False,
                state=OrderState.CANCEL,
            )

    def execute_limit_sell(
        self,
        symbol: str,
        price: float,
        quantity: float,
    ) -> LimitOrderResult:
        """
        P1-610 Phase5: 지정가 매도

        Args:
            symbol: 종목 (예: "KRW-BTC")
            price: 지정가 (원화)
            quantity: 매도 수량

        Returns:
            LimitOrderResult: 주문 결과
        """
        timestamp = datetime.now()
        total_amount = price * quantity

        # 최소 금액 체크
        if total_amount < self.min_sell_amount:
            return LimitOrderResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=f"최소 매도 금액 미달: {total_amount:,.0f}원 < {self.min_sell_amount:,}원",
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                state=OrderState.CANCEL,
            )

        # P1-590: 중복 주문 방지 가드
        dup_msg = self._check_dup_guard("SELL", symbol)
        if dup_msg:
            return LimitOrderResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=dup_msg,
                timestamp=timestamp,
                is_dry_run=self.dry_run,
                state=OrderState.CANCEL,
            )

        # P1-536: 샌드박스 주문 차단
        sandbox = get_sandbox()
        if sandbox.should_block_order() and not self.dry_run:
            print(f"[SANDBOX][BLOCK] LIMIT_SELL order blocked (LIVE + sandbox)")
            return LimitOrderResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message="[SANDBOX] 샌드박스 모드에서 실주문 차단됨",
                timestamp=timestamp,
                is_dry_run=False,
                state=OrderState.CANCEL,
            )

        if self.dry_run:
            import uuid as uuid_module
            mock_uuid = f"LIMIT-{uuid_module.uuid4().hex[:8]}"
            print(f"[LIMIT_SELL] DRY_RUN symbol={symbol} price={price:,.0f} qty={quantity:.8f} uuid={mock_uuid}")
            return LimitOrderResult(
                success=True,
                order_type="SELL",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=f"[DRY RUN] 지정가 매도 주문 제출 완료",
                timestamp=timestamp,
                is_dry_run=True,
                uuid=mock_uuid,
                state=OrderState.WAIT,
                remaining_volume=quantity,
            )

        # 실제 지정가 주문
        try:
            self._record_order_time("SELL", symbol)
            order = self.upbit.sell_limit_order(symbol, price, quantity)

            if order and 'uuid' in order:
                order_uuid = order['uuid']
                print(f"[LIMIT_SELL] SUBMIT symbol={symbol} price={price:,.0f} qty={quantity:.8f} uuid={order_uuid}")

                return LimitOrderResult(
                    success=True,
                    order_type="SELL",
                    symbol=symbol,
                    price=price,
                    quantity=quantity,
                    amount=total_amount,
                    message=f"지정가 매도 주문 제출 완료 (uuid={order_uuid})",
                    timestamp=timestamp,
                    is_dry_run=False,
                    uuid=order_uuid,
                    state=OrderState.WAIT,
                    remaining_volume=quantity,
                )
            else:
                print(f"[LIMIT_SELL][WARN] order returned no uuid: {order}")
                return LimitOrderResult(
                    success=False,
                    order_type="SELL",
                    symbol=symbol,
                    price=price,
                    quantity=quantity,
                    amount=total_amount,
                    message=f"지정가 매도 실패: {order}",
                    timestamp=timestamp,
                    is_dry_run=False,
                    state=OrderState.CANCEL,
                )

        except Exception as e:
            print(f"[LIMIT_SELL][ERROR] {e}")
            return LimitOrderResult(
                success=False,
                order_type="SELL",
                symbol=symbol,
                price=price,
                quantity=quantity,
                amount=total_amount,
                message=f"지정가 매도 오류: {str(e)}",
                timestamp=timestamp,
                is_dry_run=False,
                state=OrderState.CANCEL,
            )

    def cancel_order(self, uuid: str) -> Tuple[bool, str]:
        """
        P1-610 Phase5: 주문 취소

        Args:
            uuid: 주문 UUID

        Returns:
            (success, message)
        """
        if self.dry_run:
            print(f"[ORDER_CANCEL] DRY_RUN uuid={uuid}")
            return True, f"[DRY RUN] 주문 취소 완료 (uuid={uuid})"

        try:
            result = self.upbit.cancel_order(uuid)

            if result and result.get('uuid') == uuid:
                print(f"[ORDER_CANCEL] SUCCESS uuid={uuid}")
                return True, f"주문 취소 완료 (uuid={uuid})"
            else:
                print(f"[ORDER_CANCEL][WARN] unexpected result: {result}")
                return False, f"주문 취소 실패: {result}"

        except Exception as e:
            print(f"[ORDER_CANCEL][ERROR] uuid={uuid} error={e}")
            return False, f"주문 취소 오류: {str(e)}"

    def get_order_status(self, uuid: str) -> OrderStatusResult:
        """
        P1-610 Phase5: 주문 상태 조회

        Args:
            uuid: 주문 UUID

        Returns:
            OrderStatusResult: 주문 상태
        """
        if self.dry_run:
            # DRY RUN에서는 모의 상태 반환
            return OrderStatusResult(
                success=True,
                uuid=uuid,
                symbol="",
                side="bid",
                ord_type="limit",
                price=0,
                state=OrderState.WAIT,
                volume=0,
                remaining_volume=0,
                executed_volume=0,
                avg_price=0,
                message="[DRY RUN] 모의 상태",
            )

        try:
            order = self.upbit.get_order(uuid)

            if not order:
                return OrderStatusResult(
                    success=False,
                    uuid=uuid,
                    symbol="",
                    side="",
                    ord_type="",
                    price=0,
                    state="",
                    volume=0,
                    remaining_volume=0,
                    executed_volume=0,
                    avg_price=0,
                    message=f"주문 조회 실패: uuid={uuid}",
                )

            # 평균 체결가 계산
            executed_volume = float(order.get('executed_volume', 0))
            trades = order.get('trades', [])
            if trades and executed_volume > 0:
                total_funds = sum(float(t.get('funds', 0)) for t in trades)
                avg_price = total_funds / executed_volume
            else:
                avg_price = float(order.get('price', 0))

            # 생성 시간 파싱
            created_at = None
            created_at_str = order.get('created_at', '')
            if created_at_str:
                try:
                    created_at = datetime.fromisoformat(
                        created_at_str.replace('Z', '+00:00').replace('+09:00', '')
                    )
                except Exception:
                    pass

            return OrderStatusResult(
                success=True,
                uuid=uuid,
                symbol=order.get('market', ''),
                side=order.get('side', ''),  # bid / ask
                ord_type=order.get('ord_type', ''),  # limit / price / market
                price=float(order.get('price', 0)),
                state=order.get('state', ''),  # wait / done / cancel
                volume=float(order.get('volume', 0)),
                remaining_volume=float(order.get('remaining_volume', 0)),
                executed_volume=executed_volume,
                avg_price=avg_price,
                created_at=created_at,
                message="조회 성공",
            )

        except Exception as e:
            print(f"[ORDER_STATUS][ERROR] uuid={uuid} error={e}")
            return OrderStatusResult(
                success=False,
                uuid=uuid,
                symbol="",
                side="",
                ord_type="",
                price=0,
                state="",
                volume=0,
                remaining_volume=0,
                executed_volume=0,
                avg_price=0,
                message=f"주문 상태 조회 오류: {str(e)}",
            )

    def get_open_orders(self, symbol: str = None) -> list:
        """
        P1-610 Phase5: 미체결 주문 목록 조회

        Args:
            symbol: 특정 종목만 조회 (None이면 전체)

        Returns:
            list[OrderStatusResult]: 미체결 주문 목록
        """
        if self.dry_run:
            return []

        try:
            if symbol:
                orders = self.upbit.get_order(symbol, state='wait')
            else:
                # 전체 미체결 주문 조회
                orders = self.upbit.get_order(state='wait')

            if not orders:
                return []

            # 리스트가 아닌 경우 (단일 주문 조회)
            if isinstance(orders, dict):
                orders = [orders]

            result = []
            for order in orders:
                uuid = order.get('uuid', '')
                if uuid:
                    status = self.get_order_status(uuid)
                    if status.success:
                        result.append(status)

            return result

        except Exception as e:
            print(f"[OPEN_ORDERS][ERROR] {e}")
            return []

    def get_recent_sell_price(self, symbol: str, lookback_hours: int = 24) -> Optional[float]:
        """
        P1-619: 특정 심볼의 최근 매도 평균 체결가 조회

        reconcile 시 실제 청산가를 알기 위해 사용.
        거래소의 완료된 매도 주문에서 가장 최근 체결가를 반환.

        Args:
            symbol: 심볼 (예: KRW-BTC)
            lookback_hours: 조회 범위 (시간)

        Returns:
            평균 체결가 or None
        """
        if self.dry_run or not self.upbit:
            return None

        try:
            # 완료된 주문 조회
            orders = self.upbit.get_order(symbol, state="done")
            if not orders:
                return None

            # 리스트가 아닌 경우
            if isinstance(orders, dict):
                orders = [orders]

            # 최근 N시간 내의 매도 주문 찾기
            now = datetime.now()
            cutoff = now - timedelta(hours=lookback_hours)

            for order in orders[:20]:  # 최근 20개 확인
                # 매도(ask)만
                if order.get("side") != "ask":
                    continue

                # 시간 확인
                created_at = order.get("created_at", "")
                if created_at:
                    try:
                        order_time = datetime.fromisoformat(
                            created_at.replace("Z", "+00:00").replace("+09:00", "")
                        )
                        # timezone naive로 변환
                        if order_time.tzinfo:
                            order_time = order_time.replace(tzinfo=None)
                        if order_time < cutoff:
                            continue
                    except Exception:
                        pass

                # 체결 수량/금액
                filled_qty = float(order.get("executed_volume", 0))
                if filled_qty <= 0:
                    continue

                # 평균 체결가 계산
                trades = order.get("trades", [])
                if trades:
                    total_funds = sum(float(t.get("funds", 0)) for t in trades)
                    avg_price = total_funds / filled_qty if filled_qty > 0 else 0
                else:
                    exec_funds = float(order.get("executed_funds", 0))
                    avg_price = exec_funds / filled_qty if exec_funds > 0 else 0

                if avg_price > 0:
                    print(f"[RECONCILE_PRICE] found recent sell: symbol={symbol} price={avg_price:,.0f} qty={filled_qty:.8f}")
                    return avg_price

            return None

        except Exception as e:
            print(f"[RECONCILE_PRICE][WARN] failed to get recent sell price: {e}")
            return None

    def get_balance(self, currency: str = "KRW") -> float:
        """원화 잔고 조회"""
        if self.dry_run:
            # P2-REFACTOR: DRY RUN 잔고 추적 (매수/매도 반영)
            return self._dry_run_balance

        try:
            balances = self.upbit.get_balances()
            for b in balances:
                if b['currency'] == currency:
                    return float(b['balance'])
            return 0
        except Exception as e:
            print(f"잔고 조회 실패: {e}")
            return 0

    def get_position(self, symbol: str) -> float:
        """보유 수량 조회"""
        # P1-536: 샌드박스 오버라이드
        sandbox = get_sandbox()
        override, qty = sandbox.get_position_override(symbol)
        if override:
            return qty

        currency = symbol.replace("KRW-", "")

        if self.dry_run:
            # Dry Run 모드에서는 0 반환 (가상 포지션은 별도 관리 필요)
            return 0

        try:
            balances = self.upbit.get_balances()
            for b in balances:
                if b['currency'] == currency:
                    return float(b['balance'])
            return 0
        except Exception as e:
            print(f"포지션 조회 실패: {e}")
            return 0

    def get_holdings(self) -> Dict[str, float]:
        """전체 보유 현황 조회"""
        # P1-536: 샌드박스 오버라이드
        sandbox = get_sandbox()
        if sandbox.enabled and sandbox.symbol and sandbox.qty > 0:
            sandbox.log_once()
            return {sandbox.symbol: sandbox.qty}

        if self.dry_run:
            return {}

        try:
            balances = self.upbit.get_balances()
            holdings = {}
            for b in balances:
                if b['currency'] != 'KRW' and float(b['balance']) > 0:
                    symbol = f"KRW-{b['currency']}"
                    holdings[symbol] = float(b['balance'])
            return holdings
        except Exception as e:
            print(f"보유 현황 조회 실패: {e}")
            return {}

    def get_holdings_detail(self) -> Dict[str, Dict]:
        """
        P1-600: 전체 보유 현황 상세 조회 (평균매수가 포함)

        Returns:
            dict: {symbol: {qty, avg_buy_price, locked, value}} 형태
        """
        # P1-536: 샌드박스 오버라이드
        sandbox = get_sandbox()
        if sandbox.enabled and sandbox.symbol and sandbox.qty > 0:
            sandbox.log_once()
            return {
                sandbox.symbol: {
                    "qty": sandbox.qty,
                    "avg_buy_price": 0,  # 샌드박스는 평균가 모름
                    "locked": 0,
                    "value": 0,
                }
            }

        if self.dry_run:
            return {}

        try:
            balances = self.upbit.get_balances()
            holdings = {}
            for b in balances:
                if b['currency'] != 'KRW' and float(b['balance']) > 0:
                    symbol = f"KRW-{b['currency']}"
                    qty = float(b['balance'])
                    avg_price = float(b.get('avg_buy_price', 0))
                    locked = float(b.get('locked', 0))
                    holdings[symbol] = {
                        "qty": qty,
                        "avg_buy_price": avg_price,
                        "locked": locked,
                        "value": qty * avg_price,
                    }
            return holdings
        except Exception as e:
            print(f"보유 현황 상세 조회 실패: {e}")
            return {}

    def _log_trade(self, result: TradeResult):
        """거래 기록"""
        self.trade_history.append(result)
        print(f"{'🟢' if result.order_type == 'BUY' else '🔴'} {result}")

    def get_trade_history(self) -> list:
        """거래 기록 반환"""
        return self.trade_history


if __name__ == "__main__":
    # 테스트 (Dry Run 모드)
    trader = Trader(dry_run=True)

    print(f"Dry Run 모드: {trader.dry_run}")
    print(f"잔고: {trader.get_balance():,}원")

    # 시장가 매수 테스트
    result = trader.execute_buy("KRW-BTC", 100000)
    print(f"시장가 매수 결과: {result}")

    # 시장가 매도 테스트 (포지션 없어서 실패할 것)
    result = trader.execute_sell("KRW-BTC")
    print(f"시장가 매도 결과: {result}")

    # P1-610 Phase5: 지정가 주문 테스트
    print("\n[P1-610 Phase5] 지정가 주문 테스트")

    # 지정가 매수 (금액 기준)
    limit_result = trader.execute_limit_buy("KRW-BTC", price=90000000, amount=100000)
    print(f"지정가 매수 결과: {limit_result}")

    # 지정가 매도
    limit_result = trader.execute_limit_sell("KRW-BTC", price=100000000, quantity=0.001)
    print(f"지정가 매도 결과: {limit_result}")

    # 주문 상태 조회
    status = trader.get_order_status("test-uuid-123")
    print(f"주문 상태: state={status.state}, executed={status.executed_volume}")

    # 주문 취소
    success, msg = trader.cancel_order("test-uuid-123")
    print(f"주문 취소: success={success}, msg={msg}")
