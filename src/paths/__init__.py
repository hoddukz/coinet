# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/paths/__init__.py
"""Paths 모듈 - 아카이브 경로 설정"""

from .paths import (
    ARCHIVE_DIR,
    STATE_DIR,
    DB_DIR,
    LOGS_DIR,
    REPORTS_DIR,
    ensure_archive_dirs,
    get_state_path,
    get_db_path,
    get_log_path,
    get_report_path,
)

__all__ = [
    "ARCHIVE_DIR",
    "STATE_DIR",
    "DB_DIR",
    "LOGS_DIR",
    "REPORTS_DIR",
    "ensure_archive_dirs",
    "get_state_path",
    "get_db_path",
    "get_log_path",
    "get_report_path",
]
