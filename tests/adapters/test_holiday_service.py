# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_holiday_service.py
"""
KIS 휴장일 자동조회(holiday_service) 단위 테스트 - API 키/네트워크 불필요

- 캐시 히트(fresh) / stale 캐시 폴백 / env 폴백 / API 응답 파싱 을 검증한다.
- 실제 네트워크 호출은 하지 않는다: is_holiday()는 원래 로컬 캐시만 읽고,
  API 호출이 필요한 refresh_holiday_cache() 테스트는 _fetch_holidays_via_api를
  monkeypatch로 대체한다.
"""

import json
import os
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.adapters.kis import holiday_service


def _isolate_cache(monkeypatch, tmp_path):
    """캐시 파일 경로를 tmp_path 하위로 격리 - 실제 archive/state를 건드리지 않는다"""
    cache_path = str(tmp_path / "kis_holidays_cache.json")
    monkeypatch.setattr(holiday_service, "get_cache_path", lambda: cache_path)
    return cache_path


def _write_cache(cache_path: str, fetched_at: str, holidays: list, source: str = "api"):
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump({"fetched_at": fetched_at, "holidays": holidays, "source": source}, f)


# ──────────────────────────────────────────────
# ① 캐시 히트 (fresh)
# ──────────────────────────────────────────────


def test_cache_hit_returns_true_for_holiday_in_fresh_cache(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    today_iso = datetime.now(holiday_service.KST).isoformat()
    _write_cache(cache_path, today_iso, ["2026-07-17"])

    assert holiday_service.is_holiday("2026-07-17") is True


def test_cache_hit_returns_false_for_non_holiday_in_fresh_cache(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    today_iso = datetime.now(holiday_service.KST).isoformat()
    _write_cache(cache_path, today_iso, ["2026-07-17"])

    assert holiday_service.is_holiday("2026-07-20") is False


def test_is_holiday_accepts_date_and_datetime_objects(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    today_iso = datetime.now(holiday_service.KST).isoformat()
    _write_cache(cache_path, today_iso, ["2026-07-17"])

    assert holiday_service.is_holiday(date(2026, 7, 17)) is True
    assert holiday_service.is_holiday(datetime(2026, 7, 17, 10, 0)) is True
    assert holiday_service.is_holiday(date(2026, 7, 18)) is False


# ──────────────────────────────────────────────
# ② stale 캐시 폴백
# ──────────────────────────────────────────────


def test_stale_cache_still_used_as_fallback(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    stale_dt = (datetime.now(holiday_service.KST) - timedelta(days=40)).isoformat()
    _write_cache(cache_path, stale_dt, ["2026-07-17"])

    # stale 이어도 캐시에 있는 값은 그대로 사용된다 (네트워크 호출 없이)
    assert holiday_service.is_holiday("2026-07-17") is True
    assert holiday_service.is_holiday("2026-01-01") is False


# ──────────────────────────────────────────────
# ③ env 폴백 (캐시 파일 자체가 없음)
# ──────────────────────────────────────────────


def test_no_cache_falls_back_to_env(monkeypatch, tmp_path):
    _isolate_cache(monkeypatch, tmp_path)  # 캐시 파일을 만들지 않음(경로만 격리)
    monkeypatch.setenv("KIS_HOLIDAYS", "2026-07-17,2026-01-01")

    assert holiday_service.is_holiday("2026-07-17") is True
    assert holiday_service.is_holiday("2026-07-18") is False


def test_no_cache_and_no_env_returns_false(monkeypatch, tmp_path):
    _isolate_cache(monkeypatch, tmp_path)
    monkeypatch.delenv("KIS_HOLIDAYS", raising=False)

    assert holiday_service.is_holiday("2026-07-17") is False


def test_corrupt_cache_file_falls_back_to_env_without_raising(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write("{not valid json")
    monkeypatch.setenv("KIS_HOLIDAYS", "2026-07-17")

    assert holiday_service.is_holiday("2026-07-17") is True
    assert holiday_service.is_holiday("2026-07-18") is False


# ──────────────────────────────────────────────
# API 응답 파싱 (순수 함수, fixture 기반)
# ──────────────────────────────────────────────

FIXTURE_HOLIDAY_RESPONSE = {
    "rt_cd": "0",
    "msg1": "정상처리 되었습니다.",
    "output": [
        {
            "bass_dt": "20260717",
            "wday_dvsn_cd": "05",
            "bzdy_yn": "N",
            "tr_day_yn": "N",
            "opnd_yn": "N",
            "sttl_day_yn": "N",
        }
    ],
}

FIXTURE_OPEN_DAY_RESPONSE = {
    "rt_cd": "0",
    "msg1": "정상처리 되었습니다.",
    "output": [
        {
            "bass_dt": "20260720",
            "wday_dvsn_cd": "01",
            "bzdy_yn": "Y",
            "tr_day_yn": "Y",
            "opnd_yn": "Y",
            "sttl_day_yn": "Y",
        }
    ],
}


def test_parse_holiday_response_extracts_non_open_dates():
    result = holiday_service._parse_holiday_response(FIXTURE_HOLIDAY_RESPONSE)
    assert result == ["2026-07-17"]


def test_parse_holiday_response_ignores_open_dates():
    result = holiday_service._parse_holiday_response(FIXTURE_OPEN_DAY_RESPONSE)
    assert result == []


def test_parse_holiday_response_handles_missing_output():
    assert holiday_service._parse_holiday_response({}) == []


def test_parse_holiday_response_skips_malformed_rows():
    data = {"output": [{"opnd_yn": "N"}, {"bass_dt": "bad-date", "opnd_yn": "N"}]}
    assert holiday_service._parse_holiday_response(data) == []


# ──────────────────────────────────────────────
# refresh_holiday_cache (API 호출부는 monkeypatch로 대체 - 실네트워크 없음)
# ──────────────────────────────────────────────


def test_refresh_holiday_cache_skips_when_already_fresh_today(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    today_iso = datetime.now(holiday_service.KST).isoformat()
    _write_cache(cache_path, today_iso, ["2026-07-17"])

    called = {"count": 0}

    def _fake_fetch(*args, **kwargs):
        called["count"] += 1
        return ["2099-01-01"]

    monkeypatch.setattr(holiday_service, "_fetch_holidays_via_api", _fake_fetch)

    assert holiday_service.refresh_holiday_cache() is True
    assert called["count"] == 0  # 이미 오늘 갱신됐으므로 API를 호출하지 않는다


def test_refresh_holiday_cache_writes_new_cache_on_success(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    monkeypatch.setattr(
        holiday_service, "_fetch_holidays_via_api", lambda *a, **k: ["2026-07-17", "2026-07-17"]
    )

    assert holiday_service.refresh_holiday_cache() is True

    with open(cache_path, "r", encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["holidays"] == ["2026-07-17"]  # 중복 제거되어 저장됨
    assert saved["source"] == "api"
    assert holiday_service.is_holiday("2026-07-17") is True


def test_refresh_holiday_cache_keeps_old_cache_on_api_failure(monkeypatch, tmp_path):
    cache_path = _isolate_cache(monkeypatch, tmp_path)
    stale_dt = (datetime.now(holiday_service.KST) - timedelta(days=40)).isoformat()
    _write_cache(cache_path, stale_dt, ["2026-01-01"])

    def _raise(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(holiday_service, "_fetch_holidays_via_api", _raise)

    assert holiday_service.refresh_holiday_cache() is False

    with open(cache_path, "r", encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["holidays"] == ["2026-01-01"]  # 기존 캐시 그대로 유지


def test_refresh_holiday_cache_without_live_credentials_fails_gracefully(monkeypatch, tmp_path):
    _isolate_cache(monkeypatch, tmp_path)
    monkeypatch.delenv("KIS_APP_KEY", raising=False)
    monkeypatch.delenv("KIS_APP_SECRET", raising=False)

    # _fetch_holidays_via_api를 대체하지 않고 실제 자격증명 조회 경로를 그대로 태워서
    # KISAuthError -> refresh_holiday_cache가 흡수하는지 확인한다 (네트워크 호출 전에 실패)
    assert holiday_service.refresh_holiday_cache() is False
