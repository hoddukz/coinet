# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_throttle.py
"""RateLimiter(슬라이딩 윈도우) 단위 테스트 - API 키 불필요"""

import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.adapters.kis.throttle import RateLimiter, get_default_rate


def test_default_rate_paper_vs_live(monkeypatch):
    monkeypatch.delenv("KIS_RATE_LIMIT_PER_SEC", raising=False)
    assert get_default_rate(mode="paper") == 5.0
    assert get_default_rate(mode="live") == 10.0


def test_default_rate_env_override(monkeypatch):
    monkeypatch.setenv("KIS_RATE_LIMIT_PER_SEC", "3")
    assert get_default_rate(mode="live") == 3.0
    assert get_default_rate(mode="paper") == 3.0


def test_15_requests_respect_10_per_sec_limit():
    """15개 요청을 10/s 제한으로 보내면 최소 약 0.5초 이상 걸려야 한다 (예외 없이 sleep으로 처리)"""
    limiter = RateLimiter(rate_per_sec=10)
    start = time.monotonic()
    for _ in range(15):
        limiter.acquire()
    elapsed = time.monotonic() - start

    # 15개 요청 중 10개는 즉시 통과, 나머지 5개는 윈도우가 밀릴 때까지 대기해야 하므로
    # 최소 0.4초 이상은 걸려야 한다. (상한은 넉넉하게 잡아 flake 방지)
    assert elapsed >= 0.4
    assert elapsed < 5.0


def test_acquire_does_not_raise_when_over_limit():
    """제한 초과 시 예외가 아니라 sleep으로 처리되어야 한다"""
    limiter = RateLimiter(rate_per_sec=2)
    for _ in range(5):
        limiter.acquire()  # 예외 없이 통과해야 함


def test_thread_safety_no_crash_under_concurrency():
    """여러 스레드에서 동시에 acquire() 호출해도 예외 없이 완료되어야 한다"""
    limiter = RateLimiter(rate_per_sec=20)
    errors = []

    def worker():
        try:
            for _ in range(5):
                limiter.acquire()
        except Exception as e:  # pragma: no cover - 실패 시 진단용
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors


def test_invalid_rate_raises_value_error():
    try:
        RateLimiter(rate_per_sec=0)
        assert False, "should have raised"
    except ValueError:
        pass
