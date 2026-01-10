# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/strategy.py

"""
전략 모듈 (Strategy)
- MA 기울기 기반 추세 추종 전략
- 기술적 지표 계산
- BUY/SELL/HOLD 신호 생성

v2 업데이트:
- 하락장 진입 금지 (숏 전략)
- 추세 판단 강화 (MA5 > MA20 > MA60 정배열)

P0-105: NaN/inf 방어 추가
- RSI loss=0 안전 처리
- volume_ratio division-by-zero 방어
- check_signal() 유효성 검증 + HOLD 폴백
"""

import pandas as pd
import numpy as np
from datetime import datetime


class Strategy:
    def __init__(self, ma_period=20, ma_slope_threshold=0.001, block_downtrend=True,
                 crash_filter_lookback=6, crash_filter_threshold=-0.05):
        """
        Args:
            ma_period: 이동평균선 기간 (기본: 20봉)
            ma_slope_threshold: MA 기울기 임계값 (기본: 0.1%)
            block_downtrend: 하락장 진입 차단 여부 (기본: True)
            crash_filter_lookback: 급락 감지 기간 (기본: 6봉 = 24시간)
            crash_filter_threshold: 급락 임계값 (기본: -5%)
        """
        self.ma_period = ma_period
        self.ma_slope_threshold = ma_slope_threshold
        self.block_downtrend = block_downtrend
        self.crash_filter_lookback = crash_filter_lookback
        self.crash_filter_threshold = crash_filter_threshold

    def calculate_indicators(self, df):
        """
        기술적 지표 계산

        Args:
            df: OHLCV DataFrame

        Returns:
            지표가 추가된 DataFrame
        """
        df = df.copy()

        # 이동평균선 (MA) - 다중 기간
        df['MA5'] = df['close'].rolling(window=5).mean()
        df['MA20'] = df['close'].rolling(window=20).mean()
        df['MA60'] = df['close'].rolling(window=60).mean()
        df['MA'] = df['MA20']  # 기본 MA는 20

        # MA 기울기 (Slope) - 이전 봉 대비 변화율
        df['MA_slope'] = df['MA'].pct_change()

        # 가격과 MA의 거리 (%) - P0-105: MA=0 방어
        df['price_to_ma'] = np.where(
            df['MA'] != 0,
            (df['close'] - df['MA']) / df['MA'],
            0
        )

        # 추세 판단 (v2)
        df['trend'] = 'NEUTRAL'
        # 정배열: 가격 > MA5 > MA20 → UPTREND
        df.loc[(df['close'] > df['MA5']) & (df['MA5'] > df['MA20']), 'trend'] = 'UPTREND'
        # 역배열: 가격 < MA5 < MA20 → DOWNTREND
        df.loc[(df['close'] < df['MA5']) & (df['MA5'] < df['MA20']), 'trend'] = 'DOWNTREND'

        # 볼린저 밴드
        df['BB_std'] = df['close'].rolling(window=self.ma_period).std()
        df['BB_upper'] = df['MA'] + (df['BB_std'] * 2)
        df['BB_lower'] = df['MA'] - (df['BB_std'] * 2)

        # RSI - P0-105: loss=0 안전 처리
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        # loss=0이면 rs=inf → RSI=100으로 처리 (연속 상승 = 과매수)
        # loss를 최소값으로 클램프하여 inf 방지
        loss_safe = loss.replace(0, 1e-10)
        rs = gain / loss_safe
        # inf 발생 시 RSI=100으로 처리
        df['RSI'] = 100 - (100 / (1 + rs))
        df['RSI'] = df['RSI'].replace([np.inf, -np.inf], 100)

        # 거래량 비율 - P0-105: volume_ma=0 방어
        df['volume_ma'] = df['volume'].rolling(window=20).mean()
        # volume_ma=0이면 inf 방지 (최소값으로 클램프)
        volume_ma_safe = df['volume_ma'].replace(0, 1e-10)
        df['volume_ratio'] = df['volume'] / volume_ma_safe
        # inf 발생 시 1.0으로 처리 (정상 거래량으로 간주)
        df['volume_ratio'] = df['volume_ratio'].replace([np.inf, -np.inf], 1.0)

        return df

    def _is_crash_zone(self, df):
        """
        급락 구간 감지 (v3)

        최근 N봉 내 고점 대비 X% 이상 급락했으면 진입 금지
        → 8월 5~6일 같은 급락 직후 재진입 방지

        Returns:
            True: 급락 구간 (진입 금지)
            False: 정상 구간 (진입 가능)
        """
        if len(df) < self.crash_filter_lookback:
            return False

        recent = df.tail(self.crash_filter_lookback)
        recent_high = recent['high'].max()
        current_price = df.iloc[-1]['close']

        # 고점 대비 하락률
        drop_rate = (current_price - recent_high) / recent_high

        # 임계값 이하면 급락 구간
        return drop_rate < self.crash_filter_threshold

    def _validate_indicators(self, latest, symbol: str = "UNKNOWN") -> tuple:
        """
        P0-105: 지표 유효성 검증

        핵심 지표들이 NaN/inf인지 검사하고, 무효한 지표 목록 반환

        Args:
            latest: DataFrame의 마지막 행 (Series)
            symbol: 심볼명 (로그용)

        Returns:
            (is_valid, invalid_indicators, indicator_values)
            - is_valid: True면 유효, False면 HOLD 반환 필요
            - invalid_indicators: 무효한 지표 이름 리스트
            - indicator_values: 지표 값 dict (로그용)
        """
        # 검증할 핵심 지표들
        check_fields = ['RSI', 'MA', 'MA_slope', 'volume_ratio']
        invalid_indicators = []
        indicator_values = {}

        for field in check_fields:
            value = latest.get(field, None)
            indicator_values[field] = value

            # None 체크
            if value is None:
                invalid_indicators.append(field)
                continue

            # NaN/inf 체크
            if pd.isna(value) or np.isinf(value):
                invalid_indicators.append(field)

        is_valid = len(invalid_indicators) == 0

        # P0-105: 무효 지표 감지 시 로그
        if not is_valid:
            print(f"[Strategy] 지표 무효 감지 - HOLD 반환")
            print(f"  symbol: {symbol}")
            print(f"  invalid: {invalid_indicators}")
            print(f"  values: {indicator_values}")
            print(f"  timestamp: {datetime.now().isoformat()}")

        return is_valid, invalid_indicators, indicator_values

    def check_signal(self, df, symbol: str = "UNKNOWN"):
        """
        매매 신호 생성 (v2 - 하락장 차단)

        매수 조건 (숏 전략):
        1. 추세가 UPTREND (정배열)
        2. RSI < 45 (과열 아님)
        3. 거래량 증가 (volume_ratio > 0.8)
        4. 하락장(DOWNTREND)이면 절대 진입 금지

        매도 조건:
        1. 추세가 DOWNTREND
        2. 또는 RSI > 70 (과매수)

        Returns:
            "BUY", "SELL", "HOLD"
        """
        # 데이터가 충분하지 않으면 관망
        if len(df) < self.ma_period + 1:
            return "HOLD", {'reason': 'insufficient_data', 'data_len': len(df), 'required': self.ma_period + 1}

        # 최신 데이터
        latest = df.iloc[-1]

        # P0-105: 지표 유효성 검증 (NaN/inf 방어)
        is_valid, invalid_indicators, raw_values = self._validate_indicators(latest, symbol)
        if not is_valid:
            return "HOLD", {
                'reason': 'invalid_indicators',
                'invalid': invalid_indicators,
                'values': raw_values,
            }

        current_price = latest['close']
        current_ma = latest['MA']
        ma_slope = latest['MA_slope']
        trend = latest.get('trend', 'NEUTRAL')
        rsi = latest.get('RSI', 50)
        volume_ratio = latest.get('volume_ratio', 1.0)

        # 디버깅용 지표 값
        indicator_values = {
            'price': current_price,
            'ma': current_ma,
            'ma_slope': ma_slope,
            'price_to_ma': (current_price - current_ma) / current_ma if current_ma != 0 else 0,
            'rsi': rsi,
            'trend': trend,
            'volume_ratio': volume_ratio,
        }

        # [핵심] 하락장 진입 차단
        if self.block_downtrend and trend == 'DOWNTREND':
            # 하락장에서는 매수 금지, 포지션 있으면 매도 권고
            return "SELL", indicator_values

        # [v3] 급락 필터 - 최근 N봉 내 급락 시 진입 금지
        if self._is_crash_zone(df):
            indicator_values['crash_zone'] = True
            return "HOLD", indicator_values

        # 매수 신호: 상승추세/중립 + RSI 적정 + 거래량 OK
        # DOWNTREND만 차단, UPTREND/NEUTRAL은 진입 허용
        # RSI < 35로 강화 (2024 백테스트 결과: 승률 56%, 수익률 +13%)
        if trend in ['UPTREND', 'NEUTRAL'] and rsi < 35 and volume_ratio > 0.8:
            return "BUY", indicator_values

        # 매도 신호: RSI 과매수
        if rsi > 70:
            return "SELL", indicator_values

        # 그 외: 관망
        return "HOLD", indicator_values

    def get_signal_strength(self, df):
        """
        신호 강도 계산 (0~100)
        - 향후 포지션 사이즈 조정에 활용 가능

        Returns:
            신호 강도 (0~100)
        """
        if len(df) < self.ma_period + 1:
            return 0

        signal, indicators = self.check_signal(df)

        if signal == "HOLD":
            return 0

        # 가격-MA 거리 (멀수록 강한 신호)
        price_distance = abs(indicators['price_to_ma'])

        # MA 기울기 (가파를수록 강한 신호)
        slope_strength = abs(indicators['ma_slope'])

        # RSI 보조 (과매수/과매도 확인)
        rsi = indicators.get('rsi', 50)
        if signal == "BUY":
            rsi_factor = 1 - (rsi / 100)  # RSI 낮을수록 좋음
        else:
            rsi_factor = rsi / 100  # RSI 높을수록 좋음

        # 종합 점수 (0~100)
        strength = min(100, (price_distance * 100 + slope_strength * 1000 + rsi_factor * 50))

        return round(strength, 2)


# 테스트 코드
if __name__ == '__main__':
    from database import Database

    print("📊 Strategy 테스트 시작\n")

    # DB에서 데이터 불러오기
    db = Database('data/coinet.db')
    df = db.get_ohlcv('KRW-BTC', limit=100)

    if df.empty:
        print("❌ DB에 데이터가 없습니다.")
        print("👉 먼저 collector.py를 실행하여 데이터를 수집하세요.")
        exit(1)

    print(f"✅ {len(df)}개 데이터 로드 완료\n")

    # 전략 초기화
    strategy = Strategy(ma_period=20, ma_slope_threshold=0.001)

    # 지표 계산
    df = strategy.calculate_indicators(df)
    print("✅ 지표 계산 완료\n")

    # 신호 확인
    signal, indicators = strategy.check_signal(df)
    strength = strategy.get_signal_strength(df)

    print(f"{'=' * 50}")
    print(f"📈 최신 신호 분석")
    print(f"{'=' * 50}")
    print(f"신호: {signal}")
    print(f"신호 강도: {strength}/100")
    print(f"\n📊 지표 상세:")
    if indicators:
        for key, value in indicators.items():
            if value is not None:
                if isinstance(value, float):
                    if 'slope' in key or 'to_ma' in key:
                        print(f"  {key}: {value:.4f} ({value*100:.2f}%)")
                    else:
                        print(f"  {key}: {value:,.0f}")
    print(f"{'=' * 50}\n")

    # 최근 10개 봉의 신호 이력
    print(f"📋 최근 10개 봉 신호 이력:")
    print(f"{'-' * 50}")

    for i in range(max(0, len(df) - 10), len(df)):
        temp_df = df.iloc[:i+1].copy()
        sig, ind = strategy.check_signal(temp_df)

        timestamp = df.iloc[i]['timestamp']
        price = df.iloc[i]['close']

        print(f"{timestamp} | 가격: {price:>10,.0f} | 신호: {sig:>4}")

    print(f"{'-' * 50}\n")
    print("✅ Strategy 테스트 완료!")
