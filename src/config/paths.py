# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/config/paths.py
"""
아카이브 경로 설정

환경변수 ARCHIVE_DIR로 기본 경로 변경 가능.
기본값: archive/

구조:
  archive/
    ├── state/      # 포지션 상태 파일
    ├── db/         # DB, 히스토리, 통계
    ├── logs/       # 로그
    └── reports/    # 데일리 리포트
"""

import os

# 기본 아카이브 디렉토리 (환경변수로 오버라이드 가능)
ARCHIVE_DIR = os.getenv("ARCHIVE_DIR", "archive")

# 하위 디렉토리 경로
STATE_DIR = os.path.join(ARCHIVE_DIR, "state")
DB_DIR = os.path.join(ARCHIVE_DIR, "db")
LOGS_DIR = os.path.join(ARCHIVE_DIR, "logs")
REPORTS_DIR = os.path.join(ARCHIVE_DIR, "reports")


def ensure_archive_dirs():
    """아카이브 디렉토리 구조 생성"""
    for d in [STATE_DIR, DB_DIR, LOGS_DIR, REPORTS_DIR]:
        os.makedirs(d, exist_ok=True)


def get_state_path(filename: str) -> str:
    """상태 파일 경로 반환"""
    ensure_archive_dirs()
    return os.path.join(STATE_DIR, filename)


def get_db_path(filename: str) -> str:
    """DB 파일 경로 반환"""
    ensure_archive_dirs()
    return os.path.join(DB_DIR, filename)


def get_log_path(filename: str) -> str:
    """로그 파일 경로 반환"""
    ensure_archive_dirs()
    return os.path.join(LOGS_DIR, filename)


def get_report_path(filename: str) -> str:
    """리포트 파일 경로 반환"""
    ensure_archive_dirs()
    return os.path.join(REPORTS_DIR, filename)
