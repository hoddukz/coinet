# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_archive_isolation.py
"""
테스트가 운영 아카이브에 쓰지 않는다 — 격리 자체를 검증한다.

🔴 배경 (CLEANUP-R02-BACKLOG §7)
`archive/db/position_history.json` 149건 중 148건이 테스트 합성이었다. 실거래 1건.
C5 감사·불변식·대시보드가 전부 이 파일을 읽으므로 "실행 흔적" 판단이 오염됐다.

격리는 `conftest.py`가 한다. **그 격리가 조용히 깨지는 것**이 진짜 위험이다 —
경로 상수가 import 시점에 굳기 때문에 깨져도 에러 없이 운영 파일에 쓰인다.
그래서 여기서 매번 확인한다.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestArchiveIsolation:

    def test_db_경로가_리포_밖을_가리킨다(self):
        """`get_db_path`가 리포 안 `archive/`를 가리키면 격리가 깨진 것이다."""
        from src.paths.paths import get_db_path

        p = os.path.abspath(get_db_path("position_history.json"))
        repo_archive = os.path.abspath(os.path.join(REPO_ROOT, "archive"))
        assert not p.startswith(repo_archive + os.sep), (
            f"테스트가 운영 아카이브에 쓰려 한다: {p}\n"
            "conftest.py의 ARCHIVE_DIR 격리가 깨졌다 — "
            "src.* import보다 먼저 env가 설정되는지 확인할 것"
        )

    def test_히스토리_상수도_격리됐다(self):
        """🔴 `HISTORY_FILE`은 `get_db_path`와 **별도로** 모듈 수준에서 굳는다
        (`src/state/position_history.py:20`). 경로 격리가 이 상수까지
        따라왔는지 따로 확인해야 한다 — 실제 오염이 일어난 지점이다.
        """
        from src.state.position_history import HISTORY_FILE

        p = os.path.abspath(HISTORY_FILE)
        repo_archive = os.path.abspath(os.path.join(REPO_ROOT, "archive"))
        assert not p.startswith(repo_archive + os.sep), (
            f"HISTORY_FILE이 운영 경로다: {p}"
        )

    def test_실제로_써봐도_운영파일이_안_변한다(self):
        """경로만 보는 것으로는 부족하다. **진짜 써보고** 운영 파일이
        그대로인지 확인한다 (이번 오염은 '쓰는 코드'가 범인이었다).
        """
        from src.state.position_history import append_history

        prod = os.path.join(REPO_ROOT, "archive", "db", "position_history.json")
        before = os.path.getsize(prod) if os.path.exists(prod) else None

        ok = append_history({
            "track": "LONG", "symbol": "KRW-BTC",
            "entry_price": 1, "exit_price": 2, "quantity": 0.001,
            "entry_time": "2026-10-11T00:00:00", "exit_time": "2026-10-11T00:00:01",
            "exit_reason": "test", "entry_reason": "격리 검증",
            "pnl": 0, "pnl_pct": 0,
        })
        assert ok, "append_history 자체가 실패했다 — 격리 경로에 쓸 수 없다"

        after = os.path.getsize(prod) if os.path.exists(prod) else None
        assert before == after, (
            f"운영 이력 파일이 변했다 ({before} → {after}): {prod}\n"
            "테스트가 운영 장부에 쓰고 있다 — 이게 §7 오염의 정체다"
        )

        # "아무 데도 안 썼다"로 통과하면 거짓 안심이다. 격리 경로에는 쓰여 있어야 한다.
        from src.state.position_history import HISTORY_FILE

        assert os.path.exists(HISTORY_FILE), (
            f"격리 경로에 아무것도 안 쓰였다: {HISTORY_FILE} — "
            "위의 '운영 파일 불변'이 거짓 안심이다"
        )
        import json
        recs = json.load(open(HISTORY_FILE, encoding="utf-8")).get("records", [])
        assert any(r.get("entry_reason") == "격리 검증" for r in recs), \
            f"격리 경로에 이 테스트의 레코드가 없다: {HISTORY_FILE}"
