# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/kis/market_hours.py
"""
KIS 국내주식 장운영시간 / 휴장 판정

- 정규장: 09:00 ~ 15:30 KST
- 동시호가: 08:30~09:00(개장), 15:20~15:30(폐장)
- 주말(토/일) 휴장
- 공휴일: env KIS_HOLIDAYS="2026-01-01,2026-02-09,..." 수동 리스트 ∪ holiday_service의
  API 자동조회 결과(합집합). holiday_service 쪽 실패는 전부 내부에서 흡수되므로
  여기서는 항상 안전하게 True/False만 돌려받는다.
- 모든 판정 함수는 now(datetime)를 주입할 수 있어 테스트가 시스템 시각에 의존하지 않는다.
"""

import os
from datetime import datetime, time as dtime, timedelta, timezone
from typing import Optional, Set

from src.adapters.kis import holiday_service

# 컨테이너가 UTC로 돌아도 장시간 판정은 항상 KST 기준 (2026-07-13 배포 검증에서 발견)
KST = timezone(timedelta(hours=9))

REGULAR_OPEN = dtime(9, 0)
REGULAR_CLOSE = dtime(15, 30)

MORNING_AUCTION_START = dtime(8, 30)
MORNING_AUCTION_END = dtime(9, 0)
CLOSING_AUCTION_START = dtime(15, 20)
CLOSING_AUCTION_END = dtime(15, 30)

WEEKEND_WEEKDAYS = (5, 6)  # Monday=0 ... Saturday=5, Sunday=6


def _resolve_now(now: Optional[datetime]) -> datetime:
    if now is not None:
        return now
    # 시스템 TZ와 무관하게 KST 벽시계 시각 반환 (naive)
    return datetime.now(KST).replace(tzinfo=None)


def get_holidays() -> Set[str]:
    """env KIS_HOLIDAYS 에서 'YYYY-MM-DD' 문자열 집합을 파싱"""
    raw = os.getenv("KIS_HOLIDAYS", "")
    holidays = set()
    for part in raw.split(","):
        part = part.strip()
        if part:
            holidays.add(part)
    return holidays


def is_weekend(now: Optional[datetime] = None) -> bool:
    now = _resolve_now(now)
    return now.weekday() in WEEKEND_WEEKDAYS


def is_holiday(now: Optional[datetime] = None) -> bool:
    """env KIS_HOLIDAYS ∪ holiday_service(API 캐시/폴백) 합집합으로 휴일 여부 판정"""
    now = _resolve_now(now)
    date_str = now.strftime("%Y-%m-%d")
    if date_str in get_holidays():
        return True
    try:
        return holiday_service.is_holiday(date_str)
    except Exception:
        # holiday_service는 내부적으로 예외를 흡수하지만, 이중 안전장치로 한 번 더 감싼다.
        return False


def is_market_open(now: Optional[datetime] = None) -> bool:
    """정규장(09:00~15:30) 여부. 주말/휴일이면 False"""
    now = _resolve_now(now)
    if is_weekend(now) or is_holiday(now):
        return False
    t = now.time()
    return REGULAR_OPEN <= t < REGULAR_CLOSE


def is_auction_time(now: Optional[datetime] = None) -> bool:
    """동시호가(개장 전 08:30~09:00 / 폐장 전 15:20~15:30) 여부. 주말/휴일이면 False"""
    now = _resolve_now(now)
    if is_weekend(now) or is_holiday(now):
        return False
    t = now.time()
    return (MORNING_AUCTION_START <= t < MORNING_AUCTION_END) or (
        CLOSING_AUCTION_START <= t < CLOSING_AUCTION_END
    )
