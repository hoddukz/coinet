# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_phase2.py

"""
Phase 3A (P1-622) 백테스트: 규칙 기반 동적 TP + 지정가 즉시 체결

목적: AI 없이 P1-622 구조 효과 검증
핵심:
  - ATR 2.5x 기반 동적 expected_gain_pct (2~8%)
  - 지정가 체결 시뮬레이션 (봉 high 터치 시 즉시 체결)
  - Phase 1.2 로직 포함 (본절 가드, 조기 트레일링, 모멘텀 타임아웃)
  - Phase 3A: 트레일링 시작점 목표가 연동 (Chop-out 방지)

비교 대상:
  - Phase 1.2 백테스트 (고정 TP 3%)
  - Phase 2 백테스트 (동적 TP 1~15%, ATR 1.5x)
  - Phase 3A 백테스트 (동적 TP 2~8%, ATR 2.5x)
"""

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from enum import Enum

import pandas as pd
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# =============================================================================
# 설정
# =============================================================================

INITIAL_CAPITAL = 10_000_000
RESERVE_RATIO = 0.30
SHORT_RATIO = 0.40
LONG_RATIO = 0.30

FEE_RATE = 0.0005
SLIPPAGE = 0.002

# 심볼
LONG_SYMBOLS = ["BTC", "ETH"]
SHORT_SYMBOLS = ["SOL", "SEI", "PEPE", "SUI", "AVAX",
                 "LINK", "NEAR", "APT", "OP", "POL",
                 "ADA", "BCH", "XLM", "TRX", "ETC"]

# 추세 필터
TREND_FILTER_ENABLED = True
TREND_FILTER_CONFIRM_N = 2

# LONG 설정
LONG_RSI_THRESHOLD = 35
LONG_RSI_CROSS_LEVEL = 36
LONG_RSI_ARM_TTL_HOURS = 24
LONG_TP_PCT = 0.20
LONG_SL_PCT = 0.12

# SHORT 설정 (Phase 1.2 + Phase 3A)
SHORT_RSI_THRESHOLD = 30
SHORT_SL_PCT = 0.03  # Phase 3A: 손절 축소 (4% → 3%)
SHORT_MAX_HOLD_CANDLES = 8
SHORT_EXTENDED_HOLD_CANDLES = 16

# Phase 1.2
SHORT_TRAIL_ON_PCT = 0.01
SHORT_TRAILING_PCT = 0.015
SHORT_BREAKEVEN_GUARD_PCT = 0.015

# Phase 3A (P1-622): 동적 TP 설정 (캘리브레이션 적용)
DYNAMIC_TP_ENABLED = True
DYNAMIC_TP_MIN_PCT = 0.02   # 최소 2% (수수료/슬리피지 흡수)
DYNAMIC_TP_MAX_PCT = 0.08   # 최대 8% (과대 예측 차단)
ATR_PERIOD = 14             # ATR 계산 기간
ATR_MULTIPLIER = 2.5        # ATR 배수 2.5x (노이즈 탈출, 단기 추세 구간)

# Phase 3A: 트레일링 시작점 동적 조정
TRAIL_ON_DYNAMIC = True     # 목표가 연동 트레일링

# 고정 TP (Phase 2 비활성화 시 사용)
SHORT_TP_PCT_FIXED = 0.03

# 거래량 필터
VOLUME_FILTER_ENABLED = True
VOLUME_FILTER_MULTIPLIER = 1.5

# Phase 3: 진입 필터 (TIMEOUT 감소 목표)
# 3A: 거래량 증가 필터 (직전 봉 대비 >= 1.2x)
PHASE3_VOLUME_INCREASE_ENABLED = False

PHASE3_VOLUME_INCREASE_RATIO = 1.2

# 3B: RSI 상승 전환 필터 (prev_rsi < curr_rsi)
PHASE3_RSI_REVERSAL_ENABLED = True
# 3B.1: RSI 완화 허용치 (0 = 엄격, 1 = 1포인트 하락까지 허용)
PHASE3_RSI_TOLERANCE = 0  # Phase 3B 원본 (엄격)

# 경로
DATA_DIR = os.path.join(PROJECT_ROOT, "archive", "backtest")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "archive", "backtest", "results")
os.makedirs(RESULTS_DIR, exist_ok=True)


# =============================================================================
# 데이터 클래스
# =============================================================================

class TradeType(Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class ExitReason(Enum):
    TAKE_PROFIT = "TP"
    LIMIT_TP = "LIMIT_TP"  # Phase 2: 지정가 익절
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
    # Phase 2
    dynamic_tp_pct: float = 0.03  # 동적 TP 비율
    limit_tp_target: float = 0    # 지정가 TP 목표가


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
    dynamic_tp_pct: float = 0  # Phase 2: 사용된 동적 TP


@dataclass
class BacktestState:
    cash: float = INITIAL_CAPITAL
    reserve: float = INITIAL_CAPITAL * RESERVE_RATIO
    short_alloc: float = INITIAL_CAPITAL * SHORT_RATIO
    long_alloc: float = INITIAL_CAPITAL * LONG_RATIO

    long_positions: Dict[str, Position] = field(default_factory=dict)
    short_position: Optional[Position] = None

    armed_symbols: Dict[str, datetime] = field(default_factory=dict)

    trend_allow_count: int = 0
    trend_block_count: int = 0
    trend_state: str = "WARMUP"

    trades: List[Trade] = field(default_factory=list)

    total_long_trades: int = 0
    total_short_trades: int = 0
    long_wins: int = 0
    short_wins: int = 0
    blocked_entries: int = 0
    volume_filtered: int = 0
    phase3_filtered: int = 0  # Phase 3 진입 필터 차단
    breakeven_guards: int = 0
    breakeven_exits: int = 0

    # Phase 2 통계
    limit_tp_fills: int = 0      # 지정가 익절 체결 수
    dynamic_tp_sum: float = 0    # 동적 TP 합계 (평균 계산용)
    dynamic_tp_count: int = 0    # 동적 TP 설정 횟수


# =============================================================================
# Phase 2: 동적 TP 계산 (ATR 기반)
# =============================================================================

def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ATR (Average True Range) 계산"""
    high = df['high']
    low = df['low']
    close = df['close']

    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))

    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(window=period).mean()

    return atr


def calculate_dynamic_tp_pct(df: pd.DataFrame, idx: int, entry_price: float) -> float:
    """
    규칙 기반 동적 TP 계산

    방식: ATR 기반 변동성 비례
    - ATR이 크면 TP도 크게 (변동성 큰 시장)
    - ATR이 작으면 TP도 작게 (횡보 시장)

    클램프: DYNAMIC_TP_MIN_PCT ~ DYNAMIC_TP_MAX_PCT
    """
    if not DYNAMIC_TP_ENABLED:
        return SHORT_TP_PCT_FIXED

    # ATR 계산 (최근 N봉)
    start_idx = max(0, idx - ATR_PERIOD)
    recent_df = df.iloc[start_idx:idx+1]

    if len(recent_df) < 5:
        return DYNAMIC_TP_MIN_PCT  # 데이터 부족 시 최소값

    atr = calculate_atr(recent_df, min(ATR_PERIOD, len(recent_df)))

    if atr.empty or pd.isna(atr.iloc[-1]):
        return DYNAMIC_TP_MIN_PCT

    current_atr = atr.iloc[-1]

    # ATR을 가격 대비 비율로 변환
    atr_pct = current_atr / entry_price

    # TP = ATR 비율 * 배수
    tp_pct = atr_pct * ATR_MULTIPLIER

    # 클램프
    tp_pct = max(DYNAMIC_TP_MIN_PCT, min(DYNAMIC_TP_MAX_PCT, tp_pct))

    return tp_pct


# =============================================================================
# 추세 필터
# =============================================================================

def check_trend_filter(btc_df: pd.DataFrame, idx: int, state: BacktestState) -> bool:
    """BTC 4시간봉 추세 필터"""
    if not TREND_FILTER_ENABLED:
        return True

    if idx < 60:
        return False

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


# =============================================================================
# SHORT 청산 (Phase 2)
# =============================================================================

def check_short_exit_phase2(position: Position, row: pd.Series,
                            current_time: datetime, state: BacktestState) -> Tuple[bool, ExitReason, float]:
    """
    SHORT 청산 (Phase 2)

    핵심 변화:
    1. 지정가 TP 체결 우선 체크 (high가 목표가 터치 시 즉시 체결)
    2. 나머지는 Phase 1.2와 동일

    순서: 지정가TP → 손절 → 본절 → 트레일링 → 타임아웃
    """
    close_price = row["close"]
    high_price = row["high"]
    low_price = row["low"]

    pnl_at_close = (close_price - position.entry_price) / position.entry_price
    pnl_at_high = (high_price - position.entry_price) / position.entry_price
    pnl_at_low = (low_price - position.entry_price) / position.entry_price

    position.candles_held += 1

    # 고점 업데이트
    if high_price > position.high_price:
        position.high_price = high_price

    # =========================================================================
    # 0. Phase 2: 지정가 TP 체결 체크 (최우선)
    # =========================================================================
    if position.limit_tp_target > 0 and high_price >= position.limit_tp_target:
        state.limit_tp_fills += 1
        return True, ExitReason.LIMIT_TP, position.limit_tp_target

    # =========================================================================
    # 1. 손절 체크
    # =========================================================================
    if not position.breakeven_guard_active:
        if pnl_at_low <= -SHORT_SL_PCT:
            exit_price = position.entry_price * (1 - SHORT_SL_PCT)
            return True, ExitReason.STOP_LOSS, exit_price

    # =========================================================================
    # 2. 본절 가드 활성화
    # =========================================================================
    if SHORT_BREAKEVEN_GUARD_PCT is not None and pnl_at_high >= SHORT_BREAKEVEN_GUARD_PCT:
        if not position.breakeven_guard_active:
            position.breakeven_guard_active = True
            state.breakeven_guards += 1

    # =========================================================================
    # 3. 본절 가드 청산
    # =========================================================================
    if position.breakeven_guard_active:
        if pnl_at_low <= 0:
            state.breakeven_exits += 1
            return True, ExitReason.BREAKEVEN, position.entry_price

    # =========================================================================
    # 4. 트레일링 활성화 (Phase 2.2: 목표가 연동)
    # =========================================================================
    # 트레일링 시작점 = max(1.0%, 동적TP * 0.5)
    if TRAIL_ON_DYNAMIC and position.dynamic_tp_pct > 0:
        trail_on_threshold = max(SHORT_TRAIL_ON_PCT, position.dynamic_tp_pct * 0.5)
    else:
        trail_on_threshold = SHORT_TRAIL_ON_PCT

    if trail_on_threshold is not None and pnl_at_high >= trail_on_threshold:
        if not position.trailing_active:
            position.trailing_active = True

    # =========================================================================
    # 5. 트레일링 스탑
    # =========================================================================
    if position.trailing_active and SHORT_TRAILING_PCT is not None and position.high_price > 0:
        trailing_stop_price = position.high_price * (1 - SHORT_TRAILING_PCT)
        if low_price <= trailing_stop_price:
            return True, ExitReason.TRAILING_STOP, trailing_stop_price

    # =========================================================================
    # 6. 타임아웃 (모멘텀 기반)
    # =========================================================================
    if position.candles_held >= SHORT_MAX_HOLD_CANDLES:
        has_momentum = position.trailing_active or (high_price >= position.high_price * 0.999)

        if pnl_at_close <= 0:
            return True, ExitReason.TIMEOUT, close_price
        elif has_momentum:
            if position.candles_held >= SHORT_EXTENDED_HOLD_CANDLES:
                return True, ExitReason.TIMEOUT, close_price
        else:
            return True, ExitReason.TIMEOUT, close_price

    return False, ExitReason.STILL_HOLDING, close_price


# =============================================================================
# 거래 실행
# =============================================================================

def execute_buy_short(state: BacktestState, symbol: str, df: pd.DataFrame,
                      idx: int, price: float, current_time: datetime,
                      allocation: float) -> Optional[Position]:
    """SHORT 매수 (Phase 2: 동적 TP 계산 포함)"""
    actual_price = price * (1 + SLIPPAGE)
    fee = allocation * FEE_RATE
    net_amount = allocation - fee
    quantity = net_amount / actual_price

    # Phase 2: 동적 TP 계산
    dynamic_tp_pct = calculate_dynamic_tp_pct(df, idx, actual_price)
    limit_tp_target = actual_price * (1 + dynamic_tp_pct)

    # 통계 기록
    state.dynamic_tp_sum += dynamic_tp_pct
    state.dynamic_tp_count += 1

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
                 current_time: datetime, exit_reason: ExitReason) -> Trade:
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
        dynamic_tp_pct=position.dynamic_tp_pct
    )

    if position.trade_type == TradeType.SHORT:
        state.short_alloc += net_amount
        state.total_short_trades += 1
        if pnl > 0:
            state.short_wins += 1

    state.trades.append(trade)
    return trade


# =============================================================================
# 데이터 로드
# =============================================================================

def load_data() -> Dict[str, pd.DataFrame]:
    """30분봉 데이터 로드"""
    data = {}

    all_symbols = LONG_SYMBOLS + SHORT_SYMBOLS

    for symbol in all_symbols:
        filepath = os.path.join(DATA_DIR, f"{symbol}_30m.csv")
        if os.path.exists(filepath):
            df = pd.read_csv(filepath, index_col=0, parse_dates=True)
            df = df.sort_index()
            data[symbol] = df
            print(f"  {symbol}: {len(df)} rows")
        else:
            print(f"  {symbol}: 파일 없음")

    return data


# =============================================================================
# 백테스트 실행
# =============================================================================

def run_backtest() -> BacktestState:
    """Phase 3 백테스트 실행"""
    suffix, phase_name = get_phase3_suffix()
    print("\n" + "=" * 70)
    print(f"  {phase_name} 백테스트")
    print("=" * 70)

    print(f"\n📊 설정:")
    print(f"  동적 TP: {'ON' if DYNAMIC_TP_ENABLED else 'OFF'}")
    print(f"  TP 범위: {DYNAMIC_TP_MIN_PCT*100:.1f}% ~ {DYNAMIC_TP_MAX_PCT*100:.1f}%")
    print(f"  ATR 기간: {ATR_PERIOD}봉")
    print(f"  ATR 배수: {ATR_MULTIPLIER}x")
    print(f"  트레일링 목표가 연동: {'ON' if TRAIL_ON_DYNAMIC else 'OFF'}")
    print(f"  Phase 1.2: 본절가드 {SHORT_BREAKEVEN_GUARD_PCT*100:.1f}%, 기본트레일 {SHORT_TRAIL_ON_PCT*100:.1f}%")
    print(f"\n📊 Phase 3 진입 필터:")
    print(f"  거래량 증가 필터 (3A): {'ON' if PHASE3_VOLUME_INCREASE_ENABLED else 'OFF'}")
    print(f"  RSI 반전 필터 (3B):    {'ON' if PHASE3_RSI_REVERSAL_ENABLED else 'OFF'}")

    print("\n📂 데이터 로드 중...")
    data = load_data()

    if "BTC" not in data:
        print("❌ BTC 데이터 없음")
        return None

    btc_df = data["BTC"]
    state = BacktestState()

    print(f"\n🔄 백테스트 실행 중...")
    print(f"  기간: {btc_df.index[0]} ~ {btc_df.index[-1]}")

    for idx in range(len(btc_df)):
        current_time = btc_df.index[idx]
        btc_row = btc_df.iloc[idx]

        # 추세 필터
        trend_ok = check_trend_filter(btc_df, idx, state)

        # SHORT 청산 체크
        if state.short_position:
            symbol = state.short_position.symbol
            if symbol in data:
                symbol_df = data[symbol]
                if current_time in symbol_df.index:
                    row = symbol_df.loc[current_time]
                    should_exit, reason, exit_price = check_short_exit_phase2(
                        state.short_position, row, current_time, state
                    )
                    if should_exit:
                        execute_sell(state, state.short_position, exit_price, current_time, reason)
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

                if pd.isna(rsi) or rsi > SHORT_RSI_THRESHOLD:
                    continue

                if not check_volume_filter(row):
                    state.volume_filtered += 1
                    continue

                # Phase 3A: 거래량 증가 필터
                if PHASE3_VOLUME_INCREASE_ENABLED:
                    idx = symbol_df.index.get_loc(current_time)
                    if idx > 0:
                        prev_volume = symbol_df.iloc[idx - 1].get('volume', 0)
                        curr_volume = row.get('volume', 0)
                        if prev_volume > 0 and curr_volume < prev_volume * PHASE3_VOLUME_INCREASE_RATIO:
                            state.phase3_filtered += 1
                            continue

                # Phase 3B: RSI 상승 전환 필터 (3B.1: tolerance 적용)
                if PHASE3_RSI_REVERSAL_ENABLED:
                    idx = symbol_df.index.get_loc(current_time)
                    if idx > 0:
                        prev_rsi = symbol_df.iloc[idx - 1].get('rsi', 50)
                        curr_rsi = rsi
                        # 3B.1: curr_rsi > prev_rsi - tolerance 면 통과
                        if not pd.isna(prev_rsi) and curr_rsi <= prev_rsi - PHASE3_RSI_TOLERANCE:
                            state.phase3_filtered += 1
                            continue

                # 진입
                entry_price = row['close']
                allocation = min(state.short_alloc * 0.2, state.short_alloc)

                if allocation < 10000:
                    continue

                state.short_alloc -= allocation
                position = execute_buy_short(
                    state, symbol, symbol_df,
                    symbol_df.index.get_loc(current_time),
                    entry_price, current_time, allocation
                )
                state.short_position = position
                break

    return state


# =============================================================================
# 결과 출력
# =============================================================================

def get_phase3_suffix():
    """Phase 3 필터에 따른 파일명 접미사"""
    if PHASE3_VOLUME_INCREASE_ENABLED and PHASE3_RSI_REVERSAL_ENABLED:
        return "p3ab", "Phase 3A+B (거래량↑ + RSI반전)"
    elif PHASE3_VOLUME_INCREASE_ENABLED:
        return "p3a_vol", "Phase 3A (거래량 증가 필터)"
    elif PHASE3_RSI_REVERSAL_ENABLED:
        if PHASE3_RSI_TOLERANCE > 0:
            return f"p3b1_tol{PHASE3_RSI_TOLERANCE}", f"Phase 3B.1 (RSI 반전, tolerance={PHASE3_RSI_TOLERANCE})"
        return "p3b_rsi", "Phase 3B (RSI 반전 필터)"
    else:
        return "p2.2", "Phase 2.2 (진입 필터 없음)"


def print_results(state: BacktestState):
    """결과 출력"""
    suffix, phase_name = get_phase3_suffix()
    print("\n" + "=" * 70)
    print(f"  {phase_name} 백테스트 결과")
    print("=" * 70)

    short_trades = [t for t in state.trades if t.trade_type == "SHORT"]

    if not short_trades:
        print("❌ SHORT 거래 없음")
        return

    total_pnl = sum(t.pnl for t in short_trades)
    win_count = len([t for t in short_trades if t.pnl > 0])
    win_rate = win_count / len(short_trades) * 100 if short_trades else 0

    print(f"\n📊 SHORT 트랙 결과")
    print("-" * 70)
    print(f"  총 거래:          {len(short_trades):>8} 건")
    print(f"  승리:             {win_count:>8} 건")
    print(f"  패배:             {len(short_trades) - win_count:>8} 건")
    print(f"  승률:             {win_rate:>8.1f} %")
    print(f"  손익:             {total_pnl:>+12,.0f} 원")

    # 청산 사유 분석
    exit_reasons = {}
    for t in short_trades:
        exit_reasons[t.exit_reason] = exit_reasons.get(t.exit_reason, 0) + 1

    print(f"\n📈 청산 사유 분석")
    print("-" * 70)
    for reason, count in sorted(exit_reasons.items(), key=lambda x: -x[1]):
        pct = count / len(short_trades) * 100
        reason_trades = [t for t in short_trades if t.exit_reason == reason]
        avg_pnl = sum(t.pnl_pct for t in reason_trades) / len(reason_trades) * 100
        print(f"  {reason:12}: {count:>4} 건 ({pct:>5.1f}%)  평균PnL: {avg_pnl:>+6.2f}%")

    # Phase 2 통계
    print(f"\n🎯 Phase 2 (P1-622) 핵심 지표")
    print("-" * 70)

    limit_tp_count = exit_reasons.get("LIMIT_TP", 0)
    limit_tp_rate = limit_tp_count / len(short_trades) * 100 if short_trades else 0
    print(f"  지정가 TP 체결:   {limit_tp_count:>4} 건 ({limit_tp_rate:>5.1f}%)")

    avg_dynamic_tp = state.dynamic_tp_sum / state.dynamic_tp_count * 100 if state.dynamic_tp_count > 0 else 0
    print(f"  평균 동적 TP:     {avg_dynamic_tp:>8.2f}%")

    # 동적 TP 분포
    tp_values = [t.dynamic_tp_pct * 100 for t in short_trades if t.dynamic_tp_pct > 0]
    if tp_values:
        print(f"  동적 TP 최소:     {min(tp_values):>8.2f}%")
        print(f"  동적 TP 최대:     {max(tp_values):>8.2f}%")
        print(f"  동적 TP 중앙:     {np.median(tp_values):>8.2f}%")

    # TIMEOUT 분석
    timeout_trades = [t for t in short_trades if t.exit_reason == "TIMEOUT"]
    if timeout_trades:
        timeout_avg_pnl = sum(t.pnl_pct for t in timeout_trades) / len(timeout_trades) * 100
        print(f"\n  TIMEOUT 평균 PnL: {timeout_avg_pnl:>+8.2f}%")

    # 본절 가드 통계
    print(f"\n  본절 가드 활성화: {state.breakeven_guards:>4} 회")
    print(f"  본절 가드 청산:   {state.breakeven_exits:>4} 회")

    # Phase 3A: 건강 지표
    print(f"\n📊 Phase 3A 건강 지표 (PASS 기준)")
    print("-" * 70)

    # Profit Factor
    win_trades = [t for t in short_trades if t.pnl > 0]
    loss_trades = [t for t in short_trades if t.pnl < 0]
    total_wins = sum(t.pnl for t in win_trades) if win_trades else 0
    total_losses = abs(sum(t.pnl for t in loss_trades)) if loss_trades else 1
    profit_factor = total_wins / total_losses if total_losses > 0 else 0
    pf_status = "✅" if profit_factor >= 1.2 else "❌"
    print(f"  Profit Factor:    {profit_factor:>8.2f}  (목표≥1.2) {pf_status}")

    # 손익비 (R:R)
    avg_win = sum(t.pnl_pct for t in win_trades) / len(win_trades) * 100 if win_trades else 0
    avg_loss = abs(sum(t.pnl_pct for t in loss_trades) / len(loss_trades) * 100) if loss_trades else 1
    rr_ratio = avg_win / avg_loss if avg_loss > 0 else 0
    rr_status = "✅" if rr_ratio >= 0.8 else "❌"
    print(f"  손익비 (R:R):     {rr_ratio:>8.2f}  (목표≥0.8) {rr_status}")
    print(f"    평균 수익:      {avg_win:>+8.2f}%")
    print(f"    평균 손실:      {-avg_loss:>+8.2f}%")

    # 평균 익절가
    tp_avg_status = "✅" if 3.0 <= avg_dynamic_tp <= 4.5 else "❌"
    print(f"  평균 익절가:      {avg_dynamic_tp:>8.2f}%  (목표 3~4.5%) {tp_avg_status}")

    # TRAIL 비중
    trail_count = exit_reasons.get("TRAIL", 0)
    trail_pct = trail_count / len(short_trades) * 100 if short_trades else 0
    trail_status = "✅" if 10 <= trail_pct <= 20 else "❌"
    print(f"  TRAIL 비중:       {trail_pct:>8.1f}%  (목표 10~20%) {trail_status}")

    # PASS 판정
    pass_count = sum([
        profit_factor >= 1.2,
        rr_ratio >= 0.8,
        3.0 <= avg_dynamic_tp <= 4.5,
        10 <= trail_pct <= 20
    ])
    print(f"\n  PASS 판정: {pass_count}/4 지표 충족 {'✅ PASS' if pass_count >= 2 else '❌ FAIL'}")

    # 필터 통계
    print(f"\n📊 필터 통계")
    print("-" * 70)
    print(f"  추세 필터 차단:   {state.trend_block_count:>8} 회")
    print(f"  거래량 필터 차단: {state.volume_filtered:>8} 회")
    print(f"  Phase 3 필터 차단: {state.phase3_filtered:>8} 회")

    # CSV 저장
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix, phase_name = get_phase3_suffix()

    trades_df = pd.DataFrame([{
        'symbol': t.symbol,
        'entry_time': t.entry_time,
        'exit_time': t.exit_time,
        'entry_price': t.entry_price,
        'exit_price': t.exit_price,
        'quantity': t.quantity,
        'pnl': t.pnl,
        'pnl_pct': t.pnl_pct,
        'exit_reason': t.exit_reason,
        'hold_minutes': t.hold_minutes,
        'dynamic_tp_pct': t.dynamic_tp_pct,
    } for t in short_trades])

    trades_path = os.path.join(RESULTS_DIR, f"backtest_trades_{suffix}_{timestamp}.csv")
    trades_df.to_csv(trades_path, index=False)
    print(f"\n💾 거래 내역: {trades_path}")

    # 요약 저장
    summary_path = os.path.join(RESULTS_DIR, f"backtest_summary_{suffix}_{timestamp}.txt")
    with open(summary_path, 'w') as f:
        f.write("=" * 80 + "\n")
        f.write(f"              {phase_name} 백테스트 결과\n")
        f.write("=" * 80 + "\n\n")
        f.write(f"📅 실행: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"🔬 Phase 3 필터: {phase_name}\n\n")

        f.write("📊 SHORT 트랙 결과\n")
        f.write("-" * 80 + "\n")
        f.write(f"  총 거래:              {len(short_trades)} 건\n")
        f.write(f"  승리:                 {win_count} 건\n")
        f.write(f"  패배:                 {len(short_trades) - win_count} 건\n")
        f.write(f"  승률:                 {win_rate:.1f} %\n")
        f.write(f"  손익:                 {total_pnl:+,.0f} 원\n\n")

        f.write("📈 청산 사유 분석\n")
        f.write("-" * 80 + "\n")
        for reason, count in sorted(exit_reasons.items(), key=lambda x: -x[1]):
            pct = count / len(short_trades) * 100
            f.write(f"  {reason:12}: {count:>4} 건 ({pct:>5.1f}%)\n")

        f.write("\n🎯 Phase 2 핵심 지표\n")
        f.write("-" * 80 + "\n")
        f.write(f"  지정가 TP 체결:   {limit_tp_count} 건 ({limit_tp_rate:.1f}%)\n")
        f.write(f"  평균 동적 TP:     {avg_dynamic_tp:.2f}%\n")
        f.write(f"  본절 가드 활성화: {state.breakeven_guards} 회\n")
        f.write(f"  본절 가드 청산:   {state.breakeven_exits} 회\n")

        f.write("\n⚙️ 설정\n")
        f.write("-" * 80 + "\n")
        f.write(f"  동적 TP 범위:   {DYNAMIC_TP_MIN_PCT*100:.1f}% ~ {DYNAMIC_TP_MAX_PCT*100:.1f}%\n")
        f.write(f"  ATR 기간:       {ATR_PERIOD}봉\n")
        f.write(f"  ATR 배수:       {ATR_MULTIPLIER}x\n")
        f.write(f"  본절 가드:      +{SHORT_BREAKEVEN_GUARD_PCT*100:.1f}%\n")
        f.write(f"  조기 트레일링:  +{SHORT_TRAIL_ON_PCT*100:.1f}%\n")
        f.write(f"  기본 타임아웃:  {SHORT_MAX_HOLD_CANDLES * 30}분 ({SHORT_MAX_HOLD_CANDLES}봉)\n")
        f.write(f"  연장 타임아웃:  {SHORT_EXTENDED_HOLD_CANDLES * 30}분 ({SHORT_EXTENDED_HOLD_CANDLES}봉)\n")
        f.write(f"\n📊 Phase 3 진입 필터\n")
        f.write("-" * 80 + "\n")
        f.write(f"  거래량 증가 필터 (3A): {'ON' if PHASE3_VOLUME_INCREASE_ENABLED else 'OFF'}\n")
        f.write(f"  RSI 반전 필터 (3B):    {'ON' if PHASE3_RSI_REVERSAL_ENABLED else 'OFF'}\n")
        f.write(f"  Phase 3 필터 차단:     {state.phase3_filtered} 회\n")
        f.write("\n" + "=" * 80 + "\n")

    print(f"📝 요약: {summary_path}")


# =============================================================================
# 메인
# =============================================================================

if __name__ == "__main__":
    state = run_backtest()
    if state:
        print_results(state)
    suffix, phase_name = get_phase3_suffix()
    print(f"\n✅ {phase_name} 백테스트 완료")
