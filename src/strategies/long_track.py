# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/long_track.py

"""
LONG Track 전략 (P1-526 + P1-596 + POST-7)

역할:
- LONG 트랙의 매수 트리거 평가
- 예산 계산 (LONG 30%)
- 규칙 기반 매수 (LLM 미사용)
- 청산 조건: SL/분할TP/MaxHold (POST-7)
- LONG_LIVE_ALLOW 가드 (P1-596)

매수 조건 (POST-7):
1. RSI(1D) <= LONG_BUY_RSI_THRESHOLD (기본 45)
2. 현재가 BB 하단 ±2% 이내
3. 현재가 > 추세 MA (기간 = LONG_MA_PERIOD, 기본 50)
4. 마지막 매수 후 LONG_BUY_COOLDOWN_HOURS 경과
5. LONG 예산 잔여 > LONG_ORDER_KRW
6. LONG_TRACK_ENABLED=true
7. LIVE에서는 LONG_LIVE_ALLOW=YES 필요

청산 조건 (POST-7):
- SL: LONG_SL_PCT (기본 0.15 = -15%)
- TP1: +10% → 30% 분할 매도
- TP2: +20% → 30% 분할 매도
- TP3: RSI≥70 trailing → 고점-5% 잔여 전량
- MaxHold: LONG_MAX_HOLD_MINUTES
"""

import os
from typing import Optional, Dict, Any, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime, timedelta

from src.state.long_state import get_long_state_manager
from src.state import long_position_state
from src.analysis.technical_indicators import get_long_entry_indicators  # POST-7


class LongAction(Enum):
    """LONG 트랙 진입 액션"""
    BUY = "BUY"
    HOLD = "HOLD"
    SKIP = "SKIP"


class LongExitAction(Enum):
    """LONG 트랙 청산 액션 (P1-596)"""
    SELL = "SELL"
    HOLD = "HOLD"
    SKIP = "SKIP"


class LongExitReason(Enum):
    """LONG 청산 사유 (P1-596, P1-606, POST-7)"""
    TP = "take_profit"
    TP1 = "take_profit_1"   # POST-7: 분할 익절 1단계
    TP2 = "take_profit_2"   # POST-7: 분할 익절 2단계
    TP3 = "take_profit_3"   # POST-7: 분할 익절 3단계 (trailing)
    SL = "stop_loss"
    TRAIL = "trailing_stop"
    MAX_HOLD = "max_hold_timeout"
    FORCE_EXIT = "force_exit_test"
    SIGNAL = "ai_signal"  # P1-606: AI SELL 시그널
    BREAKEVEN = "breakeven_stop"  # POST-7: TP2 후 평단 이하 하락 청산


@dataclass
class LongDecision:
    """LONG 트랙 진입 판단 결과"""
    action: LongAction
    reason: str
    symbol: str = ""
    amount_krw: float = 0
    rsi_1d: float = 0
    budget_available: float = 0


@dataclass
class LongExitDecision:
    """LONG 트랙 청산 판단 결과 (P1-596, POST-7)"""
    action: LongExitAction
    reason: LongExitReason = None
    reason_str: str = ""
    symbol: str = ""
    quantity: float = 0
    entry_price: float = 0
    current_price: float = 0
    profit_pct: float = 0
    hold_minutes: int = 0
    partial_sell_pct: float = 0  # POST-7: 부분 매도 비율 (0=전량, 0.3=30%)


class LongTrackStrategy:
    """LONG 트랙 전략"""

    def __init__(self, dry_run: bool = None):
        """
        환경변수에서 설정 로드

        Args:
            dry_run: CLI에서 전달된 dry_run 플래그 (None이면 환경변수 사용)
        """
        self.enabled = self._parse_bool(os.getenv("LONG_TRACK_ENABLED", "false"))
        self.symbols = self._parse_symbols(os.getenv("LONG_SYMBOLS", "KRW-BTC"))
        self.order_krw = self._parse_float(os.getenv("LONG_ORDER_KRW", "10000"), 10000)
        self.rsi_threshold = self._parse_float(os.getenv("LONG_BUY_RSI_THRESHOLD", "45"), 45)
        self.cooldown_hours = self._parse_float(os.getenv("LONG_BUY_COOLDOWN_HOURS", "24"), 24)
        self.ma_period = int(self._parse_float(os.getenv("LONG_MA_PERIOD", "50"), 50))

        # 진입 모드 (2026-11-06) — confluence(기존) | momentum(S3 전진 검증)
        #   momentum은 봉인 검증을 거친 S3다. **코인에서만 조건이 맞다** —
        #   꼬리 조건(신호후 20일 상위10% ≥ +40%) 측정에서
        #   코인 +60.8% 충족 / 한국주식 +20.3% · 미국주식 +14.1% 미달.
        #   기본값은 기존 동작이므로 env를 안 건드리면 아무것도 바뀌지 않는다.
        self.entry_mode = os.getenv("LONG_ENTRY_MODE", "confluence").strip().lower()
        self.mom_vol_mult = self._parse_float(os.getenv("LONG_MOM_VOL_MULT", "2.0"), 2.0)
        self.mom_hi_near = self._parse_float(os.getenv("LONG_MOM_HI_NEAR", "0.03"), 0.03)
        self.mom_ma_period = int(self._parse_float(os.getenv("LONG_MOM_MA_PERIOD", "50"), 50))

        # P1-596 + P1-598-R01: LIVE 가드
        self.live_allow = os.getenv("LONG_LIVE_ALLOW", "").upper() == "YES"
        # P1-598-R01: CLI 플래그 우선, 없으면 환경변수 fallback
        if dry_run is not None:
            self.dry_run = dry_run
            self._dry_run_source = "cli"
        else:
            self.dry_run = self._parse_bool(os.getenv("DRY_RUN", "true"))
            self._dry_run_source = "env"

        # P1-596 + POST-7: 청산 조건
        # TP: 레거시 단일 익절 (하위호환용, 새 TP1/TP2에 우선순위 밀림)
        self.tp_pct = self._parse_float(os.getenv("LONG_TP_PCT", "0.20"), 0.20)
        # SL: 손절 (POST-7: 기본 15%)
        sl_env = os.getenv("LONG_SL_PCT", "0.15")
        self.sl_pct = self._parse_float(sl_env, 0.15) if sl_env else 0.15
        # Trail: 레거시 트레일링 (POST-7에서 TP3에 통합)
        trail_on_env = os.getenv("LONG_TRAIL_ON_PCT", "")
        self.trail_on_pct = self._parse_float(trail_on_env, None) if trail_on_env else None
        trail_off_env = os.getenv("LONG_TRAIL_OFF_PCT", "")
        self.trail_off_pct = self._parse_float(trail_off_env, None) if trail_off_env else None
        # MaxHold: 최대 보유 시간 (분)
        max_hold_env = os.getenv("LONG_MAX_HOLD_MINUTES", "")
        self.max_hold_minutes = int(self._parse_float(max_hold_env, 0)) if max_hold_env else None

        # POST-7: 분할 익절 설정
        self.tp1_pct = self._parse_float(os.getenv("LONG_TP1_PCT", "0.10"), 0.10)
        self.tp2_pct = self._parse_float(os.getenv("LONG_TP2_PCT", "0.20"), 0.20)
        self.tp1_sell_ratio = self._parse_float(os.getenv("LONG_TP1_SELL_RATIO", "0.3"), 0.3)
        self.tp2_sell_ratio = self._parse_float(os.getenv("LONG_TP2_SELL_RATIO", "0.3"), 0.3)
        self.tp3_trail_off_pct = self._parse_float(os.getenv("LONG_TP3_TRAIL_OFF_PCT", "0.05"), 0.05)
        # 2026-10-03: TP3 트레일링 활성화를 **수익률 기반**으로 추가.
        # 기존에는 RSI>=70일 때만 활성화돼, RSI가 70에 닿지 않으면 보호가 없었다.
        # 실제 사고: ETH가 고점 +12.72% → +8.98%로 흘러내렸는데 TP3 미활성.
        # (TP1 +10%는 발동해 30% 확정, 나머지 70%가 무방비)
        # RSI 조건은 OR로 유지해 기존 동작을 깨지 않는다.
        self.tp3_arm_pct = self._parse_float(os.getenv("LONG_TP3_ARM_PCT", "0.10"), 0.10)
        self.tp3_max_wait_days = int(self._parse_float(os.getenv("LONG_TP3_MAX_WAIT_DAYS", "7"), 7))

        # P1-535 호환: LONG_TAKE_PROFIT_RATE → LONG_TP_PCT 로 통합
        legacy_tp = os.getenv("LONG_TAKE_PROFIT_RATE", "")
        if legacy_tp and not os.getenv("LONG_TP_PCT"):
            self.tp_pct = self._parse_float(legacy_tp, 0.20)
        self.take_profit_rate = self.tp_pct  # 호환성 유지

        # P1-606: AI 확신도 기준
        self.entry_min_ai_conf = self._parse_float(os.getenv("LONG_ENTRY_MIN_AI_CONF", "65"), 65)
        self.exit_min_ai_conf = self._parse_float(os.getenv("LONG_EXIT_MIN_AI_CONF", "60"), 60)

        # P1-596: 테스트 플래그 (DRY_RUN에서만 허용)
        self.test_force_enter = self._parse_bool(os.getenv("LONG_TEST_FORCE_ENTER", "false"))
        self.test_force_exit = self._parse_bool(os.getenv("LONG_TEST_FORCE_EXIT", "false"))

        # 테스트 플래그는 DRY_RUN에서만 허용
        if not self.dry_run:
            if self.test_force_enter or self.test_force_exit:
                print("[LONG_CONFIG][WARN] test flags ignored in LIVE mode")
                self.test_force_enter = False
                self.test_force_exit = False

        # B안: Crash Guard (추세 필터 대체 - 급락 시에만 진입 차단)
        self.crash_guard_enabled = self._parse_bool(os.getenv("LONG_CRASH_GUARD_ENABLED", "true"))
        self.crash_guard_24h_pct = self._parse_float(os.getenv("LONG_CRASH_GUARD_24H_PCT", "-0.08"), -0.08)

        # B안: AI 필수조건 (false=제거, true=기존 유지)
        self.require_ai_buy = self._parse_bool(os.getenv("LONG_REQUIRE_AI_BUY", "false"))

        # P2-REFACTOR Phase 4: LONG DCA 분할매수
        self.dca_enabled = self._parse_bool(os.getenv("LONG_DCA_ENABLED", "false"))
        self.dca_tranches = int(self._parse_float(os.getenv("LONG_DCA_TRANCHES", "3"), 3))
        self.dca_drop_pct_2 = self._parse_float(os.getenv("LONG_DCA_DROP_PCT_2", "0.02"), 0.02)
        self.dca_drop_pct_3 = self._parse_float(os.getenv("LONG_DCA_DROP_PCT_3", "0.04"), 0.04)
        self.dca_ratio_1 = self._parse_float(os.getenv("LONG_DCA_RATIO_1", "0.4"), 0.4)
        self.dca_ratio_2 = self._parse_float(os.getenv("LONG_DCA_RATIO_2", "0.3"), 0.3)
        self.dca_ratio_3 = self._parse_float(os.getenv("LONG_DCA_RATIO_3", "0.3"), 0.3)

        # 포트폴리오 비율
        self.reserve_ratio = self._parse_float(os.getenv("RESERVE_RATIO", "0.30"), 0.30)
        self.short_ratio = self._parse_float(os.getenv("SHORT_TRACK_RATIO", "0.40"), 0.40)
        self.long_ratio = self._parse_float(os.getenv("LONG_TRACK_RATIO", "0.30"), 0.30)

        self.state_manager = get_long_state_manager()

        # Fix 5: LONG guardrail
        self.daily_loss_limit = self._parse_float(os.getenv("LONG_DAILY_LOSS_LIMIT_PCT", "0.03"), 0.03)
        self.consecutive_sl_limit = int(self._parse_float(os.getenv("LONG_CONSECUTIVE_SL_LIMIT", "2"), 2))
        self._guardrail_date = None
        self._guardrail_daily_loss = 0.0
        self._guardrail_consecutive_sl = 0



        # P1-596: 설정 로그
        self._print_config()

    def _parse_bool(self, value: str) -> bool:
        """문자열을 bool로 파싱"""
        return value.lower() in ("true", "1", "yes", "on")

    def _parse_float(self, value: str, default: float) -> Optional[float]:
        """문자열을 float로 파싱"""
        try:
            if value is None or value == "":
                return default
            return float(value)
        except (ValueError, TypeError):
            return default

    def _print_config(self):
        """P1-596: 설정 로그 출력"""
        if not self.enabled:
            return

        print(f"[LONG_CONFIG] enabled=true symbols={self.symbols}")
        print(f"[LONG_CONFIG] entry_mode={self.entry_mode}"
              + (f" (S3: vol≥x{self.mom_vol_mult} hi≤{self.mom_hi_near*100:.0f}% "
                 f"MA{self.mom_ma_period})" if self.entry_mode == "momentum" else ""))
        print(f"[LONG_CONFIG] order_krw={self.order_krw:,.0f} rsi_threshold={self.rsi_threshold} cooldown_hours={self.cooldown_hours}")

        # 청산 조건 (POST-7: 분할 익절)
        sl_str = f"{self.sl_pct*100:.1f}%" if self.sl_pct else "OFF"
        max_hold_str = f"{self.max_hold_minutes}m" if self.max_hold_minutes else "OFF"
        print(f"[LONG_CONFIG] exit: SL={sl_str} MaxHold={max_hold_str}")
        print(f"[LONG_CONFIG] POST-7 TP: TP1=+{self.tp1_pct*100:.0f}%({self.tp1_sell_ratio*100:.0f}%) TP2=+{self.tp2_pct*100:.0f}%({self.tp2_sell_ratio*100:.0f}%) TP3=trail-{self.tp3_trail_off_pct*100:.0f}%(rest)")
        ai_mode = "REQUIRED" if self.require_ai_buy else "OPTIONAL"
        print(f"[LONG_CONFIG] AI: mode={ai_mode} entry_min_conf={self.entry_min_ai_conf} exit_min_conf={self.exit_min_ai_conf}")
        guard_str = f"24h≤{self.crash_guard_24h_pct*100:.0f}%" if self.crash_guard_enabled else "OFF"
        print(f"[LONG_CONFIG] CrashGuard: {guard_str} (trend_filter={'OFF' if self.crash_guard_enabled else 'ON'})")

        # P1-598-R01: dry_run_source 로그
        mode_str = "DRY" if self.dry_run else "LIVE"
        print(f"[LONG_CONFIG] mode={mode_str} (source={self._dry_run_source})")

        # LIVE 가드
        if not self.dry_run:
            guard_status = "PASS" if self.live_allow else "BLOCKED"
            print(f"[LONG_CONFIG] LIVE guard: LONG_LIVE_ALLOW={guard_status}")

        # 테스트 플래그
        if self.test_force_enter or self.test_force_exit:
            print(f"[LONG_CONFIG] TEST: force_enter={self.test_force_enter} force_exit={self.test_force_exit}")

        # P2-REFACTOR: DCA 설정 로그
        if self.dca_enabled:
            print(f"[LONG_CONFIG] DCA: enabled={self.dca_enabled} tranches={self.dca_tranches}")
            print(f"[LONG_CONFIG] DCA: ratios=[{self.dca_ratio_1:.0%},{self.dca_ratio_2:.0%},{self.dca_ratio_3:.0%}] drops=[0%,-{self.dca_drop_pct_2*100:.0f}%,-{self.dca_drop_pct_3*100:.0f}%]")

    def _parse_symbols(self, value: str) -> list:
        """심볼 리스트 파싱"""
        if not value:
            return ["KRW-BTC"]
        return [s.strip() for s in value.split(",") if s.strip()]

    def is_enabled(self) -> bool:
        """LONG 트랙 활성화 여부"""
        return self.enabled

    def check_live_guard(self) -> Tuple[bool, str]:
        """
        P1-596: LIVE 가드 체크

        Returns:
            tuple: (통과 여부, 사유)
        """
        if self.dry_run:
            return True, "DRY_RUN mode"

        if not self.live_allow:
            return False, "LONG_LIVE_ALLOW=YES 미설정"

        return True, "LONG_LIVE_ALLOW=YES"

    def check_guardrail(self) -> tuple:
        today = datetime.now().date()
        if self._guardrail_date != today:
            self._guardrail_date = today
            self._guardrail_daily_loss = 0.0
            self._guardrail_consecutive_sl = 0

        if self._guardrail_daily_loss >= self.daily_loss_limit:
            return False, f"daily_loss_limit exceeded ({self._guardrail_daily_loss*100:.2f}% >= {self.daily_loss_limit*100:.1f}%)"

        if self._guardrail_consecutive_sl >= self.consecutive_sl_limit:
            return False, f"consecutive_sl_limit exceeded ({self._guardrail_consecutive_sl} >= {self.consecutive_sl_limit})"

        return True, "ok"

    def update_guardrail(self, pnl_pct: float, is_sl: bool):
        today = datetime.now().date()
        if self._guardrail_date != today:
            self._guardrail_date = today
            self._guardrail_daily_loss = 0.0
            self._guardrail_consecutive_sl = 0

        if pnl_pct < 0:
            self._guardrail_daily_loss += abs(pnl_pct)

        if is_sl:
            self._guardrail_consecutive_sl += 1
        else:
            self._guardrail_consecutive_sl = 0

    def calculate_budgets(self, total_krw: float) -> Dict[str, float]:
        """
        전체 자산에서 트랙별 예산 계산

        Args:
            total_krw: 총 자산 (원화 + 보유 코인 평가액)

        Returns:
            dict: {reserve, short_budget, long_budget}
        """
        reserve = total_krw * self.reserve_ratio
        short_budget = total_krw * self.short_ratio
        long_budget = total_krw * self.long_ratio

        return {
            "total": total_krw,
            "reserve": reserve,
            "short_budget": short_budget,
            "long_budget": long_budget,
        }

    def calculate_long_available(
        self,
        total_krw: float,
        long_exposure_krw: float = 0,
    ) -> float:
        """
        LONG 트랙 가용 예산 계산

        Args:
            total_krw: 총 자산
            long_exposure_krw: 현재 LONG 트랙 노출 (LONG 포지션 평가액)

        Returns:
            float: LONG 트랙 가용 예산 (KRW)
        """
        budgets = self.calculate_budgets(total_krw)
        long_budget = budgets["long_budget"]
        available = max(0, long_budget - long_exposure_krw)
        return available



    def evaluate(
        self,
        symbol: str,
        total_krw: float,
        long_exposure_krw: float = 0,
        dry_run: bool = True,
        ai_decision: str = "HOLD",
        ai_confidence: float = 0,
    ) -> LongDecision:
        """
        LONG 트랙 매수 평가 (P1-606: AI 동시 충족)

        Args:
            symbol: 심볼
            total_krw: 총 자산
            long_exposure_krw: 현재 LONG 노출
            dry_run: DRY RUN 모드 여부
            ai_decision: AI 판단 ("BUY"/"SELL"/"HOLD")
            ai_confidence: AI 확신도 (0~100)

        Returns:
            LongDecision: 판단 결과
        """
        # Task 2-B-1: Dynamic Regime 제거, STANDARD 고정
        current_regime = "STANDARD"

        # 설정값: 환경변수 기본값 사용
        dynamic_rsi_threshold = self.rsi_threshold
        dynamic_min_confidence = self.entry_min_ai_conf
        dynamic_filter_skip = False
        dynamic_trend_filter_strict = True

        # 진입 시도 로그: 현재 적용 설정값 출력
        print(
            f"[Long] Checking Entry... (Mode: {current_regime}, RSI_Limit: {dynamic_rsi_threshold}, "
            f"MinConf: {dynamic_min_confidence}%, FilterSkip: {dynamic_filter_skip})"
        )

        # 1. LONG 트랙 비활성화 체크
        if not self.enabled:
            return LongDecision(
                action=LongAction.SKIP,
                reason="LONG_TRACK_ENABLED=false",
                symbol=symbol,
            )

        # 2. 심볼 체크
        if symbol not in self.symbols:
            return LongDecision(
                action=LongAction.SKIP,
                reason=f"심볼 미지원 ({symbol} not in {self.symbols})",
                symbol=symbol,
            )

        # ========================================
        # 기술적 지표 통합 조회 (1회 - crash_guard + entry check 공용)
        # ========================================
        indicators = get_long_entry_indicators(symbol, ma_period=self.ma_period)

        # ========================================
        # B안: Crash Guard (급락 시에만 진입 차단)
        # 기존 추세 필터(MA20/MA60≥0.95) 대신 24h 급락 체크
        # ========================================
        if self.crash_guard_enabled:
            change_24h = indicators.get("change_24h") if indicators else None
            if change_24h is not None and change_24h <= self.crash_guard_24h_pct:
                self._log_entry_block(symbol, f"crash_guard (24h={change_24h*100:.1f}%)")
                return LongDecision(
                    action=LongAction.HOLD,
                    reason=f"[CRASH_GUARD] 급락 감지 (24h={change_24h*100:.1f}% ≤ {self.crash_guard_24h_pct*100:.0f}%)",
                    symbol=symbol,
                )
            if change_24h is not None:
                print(f"[Long][CRASH_GUARD] OK (24h={change_24h*100:.1f}%)")
        else:
            # crash_guard 비활성 시 기존 추세 필터 사용
            try:
                from src.filters import trend_filter_daily, TrendFilterState
                trend_state = trend_filter_daily.evaluate()

                if trend_state != TrendFilterState.ALLOW:
                    if dynamic_filter_skip:
                        print(f"[Long][TREND] WARNING: {trend_state.value} but FilterSkip=True (Mode: {current_regime})")
                    else:
                        self._log_entry_block(symbol, f"trend_{trend_state.value}")
                        return LongDecision(
                            action=LongAction.HOLD,
                            reason=f"[TREND_BLOCK] BTC 하락추세 (state={trend_state.value})",
                            symbol=symbol,
                        )
            except Exception as e:
                print(f"[Long][TREND_FILTER] error={e}")
                if not dynamic_filter_skip:
                    return LongDecision(
                        action=LongAction.HOLD,
                        reason=f"[TREND_BLOCK] 필터 오류: {e}",
                        symbol=symbol,
                    )

        # Fix 5: guardrail 체크 (예산 체크 전)
        guardrail_ok, guardrail_reason = self.check_guardrail()
        if not guardrail_ok:
            print(f"[LONG_GUARDRAIL] BLOCKED: {guardrail_reason}")
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"[GUARDRAIL] {guardrail_reason}",
                symbol=symbol,
            )
        print(f"[LONG_GUARDRAIL] PASSED")

        # 3. 예산 체크
        available = self.calculate_long_available(total_krw, long_exposure_krw)
        if available < self.order_krw:
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"예산 부족 (가용: {available:,.0f} < 주문: {self.order_krw:,.0f})",
                symbol=symbol,
                budget_available=available,
            )

        # 4. 쿨다운 체크
        can_buy, cooldown_reason, remaining = self.state_manager.can_buy(
            symbol, int(self.cooldown_hours)
        )
        if not can_buy:
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"쿨다운: {cooldown_reason}",
                symbol=symbol,
                budget_available=available,
            )

        # ========================================
        # POST-7: 3조건 동시 충족 즉시 진입 (ARMED 제거)
        # 1. RSI(1D) ≤ dynamic_rsi_threshold
        # 2. 현재가가 BB 하단 ±2% 이내
        # 3. 현재가 > MA
        # ========================================
        effective_rsi_threshold = dynamic_rsi_threshold

        if indicators is None:
            self._log_entry_block(symbol, "indicators_failed")
            return LongDecision(
                action=LongAction.HOLD,
                reason="[INDICATORS] 기술적 지표 조회 실패",
                symbol=symbol,
                budget_available=available,
            )

        ind_rsi = indicators.get("rsi")
        if ind_rsi is None:
            self._log_entry_block(symbol, "rsi_none")
            return LongDecision(
                action=LongAction.HOLD,
                reason="[INDICATORS] RSI 조회 실패",
                symbol=symbol,
                budget_available=available,
            )

        # ── 진입 모드: momentum (S3) ─────────────────────────────
        # 전진 검증용. confluence와 **완전히 다른 진입**이다 (눌림목 vs 모멘텀).
        # 청산은 기존 POST-7(TP1/TP2/TP3/MaxHold)을 그대로 쓴다 — 백테스트도 그랬다.
        if self.entry_mode == "momentum":
            from src.analysis.technical_indicators import get_momentum_indicators
            m = get_momentum_indicators(symbol, ma_period=self.mom_ma_period)
            if m is None:
                self._log_entry_block(symbol, "momentum_indicators_none")
                return LongDecision(
                    action=LongAction.HOLD,
                    reason="[S3] 모멘텀 지표 조회 실패",
                    symbol=symbol, rsi_1d=ind_rsi, budget_available=available,
                )
            print(f"[Long][ENTRY_CHECK][S3] vol=x{m['vol_ratio']:.2f}"
                  f"(≥{self.mom_vol_mult}) hi_dist={m['hi_dist']*100:.2f}%"
                  f"(≤{self.mom_hi_near*100:.0f}%) MA{m['ma_period']}위={m['above_ma']} "
                  f"tradable={m['tradable']}")
            fails = []
            if not m["tradable"]:
                fails.append("untradable")
            if not m["above_ma"]:
                fails.append(f"below_ma{m['ma_period']}")
            if m["vol_ratio"] < self.mom_vol_mult:
                fails.append(f"vol_x{m['vol_ratio']:.2f}<{self.mom_vol_mult}")
            if m["hi_dist"] > self.mom_hi_near:
                fails.append(f"hi_dist{m['hi_dist']*100:.1f}%>{self.mom_hi_near*100:.0f}%")
            if fails:
                self._log_entry_block(symbol, "s3_" + ",".join(fails))
                return LongDecision(
                    action=LongAction.HOLD,
                    reason=f"[S3] 모멘텀 미충족 ({', '.join(fails)}) regime={current_regime}",
                    symbol=symbol, rsi_1d=ind_rsi, budget_available=available,
                )
            print(f"[LONG_ENTRY][S3] momentum_confirmed symbol={symbol}")
            return LongDecision(
                action=LongAction.BUY,
                reason=(f"S3 모멘텀 (거래량x{m['vol_ratio']:.1f}, "
                        f"신고가-{m['hi_dist']*100:.1f}%, MA{m['ma_period']}위) "
                        f"regime={current_regime}"),
                symbol=symbol, rsi_1d=ind_rsi, budget_available=available,
            )

        # ── 진입 모드: confluence (기존 POST-7) ──────────────────
        bb_data = indicators.get("bb")
        ma_trend_data = indicators.get("ma_trend")
        near_bb_lower = indicators.get("near_bb_lower", False)
        above_ma = indicators.get("above_ma")

        # 조건 1: RSI
        rsi_ok = ind_rsi <= effective_rsi_threshold

        # 조건 2: BB 하단 ±2%
        bb_ok = near_bb_lower if bb_data else False

        # 조건 3: 추세 MA 위 (기간은 설정이 정한다)
        ma_ok = above_ma if ma_trend_data else False
        # 🔴 라벨은 **값에서** 만든다. 숫자를 손으로 적으면 설정과 어긋난다
        #    (2026-10-11: 로그가 "200MA"였는데 실제는 50일이었다)
        _map = ma_trend_data.get("period", self.ma_period) if ma_trend_data else self.ma_period

        bb_lower_str = f"{bb_data['lower']:,.0f}" if bb_data else "N/A"
        ma_trend_str = f"{ma_trend_data['ma']:,.0f}" if ma_trend_data else "N/A"
        close_str = f"{indicators.get('close', 0):,.0f}"
        print(
            f"[Long][ENTRY_CHECK] RSI={ind_rsi:.1f}(≤{effective_rsi_threshold}:{rsi_ok}) "
            f"BB_lower={bb_lower_str}(near:{bb_ok}) "
            f"MA{_map}={ma_trend_str}(above:{ma_ok}) "
            f"close={close_str}"
        )

        if not rsi_ok:
            self._log_entry_block(symbol, f"rsi_high (RSI={ind_rsi:.1f}>{effective_rsi_threshold})")
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"[RSI] RSI 미충족 (RSI={ind_rsi:.1f}>{effective_rsi_threshold}) regime={current_regime}",
                symbol=symbol,
                rsi_1d=ind_rsi,
                budget_available=available,
            )

        if not bb_ok:
            self._log_entry_block(symbol, f"bb_far (close={close_str}, bb_lower={bb_lower_str})")
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"[BB] BB 하단 ±2% 미충족 (close={close_str}, bb_lower={bb_lower_str})",
                symbol=symbol,
                rsi_1d=ind_rsi,
                budget_available=available,
            )

        if not ma_ok:
            self._log_entry_block(symbol, f"below_ma{_map} (close={close_str}, ma{_map}={ma_trend_str})")
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"[TREND_MA] MA{_map}일 하회 (close={close_str}, MA{_map}={ma_trend_str})",
                symbol=symbol,
                rsi_1d=ind_rsi,
                budget_available=available,
            )

        # 3조건 모두 충족 - 진입 가능
        print(f"[LONG_ENTRY] confluence_confirmed symbol={symbol} RSI={ind_rsi:.1f} BB_near={bb_ok} MA_above={ma_ok}")

        # 7. AI 체크 (B안: 선택 사항, require_ai_buy=false 시 스킵)
        effective_min_conf = dynamic_min_confidence
        ai_info = ""

        if self.require_ai_buy:
            if ai_decision != "BUY":
                return LongDecision(
                    action=LongAction.HOLD,
                    reason=f"AI BUY 미충족 (RSI={ind_rsi:.1f}✓, AI={ai_decision}✗) regime={current_regime}",
                    symbol=symbol,
                    rsi_1d=ind_rsi,
                    budget_available=available,
                )

            if ai_confidence < effective_min_conf:
                return LongDecision(
                    action=LongAction.HOLD,
                    reason=f"AI 확신도 부족 (RSI={ind_rsi:.1f}✓, AI={ai_decision} conf={ai_confidence:.0f}<{effective_min_conf:.0f}) regime={current_regime}",
                    symbol=symbol,
                    rsi_1d=ind_rsi,
                    budget_available=available,
                )
            ai_info = f", AI={ai_decision} conf={ai_confidence:.0f}"
        else:
            # AI 참고 정보만 로그 (차단 안 함)
            if ai_decision == "SELL" and ai_confidence >= 70:
                print(f"[Long][AI_REF] AI=SELL conf={ai_confidence:.0f}% (참고용, 차단 안 함)")
            ai_info = f", AI={ai_decision}(참고)"

        # 8. 모든 조건 충족 → BUY
        buy_amount = self.get_initial_buy_amount()
        return LongDecision(
            action=LongAction.BUY,
            reason=f"POST-7 confluence (RSI={ind_rsi:.1f}≤{effective_rsi_threshold}, BB±2%✓, MA{_map}↑{ai_info}) regime={current_regime}",
            symbol=symbol,
            amount_krw=buy_amount,
            rsi_1d=ind_rsi,
            budget_available=available,
        )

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
        print(f"[LONG_ENTRY_BLOCK] symbol={symbol} reason={reason}")
        try:
            from src.records import write_ops
            write_ops(
                exchange="coin",
                kind="ENTRY_BLOCK",
                severity="INFO",
                source="LONG",
                message=reason,
                detail={"symbol": symbol, "track": "LONG"},
            )
        except Exception:
            pass

    # ========================================
    # P2-REFACTOR Phase 4: LONG DCA 분할매수
    # ========================================

    def get_dca_tranche_amount(self, tranche: int) -> float:
        """DCA 트랜치별 주문 금액 반환 (order_krw 기준)"""
        ratios = [self.dca_ratio_1, self.dca_ratio_2, self.dca_ratio_3]
        if tranche < 1 or tranche > len(ratios):
            return 0
        return self.order_krw * ratios[tranche - 1]

    def get_initial_buy_amount(self) -> float:
        """최초 진입 금액 (DCA 시 트랜치 1, 아닐 시 전액)"""
        if self.dca_enabled:
            return self.get_dca_tranche_amount(1)
        return self.order_krw

    def evaluate_dca(
        self,
        symbol: str,
        current_price: float,
        long_state: dict,
        ai_decision: str = "HOLD",
        ai_confidence: float = 0,
    ) -> Optional[LongDecision]:
        """
        P2-REFACTOR + POST-7: DCA 추가 매수 평가

        포지션 보유 중 가격이 진입가 대비 일정 비율 하락하면
        미체결 트랜치를 추가 매수.

        POST-7: 4가지 중단 조건 추가

        Args:
            symbol: 심볼
            current_price: 현재가
            long_state: long_position_state.load_position() 결과
            ai_decision: AI 판단
            ai_confidence: AI 확신도

        Returns:
            LongDecision(BUY) 또는 None (매수 불필요)
        """
        if not self.dca_enabled:
            return None

        if not long_state or long_state.get("symbol") != symbol:
            return None

        dca_info = long_state.get("dca", {})
        tranche_filled = dca_info.get("tranche_filled", 1)

        if tranche_filled >= self.dca_tranches:
            return None  # 모든 트랜치 채워짐

        entry_price = long_state.get("entry_price", 0)
        if entry_price <= 0 or current_price <= 0:
            return None

        avg_price = dca_info.get("avg_price", entry_price)
        profit_from_avg = (current_price - avg_price) / avg_price if avg_price > 0 else 0

        # ========================================
        # POST-7: DCA 중단 조건 (4가지)
        # ========================================

        # 조건 1: RSI ≤ 30 2캔들 연속
        try:
            indicators = get_long_entry_indicators(symbol, ma_period=self.ma_period)
            if indicators:
                rsi_now = indicators.get("rsi")
                rsi_prev = indicators.get("rsi_prev")
                if rsi_now is not None and rsi_prev is not None:
                    if rsi_now <= 30 and rsi_prev <= 30:
                        print(f"[LONG_DCA] STOP: RSI≤30 2캔들 연속 (now={rsi_now:.1f}, prev={rsi_prev:.1f})")
                        return None
        except Exception as e:
            print(f"[LONG_DCA] RSI check error: {e}")

        # 조건 2: 평균단가 기준 -15% 초과
        if profit_from_avg < -0.15:
            print(f"[LONG_DCA] STOP: 평균단가 -15% 초과 ({profit_from_avg*100:+.2f}%)")
            return None

        # 조건 3: 1차 진입 후 7일 내 평단 +3% 반등 실패
        opened_at_str = long_state.get("entry_time", "") or long_state.get("opened_at", "")
        if opened_at_str:
            try:
                opened_at = datetime.fromisoformat(opened_at_str.replace("Z", "+00:00"))
                hold_days = (datetime.now() - opened_at.replace(tzinfo=None)).total_seconds() / 86400
                max_profit = long_state.get("max_profit_pct", 0)
                if hold_days >= 7 and max_profit < 0.03:
                    print(f"[LONG_DCA] STOP: 7일 내 +3% 반등 실패 (hold_days={hold_days:.1f}, max_profit={max_profit*100:+.2f}%)")
                    return None
            except Exception:
                pass

        # 조건 4: AI SELL + confidence ≥ 70
        if ai_decision == "SELL" and ai_confidence >= 70:
            print(f"[LONG_DCA] STOP: AI SELL conf={ai_confidence:.0f}%≥70")
            return None

        # ========================================
        # 기존 DCA 로직
        # ========================================
        drop_pct = (current_price - entry_price) / entry_price  # 음수 = 하락

        # 다음 트랜치 확인
        next_tranche = tranche_filled + 1
        drop_thresholds = {2: self.dca_drop_pct_2, 3: self.dca_drop_pct_3}
        target_drop = drop_thresholds.get(next_tranche)

        if target_drop is None:
            return None

        if drop_pct <= -target_drop:
            amount = self.get_dca_tranche_amount(next_tranche)
            print(f"[LONG_DCA] tranche {next_tranche}/{self.dca_tranches} triggered: drop={drop_pct*100:+.2f}% <= -{target_drop*100:.0f}%")
            print(f"[LONG_DCA] amount={amount:,.0f} entry_price={entry_price:,.0f} current={current_price:,.0f}")
            return LongDecision(
                action=LongAction.BUY,
                reason=f"DCA tranche {next_tranche} (drop={drop_pct*100:+.2f}%)",
                symbol=symbol,
                amount_krw=amount,
            )

        return None

    def record_buy(self, symbol: str, price: float, reason: str):
        """매수 기록"""
        self.state_manager.record_buy(
            symbol=symbol,
            price=price,
            reason=reason,
            amount_krw=self.order_krw,
        )

    # ========================================
    # P1-596: 청산 조건 평가 (SL/TP/Trail/MaxHold)
    # ========================================

    def evaluate_exit(
        self,
        symbol: str,
        current_price: float,
        ai_decision: str = "HOLD",
        ai_confidence: float = 0,
    ) -> LongExitDecision:
        """
        POST-7: LONG 청산 조건 평가 (분할 익절)

        우선순위: FORCE_EXIT > SL(-15%) > TP1(+10%) > TP2(+20%) > TP3(trailing) > SIGNAL(AI) > MaxHold

        Args:
            symbol: 심볼
            current_price: 현재가
            ai_decision: AI 판단 ("BUY"/"SELL"/"HOLD")
            ai_confidence: AI 확신도 (0~100)

        Returns:
            LongExitDecision: 청산 판단 결과
        """
        # 포지션 상태 로드
        state = long_position_state.load_position()
        if not state:
            return LongExitDecision(
                action=LongExitAction.SKIP,
                reason_str="no_position",
                symbol=symbol,
            )

        state_symbol = state.get("symbol", "")
        if state_symbol != symbol:
            return LongExitDecision(
                action=LongExitAction.SKIP,
                reason_str=f"symbol_mismatch (state={state_symbol}, current={symbol})",
                symbol=symbol,
            )

        entry_price = state.get("entry_price", 0)
        quantity = state.get("quantity", 0)
        # 하위호환: entry_time 또는 opened_at
        opened_at_str = state.get("entry_time", "") or state.get("opened_at", "")
        highest_price = state.get("highest_price", entry_price)

        if entry_price <= 0 or quantity <= 0:
            return LongExitDecision(
                action=LongExitAction.SKIP,
                reason_str="invalid_position_data",
                symbol=symbol,
            )

        # POST-7: DCA 활성 시 평균단가 기준으로 수익률 계산
        dca_info = state.get("dca", {})
        effective_price = dca_info.get("avg_price", entry_price) if dca_info else entry_price

        # 수익률 계산
        profit_pct = (current_price - effective_price) / effective_price if effective_price > 0 else 0

        # 보유 시간 계산
        hold_minutes = 0
        if opened_at_str:
            try:
                opened_at = datetime.fromisoformat(opened_at_str.replace("Z", "+00:00"))
                hold_minutes = int((datetime.now() - opened_at.replace(tzinfo=None)).total_seconds() / 60)
            except Exception:
                pass

        # POST-7: TP 단계 확인
        tp_stage = long_position_state.get_tp_stage()
        tp3_trailing_armed = state.get("tp3_trailing_armed", False)
        tp3_highest = state.get("tp3_highest", 0)

        # 고점 업데이트 (항상)
        if current_price > highest_price:
            long_position_state.update_highest_price(current_price)
            highest_price = current_price

        # max_profit 업데이트 (DCA 중단 조건용)
        long_position_state.update_max_profit(profit_pct)

        # 기본 결과
        base_decision = LongExitDecision(
            action=LongExitAction.HOLD,
            symbol=symbol,
            quantity=quantity,
            entry_price=effective_price,
            current_price=current_price,
            profit_pct=profit_pct,
            hold_minutes=hold_minutes,
        )

        # 1. FORCE_EXIT 테스트 플래그
        if self.test_force_exit:
            print(f"[LONG_EXIT] FORCE_EXIT triggered (test flag)")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.FORCE_EXIT,
                reason_str="LONG_TEST_FORCE_EXIT=true",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 2. SL (손절: -15%)
        if self.sl_pct is not None and profit_pct <= -self.sl_pct:
            print(f"[LONG_EXIT] SL triggered: {profit_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.SL,
                reason_str=f"stop_loss ({profit_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 3. TP1 (평단 +10% → 30% 매도)
        if tp_stage < 1 and profit_pct >= self.tp1_pct:
            print(f"[LONG_EXIT] TP1 triggered: {profit_pct*100:.2f}% >= +{self.tp1_pct*100:.0f}% → sell {self.tp1_sell_ratio*100:.0f}%")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.TP1,
                reason_str=f"take_profit_1 ({profit_pct*100:.2f}% >= +{self.tp1_pct*100:.0f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
                partial_sell_pct=self.tp1_sell_ratio,
            )

        # 4. TP2 (평단 +20% → 30% 매도)
        if tp_stage >= 1 and tp_stage < 2 and profit_pct >= self.tp2_pct:
            print(f"[LONG_EXIT] TP2 triggered: {profit_pct*100:.2f}% >= +{self.tp2_pct*100:.0f}% → sell {self.tp2_sell_ratio*100:.0f}%")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.TP2,
                reason_str=f"take_profit_2 ({profit_pct*100:.2f}% >= +{self.tp2_pct*100:.0f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
                partial_sell_pct=self.tp2_sell_ratio,
            )

        # 5. TP3 트레일링 (고점 -5% → 잔여 전량)
        #
        # 2026-10-03 변경: 진입 조건을 `tp_stage >= 2` → `>= 1`로 완화.
        #
        # 기존에는 TP2(+20%)가 발동한 뒤에만 트레일링이 작동했다.
        # 그래서 **TP1(+10%)과 TP2(+20%) 사이 구간에 보호가 전혀 없었다** —
        # SL(-5%)까지 떨어져야 나오므로 고점에서 최대 17.7%p를 반납할 수 있다.
        #
        # 실제 사고: KRW-ETH가 tp_stage=1 상태로 고점 +12.72% → +8.98%로 흘러내렸다.
        # TP2 미발동이라 TP3 블록에 진입조차 하지 못했다.
        #
        # 완화해도 TP2를 건너뛰지 않는다 — TP2 판정(위 4번)이 이 블록보다 먼저다.
        # tp_stage=1이면 tp_history에 stage2 항목이 없어 TP2-타임아웃 분기는 자연히 스킵된다.
        if tp_stage >= 1:
            if not tp3_trailing_armed:
                tp_history = state.get("tp_history", [])
                tp2_entry = next((h for h in tp_history if h.get("stage") == 2), None)
                if tp2_entry:
                    try:
                        tp2_time = datetime.fromisoformat(tp2_entry["time"]).replace(tzinfo=None)
                        days = (datetime.now() - tp2_time).total_seconds() / 86400
                        if days >= self.tp3_max_wait_days:
                            print(f"[LONG_EXIT] TP3 timeout: {days:.1f} days since TP2, RSI never reached 70 → force exit")
                            return LongExitDecision(
                                action=LongExitAction.SELL,
                                reason=LongExitReason.TP3,
                                reason_str=f"tp3_timeout ({days:.1f} days since TP2, arm failed)",
                                symbol=symbol,
                                quantity=quantity,
                                entry_price=effective_price,
                                current_price=current_price,
                                profit_pct=profit_pct,
                                hold_minutes=hold_minutes,
                                partial_sell_pct=0,
                            )
                    except Exception:
                        pass

            # RSI 체크 (ohlcv_cache 기반 통합 지표 사용)
            _tp3_ind = get_long_entry_indicators(symbol, ma_period=self.ma_period)
            rsi_1d = _tp3_ind.get("rsi") if _tp3_ind else None

            if rsi_1d is None:
                print(f"[LONG_EXIT][WARN] TP3 RSI fetch failed — trailing arm deferred")

            # TP3 trailing 활성화
            # 두 경로 중 하나라도 충족하면 활성화한다 (OR):
            #   (a) RSI >= 70            — 기존 조건. 과열 구간에서 고점 추적 시작
            #   (b) 고점 수익률 >= 10%   — 2026-10-03 추가. RSI와 무관하게 수익을 지킨다
            # (b)가 없으면 RSI가 70에 닿지 않는 동안 보호가 전혀 없다 (ETH 사고).
            # 고점 수익률 — 스코프에 있는 highest_price로 계산한다.
            # (state의 max_profit_pct는 이 함수 스코프에 없다. 가져오면 NameError)
            _peak_pct = profit_pct
            if effective_price > 0 and highest_price > 0:
                _peak_pct = max(profit_pct, (highest_price - effective_price) / effective_price)
            _arm_by_rsi = rsi_1d is not None and rsi_1d >= 70
            _arm_by_profit = self.tp3_arm_pct > 0 and _peak_pct >= self.tp3_arm_pct
            if not tp3_trailing_armed and (_arm_by_rsi or _arm_by_profit):
                initial_tp3_high = max(current_price, highest_price)
                long_position_state.set_tp3_trailing_armed(True)
                long_position_state.update_tp3_highest(initial_tp3_high)
                tp3_trailing_armed = True
                tp3_highest = initial_tp3_high
                _why = (f"RSI={rsi_1d:.1f}≥70" if _arm_by_rsi
                        else f"peak={_peak_pct*100:+.2f}%≥{self.tp3_arm_pct*100:.0f}%")
                print(f"[LONG_EXIT] TP3 trailing ARMED: {_why}, high={initial_tp3_high:,.0f}")

            # TP3 고점 추적 + 이탈 체크
            if tp3_trailing_armed:
                if current_price > tp3_highest:
                    long_position_state.update_tp3_highest(current_price)
                    tp3_highest = current_price

                if tp3_highest > 0:
                    drop_from_tp3_high = (tp3_highest - current_price) / tp3_highest
                    if drop_from_tp3_high >= self.tp3_trail_off_pct:
                        print(f"[LONG_EXIT] TP3 triggered: drop={drop_from_tp3_high*100:.2f}% >= {self.tp3_trail_off_pct*100:.0f}% from high={tp3_highest:,.0f}")
                        return LongExitDecision(
                            action=LongExitAction.SELL,
                            reason=LongExitReason.TP3,
                            reason_str=f"take_profit_3_trailing (drop={drop_from_tp3_high*100:.2f}% from high={tp3_highest:,.0f})",
                            symbol=symbol,
                            quantity=quantity,
                            entry_price=effective_price,
                            current_price=current_price,
                            profit_pct=profit_pct,
                            hold_minutes=hold_minutes,
                            partial_sell_pct=0,  # 전량
                        )

        # 5-1. Breakeven stop: TP2 완료 + TP3 미활성 + 평단 이하 → 잔여 청산
        if tp_stage >= 2 and not tp3_trailing_armed and profit_pct <= 0:
            print(f"[LONG_EXIT] Breakeven stop: TP2 done but profit={profit_pct*100:.2f}% <= 0%")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.BREAKEVEN,
                reason_str=f"breakeven_stop (TP2 done, profit dropped to {profit_pct*100:.2f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
                partial_sell_pct=0,
            )

        # 6. AI SELL 시그널
        if ai_decision == "SELL" and ai_confidence >= self.exit_min_ai_conf:
            print(f"[LONG_EXIT] AI SIGNAL triggered: AI=SELL conf={ai_confidence:.0f} >= {self.exit_min_ai_conf:.0f}")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.SIGNAL,
                reason_str=f"ai_signal (AI=SELL conf={ai_confidence:.0f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 7. MaxHold (최대 보유 시간)
        if self.max_hold_minutes and hold_minutes >= self.max_hold_minutes:
            print(f"[LONG_EXIT] MaxHold triggered: {hold_minutes}m >= {self.max_hold_minutes}m")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.MAX_HOLD,
                reason_str=f"max_hold_timeout ({hold_minutes}m >= {self.max_hold_minutes}m)",
                symbol=symbol,
                quantity=quantity,
                entry_price=effective_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 청산 조건 미충족
        return base_decision

    # ========================================
    # 레거시 호환 메서드 (P1-535)
    # ========================================

    def should_take_profit(
        self,
        symbol: str,
        entry_price: float,
        current_price: float,
        quantity: float,
    ) -> Tuple[bool, float, str]:
        """레거시 익절 판단 (P1-535 호환)"""
        decision = self.evaluate_exit(symbol, current_price)
        if decision.action == LongExitAction.SELL and decision.reason == LongExitReason.TP:
            return True, quantity, decision.reason_str
        return False, 0, decision.reason_str if decision.reason_str else "조건 미충족"

    def should_stop_loss(
        self,
        symbol: str,
        entry_price: float,
        current_price: float,
        quantity: float,
    ) -> Tuple[bool, float, str]:
        """레거시 손절 판단"""
        decision = self.evaluate_exit(symbol, current_price)
        if decision.action == LongExitAction.SELL and decision.reason == LongExitReason.SL:
            return True, quantity, decision.reason_str
        return False, 0, "SL 미설정 또는 조건 미충족"

    def check_take_profit(
        self,
        symbol: str,
        entry_price: float,
        current_price: float,
        quantity: float,
    ) -> Tuple[bool, float, str]:
        """
        P1-535: LONG 익절 판단

        Args:
            symbol: 심볼
            entry_price: 평균 매수가
            current_price: 현재가
            quantity: 보유 수량

        Returns:
            tuple: (should_sell: bool, sell_quantity: float, reason: str)
        """
        if entry_price <= 0 or current_price <= 0:
            return False, 0, "가격 정보 없음"

        profit_pct = (current_price - entry_price) / entry_price
        target_pct = self.take_profit_rate

        if profit_pct >= target_pct:
            return True, quantity, f"익절 목표 달성 (+{profit_pct*100:.1f}% >= +{target_pct*100:.0f}%)"

        return False, 0, f"목표 미달 (+{profit_pct*100:.1f}% < +{target_pct*100:.0f}%)"

    def print_status(self, symbol: str, total_krw: float, long_exposure_krw: float = 0):
        """LONG 트랙 상태 출력 (Dynamic Regime 포함)"""
        budgets = self.calculate_budgets(total_krw)
        available = self.calculate_long_available(total_krw, long_exposure_krw)

        print("\n" + "=" * 50)
        print("[LONG TRACK STATUS]")
        print("=" * 50)
        print(f"  enabled: {self.enabled}")
        print(f"  symbols: {self.symbols}")
        print(f"  order_krw: {self.order_krw:,.0f}")
        print(f"  rsi_threshold(1D): {self.rsi_threshold}")
        print(f"  cooldown_hours: {self.cooldown_hours}")

        # POST-7: 분할 익절 청산 조건
        sl_str = f"{self.sl_pct*100:.0f}%" if self.sl_pct else "OFF"
        max_hold_str = f"{self.max_hold_minutes}m" if self.max_hold_minutes else "OFF"
        print(f"  exit: SL={sl_str} MaxHold={max_hold_str}")
        print(f"  POST-7: TP1=+{self.tp1_pct*100:.0f}%({self.tp1_sell_ratio*100:.0f}%) TP2=+{self.tp2_pct*100:.0f}%({self.tp2_sell_ratio*100:.0f}%) TP3=trail-{self.tp3_trail_off_pct*100:.0f}%")

        print()
        print(f"  총 자산: {total_krw:,.0f}")
        print(f"  RESERVE (30%): {budgets['reserve']:,.0f}")
        print(f"  SHORT (40%): {budgets['short_budget']:,.0f}")
        print(f"  LONG (30%): {budgets['long_budget']:,.0f}")
        print(f"  LONG 노출: {long_exposure_krw:,.0f}")
        print(f"  LONG 가용: {available:,.0f}")

        # 쿨다운 상태
        can_buy, reason, remaining = self.state_manager.can_buy(symbol, int(self.cooldown_hours))
        print(f"  쿨다운: {reason}")

        # POST-7: 포지션 상태 (TP 단계 포함)
        state = long_position_state.load_position()
        if state:
            tp_stage = long_position_state.get_tp_stage()
            tp3_armed = state.get("tp3_trailing_armed", False)
            print(f"  포지션: OPEN symbol={state.get('symbol')} qty={state.get('quantity', 0):.8f} tp_stage={tp_stage} tp3_armed={tp3_armed}")
        else:
            print(f"  포지션: NONE")

        print("=" * 50)


# 싱글톤 인스턴스
_long_strategy: Optional[LongTrackStrategy] = None


def get_long_strategy(dry_run: bool = None) -> LongTrackStrategy:
    """
    LongTrackStrategy 싱글톤 반환

    Args:
        dry_run: CLI에서 전달된 dry_run 플래그 (None이면 환경변수 사용)
                 첫 호출 시에만 적용됨

    Returns:
        LongTrackStrategy 인스턴스
    """
    global _long_strategy
    if _long_strategy is None:
        _long_strategy = LongTrackStrategy(dry_run=dry_run)
    return _long_strategy
