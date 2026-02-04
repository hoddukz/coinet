# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_phase1.py

"""
Phase 1 / 1.1 백테스트 시뮬레이터

Phase 1 (방어 모드):
- BTC 추세 필터 (하락장 브레이크)
- LONG RSI 2단계 트리거 (ARMED → 돌파 확인)
- SHORT 손절폭 확대 (2% → 4%)

Phase 1.1 (수익 모드):
- SHORT 유연한 타임아웃 (수익 중 트레일링 연장)
- 거래량 필터 (20봉 평균 1.5배)
- SHORT TP 하향 (5% → 3%) + 트레일링
- LONG 손절 추가 (12%)

사용법:
    python scripts/backtest_phase1.py

출력:
    archive/backtest/results/backtest_result_YYYYMMDD_HHMMSS.csv
    archive/backtest/results/backtest_summary_YYYYMMDD_HHMMSS.txt
"""

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from enum import Enum

import pandas as pd
import numpy as np

# 프로젝트 루트 설정
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# =============================================================================
# 실험 모드 설정
# =============================================================================
# "phase1"   : 원본 Phase 1 (방어 모드)
# "phase1.1" : 개선된 Phase 1.1 (수익 모드)
# "phase1.2" : 청산 최적화 (본절 가드 + 트레일링 조기 활성화)
EXPERIMENT_MODE = "phase1.2"

# =============================================================================
# 공통 설정
# =============================================================================

# 초기 자금
INITIAL_CAPITAL = 10_000_000  # 1000만원

# 포트폴리오 비율 (예비:SHORT:LONG = 3:4:3)
RESERVE_RATIO = 0.30
SHORT_RATIO = 0.40
LONG_RATIO = 0.30

# 수수료 및 슬리피지
FEE_RATE = 0.0005
SLIPPAGE = 0.002

# 심볼
LONG_SYMBOLS = ["BTC", "ETH"]
SHORT_SYMBOLS = ["SOL", "SEI", "PEPE", "SUI", "AVAX",
                 "LINK", "NEAR", "APT", "OP", "POL",
                 "ADA", "BCH", "XLM", "TRX", "ETC"]

# 추세 필터 설정 (공통)
TREND_FILTER_ENABLED = True
TREND_FILTER_CONFIRM_N = 2  # 히스테리시스

# =============================================================================
# Phase별 설정
# =============================================================================

if EXPERIMENT_MODE == "phase1.2":
    # =========================================================================
    # Phase 1.2 설정 (청산 최적화)
    # =========================================================================
    # 목표: TIMEOUT 평균 PnL -0.69% → -0.2% 이상
    #       SHORT 총손익 손익분기(0) 이상

    # LONG 설정 (Phase 1.1과 동일 - 과잉수정 금물)
    LONG_RSI_THRESHOLD = 35
    LONG_RSI_CROSS_LEVEL = 36
    LONG_RSI_ARM_TTL_HOURS = 24
    LONG_TP_PCT = 0.20  # 익절 20%
    LONG_SL_PCT = 0.12  # 손절 12%

    # SHORT 설정
    SHORT_RSI_THRESHOLD = 30
    SHORT_TP_PCT = 0.03  # 익절 3% (트레일링 보조, TP는 보너스)
    SHORT_SL_PCT = 0.04  # 손절 4%
    SHORT_MAX_HOLD_HOURS = 4  # 기본 보유 시간
    SHORT_EXTENDED_HOLD_HOURS = 8  # 모멘텀 유지 시 연장

    # Phase 1.2 핵심: 트레일링 조기 활성화 + 본절 가드
    SHORT_TRAIL_ON_PCT = 0.01  # +1.0%에서 트레일링 ON (P0)
    SHORT_TRAILING_PCT = 0.015  # 트레일링 폭: 고점 대비 -1.5%
    SHORT_BREAKEVEN_GUARD_PCT = 0.015  # +1.5% 터치 시 SL→진입가 (P0)

    # 거래량 필터
    VOLUME_FILTER_ENABLED = True
    VOLUME_FILTER_MULTIPLIER = 1.5

    PHASE_NAME = "Phase 1.2"

elif EXPERIMENT_MODE == "phase1.1":
    # =========================================================================
    # Phase 1.1 설정 (수익 모드)
    # =========================================================================

    # LONG 설정
    LONG_RSI_THRESHOLD = 35  # RSI는 35 유지 (단계적 완화)
    LONG_RSI_CROSS_LEVEL = 36
    LONG_RSI_ARM_TTL_HOURS = 24
    LONG_TP_PCT = 0.20  # 익절 20%
    LONG_SL_PCT = 0.12  # 손절 12% 추가 (P1)

    # SHORT 설정
    SHORT_RSI_THRESHOLD = 30
    SHORT_TP_PCT = 0.03  # 익절 3%로 하향 (P0)
    SHORT_SL_PCT = 0.04  # 손절 4%
    SHORT_MAX_HOLD_HOURS = 4  # 기본 보유 시간
    SHORT_EXTENDED_HOLD_HOURS = 8  # 수익 중 연장 (P0)
    SHORT_TRAIL_ON_PCT = 0.0  # Phase 1.1: 수익 시 바로 트레일링
    SHORT_TRAILING_PCT = 0.015  # 트레일링: 고점 대비 -1.5% (P0)
    SHORT_BREAKEVEN_GUARD_PCT = None  # Phase 1.1: 본절 가드 없음

    # 거래량 필터 (P0)
    VOLUME_FILTER_ENABLED = True
    VOLUME_FILTER_MULTIPLIER = 1.5  # 20봉 평균 대비 배수

    PHASE_NAME = "Phase 1.1"

else:
    # =========================================================================
    # Phase 1 설정 (원본 방어 모드)
    # =========================================================================

    # LONG 설정
    LONG_RSI_THRESHOLD = 35
    LONG_RSI_CROSS_LEVEL = 36
    LONG_RSI_ARM_TTL_HOURS = 24
    LONG_TP_PCT = 0.20  # 익절 20%
    LONG_SL_PCT = None  # 손절 없음

    # SHORT 설정
    SHORT_RSI_THRESHOLD = 30
    SHORT_TP_PCT = 0.05  # 익절 5%
    SHORT_SL_PCT = 0.04  # 손절 4%
    SHORT_MAX_HOLD_HOURS = 4  # 최대 보유 4시간
    SHORT_EXTENDED_HOLD_HOURS = 4  # 연장 없음
    SHORT_TRAIL_ON_PCT = None  # 트레일링 없음
    SHORT_TRAILING_PCT = None  # 트레일링 없음
    SHORT_BREAKEVEN_GUARD_PCT = None  # 본절 가드 없음

    # 거래량 필터
    VOLUME_FILTER_ENABLED = False
    VOLUME_FILTER_MULTIPLIER = 1.0

    PHASE_NAME = "Phase 1"

# 데이터 경로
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
    STOP_LOSS = "SL"
    TIMEOUT = "TIMEOUT"
    TRAILING_STOP = "TRAIL"
    BREAKEVEN = "BE"  # 본절 가드 청산
    TREND_BLOCK = "TREND_BLOCK"
    STILL_HOLDING = "HOLDING"


@dataclass
class Position:
    symbol: str
    trade_type: TradeType
    entry_time: datetime
    entry_price: float
    quantity: float
    cost: float  # 진입 비용 (수수료 포함)
    high_price: float = 0  # 트레일링용 고점
    breakeven_guard_active: bool = False  # 본절 가드 활성화 여부
    trailing_active: bool = False  # 트레일링 활성화 여부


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
    hold_hours: float


@dataclass
class BacktestState:
    # 잔고
    cash: float = INITIAL_CAPITAL
    reserve: float = INITIAL_CAPITAL * RESERVE_RATIO
    short_alloc: float = INITIAL_CAPITAL * SHORT_RATIO
    long_alloc: float = INITIAL_CAPITAL * LONG_RATIO

    # 포지션
    long_positions: Dict[str, Position] = field(default_factory=dict)
    short_position: Optional[Position] = None

    # RSI ARMED 상태 (LONG)
    armed_symbols: Dict[str, datetime] = field(default_factory=dict)

    # 추세 필터 상태
    trend_allow_count: int = 0
    trend_block_count: int = 0
    trend_state: str = "WARMUP"  # ALLOW, BLOCK, WARMUP

    # 거래 기록
    trades: List[Trade] = field(default_factory=list)

    # 통계
    total_long_trades: int = 0
    total_short_trades: int = 0
    long_wins: int = 0
    short_wins: int = 0
    blocked_entries: int = 0
    volume_filtered: int = 0  # 거래량 필터로 차단된 횟수
    breakeven_guards: int = 0  # 본절 가드 활성화 횟수
    breakeven_exits: int = 0  # 본절 가드 청산 횟수


# =============================================================================
# 데이터 로드
# =============================================================================

def load_data(symbol: str, interval: str) -> pd.DataFrame:
    """CSV 데이터 로드"""
    suffix = "daily" if interval == "day" else "4h"
    filename = f"{symbol}_{suffix}.csv"
    filepath = os.path.join(DATA_DIR, filename)

    if not os.path.exists(filepath):
        print(f"  ⚠️ 파일 없음: {filename}")
        return pd.DataFrame()

    df = pd.read_csv(filepath, index_col=0, parse_dates=True)

    # 거래량 20봉 평균 계산
    if "volume" in df.columns:
        df["volume_ma20"] = df["volume"].rolling(20).mean()

    return df


def load_all_data() -> Dict[str, Dict[str, pd.DataFrame]]:
    """모든 코인 데이터 로드"""
    data = {}

    all_symbols = LONG_SYMBOLS + SHORT_SYMBOLS
    all_symbols = list(set(all_symbols))  # 중복 제거

    for symbol in all_symbols:
        data[symbol] = {
            "daily": load_data(symbol, "day"),
            "4h": load_data(symbol, "minute240")
        }

    return data


# =============================================================================
# 추세 필터
# =============================================================================

def check_trend_filter(btc_row: pd.Series, state: BacktestState) -> bool:
    """
    BTC 추세 필터 체크
    MA20 >= MA60 이면 상승 추세 → True
    히스테리시스 적용 (연속 N회 확인)
    """
    if not TREND_FILTER_ENABLED:
        return True

    ma20 = btc_row.get("ma20", None)
    ma60 = btc_row.get("ma60", None)

    if pd.isna(ma20) or pd.isna(ma60):
        return state.trend_state == "ALLOW"

    is_uptrend = ma20 >= ma60

    if is_uptrend:
        state.trend_allow_count += 1
        state.trend_block_count = 0
        if state.trend_allow_count >= TREND_FILTER_CONFIRM_N:
            state.trend_state = "ALLOW"
            return True
    else:
        state.trend_block_count += 1
        state.trend_allow_count = 0
        if state.trend_block_count >= TREND_FILTER_CONFIRM_N:
            state.trend_state = "BLOCK"
            return False

    # WARMUP 상태면 이전 상태 유지
    return state.trend_state == "ALLOW"


# =============================================================================
# 거래량 필터 (Phase 1.1)
# =============================================================================

def check_volume_filter(row: pd.Series, state: BacktestState) -> bool:
    """
    거래량 필터 체크 (Phase 1.1)
    현재 거래량 >= 20봉 평균 * 1.5 이면 진입 허용
    """
    if not VOLUME_FILTER_ENABLED:
        return True

    volume = row.get("volume", None)
    volume_ma20 = row.get("volume_ma20", None)

    if pd.isna(volume) or pd.isna(volume_ma20) or volume_ma20 == 0:
        return True  # 데이터 없으면 통과

    if volume >= volume_ma20 * VOLUME_FILTER_MULTIPLIER:
        return True

    state.volume_filtered += 1
    return False


# =============================================================================
# LONG 로직
# =============================================================================

def check_long_entry(symbol: str, row: pd.Series, btc_row: pd.Series,
                     state: BacktestState, current_time: datetime) -> bool:
    """
    LONG 진입 조건 확인 (Phase 1: RSI 2단계 트리거)

    1단계: RSI <= 35 → ARMED
    2단계: RSI > 36 돌파 → 진입 허용
    """
    rsi = row.get("rsi", None)
    if pd.isna(rsi):
        return False

    # 이미 포지션 있으면 스킵
    if symbol in state.long_positions:
        return False

    # 추세 필터 (일봉 기준)
    if not check_trend_filter(btc_row, state):
        state.blocked_entries += 1
        return False

    # ARMED 상태 체크
    if symbol in state.armed_symbols:
        armed_time = state.armed_symbols[symbol]
        hours_since_armed = (current_time - armed_time).total_seconds() / 3600

        # TTL 만료
        if hours_since_armed > LONG_RSI_ARM_TTL_HOURS:
            del state.armed_symbols[symbol]
            return False

        # 모멘텀 상실 (RSI > 50)
        if rsi > 50:
            del state.armed_symbols[symbol]
            return False

        # 돌파 확인 (RSI > cross_level)
        if rsi > LONG_RSI_CROSS_LEVEL:
            del state.armed_symbols[symbol]
            return True  # 진입!

        return False

    # ARMED 설정 (RSI <= threshold)
    if rsi <= LONG_RSI_THRESHOLD:
        state.armed_symbols[symbol] = current_time

    return False


def check_long_exit(position: Position, row: pd.Series,
                    current_time: datetime) -> Tuple[bool, ExitReason, float]:
    """LONG 청산 조건 확인"""
    current_price = row["close"]
    pnl_pct = (current_price - position.entry_price) / position.entry_price

    # 익절
    if pnl_pct >= LONG_TP_PCT:
        return True, ExitReason.TAKE_PROFIT, current_price

    # 손절 (Phase 1.1에서 추가)
    if LONG_SL_PCT is not None and pnl_pct <= -LONG_SL_PCT:
        return True, ExitReason.STOP_LOSS, current_price

    return False, ExitReason.STILL_HOLDING, current_price


# =============================================================================
# SHORT 로직
# =============================================================================

def check_short_entry(symbol: str, row: pd.Series, btc_row_4h: pd.Series,
                      state: BacktestState) -> bool:
    """
    SHORT 진입 조건 확인
    - RSI <= 30 (과매도 반등 기대)
    - 4시간봉 기준 추세 필터
    - 거래량 필터 (Phase 1.1)
    """
    rsi = row.get("rsi", None)
    if pd.isna(rsi):
        return False

    # 이미 포지션 있으면 스킵
    if state.short_position is not None:
        return False

    # 추세 필터 (4시간봉 기준)
    if not check_trend_filter(btc_row_4h, state):
        state.blocked_entries += 1
        return False

    # 거래량 필터 (Phase 1.1)
    if not check_volume_filter(row, state):
        return False

    # RSI 조건
    if rsi <= SHORT_RSI_THRESHOLD:
        return True

    return False


def check_short_exit(position: Position, row: pd.Series,
                     current_time: datetime, state: BacktestState) -> Tuple[bool, ExitReason, float]:
    """
    SHORT 청산 조건 확인

    Phase 1.2 핵심 변경:
    - 트레일링 조기 활성화: +1.0%에서 ON
    - 본절 가드: +1.5% 터치 시 SL→진입가
    - 연장 조건: 모멘텀 유지 (고점 갱신 or 트레일링 활성)
    """
    current_price = row["close"]
    pnl_pct = (current_price - position.entry_price) / position.entry_price
    hold_hours = (current_time - position.entry_time).total_seconds() / 3600

    # 고점 업데이트 (모멘텀 체크용)
    high_updated = False
    if current_price > position.high_price:
        position.high_price = current_price
        high_updated = True

    # =========================================================================
    # Phase 1.2: 트레일링 조기 활성화 (+1.0%)
    # =========================================================================
    if SHORT_TRAIL_ON_PCT is not None and pnl_pct >= SHORT_TRAIL_ON_PCT:
        if not position.trailing_active:
            position.trailing_active = True

    # =========================================================================
    # Phase 1.2: 본절 가드 (+1.5% 터치 시 활성화)
    # =========================================================================
    if SHORT_BREAKEVEN_GUARD_PCT is not None and pnl_pct >= SHORT_BREAKEVEN_GUARD_PCT:
        if not position.breakeven_guard_active:
            position.breakeven_guard_active = True
            state.breakeven_guards += 1

    # 익절 (TP는 보너스)
    if pnl_pct >= SHORT_TP_PCT:
        return True, ExitReason.TAKE_PROFIT, current_price

    # 손절 (본절 가드 미적용 시)
    if not position.breakeven_guard_active:
        if pnl_pct <= -SHORT_SL_PCT:
            return True, ExitReason.STOP_LOSS, current_price
    else:
        # 본절 가드 활성화 상태: 진입가 이하로 떨어지면 청산
        if pnl_pct <= 0:
            state.breakeven_exits += 1
            return True, ExitReason.BREAKEVEN, current_price

    # 트레일링 스탑 (활성화 상태에서만)
    if position.trailing_active and SHORT_TRAILING_PCT is not None and position.high_price > 0:
        trailing_stop_price = position.high_price * (1 - SHORT_TRAILING_PCT)
        if current_price <= trailing_stop_price:
            return True, ExitReason.TRAILING_STOP, current_price

    # =========================================================================
    # Phase 1.2: 모멘텀 기반 연장 조건
    # =========================================================================
    if hold_hours >= SHORT_MAX_HOLD_HOURS:
        # 모멘텀 유지 조건: 고점 갱신 중 OR 트레일링 활성화 상태
        has_momentum = high_updated or position.trailing_active

        if pnl_pct <= 0:
            # 손실 중: 4시간 후 즉시 청산
            return True, ExitReason.TIMEOUT, current_price
        elif has_momentum:
            # 모멘텀 유지 중: 8시간까지 연장
            if hold_hours >= SHORT_EXTENDED_HOLD_HOURS:
                return True, ExitReason.TIMEOUT, current_price
        else:
            # 수익 중이지만 모멘텀 없음 (질질 끄는 중): 청산
            return True, ExitReason.TIMEOUT, current_price

    return False, ExitReason.STILL_HOLDING, current_price


# =============================================================================
# 거래 실행
# =============================================================================

def execute_buy(state: BacktestState, symbol: str, trade_type: TradeType,
                price: float, current_time: datetime, allocation: float) -> Optional[Position]:
    """매수 실행"""
    # 슬리피지 적용
    actual_price = price * (1 + SLIPPAGE)

    # 수수료 계산
    fee = allocation * FEE_RATE
    net_amount = allocation - fee

    quantity = net_amount / actual_price

    position = Position(
        symbol=symbol,
        trade_type=trade_type,
        entry_time=current_time,
        entry_price=actual_price,
        quantity=quantity,
        cost=allocation,
        high_price=actual_price  # 트레일링용 초기화
    )

    return position


def execute_sell(state: BacktestState, position: Position, price: float,
                 current_time: datetime, exit_reason: ExitReason) -> Trade:
    """매도 실행"""
    # 슬리피지 적용
    actual_price = price * (1 - SLIPPAGE)

    # 매도 금액
    gross_amount = position.quantity * actual_price
    fee = gross_amount * FEE_RATE
    net_amount = gross_amount - fee

    # 손익 계산
    pnl = net_amount - position.cost
    pnl_pct = pnl / position.cost

    hold_hours = (current_time - position.entry_time).total_seconds() / 3600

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
        hold_hours=hold_hours
    )

    # 잔고 업데이트
    if position.trade_type == TradeType.LONG:
        state.long_alloc += net_amount
        state.total_long_trades += 1
        if pnl > 0:
            state.long_wins += 1
    else:
        state.short_alloc += net_amount
        state.total_short_trades += 1
        if pnl > 0:
            state.short_wins += 1

    state.trades.append(trade)

    return trade


# =============================================================================
# 메인 백테스트 루프
# =============================================================================

def run_backtest(data: Dict[str, Dict[str, pd.DataFrame]]) -> BacktestState:
    """백테스트 실행"""
    state = BacktestState()

    # BTC 일봉 데이터 기준으로 시뮬레이션
    btc_daily = data["BTC"]["daily"]
    btc_4h = data["BTC"]["4h"]

    if btc_daily.empty:
        print("❌ BTC 일봉 데이터 없음")
        return state

    print(f"\n📅 백테스트 기간: {btc_daily.index[60]} ~ {btc_daily.index[-1]}")
    print(f"   (처음 60일은 MA60 계산을 위해 스킵)")

    # LONG: 일봉 기준 시뮬레이션
    print("\n🔵 LONG 트랙 시뮬레이션...")
    for i in range(60, len(btc_daily)):
        current_time = btc_daily.index[i].to_pydatetime()
        btc_row = btc_daily.iloc[i]

        # 각 LONG 심볼 처리
        for symbol in LONG_SYMBOLS:
            if symbol not in data or data[symbol]["daily"].empty:
                continue

            symbol_daily = data[symbol]["daily"]
            if current_time not in symbol_daily.index:
                continue

            row = symbol_daily.loc[current_time]

            # 청산 체크 (포지션 있으면)
            if symbol in state.long_positions:
                position = state.long_positions[symbol]
                should_exit, reason, exit_price = check_long_exit(
                    position, row, current_time
                )
                if should_exit:
                    execute_sell(state, position, exit_price, current_time, reason)
                    del state.long_positions[symbol]
                    print(f"    {current_time.date()} [{symbol}] 청산 {reason.value} "
                          f"PnL: {state.trades[-1].pnl_pct*100:.2f}%")

            # 진입 체크
            if check_long_entry(symbol, row, btc_row, state, current_time):
                # 가용 자금 계산 (LONG 배분 / 심볼 수)
                alloc_per_symbol = state.long_alloc / len(LONG_SYMBOLS)
                if alloc_per_symbol >= 5000:  # 최소 주문
                    position = execute_buy(
                        state, symbol, TradeType.LONG,
                        row["close"], current_time, alloc_per_symbol
                    )
                    state.long_positions[symbol] = position
                    state.long_alloc -= alloc_per_symbol
                    print(f"    {current_time.date()} [{symbol}] 진입 @ {row['close']:,.0f}")

    # SHORT: 4시간봉 기준 시뮬레이션
    print("\n🔴 SHORT 트랙 시뮬레이션...")
    for i in range(60, len(btc_4h)):
        current_time = btc_4h.index[i].to_pydatetime()
        btc_row_4h = btc_4h.iloc[i]

        # 청산 체크 (포지션 있으면)
        if state.short_position is not None:
            pos = state.short_position
            symbol = pos.symbol

            if symbol in data and not data[symbol]["4h"].empty:
                symbol_4h = data[symbol]["4h"]
                if current_time in symbol_4h.index:
                    row = symbol_4h.loc[current_time]
                    should_exit, reason, exit_price = check_short_exit(
                        pos, row, current_time, state
                    )
                    if should_exit:
                        execute_sell(state, pos, exit_price, current_time, reason)
                        print(f"    {current_time} [{symbol}] 청산 {reason.value} "
                              f"PnL: {state.trades[-1].pnl_pct*100:.2f}%")
                        state.short_position = None

        # 진입 체크 (포지션 없으면)
        if state.short_position is None:
            for symbol in SHORT_SYMBOLS:
                if symbol not in data or data[symbol]["4h"].empty:
                    continue

                symbol_4h = data[symbol]["4h"]
                if current_time not in symbol_4h.index:
                    continue

                row = symbol_4h.loc[current_time]

                if check_short_entry(symbol, row, btc_row_4h, state):
                    alloc = min(state.short_alloc, 100000)  # 최대 10만원
                    if alloc >= 5000:
                        position = execute_buy(
                            state, symbol, TradeType.SHORT,
                            row["close"], current_time, alloc
                        )
                        state.short_position = position
                        state.short_alloc -= alloc
                        print(f"    {current_time} [{symbol}] 진입 @ {row['close']:,.0f}")
                        break  # 한 번에 하나만 진입

    # 미청산 포지션 정리
    print("\n📊 미청산 포지션 정리...")

    # LONG 미청산
    for symbol, position in list(state.long_positions.items()):
        if symbol in data and not data[symbol]["daily"].empty:
            last_price = data[symbol]["daily"]["close"].iloc[-1]
            last_time = data[symbol]["daily"].index[-1].to_pydatetime()
            execute_sell(state, position, last_price, last_time, ExitReason.STILL_HOLDING)
            print(f"    [{symbol}] LONG 강제 청산 @ {last_price:,.0f}")
    state.long_positions.clear()

    # SHORT 미청산
    if state.short_position is not None:
        pos = state.short_position
        if pos.symbol in data and not data[pos.symbol]["4h"].empty:
            last_price = data[pos.symbol]["4h"]["close"].iloc[-1]
            last_time = data[pos.symbol]["4h"].index[-1].to_pydatetime()
            execute_sell(state, pos, last_price, last_time, ExitReason.STILL_HOLDING)
            print(f"    [{pos.symbol}] SHORT 강제 청산 @ {last_price:,.0f}")
        state.short_position = None

    return state


# =============================================================================
# 결과 저장
# =============================================================================

def save_results(state: BacktestState):
    """결과 저장"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    phase_tags = {"phase1": "p1", "phase1.1": "p1.1", "phase1.2": "p1.2"}
    phase_tag = phase_tags.get(EXPERIMENT_MODE, "p1")

    # 거래 내역 CSV
    if state.trades:
        trades_df = pd.DataFrame([
            {
                "symbol": t.symbol,
                "type": t.trade_type,
                "entry_time": t.entry_time,
                "entry_price": t.entry_price,
                "exit_time": t.exit_time,
                "exit_price": t.exit_price,
                "quantity": t.quantity,
                "pnl": t.pnl,
                "pnl_pct": t.pnl_pct,
                "exit_reason": t.exit_reason,
                "hold_hours": t.hold_hours
            }
            for t in state.trades
        ])

        csv_path = os.path.join(RESULTS_DIR, f"backtest_trades_{phase_tag}_{timestamp}.csv")
        trades_df.to_csv(csv_path, index=False)
        print(f"\n📁 거래 내역 저장: {csv_path}")

    # 요약 통계
    total_pnl = sum(t.pnl for t in state.trades)
    total_pnl_pct = total_pnl / INITIAL_CAPITAL * 100

    long_trades = [t for t in state.trades if t.trade_type == "LONG"]
    short_trades = [t for t in state.trades if t.trade_type == "SHORT"]

    long_pnl = sum(t.pnl for t in long_trades)
    short_pnl = sum(t.pnl for t in short_trades)

    long_win_rate = (state.long_wins / state.total_long_trades * 100) if state.total_long_trades > 0 else 0
    short_win_rate = (state.short_wins / state.total_short_trades * 100) if state.total_short_trades > 0 else 0

    # 최종 자산
    final_capital = state.reserve + state.short_alloc + state.long_alloc

    # 청산 사유 통계 (SHORT)
    short_exit_reasons = {}
    for t in short_trades:
        short_exit_reasons[t.exit_reason] = short_exit_reasons.get(t.exit_reason, 0) + 1

    # TIMEOUT 평균 PnL
    timeout_trades = [t for t in short_trades if t.exit_reason == "TIMEOUT"]
    timeout_avg_pnl = np.mean([t.pnl_pct for t in timeout_trades]) * 100 if timeout_trades else 0

    summary = f"""
================================================================================
                    {PHASE_NAME} 백테스트 결과 리포트
================================================================================

📅 실행 시간: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
🔬 실험 모드: {EXPERIMENT_MODE.upper()}

💰 초기 자본 설정
--------------------------------------------------------------------------------
  초기 자금:     {INITIAL_CAPITAL:>15,} 원
  예비 자금:     {INITIAL_CAPITAL * RESERVE_RATIO:>15,.0f} 원 ({RESERVE_RATIO*100:.0f}%)
  SHORT 배분:    {INITIAL_CAPITAL * SHORT_RATIO:>15,.0f} 원 ({SHORT_RATIO*100:.0f}%)
  LONG 배분:     {INITIAL_CAPITAL * LONG_RATIO:>15,.0f} 원 ({LONG_RATIO*100:.0f}%)

📊 최종 결과
--------------------------------------------------------------------------------
  최종 자산:     {final_capital:>15,.0f} 원
  총 손익:       {total_pnl:>15,.0f} 원 ({total_pnl_pct:+.2f}%)

  예비 잔액:     {state.reserve:>15,.0f} 원
  SHORT 잔액:    {state.short_alloc:>15,.0f} 원
  LONG 잔액:     {state.long_alloc:>15,.0f} 원

🔵 LONG 트랙 성과
--------------------------------------------------------------------------------
  총 거래:       {state.total_long_trades:>15} 건
  승리:          {state.long_wins:>15} 건
  패배:          {state.total_long_trades - state.long_wins:>15} 건
  승률:          {long_win_rate:>14.1f} %
  손익:          {long_pnl:>15,.0f} 원

🔴 SHORT 트랙 성과
--------------------------------------------------------------------------------
  총 거래:       {state.total_short_trades:>15} 건
  승리:          {state.short_wins:>15} 건
  패배:          {state.total_short_trades - state.short_wins:>15} 건
  승률:          {short_win_rate:>14.1f} %
  손익:          {short_pnl:>15,.0f} 원

📈 SHORT 청산 사유 분석
--------------------------------------------------------------------------------
"""
    for reason, count in sorted(short_exit_reasons.items()):
        pct = count / len(short_trades) * 100 if short_trades else 0
        summary += f"  {reason:12}:  {count:>5} 건 ({pct:5.1f}%)\n"

    summary += f"""
  TIMEOUT 평균 PnL: {timeout_avg_pnl:+.2f}%

⚙️ {PHASE_NAME} 설정
--------------------------------------------------------------------------------
  추세 필터:     {"ON" if TREND_FILTER_ENABLED else "OFF"}
  히스테리시스:  {TREND_FILTER_CONFIRM_N}회 확인
  거래량 필터:   {"ON (x" + str(VOLUME_FILTER_MULTIPLIER) + ")" if VOLUME_FILTER_ENABLED else "OFF"}

  LONG RSI 임계: {LONG_RSI_THRESHOLD}
  LONG 돌파 레벨: {LONG_RSI_CROSS_LEVEL}
  LONG 익절:     {LONG_TP_PCT*100:.0f}%
  LONG 손절:     {str(int(LONG_SL_PCT*100)) + "%" if LONG_SL_PCT else "없음"}

  SHORT RSI 임계: {SHORT_RSI_THRESHOLD}
  SHORT 익절:    {SHORT_TP_PCT*100:.0f}%
  SHORT 손절:    {SHORT_SL_PCT*100:.0f}%
  SHORT 기본 보유: {SHORT_MAX_HOLD_HOURS}시간
  SHORT 연장 보유: {SHORT_EXTENDED_HOLD_HOURS}시간
  SHORT 트레일링 ON: {str(SHORT_TRAIL_ON_PCT*100) + "%" if SHORT_TRAIL_ON_PCT else "없음"}
  SHORT 트레일링 폭: {str(SHORT_TRAILING_PCT*100) + "%" if SHORT_TRAILING_PCT else "없음"}
  SHORT 본절 가드: {str(SHORT_BREAKEVEN_GUARD_PCT*100) + "%" if SHORT_BREAKEVEN_GUARD_PCT else "없음"}

📊 필터 통계
--------------------------------------------------------------------------------
  추세 필터 차단: {state.blocked_entries:>10} 회
  거래량 필터 차단: {state.volume_filtered:>10} 회
  본절 가드 활성화: {state.breakeven_guards:>10} 회
  본절 가드 청산: {state.breakeven_exits:>10} 회

📈 거래별 상세 (최근 20건)
--------------------------------------------------------------------------------
"""

    recent_trades = state.trades[-20:]
    for t in recent_trades:
        summary += f"  [{t.trade_type:5}] {t.symbol:6} | "
        summary += f"{t.entry_time.strftime('%m/%d %H:%M')} → {t.exit_time.strftime('%m/%d %H:%M') if t.exit_time else 'N/A':>11} | "
        summary += f"{t.exit_reason:8} | PnL: {t.pnl_pct*100:+6.2f}%\n"

    summary += """
================================================================================
"""

    # 파일 저장
    summary_path = os.path.join(RESULTS_DIR, f"backtest_summary_{phase_tag}_{timestamp}.txt")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary)
    print(f"📁 요약 리포트 저장: {summary_path}")

    # 콘솔 출력
    print(summary)


# =============================================================================
# 메인
# =============================================================================

def main():
    print("=" * 60)
    print(f"📊 {PHASE_NAME} 백테스트 시뮬레이터")
    print("=" * 60)
    print(f"실험 모드: {EXPERIMENT_MODE.upper()}")
    print(f"초기 자금: {INITIAL_CAPITAL:,}원")
    print(f"비율: 예비 {RESERVE_RATIO*100:.0f}% / SHORT {SHORT_RATIO*100:.0f}% / LONG {LONG_RATIO*100:.0f}%")
    print()

    # Phase 변경사항 표시
    if EXPERIMENT_MODE == "phase1.2":
        print("🆕 Phase 1.2 변경사항 (청산 최적화):")
        print(f"   - 트레일링 조기 활성화: +{SHORT_TRAIL_ON_PCT*100:.1f}%에서 ON")
        print(f"   - 본절 가드: +{SHORT_BREAKEVEN_GUARD_PCT*100:.1f}% 터치 시 SL→진입가")
        print(f"   - 연장 조건: 모멘텀 유지 (고점 갱신 or 트레일링 활성)")
        print(f"   - 목표: TIMEOUT 평균 PnL -0.69% → -0.2% 이상")
        print()
    elif EXPERIMENT_MODE == "phase1.1":
        print("🆕 Phase 1.1 변경사항:")
        print(f"   - LONG 손절: {LONG_SL_PCT*100:.0f}% 추가")
        print(f"   - SHORT TP: 5% → {SHORT_TP_PCT*100:.0f}%")
        print(f"   - SHORT 유연한 타임아웃: 수익 중 {SHORT_EXTENDED_HOLD_HOURS}시간 연장")
        print(f"   - SHORT 트레일링: 고점 대비 -{SHORT_TRAILING_PCT*100:.1f}%")
        print(f"   - 거래량 필터: {VOLUME_FILTER_MULTIPLIER}x (20봉 평균)")
        print()

    # 데이터 로드
    print("📂 데이터 로드 중...")
    data = load_all_data()

    loaded_count = sum(1 for d in data.values() if not d["daily"].empty)
    print(f"   → {loaded_count}개 코인 로드 완료")

    # 백테스트 실행
    print("\n🚀 백테스트 시작...")
    state = run_backtest(data)

    # 결과 저장
    save_results(state)

    print("\n✅ 백테스트 완료!")


if __name__ == "__main__":
    main()
