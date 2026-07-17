# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/kis/holiday_service.py
"""
KIS 국내휴장일조회 API 연동 - 휴장일 자동 판정 (사람 개입 없음)

- TR ID: CTCA0903R (국내휴장일조회), GET /uapi/domestic-stock/v1/quotations/chk-holiday
- 3단 폴백 (is_holiday):
    ① 오늘 갱신된(fresh) API 캐시 파일 사용
    ② 캐시가 오래됐어도(stale) 파일이 있으면 그대로 사용 (로그로만 알림)
    ③ 캐시 파일 자체가 없으면 env KIS_HOLIDAYS 로 폴백
  is_holiday() 자체는 로컬 캐시 파일만 읽고 네트워크 호출을 하지 않는다.
  실제 API 호출(갱신)은 refresh_holiday_cache()에서만 수행하며, 하루 1회로 제한한다.
- 이 API는 실전(live) 도메인 전용 TR로 알려져 있어(모의투자 미지원 가능성),
  항상 mode="live" 자격증명으로 호출한다. 실전 키가 없으면 조용히 폴백 ③으로 넘어간다.
  (2026-07-17 실전 키로 실호출 검증 완료 - 정상 응답 확인)
- market_hours.py 가 이 모듈을 가져다 쓴다(단방향 의존, 순환 임포트 방지를 위해
  이 모듈은 market_hours를 임포트하지 않는다 - env 파싱 로직은 소규모로 중복 구현).
- 어떤 예외도 상위(main_kis.py 루프 등)로 전파하지 않는다 - 모든 실패는 폴백 또는
  False 반환으로 흡수한다.
"""

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Set

import requests

from src.adapters.kis import auth as kis_auth
from src.adapters.kis.throttle import RateLimiter
from src.paths import get_state_path

LOG_PREFIX = "[HOLIDAY_SERVICE]"

KST = timezone(timedelta(hours=9))

TR_ID_HOLIDAY = "CTCA0903R"  # 국내휴장일조회
HOLIDAY_PATH = "/uapi/domestic-stock/v1/quotations/chk-holiday"

# 조회일 기준 향후 며칠치를 캐시에 채워둘지. 캐시 자체는 하루 1회만 API로 갱신한다.
HOLIDAY_LOOKAHEAD_DAYS = 30

CACHE_FILENAME = "kis_holidays_cache.json"

_limiter_lock = threading.Lock()
_limiter: Optional[RateLimiter] = None


def _get_limiter() -> RateLimiter:
    """live 모드 레이트리미터를 지연 생성(모듈 임포트 시점에 env를 읽지 않도록)"""
    global _limiter
    with _limiter_lock:
        if _limiter is None:
            _limiter = RateLimiter(mode="live")
        return _limiter


# ──────────────────────────────────────────────
# 캐시 파일 I/O
# ──────────────────────────────────────────────


def get_cache_path() -> str:
    return get_state_path(CACHE_FILENAME)


def _load_cache() -> dict:
    path = get_cache_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError) as e:
        print(f"{LOG_PREFIX}[WARN] 캐시 로드 실패, 빈 캐시로 취급 error={e}")
        return {}


def _save_cache(cache: dict) -> None:
    path = get_cache_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def _today_kst_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def _cache_is_fresh(cache: dict, today_str: str) -> bool:
    """
    캐시가 갱신 불필요할 만큼 신선한지 여부.

    한 번의 API 갱신이 ~30일치를 커버하므로 매일 갱신은 불필요하다.
    매일 갱신하면 실전 토큰이 매일 발급돼 사용자에게 KIS 보안 알림이 매일 발송됨
    (2026-07-17 확인) → 기본 7일 이내 갱신본이면 fresh로 간주.
    env KIS_HOLIDAY_REFRESH_DAYS로 조정 가능.
    """
    fetched_at = cache.get("fetched_at")
    if not fetched_at:
        return False
    try:
        interval_days = int(os.getenv("KIS_HOLIDAY_REFRESH_DAYS", "7"))
    except (TypeError, ValueError):
        interval_days = 7
    try:
        fetched_date = datetime.strptime(str(fetched_at)[:10], "%Y-%m-%d").date()
        today = datetime.strptime(today_str, "%Y-%m-%d").date()
        return (today - fetched_date).days < interval_days
    except ValueError:
        return False


def _normalize_date(value) -> str:
    """date/datetime/'YYYY-MM-DD' 문자열 -> 'YYYY-MM-DD' 문자열"""
    if isinstance(value, str):
        return value[:10]
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    raise TypeError(f"지원하지 않는 date 타입: {type(value)!r}")


def _env_holidays() -> Set[str]:
    """
    env KIS_HOLIDAYS 파싱. market_hours.get_holidays()와 동일 로직이지만,
    market_hours <-> holiday_service 순환 임포트를 피하기 위해 여기서 별도 구현한다.
    """
    raw = os.getenv("KIS_HOLIDAYS", "")
    return {part.strip() for part in raw.split(",") if part.strip()}


# ──────────────────────────────────────────────
# API 호출 (실전 도메인 전용) / 응답 파싱
# ──────────────────────────────────────────────


def _parse_holiday_response(data: dict) -> List[str]:
    """
    국내휴장일조회 응답 -> 휴장일('YYYY-MM-DD') 리스트.

    필드명 bass_dt(기준일자)/opnd_yn(개장여부 Y/N)은 2026-07-17 실전 도메인 실호출로
    검증 완료 - output 배열 각 행에 bass_dt/wday_dvsn_cd/bzdy_yn/tr_day_yn/opnd_yn/
    sttl_day_yn이 내려오며, 주말/공휴일은 opnd_yn="N"으로 표시된다(bzdy_yn과 일치 확인).
    """
    rows = data.get("output", []) or []
    holidays: List[str] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        bass_dt = item.get("bass_dt")
        opnd_yn = item.get("opnd_yn")
        if not bass_dt or opnd_yn is None:
            continue
        if opnd_yn != "Y":
            try:
                holidays.append(datetime.strptime(bass_dt, "%Y%m%d").strftime("%Y-%m-%d"))
            except ValueError:
                continue
    return holidays


MAX_HOLIDAY_API_PAGES = 5  # 페이지 점프 안전 상한(무한루프 방지)


def _fetch_holidays_via_api(days: int = HOLIDAY_LOOKAHEAD_DAYS) -> List[str]:
    """
    실전(live) 도메인으로 국내휴장일조회(CTCA0903R) API를 호출해 오늘부터 `days`일간의
    휴장일 목록을 수집한다. 실패 시 예외를 던진다(호출자인 refresh_holiday_cache가 처리).

    실호출로 확인된 실제 응답 동작(2026-07-17 실전 도메인 검증):
    - BASS_DT 1건을 조회해도 "그 날짜 1행"이 아니라, 해당 날짜부터 순차적으로
      약 24일치 캘린더(output 배열, 각 행에 opnd_yn 포함)를 한 번에 반환한다.
    - 응답 헤더 tr_cont가 "M"이면 더 이어지는 데이터가 있다는 뜻이고, 응답 바디에
      ctx_area_nk/ctx_area_fk 커서 값이 함께 내려온다.
    - 다만 이 커서(CTX_AREA_NK)를 다음 요청에 그대로 실어 보내는 정확한 관례는
      실키로 검증하지 못했다(TODO). 대신 안전하게 "마지막으로 받은 날짜의 다음 날"을
      새 BASS_DT로 삼아 재조회하는 방식으로 필요한 일수만큼 페이지를 이어붙인다.
    """
    app_key, app_secret, _ = kis_auth.get_credentials(mode="live")
    token = kis_auth.get_access_token(mode="live")
    base_url = kis_auth.get_base_url(mode="live")
    headers = {
        "content-type": "application/json; charset=utf-8",
        "authorization": f"Bearer {token}",
        "appkey": app_key,
        "appsecret": app_secret,
        "tr_id": TR_ID_HOLIDAY,
        "custtype": "P",
    }

    limiter = _get_limiter()
    cursor = datetime.now(KST).date()
    target_end = cursor + timedelta(days=days - 1)
    holidays: List[str] = []

    for _ in range(MAX_HOLIDAY_API_PAGES):
        limiter.acquire()
        params = {
            "BASS_DT": cursor.strftime("%Y%m%d"),
            "CTX_AREA_NK": "",
            "CTX_AREA_FK": "",
        }
        resp = requests.get(
            f"{base_url}{HOLIDAY_PATH}", headers=headers, params=params, timeout=10
        )
        resp.raise_for_status()
        data = resp.json()
        rows = data.get("output", []) or []
        if not rows:
            break
        holidays.extend(_parse_holiday_response(data))

        last_bass_dt = rows[-1].get("bass_dt")
        if not last_bass_dt:
            break
        try:
            last_date = datetime.strptime(last_bass_dt, "%Y%m%d").date()
        except ValueError:
            break
        if last_date >= target_end:
            break
        cursor = last_date + timedelta(days=1)

    return holidays


def refresh_holiday_cache(force: bool = False) -> bool:
    """
    캐시 파일을 API로 갱신한다. 오늘 이미 갱신된 캐시가 있으면(force=False) 스킵한다.
    어떤 실패(자격증명 없음/네트워크/파싱 등)도 예외로 던지지 않고 False를 반환한다
    - 이 경우 기존 캐시 파일은 그대로 유지되어 is_holiday()의 stale 폴백에 쓰인다.
    """
    today_str = _today_kst_str()
    cache = _load_cache()
    if not force and _cache_is_fresh(cache, today_str):
        return True

    try:
        holidays = _fetch_holidays_via_api()
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] API 갱신 실패, 기존 캐시 유지 error={e}")
        return False

    new_cache = {
        "fetched_at": datetime.now(KST).isoformat(),
        "holidays": sorted(set(holidays)),
        "source": "api",
    }
    try:
        _save_cache(new_cache)
    except OSError as e:
        print(f"{LOG_PREFIX}[WARN] 캐시 저장 실패 error={e}")
        return False

    print(f"{LOG_PREFIX} 휴장일 캐시 갱신 완료 count={len(new_cache['holidays'])}")
    return True


# ──────────────────────────────────────────────
# 공개 판정 함수
# ──────────────────────────────────────────────


def is_holiday(check_date, mode: Optional[str] = None) -> bool:
    """
    지정 날짜가 KIS 휴장일인지 3단 폴백으로 판정한다. 예외를 전파하지 않는다.

    - check_date: date/datetime 객체 또는 'YYYY-MM-DD' 문자열
    - mode: 현재 미사용(예약) - 이 API는 항상 실전(live) 자격증명으로 조회한다.

    이 함수는 로컬 캐시 파일만 읽는다(네트워크 호출 없음). 캐시 갱신은
    refresh_holiday_cache()가 담당한다.
    """
    try:
        date_str = _normalize_date(check_date)
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] 날짜 정규화 실패, False 반환 error={e}")
        return False

    try:
        cache = _load_cache()
        holidays = cache.get("holidays")
        if holidays is not None:
            if not _cache_is_fresh(cache, _today_kst_str()):
                print(
                    f"{LOG_PREFIX} stale 캐시 사용 fetched_at={cache.get('fetched_at')} "
                    f"date={date_str}"
                )
            return date_str in set(holidays)
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] 캐시 판정 중 오류, env 폴백 error={e}")

    try:
        return date_str in _env_holidays()
    except Exception as e:
        print(f"{LOG_PREFIX}[WARN] env 폴백마저 실패, False 반환 error={e}")
        return False
