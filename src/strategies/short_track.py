# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/short_track.py
"""
P1-553: SHORT 자동매매 엔진

SHORT 스캐너가 선택한 심볼을 기준으로 자동 매수/보유/청산을 수행한다.

환경변수:
    SHORT_ENGINE_ENABLED: 엔진 활성화 (기본 false)
    SHORT_ENTRY_MODE: 진입 모드 (rule/ai)
    SHORT_ORDER_KRW: 매수 금액
    SHORT_SL_PCT: 손절 기준
    SHORT_TP_PCT: 익절 기준
    SHORT_TRAIL_ON_PCT: 트레일링 활성화 기준
    SHORT_TRAIL_OFF_PCT: 트레일링 청산 기준
    SHORT_MAX_HOLD_MINUTES: 최대 보유 시간
    SHORT_SWITCH_POLICY: 심볼 전환 정책
"""

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple
from enum import Enum

from src.state import short_position_state


class ExitReason(Enum):
    """청산 사유"""
    NONE = "none"
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    TRAILING_STOP = "trailing_stop"
    TIMEOUT = "timeout"
    SIGNAL = "signal"  # AI 판단에 의한 청산
    SYMBOL_SWITCH = "symbol_switch"  # 심볼 전환으로 인한 청산


@dataclass
class ShortPosition:
    """SHORT 포지션 정보"""
    symbol: str
    entry_price: float
    entry_time: datetime
    quantity: float
    highest_price: float = 0.0  # 트레일링용 고점
    trailing_active: bool = False  # 트레일링 활성화 여부

    @property
    def is_valid(self) -> bool:
        return self.symbol and self.entry_price > 0 and self.quantity > 0


class ShortEngine:
    """SHORT 자동매매 엔진"""

    def __init__(self):
        # 환경변수 파싱
        self.enabled = os.getenv("SHORT_ENGINE_ENABLED", "false").lower() == "true"
        self.entry_mode = os.getenv("SHORT_ENTRY_MODE", "rule").lower()
        self.order_krw = self._parse_float("SHORT_ORDER_KRW", 10000)
        self.sl_pct = self._parse_float("SHORT_SL_PCT", 0.02)
        self.tp_pct = self._parse_float("SHORT_TP_PCT", 0.05)
        self.trail_on_pct = self._parse_float("SHORT_TRAIL_ON_PCT", 0.02)
        self.trail_off_pct = self._parse_float("SHORT_TRAIL_OFF_PCT", 0.01)
        self.max_hold_minutes = self._parse_int("SHORT_MAX_HOLD_MINUTES", 240)
        self.switch_policy = os.getenv("SHORT_SWITCH_POLICY", "block_when_position").lower()

        # P1-553-R01: 진입 조건 파라미터
        self.entry_min_rsi = self._parse_float("SHORT_ENTRY_MIN_RSI", 40)
        self.entry_max_vol_pct = self._parse_float("SHORT_ENTRY_MAX_VOL_PCT", 6)
        self.entry_min_ai_conf = self._parse_float("SHORT_ENTRY_MIN_AI_CONF", 65)

        # P1-557: 테스트 훅
        self.test_force_open = os.getenv("SHORT_TEST_FORCE_OPEN", "").lower() in ("1", "true")
        self.test_force_exit = os.getenv("SHORT_TEST_FORCE_EXIT", "").lower() in ("1", "true")

        # 현재 포지션 (메모리)
        self._position: Optional[ShortPosition] = None

        # 상태 파일에서 포지션 복구
        self._load_position_from_state()

        # P1-557: 테스트 훅 - 강제 OPEN 주입
        if self.test_force_open and not self._position:
            self._inject_test_position()

    def _parse_float(self, key: str, default: float) -> float:
        """환경변수 float 파싱"""
        try:
            return float(os.getenv(key, str(default)))
        except ValueError:
            print(f"[SHORT_ENGINE][WARN] {key} 파싱 실패, 기본값 {default} 사용")
            return default

    def _parse_int(self, key: str, default: int) -> int:
        """환경변수 int 파싱"""
        try:
            return int(os.getenv(key, str(default)))
        except ValueError:
            print(f"[SHORT_ENGINE][WARN] {key} 파싱 실패, 기본값 {default} 사용")
            return default

    def _load_position_from_state(self):
        """상태 파일에서 포지션 복구"""
        data = short_position_state.load_position()
        if data and data.get("symbol"):
            try:
                entry_time = datetime.fromisoformat(data["entry_time"])
                self._position = ShortPosition(
                    symbol=data["symbol"],
                    entry_price=data["entry_price"],
                    entry_time=entry_time,
                    quantity=data["quantity"],
                    highest_price=data.get("highest_price", data["entry_price"]),
                    trailing_active=data.get("trailing_active", False),
                )
                print(f"[SHORT_ENGINE] position_restored symbol={self._position.symbol}")
            except Exception as e:
                print(f"[SHORT_ENGINE][WARN] position restore failed: {e}")

    def _inject_test_position(self):
        """P1-557: 테스트용 가짜 포지션 주입"""
        self._position = ShortPosition(
            symbol="KRW-BTC",
            entry_price=100000000,  # 1억원 (테스트용)
            entry_time=datetime.now(),
            quantity=0.0001,
            highest_price=100000000,
            trailing_active=False,
        )
        print("[SHORT_TEST] force_open injected")
        print(f"[SHORT_TEST] symbol={self._position.symbol} entry_price={self._position.entry_price:,.0f}")

    def print_status_oneline(self):
        """P1-559: 사이클 시작 시 1줄 상태 출력"""
        print(f"[SHORT_ENGINE] enabled={self.enabled} entry_mode={self.entry_mode}")

    def print_status(self):
        """SHORT 엔진 설정 출력"""
        print("\n" + "=" * 50)
        print("[SHORT ENGINE STATUS]")
        print("=" * 50)
        print(f"  enabled: {self.enabled}")
        print(f"  entry_mode: {self.entry_mode}")
        print(f"  order_krw: {self.order_krw:,.0f}")
        print(f"  sl_pct: {self.sl_pct*100:.1f}%")
        print(f"  tp_pct: {self.tp_pct*100:.1f}%")
        print(f"  trail_on_pct: {self.trail_on_pct*100:.1f}%")
        print(f"  trail_off_pct: {self.trail_off_pct*100:.1f}%")
        print(f"  max_hold_minutes: {self.max_hold_minutes}")
        print(f"  switch_policy: {self.switch_policy}")
        if self._position:
            print(f"  position: {self._position.symbol} qty={self._position.quantity:.8f} entry={self._position.entry_price:,.0f}")
        else:
            print(f"  position: (none)")
        print("=" * 50 + "\n")

    # ========================================
    # P1-553-B: 진입 로직 (P1-553-R01 강화)
    # ========================================
    def should_enter(
        self,
        symbol: str,
        current_price: float,
        available_krw: float,
        ai_decision: str = "HOLD",
        ai_confidence: float = 0,
        min_order_krw: float = 5000,
        trend: str = "NEUTRAL",
        ma_alignment: str = "NEUTRAL",
        rsi: float = 50,
        volatility_pct: float = 0,
    ) -> Tuple[bool, float, str]:
        """
        진입 판단 (P1-553-R01)

        Args:
            symbol: 심볼
            current_price: 현재가
            available_krw: 사용 가능 원화
            ai_decision: AI 판단 결과 (BUY/SELL/HOLD)
            ai_confidence: AI 확신도 (0-100)
            min_order_krw: 최소 주문 금액
            trend: 추세 (UPTREND/DOWNTREND/NEUTRAL)
            ma_alignment: MA 정렬 (BULLISH/BEARISH/NEUTRAL)
            rsi: RSI 값
            volatility_pct: 변동성 (%)

        Returns:
            tuple: (should_buy, buy_amount_krw, reason)
        """
        # 엔진 비활성화 시 진입 불가
        if not self.enabled:
            return False, 0, "engine_disabled"

        # 이미 포지션 보유 시 진입 불가
        if self.has_position():
            return False, 0, "position_exists"

        # 진입 모드별 판단
        should_buy = False
        reason = ""

        if self.entry_mode == "rule":
            # P1-558: 규칙 기반 진입 조건 상세 로그
            print(f"[SHORT_ENTRY][RULE] checking conditions...")

            # (1) trend == DOWNTREND
            trend_pass = (trend == "DOWNTREND")
            print(f"[SHORT_ENTRY][RULE] trend={trend} pass={1 if trend_pass else 0}")
            if not trend_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=trend_not_downtrend")
                return False, 0, f"rule_reject: trend={trend} (require DOWNTREND)"

            # (2) ma_alignment == BEARISH
            ma_pass = (ma_alignment == "BEARISH")
            print(f"[SHORT_ENTRY][RULE] ma={ma_alignment} pass={1 if ma_pass else 0}")
            if not ma_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=ma_not_bearish")
                return False, 0, f"rule_reject: ma_alignment={ma_alignment} (require BEARISH)"

            # (3) RSI >= 최소값
            rsi_pass = (rsi >= self.entry_min_rsi)
            print(f"[SHORT_ENTRY][RULE] rsi={rsi:.1f} min={self.entry_min_rsi} pass={1 if rsi_pass else 0}")
            if not rsi_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=rsi_below_min")
                return False, 0, f"rule_reject: rsi={rsi:.1f} < {self.entry_min_rsi}"

            # (4) 변동성 <= 최대값
            vol_pass = (self.entry_max_vol_pct <= 0 or volatility_pct <= self.entry_max_vol_pct)
            print(f"[SHORT_ENTRY][RULE] volatility={volatility_pct:.1f}% max={self.entry_max_vol_pct}% pass={1 if vol_pass else 0}")
            if not vol_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=volatility_too_high")
                return False, 0, f"rule_reject: volatility={volatility_pct:.1f}% > {self.entry_max_vol_pct}%"

            # 모든 조건 통과
            should_buy = True
            reason = f"rule_entry: trend={trend} ma={ma_alignment} rsi={rsi:.1f} vol={volatility_pct:.1f}%"
            print(f"[SHORT_ENTRY] decision=ENTER reason=all_conditions_passed")

        elif self.entry_mode == "ai":
            # P1-558: AI 모드 상세 로그
            print(f"[SHORT_ENTRY][AI] checking conditions...")
            print(f"[SHORT_ENTRY][AI] decision={ai_decision} confidence={ai_confidence:.0f}%")

            # AI가 SELL 판단 + 최소 확신도 충족 시 SHORT 진입
            if ai_decision.upper() == "SELL":
                if ai_confidence >= self.entry_min_ai_conf:
                    should_buy = True
                    reason = f"ai_entry: decision={ai_decision} confidence={ai_confidence:.0f}%"
                    print(f"[SHORT_ENTRY] decision=ENTER reason=ai_sell_confirmed")
                else:
                    print(f"[SHORT_ENTRY] decision=SKIP reason=confidence_below_min")
                    return False, 0, f"ai_reject: confidence={ai_confidence:.0f}% < {self.entry_min_ai_conf}%"
            else:
                print(f"[SHORT_ENTRY] decision=SKIP reason=ai_not_sell")
                return False, 0, f"ai_reject: decision={ai_decision} (require SELL)"
        else:
            return False, 0, f"unknown_entry_mode_{self.entry_mode}"

        if not should_buy:
            return False, 0, reason

        # 매수 금액 계산
        buy_amount = min(self.order_krw, available_krw)

        # 최소 주문 금액 체크
        if buy_amount < min_order_krw:
            return False, 0, f"insufficient_krw: available={available_krw:.0f} < min={min_order_krw:.0f}"

        print(f"[SHORT][ENTRY] symbol={symbol} price={current_price:,.0f} amount={buy_amount:,.0f} mode={self.entry_mode}")
        print(f"[SHORT][ENTRY] reason={reason}")
        return True, buy_amount, reason

    # ========================================
    # P1-553-C: 청산 로직 (다음 단계)
    # ========================================
    def check_exit(
        self,
        current_price: float,
        ai_decision: str = "HOLD",
    ) -> Tuple[bool, ExitReason, str]:
        """
        청산 조건 체크 (우선순위: 테스트훅 > 손절 > 타임아웃 > 트레일링 > 익절 > AI신호)

        Args:
            current_price: 현재가
            ai_decision: AI 판단 결과

        Returns:
            tuple: (should_exit, reason, detail_message)
        """
        # P1-557: 청산 체크 로그
        has_pos = self._position is not None
        print(f"[SHORT_EXIT] has_position={has_pos}")

        if not self._position:
            print(f"[SHORT_EXIT] decision=SKIP reason=no_position")
            return False, ExitReason.NONE, "no_position"

        pos = self._position
        entry_price = pos.entry_price
        pnl_pct = (current_price - entry_price) / entry_price

        print(f"[SHORT_EXIT] symbol={pos.symbol} entry={entry_price:,.0f} current={current_price:,.0f} pnl={pnl_pct*100:.2f}%")

        # P1-557: 테스트 훅 - 강제 EXIT
        if self.test_force_exit:
            print("[SHORT_TEST] force_exit triggered")
            print(f"[SHORT_EXIT] decision=EXIT reason=test_force_exit")
            return True, ExitReason.SIGNAL, "test_force_exit"

        # 1. 손절 체크 (최우선)
        if self.sl_pct > 0 and pnl_pct <= -self.sl_pct:
            msg = f"stop_loss triggered pnl={pnl_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%"
            print(f"[SHORT_ENGINE] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=stop_loss")
            return True, ExitReason.STOP_LOSS, msg

        # 2. 타임아웃 체크
        if self.max_hold_minutes > 0:
            hold_minutes = (datetime.now() - pos.entry_time).total_seconds() / 60
            if hold_minutes >= self.max_hold_minutes:
                msg = f"timeout triggered hold={hold_minutes:.0f}m >= max={self.max_hold_minutes}m"
                print(f"[SHORT_ENGINE] {msg}")
                print(f"[SHORT_EXIT] decision=EXIT reason=timeout")
                return True, ExitReason.TIMEOUT, msg

        # 3. 트레일링 스탑 체크
        if self.trail_on_pct > 0 and self.trail_off_pct > 0:
            # 트레일링 활성화 조건
            if not pos.trailing_active and pnl_pct >= self.trail_on_pct:
                pos.trailing_active = True
                pos.highest_price = current_price
                print(f"[SHORT_ENGINE] trailing_activated pnl={pnl_pct*100:.2f}% >= {self.trail_on_pct*100:.1f}%")

            # 트레일링 활성 상태에서 고점 대비 하락 체크
            if pos.trailing_active:
                # 고점 업데이트
                if current_price > pos.highest_price:
                    pos.highest_price = current_price

                # 고점 대비 하락률
                drop_from_high = (pos.highest_price - current_price) / pos.highest_price
                if drop_from_high >= self.trail_off_pct:
                    msg = f"trailing_stop triggered drop={drop_from_high*100:.2f}% >= {self.trail_off_pct*100:.1f}% from high={pos.highest_price:,.0f}"
                    print(f"[SHORT_ENGINE] {msg}")
                    print(f"[SHORT_EXIT] decision=EXIT reason=trailing_stop")
                    return True, ExitReason.TRAILING_STOP, msg

        # 4. 익절 체크
        if self.tp_pct > 0 and pnl_pct >= self.tp_pct:
            msg = f"take_profit triggered pnl={pnl_pct*100:.2f}% >= +{self.tp_pct*100:.1f}%"
            print(f"[SHORT_ENGINE] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=take_profit")
            return True, ExitReason.TAKE_PROFIT, msg

        # 5. AI 신호 체크 (entry_mode=ai일 때만)
        if self.entry_mode == "ai" and ai_decision.upper() == "SELL":
            msg = f"ai_signal_sell pnl={pnl_pct*100:.2f}%"
            print(f"[SHORT_ENGINE] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=ai_signal_sell")
            return True, ExitReason.SIGNAL, msg

        print(f"[SHORT_EXIT] decision=HOLD reason=no_exit_condition pnl={pnl_pct*100:.2f}%")
        return False, ExitReason.NONE, f"hold pnl={pnl_pct*100:.2f}%"

    # ========================================
    # 포지션 관리
    # ========================================
    def get_position(self) -> Optional[ShortPosition]:
        """현재 포지션 조회"""
        return self._position

    def has_position(self, symbol: str = None) -> bool:
        """포지션 보유 여부"""
        if not self._position:
            return False
        if symbol:
            return self._position.symbol == symbol
        return True

    def open_position(
        self,
        symbol: str,
        entry_price: float,
        quantity: float,
    ) -> ShortPosition:
        """포지션 오픈"""
        entry_time = datetime.now()
        self._position = ShortPosition(
            symbol=symbol,
            entry_price=entry_price,
            entry_time=entry_time,
            quantity=quantity,
            highest_price=entry_price,
            trailing_active=False,
        )
        # 상태 파일 저장
        short_position_state.save_position(
            symbol=symbol,
            entry_price=entry_price,
            entry_time=entry_time,
            quantity=quantity,
            highest_price=entry_price,
            trailing_active=False,
            mode=self.entry_mode,
        )
        print(f"[SHORT][ENTRY] symbol={symbol}")
        print(f"[SHORT][ENTRY] price={entry_price:,.0f}")
        print(f"[SHORT][ENTRY] qty={quantity:.8f}")
        print(f"[SHORT][ENTRY] mode={self.entry_mode}")
        return self._position

    def close_position(self, reason: ExitReason) -> Optional[ShortPosition]:
        """포지션 청산"""
        if not self._position:
            return None
        closed = self._position
        print(f"[SHORT_ENGINE] position_closed symbol={closed.symbol} reason={reason.value}")
        self._position = None
        # 상태 파일 삭제
        short_position_state.clear_position()
        return closed

    def update_highest_price(self, current_price: float):
        """트레일링용 고점 업데이트"""
        if self._position and current_price > self._position.highest_price:
            self._position.highest_price = current_price
