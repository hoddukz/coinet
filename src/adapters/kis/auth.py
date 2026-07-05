# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/kis/auth.py
"""
KIS(한국투자증권) OAuth 토큰 발급/캐시/재발급

- 실전/모의 base URL 분리 (env KIS_MODE=paper|live, 기본 paper)
- 토큰은 발급 후 24시간 유효 (KIS 스펙) -> 만료 5분 전까지는 파일 캐시 재사용
  (KIS는 토큰 발급 자체에 분당 호출 제한이 있어 재시작마다 재발급하면 안 됨)
- 키가 없는 경우 모듈 임포트/객체 생성 시점이 아니라 실제 토큰이 필요한
  첫 호출(get_access_token/get_credentials) 시점에만 에러를 낸다.
  -> 키 없이도 이 모듈을 임포트하고 골격 테스트를 통과할 수 있어야 한다.
"""

import json
import os
import threading
from datetime import datetime, timedelta
from typing import Optional, Tuple

import requests

from src.paths import get_state_path

BASE_URL_LIVE = "https://openapi.koreainvestment.com:9443"
BASE_URL_PAPER = "https://openapivts.koreainvestment.com:29443"

TOKEN_EXPIRE_BUFFER_SECONDS = 300  # 만료 5분 전 재발급
DEFAULT_TOKEN_TTL_SECONDS = 86400  # KIS 토큰 기본 유효기간 24시간

_token_lock = threading.Lock()


class KISAuthError(Exception):
    """KIS 인증 관련 오류 (키 누락, 토큰 발급 실패 등)"""


def get_mode() -> str:
    """현재 모드(paper|live) 반환. env KIS_MODE, 기본 paper(모의투자, 안전)"""
    mode = os.getenv("KIS_MODE", "paper").strip().lower()
    if mode not in ("paper", "live"):
        raise KISAuthError(f"KIS_MODE는 'paper' 또는 'live'여야 합니다 (현재: {mode!r})")
    return mode


def get_base_url(mode: Optional[str] = None) -> str:
    mode = mode or get_mode()
    return BASE_URL_LIVE if mode == "live" else BASE_URL_PAPER


def get_credentials(mode: Optional[str] = None) -> Tuple[str, str, str]:
    """
    (app_key, app_secret, account_no) 반환.
    키가 없으면 여기(첫 호출 시점)에서 KISAuthError 발생.
    """
    mode = mode or get_mode()
    if mode == "paper":
        app_key = os.getenv("KIS_PAPER_APP_KEY")
        app_secret = os.getenv("KIS_PAPER_APP_SECRET")
        account_no = os.getenv("KIS_PAPER_ACCOUNT_NO")
    else:
        app_key = os.getenv("KIS_APP_KEY")
        app_secret = os.getenv("KIS_APP_SECRET")
        account_no = os.getenv("KIS_ACCOUNT_NO")

    if not app_key or not app_secret:
        raise KISAuthError(
            f"KIS 인증 정보가 설정되지 않았습니다 (mode={mode}). "
            f"환경변수 KIS_{'PAPER_' if mode == 'paper' else ''}APP_KEY / "
            f"KIS_{'PAPER_' if mode == 'paper' else ''}APP_SECRET 을 설정하세요."
        )
    return app_key, app_secret, account_no


def get_token_cache_path() -> str:
    return get_state_path("kis_token.json")


def _now() -> datetime:
    return datetime.now()


def _load_token_cache() -> dict:
    path = get_token_cache_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_token_cache(cache: dict) -> None:
    path = get_token_cache_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def _is_token_valid(entry: Optional[dict]) -> bool:
    if not entry:
        return False
    expires_at = entry.get("expires_at")
    access_token = entry.get("access_token")
    if not expires_at or not access_token:
        return False
    try:
        expire_dt = datetime.fromisoformat(expires_at)
    except (TypeError, ValueError):
        return False
    return _now() < expire_dt - timedelta(seconds=TOKEN_EXPIRE_BUFFER_SECONDS)


def _request_new_token(mode: str) -> dict:
    app_key, app_secret, _ = get_credentials(mode)
    base_url = get_base_url(mode)
    url = f"{base_url}/oauth2/tokenP"
    payload = {
        "grant_type": "client_credentials",
        "appkey": app_key,
        "appsecret": app_secret,
    }
    resp = requests.post(url, json=payload, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    # TODO(7/6 키 발급 후 실제 확인): 실제 응답 필드명(access_token, expires_in 등)과
    # 만료 표기 방식(access_token_token_expired 문자열 포함 여부 등)을 실제 응답으로 재검증할 것.
    access_token = data.get("access_token")
    if not access_token:
        raise KISAuthError(f"KIS 토큰 발급 응답에 access_token이 없습니다: {data}")
    expires_in = int(data.get("expires_in", DEFAULT_TOKEN_TTL_SECONDS))
    expires_at = (_now() + timedelta(seconds=expires_in)).isoformat()
    return {"access_token": access_token, "expires_at": expires_at}


def get_access_token(mode: Optional[str] = None, force_refresh: bool = False) -> str:
    """
    유효한 access token 반환. 파일 캐시에 유효한 토큰이 있으면 재사용,
    없거나 만료 임박이면 재발급한다.
    """
    mode = mode or get_mode()
    with _token_lock:
        cache = _load_token_cache()
        entry = cache.get(mode)
        if not force_refresh and _is_token_valid(entry):
            return entry["access_token"]

        entry = _request_new_token(mode)
        cache[mode] = entry
        _save_token_cache(cache)
        return entry["access_token"]
