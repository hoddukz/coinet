# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_p1_608_state_lifecycle.py
"""
P1-608: 포지션 상태 라이프사이클 테스트

TC01: OPEN → set_closing() → status가 CLOSING인지 확인
TC02: CLOSING → close_position() → state 삭제 + history에 기록됨
TC03: CLOSING → rollback_closing() → status OPEN 복구
TC04: history 롤링 — 500건 초과 시 오래된 것 탈락
TC05: clear_position() 하위호환 — close_position()으로 위임되어 히스토리 기록
"""

import json
import os
import sys
import tempfile
import shutil
from datetime import datetime

# 프로젝트 루트를 path에 추가
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestStateLifecycle:
    """P1-608 상태 라이프사이클 테스트"""

    def setup_method(self):
        """각 테스트 전에 임시 디렉토리로 state 파일 경로 변경"""
        self.temp_dir = tempfile.mkdtemp()

        # SHORT state 경로 변경
        import src.state.short_position_state as short_state
        self.short_state = short_state
        self.orig_short_file = short_state.STATE_FILE
        short_state.STATE_FILE = os.path.join(self.temp_dir, "short_position_state.json")

        # LONG state 경로 변경
        import src.state.long_position_state as long_state
        self.long_state = long_state
        self.orig_long_file = long_state.STATE_FILE
        long_state.STATE_FILE = os.path.join(self.temp_dir, "long_position_state.json")

        # History 경로 변경
        import src.state.position_history as history
        self.history = history
        self.orig_history_file = history.HISTORY_FILE
        history.HISTORY_FILE = os.path.join(self.temp_dir, "position_history.json")

    def teardown_method(self):
        """각 테스트 후에 원래 경로 복원 및 임시 디렉토리 삭제"""
        self.short_state.STATE_FILE = self.orig_short_file
        self.long_state.STATE_FILE = self.orig_long_file
        self.history.HISTORY_FILE = self.orig_history_file
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create_short_position(self):
        """테스트용 SHORT 포지션 생성"""
        self.short_state.save_position(
            symbol="KRW-ETH",
            entry_price=4500000,
            entry_time=datetime.now(),
            quantity=0.001,
            mode="rule",
            entry_reason="test_entry",
        )

    def _create_long_position(self):
        """테스트용 LONG 포지션 생성"""
        self.long_state.save_position(
            symbol="KRW-BTC",
            entry_price=130000000,
            opened_at=datetime.now(),
            quantity=0.0001,
            entry_reason="test_entry",
        )

    # ========================================
    # TC01: OPEN → set_closing() → CLOSING
    # ========================================
    def test_tc01_set_closing_short(self):
        """TC01-SHORT: OPEN → set_closing() → status=CLOSING"""
        self._create_short_position()

        # OPEN 확인
        data = self.short_state.load_position()
        assert data is not None
        assert data["status"] == "OPEN"

        # set_closing
        result = self.short_state.set_closing(reason="stop_loss")
        assert result is True

        # CLOSING 확인
        data = self.short_state.load_position()
        assert data["status"] == "CLOSING"
        assert data["exit_reason"] == "stop_loss"

    def test_tc01_set_closing_long(self):
        """TC01-LONG: OPEN → set_closing() → status=CLOSING"""
        self._create_long_position()

        data = self.long_state.load_position()
        assert data["status"] == "OPEN"

        result = self.long_state.set_closing(reason="take_profit")
        assert result is True

        data = self.long_state.load_position()
        assert data["status"] == "CLOSING"
        assert data["exit_reason"] == "take_profit"

    # ========================================
    # TC02: CLOSING → close_position() → CLOSED + history
    # ========================================
    def test_tc02_close_position_short(self):
        """TC02-SHORT: close_position() → state 삭제 + history 기록"""
        self._create_short_position()
        self.short_state.set_closing(reason="take_profit")

        # close_position 호출
        result = self.short_state.close_position(
            reason="take_profit",
            exit_price=4600000,
            exit_quantity=0.001,
        )
        assert result is True

        # state 파일이 삭제되었는지 확인
        data = self.short_state.load_position()
        assert data is None

        # history에 기록되었는지 확인
        records = self.history.load_history()
        assert len(records) == 1
        assert records[0]["track"] == "SHORT"
        assert records[0]["symbol"] == "KRW-ETH"
        assert records[0]["exit_reason"] == "take_profit"
        assert records[0]["exit_price"] == 4600000
        assert records[0]["pnl_pct"] > 0  # 4500000 → 4600000 = +2.22%

    def test_tc02_close_position_long(self):
        """TC02-LONG: close_position() → state 삭제 + history 기록"""
        self._create_long_position()
        self.long_state.set_closing(reason="stop_loss")

        result = self.long_state.close_position(
            reason="stop_loss",
            exit_price=127000000,
            exit_quantity=0.0001,
        )
        assert result is True

        data = self.long_state.load_position()
        assert data is None

        records = self.history.load_history()
        assert len(records) == 1
        assert records[0]["track"] == "LONG"
        assert records[0]["symbol"] == "KRW-BTC"
        assert records[0]["pnl_pct"] < 0  # 130M → 127M = -2.31%

    # ========================================
    # TC03: CLOSING → rollback_closing() → OPEN
    # ========================================
    def test_tc03_rollback_closing_short(self):
        """TC03-SHORT: rollback_closing() → status=OPEN 복구"""
        self._create_short_position()
        self.short_state.set_closing(reason="stop_loss")

        # CLOSING 확인
        assert self.short_state.is_closing() is True

        # rollback
        result = self.short_state.rollback_closing()
        assert result is True

        # OPEN 복구 확인
        data = self.short_state.load_position()
        assert data["status"] == "OPEN"
        assert data["exit_reason"] is None
        assert self.short_state.is_closing() is False

    def test_tc03_rollback_closing_long(self):
        """TC03-LONG: rollback_closing() → status=OPEN 복구"""
        self._create_long_position()
        self.long_state.set_closing(reason="trail")

        assert self.long_state.is_closing() is True

        result = self.long_state.rollback_closing()
        assert result is True

        data = self.long_state.load_position()
        assert data["status"] == "OPEN"
        assert self.long_state.is_closing() is False

    # ========================================
    # TC04: history 롤링 — MAX_HISTORY 초과 시 오래된 것 탈락
    # ========================================
    def test_tc04_history_rolling(self):
        """TC04: 500건 초과 시 오래된 레코드 탈락"""
        # MAX_HISTORY를 작은 값으로 변경
        orig_max = self.history.MAX_HISTORY
        self.history.MAX_HISTORY = 5

        try:
            # 7건 추가
            for i in range(7):
                self.history.append_history({
                    "track": "SHORT",
                    "symbol": f"KRW-TEST{i}",
                    "entry_price": 1000 * (i + 1),
                    "exit_price": 1100 * (i + 1),
                    "quantity": 0.01,
                    "entry_time": datetime.now().isoformat(),
                    "exit_time": datetime.now().isoformat(),
                    "exit_reason": "test",
                    "pnl_pct": 10.0,
                    "entry_reason": "test",
                })

            # 5건만 남아야 함
            records = self.history.load_history()
            assert len(records) == 5

            # 가장 오래된 2개(TEST0, TEST1)가 탈락하고 TEST2~TEST6이 남아야 함
            assert records[0]["symbol"] == "KRW-TEST2"
            assert records[-1]["symbol"] == "KRW-TEST6"
        finally:
            self.history.MAX_HISTORY = orig_max

    # ========================================
    # TC05: clear_position() 하위호환 — history에 기록됨
    # ========================================
    def test_tc05_clear_position_compat(self):
        """TC05: clear_position() wrapper가 history에 기록"""
        self._create_short_position()

        # 기존 clear_position() 호출
        result = self.short_state.clear_position(reason="reconcile_cleared")
        assert result is True

        # state 삭제 확인
        data = self.short_state.load_position()
        assert data is None

        # history에 기록 확인
        records = self.history.load_history()
        assert len(records) == 1
        assert records[0]["exit_reason"] == "reconcile_cleared"


# pytest 실행
if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
