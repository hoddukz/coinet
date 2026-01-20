# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/openai_provider.py

"""
OpenAI GPT Provider
- OpenAI API를 사용한 매매 판단
"""

import os
import json
from typing import List

from .base_provider import AIProvider, TradingDecision, MarketContext, Action


class OpenAIProvider(AIProvider):
    """
    OpenAI GPT API Provider

    환경변수:
        OPENAI_API_KEY: OpenAI API 키
        OPENAI_MODEL: 사용할 모델 (기본: gpt-4o-mini)
    """

    def __init__(self, api_key: str = None, model: str = None):
        super().__init__()
        self.name = "OpenAI"
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")

        if not self.api_key:
            raise ValueError("OPENAI_API_KEY 환경변수가 설정되지 않았습니다.")

        # OpenAI SDK 초기화
        try:
            from openai import OpenAI
            self._client = OpenAI(api_key=self.api_key)
        except ImportError:
            raise ImportError("openai 패키지를 설치해주세요: pip install openai")

    def analyze(self, context: MarketContext) -> TradingDecision:
        """단일 종목 분석"""
        prompt = self._build_prompt(context)

        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self._get_system_prompt()},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,  # 일관성 있는 응답
                max_tokens=1000,
            )
            return self._parse_response(response.choices[0].message.content, context.symbol)
        except Exception as e:
            print(f"[OpenAI] 분석 실패: {e}")
            return TradingDecision(
                action=Action.HOLD,
                symbol=context.symbol,
                confidence=0.0,
                reason=f"API 오류: {str(e)}",
            )

    def analyze_multiple(self, contexts: List[MarketContext]) -> List[TradingDecision]:
        """여러 종목 한 번에 분석"""
        prompt = self._build_multi_prompt(contexts)

        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self._get_system_prompt()},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=2000,
            )
            return self._parse_multi_response(response.choices[0].message.content, contexts)
        except Exception as e:
            print(f"[OpenAI] 다중 분석 실패: {e}")
            return [
                TradingDecision(
                    action=Action.HOLD,
                    symbol=ctx.symbol,
                    confidence=0.0,
                    reason=f"API 오류: {str(e)}",
                )
                for ctx in contexts
            ]

    def _get_system_prompt(self) -> str:
        """시스템 프롬프트"""
        return """당신은 암호화폐 트레이딩 전문가입니다.
주어진 시장 데이터를 분석하고 매매 판단을 내려주세요.
응답은 반드시 JSON 형식으로 해주세요."""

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
