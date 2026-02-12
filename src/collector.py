
# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/collector.py

"""
데이터 수집 모듈 (Collector)
- 업비트 API에서 4시간 봉 데이터 수집
- 재시도 로직 (네트워크 실패 대비)
- DB 자동 저장
"""

import pyupbit
import time
from datetime import datetime, timedelta
try:
    from .database import Database
except ImportError:
    from database import Database


class Collector:
    def __init__(self, symbol='KRW-BTC', interval='240'):
        """
        Args:
            symbol: 거래 종목 (KRW-BTC, KRW-ETH 등)
            interval: 봉 간격 (1, 3, 5, 10, 15, 30, 60, 240(4시간), day, week, month)
        """
        self.symbol = symbol
        self.interval = interval
        self.db = Database()

    def fetch_ohlcv(self, count=200, to=None):
        """
        업비트에서 OHLCV 데이터 가져오기

        Args:
            count: 가져올 데이터 개수 (최대 200)
            to: 마지막 시간 (YYYY-MM-DD HH:MM:SS) - 지정 안하면 현재 시간

        Returns:
            pandas DataFrame
        """
        max_retries = 3
        retry_delay = 2

        for attempt in range(max_retries):
            try:
                print(f"📊 데이터 수집 시도 ({attempt + 1}/{max_retries})...")

                df = pyupbit.get_ohlcv(
                    ticker=self.symbol,
                    interval=f'minute{self.interval}' if self.interval != 'day' else 'day',
                    count=count,
                    to=to
                )

                if df is None or df.empty:
                    print(f"⚠️ 데이터가 없습니다. {retry_delay}초 후 재시도...")
                    time.sleep(retry_delay)
                    continue

                # 타임스탬프를 문자열로 변환
                df.reset_index(inplace=True)
                df.rename(columns={'index': 'timestamp'}, inplace=True)
                df['timestamp'] = df['timestamp'].dt.strftime('%Y-%m-%d %H:%M:%S')

                # 컬럼명 소문자 변환
                df.columns = df.columns.str.lower()

                print(f"✅ {len(df)}개 데이터 수집 완료")
                return df

            except Exception as e:
                print(f"❌ 오류 발생: {e}")
                if attempt < max_retries - 1:
                    print(f"⏳ {retry_delay}초 후 재시도...")
                    time.sleep(retry_delay)
                else:
                    print("❌ 최대 재시도 횟수 초과. 실패.")
                    return None

        return None

    def collect_historical_data(self, days=90):
        """
        과거 데이터 일괄 수집 (백테스트용)

        Args:
            days: 수집할 기간 (일)

        Returns:
            총 수집된 데이터 개수
        """
        print(f"\n{'=' * 50}")
        print(f"📥 {self.symbol} 과거 {days}일 데이터 수집 시작")
        print(f"{'=' * 50}\n")

        # 4시간 봉 기준 개수 계산
        # 1일 = 24시간 = 6개 봉
        expected_count = days * 6

        all_data = []
        collected = 0
        to_date = None

        # 업비트 API는 한 번에 최대 200개까지만 가져올 수 있음
        while collected < expected_count:
            batch_size = min(200, expected_count - collected)

            df = self.fetch_ohlcv(count=batch_size, to=to_date)

            if df is None or df.empty:
                print("⚠️ 더 이상 데이터가 없습니다.")
                break

            # DataFrame을 dict 리스트로 변환
            for _, row in df.iterrows():
                all_data.append({
                    'timestamp': row['timestamp'],
                    'symbol': self.symbol,
                    'open': row['open'],
                    'high': row['high'],
                    'low': row['low'],
                    'close': row['close'],
                    'volume': row['volume']
                })

            collected += len(df)
            print(f"📦 진행률: {collected}/{expected_count} ({collected/expected_count*100:.1f}%)")

            # 다음 배치를 위해 가장 오래된 시간 기준으로 설정
            oldest_timestamp = df.iloc[0]['timestamp']
            to_date = oldest_timestamp

            # API 호출 제한 방지 (초당 10회 제한)
            time.sleep(0.2)

        # DB에 저장
        if all_data:
            print(f"\n💾 데이터베이스에 저장 중...")
            saved_count = self.db.insert_ohlcv(all_data)
            print(f"✅ {saved_count}개 데이터 저장 완료!")

            # 저장된 데이터 기간 출력
            first_date = all_data[0]['timestamp']
            last_date = all_data[-1]['timestamp']
            print(f"📅 데이터 기간: {first_date} ~ {last_date}")

            return saved_count
        else:
            print("❌ 수집된 데이터가 없습니다.")
            return 0

    def update_latest_data(self):
        """
        최신 데이터 업데이트 (크론잡용)
        - DB의 마지막 타임스탬프 이후 데이터만 추가
        """
        print(f"\n{'=' * 50}")
        print(f"🔄 {self.symbol} 최신 데이터 업데이트")
        print(f"{'=' * 50}\n")

        # DB에서 가장 최근 타임스탬프 확인
        latest_timestamp = self.db.get_latest_timestamp(self.symbol)

        if latest_timestamp:
            print(f"📌 마지막 저장 시간: {latest_timestamp}")

            # 최신 데이터 가져오기 (최대 50개 - 약 8시간치)
            df = self.fetch_ohlcv(count=50)

            if df is not None:
                # 기존 데이터보다 새로운 것만 필터링
                new_data = []
                for _, row in df.iterrows():
                    if row['timestamp'] > latest_timestamp:
                        new_data.append({
                            'timestamp': row['timestamp'],
                            'symbol': self.symbol,
                            'open': row['open'],
                            'high': row['high'],
                            'low': row['low'],
                            'close': row['close'],
                            'volume': row['volume']
                        })

                if new_data:
                    saved_count = self.db.insert_ohlcv(new_data)
                    print(f"✅ {saved_count}개 신규 데이터 추가 완료!")
                    return saved_count
                else:
                    print("✅ 이미 최신 데이터입니다.")
                    return 0
        else:
            # DB가 비어있으면 초기 수집
            print("⚠️ DB가 비어있습니다. 초기 데이터 수집을 실행하세요.")
            return 0

    def get_data_summary(self):
        """저장된 데이터 현황 요약"""
        count = self.db.count_ohlcv(self.symbol)
        latest = self.db.get_latest_timestamp(self.symbol)

        print(f"\n{'=' * 50}")
        print(f"📊 {self.symbol} 데이터 현황")
        print(f"{'=' * 50}")
        print(f"총 데이터 개수: {count}개")
        print(f"최신 데이터 시간: {latest}")
        print(f"예상 커버 기간: 약 {count // 6}일")
        print(f"{'=' * 50}\n")


# 명령줄 실행 예시
if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='업비트 데이터 수집기')
    parser.add_argument('--symbol', type=str, default='KRW-BTC', help='거래 종목 (기본: KRW-BTC)')
    parser.add_argument('--days', type=int, default=90, help='수집 기간 (일, 기본: 90)')
    parser.add_argument('--update', action='store_true', help='최신 데이터만 업데이트')
    parser.add_argument('--summary', action='store_true', help='데이터 현황 확인')

    args = parser.parse_args()

    collector = Collector(symbol=args.symbol)

    if args.summary:
        # 현황 확인
        collector.get_data_summary()
    elif args.update:
        # 최신 데이터 업데이트
        collector.update_latest_data()
    else:
        # 과거 데이터 수집
        collector.collect_historical_data(days=args.days)

    print("\n✅ 작업 완료!")
