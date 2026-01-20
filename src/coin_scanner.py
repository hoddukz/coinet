# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/coin_scanner.py

"""
멀티 코인 스캐너
- 업비트 상위 코인 스캔
- 기술적 지표 기반 점수 계산
- 매매 기회가 높은 코인 선택

점수 계산 기준:
1. RSI 점수: 과매도(30 이하) → 높은 점수
2. 추세 점수: 상승 추세 → 높은 점수
3. 거래량 점수: 거래량 증가 → 높은 점수
4. 변동성 점수: 적절한 변동성 → 높은 점수
"""

import os
import time
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from datetime import datetime

import pyupbit
import pandas as pd
import numpy as np


@dataclass
class CoinScore:
    """코인 점수"""
    symbol: str
    name: str
    current_price: float

    # 지표
    rsi: float = 50.0
    trend: str = "NEUTRAL"  # UPTREND, DOWNTREND, NEUTRAL
    volume_ratio: float = 1.0  # 최근 거래량 / 평균 거래량
    price_change_24h: float = 0.0
    volatility: float = 0.0

    # 점수 (0~100)
    rsi_score: float = 0.0
    trend_score: float = 0.0
    volume_score: float = 0.0
    volatility_score: float = 0.0
    total_score: float = 0.0

    # 매매 신호
    signal: str = "HOLD"  # BUY, SELL, HOLD
    signal_strength: float = 0.0  # 신호 강도 (0~1)

    # 메타
    analyzed_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "price": self.current_price,
            "rsi": self.rsi,
            "trend": self.trend,
            "volume_ratio": self.volume_ratio,
            "change_24h": self.price_change_24h,
            "total_score": self.total_score,
            "signal": self.signal,
        }


class CoinScanner:
    """
    멀티 코인 스캐너

    사용법:
        scanner = CoinScanner(top_n=20)
        results = scanner.scan()
        best_coin = scanner.get_best_coin()
    """

    # 제외할 코인 (스테이블코인, 유동성 낮은 코인 등)
    EXCLUDE_COINS = [
        "KRW-USDT", "KRW-USDC", "KRW-DAI", "KRW-TUSD",  # 스테이블코인
    ]

    # 포함할 상위 코인 (시가총액 기준)
    TOP_COINS = [
        "KRW-BTC", "KRW-ETH", "KRW-XRP", "KRW-SOL", "KRW-DOGE",
        "KRW-ADA", "KRW-AVAX", "KRW-DOT", "KRW-LINK", "KRW-MATIC",
        "KRW-ATOM", "KRW-UNI", "KRW-ETC", "KRW-AAVE", "KRW-SAND",
        "KRW-MANA", "KRW-AXS", "KRW-NEAR", "KRW-APT", "KRW-ARB",
    ]

    def __init__(
        self,
        top_n: int = 10,
        use_top_coins: bool = True,
        min_volume_krw: float = 1_000_000_000,  # 최소 거래대금 10억
    ):
        """
        Args:
            top_n: 스캔할 상위 코인 수
            use_top_coins: TOP_COINS 리스트 사용 여부
            min_volume_krw: 최소 일일 거래대금 (원)
        """
        self.top_n = top_n
        self.use_top_coins = use_top_coins
        self.min_volume_krw = min_volume_krw

        self.scan_results: List[CoinScore] = []
        self.last_scan_time: Optional[datetime] = None

    def get_target_coins(self) -> List[str]:
        """스캔할 코인 목록 가져오기"""
        if self.use_top_coins:
            # 미리 정의된 상위 코인 사용
            return self.TOP_COINS[:self.top_n]

        # 업비트에서 거래대금 기준 상위 코인 조회
        try:
            tickers = pyupbit.get_tickers(fiat="KRW")
            if not tickers:
                return self.TOP_COINS[:self.top_n]

            # 거래대금 조회
            ticker_info = pyupbit.get_current_price(tickers)

            # 제외 코인 필터링
            valid_tickers = [
                t for t in tickers
                if t not in self.EXCLUDE_COINS
            ]

            return valid_tickers[:self.top_n]

        except Exception as e:
            print(f"[CoinScanner] 코인 목록 조회 실패: {e}")
            return self.TOP_COINS[:self.top_n]

    def calculate_indicators(self, symbol: str) -> Optional[Dict]:
        """코인의 기술적 지표 계산"""
        try:
            # 일봉 데이터 조회 (60일)
            df = pyupbit.get_ohlcv(symbol, interval="day", count=60)
            if df is None or len(df) < 20:
                return None

            # 현재가
            current_price = df['close'].iloc[-1]

            # RSI (14일)
            rsi = self._calculate_rsi(df['close'], period=14)

            # 이동평균
            ma5 = df['close'].rolling(5).mean().iloc[-1]
            ma20 = df['close'].rolling(20).mean().iloc[-1]
            ma60 = df['close'].rolling(60).mean().iloc[-1] if len(df) >= 60 else ma20

            # 추세 판단
            if current_price > ma5 > ma20:
                trend = "UPTREND"
            elif current_price < ma5 < ma20:
                trend = "DOWNTREND"
            else:
                trend = "NEUTRAL"

            # 거래량 비율 (최근 5일 평균 / 전체 평균)
            recent_volume = df['volume'].tail(5).mean()
            avg_volume = df['volume'].mean()
            volume_ratio = recent_volume / avg_volume if avg_volume > 0 else 1.0

            # 24시간 변화율
            if len(df) >= 2:
                price_change_24h = (df['close'].iloc[-1] - df['close'].iloc[-2]) / df['close'].iloc[-2]
            else:
                price_change_24h = 0.0

            # 변동성 (20일 표준편차 / 평균)
            returns = df['close'].pct_change().dropna()
            volatility = returns.tail(20).std() * 100 if len(returns) >= 20 else 0.0

            # 일일 거래대금
            daily_volume_krw = df['close'].iloc[-1] * df['volume'].iloc[-1]

            return {
                "current_price": current_price,
                "rsi": rsi,
                "trend": trend,
                "ma5": ma5,
                "ma20": ma20,
                "ma60": ma60,
                "volume_ratio": volume_ratio,
                "price_change_24h": price_change_24h,
                "volatility": volatility,
                "daily_volume_krw": daily_volume_krw,
            }

        except Exception as e:
            print(f"[CoinScanner] {symbol} 지표 계산 실패: {e}")
            return None

    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> float:
        """RSI 계산"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()

        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))

        return rsi.iloc[-1] if not pd.isna(rsi.iloc[-1]) else 50.0

    def calculate_score(self, indicators: Dict) -> Tuple[float, float, float, float, float]:
        """
        지표 기반 점수 계산

        Returns:
            (rsi_score, trend_score, volume_score, volatility_score, total_score)
        """
        # 1. RSI 점수 (0~100)
        # RSI 30 이하 → 100점 (과매도, 매수 기회)
        # RSI 70 이상 → 0점 (과매수, 위험)
        # RSI 50 → 50점 (중립)
        rsi = indicators.get("rsi", 50)
        if rsi <= 30:
            rsi_score = 100
        elif rsi >= 70:
            rsi_score = 0
        elif rsi < 50:
            rsi_score = 50 + (50 - rsi) * 2.5  # 30~50 → 100~50
        else:
            rsi_score = 50 - (rsi - 50) * 2.5  # 50~70 → 50~0

        # 2. 추세 점수 (0~100)
        trend = indicators.get("trend", "NEUTRAL")
        if trend == "UPTREND":
            trend_score = 80
        elif trend == "DOWNTREND":
            trend_score = 20
        else:
            trend_score = 50

        # 3. 거래량 점수 (0~100)
        # 거래량 증가 → 높은 점수
        volume_ratio = indicators.get("volume_ratio", 1.0)
        if volume_ratio >= 2.0:
            volume_score = 100
        elif volume_ratio >= 1.5:
            volume_score = 80
        elif volume_ratio >= 1.0:
            volume_score = 60
        elif volume_ratio >= 0.5:
            volume_score = 40
        else:
            volume_score = 20

        # 4. 변동성 점수 (0~100)
        # 적절한 변동성 (2~5%) → 높은 점수
        volatility = indicators.get("volatility", 0)
        if 2 <= volatility <= 5:
            volatility_score = 80
        elif 1 <= volatility < 2 or 5 < volatility <= 8:
            volatility_score = 60
        elif volatility < 1:
            volatility_score = 30  # 너무 낮은 변동성
        else:
            volatility_score = 40  # 너무 높은 변동성

        # 종합 점수 (가중 평균)
        # RSI: 40%, 추세: 30%, 거래량: 20%, 변동성: 10%
        total_score = (
            rsi_score * 0.40 +
            trend_score * 0.30 +
            volume_score * 0.20 +
            volatility_score * 0.10
        )

        return rsi_score, trend_score, volume_score, volatility_score, total_score

    def determine_signal(self, indicators: Dict, total_score: float) -> Tuple[str, float]:
        """
        매매 신호 결정

        Returns:
            (signal, strength)
        """
        rsi = indicators.get("rsi", 50)
        trend = indicators.get("trend", "NEUTRAL")
        volume_ratio = indicators.get("volume_ratio", 1.0)

        # BUY 신호 조건
        buy_conditions = 0
        if rsi <= 35:  # 과매도
            buy_conditions += 2
        elif rsi <= 45:
            buy_conditions += 1

        if trend == "UPTREND":
            buy_conditions += 2
        elif trend == "NEUTRAL":
            buy_conditions += 1

        if volume_ratio >= 1.2:  # 거래량 증가
            buy_conditions += 1

        # SELL 신호 조건
        sell_conditions = 0
        if rsi >= 70:  # 과매수
            sell_conditions += 2
        elif rsi >= 60:
            sell_conditions += 1

        if trend == "DOWNTREND":
            sell_conditions += 2

        # 신호 결정
        if buy_conditions >= 4 and total_score >= 60:
            return "BUY", min(buy_conditions / 5, 1.0)
        elif sell_conditions >= 3:
            return "SELL", min(sell_conditions / 4, 1.0)
        else:
            return "HOLD", 0.5

    def scan(self, verbose: bool = True) -> List[CoinScore]:
        """
        전체 코인 스캔

        Returns:
            점수순으로 정렬된 CoinScore 리스트
        """
        if verbose:
            print(f"\n{'='*60}")
            print("🔍 멀티 코인 스캔 시작")
            print(f"{'='*60}")

        target_coins = self.get_target_coins()
        if verbose:
            print(f"스캔 대상: {len(target_coins)}개 코인")

        results = []

        for i, symbol in enumerate(target_coins):
            try:
                # API 레이트 리밋 방지
                if i > 0:
                    time.sleep(0.2)

                # 지표 계산
                indicators = self.calculate_indicators(symbol)
                if indicators is None:
                    continue

                # 최소 거래대금 필터
                if indicators.get("daily_volume_krw", 0) < self.min_volume_krw:
                    if verbose:
                        print(f"  {symbol}: 거래대금 부족, 스킵")
                    continue

                # 점수 계산
                rsi_score, trend_score, volume_score, volatility_score, total_score = \
                    self.calculate_score(indicators)

                # 신호 결정
                signal, signal_strength = self.determine_signal(indicators, total_score)

                # 코인 이름 추출
                coin_name = symbol.replace("KRW-", "")

                # 결과 저장
                score = CoinScore(
                    symbol=symbol,
                    name=coin_name,
                    current_price=indicators["current_price"],
                    rsi=indicators["rsi"],
                    trend=indicators["trend"],
                    volume_ratio=indicators["volume_ratio"],
                    price_change_24h=indicators["price_change_24h"],
                    volatility=indicators["volatility"],
                    rsi_score=rsi_score,
                    trend_score=trend_score,
                    volume_score=volume_score,
                    volatility_score=volatility_score,
                    total_score=total_score,
                    signal=signal,
                    signal_strength=signal_strength,
                )
                results.append(score)

                if verbose:
                    signal_emoji = {"BUY": "🟢", "SELL": "🔴", "HOLD": "⏸️"}.get(signal, "")
                    print(f"  {coin_name:6} | RSI: {indicators['rsi']:5.1f} | "
                          f"{indicators['trend']:10} | 점수: {total_score:5.1f} | {signal_emoji} {signal}")

            except Exception as e:
                print(f"[CoinScanner] {symbol} 스캔 실패: {e}")

        # 점수순 정렬
        results.sort(key=lambda x: x.total_score, reverse=True)

        self.scan_results = results
        self.last_scan_time = datetime.now()

        if verbose:
            print(f"\n스캔 완료: {len(results)}개 코인 분석됨")
            print(f"{'='*60}\n")

        return results

    def get_best_coin(self, signal_filter: str = None) -> Optional[CoinScore]:
        """
        가장 점수가 높은 코인 반환

        Args:
            signal_filter: "BUY", "SELL" 등 특정 신호만 필터링
        """
        if not self.scan_results:
            return None

        if signal_filter:
            filtered = [c for c in self.scan_results if c.signal == signal_filter]
            return filtered[0] if filtered else None

        return self.scan_results[0]

    def get_buy_candidates(self, min_score: float = 60) -> List[CoinScore]:
        """BUY 신호가 있는 코인들 반환"""
        return [
            c for c in self.scan_results
            if c.signal == "BUY" and c.total_score >= min_score
        ]

    def print_summary(self):
        """스캔 결과 요약 출력"""
        if not self.scan_results:
            print("스캔 결과가 없습니다. scan()을 먼저 실행하세요.")
            return

        print(f"\n{'='*70}")
        print("📊 코인 스캔 결과 요약")
        print(f"{'='*70}")
        print(f"{'순위':^4} | {'코인':^6} | {'가격':^15} | {'RSI':^6} | {'추세':^10} | {'점수':^6} | {'신호':^6}")
        print(f"{'-'*70}")

        for i, coin in enumerate(self.scan_results[:10], 1):
            signal_emoji = {"BUY": "🟢", "SELL": "🔴", "HOLD": "⏸️"}.get(coin.signal, "")
            print(f"{i:^4} | {coin.name:^6} | {coin.current_price:>13,.0f}원 | "
                  f"{coin.rsi:>5.1f} | {coin.trend:^10} | {coin.total_score:>5.1f} | {signal_emoji} {coin.signal}")

        # BUY 신호 코인
        buy_coins = self.get_buy_candidates()
        if buy_coins:
            print(f"\n🟢 BUY 신호 코인: {', '.join(c.name for c in buy_coins)}")
        else:
            print(f"\n⏸️ BUY 신호 코인 없음")

        print(f"{'='*70}\n")


# 테스트
if __name__ == "__main__":
    print("=" * 60)
    print("멀티 코인 스캐너 테스트")
    print("=" * 60)

    scanner = CoinScanner(top_n=10)
    results = scanner.scan()

    scanner.print_summary()

    # 최고 점수 코인
    best = scanner.get_best_coin()
    if best:
        print(f"\n🏆 최고 점수 코인: {best.name}")
        print(f"   점수: {best.total_score:.1f}")
        print(f"   신호: {best.signal}")
        print(f"   RSI: {best.rsi:.1f}")
        print(f"   추세: {best.trend}")

    # BUY 후보
    buy_candidates = scanner.get_buy_candidates()
    if buy_candidates:
        print(f"\n🟢 BUY 후보:")
        for c in buy_candidates:
            print(f"   - {c.name}: 점수 {c.total_score:.1f}, RSI {c.rsi:.1f}")
