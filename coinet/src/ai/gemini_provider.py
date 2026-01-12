# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/gemini_provider.py

"""
Gemini AI Provider
- Google Gemini API를 사용한 매매 판단
- 라운드 로빈으로 여러 API 키 순환 사용
"""

import os
import json
from typing import List, Optional

from .base_provider import AIProvider, TradingDecision, MarketContext, Action


class GeminiProvider(AIProvider):
    """
    Google Gemini API Provider (라운드 로빈)

    환경변수:
        GEMINI_API_KEY: 기본 API 키
        GEMINI_API_KEY_1, GEMINI_API_KEY_2, ...: 추가 API 키들
        GEMINI_MODEL: 사용할 모델 (기본: gemini-2.5-flash)
    """

    # 클래스 변수로 현재 인덱스 관리 (인스턴스 간 공유)
    _current_key_index = 0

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

    def _get_next_key(self) -> str:
        """라운드 로빈으로 다음 API 키 반환"""
        key = self.api_keys[GeminiProvider._current_key_index]
        GeminiProvider._current_key_index = (GeminiProvider._current_key_index + 1) % len(self.api_keys)
        return key

    def _get_client(self, api_key: str):
        """API 키로 클라이언트 생성"""
        return self._genai.Client(api_key=api_key)

    def analyze(self, context: MarketContext) -> TradingDecision:
        """단일 종목 분석 (라운드 로빈 + 실패 시 다음 키 시도)"""
        prompt = self._build_prompt(context)

        # 모든 키 시도
        last_error = None
        for attempt in range(len(self.api_keys)):
            api_key = self._get_next_key()
            key_num = self.api_keys.index(api_key) + 1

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

                # 할당량 초과면 다음 키로
                if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg:
                    print(f"[Gemini] API 키 #{key_num} 할당량 초과, 다음 키 시도...")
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
        """여러 종목 한 번에 분석"""
        prompt = self._build_multi_prompt(contexts)

        last_error = None
        for attempt in range(len(self.api_keys)):
            api_key = self._get_next_key()
            key_num = self.api_keys.index(api_key) + 1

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

                if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg:
                    print(f"[Gemini] API 키 #{key_num} 할당량 초과, 다음 키 시도...")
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
        """다중 종목 응답 파싱"""
        decisions = []

        try:
            import re
            json_match = re.search(r'\[.*\]', response_text, re.DOTALL)
            if json_match:
                data_list = json.loads(json_match.group())
                for data, ctx in zip(data_list, contexts):
                    decisions.append(self._dict_to_decision(data, ctx.symbol))
                return decisions
        except Exception:
            pass

        for ctx in contexts:
            decisions.append(
                TradingDecision(
                    action=Action.HOLD,
                    symbol=ctx.symbol,
                    confidence=0.0,
                    reason="응답 파싱 실패",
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
