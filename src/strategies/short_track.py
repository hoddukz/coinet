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
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from enum import Enum

from src.state import short_position_state
from src.utils.alert_dedup import send_deduped_alert  # P1-599


class ExitReason(Enum):
    """
    P1-564: 청산 사유 (우선순위 순서 - 숫자가 낮을수록 우선)

    청산 판단 우선순위:
        0. TEST_FORCE_EXIT - 테스트 훅 (최우선)
        1. STOP_LOSS - 손절 (리스크 관리 최우선)
        1.5. BREAKEVEN - 본절 가드 (Phase 1.2)
        1.8. EARLY_ABANDON - 조기 포기 (STRATEGY-REBUILD Phase C: dead trade cut)
        2. TIMEOUT - 타임아웃 (시간 기반 강제 청산)
        3. TRAILING_STOP - 트레일링 스탑 (이익 보호)
        4. TAKE_PROFIT - 익절 (목표 수익 달성)
        5. SIGNAL - AI 신호 (재량적 판단)
        6. SYMBOL_SWITCH - 심볼 전환 (스캐너 주도)
    """
    NONE = "none"
    TEST_FORCE_EXIT = "test_force_exit"  # P1-564: Priority 0
    STOP_LOSS = "stop_loss"              # P1-564: Priority 1
    BREAKEVEN = "breakeven"              # Phase 1.2: Priority 1.5 - 본절 가드
    EARLY_ABANDON = "early_abandon"      # STRATEGY-REBUILD Phase C: Priority 1.8 - 조기 포기
    TIMEOUT = "timeout"                  # P1-564: Priority 2
    TRAILING_STOP = "trailing_stop"      # P1-564: Priority 3
    TAKE_PROFIT = "take_profit"          # P1-564: Priority 4
    SIGNAL = "signal"                    # P1-564: Priority 5 - AI 판단
    SYMBOL_SWITCH = "symbol_switch"      # P1-564: Priority 6 - 심볼 전환


# P1-564: 청산 우선순위 맵 (낮을수록 우선)
EXIT_PRIORITY = {
    ExitReason.TEST_FORCE_EXIT: 0,
    ExitReason.STOP_LOSS: 1,
    ExitReason.BREAKEVEN: 1.5,  # Phase 1.2: 본절 가드
    ExitReason.EARLY_ABANDON: 1.8,  # STRATEGY-REBUILD Phase C: 조기 포기
    ExitReason.TIMEOUT: 2,
    ExitReason.TRAILING_STOP: 3,
    ExitReason.TAKE_PROFIT: 4,
    ExitReason.SIGNAL: 5,
    ExitReason.SYMBOL_SWITCH: 6,
    ExitReason.NONE: 99,
}

@dataclass
class ShortPosition:
    """SHORT 포지션 정보"""
    symbol: str
    entry_price: float
    entry_time: datetime
    quantity: float
    highest_price: float = 0.0  # 트레일링용 고점
    trailing_active: bool = False  # 트레일링 활성화 여부
    breakeven_guard_active: bool = False  # Phase 1.2: 본절 가드 활성화 여부

    @property
    def is_valid(self) -> bool:
        return self.symbol and self.entry_price > 0 and self.quantity > 0


class ShortEngine:
    """SHORT 자동매매 엔진"""

    def __init__(self):
        # 환경변수 파싱 (standard 기본값 직접 적용)
        self.enabled = os.getenv("SHORT_ENGINE_ENABLED", "false").lower() == "true"
        self.entry_mode = os.getenv("SHORT_ENTRY_MODE", "rule").lower()
        self.order_krw = self._parse_float("SHORT_ORDER_KRW", 10000)
        self.switch_policy = os.getenv("SHORT_SWITCH_POLICY", "block_when_position").lower()

        # 손절/익절/트레일링 파라미터
        self.sl_pct = self._parse_float("SHORT_SL_PCT", 0.020)
        self.tp_pct = self._parse_float("SHORT_TP_PCT", 0.050)
        self.trail_on_pct = self._parse_float("SHORT_TRAIL_ON_PCT", 0.020)
        self.trail_off_pct = self._parse_float("SHORT_TRAIL_OFF_PCT", 0.010)
        self.max_hold_minutes = self._parse_int("SHORT_MAX_HOLD_MINUTES", 240)

        # Phase 1.2: 본절 가드 + 조기 트레일링
        self.breakeven_guard_pct = self._parse_float("SHORT_BREAKEVEN_GUARD_PCT", 0.015)  # +1.5% 터치 시 본절 가드 ON
        self.trail_early_pct = self._parse_float("SHORT_TRAIL_EARLY_PCT", 0.01)  # +1.0%에서 트레일링 조기 활성화
        self.extended_hold_minutes = self._parse_int("SHORT_EXTENDED_HOLD_MINUTES", 480)  # 모멘텀 시 연장 타임아웃 (8시간)

        # fix/partial-tp-and-rule-gate: rule 모드 하락추세 요구 조건부화 (A/B 실험용)
        self.rule_require_downtrend = os.getenv("SHORT_RULE_REQUIRE_DOWNTREND", "true").lower() == "true"

        # P1-553-R01 / P1-562: 진입 조건 파라미터
        self.entry_max_rsi = self._parse_float("SHORT_ENTRY_MAX_RSI", 35)
        self.entry_max_vol_pct = self._parse_float("SHORT_ENTRY_MAX_VOL_PCT", 6)
        self.entry_min_ai_conf = self._parse_float("SHORT_ENTRY_MIN_AI_CONF", 65)

        # P1-565: 진입 가드 파라미터
        # 급락 쿨다운: 24h 변동률 X% 이하면 cooldown 시간 대기
        self.entry_panic_drop_pct = self._parse_float("SHORT_ENTRY_PANIC_DROP_PCT", -10)  # -10% 이하
        self.entry_panic_cooldown_min = self._parse_int("SHORT_ENTRY_PANIC_COOLDOWN_MIN", 60)  # 60분 대기
        # 유동성 체크: 24h 거래대금 최소값
        self.entry_min_volume_krw = self._parse_float("SHORT_ENTRY_MIN_VOLUME_KRW", 1_000_000_000)  # 10억원
        # 급락 쿨다운 상태 (메모리)
        self._panic_cooldown_until: Optional[datetime] = None

        # TUNING-SHORT-T1: 강세장 SHORT 차단 (4H RSI 과열)
        self.block_4h_rsi = self._parse_float("SHORT_BLOCK_4H_RSI", 0)  # 0=비활성

        # P1-569: 연속 진입 제한 (전역)
        self.entry_cooldown_min = self._parse_int("SHORT_ENTRY_COOLDOWN_MIN", 60)  # 60분
        self._last_entry_time: Optional[datetime] = None

        # TUNING-SHORT-T0: 심볼별 재진입 쿨다운
        self.cooldown_sl_min = self._parse_int("SHORT_COOLDOWN_SL_MIN", 240)       # 손절 후 4시간
        self.cooldown_timeout_min = self._parse_int("SHORT_COOLDOWN_TIMEOUT_MIN", 120)  # 타임아웃 후 2시간
        self.cooldown_trail_min = self._parse_int("SHORT_COOLDOWN_TRAIL_MIN", 60)  # 트레일링/익절 후 1시간
        self._symbol_exit_time: dict = {}    # {symbol: datetime}
        self._symbol_exit_reason: dict = {}  # {symbol: ExitReason}

        # TUNING-SHORT-T2: Break-even SL
        self.breakeven_trigger_pct = self._parse_float("SHORT_BREAKEVEN_TRIGGER_PCT", 0)  # 0=비활성
        self._t2_breakeven_active = False
        self._t2_breakeven_sl_price = 0.0

        # STRATEGY-REBUILD Phase C: 조기 포기 (dead trade cut)
        self.early_abandon_min = self._parse_int("SHORT_EARLY_ABANDON_MIN", 0)  # 0=비활성
        self.early_abandon_mfe_pct = self._parse_float("SHORT_EARLY_ABANDON_MFE_PCT", 0.003)

        # P1-572: SELL 재시도 정책
        self.sell_retry_max = self._parse_int("SHORT_SELL_RETRY_MAX", 3)
        self.sell_retry_backoff_sec = self._parse_int("SHORT_SELL_RETRY_BACKOFF_SEC", 10)
        self._sell_retry_count: int = 0
        self._sell_retry_pending: bool = False  # 재시도 대기 상태 (스위치/진입 차단)

        # P1-557 + P1-576: 테스트 훅
        self.test_force_open = os.getenv("SHORT_TEST_FORCE_OPEN", "").lower() in ("1", "true")
        self.test_force_exit = os.getenv("SHORT_TEST_FORCE_EXIT", "").lower() in ("1", "true")
        self.test_skip_reconcile = os.getenv("SHORT_TEST_SKIP_RECONCILE", "").lower() in ("1", "true")

        # P1-577: LIVE 가드 환경변수
        self.live_allow = os.getenv("SHORT_LIVE_ALLOW", "").upper() == "YES"
        self._live_guard_applied = False

        # 현재 포지션 (메모리)
        self._position: Optional[ShortPosition] = None

        # 상태 파일에서 포지션 복구
        self._load_position_from_state()

        # P1-576: 테스트 훅 - 강제 OPEN 주입 (state 영속화 포함)
        if self.test_force_open and not self._position:
            self._inject_test_position(persist=True)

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

    def _collect_test_flags(self) -> list:
        """P1-579: 활성화된 테스트 플래그 수집"""
        flags = []
        if os.getenv("TEST_NO_GEMINI", "").lower() in ("1", "true", "yes"):
            flags.append("TEST_NO_GEMINI")
        if os.getenv("TEST_NO_TELEGRAM", "").lower() in ("1", "true", "yes"):
            flags.append("TEST_NO_TELEGRAM")
        if self.test_force_open:
            flags.append("SHORT_TEST_FORCE_OPEN")
        if self.test_force_exit:
            flags.append("SHORT_TEST_FORCE_EXIT")
        if self.test_skip_reconcile:
            flags.append("SHORT_TEST_SKIP_RECONCILE")
        return flags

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
                    breakeven_guard_active=data.get("breakeven_guard_active", False),  # Phase 1.2
                )
                # Phase 1.2: 본절 가드 복구 로그
                if self._position.breakeven_guard_active:
                    print(f"[SHORT_ENGINE] breakeven_guard_restored=True")
                print(f"[SHORT_ENGINE] position_restored symbol={self._position.symbol}")
            except Exception as e:
                print(f"[SHORT_ENGINE][WARN] position restore failed: {e}")

    def _inject_test_position(self, persist: bool = False):
        """P1-557 + P1-576: 테스트용 가짜 포지션 주입"""
        entry_time = datetime.now()
        self._position = ShortPosition(
            symbol="KRW-BTC",
            entry_price=100000000,  # 1억원 (테스트용)
            entry_time=entry_time,
            quantity=0.0001,
            highest_price=100000000,
            trailing_active=False,
            breakeven_guard_active=False,  # Phase 1.2
        )
        # P1-576: state 파일에도 영속화
        if persist:
            short_position_state.save_position(
                symbol=self._position.symbol,
                entry_price=self._position.entry_price,
                entry_time=entry_time,
                quantity=self._position.quantity,
                highest_price=self._position.highest_price,
                trailing_active=self._position.trailing_active,
                breakeven_guard_active=self._position.breakeven_guard_active,  # Phase 1.2
                mode="test",
                entry_reason="test_force_open",
            )
            print("[SHORT_TEST] force_open injected & persisted")
        else:
            print("[SHORT_TEST] force_open injected")
        print(f"[SHORT_TEST] symbol={self._position.symbol} entry_price={self._position.entry_price:,.0f}")

    @staticmethod
    def _restore_reconcile_cost(trading_stats, symbol: str, entry_price: float, quantity: float):
        """fix/ledger-reconcile: reconcile clear 시 매수 원금 복원 (복원 실패가 reconcile을 막지 않도록 격리)"""
        if not trading_stats or not symbol:
            return
        try:
            trading_stats.restore_open_cost(symbol, fallback_amount=entry_price * quantity)
        except Exception as e:
            print(f"[SHORT_RECONCILE][WARN] restore_open_cost failed: {e}")

    def reconcile_position(self, holdings: dict, dry_run: bool = True, notifier=None, holdings_detail: dict = None, recent_sell_price: float = 0.0, trading_stats=None) -> str:
        """
        P1-566 + P1-576 + P1-584 + P1-600 + P1-619: 포지션 상태 정합성 체크 및 자가복구

        P1-584 R3: reconcile 결과는 KEEP/CLEARED/FIXED/ADOPTED 중 하나
        P1-584 R4: 표준 로그 [SHORT_RECONCILE] decision=KEEP|CLEARED|FIXED|ADOPTED reason=...
        P1-600: state 없고 잔고 있으면 ADOPTED (자동 이어받기)
        P1-619: recent_sell_price로 reconcile_cleared 시 pnl 계산

        Args:
            holdings: 실제 잔고 딕셔너리 {symbol: qty}
            dry_run: DRY_RUN 모드 여부
            notifier: TelegramNotifier (LIVE 알림용)
            holdings_detail: P1-600 상세 잔고 {symbol: {qty, avg_buy_price, ...}} (옵션)
            recent_sell_price: P1-619 업비트 최근 매도 체결가
            trading_stats: fix/ledger-reconcile - 제공 시 clear 처리에서
                            매수 원금(open_buy_costs)을 ending_balance로 복원

        Returns:
            str: "KEEP" | "CLEARED" | "FIXED" | "ADOPTED" | "SKIPPED"
        """
        # P1-576: 테스트용 reconcile 스킵
        if self.test_skip_reconcile:
            print("[SHORT_RECONCILE] decision=SKIPPED reason=SHORT_TEST_SKIP_RECONCILE")
            return "SKIPPED"

        state_symbol = self._position.symbol if self._position else None
        state_qty = self._position.quantity if self._position else 0
        state_entry_price = self._position.entry_price if self._position else 0

        # 실제 잔고에서 state 심볼의 수량 확인
        actual_qty = holdings.get(state_symbol, 0) if state_symbol else 0

        # 케이스 1: state=OPEN, 실제=0 → state clear
        if state_symbol and state_qty > 0 and actual_qty == 0:
            reason = f"state={state_symbol}_qty={state_qty:.8f}_but_actual=0"
            # P1-619: 청산가 로그
            exit_price_info = f" exit_price={recent_sell_price:,.0f}" if recent_sell_price > 0 else ""
            if dry_run:
                # DRY_RUN: 자동 정정
                self._position = None
                short_position_state.clear_position(reason="reconcile_cleared", exit_price=recent_sell_price)
                self._restore_reconcile_cost(trading_stats, state_symbol, state_entry_price, state_qty)
                print(f"[SHORT_RECONCILE] decision=CLEARED reason={reason}{exit_price_info}")
                return "CLEARED"
            else:
                # LIVE: 경고 + 텔레그램 (수동 확인 필요하지만 일단 CLEARED 처리)
                # P1-584: LIVE에서도 명확한 decision 반환
                print(f"[SHORT_RECONCILE] decision=CLEARED reason={reason} mode=LIVE_WARN{exit_price_info}")
                # P1-599: 디듀프 적용 알림
                if notifier:
                    send_deduped_alert(
                        notifier,
                        scope="SHORT",
                        symbol=state_symbol,
                        case="GHOST_STATE",
                        message=f"SHORT 포지션 정합성 불일치\nstate={state_symbol} qty={state_qty:.8f} but actual=0\n자동 CLEARED 처리됨",
                        context="SHORT_STATE_RECONCILE",
                    )
                self._position = None
                short_position_state.clear_position(reason="reconcile_live_cleared", exit_price=recent_sell_price)
                self._restore_reconcile_cost(trading_stats, state_symbol, state_entry_price, state_qty)
                return "CLEARED"

        # 케이스 2: state=NONE, 실제>0 → P1-600 ADOPTED (자동 이어받기) 또는 경고
        if not state_symbol and holdings:
            # P1-621: LONG 심볼 목록 로드 (SHORT에서 제외)
            long_symbols_raw = os.getenv("LONG_SYMBOLS", "").strip()
            long_symbols = [s.strip().upper() for s in long_symbols_raw.split(",") if s.strip()]

            # SHORT 엔진용 심볼 중 잔고가 있는지 확인
            for symbol, qty in holdings.items():
                if qty > 0:
                    # P1-621: LONG 심볼은 SHORT에서 ADOPTED 금지
                    if symbol.upper() in long_symbols:
                        print(f"[SHORT_RECONCILE] decision=SKIPPED reason=long_symbol symbol={symbol}")
                        continue

                    reason = f"state=NONE_but_actual={symbol}_qty={qty:.8f}"

                    # P1-600: holdings_detail에 평균매수가가 있으면 자동 이어받기
                    if holdings_detail and symbol in holdings_detail:
                        detail = holdings_detail[symbol]
                        avg_price = detail.get("avg_buy_price", 0)
                        if avg_price > 0:
                            # 자동으로 포지션 생성 (ADOPTED)
                            self._position = ShortPosition(
                                symbol=symbol,
                                entry_price=avg_price,
                                entry_time=datetime.now(),
                                quantity=qty,
                                highest_price=avg_price,  # 고점을 진입가로 초기화
                                trailing_active=False,
                                breakeven_guard_active=False,  # Phase 1.2
                            )
                            short_position_state.save_position(
                                symbol=symbol,
                                entry_price=avg_price,
                                entry_time=datetime.now(),
                                quantity=qty,
                                highest_price=avg_price,
                                trailing_active=False,
                                breakeven_guard_active=False,  # Phase 1.2
                                mode="rule",
                                entry_reason="reconcile_adopted",
                            )
                            print(f"[SHORT_RECONCILE] decision=ADOPTED reason={reason} avg_price={avg_price:,.0f}")
                            return "ADOPTED"

                    # P1-584: entry_price 없이 rebuild 불가 → KEEP 처리 (수동 확인)
                    print(f"[SHORT_RECONCILE] decision=KEEP reason={reason}_manual_check_required")
                    # P1-599: 디듀프 적용 알림
                    if notifier and not dry_run:
                        send_deduped_alert(
                            notifier,
                            scope="SHORT",
                            symbol=symbol,
                            case="MISSING_STATE",
                            message=f"SHORT 미추적 잔고 발견\n{symbol} qty={qty:.8f}\nentry_price 알 수 없어 수동 확인 필요",
                            context="SHORT_STATE_RECONCILE",
                        )
                    return "KEEP"  # state는 NONE 유지, 수동 처리 필요

        # 케이스 3: 수량 불일치 → FIXED (수량 조정)
        if state_symbol and state_qty > 0 and actual_qty > 0 and abs(state_qty - actual_qty) > 1e-8:
            reason = f"qty_mismatch_state={state_qty:.8f}_actual={actual_qty:.8f}"
            # P1-584: 수량만 다르면 FIXED (state 수량을 actual로 조정)
            self._position.quantity = actual_qty
            short_position_state.save_position(
                symbol=self._position.symbol,
                entry_price=self._position.entry_price,
                entry_time=self._position.entry_time,
                quantity=actual_qty,
                highest_price=self._position.highest_price,
                trailing_active=self._position.trailing_active,
                breakeven_guard_active=self._position.breakeven_guard_active,  # Phase 1.2
                mode=self.entry_mode,  # Fixed: use engine's entry_mode
                entry_reason=f"reconcile_fixed:{reason}",
            )
            print(f"[SHORT_RECONCILE] decision=FIXED reason={reason}")
            return "FIXED"

        # 케이스 4: 정상 (state와 실제 일치)
        if state_symbol:
            print(f"[SHORT_RECONCILE] decision=KEEP reason=state_matches_actual symbol={state_symbol} qty={state_qty:.8f}")
        else:
            print("[SHORT_RECONCILE] decision=KEEP reason=no_position_no_holdings")
        return "KEEP"

    # ========================================
    # P1-572: SELL 재시도 정책
    # ========================================
    def mark_sell_failed(self):
        """SELL 실패 시 재시도 카운트 증가"""
        self._sell_retry_count += 1
        self._sell_retry_pending = True
        print(f"[SHORT_SELL_RETRY] count={self._sell_retry_count}/{self.sell_retry_max}")
        if self._sell_retry_count >= self.sell_retry_max:
            print(f"[SHORT_SELL_RETRY] max_reached -> SAFE_HOLD mode")
            return "SAFE_HOLD"
        return "RETRY"

    def mark_sell_success(self):
        """SELL 성공 시 재시도 상태 초기화"""
        self._sell_retry_count = 0
        self._sell_retry_pending = False

    def is_sell_retry_pending(self) -> bool:
        """재시도 대기 상태 여부 (스위치/진입 차단용)"""
        return self._sell_retry_pending

    def get_sell_retry_info(self) -> dict:
        """재시도 상태 정보"""
        return {
            "retry_count": self._sell_retry_count,
            "max_retries": self.sell_retry_max,
            "pending": self._sell_retry_pending,
            "backoff_sec": self.sell_retry_backoff_sec,
        }

    # ========================================
    # P1-577 + P1-579: LIVE 가드 (킬스위치 + 테스트 플래그 가드)
    # ========================================
    def apply_live_guard(self, is_live: bool) -> str:
        """
        P1-577 + P1-579: LIVE 모드 안전장치 적용

        LIVE 모드에서:
        - SHORT_LIVE_ALLOW=YES가 없으면 엔진 강제 비활성화
        - 테스트 플래그가 켜져 있으면 즉시 종료 (사고 방지)

        Args:
            is_live: LIVE 모드 여부 (--live 인자)

        Returns:
            str: "OK" | "DISABLED" | "EXIT_TEST_FLAGS"
        """
        if self._live_guard_applied:
            return "OK" if self.enabled else "DISABLED"

        self._live_guard_applied = True

        if not is_live:
            return "OK"

        # P1-579: LIVE 모드에서 테스트 플래그 체크 (즉시 종료)
        test_flags = self._collect_test_flags()
        if test_flags:
            flags_str = ",".join(test_flags)
            print(f"[SHORT_GUARD][FATAL] test_flags_in_live={flags_str}")
            print("[SHORT_GUARD][FATAL] Cannot run LIVE with test flags. Exiting.")
            return "EXIT_TEST_FLAGS"

        # P1-577: LIVE 모드에서 SHORT_LIVE_ALLOW=YES 필수
        if self.enabled and not self.live_allow:
            self.enabled = False
            print("[SHORT_GUARD] disabled_in_live reason=SHORT_LIVE_ALLOW not set")
            return "DISABLED"

        return "OK"

        return False

    # ========================================
    # P1-573: 스위치 차단 상태 확인
    # ========================================
    def should_block_switch(self) -> tuple:
        """
        심볼 스위치 차단 여부 확인

        Returns:
            tuple: (should_block: bool, reason: str)
        """
        # 포지션 보유 시 차단
        if self._position:
            return True, "position_open"
        # SELL 재시도 대기 중 차단
        if self._sell_retry_pending:
            return True, "sell_retry_pending"
        return False, ""

    def print_status_oneline(self):
        """P1-559 + P1-579 + Phase 1.2 + Dynamic Regime: 사이클 시작 시 1줄 상태 출력"""
        test_flags = self._collect_test_flags()
        test_flags_str = ",".join(test_flags) if test_flags else "none"

        # 기본 1줄 요약
        print(
            f"[SHORT_CONFIG] enabled={self.enabled} entry_mode={self.entry_mode} "
            f"sl={self.sl_pct*100:.1f}% tp={self.tp_pct*100:.1f}% "
            f"trail_on={self.trail_on_pct*100:.1f}% trail_off={self.trail_off_pct*100:.1f}% "
            f"max_hold={self.max_hold_minutes}m min_rsi={self.entry_max_rsi} "
            f"max_vol={self.entry_max_vol_pct}% min_ai_conf={self.entry_min_ai_conf} "
            f"test_flags={test_flags_str}"
        )

        # Phase 1.2: 본절 가드 / 조기 트레일링 설정 출력
        print(
            f"[SHORT_CONFIG][Phase1.2] be_guard={self.breakeven_guard_pct*100:.1f}% "
            f"trail_early={self.trail_early_pct*100:.1f}% extended_hold={self.extended_hold_minutes}m"
        )

        # P1-579: 테스트 플래그 경고
        if test_flags:
            print(f"[SHORT_CONFIG][WARN] test_flags={test_flags_str} (do not use in LIVE)")

    def print_status(self):
        """SHORT 엔진 설정 출력 (Phase 1.2 포함)"""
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
        # Phase 1.2
        print(f"  breakeven_guard_pct: {self.breakeven_guard_pct*100:.1f}%")
        print(f"  trail_early_pct: {self.trail_early_pct*100:.1f}%")
        print(f"  extended_hold_minutes: {self.extended_hold_minutes}")
        if self._position:
            pos = self._position
            print(f"  position: {pos.symbol} qty={pos.quantity:.8f} entry={pos.entry_price:,.0f}")
            print(f"    trailing={pos.trailing_active} be_guard={pos.breakeven_guard_active} high={pos.highest_price:,.0f}")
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
        change_24h_pct: float = 0,
        volume_24h_krw: float = 0,
    ) -> Tuple[bool, float, str]:
        """
        진입 판단 (P1-553-R01 + P1-565)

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
            change_24h_pct: 24시간 변동률 (%) - P1-565
            volume_24h_krw: 24시간 거래대금 (원) - P1-565

        Returns:
            tuple: (should_buy, buy_amount_krw, reason)
        """
        # 엔진 비활성화 시 진입 불가
        if not self.enabled:
            return False, 0, "engine_disabled"

        # Task 2-B-1: Dynamic Regime 제거, STANDARD 고정
        current_regime = "STANDARD"

        # 설정값: 환경변수/프로파일 기본값 사용
        dynamic_rsi_threshold = self.entry_max_rsi
        dynamic_min_confidence = self.entry_min_ai_conf

        # 진입 시도 로그
        print(
            f"[Short] Checking Entry... (Mode: {current_regime}, RSI_Limit: {dynamic_rsi_threshold}, "
            f"MinConf: {dynamic_min_confidence}%)"
        )

        # ========================================
        # Phase 1: 추세 필터 (하락장 브레이크)
        # ========================================
        try:
            from src.filters import trend_filter_4h, TrendFilterState
            trend_state = trend_filter_4h.evaluate(symbol=symbol)

            if trend_state != TrendFilterState.ALLOW:
                self._log_entry_block(symbol, f"trend_{trend_state.value}")
                return False, 0, f"trend_block: {symbol} 하락추세 (state={trend_state.value})"
        except Exception as e:
            print(f"[SHORT_TREND_FILTER] error={e}")
            # 필터 오류 시 안전하게 BLOCK
            return False, 0, f"trend_block: 필터 오류 ({e})"

        # P1-607: LONG 심볼 가드 (스캐너 우회 경로 방어)
        long_symbols_raw = os.getenv("LONG_SYMBOLS", "").strip()
        if long_symbols_raw:
            long_symbols = [s.strip().upper() for s in long_symbols_raw.split(",") if s.strip()]
            if symbol.upper() in long_symbols:
                print(f"[SHORT_ENTRY][P1-607] LONG 심볼 제외: {symbol} (LONG_SYMBOLS={long_symbols})")
                return False, 0, f"long_symbol_conflict: {symbol}"

        # 이미 포지션 보유 시 진입 불가
        if self.has_position():
            return False, 0, "position_exists"

        # P1-572: SELL 재시도 대기 중 진입 불가
        if self._sell_retry_pending:
            print(f"[SHORT_ENTRY] decision=SKIP reason=sell_retry_pending")
            return False, 0, "sell_retry_pending"

        # ========================================
        # Phase 3B LIVE: 가드레일 체크
        # ========================================
        try:
            from src.state import short_guardrail_state
            guardrail_pass, guardrail_reason = short_guardrail_state.check_guardrails(
                capital=float(os.getenv("INITIAL_BALANCE", "500000"))
            )
            if not guardrail_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=guardrail_{guardrail_reason}")
                return False, 0, f"guardrail_reject: {guardrail_reason}"
        except Exception as e:
            print(f"[SHORT_ENTRY][WARN] guardrail check failed: {e}")
            # 북극성 1순위(하방 방어): 안전장치 상태를 모르면 진입하지 않는다 (fail-closed)
            return False, 0, f"guardrail_error_failclosed: {e}"

        # ========================================
        # P1-565: 진입 가드 체크
        # ========================================
        print(f"[SHORT_ENTRY][GUARD] checking entry guards...")

        # (1) 급락 쿨다운 체크
        if self._panic_cooldown_until and datetime.now() < self._panic_cooldown_until:
            remaining = (self._panic_cooldown_until - datetime.now()).total_seconds() / 60
            print(f"[SHORT_ENTRY][GUARD] panic_cooldown active, remaining={remaining:.0f}m")
            print(f"[SHORT_ENTRY] decision=SKIP reason=panic_cooldown_active")
            return False, 0, f"guard_reject: panic_cooldown remaining={remaining:.0f}m"

        # (2) 급락 감지 → 쿨다운 설정
        if self.entry_panic_drop_pct < 0 and change_24h_pct <= self.entry_panic_drop_pct:
            self._panic_cooldown_until = datetime.now() + timedelta(minutes=self.entry_panic_cooldown_min)
            print(f"[SHORT_ENTRY][GUARD] panic_drop detected: change_24h={change_24h_pct:.2f}% <= {self.entry_panic_drop_pct}%")
            print(f"[SHORT_ENTRY][GUARD] cooldown set for {self.entry_panic_cooldown_min}m")
            print(f"[SHORT_ENTRY] decision=SKIP reason=panic_drop_detected")
            return False, 0, f"guard_reject: panic_drop change_24h={change_24h_pct:.2f}% cooldown={self.entry_panic_cooldown_min}m"

        # (3) 유동성 체크
        if self.entry_min_volume_krw > 0 and volume_24h_krw < self.entry_min_volume_krw:
            vol_b = volume_24h_krw / 1e9
            min_b = self.entry_min_volume_krw / 1e9
            print(f"[SHORT_ENTRY][GUARD] low_liquidity: vol_24h={vol_b:.2f}B < min={min_b:.2f}B")
            print(f"[SHORT_ENTRY] decision=SKIP reason=low_liquidity")
            return False, 0, f"guard_reject: volume={vol_b:.2f}B < min={min_b:.2f}B"

        # (4) P1-569: 연속 진입 제한
        if self.entry_cooldown_min > 0 and self._last_entry_time:
            elapsed = (datetime.now() - self._last_entry_time).total_seconds() / 60
            if elapsed < self.entry_cooldown_min:
                remaining = self.entry_cooldown_min - elapsed
                print(f"[SHORT_ENTRY][GUARD] entry_cooldown active: elapsed={elapsed:.0f}m < cooldown={self.entry_cooldown_min}m")
                print(f"[SHORT_ENTRY] decision=SKIP reason=entry_cooldown")
                return False, 0, f"guard_reject: entry_cooldown remaining={remaining:.0f}m"

        # TUNING-SHORT-T0: 심볼별 재진입 쿨다운
        if symbol in self._symbol_exit_time:
            sym_reason = self._symbol_exit_reason.get(symbol)
            sym_cooldown = self._get_symbol_cooldown(sym_reason)
            sym_elapsed = (datetime.now() - self._symbol_exit_time[symbol]).total_seconds() / 60
            if sym_elapsed < sym_cooldown:
                remaining = sym_cooldown - sym_elapsed
                print(f"[SHORT_ENTRY][GUARD] symbol_cooldown active: symbol={symbol} exit={sym_reason.value if sym_reason else 'unknown'} elapsed={sym_elapsed:.0f}m < {sym_cooldown:.0f}m")
                print(f"[SHORT_ENTRY] decision=SKIP reason=symbol_cooldown")
                return False, 0, f"guard_reject: symbol_cooldown remaining={remaining:.0f}m"

        print(f"[SHORT_ENTRY][GUARD] all guards passed")

        # TUNING-SHORT-T1: 강세장 SHORT 차단 (4H RSI 과열)
        if self.block_4h_rsi > 0:
            try:
                from src.filters.ohlcv_cache import ohlcv_cache
                from src.analysis.technical_indicators import _calculate_rsi
                df_4h = ohlcv_cache.get(symbol, "minute240", count=20)
                if df_4h is not None and len(df_4h) >= 14:
                    rsi_4h = float(_calculate_rsi(df_4h['close']).iloc[-1])
                    print(f"[SHORT_ENTRY][GUARD] bull_market_check: 4H_RSI={rsi_4h:.1f} threshold={self.block_4h_rsi}")
                    if rsi_4h > self.block_4h_rsi:
                        self._log_entry_block(symbol, "bull_market_filter")
                        return False, 0, f"guard_reject: bull_market 4H_RSI={rsi_4h:.1f} > {self.block_4h_rsi}"
            except Exception as e:
                print(f"[SHORT_ENTRY][WARN] bull_market_filter error: {e}")

        # 진입 모드별 판단
        should_buy = False
        reason = ""

        if self.entry_mode == "rule":
            # P1-558: 규칙 기반 진입 조건 상세 로그
            print(f"[SHORT_ENTRY][RULE] checking conditions...")

            if self.rule_require_downtrend:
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
            else:
                print(f"[SHORT_ENTRY][RULE] downtrend/ma check skipped (SHORT_RULE_REQUIRE_DOWNTREND=false)")

            # (3) P1-562: RSI <= 최대값 (과매도 구간에서만 진입)
            rsi_pass = (rsi <= self.entry_max_rsi)
            print(f"[SHORT_ENTRY][RULE] rsi={rsi:.1f} max={self.entry_max_rsi} pass={1 if rsi_pass else 0}")
            if not rsi_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=rsi_above_max")
                return False, 0, f"rule_reject: rsi={rsi:.1f} > {self.entry_max_rsi} (require oversold)"

            # (4) 변동성 <= 최대값
            vol_pass = (self.entry_max_vol_pct <= 0 or volatility_pct <= self.entry_max_vol_pct)
            print(f"[SHORT_ENTRY][RULE] volatility={volatility_pct:.1f}% max={self.entry_max_vol_pct}% pass={1 if vol_pass else 0}")
            if not vol_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=volatility_too_high")
                return False, 0, f"rule_reject: volatility={volatility_pct:.1f}% > {self.entry_max_vol_pct}%"

            # 모든 조건 통과
            should_buy = True
            if self.rule_require_downtrend:
                reason = f"rule_entry: trend={trend} ma={ma_alignment} rsi={rsi:.1f} vol={volatility_pct:.1f}%"
            else:
                reason = f"rule_entry: rsi={rsi:.1f} vol={volatility_pct:.1f}% (downtrend_check=off)"
            print(f"[SHORT_ENTRY] decision=ENTER reason=all_conditions_passed")

        elif self.entry_mode == "ai":
            # P1-558: AI 모드 상세 로그
            # Dynamic Regime: 동적 확신도 임계값 적용
            effective_min_conf = dynamic_min_confidence
            print(f"[SHORT_ENTRY][AI] checking conditions...")
            print(f"[SHORT_ENTRY][AI] decision={ai_decision} confidence={ai_confidence:.0f}% min_required={effective_min_conf}% (Mode: {current_regime})")

            # P1-615: AI가 BUY 판단 + 최소 확신도 충족 시 SHORT 진입
            # (BUY = 반등 예상 = SHORT 전략과 일치)
            if ai_decision.upper() == "BUY":
                if ai_confidence >= effective_min_conf:
                    should_buy = True
                    reason = f"ai_entry: decision={ai_decision} confidence={ai_confidence:.0f}% regime={current_regime}"
                    print(f"[SHORT_ENTRY] decision=ENTER reason=ai_buy_confirmed (regime={current_regime})")
                else:
                    print(f"[SHORT_ENTRY] decision=SKIP reason=confidence_below_min")
                    return False, 0, f"ai_reject: confidence={ai_confidence:.0f}% < {effective_min_conf}% (regime={current_regime})"
            else:
                print(f"[SHORT_ENTRY] decision=SKIP reason=ai_not_buy")
                return False, 0, f"ai_reject: decision={ai_decision} (require BUY)"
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
        청산 조건 체크 (Phase 1.2 적용)

        우선순위: 테스트훅 > 손절 > 본절가드 > 타임아웃 > 트레일링 > 익절 > AI신호

        Phase 1.2 변경사항:
        - 본절 가드: +1.5% 터치 시 활성화, 이후 0% 이하로 떨어지면 본절 청산
        - 조기 트레일링: +1.0%에서 트레일링 활성화 (기존 trail_on_pct 대신)
        - 모멘텀 기반 타임아웃 연장: 고점 갱신 또는 트레일링 활성 시 연장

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

        # P1-623: MFE(최고가) 추적 - trailing 상태와 무관하게 항상 갱신
        if current_price > pos.highest_price:
            pos.highest_price = current_price
            self._save_position_state()  # 고점 갱신 시 저장 (meta 보존됨)

        print(f"[SHORT_EXIT] symbol={pos.symbol} entry={entry_price:,.0f} current={current_price:,.0f} pnl={pnl_pct*100:.2f}%")
        print(f"[SHORT_EXIT] breakeven_guard={pos.breakeven_guard_active} trailing={pos.trailing_active} high={pos.highest_price:,.0f}")

        # P1-557 + P1-564: 테스트 훅 - 강제 EXIT (Priority 0)
        if self.test_force_exit:
            print("[SHORT_TEST] force_exit triggered")
            print(f"[SHORT_EXIT] decision=EXIT reason=test_force_exit priority=0")
            return True, ExitReason.TEST_FORCE_EXIT, "test_force_exit"

        # P1-564: 1. 손절 체크 (Priority 1 - 최우선)
        if self.sl_pct > 0 and pnl_pct <= -self.sl_pct:
            msg = f"stop_loss triggered pnl={pnl_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%"
            print(f"[SHORT_ENGINE] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=stop_loss priority=1")
            return True, ExitReason.STOP_LOSS, msg

        # ========================================
        # Phase 1.2: 본절 가드 체크 (Priority 1.5)
        # ========================================
        if self.breakeven_guard_pct > 0:
            # 본절 가드 활성화 조건: PnL >= breakeven_guard_pct
            if not pos.breakeven_guard_active and pnl_pct >= self.breakeven_guard_pct:
                pos.breakeven_guard_active = True
                self._save_position_state()  # 상태 저장
                print(f"[SHORT_ENGINE][Phase1.2] breakeven_guard_activated pnl={pnl_pct*100:.2f}% >= {self.breakeven_guard_pct*100:.1f}%")

            # 본절 가드 활성 상태에서 PnL <= 0 이면 본절 청산
            if pos.breakeven_guard_active and pnl_pct <= 0:
                msg = f"breakeven_guard triggered pnl={pnl_pct*100:.2f}% <= 0% (guard_activated_at={self.breakeven_guard_pct*100:.1f}%)"
                print(f"[SHORT_ENGINE][Phase1.2] {msg}")
                print(f"[SHORT_EXIT] decision=EXIT reason=breakeven priority=1.5")
                return True, ExitReason.BREAKEVEN, msg

        # TUNING-SHORT-T2: Break-even SL 가격 도달 시 청산 (Priority 1.5)
        if self._t2_breakeven_active and current_price <= self._t2_breakeven_sl_price:
            msg = f"t2_breakeven_sl triggered current={current_price:,.0f} <= sl={self._t2_breakeven_sl_price:,.0f}"
            print(f"[SHORT_ENGINE][T2] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=breakeven priority=1.5")
            return True, ExitReason.BREAKEVEN, msg

        # STRATEGY-REBUILD Phase C: 조기 포기 (dead trade cut) — Priority 1.8
        if self.early_abandon_min > 0 and pos.entry_time:
            hold_min = (datetime.now() - pos.entry_time).total_seconds() / 60
            mfe_pct = (pos.highest_price - entry_price) / entry_price if entry_price > 0 else 0
            if hold_min >= self.early_abandon_min and mfe_pct < self.early_abandon_mfe_pct:
                msg = (
                    f"early_abandon triggered hold={hold_min:.0f}m >= {self.early_abandon_min}m "
                    f"mfe={mfe_pct*100:.2f}% < {self.early_abandon_mfe_pct*100:.1f}%"
                )
                print(f"[SHORT_ENGINE] {msg}")
                print(f"[SHORT_EXIT] decision=EXIT reason=early_abandon priority=1.8")
                return True, ExitReason.EARLY_ABANDON, msg

        # ========================================
        # Phase 1.2 + Phase 4: 타임아웃 체크 (모멘텀 + 레짐 기반 연장)
        # ========================================
        if self.max_hold_minutes > 0:
            hold_minutes = (datetime.now() - pos.entry_time).total_seconds() / 60

            # 모멘텀 판단: 고점 갱신 중이거나 트레일링 활성화
            has_momentum = pos.trailing_active or (current_price > pos.highest_price)

            # 기본 타임아웃 결정
            effective_timeout = self.extended_hold_minutes if has_momentum else self.max_hold_minutes

            if hold_minutes >= effective_timeout:
                msg = f"timeout triggered hold={hold_minutes:.0f}m >= max={effective_timeout:.0f}m (momentum={has_momentum})"
                print(f"[SHORT_ENGINE] {msg}")
                print(f"[SHORT_EXIT] decision=EXIT reason=timeout priority=2")
                return True, ExitReason.TIMEOUT, msg

        # ========================================
        # Phase 1.2: 조기 트레일링 스탑 (Priority 3)
        # ========================================
        # trail_early_pct (1.0%)에서 조기 활성화, 기존 trail_on_pct보다 빠름
        early_trail_threshold = min(self.trail_early_pct, self.trail_on_pct) if self.trail_early_pct > 0 else self.trail_on_pct

        if early_trail_threshold > 0 and self.trail_off_pct > 0:
            # 트레일링 활성화 조건 (조기 활성화 적용)
            if not pos.trailing_active and pnl_pct >= early_trail_threshold:
                pos.trailing_active = True
                pos.highest_price = current_price
                self._save_position_state()  # 상태 저장
                print(f"[SHORT_ENGINE][Phase1.2] trailing_early_activated pnl={pnl_pct*100:.2f}% >= {early_trail_threshold*100:.1f}%")

            # 트레일링 활성 상태에서 고점 대비 하락 체크
            if pos.trailing_active:
                # 고점 업데이트
                if current_price > pos.highest_price:
                    pos.highest_price = current_price
                    self._save_position_state()  # 고점 갱신 시 저장

                # 고점 대비 하락률
                drop_from_high = (pos.highest_price - current_price) / pos.highest_price
                if drop_from_high >= self.trail_off_pct:
                    msg = f"trailing_stop triggered drop={drop_from_high*100:.2f}% >= {self.trail_off_pct*100:.1f}% from high={pos.highest_price:,.0f}"
                    print(f"[SHORT_ENGINE] {msg}")
                    print(f"[SHORT_EXIT] decision=EXIT reason=trailing_stop priority=3")
                    return True, ExitReason.TRAILING_STOP, msg

        # P1-564: 4. 익절 체크 (Priority 4)
        if self.tp_pct > 0 and pnl_pct >= self.tp_pct:
            msg = f"take_profit triggered pnl={pnl_pct*100:.2f}% >= +{self.tp_pct*100:.1f}%"
            print(f"[SHORT_ENGINE] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=take_profit priority=4")
            return True, ExitReason.TAKE_PROFIT, msg

        # P1-564: 5. AI 신호 체크 (Priority 5 - entry_mode=ai일 때만)
        if self.entry_mode == "ai" and ai_decision.upper() == "SELL":
            msg = f"ai_signal_sell pnl={pnl_pct*100:.2f}%"
            print(f"[SHORT_ENGINE] {msg}")
            print(f"[SHORT_EXIT] decision=EXIT reason=ai_signal priority=5")
            return True, ExitReason.SIGNAL, msg

        print(f"[SHORT_EXIT] decision=HOLD reason=no_exit_condition pnl={pnl_pct*100:.2f}%")
        return False, ExitReason.NONE, f"hold pnl={pnl_pct*100:.2f}%"

    def _save_position_state(self):
        """Phase 1.2: 포지션 상태 저장 헬퍼 (P1-623: meta 보존)"""
        if not self._position:
            return
        pos = self._position

        # P1-623: 기존 state에서 meta 보존 (덮어쓰기 방지)
        existing = short_position_state.load_position() or {}
        existing_meta = existing.get("meta") or {}
        # pos에 meta가 있으면 우선, 없으면 기존 meta 유지
        pos_meta = getattr(pos, "meta", None)
        meta_to_save = pos_meta if (isinstance(pos_meta, dict) and pos_meta) else existing_meta

        short_position_state.save_position(
            symbol=pos.symbol,
            entry_price=pos.entry_price,
            entry_time=pos.entry_time,
            quantity=pos.quantity,
            highest_price=pos.highest_price,
            trailing_active=pos.trailing_active,
            breakeven_guard_active=pos.breakeven_guard_active,
            mode=self.entry_mode,
            meta=meta_to_save,  # P1-623: meta 보존
        )

    # ========================================
    # Phase 1: 로깅 헬퍼
    # ========================================
    def _log_entry_block(self, symbol: str, reason: str):
        """진입을 **안 한 이유**를 남긴다.

        ## 2026-11-07: ops/ 연결
        독스트링에 "데이터 수집용"이라 적혀 있었으나 `print` 로만 나갔다.
        `print` 는 docker logs 로 가고 **컨테이너 재생성 시 소멸한다**
        (`.env` 변경마다 재생성한다). 수집 목적을 달성하지 못하고 있었다.

        S3 전진 검증 중에는 이것이 **핵심 데이터**다 — "조건에 얼마나 근접했나"가
        `reason` 문자열에 값째로 담긴다 (예: `s3_vol_x0.11<2.0,hi_dist11.5%>3%`).

        기록 실패가 거래를 막지 않는다.
        """
        print(f"[SHORT_ENTRY_BLOCK] symbol={symbol} reason={reason}")
        try:
            from src.records import write_ops
            write_ops(
                exchange="coin",
                kind="ENTRY_BLOCK",
                severity="INFO",
                source="SHORT",
                message=reason,
                detail={"symbol": symbol, "track": "SHORT"},
            )
        except Exception:
            pass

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
        entry_meta: dict = None,  # Phase 3B LIVE: 진입 시 기록용 메타데이터
    ) -> ShortPosition:
        """
        포지션 오픈

        entry_meta 에 담는 정보 (기록 스키마 정본은
        `src/state/position_history.py` 의 build_history_record 다):
          - rsi: 진입 시 RSI 값               → entry_rsi
          - expected_gain_pct: AI 예측 상승률  → target_tp_pct
          - ai_confidence: AI 확신도           → entry_ai_confidence
          - volatility_pct: 변동성             → entry_volatility_pct

        2026-11-07: `rsi_slope` 를 제거했다. short_cycle 이 None 을 하드코딩해
        378건 전부 빈 값이었고 읽는 곳도 0곳이었다. 필요해지면 수집부와
        build_history_record 한 줄씩만 되살리면 된다.
        """
        entry_time = datetime.now()
        self._position = ShortPosition(
            symbol=symbol,
            entry_price=entry_price,
            entry_time=entry_time,
            quantity=quantity,
            highest_price=entry_price,
            trailing_active=False,
            breakeven_guard_active=False,  # Phase 1.2
        )
        # P1-569: 마지막 진입 시간 기록
        self._last_entry_time = entry_time
        # 상태 파일 저장
        short_position_state.save_position(
            symbol=symbol,
            entry_price=entry_price,
            entry_time=entry_time,
            quantity=quantity,
            highest_price=entry_price,
            trailing_active=False,
            breakeven_guard_active=False,  # Phase 1.2
            mode=self.entry_mode,
            meta=entry_meta,  # Phase 3B LIVE: 메타데이터 저장
        )
        print(f"[SHORT][ENTRY] symbol={symbol}")
        print(f"[SHORT][ENTRY] price={entry_price:,.0f}")
        print(f"[SHORT][ENTRY] qty={quantity:.8f}")
        print(f"[SHORT][ENTRY] mode={self.entry_mode}")
        # Phase 3B LIVE: 메타데이터 로그
        if entry_meta:
            meta_str = " ".join([f"{k}={v}" for k, v in entry_meta.items() if v is not None])
            print(f"[SHORT][ENTRY] meta: {meta_str}")
        return self._position

    def close_position(self, reason: ExitReason, trader=None, exit_price: float = 0) -> Optional[ShortPosition]:
        """포지션 청산 (P1-584: clear_position에 사유 전달)"""
        if not self._position:
            return None
        closed = self._position

        print(f"[SHORT_ENGINE] position_closed symbol={closed.symbol} reason={reason.value}")
        self._position = None
        # TUNING-SHORT-T0: 심볼별 쿨다운 기록
        self._symbol_exit_time[closed.symbol] = datetime.now()
        self._symbol_exit_reason[closed.symbol] = reason
        # TUNING-SHORT-T2: Break-even SL 상태 리셋
        self._t2_breakeven_active = False
        self._t2_breakeven_sl_price = 0.0
        # P1-584 R4: 상태 파일 삭제 시 사유 기록
        short_position_state.clear_position(reason=reason.value, exit_price=exit_price)
        return closed

    def try_activate_t2_breakeven(self, current_price: float) -> tuple:
        """TUNING-SHORT-T2: +0.5% 도달 시 SL을 진입가+수수료로 이동. 반환: (활성화됨, sl_price)"""
        if self.breakeven_trigger_pct <= 0 or not self._position or self._t2_breakeven_active:
            return False, 0.0
        pos = self._position
        pnl_pct = (current_price - pos.entry_price) / pos.entry_price  # 매수 포지션: 가격 상승 = 수익
        if pnl_pct >= self.breakeven_trigger_pct:
            self._t2_breakeven_active = True
            self._t2_breakeven_sl_price = pos.entry_price * 1.001  # 진입가 + 수수료(0.1%)
            return True, self._t2_breakeven_sl_price
        return False, 0.0

    def _get_symbol_cooldown(self, reason) -> int:
        """TUNING-SHORT-T0: 청산 이유별 심볼 쿨다운(분) 반환"""
        if reason == ExitReason.STOP_LOSS:
            return self.cooldown_sl_min
        elif reason in (ExitReason.TIMEOUT, ExitReason.EARLY_ABANDON):
            return self.cooldown_timeout_min
        elif reason in (ExitReason.TRAILING_STOP, ExitReason.TAKE_PROFIT, ExitReason.BREAKEVEN):
            return self.cooldown_trail_min
        return self.cooldown_timeout_min

    def is_symbol_in_cooldown(self, symbol: str) -> bool:
        """TUNING-SHORT-T0: AI 배치 제외용 — 쿨다운 중이면 True"""
        if symbol not in self._symbol_exit_time:
            return False
        cooldown = self._get_symbol_cooldown(self._symbol_exit_reason.get(symbol))
        elapsed = (datetime.now() - self._symbol_exit_time[symbol]).total_seconds() / 60
        return elapsed < cooldown

    def update_highest_price(self, current_price: float):
        """트레일링용 고점 업데이트"""
        if self._position and current_price > self._position.highest_price:
            self._position.highest_price = current_price


