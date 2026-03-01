# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/utils/state_utils.py

"""
P1-603: 상태 파일 관리 공통 유틸리티

역할:
- 원자적 쓰기 (임시파일 → rename)
- 손상 파일 백업 (월별 폴더, 상한 유지)
- 파일 권한 통일

대상 파일:
- data/short_position_state.json
- data/long_position_state.json
- data/short_scan_state.json
- data/trading_stats.json
- data/alert_dedup_state.json
"""

import os
import json
import shutil
import tempfile
from pathlib import Path
from datetime import datetime
from typing import Any, Optional

from src.paths import ARCHIVE_DIR, STATE_DIR


# 설정
BACKUP_DIR_NAME = "backup"
MAX_BACKUPS_PER_MONTH = 100
FILE_MODE = 0o666  # rw-rw-rw-


def get_data_dir() -> Path:
    """state 디렉토리 경로 반환 (archive/state)"""
    return Path(STATE_DIR)


def get_backup_dir() -> Path:
    """월별 백업 디렉토리 경로 반환"""
    now = datetime.now()
    month_dir = Path(ARCHIVE_DIR) / BACKUP_DIR_NAME / now.strftime("%Y-%m")
    month_dir.mkdir(parents=True, exist_ok=True)
    return month_dir


def atomic_write_json(file_path: Path, data: Any, indent: int = 2) -> bool:
    """
    원자적 JSON 파일 쓰기 (임시파일 → rename)

    Args:
        file_path: 대상 파일 경로
        data: 저장할 데이터
        indent: JSON 들여쓰기

    Returns:
        성공 여부
    """
    try:
        file_path = Path(file_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)

        # 임시 파일에 먼저 쓰기
        fd, tmp_path = tempfile.mkstemp(
            suffix=".tmp",
            prefix=file_path.stem + "_",
            dir=file_path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=indent, ensure_ascii=False)

            # 권한 설정
            os.chmod(tmp_path, FILE_MODE)

            # 원자적 이동
            shutil.move(tmp_path, file_path)
            return True

        except Exception:
            # 실패 시 임시 파일 정리
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    except Exception as e:
        print(f"[STATE_UTILS] atomic_write failed: {file_path} error={e}")
        return False


def backup_corrupt_file(file_path: Path, reason: str = "corrupt") -> Optional[Path]:
    """
    손상된 파일을 월별 백업 폴더로 이동

    Args:
        file_path: 손상된 파일 경로
        reason: 백업 사유 (corrupt, invalid 등)

    Returns:
        백업 파일 경로 또는 None
    """
    try:
        file_path = Path(file_path)
        if not file_path.exists():
            return None

        backup_dir = get_backup_dir()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"{file_path.stem}.{reason}.{timestamp}{file_path.suffix}"
        backup_path = backup_dir / backup_name

        shutil.copy2(file_path, backup_path)
        print(f"[STATE_UTILS] backup created: {backup_path}")

        # 상한 체크 및 오래된 파일 정리
        cleanup_old_backups(backup_dir, file_path.stem)

        return backup_path

    except Exception as e:
        print(f"[STATE_UTILS] backup failed: {file_path} error={e}")
        return None


def cleanup_old_backups(backup_dir: Path, file_prefix: str, max_count: int = MAX_BACKUPS_PER_MONTH):
    """
    오래된 백업 파일 정리 (상한 초과 시)

    Args:
        backup_dir: 백업 디렉토리
        file_prefix: 파일 접두사 (예: short_position_state)
        max_count: 최대 보관 개수
    """
    try:
        pattern = f"{file_prefix}.*"
        backup_files = sorted(
            backup_dir.glob(pattern),
            key=lambda p: p.stat().st_mtime
        )

        if len(backup_files) > max_count:
            files_to_remove = backup_files[:len(backup_files) - max_count]
            for f in files_to_remove:
                f.unlink()
                print(f"[STATE_UTILS] cleanup removed: {f.name}")

    except Exception as e:
        print(f"[STATE_UTILS] cleanup failed: {backup_dir} error={e}")


def safe_load_json(file_path: Path, default: Any = None) -> tuple:
    """
    안전한 JSON 파일 로드 (손상 시 백업 후 기본값 반환)

    Args:
        file_path: 파일 경로
        default: 기본값 (None이면 빈 dict)

    Returns:
        tuple: (데이터, 로드 상태)
        - 상태: "ok", "missing", "empty", "corrupt", "error"
    """
    file_path = Path(file_path)
    default = default if default is not None else {}

    if not file_path.exists():
        return default, "missing"

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read().strip()

        if not content:
            return default, "empty"

        data = json.loads(content)
        return data, "ok"

    except (json.JSONDecodeError, ValueError) as e:
        print(f"[STATE_UTILS] load corrupt: {file_path} error={e}")
        backup_corrupt_file(file_path, reason="corrupt")
        # 손상 파일 삭제
        try:
            file_path.unlink()
        except Exception:
            pass
        return default, "corrupt"

    except Exception as e:
        print(f"[STATE_UTILS] load error: {file_path} error={e}")
        return default, "error"


def check_state_health(data_dir: Path = None) -> dict:
    """
    모든 state 파일 상태 체크

    Returns:
        dict: {파일명: 상태} 형태의 결과
    """
    if data_dir is None:
        data_dir = get_data_dir()

    state_files = [
        "short_position_state.json",
        "long_position_state.json",
        "short_scan_state.json",
        "trading_stats.json",
        "alert_dedup_state.json",
    ]

    results = {}
    for filename in state_files:
        file_path = data_dir / filename
        _, status = safe_load_json(file_path)
        results[filename] = status

    return results


def fix_file_permissions(data_dir: Path = None) -> dict:
    """
    모든 state 파일 권한 수정

    Returns:
        dict: {파일명: 수정됨 여부}
    """
    if data_dir is None:
        data_dir = get_data_dir()

    state_files = [
        "short_position_state.json",
        "long_position_state.json",
        "short_scan_state.json",
        "trading_stats.json",
        "alert_dedup_state.json",
    ]

    results = {}
    for filename in state_files:
        file_path = data_dir / filename
        if file_path.exists():
            try:
                current_mode = file_path.stat().st_mode & 0o777
                if current_mode != FILE_MODE:
                    os.chmod(file_path, FILE_MODE)
                    results[filename] = f"fixed ({oct(current_mode)} → {oct(FILE_MODE)})"
                else:
                    results[filename] = "ok"
            except Exception as e:
                results[filename] = f"error ({e})"
        else:
            results[filename] = "not_found"

    return results


def print_state_health_report(data_dir: Path = None):
    """상태 파일 건강 리포트 출력"""
    print("\n[STATE_HEALTH] 상태 파일 점검 결과")
    print("-" * 50)

    health = check_state_health(data_dir)
    for filename, status in health.items():
        status_icon = "✓" if status == "ok" else "✗" if status in ("corrupt", "error") else "-"
        print(f"  {status_icon} {filename}: {status}")

    permissions = fix_file_permissions(data_dir)
    print("\n[STATE_HEALTH] 권한 점검 결과")
    print("-" * 50)
    for filename, result in permissions.items():
        print(f"  {filename}: {result}")

    print("-" * 50)

    # 문제 있는 파일 개수
    issues = sum(1 for s in health.values() if s in ("corrupt", "error"))
    perm_issues = sum(1 for r in permissions.values() if "error" in r.lower())

    if issues == 0 and perm_issues == 0:
        print("[STATE_HEALTH] 모든 파일 정상")
        return True
    else:
        print(f"[STATE_HEALTH] 문제 발견: health={issues}, permission={perm_issues}")
        return False
