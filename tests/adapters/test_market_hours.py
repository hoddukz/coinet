# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_market_hours.py
"""KIS 장운영시간/휴장 판정 단위 테스트 - API 키 불필요, now 주입으로 시각 고정"""

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.adapters.kis import market_hours


def _dt(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm)


def test_regular_hours_open():
    # 2026-07-06 is a Monday
    now = _dt(2026, 7, 6, 10, 0)
    assert market_hours.is_market_open(now) is True
    assert market_hours.is_auction_time(now) is False


def test_before_open_is_closed():
    now = _dt(2026, 7, 6, 8, 0)
    assert market_hours.is_market_open(now) is False
    assert market_hours.is_auction_time(now) is False


def test_after_close_is_closed():
    now = _dt(2026, 7, 6, 16, 0)
    assert market_hours.is_market_open(now) is False
    assert market_hours.is_auction_time(now) is False


def test_at_close_boundary_is_closed():
    now = _dt(2026, 7, 6, 15, 30)
    assert market_hours.is_market_open(now) is False


def test_at_open_boundary_is_open():
    now = _dt(2026, 7, 6, 9, 0)
    assert market_hours.is_market_open(now) is True


def test_morning_auction_time():
    now = _dt(2026, 7, 6, 8, 45)
    assert market_hours.is_auction_time(now) is True
    assert market_hours.is_market_open(now) is False


def test_closing_auction_time():
    # 15:20~15:30 은 정규장(09:00~15:30)에 포함되면서 동시에 동시호가(종가 단일가) 구간이다.
    # (개장 전 동시호가 08:30~09:00 은 정규장 시작 전이라 market_open=False 인 것과 다름)
    now = _dt(2026, 7, 6, 15, 25)
    assert market_hours.is_auction_time(now) is True
    assert market_hours.is_market_open(now) is True


def test_weekend_saturday_closed():
    # 2026-07-04 is a Saturday
    now = _dt(2026, 7, 4, 10, 0)
    assert market_hours.is_weekend(now) is True
    assert market_hours.is_market_open(now) is False
    assert market_hours.is_auction_time(now) is False


def test_weekend_sunday_closed():
    # 2026-07-05 is a Sunday
    now = _dt(2026, 7, 5, 10, 0)
    assert market_hours.is_weekend(now) is True
    assert market_hours.is_market_open(now) is False


def test_holiday_via_env(monkeypatch):
    monkeypatch.setenv("KIS_HOLIDAYS", "2026-07-06,2026-01-01")
    now = _dt(2026, 7, 6, 10, 0)  # weekday, regular hours, but holiday
    assert market_hours.is_holiday(now) is True
    assert market_hours.is_market_open(now) is False
    assert market_hours.is_auction_time(now) is False


def test_non_holiday_via_env(monkeypatch):
    monkeypatch.setenv("KIS_HOLIDAYS", "2026-01-01")
    now = _dt(2026, 7, 6, 10, 0)
    assert market_hours.is_holiday(now) is False
    assert market_hours.is_market_open(now) is True


def test_no_holidays_env_defaults_empty(monkeypatch):
    monkeypatch.delenv("KIS_HOLIDAYS", raising=False)
    assert market_hours.get_holidays() == set()
