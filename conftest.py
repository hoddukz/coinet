# Tag: config
# Path: /Users/hodduk/Documents/git/coinet/conftest.py
"""
테스트가 **운영 아카이브에 쓰지 못하게** 격리한다.

🔴 왜 필요한가 (2026-10-11, CLEANUP-R02-BACKLOG §7)

`archive/db/position_history.json` 149건 중 **148건이 테스트 합성 레코드**였다.
실거래는 1건(`reconcile_live_cleared`, 02-12)뿐인데 `take_profit` 46건으로 보였다.
테스트를 돌릴 때마다 4건이 늘었다 (하루에 11세트 = 44건).

C5 감사·불변식 검사·대시보드가 **모두 이 파일을 읽는다.** "코드가 실제로 실행됐는가"
판단의 1차 근거가 오염돼 있었다. 실제로 오판을 유발했다 — C5가 같은 파일로
"18종 중 18종 0건"을 보고했는데, 정본 데이터로는 8종이었다.

왜 테스트 안에서 막을 수 없었나 — **경로가 import 시점에 굳는다:**

    src/paths/paths.py:20     ARCHIVE_DIR = os.getenv("ARCHIVE_DIR", "archive")
    src/paths/paths.py:24     DB_DIR = os.path.join(ARCHIVE_DIR, "db")
    src/state/position_history.py:20   HISTORY_FILE = get_db_path("position_history.json")

세 줄 모두 **모듈 수준**이다. 그래서 테스트 함수 안에서
`monkeypatch.setenv("ARCHIVE_DIR", str(tmp_path))`를 해도 **이미 늦었다** —
`tests/test_reconcile_dry_run_guard.py:39`가 실제로 그렇게 하고 있었는데도
운영 파일이 오염됐다. 그 monkeypatch는 아무 일도 하지 않았다.

→ conftest는 테스트 모듈보다 **먼저** 로드된다. 여기서 env를 심으면 상수가 굳기 전에
  격리된다. **운영 코드는 한 줄도 건드리지 않는다.**

검증: `tests/test_archive_isolation.py`가 이 격리를 매번 확인한다.
"""

import atexit
import os
import shutil
import tempfile

# ⚠️ 이 블록은 파일 맨 위에 있어야 한다 (src.* import보다 먼저).
#    아래로 내리면 `src/paths/paths.py`의 모듈 수준 상수가 운영 경로로 굳는다.
#
# 들어온 ARCHIVE_DIR는 **무시하고 항상 격리한다.** "운영 경로를 가리키는
# ARCHIVE_DIR로 테스트를 돌린다"는 쓸모 있는 시나리오가 없고, 실수 한 번의
# 대가가 장부 오염이다. 격리 경로는 `coinet_test_archive_dir` 픽스처로 읽는다.
TEST_ARCHIVE_DIR = tempfile.mkdtemp(prefix="coinet-test-archive-")
os.environ["ARCHIVE_DIR"] = TEST_ARCHIVE_DIR

# 세션이 끝나면 치운다 (실패해도 테스트 결과에 영향 없음)
atexit.register(shutil.rmtree, TEST_ARCHIVE_DIR, True)

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))


def pytest_report_header(config):
    """어디에 쓰고 있는지 매 실행마다 보이게 한다 — 조용한 격리는 믿을 수 없다."""
    return f"archive 격리: ARCHIVE_DIR={TEST_ARCHIVE_DIR}"


try:
    import pytest
except ImportError:  # pytest 없이 import될 일은 없지만 방어
    pytest = None

if pytest is not None:

    @pytest.fixture(scope="session")
    def coinet_test_archive_dir():
        """격리된 아카이브 경로. 테스트가 쓴 파일을 직접 확인할 때 쓴다."""
        return TEST_ARCHIVE_DIR
