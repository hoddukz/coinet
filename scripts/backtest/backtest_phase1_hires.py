# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_phase1_hires.py

"""
Phase 1.2 고해상도 백테스트 (30분봉)

목적: 본절 가드 + 트레일링 조기 활성화 효과 검증
핵심: 봉 내부 high/low를 활용한 경로 추적

기대 결과:
- 본절 가드 활성화 → 실제 청산 발생
- TIMEOUT 평균 PnL: -0.69% → -0.2% 이상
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

# SHORT 설정 (Phase 1.2)
SHORT_RSI_THRESHOLD = 30
SHORT_TP_PCT = 0.03
SHORT_SL_PCT = 0.04
SHORT_MAX_HOLD_CANDLES = 8   # 4시간 = 8 * 30분
SHORT_EXTENDED_HOLD_CANDLES = 16  # 8시간 = 16 * 30분

# Phase 1.2 핵심
SHORT_TRAIL_ON_PCT = 0.01
SHORT_TRAILING_PCT = 0.015
SHORT_BREAKEVEN_GUARD_PCT = 0.015

# 거래량 필터
VOLUME_FILTER_ENABLED = True
VOLUME_FILTER_MULTIPLIER = 1.5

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
    breakeven_guards: int = 0
    breakeven_exits: int = 0


# =============================================================================
# 데이터 로드
# =============================================================================

def load_30m_data(symbol: str) -> pd.DataFrame:
    """30분봉 데이터 로드"""
    filename = f"{symbol}_30m.csv"
    filepath = os.path.join(DATA_DIR, filename)

    if not os.path.exists(filepath):
        print(f"  ⚠️ 파일 없음: {filename}")
        return pd.DataFrame()

    df = pd.read_csv(filepath, index_col=0, parse_dates=True)
    return df


def load_daily_data(symbol: str) -> pd.DataFrame:
    """일봉 데이터 로드 (LONG용)"""
    filename = f"{symbol}_daily.csv"
    filepath = os.path.join(DATA_DIR, filename)

    if not os.path.exists(filepath):
        return pd.DataFrame()

    df = pd.read_csv(filepath, index_col=0, parse_dates=True)
    return df


def load_all_data() -> Dict[str, Dict[str, pd.DataFrame]]:
    """모든 데이터 로드"""
    data = {}
    all_symbols = list(set(LONG_SYMBOLS + SHORT_SYMBOLS))

    for symbol in all_symbols:
        data[symbol] = {
            "daily": load_daily_data(symbol),
            "30m": load_30m_data(symbol)
        }

    return data


# =============================================================================
# 추세 필터
# =============================================================================

def check_trend_filter_30m(btc_30m: pd.DataFrame, idx: int, state: BacktestState) -> bool:
    """30분봉 기준 추세 필터 (MA 체크)"""
    if not TREND_FILTER_ENABLED:
        return True

    if idx < 60:
        return state.trend_state == "ALLOW"

    row = btc_30m.iloc[idx]
    ma20 = row.get("ma20", None)
    ma60 = row.get("ma60", None)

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

    return state.trend_state == "ALLOW"


# =============================================================================
# 거래량 필터
# =============================================================================

def check_volume_filter(row: pd.Series, state: BacktestState) -> bool:
    """거래량 필터"""
    if not VOLUME_FILTER_ENABLED:
        return True

    volume = row.get("volume", None)
    volume_ma20 = row.get("volume_ma20", None)

    if pd.isna(volume) or pd.isna(volume_ma20) or volume_ma20 == 0:
        return True

    if volume >= volume_ma20 * VOLUME_FILTER_MULTIPLIER:
        return True

    state.volume_filtered += 1
    return False


# =============================================================================
# SHORT 진입/청산 (고해상도)
# =============================================================================

def check_short_entry_30m(symbol: str, row: pd.Series, btc_30m: pd.DataFrame,
                          idx: int, state: BacktestState) -> bool:
    """SHORT 진입 (30분봉)"""
    rsi = row.get("rsi", None)
    if pd.isna(rsi):
        return False

    if state.short_position is not None:
        return False

    if not check_trend_filter_30m(btc_30m, idx, state):
        state.blocked_entries += 1
        return False

    if not check_volume_filter(row, state):
        return False

    if rsi <= SHORT_RSI_THRESHOLD:
        return True

    return False


def check_short_exit_30m(position: Position, row: pd.Series,
                         current_time: datetime, state: BacktestState) -> Tuple[bool, ExitReason, float]:
    """
    SHORT 청산 (고해상도)

    핵심: high/low를 활용한 봉 내부 경로 추적
    순서: 손절 → 본절 → 트레일링 → 익절 (보수적)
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
    # 1. 손절 체크 (low 기준 - 최악의 경우)
    # =========================================================================
    if not position.breakeven_guard_active:
        if pnl_at_low <= -SHORT_SL_PCT:
            exit_price = position.entry_price * (1 - SHORT_SL_PCT)
            return True, ExitReason.STOP_LOSS, exit_price

    # =========================================================================
    # 2. 본절 가드 활성화 체크 (high 기준)
    # =========================================================================
    if SHORT_BREAKEVEN_GUARD_PCT is not None and pnl_at_high >= SHORT_BREAKEVEN_GUARD_PCT:
        if not position.breakeven_guard_active:
            position.breakeven_guard_active = True
            state.breakeven_guards += 1

    # =========================================================================
    # 3. 본절 가드 청산 (활성화 후 low가 진입가 이하로)
    # =========================================================================
    if position.breakeven_guard_active:
        if pnl_at_low <= 0:
            state.breakeven_exits += 1
            return True, ExitReason.BREAKEVEN, position.entry_price

    # =========================================================================
    # 4. 트레일링 활성화 체크 (high 기준)
    # =========================================================================
    if SHORT_TRAIL_ON_PCT is not None and pnl_at_high >= SHORT_TRAIL_ON_PCT:
        if not position.trailing_active:
            position.trailing_active = True

    # =========================================================================
    # 5. 트레일링 스탑 청산
    # =========================================================================
    if position.trailing_active and SHORT_TRAILING_PCT is not None and position.high_price > 0:
        trailing_stop_price = position.high_price * (1 - SHORT_TRAILING_PCT)
        if low_price <= trailing_stop_price:
            return True, ExitReason.TRAILING_STOP, trailing_stop_price

    # =========================================================================
    # 6. 익절 체크 (high 기준 - 낙관적이지만 TP는 보너스)
    # =========================================================================
    if pnl_at_high >= SHORT_TP_PCT:
        exit_price = position.entry_price * (1 + SHORT_TP_PCT)
        return True, ExitReason.TAKE_PROFIT, exit_price

    # =========================================================================
    # 7. 타임아웃 (모멘텀 기반)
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

def execute_buy(state: BacktestState, symbol: str, trade_type: TradeType,
                price: float, current_time: datetime, allocation: float) -> Optional[Position]:
    """매수"""
    actual_price = price * (1 + SLIPPAGE)
    fee = allocation * FEE_RATE
    net_amount = allocation - fee
    quantity = net_amount / actual_price

    return Position(
        symbol=symbol,
        trade_type=trade_type,
        entry_time=current_time,
        entry_price=actual_price,
        quantity=quantity,
        cost=allocation,
        high_price=actual_price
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
        hold_minutes=hold_minutes
    )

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
# 메인 백테스트
# =============================================================================

def run_backtest(data: Dict[str, Dict[str, pd.DataFrame]]) -> BacktestState:
    """고해상도 백테스트 실행"""
    state = BacktestState()

    btc_30m = data["BTC"]["30m"]

    if btc_30m.empty:
        print("❌ BTC 30분봉 데이터 없음")
        return state

    print(f"\n📅 백테스트 기간: {btc_30m.index[60]} ~ {btc_30m.index[-1]}")
    print(f"   총 {len(btc_30m)}개 30분봉 (처음 60개 스킵)")

    # SHORT 30분봉 시뮬레이션
    print("\n🔴 SHORT 트랙 시뮬레이션 (30분봉)...")

    for i in range(60, len(btc_30m)):
        current_time = btc_30m.index[i].to_pydatetime()

        # 청산 체크
        if state.short_position is not None:
            pos = state.short_position
            symbol = pos.symbol

            if symbol in data and not data[symbol]["30m"].empty:
                symbol_30m = data[symbol]["30m"]
                if current_time in symbol_30m.index:
                    row = symbol_30m.loc[current_time]
                    should_exit, reason, exit_price = check_short_exit_30m(
                        pos, row, current_time, state
                    )
                    if should_exit:
                        execute_sell(state, pos, exit_price, current_time, reason)
                        state.short_position = None

        # 진입 체크
        if state.short_position is None:
            for symbol in SHORT_SYMBOLS:
                if symbol not in data or data[symbol]["30m"].empty:
                    continue

                symbol_30m = data[symbol]["30m"]
                if current_time not in symbol_30m.index:
                    continue

                row = symbol_30m.loc[current_time]

                if check_short_entry_30m(symbol, row, btc_30m, i, state):
                    alloc = min(state.short_alloc, 100000)
                    if alloc >= 5000:
                        position = execute_buy(
                            state, symbol, TradeType.SHORT,
                            row["close"], current_time, alloc
                        )
                        state.short_position = position
                        state.short_alloc -= alloc
                        break

    # 미청산 정리
    if state.short_position is not None:
        pos = state.short_position
        if pos.symbol in data and not data[pos.symbol]["30m"].empty:
            last_price = data[pos.symbol]["30m"]["close"].iloc[-1]
            last_time = data[pos.symbol]["30m"].index[-1].to_pydatetime()
            execute_sell(state, pos, last_price, last_time, ExitReason.STILL_HOLDING)
        state.short_position = None

    return state


# =============================================================================
# 결과 저장
# =============================================================================

def save_results(state: BacktestState):
    """결과 저장"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # CSV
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
                "hold_minutes": t.hold_minutes
            }
            for t in state.trades
        ])

        csv_path = os.path.join(RESULTS_DIR, f"backtest_trades_p1.2_hires_{timestamp}.csv")
        trades_df.to_csv(csv_path, index=False)
        print(f"\n📁 거래 내역: {csv_path}")

    # 통계
    short_trades = [t for t in state.trades if t.trade_type == "SHORT"]
    short_pnl = sum(t.pnl for t in short_trades)
    short_win_rate = (state.short_wins / state.total_short_trades * 100) if state.total_short_trades > 0 else 0

    short_exit_reasons = {}
    for t in short_trades:
        short_exit_reasons[t.exit_reason] = short_exit_reasons.get(t.exit_reason, 0) + 1

    timeout_trades = [t for t in short_trades if t.exit_reason == "TIMEOUT"]
    timeout_avg_pnl = np.mean([t.pnl_pct for t in timeout_trades]) * 100 if timeout_trades else 0

    be_trades = [t for t in short_trades if t.exit_reason == "BE"]
    be_count = len(be_trades)

    summary = f"""
================================================================================
              Phase 1.2 고해상도 백테스트 결과 (30분봉)
================================================================================

📅 실행: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
🔬 목적: 본절 가드 + 트레일링 효과 검증

📊 SHORT 트랙 결과
--------------------------------------------------------------------------------
  총 거래:       {state.total_short_trades:>10} 건
  승리:          {state.short_wins:>10} 건
  패배:          {state.total_short_trades - state.short_wins:>10} 건
  승률:          {short_win_rate:>9.1f} %
  손익:          {short_pnl:>10,.0f} 원

📈 청산 사유 분석
--------------------------------------------------------------------------------
"""

    for reason, count in sorted(short_exit_reasons.items()):
        pct = count / len(short_trades) * 100 if short_trades else 0
        summary += f"  {reason:12}:  {count:>5} 건 ({pct:5.1f}%)\n"

    summary += f"""
🎯 Phase 1.2 핵심 지표 (목표 달성 여부)
--------------------------------------------------------------------------------
  TIMEOUT 평균 PnL: {timeout_avg_pnl:>8.2f}%   (목표: -0.2% 이상, 기존: -0.69%)
  본절 가드 활성화: {state.breakeven_guards:>8} 회
  본절 가드 청산:   {state.breakeven_exits:>8} 회   ← 핵심 지표!

📊 필터 통계
--------------------------------------------------------------------------------
  추세 필터 차단:   {state.blocked_entries:>8} 회
  거래량 필터 차단: {state.volume_filtered:>8} 회

⚙️ 설정
--------------------------------------------------------------------------------
  트레일링 ON:     +{SHORT_TRAIL_ON_PCT*100:.1f}%
  트레일링 폭:     -{SHORT_TRAILING_PCT*100:.1f}%
  본절 가드:       +{SHORT_BREAKEVEN_GUARD_PCT*100:.1f}%
  기본 타임아웃:   {SHORT_MAX_HOLD_CANDLES * 30}분 ({SHORT_MAX_HOLD_CANDLES}봉)
  연장 타임아웃:   {SHORT_EXTENDED_HOLD_CANDLES * 30}분 ({SHORT_EXTENDED_HOLD_CANDLES}봉)

================================================================================
"""

    summary_path = os.path.join(RESULTS_DIR, f"backtest_summary_p1.2_hires_{timestamp}.txt")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary)
    print(f"📁 요약: {summary_path}")

    print(summary)


# =============================================================================
# 메인
# =============================================================================

def main():
    print("=" * 60)
    print("📊 Phase 1.2 고해상도 백테스트 (30분봉)")
    print("=" * 60)
    print("목표: 본절 가드 효과 검증")
    print("핵심: 봉 내부 high/low 활용한 경로 추적")
    print()

    print("📂 데이터 로드 중...")
    data = load_all_data()

    loaded = sum(1 for d in data.values() if not d["30m"].empty)
    print(f"   → {loaded}개 코인 30분봉 로드 완료")

    print("\n🚀 백테스트 시작...")
    state = run_backtest(data)

    save_results(state)

    print("\n✅ 고해상도 백테스트 완료!")


if __name__ == "__main__":
    main()
