# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/short_symbol_scanner.py

"""
SHORT 트랙 멀티심볼 스캐너 (P1-540)

거래량 + 변동성 기준으로 상위 N개 심볼을 자동 스캔하고
환경변수로 우선순위/제외/고정 심볼을 제어한다.

환경변수:
    SHORT_SCAN_ENABLED: 스캐너 활성화 여부 (기본: false)
    SHORT_SCAN_TOP_N: 상위 N개 선정 (기본: 20)
    SHORT_SCAN_LOOKBACK_HOURS: 거래량/변동성 계산 기간 (기본: 24)
    SHORT_PRIORITY_SYMBOLS: 우선 포함 심볼 (쉼표 구분)
    SHORT_EXCLUDE_SYMBOLS: 항상 제외 심볼 (쉼표 구분)

점수 로직:
    - 거래대금(24h) 정규화 점수: 70%
    - 변동률(24h) 정규화 점수: 30%
"""

import os
import time
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from datetime import datetime

import pyupbit
import pandas as pd


@dataclass
class SymbolScore:
    """심볼 점수"""
    symbol: str
    volume_krw_24h: float  # 24시간 거래대금 (KRW)
    volatility_24h: float  # 24시간 변동률 (%)
    volume_score: float  # 거래대금 점수 (0~100)
    volatility_score: float  # 변동성 점수 (0~100)
    total_score: float  # 종합 점수
    is_priority: bool = False  # 우선 심볼 여부
    analyzed_at: datetime = field(default_factory=datetime.now)


@dataclass
class ScanResult:
    """P1-541: 스캔 결과 + 메타정보"""
    symbols: List[str]  # 최종 심볼 리스트
    scores: List[SymbolScore]  # 점수 상세
    total_tickers: int  # 전체 티커 수
    excluded_count: int  # 제외된 심볼 수
    selected_symbol: str  # 최종 선택된 심볼
    source: str  # "priority" | "scanner" | "fallback"
    priority_rank: Optional[int] = None  # priority로 선택된 경우 랭킹


class ShortSymbolScanner:
    """
    SHORT 트랙 멀티심볼 스캐너

    사용법:
        scanner = ShortSymbolScanner()
        if scanner.enabled:
            symbols = scanner.scan()
        else:
            symbols = ["KRW-BTC"]  # 기본값
    """

    # 기본 제외 심볼 (스테이블코인 등)
    DEFAULT_EXCLUDE = [
        "KRW-USDT", "KRW-USDC", "KRW-DAI", "KRW-TUSD",
    ]

    def __init__(self):
        # 환경변수 파싱
        self.enabled = self._parse_bool("SHORT_SCAN_ENABLED", False)
        self.top_n = self._parse_int("SHORT_SCAN_TOP_N", 20)
        self.lookback_hours = self._parse_int("SHORT_SCAN_LOOKBACK_HOURS", 24)
        self.priority_symbols = self._parse_list("SHORT_PRIORITY_SYMBOLS", [])
        self.exclude_symbols = self._parse_list("SHORT_EXCLUDE_SYMBOLS", []) + self.DEFAULT_EXCLUDE

        # 스캔 결과 캐시
        self.scan_results: List[SymbolScore] = []
        self.last_scan_time: Optional[datetime] = None

        # 시작 로그
        if self.enabled:
            print(f"[SHORT_SCANNER] 활성화됨")
            print(f"  top_n={self.top_n}, lookback={self.lookback_hours}h")
            print(f"  priority={self.priority_symbols}")
            print(f"  exclude={self.exclude_symbols}")

    def _parse_bool(self, key: str, default: bool) -> bool:
        """환경변수를 bool로 파싱"""
        val = os.getenv(key, "").strip().lower()
        if val in ("true", "1", "yes"):
            return True
        if val in ("false", "0", "no"):
            return False
        return default

    def _parse_int(self, key: str, default: int) -> int:
        """환경변수를 int로 파싱"""
        val = os.getenv(key, "").strip()
        try:
            return int(val) if val else default
        except ValueError:
            return default

    def _parse_list(self, key: str, default: List[str]) -> List[str]:
        """환경변수를 리스트로 파싱 (쉼표 구분)"""
        val = os.getenv(key, "").strip()
        if not val:
            return default
        return [s.strip().upper() for s in val.split(",") if s.strip()]

    def get_all_krw_tickers(self) -> List[str]:
        """업비트 KRW 마켓 전체 티커 조회"""
        try:
            tickers = pyupbit.get_tickers(fiat="KRW")
            return tickers if tickers else []
        except Exception as e:
            print(f"[SHORT_SCANNER] 티커 조회 실패: {e}")
            return []

    def calculate_metrics(self, symbol: str) -> Optional[Dict]:
        """심볼의 거래대금/변동성 계산"""
        try:
            # 시간봉 데이터 조회
            count = self.lookback_hours + 1
            df = pyupbit.get_ohlcv(symbol, interval="minute60", count=count)
            if df is None or len(df) < 2:
                return None

            # 24시간 거래대금 (KRW)
            # 거래량 * 종가의 합계
            volume_krw_24h = (df['volume'] * df['close']).sum()

            # 24시간 변동률 (%)
            # (최고가 - 최저가) / 시작가 * 100
            high_24h = df['high'].max()
            low_24h = df['low'].min()
            open_24h = df['open'].iloc[0]
            volatility_24h = ((high_24h - low_24h) / open_24h * 100) if open_24h > 0 else 0

            return {
                "volume_krw_24h": volume_krw_24h,
                "volatility_24h": volatility_24h,
            }

        except Exception as e:
            print(f"[SHORT_SCANNER] {symbol} 지표 계산 실패: {e}")
            return None

    def calculate_scores(self, metrics_list: List[Tuple[str, Dict]]) -> List[SymbolScore]:
        """점수 정규화 및 계산"""
        if not metrics_list:
            return []

        # 최대/최소값 추출 (정규화용)
        volumes = [m["volume_krw_24h"] for _, m in metrics_list]
        volatilities = [m["volatility_24h"] for _, m in metrics_list]

        max_volume = max(volumes) if volumes else 1
        min_volume = min(volumes) if volumes else 0
        max_volatility = max(volatilities) if volatilities else 1
        min_volatility = min(volatilities) if volatilities else 0

        volume_range = max_volume - min_volume if max_volume > min_volume else 1
        volatility_range = max_volatility - min_volatility if max_volatility > min_volatility else 1

        results = []
        for symbol, metrics in metrics_list:
            # 정규화 점수 (0~100)
            volume_score = ((metrics["volume_krw_24h"] - min_volume) / volume_range) * 100
            volatility_score = ((metrics["volatility_24h"] - min_volatility) / volatility_range) * 100

            # 종합 점수: 거래대금 70% + 변동성 30%
            total_score = volume_score * 0.7 + volatility_score * 0.3

            # 우선 심볼 여부
            is_priority = symbol in self.priority_symbols

            results.append(SymbolScore(
                symbol=symbol,
                volume_krw_24h=metrics["volume_krw_24h"],
                volatility_24h=metrics["volatility_24h"],
                volume_score=volume_score,
                volatility_score=volatility_score,
                total_score=total_score,
                is_priority=is_priority,
            ))

        return results

    def scan(self, verbose: bool = True) -> List[str]:
        """
        스캔 실행 및 최종 심볼 리스트 반환

        Returns:
            SHORT 트랙 대상 심볼 리스트
        """
        if not self.enabled:
            return ["KRW-BTC"]  # 기본값

        if verbose:
            print(f"\n[SHORT_SCANNER] 스캔 시작")

        # 1. 전체 KRW 티커 조회
        all_tickers = self.get_all_krw_tickers()
        if not all_tickers:
            print(f"[SHORT_SCANNER] 티커 조회 실패, 기본값 사용")
            return ["KRW-BTC"]

        # 2. 제외 심볼 필터링
        filtered_tickers = [t for t in all_tickers if t not in self.exclude_symbols]
        if verbose:
            print(f"  전체: {len(all_tickers)}개, 필터 후: {len(filtered_tickers)}개")

        # 3. 각 심볼의 지표 계산
        metrics_list = []
        for i, symbol in enumerate(filtered_tickers):
            # API 레이트 리밋 방지
            if i > 0 and i % 10 == 0:
                time.sleep(0.5)

            metrics = self.calculate_metrics(symbol)
            if metrics:
                metrics_list.append((symbol, metrics))

        if verbose:
            print(f"  지표 계산 완료: {len(metrics_list)}개")

        # 4. 점수 계산
        scored = self.calculate_scores(metrics_list)

        # 5. 점수순 정렬 (우선 심볼은 최상위)
        scored.sort(key=lambda x: (not x.is_priority, -x.total_score))

        # 6. 우선 심볼 강제 포함
        final_symbols = []
        for s in self.priority_symbols:
            if s not in self.exclude_symbols:
                final_symbols.append(s)

        # 7. 나머지 상위 N개 추가 (중복 제외)
        for score in scored:
            if score.symbol not in final_symbols:
                final_symbols.append(score.symbol)
            if len(final_symbols) >= self.top_n:
                break

        # 캐시 저장
        self.scan_results = scored
        self.last_scan_time = datetime.now()

        # 결과 로그
        if verbose:
            print(f"\n[SHORT_SCANNER] 최종 심볼 ({len(final_symbols)}개):")
            for i, sym in enumerate(final_symbols[:10]):
                prefix = "★" if sym in self.priority_symbols else " "
                score_obj = next((s for s in scored if s.symbol == sym), None)
                if score_obj:
                    print(f"  {prefix} {i+1}. {sym}: 점수={score_obj.total_score:.1f}, "
                          f"거래대금={score_obj.volume_krw_24h/1e9:.1f}B, "
                          f"변동성={score_obj.volatility_24h:.2f}%")
                else:
                    print(f"  {prefix} {i+1}. {sym} (우선)")
            if len(final_symbols) > 10:
                print(f"  ... 외 {len(final_symbols) - 10}개")

        return final_symbols

    def get_default_symbol(self) -> str:
        """스캐너 비활성화 시 기본 심볼"""
        return "KRW-BTC"

    def scan_with_meta(self) -> ScanResult:
        """
        P1-541: 스캔 실행 및 메타정보 포함 결과 반환

        Returns:
            ScanResult: 심볼 리스트 + 메타정보
        """
        # 스캐너 비활성화 시 fallback
        if not self.enabled:
            return ScanResult(
                symbols=["KRW-BTC"],
                scores=[],
                total_tickers=0,
                excluded_count=0,
                selected_symbol="KRW-BTC",
                source="fallback",
            )

        # 1. 전체 KRW 티커 조회
        all_tickers = self.get_all_krw_tickers()
        if not all_tickers:
            return ScanResult(
                symbols=["KRW-BTC"],
                scores=[],
                total_tickers=0,
                excluded_count=0,
                selected_symbol="KRW-BTC",
                source="fallback",
            )

        total_tickers = len(all_tickers)

        # 2. 제외 심볼 필터링
        filtered_tickers = [t for t in all_tickers if t not in self.exclude_symbols]
        excluded_count = total_tickers - len(filtered_tickers)

        # 3. 각 심볼의 지표 계산
        metrics_list = []
        for i, symbol in enumerate(filtered_tickers):
            if i > 0 and i % 10 == 0:
                time.sleep(0.5)
            metrics = self.calculate_metrics(symbol)
            if metrics:
                metrics_list.append((symbol, metrics))

        # 4. 점수 계산
        scored = self.calculate_scores(metrics_list)

        # 5. 점수순 정렬 (우선 심볼은 최상위)
        scored.sort(key=lambda x: (not x.is_priority, -x.total_score))

        # 6. 우선 심볼 강제 포함
        final_symbols = []
        for s in self.priority_symbols:
            if s not in self.exclude_symbols:
                final_symbols.append(s)

        # 7. 나머지 상위 N개 추가 (중복 제외)
        for score in scored:
            if score.symbol not in final_symbols:
                final_symbols.append(score.symbol)
            if len(final_symbols) >= self.top_n:
                break

        # 캐시 저장
        self.scan_results = scored
        self.last_scan_time = datetime.now()

        # 8. 최종 선택 심볼 결정 + source 판단
        if not final_symbols:
            return ScanResult(
                symbols=["KRW-BTC"],
                scores=scored,
                total_tickers=total_tickers,
                excluded_count=excluded_count,
                selected_symbol="KRW-BTC",
                source="fallback",
            )

        selected = final_symbols[0]

        # source 판단: priority인지 scanner(점수 1위)인지
        if selected in self.priority_symbols:
            source = "priority"
            priority_rank = self.priority_symbols.index(selected) + 1
        else:
            source = "scanner"
            priority_rank = None

        return ScanResult(
            symbols=final_symbols,
            scores=scored,
            total_tickers=total_tickers,
            excluded_count=excluded_count,
            selected_symbol=selected,
            source=source,
            priority_rank=priority_rank,
        )


# 싱글톤 인스턴스
_scanner_instance: Optional[ShortSymbolScanner] = None


def get_short_symbol_scanner() -> ShortSymbolScanner:
    """ShortSymbolScanner 싱글톤 인스턴스 반환"""
    global _scanner_instance
    if _scanner_instance is None:
        _scanner_instance = ShortSymbolScanner()
    return _scanner_instance


# 테스트
if __name__ == "__main__":
    print("=" * 60)
    print("SHORT 멀티심볼 스캐너 테스트")
    print("=" * 60)

    # 테스트용 환경변수 설정
    os.environ["SHORT_SCAN_ENABLED"] = "true"
    os.environ["SHORT_SCAN_TOP_N"] = "10"
    os.environ["SHORT_PRIORITY_SYMBOLS"] = "KRW-BTC,KRW-ETH"
    os.environ["SHORT_EXCLUDE_SYMBOLS"] = "KRW-XRP"

    scanner = ShortSymbolScanner()
    symbols = scanner.scan()

    print(f"\n최종 심볼 리스트: {symbols}")
