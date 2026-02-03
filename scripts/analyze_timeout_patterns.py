# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/analyze_timeout_patterns.py

"""
TIMEOUT 패턴 분석기

목적:
- TIMEOUT 거래를 BAD_ENTRY / PARTIAL / MISS_BY_TIME으로 분류
- RSI 구간별, 심볼별, 변동성별 패턴 분석
- Phase 4 필터 설계를 위한 통계 생성

사용법:
    python scripts/analyze_timeout_patterns.py --trades archive/backtest/results/trades_phase_3b_12mo_*.csv
    python scripts/analyze_timeout_patterns.py --trades FILE --ohlcv-dir archive/ohlcv

출력:
    archive/analysis/timeout_patterns_{timestamp}.json
    archive/analysis/timeout_patterns_{timestamp}.txt
"""

import os
import sys
import json
import argparse
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, asdict
from collections import defaultdict

import pandas as pd
import numpy as np

# 프로젝트 루트
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# 출력 디렉토리
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "archive", "analysis")
OHLCV_DIR = os.path.join(PROJECT_ROOT, "archive", "ohlcv")
os.makedirs(OUTPUT_DIR, exist_ok=True)


# TIMEOUT 분류 기준
MFE_BAD_ENTRY_THRESHOLD = 0.005      # MFE < 0.5% → BAD_ENTRY
MFE_PARTIAL_THRESHOLD = 0.015        # 0.5% <= MFE < 1.5% → PARTIAL
# MFE >= 1.5% → MISS_BY_TIME


@dataclass
class TimeoutTrade:
    """TIMEOUT 거래 분석용 데이터"""
    symbol: str
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    pnl_pct: float
    mfe_pct: float
    hold_minutes: float
    dynamic_tp_pct: float
    # 추가 분석 필드
    entry_rsi: float = 0.0
    volatility_pct: float = 0.0
    classification: str = ""  # BAD_ENTRY, PARTIAL, MISS_BY_TIME


def setup_logger() -> logging.Logger:
    """로거 설정"""
    logger = logging.getLogger("timeout_analyzer")
    logger.setLevel(logging.INFO)

    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(ch)

    return logger


def load_ohlcv_data(symbol: str, ohlcv_dir: str) -> Optional[pd.DataFrame]:
    """심볼의 OHLCV 데이터 로드"""
    clean_symbol = symbol.replace("KRW-", "")

    # 다양한 파일명 패턴 시도
    patterns = [
        f"{clean_symbol}_30m_12mo.csv",
        f"{clean_symbol}_30m_*.csv",
    ]

    for pattern in patterns:
        import glob
        matches = glob.glob(os.path.join(ohlcv_dir, pattern.replace("*", "*")))
        if matches:
            # 가장 최근 파일 사용
            filepath = sorted(matches)[-1]
            try:
                df = pd.read_csv(filepath, index_col=0, parse_dates=True)
                return df
            except Exception as e:
                continue

    return None


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """RSI 계산"""
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi


def get_entry_rsi(ohlcv_df: pd.DataFrame, entry_time: datetime) -> float:
    """진입 시점 RSI 추출"""
    if ohlcv_df is None or ohlcv_df.empty:
        return 0.0

    # RSI 컬럼이 없으면 계산
    if 'rsi' not in ohlcv_df.columns:
        ohlcv_df['rsi'] = calculate_rsi(ohlcv_df['close'])

    # 진입 시점에서 가장 가까운 봉 찾기
    try:
        # entry_time 이전의 가장 가까운 봉
        mask = ohlcv_df.index <= entry_time
        if mask.any():
            closest_idx = ohlcv_df.index[mask][-1]
            rsi = ohlcv_df.loc[closest_idx, 'rsi']
            return float(rsi) if pd.notna(rsi) else 0.0
    except Exception:
        pass

    return 0.0


def get_volatility(ohlcv_df: pd.DataFrame, entry_time: datetime, lookback: int = 24) -> float:
    """진입 시점 변동성 (24봉 = 12시간 기준)"""
    if ohlcv_df is None or ohlcv_df.empty:
        return 0.0

    try:
        mask = ohlcv_df.index <= entry_time
        if mask.sum() < lookback:
            return 0.0

        recent = ohlcv_df[mask].tail(lookback)
        high = recent['high'].max()
        low = recent['low'].min()
        volatility = (high - low) / low * 100  # 퍼센트
        return float(volatility)
    except Exception:
        return 0.0


def classify_timeout(mfe_pct: float) -> str:
    """MFE 기반 TIMEOUT 분류"""
    if mfe_pct < MFE_BAD_ENTRY_THRESHOLD:
        return "BAD_ENTRY"
    elif mfe_pct < MFE_PARTIAL_THRESHOLD:
        return "PARTIAL"
    else:
        return "MISS_BY_TIME"


def analyze_trades(
    trades_file: str,
    ohlcv_dir: str,
    logger: logging.Logger
) -> List[TimeoutTrade]:
    """거래 데이터 분석"""

    logger.info(f"거래 데이터 로드: {trades_file}")
    trades_df = pd.read_csv(trades_file)

    # TIMEOUT만 필터링
    timeout_df = trades_df[trades_df['exit_reason'] == 'TIMEOUT'].copy()
    logger.info(f"전체 거래: {len(trades_df)}, TIMEOUT: {len(timeout_df)}")

    # OHLCV 데이터 캐시
    ohlcv_cache: Dict[str, pd.DataFrame] = {}

    analyzed_trades = []

    for idx, row in timeout_df.iterrows():
        symbol = row['symbol']

        # OHLCV 로드 (캐시)
        if symbol not in ohlcv_cache:
            ohlcv_cache[symbol] = load_ohlcv_data(symbol, ohlcv_dir)

        ohlcv_df = ohlcv_cache[symbol]
        entry_time = pd.to_datetime(row['entry_time'])

        # RSI, 변동성 추출
        entry_rsi = get_entry_rsi(ohlcv_df, entry_time)
        volatility = get_volatility(ohlcv_df, entry_time)

        # 분류
        mfe_pct = row['mfe_pct']
        classification = classify_timeout(mfe_pct)

        trade = TimeoutTrade(
            symbol=symbol,
            entry_time=entry_time,
            exit_time=pd.to_datetime(row['exit_time']),
            entry_price=row['entry_price'],
            exit_price=row['exit_price'],
            pnl_pct=row['pnl_pct'],
            mfe_pct=mfe_pct,
            hold_minutes=row['hold_minutes'],
            dynamic_tp_pct=row['dynamic_tp_pct'],
            entry_rsi=entry_rsi,
            volatility_pct=volatility,
            classification=classification
        )
        analyzed_trades.append(trade)

    return analyzed_trades


def generate_statistics(trades: List[TimeoutTrade], logger: logging.Logger) -> Dict:
    """통계 생성"""

    if not trades:
        return {}

    stats = {
        "total_timeout": len(trades),
        "classification": {},
        "by_rsi_range": {},
        "by_symbol": {},
        "by_volatility": {},
        "patterns": []
    }

    # 1. 분류별 통계
    for cls in ["BAD_ENTRY", "PARTIAL", "MISS_BY_TIME"]:
        cls_trades = [t for t in trades if t.classification == cls]
        if cls_trades:
            stats["classification"][cls] = {
                "count": len(cls_trades),
                "pct": len(cls_trades) / len(trades) * 100,
                "avg_mfe": np.mean([t.mfe_pct for t in cls_trades]) * 100,
                "avg_pnl": np.mean([t.pnl_pct for t in cls_trades]) * 100,
                "avg_rsi": np.mean([t.entry_rsi for t in cls_trades if t.entry_rsi > 0]),
            }

    # 2. RSI 구간별 통계
    rsi_ranges = [
        (0, 25, "0-25 (과매도)"),
        (25, 35, "25-35 (저RSI)"),
        (35, 45, "35-45 (중하위)"),
        (45, 55, "45-55 (중간)"),
        (55, 65, "55-65 (중상위)"),
        (65, 75, "65-75 (고RSI)"),
        (75, 100, "75-100 (과매수)")
    ]

    for low, high, label in rsi_ranges:
        range_trades = [t for t in trades if low <= t.entry_rsi < high]
        if range_trades:
            bad_entry = len([t for t in range_trades if t.classification == "BAD_ENTRY"])
            stats["by_rsi_range"][label] = {
                "count": len(range_trades),
                "bad_entry_count": bad_entry,
                "bad_entry_pct": bad_entry / len(range_trades) * 100,
                "avg_mfe": np.mean([t.mfe_pct for t in range_trades]) * 100,
            }

    # 3. 심볼별 통계
    symbols = set(t.symbol for t in trades)
    for symbol in sorted(symbols):
        sym_trades = [t for t in trades if t.symbol == symbol]
        bad_entry = len([t for t in sym_trades if t.classification == "BAD_ENTRY"])
        stats["by_symbol"][symbol] = {
            "count": len(sym_trades),
            "bad_entry_count": bad_entry,
            "bad_entry_pct": bad_entry / len(sym_trades) * 100 if sym_trades else 0,
            "avg_mfe": np.mean([t.mfe_pct for t in sym_trades]) * 100,
            "avg_rsi": np.mean([t.entry_rsi for t in sym_trades if t.entry_rsi > 0]),
        }

    # 4. 변동성 구간별 통계
    vol_ranges = [
        (0, 2, "0-2% (저변동)"),
        (2, 4, "2-4% (중변동)"),
        (4, 6, "4-6% (고변동)"),
        (6, 100, "6%+ (초고변동)")
    ]

    for low, high, label in vol_ranges:
        vol_trades = [t for t in trades if low <= t.volatility_pct < high]
        if vol_trades:
            bad_entry = len([t for t in vol_trades if t.classification == "BAD_ENTRY"])
            stats["by_volatility"][label] = {
                "count": len(vol_trades),
                "bad_entry_count": bad_entry,
                "bad_entry_pct": bad_entry / len(vol_trades) * 100,
                "avg_mfe": np.mean([t.mfe_pct for t in vol_trades]) * 100,
            }

    # 5. 패턴 발견 (BAD_ENTRY 비율 높은 조건)
    patterns = []

    # RSI 패턴
    for label, data in stats["by_rsi_range"].items():
        if data["bad_entry_pct"] > 60 and data["count"] >= 5:
            patterns.append({
                "type": "RSI",
                "condition": label,
                "bad_entry_pct": data["bad_entry_pct"],
                "sample_size": data["count"]
            })

    # 심볼 패턴
    for symbol, data in stats["by_symbol"].items():
        if data["bad_entry_pct"] > 60 and data["count"] >= 3:
            patterns.append({
                "type": "SYMBOL",
                "condition": symbol,
                "bad_entry_pct": data["bad_entry_pct"],
                "sample_size": data["count"]
            })

    # 변동성 패턴
    for label, data in stats["by_volatility"].items():
        if data["bad_entry_pct"] > 60 and data["count"] >= 5:
            patterns.append({
                "type": "VOLATILITY",
                "condition": label,
                "bad_entry_pct": data["bad_entry_pct"],
                "sample_size": data["count"]
            })

    stats["patterns"] = sorted(patterns, key=lambda x: -x["bad_entry_pct"])

    return stats


def format_report(stats: Dict, trades: List[TimeoutTrade]) -> str:
    """리포트 포맷팅"""
    lines = []
    lines.append("=" * 70)
    lines.append("  TIMEOUT 패턴 분석 리포트")
    lines.append(f"  생성: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("=" * 70)
    lines.append("")

    # 1. 요약
    lines.append("[1] 분류 요약")
    lines.append("-" * 40)
    for cls, data in stats.get("classification", {}).items():
        lines.append(f"  {cls:15} | {data['count']:3}건 ({data['pct']:5.1f}%) | "
                    f"평균MFE: {data['avg_mfe']:5.2f}% | 평균PNL: {data['avg_pnl']:+5.2f}%")
    lines.append("")

    # 2. RSI 구간별
    lines.append("[2] RSI 구간별 BAD_ENTRY 비율")
    lines.append("-" * 40)
    for label, data in stats.get("by_rsi_range", {}).items():
        bar = "█" * int(data['bad_entry_pct'] / 5)
        lines.append(f"  {label:18} | {data['count']:3}건 | "
                    f"BAD_ENTRY: {data['bad_entry_pct']:5.1f}% {bar}")
    lines.append("")

    # 3. 심볼별
    lines.append("[3] 심볼별 BAD_ENTRY 비율 (상위)")
    lines.append("-" * 40)
    sorted_symbols = sorted(
        stats.get("by_symbol", {}).items(),
        key=lambda x: -x[1]['bad_entry_pct']
    )
    for symbol, data in sorted_symbols[:10]:
        bar = "█" * int(data['bad_entry_pct'] / 5)
        lines.append(f"  {symbol:6} | {data['count']:3}건 | "
                    f"BAD_ENTRY: {data['bad_entry_pct']:5.1f}% {bar}")
    lines.append("")

    # 4. 변동성별
    lines.append("[4] 변동성 구간별 BAD_ENTRY 비율")
    lines.append("-" * 40)
    for label, data in stats.get("by_volatility", {}).items():
        bar = "█" * int(data['bad_entry_pct'] / 5)
        lines.append(f"  {label:18} | {data['count']:3}건 | "
                    f"BAD_ENTRY: {data['bad_entry_pct']:5.1f}% {bar}")
    lines.append("")

    # 5. 발견된 패턴
    lines.append("[5] 발견된 고위험 패턴 (BAD_ENTRY > 60%)")
    lines.append("-" * 40)
    patterns = stats.get("patterns", [])
    if patterns:
        for p in patterns:
            lines.append(f"  [{p['type']:10}] {p['condition']:20} | "
                        f"BAD_ENTRY: {p['bad_entry_pct']:.1f}% (n={p['sample_size']})")
    else:
        lines.append("  특이 패턴 없음")
    lines.append("")

    # 6. 권장 조치
    lines.append("[6] 권장 조치")
    lines.append("-" * 40)
    if patterns:
        lines.append("  다음 조건에서 진입 주의 필요:")
        for p in patterns[:3]:
            lines.append(f"    - {p['type']}: {p['condition']}")
    else:
        lines.append("  현재 데이터로는 명확한 패턴 미발견")
        lines.append("  추가 데이터 수집 필요")
    lines.append("")
    lines.append("=" * 70)

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="TIMEOUT 패턴 분석기")
    parser.add_argument("--trades", type=str, required=True, help="거래 CSV 파일")
    parser.add_argument("--ohlcv-dir", type=str, default=OHLCV_DIR, help="OHLCV 디렉토리")
    args = parser.parse_args()

    logger = setup_logger()

    logger.info("")
    logger.info("=" * 50)
    logger.info("  TIMEOUT 패턴 분석 시작")
    logger.info("=" * 50)

    # 분석 수행
    trades = analyze_trades(args.trades, args.ohlcv_dir, logger)

    if not trades:
        logger.info("분석할 TIMEOUT 거래가 없습니다.")
        return 1

    logger.info(f"분석 완료: {len(trades)}건 TIMEOUT")

    # 통계 생성
    stats = generate_statistics(trades, logger)

    # 저장
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # JSON
    json_path = os.path.join(OUTPUT_DIR, f"timeout_patterns_{timestamp}.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(stats, f, indent=2, ensure_ascii=False, default=str)

    # TXT 리포트
    report = format_report(stats, trades)
    txt_path = os.path.join(OUTPUT_DIR, f"timeout_patterns_{timestamp}.txt")
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(report)

    # 콘솔 출력
    print(report)

    logger.info("")
    logger.info(f"결과 저장: {json_path}")
    logger.info(f"리포트 저장: {txt_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
