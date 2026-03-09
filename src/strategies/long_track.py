# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategies/long_track.py

"""
LONG Track 전략 (P1-526 + P1-596)

역할:
- LONG 트랙의 매수 트리거 평가
- 예산 계산 (LONG 30%)
- 규칙 기반 매수 (LLM 미사용)
- 청산 조건: SL/TP/Trail/MaxHold (P1-596)
- LONG_LIVE_ALLOW 가드 (P1-596)

매수 조건:
1. RSI(1D) <= LONG_BUY_RSI_THRESHOLD (기본 35)
2. 마지막 매수 후 LONG_BUY_COOLDOWN_HOURS 경과
3. LONG 예산 잔여 > LONG_ORDER_KRW
4. LONG_TRACK_ENABLED=true
5. LIVE에서는 LONG_LIVE_ALLOW=YES 필요 (P1-596)

청산 조건 (P1-596):
- SL: LONG_SL_PCT (기본 없음, 장기 보유 기본)
- TP: LONG_TP_PCT (기본 0.20 = 20%)
- Trail: LONG_TRAIL_ON_PCT / LONG_TRAIL_OFF_PCT
- MaxHold: LONG_MAX_HOLD_MINUTES
"""

import os
import time
from typing import Optional, Dict, Any, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pyupbit

from src.state.long_state import get_long_state_manager
from src.state import long_position_state
from src.state import long_rsi_state
from src.analysis.volatility_regime import get_regime_manager, VolatilityRegime  # Dynamic Regime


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
    """LONG 청산 사유 (P1-596, P1-606)"""
    TP = "take_profit"
    SL = "stop_loss"
    TRAIL = "trailing_stop"
    MAX_HOLD = "max_hold_timeout"
    FORCE_EXIT = "force_exit_test"
    SIGNAL = "ai_signal"  # P1-606: AI SELL 시그널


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
    """LONG 트랙 청산 판단 결과 (P1-596)"""
    action: LongExitAction
    reason: LongExitReason = None
    reason_str: str = ""
    symbol: str = ""
    quantity: float = 0
    entry_price: float = 0
    current_price: float = 0
    profit_pct: float = 0
    hold_minutes: int = 0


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

        # P1-596 + P1-598-R01: LIVE 가드
        self.live_allow = os.getenv("LONG_LIVE_ALLOW", "").upper() == "YES"
        # P1-598-R01: CLI 플래그 우선, 없으면 환경변수 fallback
        if dry_run is not None:
            self.dry_run = dry_run
            self._dry_run_source = "cli"
        else:
            self.dry_run = self._parse_bool(os.getenv("DRY_RUN", "true"))
            self._dry_run_source = "env"

        # P1-596: 청산 조건
        # TP: 익절 (기본 20%)
        self.tp_pct = self._parse_float(os.getenv("LONG_TP_PCT", "0.20"), 0.20)
        # SL: 손절 (기본 None = 장기 보유, 손절 없음)
        sl_env = os.getenv("LONG_SL_PCT", "")
        self.sl_pct = self._parse_float(sl_env, None) if sl_env else None
        # Trail: 트레일링
        trail_on_env = os.getenv("LONG_TRAIL_ON_PCT", "")
        self.trail_on_pct = self._parse_float(trail_on_env, None) if trail_on_env else None
        trail_off_env = os.getenv("LONG_TRAIL_OFF_PCT", "")
        self.trail_off_pct = self._parse_float(trail_off_env, None) if trail_off_env else None
        # MaxHold: 최대 보유 시간 (분)
        max_hold_env = os.getenv("LONG_MAX_HOLD_MINUTES", "")
        self.max_hold_minutes = int(self._parse_float(max_hold_env, 0)) if max_hold_env else None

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

        # ========================================
        # Dynamic Regime: 변동성 기반 레짐 매니저
        # ========================================
        self._regime_manager = get_regime_manager()
        self._dynamic_config: Dict = {}  # 현재 적용 중인 동적 설정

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
        print(f"[LONG_CONFIG] order_krw={self.order_krw:,.0f} rsi_threshold={self.rsi_threshold} cooldown_hours={self.cooldown_hours}")

        # 청산 조건
        tp_str = f"{self.tp_pct*100:.1f}%" if self.tp_pct else "OFF"
        sl_str = f"{self.sl_pct*100:.1f}%" if self.sl_pct else "OFF"
        trail_str = f"on={self.trail_on_pct*100:.1f}%/off={self.trail_off_pct*100:.1f}%" if self.trail_on_pct and self.trail_off_pct else "OFF"
        max_hold_str = f"{self.max_hold_minutes}m" if self.max_hold_minutes else "OFF"
        print(f"[LONG_CONFIG] exit: TP={tp_str} SL={sl_str} Trail={trail_str} MaxHold={max_hold_str}")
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

    def get_rsi_1d(self, symbol: str) -> Optional[float]:
        """
        1일봉 RSI 조회

        Args:
            symbol: 심볼 (예: KRW-BTC)

        Returns:
            float: RSI 값 (None이면 조회 실패)
        """
        rsi, _ = self.get_rsi_and_change(symbol)
        return rsi

    def get_rsi_and_change(self, symbol: str) -> tuple:
        """
        1일봉 RSI + 24h 변화율 동시 조회 (API 호출 1회)

        Returns:
            tuple: (rsi_1d: float|None, change_24h_pct: float|None)
        """
        try:
            df = None
            for attempt in range(3):
                df = pyupbit.get_ohlcv(
                    ticker=symbol,
                    interval="day",
                    count=30,
                )
                if df is not None and not df.empty:
                    break
                if attempt < 2:
                    time.sleep(1)

            if df is None or df.empty:
                print(f"[LONG] RSI 1D 조회 실패: 데이터 없음 ({symbol}, 3회 재시도)")
                return None, None

            # RSI 계산
            rsi = self._calculate_rsi(df['close'], period=14)
            latest_rsi = float(rsi.iloc[-1])

            # 24h 변화율 (crash guard용)
            change_24h = None
            if len(df) >= 2:
                prev_close = float(df.iloc[-2]["close"])
                curr_close = float(df.iloc[-1]["close"])
                if prev_close > 0:
                    change_24h = (curr_close - prev_close) / prev_close

            return latest_rsi, change_24h

        except Exception as e:
            print(f"[LONG] RSI/change 조회 실패: {e}")
            return None, None

    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> pd.Series:
        """RSI 계산"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()

        rs = gain / loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))

        return rsi.fillna(50)

    def evaluate(
        self,
        symbol: str,
        total_krw: float,
        long_exposure_krw: float = 0,
        dry_run: bool = True,
        ai_decision: str = "HOLD",
        ai_confidence: float = 0,
        ohlcv_df=None,  # Dynamic Regime: OHLCV DataFrame
    ) -> LongDecision:
        """
        LONG 트랙 매수 평가 (P1-606: AI 동시 충족 + Dynamic Regime)

        Args:
            symbol: 심볼
            total_krw: 총 자산
            long_exposure_krw: 현재 LONG 노출
            dry_run: DRY RUN 모드 여부
            ai_decision: AI 판단 ("BUY"/"SELL"/"HOLD")
            ai_confidence: AI 확신도 (0~100)
            ohlcv_df: OHLCV DataFrame for Dynamic Regime calculation

        Returns:
            LongDecision: 판단 결과
        """
        # ========================================
        # Dynamic Regime: 변동성 기반 설정값 업데이트
        # ========================================
        self._dynamic_config = self._regime_manager.get_current_config(ohlcv_df)
        current_regime = self._dynamic_config.get("regime", "STANDARD")
        regime_volatility = self._dynamic_config.get("volatility", 0) * 100

        # 동적 설정값 추출
        # POST-6: env var가 명시적으로 설정된 경우 (기본값 45와 다르면) env var 우선
        _env_rsi = self.rsi_threshold  # __init__에서 LONG_BUY_RSI_THRESHOLD 파싱
        if _env_rsi != 45:  # 기본값이 아닌 명시적 설정
            dynamic_rsi_threshold = _env_rsi
        else:
            dynamic_rsi_threshold = self._dynamic_config.get("rsi_buy_threshold", self.rsi_threshold)
        dynamic_min_confidence = self._dynamic_config.get("min_confidence", self.entry_min_ai_conf)
        dynamic_filter_skip = self._dynamic_config.get("filter_skip", False)
        dynamic_trend_filter_strict = self._dynamic_config.get("trend_filter_strict", True)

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
        # B안: Crash Guard (급락 시에만 진입 차단)
        # 기존 추세 필터(MA20/MA60≥0.95) 대신 24h 급락 체크
        # RSI도 동시 조회하여 API 호출 최소화
        # ========================================
        _cached_rsi = None  # 아래 RSI 체크에서 재사용

        if self.crash_guard_enabled:
            _cached_rsi, change_24h = self.get_rsi_and_change(symbol)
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

        # 5. RSI 조회 (crash guard에서 이미 조회한 경우 캐시 사용)
        rsi_1d = _cached_rsi if _cached_rsi is not None else self.get_rsi_1d(symbol)
        if rsi_1d is None:
            return LongDecision(
                action=LongAction.HOLD,
                reason="RSI 1D 조회 실패",
                symbol=symbol,
                budget_available=available,
            )

        # ========================================
        # Phase 1: RSI 2단계 트리거 (Dynamic Regime 적용)
        # ========================================
        # 기존: RSI <= 35 → 바로 매수 (떨어지는 칼날 위험)
        # 개선: RSI <= threshold → ARMED → RSI 상향 돌파 시 매수
        # Dynamic Regime: SCALPING 모드에서는 RSI 임계값 완화

        # 동적 RSI 임계값 사용
        effective_rsi_threshold = dynamic_rsi_threshold

        # 6-1. RSI 과매도 → ARMED 설정
        if rsi_1d <= effective_rsi_threshold:
            long_rsi_state.set_armed(symbol, rsi_1d)
            self._log_entry_block(symbol, f"rsi_armed (RSI={rsi_1d:.1f}) regime={current_regime}")
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"[RSI_ARMED] 과매도 감지, 돌파 대기 (RSI={rsi_1d:.1f}≤{effective_rsi_threshold}, regime={current_regime})",
                symbol=symbol,
                rsi_1d=rsi_1d,
                budget_available=available,
            )

        # 6-2. ARMED 상태에서 돌파 확인
        can_enter, rsi_reason = long_rsi_state.check_armed(symbol, rsi_1d)
        if not can_enter:
            self._log_entry_block(symbol, f"rsi_{rsi_reason}")
            return LongDecision(
                action=LongAction.HOLD,
                reason=f"[RSI_WAIT] {rsi_reason}",
                symbol=symbol,
                rsi_1d=rsi_1d,
                budget_available=available,
            )

        # RSI 돌파 확인됨 - 진입 가능
        print(f"[LONG_RSI] cross_confirmed symbol={symbol} rsi={rsi_1d:.1f}")

        # 7. AI 체크 (B안: 선택 사항, require_ai_buy=false 시 스킵)
        effective_min_conf = dynamic_min_confidence
        ai_info = ""

        if self.require_ai_buy:
            if ai_decision != "BUY":
                return LongDecision(
                    action=LongAction.HOLD,
                    reason=f"AI BUY 미충족 (RSI={rsi_1d:.1f}✓, AI={ai_decision}✗) regime={current_regime}",
                    symbol=symbol,
                    rsi_1d=rsi_1d,
                    budget_available=available,
                )

            if ai_confidence < effective_min_conf:
                return LongDecision(
                    action=LongAction.HOLD,
                    reason=f"AI 확신도 부족 (RSI={rsi_1d:.1f}✓, AI={ai_decision} conf={ai_confidence:.0f}<{effective_min_conf:.0f}) regime={current_regime}",
                    symbol=symbol,
                    rsi_1d=rsi_1d,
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
            reason=f"RSI 충족 (RSI={rsi_1d:.1f}≤{effective_rsi_threshold}{ai_info}) regime={current_regime}",
            symbol=symbol,
            amount_krw=buy_amount,
            rsi_1d=rsi_1d,
            budget_available=available,
        )

    def _log_entry_block(self, symbol: str, reason: str):
        """
        Phase 1: Entry Block 로그 (데이터 수집용)

        Phase 2에서 "왜 거래 안 했는지" 분석에 활용
        """
        print(f"[LONG_ENTRY_BLOCK] symbol={symbol} reason={reason}")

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
    ) -> Optional[LongDecision]:
        """
        P2-REFACTOR: DCA 추가 매수 평가

        포지션 보유 중 가격이 진입가 대비 일정 비율 하락하면
        미체결 트랜치를 추가 매수.

        Args:
            symbol: 심볼
            current_price: 현재가
            long_state: long_position_state.load_position() 결과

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
        # Phase 1: 진입 성공 시 ARMED 상태 해제
        long_rsi_state.clear_armed(symbol, reason="entry_executed")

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
        P1-596 + P1-606: LONG 청산 조건 평가

        우선순위: FORCE_EXIT > SL > MaxHold > Trail > SIGNAL(AI) > TP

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
        opened_at_str = state.get("opened_at", "")
        highest_price = state.get("highest_price", entry_price)
        trailing_active = state.get("trailing_active", False)

        if entry_price <= 0 or quantity <= 0:
            return LongExitDecision(
                action=LongExitAction.SKIP,
                reason_str="invalid_position_data",
                symbol=symbol,
            )

        # 수익률 계산
        profit_pct = (current_price - entry_price) / entry_price if entry_price > 0 else 0

        # 보유 시간 계산
        hold_minutes = 0
        if opened_at_str:
            try:
                opened_at = datetime.fromisoformat(opened_at_str.replace("Z", "+00:00"))
                hold_minutes = int((datetime.now() - opened_at.replace(tzinfo=None)).total_seconds() / 60)
            except Exception:
                pass

        # 기본 결과
        base_decision = LongExitDecision(
            action=LongExitAction.HOLD,
            symbol=symbol,
            quantity=quantity,
            entry_price=entry_price,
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
                entry_price=entry_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 2. SL (손절)
        if self.sl_pct is not None and profit_pct <= -self.sl_pct:
            print(f"[LONG_EXIT] SL triggered: {profit_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.SL,
                reason_str=f"stop_loss ({profit_pct*100:.2f}% <= -{self.sl_pct*100:.1f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=entry_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 3. MaxHold (최대 보유 시간)
        if self.max_hold_minutes and hold_minutes >= self.max_hold_minutes:
            print(f"[LONG_EXIT] MaxHold triggered: {hold_minutes}m >= {self.max_hold_minutes}m")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.MAX_HOLD,
                reason_str=f"max_hold_timeout ({hold_minutes}m >= {self.max_hold_minutes}m)",
                symbol=symbol,
                quantity=quantity,
                entry_price=entry_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 4. Trail (트레일링 스톱)
        if self.trail_on_pct and self.trail_off_pct:
            # 트레일링 활성화 체크
            if not trailing_active and profit_pct >= self.trail_on_pct:
                long_position_state.set_trailing_active(True)
                trailing_active = True
                print(f"[LONG_EXIT] Trail activated: {profit_pct*100:.2f}% >= {self.trail_on_pct*100:.1f}%")

            # 고점 업데이트
            if current_price > highest_price:
                long_position_state.update_highest_price(current_price)
                highest_price = current_price

            # 트레일링 청산 체크
            if trailing_active and highest_price > 0:
                drop_from_high = (highest_price - current_price) / highest_price
                if drop_from_high >= self.trail_off_pct:
                    print(f"[LONG_EXIT] Trail triggered: drop={drop_from_high*100:.2f}% >= {self.trail_off_pct*100:.1f}%")
                    return LongExitDecision(
                        action=LongExitAction.SELL,
                        reason=LongExitReason.TRAIL,
                        reason_str=f"trailing_stop (drop={drop_from_high*100:.2f}% from high={highest_price:,.0f})",
                        symbol=symbol,
                        quantity=quantity,
                        entry_price=entry_price,
                        current_price=current_price,
                        profit_pct=profit_pct,
                        hold_minutes=hold_minutes,
                    )

        # 5. P1-606: AI SELL 시그널
        if ai_decision == "SELL" and ai_confidence >= self.exit_min_ai_conf:
            print(f"[LONG_EXIT] AI SIGNAL triggered: AI=SELL conf={ai_confidence:.0f} >= {self.exit_min_ai_conf:.0f}")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.SIGNAL,
                reason_str=f"ai_signal (AI=SELL conf={ai_confidence:.0f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=entry_price,
                current_price=current_price,
                profit_pct=profit_pct,
                hold_minutes=hold_minutes,
            )

        # 6. TP (익절)
        if self.tp_pct and profit_pct >= self.tp_pct:
            print(f"[LONG_EXIT] TP triggered: {profit_pct*100:.2f}% >= {self.tp_pct*100:.1f}%")
            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.TP,
                reason_str=f"take_profit ({profit_pct*100:.2f}% >= {self.tp_pct*100:.1f}%)",
                symbol=symbol,
                quantity=quantity,
                entry_price=entry_price,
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

        # Dynamic Regime 정보
        regime_info = self._regime_manager.get_info()
        current_regime = regime_info.get("current_regime", "STANDARD")
        last_volatility = regime_info.get("last_volatility", 0) * 100

        print("\n" + "=" * 50)
        print("[LONG TRACK STATUS]")
        print("=" * 50)
        print(f"  enabled: {self.enabled}")
        print(f"  symbols: {self.symbols}")
        print(f"  order_krw: {self.order_krw:,.0f}")
        print(f"  rsi_threshold(1D): {self.rsi_threshold}")
        print(f"  cooldown_hours: {self.cooldown_hours}")

        # Dynamic Regime 상태
        print(f"  [REGIME] mode: {current_regime} | volatility: {last_volatility:.2f}%")

        # P1-596: 청산 조건
        tp_str = f"{self.tp_pct*100:.0f}%" if self.tp_pct else "OFF"
        sl_str = f"{self.sl_pct*100:.0f}%" if self.sl_pct else "OFF"
        trail_str = f"on={self.trail_on_pct*100:.0f}%/off={self.trail_off_pct*100:.0f}%" if self.trail_on_pct and self.trail_off_pct else "OFF"
        max_hold_str = f"{self.max_hold_minutes}m" if self.max_hold_minutes else "OFF"
        print(f"  exit: TP={tp_str} SL={sl_str} Trail={trail_str} MaxHold={max_hold_str}")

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

        # P1-596: 포지션 상태
        state = long_position_state.load_position()
        if state:
            print(f"  포지션: OPEN symbol={state.get('symbol')} qty={state.get('quantity', 0):.8f}")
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
