# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/collect_ohlcv_12mo.py

"""
30분봉 데이터 수집기 (Walk-forward / 레짐 분석용)

목적:
- 6~24개월 30분봉 데이터 수집
- 상세 로그 기록 (진행률, API 호출, 에러)
- 백테스트 Walk-forward / 레짐 분리 분석용

사용법:
    python scripts/collect_ohlcv_12mo.py --months 12
    python scripts/collect_ohlcv_12mo.py --symbol KRW-BTC --months 6
    python scripts/collect_ohlcv_12mo.py --symbols BTC,ETH,SOL --months 12
    python scripts/collect_ohlcv_12mo.py --start 2024-02-01 --end 2025-12-31 --all32

출력:
    archive/ohlcv/{SYMBOL}_30m_{期間}.csv
    logs/ohlcv_collect_{timestamp}.log
"""

import os
import sys
import time
import logging
import argparse
from datetime import datetime, timedelta
from typing import List, Optional

import pandas as pd

try:
    import pyupbit
except ImportError as e:
    print(f"ERROR: pyupbit 설치 필요: pip install pyupbit")
    sys.exit(1)

# 프로젝트 루트 설정
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# 디렉토리 설정
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "archive", "ohlcv")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# 기본 심볼 목록 (17개)
DEFAULT_SYMBOLS = [
    "KRW-BTC", "KRW-ETH",  # LONG
    "KRW-SOL", "KRW-SEI", "KRW-PEPE", "KRW-SUI", "KRW-AVAX",  # HIGH_VOL
    "KRW-LINK", "KRW-NEAR", "KRW-APT", "KRW-OP", "KRW-POL",   # MID_VOL
    "KRW-ADA", "KRW-BCH", "KRW-XLM", "KRW-TRX", "KRW-ETC"     # LOW_VOL
]

# 확장 심볼 목록 (32개 = BTC, ETH + 30 알트)
EXTENDED_SYMBOLS = [
    "KRW-BTC", "KRW-ETH",  # LONG (2)
    # 기존 알트 (15)
    "KRW-SOL", "KRW-SEI", "KRW-PEPE", "KRW-SUI", "KRW-AVAX",
    "KRW-LINK", "KRW-NEAR", "KRW-APT", "KRW-OP", "KRW-POL",
    "KRW-ADA", "KRW-BCH", "KRW-XLM", "KRW-TRX", "KRW-ETC",
    # 추가 알트 (15)
    "KRW-XRP", "KRW-DOGE", "KRW-SHIB", "KRW-DOT", "KRW-ATOM",
    "KRW-SAND", "KRW-MANA", "KRW-AXS", "KRW-AAVE", "KRW-UNI",
    "KRW-STX", "KRW-HBAR", "KRW-ICP", "KRW-FIL", "KRW-KLAY"
]

# 우선순위 심볼 (먼저 수집)
PRIORITY_SYMBOLS = ["KRW-BTC", "KRW-ETH", "KRW-SOL"]


def setup_logger(log_file: str) -> logging.Logger:
    """상세 로거 설정"""
    logger = logging.getLogger("ohlcv_collector")
    logger.setLevel(logging.DEBUG)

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


def fetch_ohlcv_with_logging(
    symbol: str,
    logger: logging.Logger,
    months: int = None,
    start_date: datetime = None,
    end_date: datetime = None,
    sleep_sec: float = 0.2
) -> Optional[pd.DataFrame]:
    """
    30분봉 데이터 수집 (상세 로그 포함)

    Args:
        symbol: 심볼 (예: KRW-BTC)
        logger: 로거
        months: 수집 기간 (월) - start_date/end_date 없을 때 사용
        start_date: 시작일 (직접 지정)
        end_date: 종료일 (직접 지정)
        sleep_sec: API 호출 간격

    Returns:
        pd.DataFrame or None
    """
    # 날짜 결정: 직접 지정 > months 기반
    if end_date is None:
        end_date = datetime.now()
    if start_date is None:
        if months:
            start_date = end_date - timedelta(days=months * 30)
        else:
            start_date = end_date - timedelta(days=365)  # 기본 1년

    # 예상 봉 수: 30분봉 = 48개/일
    days_diff = (end_date - start_date).days
    expected_candles = days_diff * 48

    logger.info(f"")
    logger.info(f"{'='*60}")
    logger.info(f"[{symbol}] 수집 시작")
    logger.info(f"  기간: {start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d')} ({days_diff}일)")
    logger.info(f"  예상 봉 수: {expected_candles:,}개")
    logger.info(f"{'='*60}")

    all_dfs = []
    # pyupbit API는 현재 시점부터 역순으로만 가져올 수 있음
    # end_date가 과거면 나중에 필터링
    to_date = None
    total_collected = 0
    api_calls = 0
    errors = 0
    prev_oldest = None  # 무한루프 감지용
    same_oldest_count = 0  # 같은 oldest 연속 횟수

    while True:
        try:
            api_calls += 1

            if to_date:
                df = pyupbit.get_ohlcv(symbol, interval="minute30", count=200, to=to_date)
            else:
                df = pyupbit.get_ohlcv(symbol, interval="minute30", count=200)

            if df is None or df.empty:
                logger.warning(f"  API 응답 없음 (call #{api_calls})")
                break

            df = df.sort_index()
            all_dfs.append(df)

            batch_size = len(df)
            total_collected += batch_size
            oldest = df.index[0].to_pydatetime()
            newest = df.index[-1].to_pydatetime()

            # 무한루프 감지: oldest가 변경되지 않으면 상장일 도달
            if prev_oldest is not None and oldest == prev_oldest:
                same_oldest_count += 1
                if same_oldest_count >= 3:
                    logger.warning(f"  상장일 도달 감지: {oldest.strftime('%Y-%m-%d')} (더 이전 데이터 없음)")
                    break
            else:
                same_oldest_count = 0
            prev_oldest = oldest

            # 진행률 계산
            progress = min(100, (total_collected / expected_candles) * 100)

            logger.debug(
                f"  API #{api_calls:>3}: {batch_size}개 | "
                f"총 {total_collected:>6,}개 ({progress:>5.1f}%) | "
                f"{oldest.strftime('%Y-%m-%d %H:%M')} ~ {newest.strftime('%Y-%m-%d %H:%M')}"
            )

            # 10회마다 콘솔 진행률 출력
            if api_calls % 10 == 0:
                logger.info(f"  진행: {total_collected:,}개 수집됨 ({progress:.1f}%)")

            # 시작 날짜 도달 확인
            if oldest <= start_date:
                logger.debug(f"  목표 시작일 도달: {oldest}")
                break

            # 다음 페이지
            to_date = oldest - timedelta(minutes=30)
            time.sleep(sleep_sec)

        except Exception as e:
            errors += 1
            logger.error(f"  API #{api_calls} 에러: {e}")
            if errors >= 5:
                logger.error(f"  에러 5회 초과, 중단")
                break
            time.sleep(1)

    if not all_dfs:
        logger.error(f"[{symbol}] 데이터 수집 실패")
        return None

    # 병합 및 정리
    merged = pd.concat(all_dfs).sort_index()
    merged = merged[~merged.index.duplicated(keep="last")]
    merged = merged[(merged.index >= start_date) & (merged.index <= end_date)]

    logger.info(f"")
    logger.info(f"[{symbol}] 수집 완료")
    logger.info(f"  총 API 호출: {api_calls}회")
    logger.info(f"  에러 발생: {errors}회")
    logger.info(f"  최종 봉 수: {len(merged):,}개")
    logger.info(f"  실제 기간: {merged.index[0]} ~ {merged.index[-1]}")

    return merged


def calculate_indicators(df: pd.DataFrame, logger: logging.Logger) -> pd.DataFrame:
    """기술적 지표 계산"""
    if df.empty:
        return df

    logger.debug("  지표 계산 중...")

    # MA
    df['ma20'] = df['close'].rolling(20).mean()
    df['ma60'] = df['close'].rolling(60).mean()

    # RSI (14)
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
    rs = gain / loss
    df['rsi'] = 100 - (100 / (1 + rs))

    # 변동률
    df['change_pct'] = df['close'].pct_change() * 100

    # 추세 필터
    df['uptrend'] = (df['ma20'] >= df['ma60']).astype(int)

    # 거래량 MA
    df['volume_ma20'] = df['volume'].rolling(20).mean()

    logger.debug("  지표 계산 완료 (MA20, MA60, RSI14, volume_ma20)")

    return df


def main():
    parser = argparse.ArgumentParser(description="30분봉 데이터 수집기")
    parser.add_argument("--symbol", type=str, help="단일 심볼 (예: KRW-BTC)")
    parser.add_argument("--symbols", type=str, help="심볼 목록 (쉼표 구분, 예: BTC,ETH,SOL)")
    parser.add_argument("--months", type=int, default=None, help="수집 기간 (월)")
    parser.add_argument("--start", type=str, help="시작일 (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, help="종료일 (YYYY-MM-DD)")
    parser.add_argument("--sleep", type=float, default=0.2, help="API 호출 간격 (초)")
    parser.add_argument("--priority-only", action="store_true", help="우선순위 심볼만 수집")
    parser.add_argument("--all", action="store_true", help="기본 17개 심볼 수집")
    parser.add_argument("--all32", action="store_true", help="확장 32개 심볼 수집")
    args = parser.parse_args()

    # 날짜 파싱
    start_date = datetime.strptime(args.start, "%Y-%m-%d") if args.start else None
    end_date = datetime.strptime(args.end, "%Y-%m-%d") if args.end else None

    # 로그 파일 설정
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOG_DIR, f"ohlcv_collect_{timestamp}.log")
    logger = setup_logger(log_file)

    # 심볼 결정
    if args.symbol:
        symbols = [args.symbol if args.symbol.startswith("KRW-") else f"KRW-{args.symbol}"]
    elif args.symbols:
        symbols = [f"KRW-{s.strip()}" if not s.strip().startswith("KRW-") else s.strip()
                   for s in args.symbols.split(",")]
    elif args.priority_only:
        symbols = PRIORITY_SYMBOLS
    elif args.all32:
        symbols = EXTENDED_SYMBOLS
    elif args.all:
        symbols = DEFAULT_SYMBOLS
    else:
        symbols = PRIORITY_SYMBOLS  # 기본값: 우선순위만

    # 기간 문자열 생성 (파일명용)
    if start_date and end_date:
        period_str = f"{start_date.strftime('%Y%m')}-{end_date.strftime('%Y%m')}"
        period_months = (end_date.year - start_date.year) * 12 + (end_date.month - start_date.month)
    else:
        period_str = f"{args.months or 12}mo"
        period_months = args.months or 12

    logger.info("")
    logger.info("=" * 70)
    logger.info("  30분봉 데이터 수집기 (Walk-forward / 레짐 분석용)")
    logger.info("=" * 70)
    logger.info(f"  시작 시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if start_date and end_date:
        logger.info(f"  수집 기간: {start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d')} ({period_months}개월)")
    else:
        logger.info(f"  수집 기간: {args.months or 12}개월")
    logger.info(f"  대상 심볼: {len(symbols)}개")
    logger.info(f"  심볼 목록: {', '.join(symbols)}")
    logger.info(f"  출력 디렉토리: {OUTPUT_DIR}")
    logger.info(f"  로그 파일: {log_file}")
    logger.info("=" * 70)

    results = []

    for i, symbol in enumerate(symbols, 1):
        logger.info(f"\n[{i}/{len(symbols)}] {symbol} 처리 중...")

        try:
            # 데이터 수집
            df = fetch_ohlcv_with_logging(
                symbol, logger,
                months=args.months,
                start_date=start_date,
                end_date=end_date,
                sleep_sec=args.sleep
            )

            if df is None or df.empty:
                results.append({"symbol": symbol, "status": "FAILED", "rows": 0})
                continue

            # 지표 계산
            df = calculate_indicators(df, logger)

            # 저장
            clean_symbol = symbol.replace("KRW-", "")
            filename = f"{clean_symbol}_30m_{period_str}.csv"
            filepath = os.path.join(OUTPUT_DIR, filename)
            df.to_csv(filepath)

            logger.info(f"  저장 완료: {filepath}")
            results.append({
                "symbol": symbol,
                "status": "OK",
                "rows": len(df),
                "start": df.index[0].strftime("%Y-%m-%d"),
                "end": df.index[-1].strftime("%Y-%m-%d")
            })

        except Exception as e:
            logger.error(f"  [ERROR] {symbol}: {e}")
            results.append({"symbol": symbol, "status": "ERROR", "rows": 0, "error": str(e)})

        # 심볼 간 간격
        time.sleep(0.5)

    # 최종 요약
    logger.info("")
    logger.info("=" * 70)
    logger.info("  수집 완료 요약")
    logger.info("=" * 70)

    success = [r for r in results if r["status"] == "OK"]
    failed = [r for r in results if r["status"] != "OK"]

    logger.info(f"  성공: {len(success)}/{len(results)}개")
    logger.info(f"  실패: {len(failed)}/{len(results)}개")
    logger.info("")

    for r in results:
        if r["status"] == "OK":
            logger.info(f"  ✅ {r['symbol']}: {r['rows']:,}개 ({r['start']} ~ {r['end']})")
        else:
            logger.info(f"  ❌ {r['symbol']}: {r['status']}")

    logger.info("")
    logger.info(f"  종료 시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"  로그 파일: {log_file}")
    logger.info("=" * 70)

    return 0 if len(failed) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
