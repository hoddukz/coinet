# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/kis/throttle.py
"""
KIS REST API 호출용 슬라이딩 윈도우 레이트 리미터

- env KIS_RATE_LIMIT_PER_SEC 로 초당 허용 호출 수를 지정 (기본: live 10, paper 5)
  -> 실전 한도(초당 20)의 절반을 기본값으로 사용, 모의는 더 낮게(5) 설정.
- 초과 시 예외를 던지지 않고 필요한 만큼 sleep 후 계속 진행한다.
- 여러 스레드에서 공유해도 안전하도록 Lock으로 보호한다.
"""

import os
import threading
import time
from collections import deque
from typing import Optional

DEFAULT_RATE_LIVE = 10.0
DEFAULT_RATE_PAPER = 5.0

WINDOW_SECONDS = 1.0


def get_default_rate(mode: Optional[str] = None) -> float:
    """env KIS_RATE_LIMIT_PER_SEC 우선, 없으면 모드별 기본값"""
    raw = os.getenv("KIS_RATE_LIMIT_PER_SEC")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    mode = (mode or os.getenv("KIS_MODE", "paper")).strip().lower()
    return DEFAULT_RATE_PAPER if mode == "paper" else DEFAULT_RATE_LIVE


class RateLimiter:
    """슬라이딩 윈도우(1초) 방식 thread-safe 레이트 리미터"""

    def __init__(self, rate_per_sec: Optional[float] = None, mode: Optional[str] = None):
        self.rate_per_sec = rate_per_sec if rate_per_sec is not None else get_default_rate(mode)
        if self.rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be positive")
        self._timestamps: deque = deque()
        self._lock = threading.Lock()

    def _evict_expired(self, now: float) -> None:
        while self._timestamps and now - self._timestamps[0] >= WINDOW_SECONDS:
            self._timestamps.popleft()

    def acquire(self) -> None:
        """
        호출 가능할 때까지 (필요 시) 대기한 뒤 슬롯을 소비한다.
        - 예외를 던지지 않는다. 초과분은 sleep으로 처리한다.
        """
        with self._lock:
            now = time.monotonic()
            self._evict_expired(now)

            if len(self._timestamps) >= self.rate_per_sec:
                sleep_time = WINDOW_SECONDS - (now - self._timestamps[0])
                if sleep_time > 0:
                    time.sleep(sleep_time)
                now = time.monotonic()
                self._evict_expired(now)

            self._timestamps.append(time.monotonic())
