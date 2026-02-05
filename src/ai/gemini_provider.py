# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/coinet/src/ai/gemini_provider.py

"""
Gemini AI Provider
- Google Gemini API를 사용한 매매 판단
- 라운드 로빈으로 여러 API 키 순환 사용
- P1-515: 키 쿨타임 관리 (429/503 시 자동 제외)
- P1-517: 쿨타임 환경변수 파라미터화 + 파싱 방어
"""

import os
import json
from datetime import datetime, timedelta
from typing import List, Optional, Dict

from .base_provider import AIProvider, TradingDecision, MarketContext, Action


# P1-517-R01-01: 환경변수 파싱 방어 (모듈 레벨)
_cooldown_parse_warned = False


def _parse_cooldown_seconds() -> int:
    """GEMINI_COOLDOWN_SEC 환경변수를 안전하게 파싱 (크래시 방지)"""
    global _cooldown_parse_warned
    default = 3600
    min_value = 60

    raw = os.getenv("GEMINI_COOLDOWN_SEC", "").strip()

    # 빈 값이면 기본값 사용
    if not raw:
        return default

    try:
        sec = int(raw)
    except (ValueError, TypeError):
        if not _cooldown_parse_warned:
            print(f"[Gemini][WARN] GEMINI_COOLDOWN_SEC 파싱 실패 ('{raw}') → 기본값 {default}s 사용")
            _cooldown_parse_warned = True
        return default

    # 최소값 방어
    if sec < min_value:
        if not _cooldown_parse_warned:
            print(f"[Gemini][WARN] GEMINI_COOLDOWN_SEC={sec}s < {min_value}s → {min_value}s로 보정")
            _cooldown_parse_warned = True
        return min_value

    return sec


class GeminiProvider(AIProvider):
    """
    Google Gemini API Provider (라운드 로빈 + 쿨타임)

    환경변수:
        GEMINI_API_KEY: 기본 API 키
        GEMINI_API_KEY_1, GEMINI_API_KEY_2, ...: 추가 API 키들
        GEMINI_MODEL: 사용할 모델 (기본: gemini-2.5-flash)
    """

    # 클래스 변수 (인스턴스 간 공유)
    _current_key_index = 0
    _key_cooldown: Dict[int, Dict] = {}  # P1-515: {index: {"cooldown_until": datetime, "last_error": str}}

    # P1-515: 쿨타임 설정, P1-517: 환경변수 파라미터화 + 파싱 방어
    COOLDOWN_SECONDS = _parse_cooldown_seconds()

    def __init__(self, api_keys: List[str] = None, model: str = None):
        super().__init__()
        self.name = "Gemini"
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

        # API 키 수집 (환경변수에서)
        if api_keys:
            self.api_keys = api_keys
        else:
            self.api_keys = self._collect_api_keys()

        if not self.api_keys:
            raise ValueError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")

        print(f"[Gemini] {len(self.api_keys)}개의 API 키 로드됨 (라운드 로빈)")

        # Gemini SDK 임포트
        try:
            from google import genai
            self._genai = genai
        except ImportError:
            raise ImportError("google-genai 패키지를 설치해주세요: pip install google-genai")

    def _collect_api_keys(self) -> List[str]:
        """환경변수에서 모든 API 키 수집"""
        keys = []

        # GEMINI_API_KEY_1, _2, _3, ... 형태로 수집
        for i in range(1, 10):  # 최대 9개까지
            key = os.getenv(f"GEMINI_API_KEY_{i}")
            if key:
                keys.append(key)

        # GEMINI_API_KEY도 추가 (있으면)
        default_key = os.getenv("GEMINI_API_KEY")
        if default_key and default_key not in keys:
            keys.insert(0, default_key)

        return keys

    # P1-515: 쿨타임 관련 메서드들
    def _is_cooldown_error(self, error_msg: str) -> bool:
        """쿨타임 진입 조건 에러인지 확인"""
        error_lower = error_msg.lower()
        cooldown_patterns = [
            "429", "resource_exhausted", "quota", "rate limit", "rate_limit",
            "503", "unavailable", "overloaded"
        ]
        return any(pattern in error_lower for pattern in cooldown_patterns)

    def _set_cooldown(self, key_index: int, error_msg: str):
        """키를 쿨타임 상태로 설정"""
        cooldown_until = datetime.now() + timedelta(seconds=self.COOLDOWN_SECONDS)
        GeminiProvider._key_cooldown[key_index] = {
            "cooldown_until": cooldown_until,
            "last_error": error_msg
        }
        minutes = self.COOLDOWN_SECONDS / 60
        err_summary = error_msg[:120] if len(error_msg) > 120 else error_msg
        print(f"[Gemini][COOLDOWN] API key #{key_index + 1} disabled for {minutes:.1f}m (cooldown={self.COOLDOWN_SECONDS}s) err=\"{err_summary}\"")

    def _is_in_cooldown(self, key_index: int) -> bool:
        """키가 쿨타임 상태인지 확인"""
        if key_index not in GeminiProvider._key_cooldown:
            return False
        cooldown_info = GeminiProvider._key_cooldown[key_index]
        return datetime.now() < cooldown_info["cooldown_until"]

    def _get_remaining_cooldown_seconds(self, key_index: int) -> int:
        """남은 쿨타임 시간(초) 반환 (음수면 0으로 클램프)"""
        if key_index not in GeminiProvider._key_cooldown:
            return 0
        cooldown_info = GeminiProvider._key_cooldown[key_index]
        remaining = (cooldown_info["cooldown_until"] - datetime.now()).total_seconds()
        return max(0, int(remaining))

    def _clear_cooldown(self, key_index: int):
        """키의 쿨타임 해제"""
        if key_index in GeminiProvider._key_cooldown:
            del GeminiProvider._key_cooldown[key_index]
            print(f"[Gemini][RECOVER] API key #{key_index + 1} cooldown expired (cooldown={self.COOLDOWN_SECONDS}s)")

    def _get_next_key(self) -> Optional[str]:
        """쿨타임을 고려한 다음 API 키 반환 (모든 키 쿨타임이면 None)"""
        start_index = GeminiProvider._current_key_index
        checked = 0

        while checked < len(self.api_keys):
            key_index = GeminiProvider._current_key_index
            GeminiProvider._current_key_index = (GeminiProvider._current_key_index + 1) % len(self.api_keys)

            # 쿨타임 만료 체크 → 자동 해제
            if key_index in GeminiProvider._key_cooldown:
                if not self._is_in_cooldown(key_index):
                    self._clear_cooldown(key_index)
                else:
                    # 아직 쿨타임 중 → 스킵
                    remaining_sec = self._get_remaining_cooldown_seconds(key_index)
                    print(f"[Gemini][SKIP] API key #{key_index + 1} in cooldown (remaining={remaining_sec}s)")
                    checked += 1
                    continue

            # 사용 가능한 키 반환
            return self.api_keys[key_index]

        # 모든 키가 쿨타임
        return None

    def _get_client(self, api_key: str):
        """API 키로 클라이언트 생성"""
        return self._genai.Client(api_key=api_key)

    def analyze(self, context: MarketContext) -> TradingDecision:
        """단일 종목 분석 (P1-515: 쿨타임 기반 키 선택 + 폴백)"""
        prompt = self._build_prompt(context)

        # 모든 키 시도
        last_error = None
        for attempt in range(len(self.api_keys)):
            api_key = self._get_next_key()

            # P1-515: 모든 키가 쿨타임이면 HOLD 폴백
            if api_key is None:
                print(f"[Gemini] 모든 API 키가 쿨타임 상태입니다")
                return TradingDecision(
                    action=Action.HOLD,
                    symbol=context.symbol,
                    confidence=0.0,
                    reason="모든 API 키 쿨타임 (HOLD 폴백)",
                )

            key_index = self.api_keys.index(api_key)
            key_num = key_index + 1

            try:
                client = self._get_client(api_key)
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                )
                print(f"[Gemini] API 키 #{key_num} 사용 성공")
                return self._parse_response(response.text, context.symbol)

            except Exception as e:
                error_msg = str(e)
                last_error = e

                # P1-515: 쿨타임 조건 에러면 쿨타임 설정 후 다음 키로
                if self._is_cooldown_error(error_msg):
                    self._set_cooldown(key_index, error_msg)
                    continue
                else:
                    # 다른 에러면 바로 반환
                    print(f"[Gemini] API 키 #{key_num} 오류: {e}")
                    break

        # 모든 키 실패
        print(f"[Gemini] 모든 API 키 실패: {last_error}")
        return TradingDecision(
            action=Action.HOLD,
            symbol=context.symbol,
            confidence=0.0,
            reason=f"API 오류: {str(last_error)}",
        )

    def analyze_multiple(self, contexts: List[MarketContext]) -> List[TradingDecision]:
        """여러 종목 한 번에 분석 (P1-515: 쿨타임 기반 키 선택 + 폴백)"""
        prompt = self._build_multi_prompt(contexts)

        last_error = None
        for attempt in range(len(self.api_keys)):
            api_key = self._get_next_key()

            # P1-515: 모든 키가 쿨타임이면 HOLD 폴백
            if api_key is None:
                print(f"[Gemini] 모든 API 키가 쿨타임 상태입니다")
                return [
                    TradingDecision(
                        action=Action.HOLD,
                        symbol=ctx.symbol,
                        confidence=0.0,
                        reason="모든 API 키 쿨타임 (HOLD 폴백)",
                    )
                    for ctx in contexts
                ]

            key_index = self.api_keys.index(api_key)
            key_num = key_index + 1

            try:
                client = self._get_client(api_key)
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                )
                print(f"[Gemini] API 키 #{key_num} 사용 성공")
                return self._parse_multi_response(response.text, contexts)

            except Exception as e:
                error_msg = str(e)
                last_error = e

                # P1-515: 쿨타임 조건 에러면 쿨타임 설정 후 다음 키로
                if self._is_cooldown_error(error_msg):
                    self._set_cooldown(key_index, error_msg)
                    continue
                else:
                    print(f"[Gemini] API 키 #{key_num} 오류: {e}")
                    break

        # 모든 키 실패
        print(f"[Gemini] 모든 API 키 실패: {last_error}")
        return [
            TradingDecision(
                action=Action.HOLD,
                symbol=ctx.symbol,
                confidence=0.0,
                reason=f"API 오류: {str(last_error)}",
            )
            for ctx in contexts
        ]

    def _build_prompt(self, context: MarketContext) -> str:
        """단일 종목 분석용 프롬프트 생성"""
        from ..prompts.trading_prompt import get_trading_prompt
        return get_trading_prompt(context)

    def _build_multi_prompt(self, contexts: List[MarketContext]) -> str:
        """다중 종목 분석용 프롬프트 생성"""
        from ..prompts.trading_prompt import get_multi_trading_prompt
        return get_multi_trading_prompt(contexts)

    def _parse_multi_response(
        self, response_text: str, contexts: List[MarketContext]
    ) -> List[TradingDecision]:
        """다중 종목 응답 파싱 (symbol 기반 매칭)"""
        import re

        # JSON 배열 추출 시도
        parsed_list = None
        try:
            # ```json ... ``` 블록 내부 추출
            json_match = re.search(r'```json\s*(\[.*?\])\s*```', response_text, re.DOTALL)
            if json_match:
                parsed_list = json.loads(json_match.group(1))
        except Exception:
            pass

        if parsed_list is None:
            try:
                # 직접 배열 추출
                json_match = re.search(r'\[.*\]', response_text, re.DOTALL)
                if json_match:
                    parsed_list = json.loads(json_match.group())
            except Exception:
                pass

        if not parsed_list or not isinstance(parsed_list, list):
            print(f"[Gemini] multi_response 파싱 실패 → 전체 HOLD")
            return [
                TradingDecision(
                    action=Action.HOLD,
                    symbol=ctx.symbol,
                    confidence=0.0,
                    reason="멀티 응답 파싱 실패",
                )
                for ctx in contexts
            ]

        # symbol 기반 매칭 (AI 응답 순서가 contexts와 다를 수 있음)
        symbol_map = {}
        for data in parsed_list:
            if isinstance(data, dict):
                sym = data.get("symbol", "")
                symbol_map[sym] = data

        decisions = []
        for ctx in contexts:
            data = symbol_map.get(ctx.symbol)
            if data:
                decisions.append(self._dict_to_decision(data, ctx.symbol))
            else:
                print(f"[Gemini] multi_response에서 {ctx.symbol} 누락 → HOLD")
                decisions.append(
                    TradingDecision(
                        action=Action.HOLD,
                        symbol=ctx.symbol,
                        confidence=0.0,
                        reason=f"AI 응답에서 {ctx.symbol} 누락",
                    )
                )

        return decisions

    def get_info(self) -> dict:
        """Provider 정보"""
        return {
            "name": self.name,
            "model": self.model,
            "api_keys_count": len(self.api_keys),
            "current_key_index": GeminiProvider._current_key_index,
        }
