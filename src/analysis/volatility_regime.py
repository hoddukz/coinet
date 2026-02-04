# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/analysis/volatility_regime.py

"""
Dynamic Market Regime Manager

시장 변동성에 따라 설정값을 자동으로 조정하는 시스템.
횡보장(Low Volatility)에서 거래가 멈추는 문제를 해결.

모드:
- SCALPING: 변동성 낮음 (횡보장) → 진입 장벽 낮춤, TP 짧게
- STANDARD: 일반적인 변동성 → 기존 설정 유지
- DEFENSE: 변동성 높음 (급등락장) → 진입 장벽 높임, 보수적 운영

환경변수:
    VOLATILITY_REGIME_ENABLED: 활성화 여부 (기본: true)
    VOLATILITY_SCALPING_THRESHOLD: SCALPING 모드 진입 기준 (기본: 0.015 = 1.5%)
    VOLATILITY_DEFENSE_THRESHOLD: DEFENSE 모드 진입 기준 (기본: 0.04 = 4%)
    VOLATILITY_LOOKBACK_CANDLES: 변동성 계산 봉 수 (기본: 24)

사용법:
    from src.analysis.volatility_regime import get_regime_manager

    manager = get_regime_manager()
    config = manager.get_current_config(df)
    # config["rsi_buy_threshold"], config["min_confidence"] 등 사용
"""

import os
import json
from enum import Enum
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Dict, Optional, Any
from pathlib import Path

import pandas as pd
import numpy as np

# KST 타임존
KST = timezone(timedelta(hours=9))

# 상태 저장 경로
REGIME_STATE_DIR = Path("archive/state")


class VolatilityRegime(Enum):
    """시장 변동성 레짐"""
    SCALPING = "SCALPING"   # 횡보장 (저변동성)
    STANDARD = "STANDARD"   # 일반장
    DEFENSE = "DEFENSE"     # 급등락장 (고변동성)


@dataclass
class RegimeConfig:
    """레짐별 동적 설정값"""
    # 진입 조건
    rsi_buy_threshold: float      # RSI 매수 임계값
    min_confidence: float         # AI 최소 확신도
    min_volatility_pct: float     # 최소 변동성 (Phase 3C용)

    # 청산 조건
    tp_pct: float                 # 익절 퍼센트
    sl_pct: float                 # 손절 퍼센트
    trail_on_pct: float           # 트레일링 활성화 퍼센트
    trail_off_pct: float          # 트레일링 청산 퍼센트
    max_hold_minutes: int         # 최대 보유 시간

    # 필터 설정
    phase3c_enabled: bool         # Phase 3C BAD_ENTRY 필터 활성화
    trend_filter_strict: bool     # 추세 필터 엄격 모드
    filter_skip: bool = False     # 저변동성 필터 스킵 (SCALPING 모드용)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rsi_buy_threshold": self.rsi_buy_threshold,
            "min_confidence": self.min_confidence,
            "min_volatility_pct": self.min_volatility_pct,
            "tp_pct": self.tp_pct,
            "sl_pct": self.sl_pct,
            "trail_on_pct": self.trail_on_pct,
            "trail_off_pct": self.trail_off_pct,
            "max_hold_minutes": self.max_hold_minutes,
            "phase3c_enabled": self.phase3c_enabled,
            "trend_filter_strict": self.trend_filter_strict,
            "filter_skip": self.filter_skip,
        }


# 레짐별 기본 설정값
REGIME_CONFIGS = {
    VolatilityRegime.SCALPING: RegimeConfig(
        # 횡보장: 진입 장벽 낮춤 (적극적 진입)
        rsi_buy_threshold=45,     # RSI 45까지 허용 (기존 35)
        min_confidence=50,         # 확신도 50%로 완화 (기존 70)
        min_volatility_pct=0.5,    # 최소 변동성 0.5%로 완화 (기존 2.0)
        # 횡보장: TP 짧게, SL 유지
        tp_pct=0.015,             # 1.5% 익절 (기존 5%)
        sl_pct=0.02,              # 2% 손절
        trail_on_pct=0.01,        # 1%에서 트레일링 (기존 2%)
        trail_off_pct=0.005,      # 0.5% 하락 시 청산 (기존 1%)
        max_hold_minutes=60,      # 1시간 최대 보유 (기존 4시간)
        # 횡보장: 필터 완화 (저변동성 필터 스킵)
        phase3c_enabled=False,    # Phase 3C 필터 비활성화
        trend_filter_strict=False,
        filter_skip=True,         # 저변동성 필터 무시
    ),
    VolatilityRegime.STANDARD: RegimeConfig(
        # 일반장: 기존 설정 유지
        rsi_buy_threshold=35,
        min_confidence=70,
        min_volatility_pct=2.0,
        tp_pct=0.05,
        sl_pct=0.02,
        trail_on_pct=0.02,
        trail_off_pct=0.01,
        max_hold_minutes=240,
        phase3c_enabled=True,
        trend_filter_strict=True,
        filter_skip=False,
    ),
    VolatilityRegime.DEFENSE: RegimeConfig(
        # 급등락장: 진입 장벽 높임 (자본 보존 우선)
        rsi_buy_threshold=25,     # RSI 25 이하만 (기존 35)
        min_confidence=80,         # 확신도 80% 이상 (기존 70)
        min_volatility_pct=2.0,
        # 급등락장: TP/SL 넓힘
        tp_pct=0.05,              # 5% 익절
        sl_pct=0.02,              # 2% 손절
        trail_on_pct=0.03,        # 3%에서 트레일링 (기존 2%)
        trail_off_pct=0.015,      # 1.5% 하락 시 청산 (기존 1%)
        max_hold_minutes=360,     # 6시간 최대 보유 (기존 4시간)
        # 급등락장: 필터 강화
        phase3c_enabled=True,
        trend_filter_strict=True,
        filter_skip=False,
    ),
}


class MarketRegimeManager:
    """
    시장 변동성 기반 레짐 관리자

    OHLCV 데이터를 분석하여 현재 시장 상태를 3단계로 분류하고,
    각 모드에 맞는 설정값을 반환한다.
    """

    def __init__(self):
        # 환경변수 로드
        self.enabled = os.getenv("VOLATILITY_REGIME_ENABLED", "true").lower() == "true"
        self.scalping_threshold = self._parse_float("VOLATILITY_SCALPING_THRESHOLD", 0.015)
        self.defense_threshold = self._parse_float("VOLATILITY_DEFENSE_THRESHOLD", 0.04)
        self.lookback_candles = self._parse_int("VOLATILITY_LOOKBACK_CANDLES", 24)

        # 상태 저장 경로
        self._state_file = REGIME_STATE_DIR / "volatility_regime.json"

        # 현재 상태
        self._current_regime = VolatilityRegime.STANDARD
        self._last_volatility = 0.0
        self._last_update = None
        self._regime_changed = False

        # 상태 로드
        self._load_state()

        print(
            f"[VOLATILITY_REGIME] initialized enabled={self.enabled} "
            f"scalping<{self.scalping_threshold*100:.1f}% "
            f"defense>{self.defense_threshold*100:.1f}% "
            f"lookback={self.lookback_candles}"
        )

    def _parse_float(self, key: str, default: float) -> float:
        """환경변수 float 파싱"""
        try:
            return float(os.getenv(key, str(default)))
        except ValueError:
            print(f"[VOLATILITY_REGIME][WARN] {key} parse failed, using default={default}")
            return default

    def _parse_int(self, key: str, default: int) -> int:
        """환경변수 int 파싱"""
        try:
            return int(os.getenv(key, str(default)))
        except ValueError:
            print(f"[VOLATILITY_REGIME][WARN] {key} parse failed, using default={default}")
            return default

    def calculate_volatility(self, df: pd.DataFrame) -> float:
        """
        변동성 계산: (High - Low) / Close 평균

        Args:
            df: OHLCV DataFrame (columns: open, high, low, close, volume)

        Returns:
            float: 평균 변동성 (예: 0.025 = 2.5%)

        Note:
            에러 발생 시 높은 변동성(DEFENSE) 반환 → 안전 모드로 동작
        """
        try:
            if df is None or len(df) < self.lookback_candles:
                # 데이터 부족 시 DEFENSE 모드로 (안전하게)
                print(f"[VOLATILITY_REGIME][WARN] insufficient data, fallback to DEFENSE")
                return self.defense_threshold + 0.01  # DEFENSE로 가도록

            # 최근 N개 캔들
            recent = df.tail(self.lookback_candles).copy()

            # (High - Low) / Close
            recent['range_pct'] = (recent['high'] - recent['low']) / recent['close']

            # 평균 변동성
            volatility = recent['range_pct'].mean()

            if np.isnan(volatility) or volatility < 0:
                print(f"[VOLATILITY_REGIME][WARN] invalid volatility={volatility}, fallback to DEFENSE")
                return self.defense_threshold + 0.01

            return volatility

        except Exception as e:
            print(f"[VOLATILITY_REGIME][ERROR] calculate_volatility failed: {e}, fallback to DEFENSE")
            return self.defense_threshold + 0.01  # 에러 시 DEFENSE

    def determine_regime(self, volatility: float) -> VolatilityRegime:
        """
        변동성 기반 레짐 결정

        Args:
            volatility: 평균 변동성 (0.0 ~ 1.0)

        Returns:
            VolatilityRegime: SCALPING, STANDARD, DEFENSE
        """
        if volatility < self.scalping_threshold:
            return VolatilityRegime.SCALPING
        elif volatility > self.defense_threshold:
            return VolatilityRegime.DEFENSE
        else:
            return VolatilityRegime.STANDARD

    def update_regime(self, df: pd.DataFrame) -> VolatilityRegime:
        """
        레짐 업데이트 (매 사이클 호출)

        Args:
            df: OHLCV DataFrame

        Returns:
            VolatilityRegime: 현재 레짐

        Note:
            에러 발생 시 DEFENSE 모드로 폴백 (안전장치)
        """
        try:
            if not self.enabled:
                return VolatilityRegime.STANDARD

            # 변동성 계산
            volatility = self.calculate_volatility(df)
            self._last_volatility = volatility

            # 레짐 결정
            new_regime = self.determine_regime(volatility)
        except Exception as e:
            print(f"[VOLATILITY_REGIME][ERROR] update_regime failed: {e}, fallback to DEFENSE")
            new_regime = VolatilityRegime.DEFENSE
            self._last_volatility = self.defense_threshold + 0.01

        # 레짐 변경 감지
        self._regime_changed = (new_regime != self._current_regime)
        old_regime = self._current_regime
        self._current_regime = new_regime
        self._last_update = datetime.now(KST).isoformat()

        # 레짐 변경 시 로그
        if self._regime_changed:
            print(
                f"[MARKET_CHANGE] Mode switched to {new_regime.value} "
                f"(Volatility: {self._last_volatility*100:.2f}%). Config updated. "
                f"(was: {old_regime.value})"
            )

        # 상태 저장
        self._save_state()

        return self._current_regime

    def get_current_config(self, df: pd.DataFrame = None) -> Dict[str, Any]:
        """
        현재 레짐에 맞는 설정값 반환

        Args:
            df: OHLCV DataFrame (있으면 레짐 재계산)

        Returns:
            dict: 동적 설정값

        Note:
            에러 발생 시 DEFENSE 설정 반환 (안전장치)
        """
        try:
            # df가 있으면 레짐 업데이트
            if df is not None:
                self.update_regime(df)

            # 현재 레짐의 설정 반환
            config = REGIME_CONFIGS[self._current_regime]

            return {
                "regime": self._current_regime.value,
                "volatility": self._last_volatility,
                "regime_changed": self._regime_changed,
                **config.to_dict(),
            }
        except Exception as e:
            print(f"[VOLATILITY_REGIME][ERROR] get_current_config failed: {e}, fallback to DEFENSE")
            # 에러 시 DEFENSE 설정 반환
            self._current_regime = VolatilityRegime.DEFENSE
            config = REGIME_CONFIGS[VolatilityRegime.DEFENSE]
            return {
                "regime": "DEFENSE",
                "volatility": self.defense_threshold + 0.01,
                "regime_changed": True,
                **config.to_dict(),
            }

    def get_regime(self) -> VolatilityRegime:
        """현재 레짐 반환"""
        return self._current_regime

    def get_volatility(self) -> float:
        """마지막 계산된 변동성 반환"""
        return self._last_volatility

    def is_scalping_mode(self) -> bool:
        """스캘핑 모드 여부"""
        return self._current_regime == VolatilityRegime.SCALPING

    def is_defense_mode(self) -> bool:
        """방어 모드 여부"""
        return self._current_regime == VolatilityRegime.DEFENSE

    def get_info(self) -> Dict[str, Any]:
        """상태 정보 반환"""
        return {
            "enabled": self.enabled,
            "current_regime": self._current_regime.value,
            "last_volatility": self._last_volatility,
            "last_update": self._last_update,
            "thresholds": {
                "scalping": self.scalping_threshold,
                "defense": self.defense_threshold,
            },
            "lookback_candles": self.lookback_candles,
        }

    def _load_state(self):
        """파일에서 상태 로드"""
        try:
            if self._state_file.exists():
                with open(self._state_file, "r") as f:
                    data = json.load(f)
                regime_str = data.get("current_regime", "STANDARD")
                self._current_regime = VolatilityRegime(regime_str)
                self._last_volatility = data.get("last_volatility", 0.0)
                self._last_update = data.get("last_update")
                print(f"[VOLATILITY_REGIME] state_loaded regime={regime_str} vol={self._last_volatility*100:.2f}%")
        except Exception as e:
            print(f"[VOLATILITY_REGIME] state_load_error: {e}")
            self._current_regime = VolatilityRegime.STANDARD

    def _save_state(self):
        """상태 저장"""
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "current_regime": self._current_regime.value,
                "last_volatility": self._last_volatility,
                "last_update": self._last_update,
            }
            with open(self._state_file, "w") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"[VOLATILITY_REGIME] state_save_error: {e}")


# ============================================
# 싱글톤 인스턴스
# ============================================

_regime_manager: Optional[MarketRegimeManager] = None


def get_regime_manager() -> MarketRegimeManager:
    """MarketRegimeManager 싱글톤 반환"""
    global _regime_manager
    if _regime_manager is None:
        _regime_manager = MarketRegimeManager()
    return _regime_manager


# ============================================
# CLI 테스트
# ============================================

if __name__ == "__main__":
    import pyupbit

    print("=" * 60)
    print("[VOLATILITY_REGIME] Testing Market Regime Manager")
    print("=" * 60)

    # BTC 4시간봉 데이터 가져오기
    df = pyupbit.get_ohlcv("KRW-BTC", interval="minute240", count=50)
    df = df.reset_index()
    df.columns = df.columns.str.lower()

    print(f"\n최근 데이터 {len(df)}개 봉 로드 완료")

    # 레짐 매니저 테스트
    manager = get_regime_manager()
    config = manager.get_current_config(df)

    print(f"\n현재 레짐: {config['regime']}")
    print(f"변동성: {config['volatility']*100:.2f}%")
    print(f"RSI 임계값: {config['rsi_buy_threshold']}")
    print(f"AI 최소 확신도: {config['min_confidence']}%")
    print(f"익절: {config['tp_pct']*100:.1f}%")
    print(f"손절: {config['sl_pct']*100:.1f}%")
    print(f"Phase3C 활성화: {config['phase3c_enabled']}")
    print("=" * 60)
