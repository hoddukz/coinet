#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/migrate_ohlcv_pk.py
"""
scripts/migrate_ohlcv_pk.py

목적:
- ohlcv 테이블 PK를 timestamp 단독에서 (symbol, timestamp) 복합으로 확장
- 기존 단일심볼 데이터는 symbol=TRADING_SYMBOL 로 채워서 이관
- 이미 마이그레이션 되어 있으면 noop

사용:
  python3 scripts/migrate_ohlcv_pk.py --db data/coinet.db --symbol KRW-BTC

권장 절차:
  1) ./run.sh stop
  2) cp data/coinet.db data/coinet.db.bak_YYYYMMDD_HHMM
  3) python3 scripts/migrate_ohlcv_pk.py --db data/coinet.db --symbol KRW-BTC
  4) sqlite3 data/coinet.db "PRAGMA table_info(ohlcv);"
  5) ./run.sh live
"""
import argparse
import os
import shutil
import sqlite3
from datetime import datetime


def has_composite_pk(conn: sqlite3.Connection) -> bool:
    """복합 PK 여부 확인"""
    cur = conn.cursor()
    cols = cur.execute("PRAGMA table_info(ohlcv)").fetchall()
    # cols: (cid, name, type, notnull, dflt_value, pk)
    pk_cols = [c[1] for c in cols if c[5] > 0]
    return pk_cols == ["symbol", "timestamp"] or pk_cols == ["timestamp", "symbol"]


def has_symbol_column(conn: sqlite3.Connection) -> bool:
    """symbol 컬럼 존재 여부 확인"""
    cur = conn.cursor()
    cols = cur.execute("PRAGMA table_info(ohlcv)").fetchall()
    names = [c[1] for c in cols]
    return "symbol" in names


def main():
    ap = argparse.ArgumentParser(description="ohlcv 테이블 PK를 (symbol, timestamp) 복합으로 마이그레이션")
    ap.add_argument("--db", default="data/coinet.db", help="DB 파일 경로")
    ap.add_argument("--symbol", default=os.environ.get("TRADING_SYMBOL", "KRW-BTC"),
                    help="기존 데이터에 채울 심볼 (기본: KRW-BTC)")
    args = ap.parse_args()

    db_path = args.db
    symbol = args.symbol.strip()

    if not os.path.exists(db_path):
        raise SystemExit(f"[ERROR] DB not found: {db_path}")

    # 자동 백업
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = f"{db_path}.bak_{ts}"
    shutil.copy2(db_path, bak)
    print(f"[OK] backup created: {bak}")

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=OFF;")

    try:
        # 이미 복합 PK면 noop
        if has_composite_pk(conn):
            print("[OK] ohlcv already uses composite PK (symbol, timestamp). No changes needed.")
            return

        cur = conn.cursor()
        cur.execute("BEGIN;")

        # 기존 스키마 확인
        cols = cur.execute("PRAGMA table_info(ohlcv)").fetchall()
        if not cols:
            raise RuntimeError("ohlcv table not found")

        col_names = [c[1] for c in cols]

        if "timestamp" not in col_names:
            raise RuntimeError("ohlcv table missing 'timestamp' column")

        # 새 테이블 생성
        cur.execute("DROP TABLE IF EXISTS ohlcv_new;")

        # 컬럼 정의 구성
        col_defs = []
        if "symbol" not in col_names:
            col_defs.append("symbol TEXT NOT NULL")

        for c in cols:
            name, ctype = c[1], c[2] or "TEXT"
            if name == "timestamp":
                col_defs.append("timestamp TEXT NOT NULL")
            elif name == "symbol":
                col_defs.append("symbol TEXT NOT NULL")
            else:
                col_defs.append(f"{name} {ctype}")

        col_defs_sql = ", ".join(col_defs) + ", PRIMARY KEY(symbol, timestamp)"
        cur.execute(f"CREATE TABLE ohlcv_new ({col_defs_sql});")

        # 데이터 복사
        if "symbol" in col_names:
            select_cols = ", ".join(col_names)
            insert_cols = ", ".join(col_names)
            cur.execute(f"INSERT OR REPLACE INTO ohlcv_new ({insert_cols}) SELECT {select_cols} FROM ohlcv;")
        else:
            # symbol 컬럼 없으면 추가
            select_cols = ", ".join(col_names)
            insert_cols = "symbol, " + ", ".join(col_names)
            cur.execute(
                f"INSERT OR REPLACE INTO ohlcv_new ({insert_cols}) "
                f"SELECT ?, {select_cols} FROM ohlcv;",
                (symbol,),
            )

        # 테이블 교체
        cur.execute("ALTER TABLE ohlcv RENAME TO ohlcv_old;")
        cur.execute("ALTER TABLE ohlcv_new RENAME TO ohlcv;")
        cur.execute("DROP TABLE ohlcv_old;")

        # 인덱스 재생성
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol ON ohlcv(symbol);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ohlcv_timestamp ON ohlcv(timestamp);")

        conn.commit()
        print(f"[OK] migration completed: PRIMARY KEY(symbol, timestamp)")
        print(f"[OK] existing data tagged with symbol='{symbol}'")

    except Exception as e:
        conn.rollback()
        print(f"[ERROR] migration failed: {e}")
        print(f"[INFO] restore from backup if needed: {bak}")
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    main()
