# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_trading_stats_restore.py
"""
fix/ledger-reconcile: TradingStats.restore_open_cost() 테스트

배경: DRY_RUN 가상장부는 매수 시 record_buy()로 ending_balance를 차감하고
open_buy_costs[symbol]에 원금을 누적한다. 정상 매도(record_trade)는 이를
복원하지만, reconcile clear 경로(매도 없이 포지션만 지움)는 복원이
누락되어 장부가 영구히 어긋나는 버그가 있었다.

TC01: record_buy() → restore_open_cost() 호출 시 ending_balance 원복 확인
TC02: open_buy_costs에 기록이 없을 때 fallback_amount 사용
TC03: open_buy_costs도 없고 fallback도 0이면 아무 것도 하지 않음 (no-op)
"""

import os
import sys
import tempfile
import shutil

# 프로젝트 루트를 path에 추가
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.trading_stats import TradingStats


class TestRestoreOpenCost:
    """fix/ledger-reconcile restore_open_cost() 테스트"""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.data_file = os.path.join(self.temp_dir, "trading_stats.json")

    def teardown_method(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _new_stats(self, initial_balance: float = 500000) -> TradingStats:
        return TradingStats(data_file=self.data_file, initial_balance=initial_balance)

    def test_restore_after_record_buy_reverts_ending_balance(self):
        """TC01: record_buy → restore_open_cost 후 ending_balance 원복"""
        stats = self._new_stats(initial_balance=500000)

        stats.record_buy("KRW-BTC", 100000)
        stats_dict = stats._get_today_stats()
        assert stats_dict["ending_balance"] == 400000
        assert stats_dict["open_buy_costs"]["KRW-BTC"] == 100000

        restored = stats.restore_open_cost("KRW-BTC")

        assert restored == 100000
        stats_dict = stats._get_today_stats()
        assert stats_dict["ending_balance"] == 500000
        # open_buy_costs에서 심볼이 pop 되어 사라져야 함
        assert "KRW-BTC" not in stats_dict["open_buy_costs"]
        # 거래 카운트/승패는 건드리지 않아야 함
        assert stats_dict["trade_count"] == 0
        assert stats_dict["wins"] == 0
        assert stats_dict["losses"] == 0

    def test_restore_uses_fallback_when_no_open_cost_recorded(self):
        """TC02: open_buy_costs에 기록 없을 때 fallback_amount 사용"""
        stats = self._new_stats(initial_balance=500000)

        # 매수 기록 없이 바로 복원 시도 (reconcile 경로에서 open_buy_costs가
        # 유실됐거나 다른 사유로 없는 케이스)
        restored = stats.restore_open_cost("KRW-ETH", fallback_amount=75000)

        assert restored == 75000
        stats_dict = stats._get_today_stats()
        assert stats_dict["ending_balance"] == 500000 + 75000

    def test_restore_noop_when_no_cost_and_no_fallback(self):
        """TC03: open_buy_costs 없고 fallback도 0이면 아무 것도 하지 않음"""
        stats = self._new_stats(initial_balance=500000)

        restored = stats.restore_open_cost("KRW-XRP", fallback_amount=0)

        assert restored == 0
        stats_dict = stats._get_today_stats()
        assert stats_dict["ending_balance"] == 500000

    def test_restore_noop_default_fallback(self):
        """TC03b: fallback_amount 인자 생략 시(기본값 0)도 no-op"""
        stats = self._new_stats(initial_balance=500000)

        restored = stats.restore_open_cost("KRW-XRP")

        assert restored == 0
        stats_dict = stats._get_today_stats()
        assert stats_dict["ending_balance"] == 500000

    def test_restore_partial_dca_open_cost_takes_priority_over_fallback(self):
        """open_buy_costs에 실제 기록이 있으면 fallback보다 우선 사용"""
        stats = self._new_stats(initial_balance=500000)

        stats.record_buy("KRW-BTC", 50000)
        stats.record_buy("KRW-BTC", 30000)  # DCA 누적 => 80000

        restored = stats.restore_open_cost("KRW-BTC", fallback_amount=999999)

        assert restored == 80000
        stats_dict = stats._get_today_stats()
        assert stats_dict["ending_balance"] == 500000 - 80000 + 80000
