# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/market_analyzer.py

"""
Market Analyzer
- 시장 데이터 수집 및 AI 전달용 컨텍스트 생성
- 기술적 지표 계산
- 뉴스 수집 (선택)
"""

import os
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta

import pandas as pd
import numpy as np
import pyupbit

from .database import Database
from .collector import Collector
from .ai.base_provider import MarketContext
from .news_filter import NewsFilter, NewsFilterResult


class MarketAnalyzer:
    """
    시장 분석기

    역할:
    1. 최신 가격 데이터 수집
    2. 기술적 지표 계산 (RSI, MA, 볼린저밴드 등)
    3. AI에게 전달할 MarketContext 생성
    """

    def __init__(self, symbol: str = "KRW-BTC", ai_provider=None):
        self.symbol = symbol
        self.db = Database()
        self.collector = Collector(symbol=symbol)
        self.news_filter = NewsFilter(ai_provider=ai_provider)

    def get_market_context(
        self,
        balance: float = 0,
        holdings: Dict[str, float] = None,
        include_news: bool = False,
    ) -> MarketContext:
        """
        AI에게 전달할 시장 컨텍스트 생성

        Args:
            balance: 보유 원화
            holdings: 보유 코인 현황 {symbol: quantity}
            include_news: 뉴스 포함 여부

        Returns:
            MarketContext: AI 분석용 컨텍스트
        """
        # 1. 최신 데이터 업데이트 시도
        try:
            self.collector.update_latest_data()
        except Exception as e:
            print(f"[MarketAnalyzer] DB 업데이트 실패, 실시간 데이터 사용: {e}")

        # 2. 데이터 로드 (최근 100개 봉)
        df = self.db.get_ohlcv(self.symbol, limit=100)

        # DB가 비어있으면 pyupbit에서 직접 가져오기
        if df.empty:
            print(f"[MarketAnalyzer] ⚠️ DB가 비어있습니다, pyupbit에서 직접 수집: {self.symbol}")
            df = self._fetch_live_data(count=200)
            if df is None or df.empty:
                raise ValueError(f"데이터가 없습니다: {self.symbol}")

            # P1-502: DB에 수집된 데이터 영속 저장
            try:
                data_list = []
                for _, row in df.iterrows():
                    data_list.append({
                        'timestamp': str(row['timestamp']),
                        'symbol': self.symbol,
                        'open': float(row['open']),
                        'high': float(row['high']),
                        'low': float(row['low']),
                        'close': float(row['close']),
                        'volume': float(row['volume'])
                    })
                saved_rows = self.db.insert_ohlcv(data_list)
                print(f"[MarketAnalyzer] ✅ DB 저장 완료: saved_rows={saved_rows}, symbol={self.symbol}")
            except Exception as e:
                print(f"[MarketAnalyzer] ⚠️ DB 저장 실패 (분석은 계속): {e}")

        # 3. 지표 계산
        df = self._calculate_indicators(df)

        # 4. 현재가
        current_price = float(df['close'].iloc[-1])

        # 5. 가격 히스토리 (최근 24개)
        price_history = self._format_price_history(df.tail(24))

        # 6. 지표 추출
        indicators = self._extract_indicators(df)

        # 7. 뉴스 (선택)
        news = None
        if include_news:
            news = self._fetch_news()

        return MarketContext(
            symbol=self.symbol,
            current_price=current_price,
            price_history=price_history,
            indicators=indicators,
            news=news,
            holdings=holdings or {},
            balance=balance,
        )

    def _calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """기술적 지표 계산"""
        df = df.copy()

        # 이동평균선
        df['MA5'] = df['close'].rolling(window=5).mean()
        df['MA20'] = df['close'].rolling(window=20).mean()
        df['MA60'] = df['close'].rolling(window=60).mean()

        # MA 기울기 (20봉 기준)
        df['MA20_slope'] = (df['MA20'] - df['MA20'].shift(1)) / df['MA20'].shift(1)

        # RSI
        df['RSI'] = self._calculate_rsi(df['close'], period=14)

        # 볼린저 밴드
        df['BB_middle'] = df['close'].rolling(window=20).mean()
        df['BB_std'] = df['close'].rolling(window=20).std()
        df['BB_upper'] = df['BB_middle'] + (df['BB_std'] * 2)
        df['BB_lower'] = df['BB_middle'] - (df['BB_std'] * 2)

        # 거래량 이동평균
        df['volume_ma'] = df['volume'].rolling(window=20).mean()
        df['volume_ratio'] = df['volume'] / df['volume_ma']

        # 가격 변화율
        df['price_change'] = df['close'].pct_change()
        df['price_change_24h'] = df['close'].pct_change(periods=6)  # 4시간봉 6개 = 24시간

        # P1-565: 24시간 거래대금 (KRW)
        df['volume_krw'] = df['volume'] * df['close']
        df['volume_24h_krw'] = df['volume_krw'].rolling(window=6).sum()  # 4시간봉 6개 = 24시간

        return df

    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> pd.Series:
        """RSI 계산"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()

        rs = gain / loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))

        return rsi.fillna(50)

    def _fetch_live_data(self, count: int = 200) -> Optional[pd.DataFrame]:
        """
        pyupbit에서 실시간 데이터 직접 수집 (DB 없이)
        멀티 코인 모드에서 DB에 데이터 없는 코인용
        """
        try:
            # 1시간봉 데이터 수집
            df = pyupbit.get_ohlcv(
                ticker=self.symbol,
                interval="minute60",
                count=count
            )

            if df is None or df.empty:
                return None

            # 인덱스를 timestamp 컬럼으로 변환
            df = df.reset_index()
            df = df.rename(columns={'index': 'timestamp'})

            # 컬럼명 소문자 변환
            df.columns = df.columns.str.lower()

            print(f"[MarketAnalyzer] {self.symbol} 실시간 데이터 {len(df)}개 수집 완료")
            return df

        except Exception as e:
            print(f"[MarketAnalyzer] 실시간 데이터 수집 실패: {e}")
            return None

    def _format_price_history(self, df: pd.DataFrame) -> List[Dict[str, Any]]:
        """가격 히스토리를 딕셔너리 리스트로 변환"""
        history = []
        for _, row in df.iterrows():
            history.append({
                'timestamp': str(row.get('timestamp', '')),
                'open': float(row['open']),
                'high': float(row['high']),
                'low': float(row['low']),
                'close': float(row['close']),
                'volume': float(row['volume']),
            })
        return history

    def _extract_indicators(self, df: pd.DataFrame) -> Dict[str, float]:
        """최신 지표 추출"""
        latest = df.iloc[-1]

        indicators = {
            'MA5': float(latest.get('MA5', 0)) if pd.notna(latest.get('MA5')) else None,
            'MA20': float(latest.get('MA20', 0)) if pd.notna(latest.get('MA20')) else None,
            'MA60': float(latest.get('MA60', 0)) if pd.notna(latest.get('MA60')) else None,
            'MA20_slope': float(latest.get('MA20_slope', 0)) if pd.notna(latest.get('MA20_slope')) else None,
            'RSI': float(latest.get('RSI', 50)) if pd.notna(latest.get('RSI')) else 50,
            'BB_upper': float(latest.get('BB_upper', 0)) if pd.notna(latest.get('BB_upper')) else None,
            'BB_lower': float(latest.get('BB_lower', 0)) if pd.notna(latest.get('BB_lower')) else None,
            'volume_ratio': float(latest.get('volume_ratio', 1)) if pd.notna(latest.get('volume_ratio')) else 1,
            'price_change_24h': float(latest.get('price_change_24h', 0)) if pd.notna(latest.get('price_change_24h')) else 0,
            'volume_24h_krw': float(latest.get('volume_24h_krw', 0)) if pd.notna(latest.get('volume_24h_krw')) else 0,  # P1-565
        }

        # 추세 판단
        if indicators['MA5'] and indicators['MA20']:
            if indicators['MA5'] > indicators['MA20']:
                indicators['trend'] = 'UPTREND'
            elif indicators['MA5'] < indicators['MA20']:
                indicators['trend'] = 'DOWNTREND'
            else:
                indicators['trend'] = 'SIDEWAYS'

        # 과매수/과매도
        rsi = indicators['RSI']
        if rsi > 70:
            indicators['rsi_signal'] = 'OVERBOUGHT'
        elif rsi < 30:
            indicators['rsi_signal'] = 'OVERSOLD'
        else:
            indicators['rsi_signal'] = 'NEUTRAL'

        return indicators

    def _fetch_news(self) -> List[str]:
        """뉴스 헤드라인 가져오기"""
        try:
            result = self.news_filter.check(symbol=self.symbol, hours=12, use_ai=False)
            return [item.title for item in result.news_items[:5]]
        except Exception as e:
            print(f"[MarketAnalyzer] 뉴스 수집 실패: {e}")
            return []

    def check_news_filter(self, hours: int = 6) -> NewsFilterResult:
        """
        뉴스 필터 체크 - 매수 차단 여부 확인

        Args:
            hours: 최근 몇 시간 뉴스 확인

        Returns:
            NewsFilterResult: 차단 여부 및 이유
        """
        return self.news_filter.check(symbol=self.symbol, hours=hours, use_ai=True)

    def get_current_price(self) -> float:
        """현재가 조회"""
        import pyupbit
        return pyupbit.get_current_price(self.symbol)

    def get_summary(self) -> str:
        """시장 상황 요약"""
        context = self.get_market_context()
        indicators = context.indicators

        summary = f"""
📊 {self.symbol} 시장 요약
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💰 현재가: {context.current_price:,.0f}원
📈 24시간 변화: {indicators.get('price_change_24h', 0)*100:+.2f}%
📊 RSI: {indicators.get('RSI', 50):.1f} ({indicators.get('rsi_signal', 'N/A')})
📈 추세: {indicators.get('trend', 'N/A')}
📊 거래량 비율: {indicators.get('volume_ratio', 1):.2f}x
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
        return summary


if __name__ == "__main__":
    # 테스트
    analyzer = MarketAnalyzer("KRW-BTC")
    print(analyzer.get_summary())

    context = analyzer.get_market_context(balance=500000)
    print(f"\n현재가: {context.current_price:,}원")
    print(f"지표: {context.indicators}")
