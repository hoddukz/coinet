# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/database.py

"""
데이터베이스 관리 모듈
- OHLCV 데이터 저장/조회
- 거래 로그 저장/조회
- SQLite 사용
"""

import sqlite3
import pandas as pd
from datetime import datetime
import os

from src.paths import get_db_path


class Database:
    def __init__(self, db_path=None):
        """데이터베이스 초기화"""
        # 기본 경로: archive/db/coinet.db
        if db_path is None:
            db_path = get_db_path("coinet.db")
        else:
            # 디렉토리 생성 (커스텀 경로인 경우)
            os.makedirs(os.path.dirname(db_path) if os.path.dirname(db_path) else '.', exist_ok=True)

        self.db_path = db_path
        self.conn = None
        self._connect()
        self._create_tables()

    def _connect(self):
        """DB 연결 (WAL 모드 + 타임아웃 설정)"""
        self.conn = sqlite3.connect(self.db_path, timeout=10)
        self.conn.row_factory = sqlite3.Row  # dict처럼 접근 가능
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")

    def _ensure_connection(self):
        """연결 상태 확인, 끊어졌으면 재연결"""
        try:
            self.conn.execute("SELECT 1")
        except (sqlite3.OperationalError, sqlite3.ProgrammingError, AttributeError):
            print("[Database] 연결 끊김 감지 — 재연결")
            self._connect()

    def _create_tables(self):
        """테이블 생성"""
        cursor = self.conn.cursor()

        # 1. OHLCV 테이블 (시세 데이터)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS ohlcv (
                timestamp TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 2. Trade Logs 테이블 (거래 기록)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS trade_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                price REAL NOT NULL,
                quantity REAL NOT NULL,
                fee REAL NOT NULL,
                reason TEXT,
                indicator_value REAL,
                ai_score REAL,
                news_link TEXT,
                balance_after REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 인덱스 생성 (조회 속도 향상)
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol ON ohlcv(symbol)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ohlcv_timestamp ON ohlcv(timestamp)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_trade_symbol ON trade_logs(symbol)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_trade_date ON trade_logs(trade_date)')

        self.conn.commit()

    # ==================== OHLCV 관련 메서드 ====================

    def insert_ohlcv(self, data_list):
        """
        OHLCV 데이터 삽입 (배치)

        Args:
            data_list: [{timestamp, symbol, open, high, low, close, volume}, ...]
        """
        self._ensure_connection()
        cursor = self.conn.cursor()

        for data in data_list:
            cursor.execute('''
                INSERT OR REPLACE INTO ohlcv
                (timestamp, symbol, open, high, low, close, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (
                data['timestamp'],
                data['symbol'],
                data['open'],
                data['high'],
                data['low'],
                data['close'],
                data['volume']
            ))

        self.conn.commit()
        return len(data_list)

    def get_ohlcv(self, symbol, start_date=None, end_date=None, limit=None):
        """
        OHLCV 데이터 조회

        Args:
            symbol: 종목 (예: KRW-BTC)
            start_date: 시작일 (YYYY-MM-DD HH:MM:SS)
            end_date: 종료일
            limit: 최대 조회 개수

        Returns:
            pandas DataFrame
        """
        self._ensure_connection()
        query = 'SELECT * FROM ohlcv WHERE symbol = ?'
        params = [symbol]

        if start_date:
            query += ' AND timestamp >= ?'
            params.append(start_date)

        if end_date:
            query += ' AND timestamp <= ?'
            params.append(end_date)

        # P1-512: limit 사용 시 최신 N개 데이터를 시간순으로 반환
        # 기존 버그: ORDER BY ASC + LIMIT → 가장 오래된 데이터 반환
        # 수정: 서브쿼리로 최신 N개 선택 후 시간순 정렬
        if limit:
            query = f'''
                SELECT * FROM ({query} ORDER BY timestamp DESC LIMIT {limit})
                ORDER BY timestamp ASC
            '''
        else:
            query += ' ORDER BY timestamp ASC'

        df = pd.read_sql_query(query, self.conn, params=params)

        if not df.empty:
            df['timestamp'] = pd.to_datetime(df['timestamp'])

        return df

    def get_latest_timestamp(self, symbol):
        """가장 최근 데이터의 타임스탬프 조회"""
        self._ensure_connection()
        cursor = self.conn.cursor()
        result = cursor.execute(
            'SELECT MAX(timestamp) FROM ohlcv WHERE symbol = ?',
            (symbol,)
        ).fetchone()

        return result[0] if result[0] else None

    def count_ohlcv(self, symbol):
        """저장된 데이터 개수 확인"""
        self._ensure_connection()
        cursor = self.conn.cursor()
        result = cursor.execute(
            'SELECT COUNT(*) FROM ohlcv WHERE symbol = ?',
            (symbol,)
        ).fetchone()

        return result[0]

    # ==================== Trade Logs 관련 메서드 ====================

    def insert_trade(self, trade_data):
        """
        거래 기록 저장

        Args:
            trade_data: {
                trade_date, symbol, side, price, quantity, fee,
                reason, indicator_value, ai_score, news_link, balance_after
            }
        """
        self._ensure_connection()
        cursor = self.conn.cursor()

        cursor.execute('''
            INSERT INTO trade_logs
            (trade_date, symbol, side, price, quantity, fee, reason,
             indicator_value, ai_score, news_link, balance_after)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            trade_data.get('trade_date'),
            trade_data.get('symbol'),
            trade_data.get('side'),
            trade_data.get('price'),
            trade_data.get('quantity'),
            trade_data.get('fee'),
            trade_data.get('reason'),
            trade_data.get('indicator_value'),
            trade_data.get('ai_score'),
            trade_data.get('news_link'),
            trade_data.get('balance_after')
        ))

        self.conn.commit()
        return cursor.lastrowid

    def get_trades(self, symbol=None, start_date=None, end_date=None):
        """거래 기록 조회"""
        self._ensure_connection()
        query = 'SELECT * FROM trade_logs WHERE 1=1'
        params = []

        if symbol:
            query += ' AND symbol = ?'
            params.append(symbol)

        if start_date:
            query += ' AND trade_date >= ?'
            params.append(start_date)

        if end_date:
            query += ' AND trade_date <= ?'
            params.append(end_date)

        query += ' ORDER BY trade_date ASC'

        return pd.read_sql_query(query, self.conn, params=params)

    def clear_trades(self):
        """거래 기록 전체 삭제 (백테스트 재실행 시)"""
        self._ensure_connection()
        cursor = self.conn.cursor()
        cursor.execute('DELETE FROM trade_logs')
        self.conn.commit()

    # ==================== 유틸리티 ====================

    def close(self):
        """DB 연결 종료"""
        if self.conn:
            self.conn.close()

    def __del__(self):
        """소멸자에서 자동 연결 종료"""
        self.close()


# 테스트용 코드
if __name__ == '__main__':
    # DB 생성 테스트
    db = Database('data/coinet.db')

    # 샘플 데이터 삽입
    sample_data = [{
        'timestamp': '2024-01-01 00:00:00',
        'symbol': 'KRW-BTC',
        'open': 50000000,
        'high': 51000000,
        'low': 49000000,
        'close': 50500000,
        'volume': 1234.56
    }]

    db.insert_ohlcv(sample_data)
    print(f"✅ 데이터 삽입 완료: {len(sample_data)}개")

    # 조회 테스트
    df = db.get_ohlcv('KRW-BTC')
    print(f"✅ 조회 완료: {len(df)}개")
    print(df.head())

    db.close()
    print("✅ Database 테스트 완료!")
