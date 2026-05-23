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


        # 설정 (P1-538: 환경변수에서 로드)
        self.min_buy_amount = get_min_buy_order_krw()
        self.min_sell_amount = get_min_sell_order_krw()
        self.fee_rate = float(os.getenv("FEE_RATE", "0.0005"))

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
        try:
            self._dry_run_balance = float(os.getenv("INITIAL_BALANCE", os.getenv("DRY_RUN_BALANCE", 500000))) if self.dry_run else 0
        except (ValueError, TypeError):
            self._dry_run_balance = 500000.0
            print("[WARN] INITIAL_BALANCE 파싱 실패, 기본값 500,000원 사용")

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

        # 수수료 계산 (DRY_RUN: SLIPPAGE 반영)
        slippage = float(os.getenv("SLIPPAGE", "0.0")) if self.dry_run else 0.0
        buy_price = current_price * (1 + slippage)
        fee = amount * self.fee_rate
        quantity = amount / buy_price

        if self.dry_run and not self.test_mode:
            # Dry Run 모드 (테스트 모드 아님)
            if self._dry_run_balance < amount:
                return TradeResult(
                    success=False,
                    order_type="BUY",
                    symbol=symbol,
                    price=current_price,
                    quantity=0,
                    amount=amount,
                    fee=0,
                    message=f"[DRY RUN] 잔고 부족 (잔고: {self._dry_run_balance:,.0f}원, 필요: {amount:,.0f}원)",
                    timestamp=timestamp,
                    is_dry_run=True,
                    status=TradeStatus.FAILED,
                )
            # P2-REFACTOR: 잔고 차감
            self._dry_run_balance -= amount
            result = TradeResult(
                success=True,
                order_type="BUY",
                symbol=symbol,
                price=buy_price,
                quantity=quantity,
                amount=amount,
                fee=fee,
                message=f"[DRY RUN] 매수 시뮬레이션 완료 (잔고: {self._dry_run_balance:,.0f}원)",
                timestamp=timestamp,
                is_dry_run=True,
            )
    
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



