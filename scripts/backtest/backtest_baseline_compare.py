# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_baseline_compare.py

"""
Baseline 비교 백테스트 (Phase 1.2 vs 2.2 vs 3B)

목적:
- 동일 기간(2025-11-10 ~ 2026-02-02)에서 전략만 바꿔 비교
- "기간 차이"가 아닌 "전략 효과"만 검증
- 상세 로그 + 구조 지표 중심 분석

비교 지표 (총손익보다 중요):
- Profit Factor
- R:R (손익비)
- SL 평균 손실폭
- TIMEOUT 비중 + TIMEOUT 평균 MFE
- LIMIT_TP 비중

사용법:
    python scripts/backtest_baseline_compare.py
    python scripts/backtest_baseline_compare.py --start 2025-12-01 --end 2026-01-15

출력:
    archive/backtest/results/baseline_compare_{timestamp}.txt
    logs/backtest_baseline_{timestamp}.log
"""

import os
import sys
import logging
import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from enum import Enum
import json

import pandas as pd
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# =============================================================================
# 디렉토리 설정
# =============================================================================
DATA_DIR = os.path.join(PROJECT_ROOT, "archive", "backtest")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "archive", "backtest", "results")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
os.makedirs(RESULTS_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# =============================================================================
# 공통 설정
# =============================================================================
INITIAL_CAPITAL = 10_000_000
RESERVE_RATIO = 0.30
SHORT_RATIO = 0.40
LONG_RATIO = 0.30

FEE_RATE = 0.0005
SLIPPAGE = 0.002

LONG_SYMBOLS = ["BTC", "ETH"]
SHORT_SYMBOLS = ["SOL", "SEI", "PEPE", "SUI", "AVAX",
                 "LINK", "NEAR", "APT", "OP", "POL",
                 "ADA", "BCH", "XLM", "TRX", "ETC"]

# 추세 필터 (공통)
TREND_FILTER_ENABLED = True
TREND_FILTER_CONFIRM_N = 2

# 거래량 필터 (공통)
VOLUME_FILTER_ENABLED = True
VOLUME_FILTER_MULTIPLIER = 1.5


# =============================================================================
# Phase별 설정 (비교 대상)
# =============================================================================

class PhaseConfig:
    """Phase별 설정"""

    @staticmethod
    def phase_1_2():
        """Phase 1.2: 고정 TP + BE/TRAIL"""
        return {
            "name": "Phase 1.2",
            "short_name": "p1.2",
            "description": "고정 TP 3% + BE/TRAIL",
            # SHORT 설정
            "short_rsi_threshold": 30,
            "short_tp_pct": 0.03,  # 고정 3%
            "short_sl_pct": 0.04,
            "short_max_hold_candles": 8,
            "short_extended_hold_candles": 16,
            # Phase 1.2 특화
            "short_trail_on_pct": 0.01,
            "short_trailing_pct": 0.015,
            "short_breakeven_guard_pct": 0.015,
            # 동적 TP OFF
            "dynamic_tp_enabled": False,
            # Phase 3 필터 OFF
            "phase3_rsi_reversal": False,
            "phase3_volume_increase": False,
        }

    @staticmethod
    def phase_2_2():
        """Phase 2.2: 동적 TP (ATR 기반) + 지정가 TP"""
        return {
            "name": "Phase 2.2",
            "short_name": "p2.2",
            "description": "동적 TP 2-8% (ATR 2.5x) + 지정가",
            # SHORT 설정
            "short_rsi_threshold": 30,
            "short_tp_pct": 0.03,  # 폴백
            "short_sl_pct": 0.03,  # 손절 축소
            "short_max_hold_candles": 8,
            "short_extended_hold_candles": 16,
            # Phase 1.2 기반
            "short_trail_on_pct": 0.01,
            "short_trailing_pct": 0.015,
            "short_breakeven_guard_pct": 0.015,
            # 동적 TP ON
            "dynamic_tp_enabled": True,
            "dynamic_tp_min_pct": 0.02,
            "dynamic_tp_max_pct": 0.08,
            "atr_period": 14,
            "atr_multiplier": 2.5,
            "trail_on_dynamic": True,
            # Phase 3 필터 OFF
            "phase3_rsi_reversal": False,
            "phase3_volume_increase": False,
        }

    @staticmethod
    def phase_3b():
        """Phase 3B: Phase 2.2 + RSI 반전 필터"""
        return {
            "name": "Phase 3B",
            "short_name": "p3b",
            "description": "Phase 2.2 + RSI 반전 필터",
            # SHORT 설정
            "short_rsi_threshold": 30,
            "short_tp_pct": 0.03,
            "short_sl_pct": 0.03,
            "short_max_hold_candles": 8,
            "short_extended_hold_candles": 16,
            # Phase 1.2 기반
            "short_trail_on_pct": 0.01,
            "short_trailing_pct": 0.015,
            "short_breakeven_guard_pct": 0.015,
            # 동적 TP ON
            "dynamic_tp_enabled": True,
            "dynamic_tp_min_pct": 0.02,
            "dynamic_tp_max_pct": 0.08,
            "atr_period": 14,
            "atr_multiplier": 2.5,
            "trail_on_dynamic": True,
            # Phase 3B 필터 ON
            "phase3_rsi_reversal": True,
            "phase3_rsi_tolerance": 0,
            "phase3_volume_increase": False,
        }


# =============================================================================
# 데이터 클래스
# =============================================================================

class TradeType(Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class ExitReason(Enum):
    TAKE_PROFIT = "TP"
    LIMIT_TP = "LIMIT_TP"
    STOP_LOSS = "SL"
    TIMEOUT = "TIMEOUT"
    TRAILING_STOP = "TRAIL"
    BREAKEVEN = "BE"
    STILL_HOLDING = "HOLDING"


@dataclass
class Position:
    symbol: str
    trade_type: TradeType
    entry_time: datetime
    entry_price: float
    quantity: float
    cost: float
    high_price: float = 0
    breakeven_guard_active: bool = False
    trailing_active: bool = False
    candles_held: int = 0
    dynamic_tp_pct: float = 0.03
    limit_tp_target: float = 0


@dataclass
class Trade:
    symbol: str
    trade_type: str
    entry_time: datetime
    entry_price: float
    exit_time: Optional[datetime]
    exit_price: Optional[float]
    quantity: float
    pnl: float
    pnl_pct: float
    exit_reason: str
    hold_minutes: float
    dynamic_tp_pct: float = 0
    mfe_pct: float = 0  # Maximum Favorable Excursion


@dataclass
class BacktestState:
    cash: float = INITIAL_CAPITAL
    reserve: float = INITIAL_CAPITAL * RESERVE_RATIO
    short_alloc: float = INITIAL_CAPITAL * SHORT_RATIO
    long_alloc: float = INITIAL_CAPITAL * LONG_RATIO

    short_position: Optional[Position] = None
    trades: List[Trade] = field(default_factory=list)

    # 통계
    trend_allow_count: int = 0
    trend_block_count: int = 0
    trend_state: str = "WARMUP"
    total_short_trades: int = 0
    short_wins: int = 0
    blocked_entries: int = 0
    volume_filtered: int = 0
    phase3_filtered: int = 0
    breakeven_guards: int = 0
    breakeven_exits: int = 0

    # Phase 2 통계
    limit_tp_fills: int = 0
    dynamic_tp_sum: float = 0
    dynamic_tp_count: int = 0


# =============================================================================
# 로거 설정
# =============================================================================

def setup_logger(log_file: str) -> logging.Logger:
    """상세 로거 설정"""
    logger = logging.getLogger("baseline_compare")
    logger.setLevel(logging.DEBUG)

    # 기존 핸들러 제거
    logger.handlers.clear()

    # 파일 핸들러 (상세)
    fh = logging.FileHandler(log_file, encoding='utf-8')
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        '%(asctime)s | %(levelname)-7s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    ))

    # 콘솔 핸들러 (요약)
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter('%(message)s'))

    logger.addHandler(fh)
    logger.addHandler(ch)

    return logger


# =============================================================================
# ATR / 동적 TP 계산
# =============================================================================

def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ATR 계산"""
    high = df['high']
    low = df['low']
    close = df['close']

    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))

    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(window=period).mean()

    return atr


def calculate_dynamic_tp_pct(df: pd.DataFrame, idx: int, entry_price: float, config: dict) -> float:
    """규칙 기반 동적 TP 계산"""
    if not config.get("dynamic_tp_enabled", False):
        return config.get("short_tp_pct", 0.03)

    atr_period = config.get("atr_period", 14)
    atr_multiplier = config.get("atr_multiplier", 2.5)
    min_pct = config.get("dynamic_tp_min_pct", 0.02)
    max_pct = config.get("dynamic_tp_max_pct", 0.08)

    start_idx = max(0, idx - atr_period)
    recent_df = df.iloc[start_idx:idx + 1]

    if len(recent_df) < 5:
        return min_pct

    atr = calculate_atr(recent_df, min(atr_period, len(recent_df)))

    if atr.empty or pd.isna(atr.iloc[-1]):
        return min_pct

    current_atr = atr.iloc[-1]
    atr_pct = current_atr / entry_price
    tp_pct = atr_pct * atr_multiplier
    tp_pct = max(min_pct, min(max_pct, tp_pct))

    return tp_pct


# =============================================================================
# 필터
# =============================================================================

def check_trend_filter(btc_df: pd.DataFrame, idx: int, state: BacktestState) -> bool:
    """BTC 추세 필터"""
    if not TREND_FILTER_ENABLED or idx < 60:
        return False if idx < 60 else True

    row = btc_df.iloc[idx]
    ma20 = row.get('ma20', 0)
    ma60 = row.get('ma60', 0)

    if pd.isna(ma20) or pd.isna(ma60) or ma20 == 0 or ma60 == 0:
        return False

    is_uptrend = ma20 >= ma60

    if is_uptrend:
        state.trend_allow_count += 1
        if state.trend_allow_count >= TREND_FILTER_CONFIRM_N:
            state.trend_state = "ALLOW"
            return True
        return state.trend_state == "ALLOW"
    else:
        state.trend_allow_count = 0
        state.trend_block_count += 1
        state.trend_state = "BLOCK"
        return False


def check_volume_filter(row: pd.Series) -> bool:
    """거래량 필터"""
    if not VOLUME_FILTER_ENABLED:
        return True

    volume = row.get('volume', 0)
    volume_ma = row.get('volume_ma20', 0)

    if pd.isna(volume) or pd.isna(volume_ma) or volume_ma == 0:
        return True

    return volume >= volume_ma * VOLUME_FILTER_MULTIPLIER


def check_phase3_filters(df: pd.DataFrame, idx: int, row: pd.Series, config: dict, state: BacktestState) -> bool:
    """Phase 3 진입 필터"""
    # RSI 반전 필터
    if config.get("phase3_rsi_reversal", False) and idx > 0:
        prev_rsi = df.iloc[idx - 1].get('rsi', 50)
        curr_rsi = row.get('rsi', 50)
        tolerance = config.get("phase3_rsi_tolerance", 0)

        if not pd.isna(prev_rsi) and curr_rsi <= prev_rsi - tolerance:
            state.phase3_filtered += 1
            return False

    # 거래량 증가 필터
    if config.get("phase3_volume_increase", False) and idx > 0:
        prev_volume = df.iloc[idx - 1].get('volume', 0)
        curr_volume = row.get('volume', 0)
        ratio = config.get("phase3_volume_increase_ratio", 1.2)

        if prev_volume > 0 and curr_volume < prev_volume * ratio:
            state.phase3_filtered += 1
            return False

    return True


# =============================================================================
# SHORT 청산 로직
# =============================================================================

def check_short_exit(position: Position, row: pd.Series, current_time: datetime,
                     state: BacktestState, config: dict, logger: logging.Logger) -> Tuple[bool, ExitReason, float, float]:
    """SHORT 청산 체크 (MFE 추적 포함)"""
    close_price = row["close"]
    high_price = row["high"]
    low_price = row["low"]

    pnl_at_high = (high_price - position.entry_price) / position.entry_price
    pnl_at_low = (low_price - position.entry_price) / position.entry_price
    pnl_at_close = (close_price - position.entry_price) / position.entry_price

    position.candles_held += 1

    # 고점 업데이트 (MFE 추적)
    if high_price > position.high_price:
        position.high_price = high_price

    # MFE 계산 (SHORT: 고점 대비 상승폭)
    mfe_pct = (position.high_price - position.entry_price) / position.entry_price

    sl_pct = config.get("short_sl_pct", 0.04)
    be_pct = config.get("short_breakeven_guard_pct", 0.015)
    trail_on_pct = config.get("short_trail_on_pct", 0.01)
    trailing_pct = config.get("short_trailing_pct", 0.015)
    max_candles = config.get("short_max_hold_candles", 8)
    extended_candles = config.get("short_extended_hold_candles", 16)

    # 동적 트레일링 시작점
    if config.get("trail_on_dynamic", False) and position.dynamic_tp_pct > 0:
        trail_on_pct = max(trail_on_pct, position.dynamic_tp_pct * 0.5)

    # 0. 지정가 TP 체결 체크 (최우선)
    if config.get("dynamic_tp_enabled", False) and position.limit_tp_target > 0:
        if high_price >= position.limit_tp_target:
            state.limit_tp_fills += 1
            logger.debug(f"    LIMIT_TP 체결: target={position.limit_tp_target:.0f}, high={high_price:.0f}")
            return True, ExitReason.LIMIT_TP, position.limit_tp_target, mfe_pct

    # 1. 손절
    if not position.breakeven_guard_active:
        if pnl_at_low <= -sl_pct:
            exit_price = position.entry_price * (1 - sl_pct)
            logger.debug(f"    SL 트리거: pnl_low={pnl_at_low*100:.2f}%")
            return True, ExitReason.STOP_LOSS, exit_price, mfe_pct

    # 2. 본절 가드 활성화
    if be_pct and pnl_at_high >= be_pct:
        if not position.breakeven_guard_active:
            position.breakeven_guard_active = True
            state.breakeven_guards += 1
            logger.debug(f"    BE 가드 활성화: pnl_high={pnl_at_high*100:.2f}%")

    # 3. 본절 가드 청산
    if position.breakeven_guard_active:
        if pnl_at_low <= 0:
            state.breakeven_exits += 1
            logger.debug(f"    BE 청산: pnl_low={pnl_at_low*100:.2f}%")
            return True, ExitReason.BREAKEVEN, position.entry_price, mfe_pct

    # 4. 트레일링 활성화
    if trail_on_pct and pnl_at_high >= trail_on_pct:
        if not position.trailing_active:
            position.trailing_active = True
            logger.debug(f"    TRAIL 활성화: pnl_high={pnl_at_high*100:.2f}%")

    # 5. 트레일링 스탑
    if position.trailing_active and trailing_pct and position.high_price > 0:
        trailing_stop_price = position.high_price * (1 - trailing_pct)
        if low_price <= trailing_stop_price:
            logger.debug(f"    TRAIL 청산: stop={trailing_stop_price:.0f}, low={low_price:.0f}")
            return True, ExitReason.TRAILING_STOP, trailing_stop_price, mfe_pct

    # 6. 타임아웃
    if position.candles_held >= max_candles:
        has_momentum = position.trailing_active or (high_price >= position.high_price * 0.999)

        if pnl_at_close <= 0:
            logger.debug(f"    TIMEOUT (손실): candles={position.candles_held}, pnl={pnl_at_close*100:.2f}%")
            return True, ExitReason.TIMEOUT, close_price, mfe_pct
        elif has_momentum:
            if position.candles_held >= extended_candles:
                logger.debug(f"    TIMEOUT (연장만료): candles={position.candles_held}")
                return True, ExitReason.TIMEOUT, close_price, mfe_pct
        else:
            logger.debug(f"    TIMEOUT (모멘텀 없음): candles={position.candles_held}")
            return True, ExitReason.TIMEOUT, close_price, mfe_pct

    return False, ExitReason.STILL_HOLDING, close_price, mfe_pct


# =============================================================================
# 거래 실행
# =============================================================================

def execute_buy_short(state: BacktestState, symbol: str, df: pd.DataFrame,
                      idx: int, price: float, current_time: datetime,
                      allocation: float, config: dict, logger: logging.Logger) -> Optional[Position]:
    """SHORT 매수"""
    actual_price = price * (1 + SLIPPAGE)
    fee = allocation * FEE_RATE
    net_amount = allocation - fee
    quantity = net_amount / actual_price

    # 동적 TP 계산
    dynamic_tp_pct = calculate_dynamic_tp_pct(df, idx, actual_price, config)
    limit_tp_target = actual_price * (1 + dynamic_tp_pct) if config.get("dynamic_tp_enabled", False) else 0

    state.dynamic_tp_sum += dynamic_tp_pct
    state.dynamic_tp_count += 1

    logger.debug(f"  진입: {symbol} @ {actual_price:.0f}, tp={dynamic_tp_pct*100:.2f}%, target={limit_tp_target:.0f}")

    return Position(
        symbol=symbol,
        trade_type=TradeType.SHORT,
        entry_time=current_time,
        entry_price=actual_price,
        quantity=quantity,
        cost=allocation,
        high_price=actual_price,
        dynamic_tp_pct=dynamic_tp_pct,
        limit_tp_target=limit_tp_target
    )


def execute_sell(state: BacktestState, position: Position, price: float,
                 current_time: datetime, exit_reason: ExitReason, mfe_pct: float,
                 logger: logging.Logger) -> Trade:
    """매도"""
    actual_price = price * (1 - SLIPPAGE)
    gross_amount = position.quantity * actual_price
    fee = gross_amount * FEE_RATE
    net_amount = gross_amount - fee

    pnl = net_amount - position.cost
    pnl_pct = pnl / position.cost
    hold_minutes = (current_time - position.entry_time).total_seconds() / 60

    trade = Trade(
        symbol=position.symbol,
        trade_type=position.trade_type.value,
        entry_time=position.entry_time,
        entry_price=position.entry_price,
        exit_time=current_time,
        exit_price=actual_price,
        quantity=position.quantity,
        pnl=pnl,
        pnl_pct=pnl_pct,
        exit_reason=exit_reason.value,
        hold_minutes=hold_minutes,
        dynamic_tp_pct=position.dynamic_tp_pct,
        mfe_pct=mfe_pct
    )

    state.short_alloc += net_amount
    state.total_short_trades += 1
    if pnl > 0:
        state.short_wins += 1

    state.trades.append(trade)

    logger.debug(f"  청산: {exit_reason.value} @ {actual_price:.0f}, PnL={pnl:+,.0f} ({pnl_pct*100:+.2f}%), MFE={mfe_pct*100:.2f}%")

    return trade


# =============================================================================
# 데이터 로드
# =============================================================================

def load_data(start_date: Optional[datetime], end_date: Optional[datetime],
              logger: logging.Logger, use_12mo: bool = False) -> Dict[str, pd.DataFrame]:
    """30분봉 데이터 로드 (기간 필터 적용)"""
    data = {}
    all_symbols = LONG_SYMBOLS + SHORT_SYMBOLS

    logger.info(f"데이터 로드 중...")
    logger.info(f"  데이터 소스: {'12개월 데이터' if use_12mo else '기본 3개월 데이터'}")
    if start_date:
        logger.info(f"  필터 기간: {start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d') if end_date else 'now'}")

    for symbol in all_symbols:
        # 12mo 데이터 우선, 없으면 기본 데이터
        if use_12mo:
            filepath = os.path.join(DATA_DIR, f"{symbol}_30m_12mo.csv")
            if not os.path.exists(filepath):
                filepath = os.path.join(DATA_DIR, f"{symbol}_30m.csv")
        else:
            filepath = os.path.join(DATA_DIR, f"{symbol}_30m.csv")

        if os.path.exists(filepath):
            df = pd.read_csv(filepath, index_col=0, parse_dates=True)
            df = df.sort_index()

            # 기간 필터 적용
            if start_date:
                df = df[df.index >= start_date]
            if end_date:
                df = df[df.index <= end_date]

            data[symbol] = df
            logger.debug(f"  {symbol}: {len(df)} rows")
        else:
            logger.warning(f"  {symbol}: 파일 없음")

    return data


# =============================================================================
# 백테스트 실행
# =============================================================================

def run_backtest(config: dict, data: Dict[str, pd.DataFrame],
                 logger: logging.Logger) -> BacktestState:
    """단일 Phase 백테스트"""
    phase_name = config["name"]

    logger.info(f"")
    logger.info(f"{'='*70}")
    logger.info(f"  {phase_name} 백테스트 시작")
    logger.info(f"{'='*70}")
    logger.info(f"  설정: {config['description']}")
    logger.info(f"  동적 TP: {'ON' if config.get('dynamic_tp_enabled') else 'OFF'}")
    logger.info(f"  Phase3 RSI 필터: {'ON' if config.get('phase3_rsi_reversal') else 'OFF'}")

    if "BTC" not in data:
        logger.error("BTC 데이터 없음")
        return None

    btc_df = data["BTC"]
    state = BacktestState()

    logger.info(f"  기간: {btc_df.index[0]} ~ {btc_df.index[-1]}")
    logger.info(f"  BTC 봉 수: {len(btc_df)}")

    for idx in range(len(btc_df)):
        current_time = btc_df.index[idx]

        # 추세 필터
        trend_ok = check_trend_filter(btc_df, idx, state)

        # SHORT 청산 체크
        if state.short_position:
            symbol = state.short_position.symbol
            if symbol in data:
                symbol_df = data[symbol]
                if current_time in symbol_df.index:
                    row = symbol_df.loc[current_time]
                    should_exit, reason, exit_price, mfe_pct = check_short_exit(
                        state.short_position, row, current_time, state, config, logger
                    )
                    if should_exit:
                        execute_sell(state, state.short_position, exit_price,
                                     current_time, reason, mfe_pct, logger)
                        state.short_position = None

        # SHORT 진입 체크
        if not state.short_position and trend_ok:
            for symbol in SHORT_SYMBOLS:
                if symbol not in data:
                    continue

                symbol_df = data[symbol]
                if current_time not in symbol_df.index:
                    continue

                row = symbol_df.loc[current_time]
                rsi = row.get('rsi', 50)

                if pd.isna(rsi) or rsi > config.get("short_rsi_threshold", 30):
                    continue

                if not check_volume_filter(row):
                    state.volume_filtered += 1
                    continue

                # Phase 3 필터
                sym_idx = symbol_df.index.get_loc(current_time)
                if not check_phase3_filters(symbol_df, sym_idx, row, config, state):
                    continue

                # 진입
                entry_price = row['close']
                allocation = min(state.short_alloc * 0.2, state.short_alloc)

                if allocation < 10000:
                    continue

                state.short_alloc -= allocation
                position = execute_buy_short(
                    state, symbol, symbol_df, sym_idx,
                    entry_price, current_time, allocation, config, logger
                )
                state.short_position = position
                break

    logger.info(f"  {phase_name} 완료: {state.total_short_trades}건 거래")

    return state


# =============================================================================
# 결과 분석
# =============================================================================

def analyze_results(state: BacktestState, config: dict, logger: logging.Logger) -> dict:
    """구조 지표 분석"""
    phase_name = config["name"]
    short_trades = [t for t in state.trades if t.trade_type == "SHORT"]

    if not short_trades:
        logger.warning(f"  {phase_name}: SHORT 거래 없음")
        return {}

    # 기본 통계
    total_pnl = sum(t.pnl for t in short_trades)
    win_trades = [t for t in short_trades if t.pnl > 0]
    loss_trades = [t for t in short_trades if t.pnl < 0]
    win_rate = len(win_trades) / len(short_trades) * 100

    # 청산 사유 분석
    exit_reasons = {}
    for t in short_trades:
        exit_reasons[t.exit_reason] = exit_reasons.get(t.exit_reason, 0) + 1

    # Profit Factor
    total_wins = sum(t.pnl for t in win_trades) if win_trades else 0
    total_losses = abs(sum(t.pnl for t in loss_trades)) if loss_trades else 1
    profit_factor = total_wins / total_losses if total_losses > 0 else 0

    # R:R (손익비)
    avg_win_pct = sum(t.pnl_pct for t in win_trades) / len(win_trades) * 100 if win_trades else 0
    avg_loss_pct = abs(sum(t.pnl_pct for t in loss_trades) / len(loss_trades) * 100) if loss_trades else 1
    rr_ratio = avg_win_pct / avg_loss_pct if avg_loss_pct > 0 else 0

    # SL 평균 손실폭
    sl_trades = [t for t in short_trades if t.exit_reason == "SL"]
    sl_avg_loss = abs(sum(t.pnl_pct for t in sl_trades) / len(sl_trades) * 100) if sl_trades else 0

    # TIMEOUT 분석
    timeout_trades = [t for t in short_trades if t.exit_reason == "TIMEOUT"]
    timeout_pct = len(timeout_trades) / len(short_trades) * 100 if short_trades else 0
    timeout_avg_pnl = sum(t.pnl_pct for t in timeout_trades) / len(timeout_trades) * 100 if timeout_trades else 0
    timeout_avg_mfe = sum(t.mfe_pct for t in timeout_trades) / len(timeout_trades) * 100 if timeout_trades else 0

    # LIMIT_TP 비중
    limit_tp_count = exit_reasons.get("LIMIT_TP", 0)
    limit_tp_pct = limit_tp_count / len(short_trades) * 100 if short_trades else 0

    # 평균 동적 TP
    avg_dynamic_tp = state.dynamic_tp_sum / state.dynamic_tp_count * 100 if state.dynamic_tp_count > 0 else 0

    # MFE 분포
    all_mfe = [t.mfe_pct * 100 for t in short_trades]
    mfe_avg = sum(all_mfe) / len(all_mfe) if all_mfe else 0
    mfe_median = sorted(all_mfe)[len(all_mfe) // 2] if all_mfe else 0

    result = {
        "phase": phase_name,
        "trades": len(short_trades),
        "wins": len(win_trades),
        "losses": len(loss_trades),
        "win_rate": win_rate,
        "total_pnl": total_pnl,
        "profit_factor": profit_factor,
        "rr_ratio": rr_ratio,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "sl_avg_loss": sl_avg_loss,
        "timeout_pct": timeout_pct,
        "timeout_avg_pnl": timeout_avg_pnl,
        "timeout_avg_mfe": timeout_avg_mfe,
        "limit_tp_pct": limit_tp_pct,
        "avg_dynamic_tp": avg_dynamic_tp,
        "mfe_avg": mfe_avg,
        "mfe_median": mfe_median,
        "exit_reasons": exit_reasons,
        "phase3_filtered": state.phase3_filtered,
        "breakeven_guards": state.breakeven_guards,
        "breakeven_exits": state.breakeven_exits,
    }

    return result


def print_comparison(results: List[dict], logger: logging.Logger):
    """비교 결과 출력"""
    logger.info("")
    logger.info("=" * 90)
    logger.info("  BASELINE 비교 결과 (구조 지표 중심)")
    logger.info("=" * 90)

    # 헤더
    logger.info("")
    logger.info(f"{'지표':<20} | {'Phase 1.2':>12} | {'Phase 2.2':>12} | {'Phase 3B':>12}")
    logger.info("-" * 70)

    metrics = [
        ("거래 수", "trades", "{:>12}"),
        ("승률 (%)", "win_rate", "{:>12.1f}"),
        ("총손익 (원)", "total_pnl", "{:>+12,.0f}"),
        ("─" * 15, None, None),
        ("Profit Factor", "profit_factor", "{:>12.2f}"),
        ("R:R (손익비)", "rr_ratio", "{:>12.2f}"),
        ("평균 수익 (%)", "avg_win_pct", "{:>+12.2f}"),
        ("평균 손실 (%)", "avg_loss_pct", "{:>12.2f}"),
        ("SL 평균 손실 (%)", "sl_avg_loss", "{:>12.2f}"),
        ("─" * 15, None, None),
        ("TIMEOUT 비중 (%)", "timeout_pct", "{:>12.1f}"),
        ("TIMEOUT 평균 PnL (%)", "timeout_avg_pnl", "{:>+12.2f}"),
        ("TIMEOUT 평균 MFE (%)", "timeout_avg_mfe", "{:>12.2f}"),
        ("─" * 15, None, None),
        ("LIMIT_TP 비중 (%)", "limit_tp_pct", "{:>12.1f}"),
        ("평균 동적 TP (%)", "avg_dynamic_tp", "{:>12.2f}"),
        ("─" * 15, None, None),
        ("MFE 평균 (%)", "mfe_avg", "{:>12.2f}"),
        ("MFE 중앙값 (%)", "mfe_median", "{:>12.2f}"),
        ("Phase3 필터 차단", "phase3_filtered", "{:>12}"),
    ]

    for label, key, fmt in metrics:
        if key is None:
            logger.info(f"{label}")
            continue

        values = []
        for r in results:
            if r and key in r:
                values.append(fmt.format(r[key]))
            else:
                values.append("N/A".rjust(12))

        logger.info(f"{label:<20} | {' | '.join(values)}")

    # 청산 사유 비교
    logger.info("")
    logger.info("-" * 70)
    logger.info("청산 사유 분포:")
    logger.info("")

    all_reasons = set()
    for r in results:
        if r and "exit_reasons" in r:
            all_reasons.update(r["exit_reasons"].keys())

    for reason in sorted(all_reasons):
        values = []
        for r in results:
            if r and "exit_reasons" in r:
                count = r["exit_reasons"].get(reason, 0)
                total = r.get("trades", 1)
                pct = count / total * 100 if total > 0 else 0
                values.append(f"{count:>3} ({pct:>5.1f}%)")
            else:
                values.append("N/A".rjust(12))
        logger.info(f"  {reason:<10}: {' | '.join(values)}")


def analyze_timeout(trades: List[Trade], logger: logging.Logger):
    """TIMEOUT 분해 분석"""
    timeout_trades = [t for t in trades if t.exit_reason == "TIMEOUT"]

    if not timeout_trades:
        return

    logger.info("")
    logger.info("=" * 70)
    logger.info("  TIMEOUT 분해 분석 (Phase 4 준비)")
    logger.info("=" * 70)

    # MFE 기준 분류
    bad_entry = [t for t in timeout_trades if t.mfe_pct < 0.005]  # MFE < 0.5%
    partial = [t for t in timeout_trades if 0.005 <= t.mfe_pct < 0.015]  # 0.5% ~ 1.5%
    miss_by_time = [t for t in timeout_trades if t.mfe_pct >= 0.015]  # MFE >= 1.5%

    logger.info(f"  총 TIMEOUT: {len(timeout_trades)}건")
    logger.info("")
    logger.info(f"  BAD_ENTRY (MFE < 0.5%):     {len(bad_entry):>3}건 ({len(bad_entry)/len(timeout_trades)*100:>5.1f}%)")
    logger.info(f"  PARTIAL (0.5% <= MFE < 1.5%): {len(partial):>3}건 ({len(partial)/len(timeout_trades)*100:>5.1f}%)")
    logger.info(f"  MISS_BY_TIME (MFE >= 1.5%): {len(miss_by_time):>3}건 ({len(miss_by_time)/len(timeout_trades)*100:>5.1f}%)")

    # BAD_ENTRY 평균 손실
    if bad_entry:
        avg_loss = sum(t.pnl_pct for t in bad_entry) / len(bad_entry) * 100
        logger.info(f"  BAD_ENTRY 평균 손실: {avg_loss:+.2f}%")

    # MISS_BY_TIME 분석 (아깝게 놓친 것들)
    if miss_by_time:
        avg_mfe = sum(t.mfe_pct for t in miss_by_time) / len(miss_by_time) * 100
        avg_pnl = sum(t.pnl_pct for t in miss_by_time) / len(miss_by_time) * 100
        logger.info(f"  MISS_BY_TIME 평균 MFE: {avg_mfe:.2f}%, 평균 PnL: {avg_pnl:+.2f}%")

    logger.info("")

    return {
        "total": len(timeout_trades),
        "bad_entry": len(bad_entry),
        "partial": len(partial),
        "miss_by_time": len(miss_by_time),
        "bad_entry_pct": len(bad_entry) / len(timeout_trades) * 100 if timeout_trades else 0,
    }


def save_trades_csv(trades: List[Trade], phase_name: str, timestamp: str, logger: logging.Logger):
    """거래별 CSV 저장"""
    if not trades:
        return

    import pandas as pd

    df = pd.DataFrame([{
        'symbol': t.symbol,
        'entry_time': t.entry_time,
        'exit_time': t.exit_time,
        'entry_price': t.entry_price,
        'exit_price': t.exit_price,
        'pnl': t.pnl,
        'pnl_pct': t.pnl_pct,
        'exit_reason': t.exit_reason,
        'hold_minutes': t.hold_minutes,
        'dynamic_tp_pct': t.dynamic_tp_pct,
        'mfe_pct': t.mfe_pct,
    } for t in trades])

    short_name = phase_name.lower().replace(" ", "_").replace(".", "")
    csv_path = os.path.join(RESULTS_DIR, f"trades_{short_name}_{timestamp}.csv")
    df.to_csv(csv_path, index=False)
    logger.info(f"  거래 CSV: {csv_path}")


def save_results(results: List[dict], timestamp: str, logger: logging.Logger):
    """결과 저장"""
    # TXT 저장
    txt_path = os.path.join(RESULTS_DIR, f"baseline_compare_{timestamp}.txt")

    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write("=" * 90 + "\n")
        f.write("  BASELINE 비교 결과\n")
        f.write(f"  생성: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("=" * 90 + "\n\n")

        for r in results:
            if not r:
                continue
            f.write(f"\n[{r['phase']}]\n")
            f.write("-" * 40 + "\n")
            for k, v in r.items():
                if k != "exit_reasons":
                    f.write(f"  {k}: {v}\n")
            f.write(f"  exit_reasons: {r.get('exit_reasons', {})}\n")

    logger.info(f"")
    logger.info(f"결과 저장: {txt_path}")

    # JSON 저장
    json_path = os.path.join(RESULTS_DIR, f"baseline_compare_{timestamp}.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, default=str)

    logger.info(f"JSON 저장: {json_path}")


# =============================================================================
# 메인
# =============================================================================

def main():
    global SHORT_SYMBOLS  # 심볼 제외용

    parser = argparse.ArgumentParser(description="Baseline 비교 백테스트")
    parser.add_argument("--start", type=str, help="시작일 (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, help="종료일 (YYYY-MM-DD)")
    parser.add_argument("--use-12mo", action="store_true", help="12개월 데이터 사용")
    parser.add_argument("--exclude", type=str, help="제외할 심볼 (쉼표 구분, 예: BCH,TRX)")
    args = parser.parse_args()

    # 심볼 제외 처리
    if args.exclude:
        exclude_list = [s.strip().upper() for s in args.exclude.split(",")]
        original_count = len(SHORT_SYMBOLS)
        SHORT_SYMBOLS = [s for s in SHORT_SYMBOLS if s not in exclude_list]
        print(f"심볼 제외: {exclude_list} ({original_count} → {len(SHORT_SYMBOLS)}개)")

    # 날짜 파싱
    start_date = datetime.strptime(args.start, "%Y-%m-%d") if args.start else None
    end_date = datetime.strptime(args.end, "%Y-%m-%d") if args.end else None

    # 로거 설정
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    data_suffix = "12mo" if args.use_12mo else "3mo"
    log_file = os.path.join(LOG_DIR, f"backtest_baseline_{data_suffix}_{timestamp}.log")
    logger = setup_logger(log_file)

    logger.info("")
    logger.info("=" * 70)
    logger.info("  BASELINE 비교 백테스트")
    logger.info("  Phase 1.2 vs Phase 2.2 vs Phase 3B")
    logger.info(f"  데이터: {'12개월' if args.use_12mo else '3개월'}")
    logger.info("=" * 70)
    logger.info(f"  시작: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"  로그: {log_file}")
    logger.info("")

    # 데이터 로드
    data = load_data(start_date, end_date, logger, use_12mo=args.use_12mo)

    if "BTC" not in data:
        logger.error("BTC 데이터 없음, 종료")
        return 1

    # Phase별 백테스트 실행
    configs = [
        PhaseConfig.phase_1_2(),
        PhaseConfig.phase_2_2(),
        PhaseConfig.phase_3b(),
    ]

    results = []
    all_states = []
    for config in configs:
        state = run_backtest(config, data, logger)
        all_states.append(state)
        if state:
            result = analyze_results(state, config, logger)
            results.append(result)
        else:
            results.append(None)

    # 비교 출력
    print_comparison(results, logger)

    # Phase 3B TIMEOUT 분해 분석
    if all_states[2]:  # Phase 3B
        p3b_trades = [t for t in all_states[2].trades if t.trade_type == "SHORT"]
        analyze_timeout(p3b_trades, logger)
        save_trades_csv(p3b_trades, "phase_3b", f"{data_suffix}_{timestamp}", logger)

    # 저장
    save_results(results, f"{data_suffix}_{timestamp}", logger)

    logger.info("")
    logger.info(f"완료: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"로그: {log_file}")
    logger.info("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(main())
