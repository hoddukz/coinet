# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/scripts/walkforward_analysis.py

"""
Walk-forward 분석 (학습/검증 분리)

목적:
- Training: 2024-02 ~ 2025-01 (12개월)에서 패턴 발견
- Validation: 2025-02 ~ 2025-12 (11개월)에서 패턴 검증
- 오버피팅 방지

사용법:
    python scripts/walkforward_analysis.py

출력:
    archive/analysis/walkforward_{timestamp}.json
    archive/analysis/walkforward_{timestamp}.txt (리포트)
    logs/walkforward_{timestamp}.log (상세 로그)
"""

import os
import sys
import json
import logging
import random
from datetime import datetime
from typing import Dict, List, Optional
from dataclasses import dataclass, field
from collections import defaultdict

import pandas as pd
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# =============================================================================
# 설정
# =============================================================================
OHLCV_DIR = os.path.join(PROJECT_ROOT, "archive", "ohlcv")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "archive", "analysis")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
os.makedirs(RESULTS_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# 심볼 설정 (랜덤 15 + BTC, ETH)
LONG_SYMBOLS = ["BTC", "ETH"]
SHORT_SYMBOLS = ["SHIB", "TRX", "MANA", "BCH", "DOGE", "XRP", "AVAX",
                 "XLM", "APT", "SOL", "SUI", "SEI", "AXS", "HBAR", "NEAR"]

# 기간 설정
TRAIN_START = datetime(2024, 2, 1)
TRAIN_END = datetime(2025, 1, 31)
VAL_START = datetime(2025, 2, 1)
VAL_END = datetime(2025, 12, 31)

# 전략 설정 (Phase 3B)
RSI_THRESHOLD = 30
RSI_REVERSAL_TOLERANCE = 5
TP_PCT = 0.02
SL_PCT = 0.033
MAX_HOLD_CANDLES = 8
TRAIL_ON_PCT = 0.01
TRAILING_PCT = 0.015
DYNAMIC_TP_ENABLED = True
ATR_TP_MULTIPLIER = 2.5

# TIMEOUT 분류 기준
MFE_BAD_ENTRY = 0.005
MFE_PARTIAL = 0.015


@dataclass
class Trade:
    symbol: str
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    pnl_pct: float
    exit_reason: str
    mfe_pct: float
    entry_rsi: float
    volatility_pct: float

    @property
    def timeout_class(self) -> str:
        if self.exit_reason != "TIMEOUT":
            return ""
        if self.mfe_pct < MFE_BAD_ENTRY:
            return "BAD_ENTRY"
        elif self.mfe_pct < MFE_PARTIAL:
            return "PARTIAL"
        else:
            return "MISS_BY_TIME"


def load_ohlcv(symbol: str) -> Optional[pd.DataFrame]:
    """23개월 OHLCV 데이터 로드"""
    filepath = os.path.join(OHLCV_DIR, f"{symbol}_30m_202402-202512.csv")
    if not os.path.exists(filepath):
        return None
    df = pd.read_csv(filepath, index_col=0, parse_dates=True)
    return df.sort_index()


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high = df['high']
    low = df['low']
    close = df['close'].shift(1)
    tr = pd.concat([high - low, (high - close).abs(), (low - close).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def run_backtest(data: Dict[str, pd.DataFrame], start: datetime, end: datetime) -> List[Trade]:
    """Phase 3B 백테스트 실행"""
    trades = []

    btc_df = data.get("BTC")
    if btc_df is None:
        return trades

    # BTC 추세 계산
    btc_df = btc_df.copy()
    btc_df['ma20'] = btc_df['close'].rolling(20).mean()
    btc_df['ma60'] = btc_df['close'].rolling(60).mean()
    btc_df['uptrend'] = (btc_df['ma20'] >= btc_df['ma60']).astype(int)

    for symbol in SHORT_SYMBOLS:
        df = data.get(symbol)
        if df is None:
            continue

        df = df.copy()
        df = df[(df.index >= start) & (df.index <= end)]
        if len(df) < 100:
            continue

        # 지표 계산
        df['rsi'] = calculate_rsi(df['close'])
        df['atr'] = calculate_atr(df)
        df['ma20'] = df['close'].rolling(20).mean()
        df['volatility'] = df['close'].rolling(24).apply(
            lambda x: (x.max() - x.min()) / x.min() * 100 if x.min() > 0 else 0
        )

        position = None
        highest_price = 0
        prev_rsi = None

        for i in range(60, len(df)):
            row = df.iloc[i]
            ts = df.index[i]
            price = row['close']
            rsi = row['rsi']
            atr = row['atr']
            volatility = row['volatility']

            # BTC 추세 확인
            btc_row = btc_df[btc_df.index <= ts]
            if len(btc_row) == 0:
                continue
            btc_uptrend = btc_row.iloc[-1]['uptrend'] if 'uptrend' in btc_row.columns else 0

            if position is None:
                # 진입 조건 (Phase 3B: RSI reversal)
                if prev_rsi is not None and rsi <= RSI_THRESHOLD:
                    rsi_rising = rsi > prev_rsi - RSI_REVERSAL_TOLERANCE
                    if rsi_rising and btc_uptrend:
                        # 동적 TP 계산
                        if DYNAMIC_TP_ENABLED and atr > 0:
                            dynamic_tp = min(0.05, max(0.02, (atr / price) * ATR_TP_MULTIPLIER))
                        else:
                            dynamic_tp = TP_PCT

                        position = {
                            'entry_time': ts,
                            'entry_price': price,
                            'entry_rsi': rsi,
                            'volatility': volatility,
                            'tp_pct': dynamic_tp,
                            'highest': price,
                            'candles': 0,
                            'trail_active': False,
                        }
                        highest_price = price
            else:
                # 포지션 업데이트
                position['candles'] += 1
                if price > highest_price:
                    highest_price = price

                pnl_pct = (price - position['entry_price']) / position['entry_price']
                mfe_pct = (highest_price - position['entry_price']) / position['entry_price']

                exit_reason = None

                # 손절
                if pnl_pct <= -SL_PCT:
                    exit_reason = "SL"

                # 타임아웃
                elif position['candles'] >= MAX_HOLD_CANDLES:
                    exit_reason = "TIMEOUT"

                # 트레일링
                elif pnl_pct >= TRAIL_ON_PCT:
                    position['trail_active'] = True

                if position['trail_active']:
                    drawdown = (highest_price - price) / highest_price
                    if drawdown >= TRAILING_PCT:
                        exit_reason = "TRAIL"

                # 익절
                if pnl_pct >= position['tp_pct']:
                    exit_reason = "LIMIT_TP"

                if exit_reason:
                    trade = Trade(
                        symbol=symbol,
                        entry_time=position['entry_time'],
                        exit_time=ts,
                        entry_price=position['entry_price'],
                        exit_price=price,
                        pnl_pct=pnl_pct,
                        exit_reason=exit_reason,
                        mfe_pct=mfe_pct,
                        entry_rsi=position['entry_rsi'],
                        volatility_pct=position['volatility'],
                    )
                    trades.append(trade)
                    position = None
                    highest_price = 0

            prev_rsi = rsi

    return trades


def analyze_trades(trades: List[Trade], period_name: str) -> Dict:
    """거래 분석"""
    if not trades:
        return {"period": period_name, "trades": 0}

    timeout_trades = [t for t in trades if t.exit_reason == "TIMEOUT"]

    stats = {
        "period": period_name,
        "trades": len(trades),
        "wins": len([t for t in trades if t.pnl_pct > 0]),
        "losses": len([t for t in trades if t.pnl_pct <= 0]),
        "win_rate": len([t for t in trades if t.pnl_pct > 0]) / len(trades) * 100,
        "avg_pnl": np.mean([t.pnl_pct for t in trades]) * 100,
        "total_pnl": sum([t.pnl_pct for t in trades]) * 100,
        "timeout_pct": len(timeout_trades) / len(trades) * 100 if trades else 0,
        "timeout_analysis": {},
        "rsi_analysis": {},
        "symbol_analysis": {},
        "volatility_analysis": {},
    }

    # TIMEOUT 분류
    if timeout_trades:
        bad_entry = [t for t in timeout_trades if t.timeout_class == "BAD_ENTRY"]
        partial = [t for t in timeout_trades if t.timeout_class == "PARTIAL"]
        miss_by_time = [t for t in timeout_trades if t.timeout_class == "MISS_BY_TIME"]

        stats["timeout_analysis"] = {
            "BAD_ENTRY": {
                "count": len(bad_entry),
                "pct": len(bad_entry) / len(timeout_trades) * 100 if timeout_trades else 0,
                "avg_mfe": np.mean([t.mfe_pct for t in bad_entry]) * 100 if bad_entry else 0,
            },
            "PARTIAL": {
                "count": len(partial),
                "pct": len(partial) / len(timeout_trades) * 100 if timeout_trades else 0,
                "avg_mfe": np.mean([t.mfe_pct for t in partial]) * 100 if partial else 0,
            },
            "MISS_BY_TIME": {
                "count": len(miss_by_time),
                "pct": len(miss_by_time) / len(timeout_trades) * 100 if timeout_trades else 0,
                "avg_mfe": np.mean([t.mfe_pct for t in miss_by_time]) * 100 if miss_by_time else 0,
            },
        }

    # RSI 구간별 분석
    rsi_ranges = [(0, 20), (20, 25), (25, 30), (30, 35)]
    for low, high in rsi_ranges:
        range_trades = [t for t in trades if low <= t.entry_rsi < high]
        if range_trades:
            timeout_in_range = [t for t in range_trades if t.exit_reason == "TIMEOUT"]
            bad_entry_in_range = [t for t in timeout_in_range if t.timeout_class == "BAD_ENTRY"]
            stats["rsi_analysis"][f"{low}-{high}"] = {
                "count": len(range_trades),
                "bad_entry_pct": len(bad_entry_in_range) / len(range_trades) * 100 if range_trades else 0,
                "avg_pnl": np.mean([t.pnl_pct for t in range_trades]) * 100,
            }

    # 심볼별 분석
    symbols = set(t.symbol for t in trades)
    for sym in symbols:
        sym_trades = [t for t in trades if t.symbol == sym]
        timeout_sym = [t for t in sym_trades if t.exit_reason == "TIMEOUT"]
        bad_entry_sym = [t for t in timeout_sym if t.timeout_class == "BAD_ENTRY"]
        stats["symbol_analysis"][sym] = {
            "count": len(sym_trades),
            "bad_entry_pct": len(bad_entry_sym) / len(sym_trades) * 100 if sym_trades else 0,
            "avg_pnl": np.mean([t.pnl_pct for t in sym_trades]) * 100,
        }

    # 변동성 구간별 분석
    vol_ranges = [(0, 2), (2, 4), (4, 6), (6, 100)]
    for low, high in vol_ranges:
        vol_trades = [t for t in trades if low <= t.volatility_pct < high]
        if vol_trades:
            timeout_vol = [t for t in vol_trades if t.exit_reason == "TIMEOUT"]
            bad_entry_vol = [t for t in timeout_vol if t.timeout_class == "BAD_ENTRY"]
            stats["volatility_analysis"][f"{low}-{high}%"] = {
                "count": len(vol_trades),
                "bad_entry_pct": len(bad_entry_vol) / len(vol_trades) * 100 if vol_trades else 0,
                "avg_pnl": np.mean([t.pnl_pct for t in vol_trades]) * 100,
            }

    return stats


def compare_patterns(train_stats: Dict, val_stats: Dict) -> Dict:
    """학습/검증 패턴 비교"""
    comparison = {
        "overview": {
            "train_trades": train_stats.get("trades", 0),
            "val_trades": val_stats.get("trades", 0),
            "train_timeout_pct": train_stats.get("timeout_pct", 0),
            "val_timeout_pct": val_stats.get("timeout_pct", 0),
        },
        "timeout_consistency": {},
        "rsi_consistency": {},
        "symbol_consistency": {},
        "volatility_consistency": {},
    }

    # TIMEOUT 분류 일관성
    train_to = train_stats.get("timeout_analysis", {})
    val_to = val_stats.get("timeout_analysis", {})
    for cls in ["BAD_ENTRY", "PARTIAL", "MISS_BY_TIME"]:
        train_pct = train_to.get(cls, {}).get("pct", 0)
        val_pct = val_to.get(cls, {}).get("pct", 0)
        comparison["timeout_consistency"][cls] = {
            "train_pct": train_pct,
            "val_pct": val_pct,
            "diff": abs(train_pct - val_pct),
            "consistent": abs(train_pct - val_pct) < 15,  # 15% 이내면 일관성 있음
        }

    # RSI 구간별 일관성
    train_rsi = train_stats.get("rsi_analysis", {})
    val_rsi = val_stats.get("rsi_analysis", {})
    for rng in train_rsi.keys():
        if rng in val_rsi:
            train_bad = train_rsi[rng].get("bad_entry_pct", 0)
            val_bad = val_rsi[rng].get("bad_entry_pct", 0)
            comparison["rsi_consistency"][rng] = {
                "train_bad_entry_pct": train_bad,
                "val_bad_entry_pct": val_bad,
                "consistent": abs(train_bad - val_bad) < 20,
            }

    # 심볼별 일관성
    train_sym = train_stats.get("symbol_analysis", {})
    val_sym = val_stats.get("symbol_analysis", {})
    for sym in train_sym.keys():
        if sym in val_sym:
            train_bad = train_sym[sym].get("bad_entry_pct", 0)
            val_bad = val_sym[sym].get("bad_entry_pct", 0)
            comparison["symbol_consistency"][sym] = {
                "train_bad_entry_pct": train_bad,
                "val_bad_entry_pct": val_bad,
                "consistent": abs(train_bad - val_bad) < 25,
            }

    return comparison


def format_report(train_stats: Dict, val_stats: Dict, comparison: Dict) -> str:
    """결과 리포트 생성"""
    lines = []
    lines.append("\n" + "=" * 70)
    lines.append("  Walk-forward 분석 결과")
    lines.append("=" * 70)

    lines.append(f"\n[1] 기간별 요약")
    lines.append("-" * 50)
    lines.append(f"  {'':15} {'Training':>15} {'Validation':>15}")
    lines.append(f"  {'기간':15} {'2024-02~2025-01':>15} {'2025-02~2025-12':>15}")
    lines.append(f"  {'거래 수':15} {train_stats.get('trades', 0):>15} {val_stats.get('trades', 0):>15}")
    lines.append(f"  {'승률':15} {train_stats.get('win_rate', 0):>14.1f}% {val_stats.get('win_rate', 0):>14.1f}%")
    lines.append(f"  {'평균 PNL':15} {train_stats.get('avg_pnl', 0):>14.2f}% {val_stats.get('avg_pnl', 0):>14.2f}%")
    lines.append(f"  {'TIMEOUT 비율':15} {train_stats.get('timeout_pct', 0):>14.1f}% {val_stats.get('timeout_pct', 0):>14.1f}%")

    lines.append(f"\n[2] TIMEOUT 분류 일관성")
    lines.append("-" * 50)
    for cls, data in comparison.get("timeout_consistency", {}).items():
        consistent = "✅" if data.get("consistent") else "❌"
        lines.append(f"  {cls:15} Train:{data['train_pct']:5.1f}% Val:{data['val_pct']:5.1f}% {consistent}")

    lines.append(f"\n[3] RSI 구간별 BAD_ENTRY (일관성 체크)")
    lines.append("-" * 50)
    for rng, data in comparison.get("rsi_consistency", {}).items():
        consistent = "✅" if data.get("consistent") else "❌"
        lines.append(f"  RSI {rng:8} Train:{data['train_bad_entry_pct']:5.1f}% Val:{data['val_bad_entry_pct']:5.1f}% {consistent}")

    lines.append(f"\n[4] 심볼별 BAD_ENTRY (일관성 체크)")
    lines.append("-" * 50)
    sorted_syms = sorted(
        comparison.get("symbol_consistency", {}).items(),
        key=lambda x: -x[1].get("train_bad_entry_pct", 0)
    )
    for sym, data in sorted_syms[:10]:
        consistent = "✅" if data.get("consistent") else "❌"
        lines.append(f"  {sym:6} Train:{data['train_bad_entry_pct']:5.1f}% Val:{data['val_bad_entry_pct']:5.1f}% {consistent}")

    # 신뢰할 수 있는 패턴 추출
    lines.append(f"\n[5] 신뢰할 수 있는 패턴 (Train/Val 일관)")
    lines.append("-" * 50)
    reliable_patterns = []

    # 심볼 패턴
    for sym, data in comparison.get("symbol_consistency", {}).items():
        if data.get("consistent") and data["train_bad_entry_pct"] > 50:
            reliable_patterns.append(f"SYMBOL:{sym} BAD_ENTRY>{data['train_bad_entry_pct']:.0f}%")

    # RSI 패턴
    for rng, data in comparison.get("rsi_consistency", {}).items():
        if data.get("consistent") and data["train_bad_entry_pct"] > 50:
            reliable_patterns.append(f"RSI:{rng} BAD_ENTRY>{data['train_bad_entry_pct']:.0f}%")

    if reliable_patterns:
        for p in reliable_patterns:
            lines.append(f"  - {p}")
    else:
        lines.append("  특별히 신뢰할 수 있는 고위험 패턴 없음")

    lines.append("\n" + "=" * 70)

    return "\n".join(lines)


def setup_logger(timestamp: str) -> logging.Logger:
    """로거 설정"""
    logger = logging.getLogger("walkforward")
    logger.setLevel(logging.DEBUG)

    # 파일 핸들러
    log_file = os.path.join(LOG_DIR, f"walkforward_{timestamp}.log")
    fh = logging.FileHandler(log_file, encoding='utf-8')
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter('%(asctime)s | %(message)s', datefmt='%H:%M:%S'))

    # 콘솔 핸들러
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter('%(message)s'))

    logger.addHandler(fh)
    logger.addHandler(ch)

    return logger, log_file


def main():
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    logger, log_file = setup_logger(timestamp)

    logger.info("=" * 70)
    logger.info("  Walk-forward 분석 시작")
    logger.info("=" * 70)
    logger.info(f"심볼: BTC, ETH + {len(SHORT_SYMBOLS)}개 알트")
    logger.info(f"SHORT 심볼: {', '.join(SHORT_SYMBOLS)}")

    # 데이터 로드
    logger.info("\n데이터 로드 중...")
    data = {}
    for symbol in LONG_SYMBOLS + SHORT_SYMBOLS:
        df = load_ohlcv(symbol)
        if df is not None:
            data[symbol] = df
            logger.info(f"  {symbol}: {len(df)} rows")
        else:
            logger.warning(f"  {symbol}: 파일 없음")

    if "BTC" not in data:
        logger.error("BTC 데이터 없음, 종료")
        return 1

    # Training 백테스트
    logger.info(f"\n[Training] 2024-02-01 ~ 2025-01-31")
    train_trades = run_backtest(data, TRAIN_START, TRAIN_END)
    train_stats = analyze_trades(train_trades, "Training")
    logger.info(f"  거래 수: {len(train_trades)}")

    # Validation 백테스트
    logger.info(f"\n[Validation] 2025-02-01 ~ 2025-12-31")
    val_trades = run_backtest(data, VAL_START, VAL_END)
    val_stats = analyze_trades(val_trades, "Validation")
    logger.info(f"  거래 수: {len(val_trades)}")

    # 비교 분석
    comparison = compare_patterns(train_stats, val_stats)

    # 결과 출력 (콘솔 + 로그)
    report = format_report(train_stats, val_stats, comparison)
    logger.info(report)

    # 결과 저장
    result = {
        "timestamp": timestamp,
        "symbols": {"long": LONG_SYMBOLS, "short": SHORT_SYMBOLS},
        "training": train_stats,
        "validation": val_stats,
        "comparison": comparison,
    }

    # JSON 저장
    json_path = os.path.join(RESULTS_DIR, f"walkforward_{timestamp}.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=2, ensure_ascii=False, default=str)

    # TXT 리포트 저장
    txt_path = os.path.join(RESULTS_DIR, f"walkforward_{timestamp}.txt")
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(report)

    logger.info("")
    logger.info("=" * 70)
    logger.info(f"결과 저장:")
    logger.info(f"  JSON: {json_path}")
    logger.info(f"  리포트: {txt_path}")
    logger.info(f"  로그: {log_file}")
    logger.info("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(main())
