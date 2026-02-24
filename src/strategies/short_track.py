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
from src.analysis.volatility_regime import get_regime_manager, VolatilityRegime  # Dynamic Regime
from src.short_symbol_scanner import ShortSymbolScanner  # Phase3C 블랙리스트 참조


class ExitReason(Enum):
    """
    P1-564: 청산 사유 (우선순위 순서 - 숫자가 낮을수록 우선)

    청산 판단 우선순위:
        0. TEST_FORCE_EXIT - 테스트 훅 (최우선)
        1. STOP_LOSS - 손절 (리스크 관리 최우선)
        1.5. BREAKEVEN - 본절 가드 (Phase 1.2)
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
    ExitReason.TIMEOUT: 2,
    ExitReason.TRAILING_STOP: 3,
    ExitReason.TAKE_PROFIT: 4,
    ExitReason.SIGNAL: 5,
    ExitReason.SYMBOL_SWITCH: 6,
    ExitReason.NONE: 99,
}

# P1-578: 프로파일 기본값
PROFILE_DEFAULTS = {
    "conservative": {
        "sl_pct": 0.015,
        "tp_pct": 0.030,
        "trail_on_pct": 0.015,
        "trail_off_pct": 0.008,
        "max_hold_minutes": 120,
        "entry_max_rsi": 30,
        "entry_max_vol_pct": 4,
        "entry_min_ai_conf": 75,
    },
    "standard": {
        "sl_pct": 0.020,
        "tp_pct": 0.050,
        "trail_on_pct": 0.020,
        "trail_off_pct": 0.010,
        "max_hold_minutes": 240,
        "entry_max_rsi": 35,
        "entry_max_vol_pct": 6,
        "entry_min_ai_conf": 65,
    },
    "aggressive": {
        "sl_pct": 0.025,
        "tp_pct": 0.070,
        "trail_on_pct": 0.025,
        "trail_off_pct": 0.012,
        "max_hold_minutes": 360,
        "entry_max_rsi": 40,
        "entry_max_vol_pct": 8,
        "entry_min_ai_conf": 55,
    },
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
        # P1-578: 프로파일 결정
        self._profile, self._profile_defaults = self._resolve_profile()

        # 환경변수 파싱 (프로파일 기본값 적용)
        self.enabled = os.getenv("SHORT_ENGINE_ENABLED", "false").lower() == "true"
        self.entry_mode = os.getenv("SHORT_ENTRY_MODE", "rule").lower()
        self.order_krw = self._parse_float("SHORT_ORDER_KRW", 10000)
        self.switch_policy = os.getenv("SHORT_SWITCH_POLICY", "block_when_position").lower()

        # P1-578 + P1-579: 프로파일 적용 파라미터 (env override 지원)
        self._env_override_list: list = []  # P1-579: override된 env 이름 추적
        self.sl_pct = self._parse_with_profile("SHORT_SL_PCT", "sl_pct")
        self.tp_pct = self._parse_with_profile("SHORT_TP_PCT", "tp_pct")
        self.trail_on_pct = self._parse_with_profile("SHORT_TRAIL_ON_PCT", "trail_on_pct")
        self.trail_off_pct = self._parse_with_profile("SHORT_TRAIL_OFF_PCT", "trail_off_pct")
        self.max_hold_minutes = self._parse_with_profile("SHORT_MAX_HOLD_MINUTES", "max_hold_minutes", is_int=True)

        # Phase 1.2: 본절 가드 + 조기 트레일링
        self.breakeven_guard_pct = self._parse_float("SHORT_BREAKEVEN_GUARD_PCT", 0.015)  # +1.5% 터치 시 본절 가드 ON
        self.trail_early_pct = self._parse_float("SHORT_TRAIL_EARLY_PCT", 0.01)  # +1.0%에서 트레일링 조기 활성화
        self.extended_hold_minutes = self._parse_int("SHORT_EXTENDED_HOLD_MINUTES", 480)  # 모멘텀 시 연장 타임아웃 (8시간)

        # P1-553-R01 / P1-562: 진입 조건 파라미터 (프로파일 적용)
        self.entry_max_rsi = self._parse_with_profile("SHORT_ENTRY_MAX_RSI", "entry_max_rsi")
        self.entry_max_vol_pct = self._parse_with_profile("SHORT_ENTRY_MAX_VOL_PCT", "entry_max_vol_pct")
        self.entry_min_ai_conf = self._parse_with_profile("SHORT_ENTRY_MIN_AI_CONF", "entry_min_ai_conf")

        # P1-578: 프로파일 적용 로그
        self._log_profile_applied()

        # P1-565: 진입 가드 파라미터
        # 급락 쿨다운: 24h 변동률 X% 이하면 cooldown 시간 대기
        self.entry_panic_drop_pct = self._parse_float("SHORT_ENTRY_PANIC_DROP_PCT", -10)  # -10% 이하
        self.entry_panic_cooldown_min = self._parse_int("SHORT_ENTRY_PANIC_COOLDOWN_MIN", 60)  # 60분 대기
        # 유동성 체크: 24h 거래대금 최소값
        self.entry_min_volume_krw = self._parse_float("SHORT_ENTRY_MIN_VOLUME_KRW", 1_000_000_000)  # 10억원
        # 급락 쿨다운 상태 (메모리)
        self._panic_cooldown_until: Optional[datetime] = None

        # P1-569: 연속 진입 제한
        self.entry_cooldown_min = self._parse_int("SHORT_ENTRY_COOLDOWN_MIN", 60)  # 60분
        self._last_entry_time: Optional[datetime] = None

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

        # P1-622: 지정가 익절 주문 관리
        self._limit_tp_uuid: Optional[str] = None  # 지정가 익절 주문 UUID
        self._limit_tp_price: float = 0  # 익절 목표가
        # P1-622: AI 익절 설정값
        self.ai_tp_min_pct = self._parse_float("SHORT_AI_TP_MIN_PCT", 0.01)  # 최소 1%
        self.ai_tp_max_pct = self._parse_float("SHORT_AI_TP_MAX_PCT", 0.15)  # 최대 15%
        self.ai_tp_expire_min = self._parse_int("SHORT_AI_TP_EXPIRE_MIN", 180)  # 만료 180분
        self.ai_tp_fallback = os.getenv("SHORT_AI_TP_FALLBACK", "cancel").lower()

        # ========================================
        # Phase 4: TIMEOUT 정책 관리
        # ========================================
        self.timeout_policy_enabled = os.getenv("SHORT_TIMEOUT_POLICY", "true").lower() == "true"
        # BAD_ENTRY 발생 시 심볼 쿨다운 시간 (N회 대신 시간 기반)
        self.bad_entry_cooldown_hours = self._parse_float("SHORT_BAD_ENTRY_COOLDOWN_HOURS", 2.0)
        # PARTIAL 발생 시 TP 완화 비율 (기존 TP * 이 값) - 차단 X, 힌트용
        self.partial_tp_relax_ratio = self._parse_float("SHORT_PARTIAL_TP_RELAX_RATIO", 0.7)
        # MISS_BY_TIME 발생 시 HOLD 연장 배수 - 차단 X, 힌트용
        self.miss_hold_extend_ratio = self._parse_float("SHORT_MISS_HOLD_EXTEND_RATIO", 1.5)
        # TIMEOUT 분류 기준 (MFE %)
        self.timeout_mfe_bad_entry = self._parse_float("SHORT_TIMEOUT_MFE_BAD_ENTRY", 0.5)  # MFE < 0.5% → BAD_ENTRY
        self.timeout_mfe_partial = self._parse_float("SHORT_TIMEOUT_MFE_PARTIAL", 1.5)  # 0.5% ≤ MFE < 1.5% → PARTIAL
        self.timeout_miss_ratio = self._parse_float("SHORT_TIMEOUT_MISS_RATIO", 0.8)  # MFE ≥ 목표의 80% → MISS_BY_TIME
        # 상태: 최근 TIMEOUT 타입 (로그/분석용)
        self._last_timeout_type: Optional[str] = None  # BAD_ENTRY / PARTIAL / MISS_BY_TIME
        self._last_timeout_symbol: Optional[str] = None

        # ========================================
        # Phase 4: 레짐 스위치 (DEFENSE/ATTACK)
        # ========================================
        self.regime_switch_enabled = os.getenv("SHORT_REGIME_SWITCH", "true").lower() == "true"
        # ATTACK 모드에서만 적용되는 완화 설정
        self.attack_hold_extend_ratio = self._parse_float("SHORT_ATTACK_HOLD_EXTEND", 1.3)  # HOLD 30% 연장
        self.attack_tp_relax_ratio = self._parse_float("SHORT_ATTACK_TP_RELAX", 0.8)  # TP 20% 완화
        # 캐시: 현재 레짐 (매 사이클 업데이트)
        self._current_regime: str = "DEFENSE"
        self._regime_attack_allowed: bool = False

        # 상태 파일에서 포지션 복구
        self._load_position_from_state()

        # P1-576: 테스트 훅 - 강제 OPEN 주입 (state 영속화 포함)
        if self.test_force_open and not self._position:
            self._inject_test_position(persist=True)

        # ========================================
        # Dynamic Regime: 변동성 기반 레짐 매니저
        # ========================================
        self._regime_manager = get_regime_manager()
        self._dynamic_config: Dict = {}  # 현재 적용 중인 동적 설정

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

    def _resolve_profile(self) -> tuple:
        """P1-578: 프로파일 결정"""
        profile_name = os.getenv("SHORT_PROFILE", "").lower()
        if profile_name in PROFILE_DEFAULTS:
            return profile_name, PROFILE_DEFAULTS[profile_name]
        elif profile_name:
            print(f"[SHORT_PROFILE][WARN] unknown={profile_name} fallback=standard")
        return "standard", PROFILE_DEFAULTS["standard"]

    def _parse_with_profile(self, env_key: str, profile_key: str, is_int: bool = False) -> float:
        """P1-578 + P1-579: 프로파일 기본값 + env override 파싱"""
        profile_default = self._profile_defaults.get(profile_key, 0)
        env_value = os.getenv(env_key)
        if env_value is not None:
            try:
                parsed = int(env_value) if is_int else float(env_value)
                if parsed != profile_default:
                    self._env_override_list.append(env_key)  # P1-579: override된 env 추적
                return parsed
            except ValueError:
                print(f"[SHORT_ENGINE][WARN] {env_key} 파싱 실패, 프로파일 기본값 {profile_default} 사용")
        return int(profile_default) if is_int else profile_default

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

    def _log_profile_applied(self):
        """P1-578 + P1-579: 프로파일 적용 로그 출력"""
        overrides_str = ",".join(self._env_override_list) if self._env_override_list else "none"
        print(f"[SHORT_PROFILE] selected={self._profile} overrides={overrides_str}")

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
                # P1-622: 지정가 익절 주문 정보 복구
                self._limit_tp_uuid = data.get("limit_tp_uuid")
                self._limit_tp_price = data.get("limit_tp_price", 0)
                if self._limit_tp_uuid:
                    print(f"[SHORT_ENGINE] limit_tp_restored uuid={self._limit_tp_uuid} price={self._limit_tp_price:,.0f}")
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

    def reconcile_position(self, holdings: dict, dry_run: bool = True, notifier=None, holdings_detail: dict = None, recent_sell_price: float = 0.0) -> str:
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

        Returns:
            str: "KEEP" | "CLEARED" | "FIXED" | "ADOPTED" | "SKIPPED"
        """
        # P1-576: 테스트용 reconcile 스킵
        if self.test_skip_reconcile:
            print("[SHORT_RECONCILE] decision=SKIPPED reason=SHORT_TEST_SKIP_RECONCILE")
            return "SKIPPED"

        state_symbol = self._position.symbol if self._position else None
        state_qty = self._position.quantity if self._position else 0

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

    def get_dynamic_config(self) -> Dict:
        """
        Dynamic Regime: 현재 적용 중인 동적 설정값 반환

        Returns:
            dict: 현재 레짐 설정값
        """
        return self._dynamic_config.copy() if self._dynamic_config else {}

    def update_regime(self, ohlcv_df) -> str:
        """
        Dynamic Regime: 레짐 업데이트 (매 사이클 호출용)

        Args:
            ohlcv_df: OHLCV DataFrame

        Returns:
            str: 현재 레짐 이름
        """
        self._dynamic_config = self._regime_manager.get_current_config(ohlcv_df)
        return self._dynamic_config.get("regime", "STANDARD")

    def print_status_oneline(self):
        """P1-559 + P1-579 + Phase 1.2 + Dynamic Regime: 사이클 시작 시 1줄 상태 출력"""
        test_flags = self._collect_test_flags()
        test_flags_str = ",".join(test_flags) if test_flags else "none"

        # Dynamic Regime 정보
        regime_info = self._regime_manager.get_info()
        current_regime = regime_info.get("current_regime", "STANDARD")
        last_volatility = regime_info.get("last_volatility", 0) * 100

        # 기본 1줄 요약
        print(
            f"[SHORT_CONFIG] enabled={self.enabled} entry_mode={self.entry_mode} "
            f"profile={self._profile} sl={self.sl_pct*100:.1f}% tp={self.tp_pct*100:.1f}% "
            f"trail_on={self.trail_on_pct*100:.1f}% trail_off={self.trail_off_pct*100:.1f}% "
            f"max_hold={self.max_hold_minutes}m min_rsi={self.entry_max_rsi} "
            f"max_vol={self.entry_max_vol_pct}% min_ai_conf={self.entry_min_ai_conf} "
            f"test_flags={test_flags_str}"
        )

        # Dynamic Regime 상태 출력
        print(
            f"[SHORT_CONFIG][REGIME] mode={current_regime} volatility={last_volatility:.2f}% "
            f"(SCALPING<{regime_info['thresholds']['scalping']*100:.1f}% "
            f"DEFENSE>{regime_info['thresholds']['defense']*100:.1f}%)"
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
        ohlcv_df=None,  # Dynamic Regime: OHLCV DataFrame
    ) -> Tuple[bool, float, str]:
        """
        진입 판단 (P1-553-R01 + P1-565 + Dynamic Regime)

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
            ohlcv_df: OHLCV DataFrame for Dynamic Regime calculation

        Returns:
            tuple: (should_buy, buy_amount_krw, reason)
        """
        # 엔진 비활성화 시 진입 불가
        if not self.enabled:
            return False, 0, "engine_disabled"

        # ========================================
        # Dynamic Regime: 변동성 기반 설정값 업데이트
        # ========================================
        self._dynamic_config = self._regime_manager.get_current_config(ohlcv_df)
        current_regime = self._dynamic_config.get("regime", "STANDARD")
        regime_volatility = self._dynamic_config.get("volatility", 0) * 100

        # 동적 설정값 추출
        dynamic_rsi_threshold = self._dynamic_config.get("rsi_buy_threshold", self.entry_max_rsi)
        dynamic_min_confidence = self._dynamic_config.get("min_confidence", self.entry_min_ai_conf)
        dynamic_min_volatility = self._dynamic_config.get("min_volatility_pct", 2.0)
        dynamic_phase3c_enabled = self._dynamic_config.get("phase3c_enabled", True)
        dynamic_filter_skip = self._dynamic_config.get("filter_skip", False)

        # 진입 시도 로그: 현재 적용 설정값 출력
        print(
            f"[Short] Checking Entry... (Mode: {current_regime}, RSI_Limit: {dynamic_rsi_threshold}, "
            f"MinConf: {dynamic_min_confidence}%, FilterSkip: {dynamic_filter_skip})"
        )

        # ========================================
        # Phase 1: 추세 필터 (하락장 브레이크)
        # ========================================
        try:
            from src.filters import trend_filter_4h, TrendFilterState
            trend_state = trend_filter_4h.evaluate()

            if trend_state != TrendFilterState.ALLOW:
                self._log_entry_block(symbol, f"trend_{trend_state.value}")
                return False, 0, f"trend_block: BTC 하락추세 (state={trend_state.value})"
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
                capital=self.order_krw * 5  # 추정 자본금 (order_krw * 5회분)
            )
            if not guardrail_pass:
                print(f"[SHORT_ENTRY] decision=SKIP reason=guardrail_{guardrail_reason}")
                return False, 0, f"guardrail_reject: {guardrail_reason}"
        except Exception as e:
            print(f"[SHORT_ENTRY][WARN] guardrail check failed: {e}")
            # 가드레일 체크 실패 시 안전하게 진입 허용 (전략 로직 우선)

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

        print(f"[SHORT_ENTRY][GUARD] all guards passed")

        # ========================================
        # Phase 4: TIMEOUT 쿨다운 체크 (BAD_ENTRY 발생 심볼)
        # ========================================
        if self.timeout_policy_enabled:
            from src.state import timeout_block_state
            in_cooldown, remaining = timeout_block_state.is_symbol_in_cooldown(symbol)
            if in_cooldown:
                print(f"[SHORT_ENTRY][P4] COOLDOWN: {symbol} remaining={remaining}")
                print(f"[SHORT_ENTRY] decision=SKIP reason=timeout_cooldown")
                return False, 0, f"timeout_cooldown: {symbol} remaining={remaining}"

        # ========================================
        # Phase 3C: BAD_ENTRY 차단 필터
        # Walk-forward 분석으로 검증된 패턴 기반
        # Dynamic Regime: SCALPING 모드(filter_skip=True)에서는 전체 필터 우회
        # ========================================
        phase3c_env_enabled = os.getenv("SHORT_PHASE3C_FILTER", "true").lower() == "true"
        phase3c_enabled = phase3c_env_enabled and dynamic_phase3c_enabled and not dynamic_filter_skip

        # SCALPING 모드에서 필터 전체 스킵 알림
        if dynamic_filter_skip:
            print(f"[Short][P3C] BYPASSED - FilterSkip=True (Mode: {current_regime}, Low Volatility Market)")
        elif phase3c_env_enabled and not dynamic_phase3c_enabled:
            print(f"[Short][P3C] BYPASSED - Phase3C disabled for {current_regime} mode")

        if phase3c_enabled:
            # 심볼 정규화: KRW-TRX → TRX
            base_symbol = (symbol or "").split("-")[-1].upper()

            # 변동성 정규화: fraction(0.0123) → percent(1.23)
            vol_pct = volatility_pct
            if vol_pct is not None and vol_pct <= 1.0 and vol_pct > 0:
                vol_pct = vol_pct * 100.0
            elif vol_pct is None:
                vol_pct = 0.0

            # (1) 고위험 심볼 차단 (BAD_ENTRY > 50% 일관)
            # 스캐너와 동기화된 블랙리스트 사용 (KRW- 접두사 제거하여 비교)
            bad_entry_symbols = {s.replace("KRW-", "") for s in ShortSymbolScanner.PHASE3C_BAD_ENTRY_SYMBOLS}
            if base_symbol in bad_entry_symbols:
                print(f"[Short][P3C] BAD_ENTRY_SYMBOL: {base_symbol} in {bad_entry_symbols}")
                print(f"[Short] decision=SKIP reason=phase3c_bad_symbol")
                return False, 0, f"phase3c_reject: bad_entry_symbol={base_symbol}"

            # (2) 저변동성 차단 (BAD_ENTRY 52-66%)
            # Dynamic Regime: 모드별 최소 변동성 적용
            min_volatility = dynamic_min_volatility
            if vol_pct > 0 and vol_pct < min_volatility:
                print(f"[Short][P3C] LOW_VOLATILITY: {vol_pct:.2f}% < {min_volatility}%")
                print(f"[Short] decision=SKIP reason=phase3c_low_volatility")
                return False, 0, f"phase3c_reject: low_volatility={vol_pct:.2f}% < {min_volatility}%"

            # (3) RSI 25-35 + 중저변동성 콤보 차단
            rsi_danger_low = float(os.getenv("SHORT_PHASE3C_RSI_DANGER_LOW", "25"))
            rsi_danger_high = float(os.getenv("SHORT_PHASE3C_RSI_DANGER_HIGH", "35"))
            vol_danger_max = float(os.getenv("SHORT_PHASE3C_VOL_DANGER_MAX", "4.0"))
            if rsi_danger_low <= rsi <= rsi_danger_high and vol_pct > 0 and vol_pct < vol_danger_max:
                print(f"[Short][P3C] RSI_VOL_COMBO: RSI={rsi:.1f} in [{rsi_danger_low}-{rsi_danger_high}] + vol={vol_pct:.2f}% < {vol_danger_max}%")
                print(f"[Short] decision=SKIP reason=phase3c_rsi_vol_combo")
                return False, 0, f"phase3c_reject: rsi_vol_combo rsi={rsi:.1f} vol={vol_pct:.2f}%"

            print(f"[Short][P3C] passed: symbol={base_symbol} rsi={rsi:.1f} vol={vol_pct:.2f}%")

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
            reason = f"rule_entry: trend={trend} ma={ma_alignment} rsi={rsi:.1f} vol={volatility_pct:.1f}%"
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

        # ========================================
        # Phase 1.2 + Phase 4: 타임아웃 체크 (모멘텀 + 레짐 기반 연장)
        # ========================================
        if self.max_hold_minutes > 0:
            hold_minutes = (datetime.now() - pos.entry_time).total_seconds() / 60

            # 모멘텀 판단: 고점 갱신 중이거나 트레일링 활성화
            has_momentum = pos.trailing_active or (current_price > pos.highest_price)

            # 기본 타임아웃 결정
            effective_timeout = self.extended_hold_minutes if has_momentum else self.max_hold_minutes

            # Phase 4: ATTACK 모드에서 추가 HOLD 연장
            if self.regime_switch_enabled and self._regime_attack_allowed:
                effective_timeout = effective_timeout * self.attack_hold_extend_ratio
                regime_str = "ATTACK"
            else:
                regime_str = "DEFENSE"

            if hold_minutes >= effective_timeout:
                msg = f"timeout triggered hold={hold_minutes:.0f}m >= max={effective_timeout:.0f}m (momentum={has_momentum} regime={regime_str})"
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
            limit_tp_uuid=self._limit_tp_uuid,
            limit_tp_price=self._limit_tp_price,
            meta=meta_to_save,  # P1-623: meta 보존
        )

    # ========================================
    # Phase 1: 로깅 헬퍼
    # ========================================
    def _log_entry_block(self, symbol: str, reason: str):
        """
        Phase 1: Entry Block 로그 (데이터 수집용)

        Phase 2에서 "왜 거래 안 했는지" 분석에 활용
        """
        print(f"[SHORT_ENTRY_BLOCK] symbol={symbol} reason={reason}")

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

        Phase 3B LIVE: entry_meta에 기록할 정보 예시:
          - rsi: 진입 시 RSI 값
          - rsi_slope: RSI 기울기 (curr - prev)
          - expected_gain_pct: AI 예측 상승률
          - target_tp_price: 목표가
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

    def close_position(self, reason: ExitReason, trader=None) -> Optional[ShortPosition]:
        """포지션 청산 (P1-584: clear_position에 사유 전달, P1-622: 지정가 취소)"""
        if not self._position:
            return None
        closed = self._position

        # P1-622: 지정가 익절 주문이 있으면 취소
        if self._limit_tp_uuid and trader:
            self.cancel_limit_order(trader)

        print(f"[SHORT_ENGINE] position_closed symbol={closed.symbol} reason={reason.value}")
        self._position = None
        # P1-622: 지정가 상태 초기화
        self._limit_tp_uuid = None
        self._limit_tp_price = 0
        # P1-584 R4: 상태 파일 삭제 시 사유 기록
        short_position_state.clear_position(reason=f"closed_{reason.value}")
        return closed

    def update_highest_price(self, current_price: float):
        """트레일링용 고점 업데이트"""
        if self._position and current_price > self._position.highest_price:
            self._position.highest_price = current_price

    # ========================================
    # P1-622: 지정가 익절 주문 관리
    # ========================================
    def register_limit_take_profit(
        self,
        trader,
        symbol: str,
        quantity: float,
        target_price: float,
    ) -> Optional[str]:
        """
        P1-622: 지정가 익절 주문 등록

        Args:
            trader: Trader 인스턴스
            symbol: 종목 심볼
            quantity: 매도 수량
            target_price: 익절 목표가

        Returns:
            Optional[str]: 주문 UUID (성공 시) 또는 None (실패 시)
        """
        if not self._position:
            print("[SHORT_LIMIT_TP][WARN] no position to register limit order")
            return None

        try:
            # 지정가 매도 주문 실행
            result = trader.execute_limit_sell(symbol, target_price, quantity)

            if result.success and result.uuid:
                self._limit_tp_uuid = result.uuid
                self._limit_tp_price = target_price

                # 상태 파일에 UUID 즉시 저장 (유실 방지 - 다른 작업보다 우선)
                try:
                    short_position_state.save_position(
                        symbol=self._position.symbol,
                        entry_price=self._position.entry_price,
                        entry_time=self._position.entry_time,
                        quantity=self._position.quantity,
                        highest_price=self._position.highest_price,
                        trailing_active=self._position.trailing_active,
                        mode=self.entry_mode,
                        limit_tp_uuid=result.uuid,
                        limit_tp_price=target_price,
                    )
                except Exception as save_err:
                    print(f"[SHORT_LIMIT_TP][WARN] state save failed (UUID in memory only): {save_err}")

                # PendingOrderManager에 등록 (실패해도 UUID는 이미 저장됨)
                try:
                    from src.orders.pending_orders import get_pending_order_manager
                    pending_manager = get_pending_order_manager()
                    pending_manager.add_order(
                        uuid=result.uuid,
                        symbol=symbol,
                        side="SELL",
                        price=target_price,
                        quantity=quantity,
                        expire_minutes=self.ai_tp_expire_min,
                        fallback=self.ai_tp_fallback,
                        track="SHORT",
                        metadata={"type": "limit_take_profit", "entry_price": self._position.entry_price},
                    )
                except Exception as pm_err:
                    print(f"[SHORT_LIMIT_TP][WARN] PendingManager register failed: {pm_err}")

                print(f"[SHORT_LIMIT_TP] REGISTERED uuid={result.uuid} target={target_price:,.0f}")
                return result.uuid
            else:
                print(f"[SHORT_LIMIT_TP][WARN] order failed: {result.message}")
                return None

        except Exception as e:
            print(f"[SHORT_LIMIT_TP][ERROR] {e}")
            return None

    def check_limit_order_fill(self, trader) -> Tuple[bool, float]:
        """
        P1-622: 지정가 체결 확인

        Returns:
            Tuple[bool, float]: (체결 여부, 체결가)
        """
        if not self._limit_tp_uuid:
            return False, 0

        try:
            status = trader.get_order_status(self._limit_tp_uuid)

            if not status.success:
                print(f"[SHORT_LIMIT_TP][WARN] status check failed: {status.message}")
                return False, 0

            # 체결 완료 확인
            if status.state == "done":
                avg_price = status.avg_price if status.avg_price > 0 else self._limit_tp_price
                print(f"[SHORT_LIMIT_TP] FILLED uuid={self._limit_tp_uuid} price={avg_price:,.0f}")

                # PendingOrderManager 업데이트
                from src.orders.pending_orders import get_pending_order_manager
                pending_manager = get_pending_order_manager()
                pending_manager.mark_as_done(self._limit_tp_uuid, status.executed_volume)

                return True, avg_price

            # 부분 체결 로그
            if status.executed_volume > 0:
                print(f"[SHORT_LIMIT_TP] PARTIAL uuid={self._limit_tp_uuid} executed={status.executed_volume:.8f} remaining={status.remaining_volume:.8f}")

            return False, 0

        except Exception as e:
            print(f"[SHORT_LIMIT_TP][ERROR] check_fill: {e}")
            return False, 0

    def cancel_limit_order(self, trader) -> bool:
        """
        P1-622: 지정가 주문 취소

        Returns:
            bool: 취소 성공 여부
        """
        if not self._limit_tp_uuid:
            return True  # 취소할 주문 없음

        try:
            success, msg = trader.cancel_order(self._limit_tp_uuid)

            if success:
                print(f"[SHORT_LIMIT_TP] CANCELLED uuid={self._limit_tp_uuid}")

                # PendingOrderManager 업데이트
                from src.orders.pending_orders import get_pending_order_manager
                pending_manager = get_pending_order_manager()
                pending_manager.mark_as_cancelled(self._limit_tp_uuid)

                self._limit_tp_uuid = None
                self._limit_tp_price = 0
                return True
            else:
                print(f"[SHORT_LIMIT_TP][WARN] cancel failed: {msg}")
                return False

        except Exception as e:
            print(f"[SHORT_LIMIT_TP][ERROR] cancel: {e}")
            return False

    def get_limit_tp_info(self) -> dict:
        """P1-622: 지정가 익절 주문 정보 반환"""
        return {
            "uuid": self._limit_tp_uuid,
            "price": self._limit_tp_price,
            "has_order": self._limit_tp_uuid is not None,
        }

    def calculate_target_price(self, entry_price: float, expected_gain_pct: Optional[float]) -> float:
        """
        P1-622: 익절 목표가 계산

        Args:
            entry_price: 진입가
            expected_gain_pct: AI 예측 상승률 (None이면 tp_pct 사용)

        Returns:
            float: 익절 목표가
        """
        if expected_gain_pct is not None:
            # AI 예측값 클램프
            clamped_pct = max(self.ai_tp_min_pct, min(self.ai_tp_max_pct, expected_gain_pct))
            target = entry_price * (1 + clamped_pct)
            print(f"[SHORT_LIMIT_TP] target_price using AI: entry={entry_price:,.0f} gain={clamped_pct:.2%} target={target:,.0f}")
        else:
            # 폴백: 기존 tp_pct 사용
            target = entry_price * (1 + self.tp_pct)
            print(f"[SHORT_LIMIT_TP] target_price using tp_pct: entry={entry_price:,.0f} gain={self.tp_pct:.2%} target={target:,.0f}")
        return target

    # ========================================
    # Phase 4: TIMEOUT 분류 및 정책 적용
    # ========================================
    def _classify_timeout(self, mfe_pct: float, target_tp_pct: Optional[float] = None) -> str:
        """
        Phase 4: TIMEOUT 분류

        Args:
            mfe_pct: 최고가 대비 진입가 상승률 (0.01 = 1%)
            target_tp_pct: 목표 익절률 (MISS_BY_TIME 판단용)

        Returns:
            str: "BAD_ENTRY" | "PARTIAL" | "MISS_BY_TIME"

        분류 기준:
            - BAD_ENTRY: MFE < 0.5% (진입 자체가 틀림)
            - MISS_BY_TIME: 목표의 80% 이상 도달 (시간만 부족, 거의 성공)
            - PARTIAL: 그 외 (방향은 맞았으나 목표에 많이 못 미침)
        """
        # MFE를 퍼센트로 변환 (0.01 → 1.0%)
        mfe_pct_value = mfe_pct * 100 if mfe_pct < 1 else mfe_pct

        # BAD_ENTRY: MFE < 0.5% (진입 자체가 틀림)
        if mfe_pct_value < self.timeout_mfe_bad_entry:
            return "BAD_ENTRY"

        # 목표가 있는 경우: 목표 대비 비율로 판단
        if target_tp_pct is not None and target_tp_pct > 0:
            target_pct_value = target_tp_pct * 100 if target_tp_pct < 1 else target_tp_pct
            # MISS_BY_TIME: 목표의 80% 이상 도달 (시간만 부족)
            if mfe_pct_value >= target_pct_value * self.timeout_miss_ratio:
                return "MISS_BY_TIME"
            else:
                # 목표의 80% 미만 → PARTIAL (방향 맞았으나 목표까지 멀었음)
                return "PARTIAL"

        # 목표가 없는 경우: 절대 MFE 기준으로 분류
        if mfe_pct_value < self.timeout_mfe_partial:
            return "PARTIAL"

        # MFE >= 1.5%면 MISS_BY_TIME (목표 없이 절대 기준)
        return "MISS_BY_TIME"

    def record_timeout_exit(self, symbol: str, mfe_pct: float, target_tp_pct: Optional[float] = None):
        """
        Phase 4: TIMEOUT 발생 시 분류 및 정책 적용

        - BAD_ENTRY: 심볼 쿨다운 설정 (시간 기반)
        - PARTIAL: 통계만 기록, 차단 X
        - MISS_BY_TIME: 통계만 기록, 차단 X

        Args:
            symbol: 심볼
            mfe_pct: 최고가 대비 진입가 상승률
            target_tp_pct: 목표 익절률
        """
        if not self.timeout_policy_enabled:
            return

        # 분류
        timeout_class = self._classify_timeout(mfe_pct, target_tp_pct)
        self._last_timeout_type = timeout_class
        self._last_timeout_symbol = symbol

        mfe_display = mfe_pct * 100 if mfe_pct < 1 else mfe_pct
        print(f"[SHORT_TIMEOUT][P4] symbol={symbol} class={timeout_class} mfe={mfe_display:.2f}%")

        from src.state import timeout_block_state

        if timeout_class == "BAD_ENTRY":
            # BAD_ENTRY: 심볼 쿨다운 설정
            timeout_block_state.set_symbol_cooldown(symbol, hours=self.bad_entry_cooldown_hours)
            print(f"[SHORT_TIMEOUT][P4] ACTION: cooldown {self.bad_entry_cooldown_hours}h for {symbol}")

        elif timeout_class == "PARTIAL":
            # PARTIAL: 차단 X, 통계만 기록
            timeout_block_state.record_partial(symbol)
            print(f"[SHORT_TIMEOUT][P4] ACTION: record_partial (no block)")

        elif timeout_class == "MISS_BY_TIME":
            # MISS_BY_TIME: 차단 X, 통계만 기록
            timeout_block_state.record_miss_by_time(symbol)
            print(f"[SHORT_TIMEOUT][P4] ACTION: record_miss (no block)")

    def get_timeout_policy_info(self) -> dict:
        """Phase 4: TIMEOUT 정책 상태 정보"""
        from src.state import timeout_block_state

        return {
            "enabled": self.timeout_policy_enabled,
            "bad_entry_cooldown_hours": self.bad_entry_cooldown_hours,
            "mfe_thresholds": {
                "bad_entry": self.timeout_mfe_bad_entry,
                "partial": self.timeout_mfe_partial,
                "miss_ratio": self.timeout_miss_ratio,
            },
            "last_timeout": {
                "type": self._last_timeout_type,
                "symbol": self._last_timeout_symbol,
            },
            "active_cooldowns": timeout_block_state.get_all_cooldowns(),
        }

    # ========================================
    # Phase 4: 레짐 스위치 (DEFENSE/ATTACK)
    # ========================================
    def update_regime(self, trades: list = None):
        """
        Phase 4: 레짐 상태 업데이트

        최근 거래 히스토리를 기반으로 DEFENSE/ATTACK 모드 결정.
        ATTACK 모드에서만 HOLD 연장, TP 완화 등이 적용됨.

        Args:
            trades: 최근 거래 리스트 (없으면 히스토리에서 로드)
        """
        if not self.regime_switch_enabled:
            self._current_regime = "DEFENSE"
            self._regime_attack_allowed = False
            return

        try:
            from src.analysis.market_regime import check_market_regime, load_trades_from_history
            from src.state import market_regime_state

            # 거래 히스토리 로드
            if trades is None:
                history_file = "archive/db/position_history.json"
                trades = load_trades_from_history(history_file, track="SHORT", limit=50)

            # 레짐 판단
            regime = check_market_regime(trades)

            # 상태 저장
            market_regime_state.update_regime(
                allowed=regime.allowed,
                reason=regime.reason,
                metrics={
                    "limit_tp_ratio": regime.limit_tp_ratio,
                    "timeout_avg_mfe": regime.timeout_avg_mfe,
                    "sl_ratio": regime.sl_ratio,
                    "be_ratio": regime.be_ratio,
                },
            )

            # 엔진 캐시 업데이트
            self._current_regime = "ATTACK" if regime.allowed else "DEFENSE"
            self._regime_attack_allowed = regime.allowed

            print(regime.summary())

        except Exception as e:
            print(f"[SHORT_REGIME][ERROR] update failed: {e}")
            self._current_regime = "DEFENSE"
            self._regime_attack_allowed = False

    def get_current_regime(self) -> str:
        """현재 레짐 반환 (DEFENSE/ATTACK)"""
        return self._current_regime

    def is_attack_mode(self) -> bool:
        """ATTACK 모드 여부"""
        return self._regime_attack_allowed

    def get_regime_info(self) -> dict:
        """Phase 4: 레짐 상태 정보"""
        from src.state import market_regime_state

        regime, allowed, metrics = market_regime_state.get_current_regime()

        return {
            "enabled": self.regime_switch_enabled,
            "current_regime": self._current_regime,
            "attack_allowed": self._regime_attack_allowed,
            "attack_settings": {
                "hold_extend_ratio": self.attack_hold_extend_ratio,
                "tp_relax_ratio": self.attack_tp_relax_ratio,
            },
            "metrics": metrics,
        }
