# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/groq_provider.py

"""
Groq AI Provider
- Groq API를 사용한 매매 판단 (Llama 3.3 70B 등)
- 무료 티어: 카드 미등록 시 과금 불가, 한도 초과 시 429 에러
- 429/503 에러 시 텔레그램 알림 발송
- 쿨타임 기반 키 관리 (GeminiProvider와 동일 패턴)
"""

import os
import json
from datetime import datetime, timedelta
from typing import List, Optional, Dict

from .base_provider import AIProvider, TradingDecision, MarketContext, Action


_cooldown_parse_warned = False


def _parse_cooldown_seconds() -> int:
    """GROQ_COOLDOWN_SEC 환경변수를 안전하게 파싱"""
    global _cooldown_parse_warned
    default = 60
    min_value = 10

    raw = os.getenv("GROQ_COOLDOWN_SEC", "").strip()
    if not raw:
        return default

    try:
        sec = int(raw)
    except (ValueError, TypeError):
        if not _cooldown_parse_warned:
            print(f"[Groq][WARN] GROQ_COOLDOWN_SEC 파싱 실패 ('{raw}') → 기본값 {default}s 사용")
            _cooldown_parse_warned = True
        return default

    if sec < min_value:
        if not _cooldown_parse_warned:
            print(f"[Groq][WARN] GROQ_COOLDOWN_SEC={sec}s < {min_value}s → {min_value}s로 보정")
            _cooldown_parse_warned = True
        return min_value

    return sec


def _send_groq_alert(message: str):
    """Groq 에러 시 텔레그램 알림 (import 지연으로 순환 참조 방지)"""
    try:
        from src.notification import get_notifier
        notifier = get_notifier()
        if notifier:
            notifier.send_message(f"⚠️ [Groq] {message}")
    except Exception as e:
        print(f"[Groq][ALERT] 텔레그램 알림 실패: {e}")


class GroqProvider(AIProvider):
    """
    Groq API Provider (Llama 3.3 70B 등 오픈소스 모델)

    환경변수:
        GROQ_API_KEY: API 키 (console.groq.com에서 발급)
        GROQ_MODEL: 사용할 모델 (기본: llama-3.3-70b-versatile)
        GROQ_COOLDOWN_SEC: 429 에러 시 쿨타임 (기본: 60초)
    """

    _key_cooldown: Dict[str, Dict] = {}
    _alert_sent: Dict[str, datetime] = {}  # 알림 중복 방지

    COOLDOWN_SECONDS = _parse_cooldown_seconds()
    ALERT_DEDUP_SEC = 1800  # 같은 종류 알림 30분 간격

    def __init__(self):
        super().__init__()
        self.name = "Groq"
        self.model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

        self.api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not self.api_key:
            raise ValueError("GROQ_API_KEY 환경변수가 설정되지 않았습니다.")

        # Groq SDK 임포트
        try:
            from groq import Groq
            self._client = Groq(api_key=self.api_key)
        except ImportError:
            raise ImportError("groq 패키지를 설치해주세요: pip install groq")

        print(f"[Groq] 초기화 완료 (model={self.model})")

    def _is_cooldown_error(self, error_msg: str) -> bool:
        """쿨타임 진입 조건 에러인지 확인"""
        error_lower = error_msg.lower()
        cooldown_patterns = [
            "429", "rate_limit", "rate limit", "quota",
            "503", "unavailable", "overloaded",
        ]
        return any(pattern in error_lower for pattern in cooldown_patterns)

    def _is_in_cooldown(self) -> bool:
        """쿨타임 상태인지 확인"""
        info = GroqProvider._key_cooldown.get("main")
        if not info:
            return False
        if datetime.now() < info["cooldown_until"]:
            return True
        # 쿨타임 만료 → 해제
        del GroqProvider._key_cooldown["main"]
        print(f"[Groq][RECOVER] 쿨타임 해제")
        return False

    def _set_cooldown(self, error_msg: str):
        """쿨타임 설정 + 텔레그램 알림"""
        cooldown_until = datetime.now() + timedelta(seconds=self.COOLDOWN_SECONDS)
        GroqProvider._key_cooldown["main"] = {
            "cooldown_until": cooldown_until,
            "last_error": error_msg,
        }
        minutes = self.COOLDOWN_SECONDS / 60
        err_summary = error_msg[:120] if len(error_msg) > 120 else error_msg
        print(f"[Groq][COOLDOWN] {minutes:.1f}분 쿨타임 (err=\"{err_summary}\")")

        # 텔레그램 알림 (중복 방지)
        self._send_deduped_alert(
            "rate_limit",
            f"Rate Limit 발생 → {minutes:.0f}분 쿨타임\n{err_summary}"
        )

    def _send_deduped_alert(self, alert_type: str, message: str):
        """중복 방지 텔레그램 알림"""
        now = datetime.now()
        last_sent = GroqProvider._alert_sent.get(alert_type)
        if last_sent and (now - last_sent).total_seconds() < self.ALERT_DEDUP_SEC:
            return
        GroqProvider._alert_sent[alert_type] = now
        _send_groq_alert(message)

    def _call_api(self, prompt: str) -> Optional[str]:
        """Groq API 호출 (쿨타임 체크 포함)"""
        if self._is_in_cooldown():
            info = GroqProvider._key_cooldown.get("main", {})
            remaining = (info.get("cooldown_until", datetime.now()) - datetime.now()).total_seconds()
            print(f"[Groq][SKIP] 쿨타임 중 (remaining={int(max(0, remaining))}s)")
            return None

        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=4096,
            )
            return response.choices[0].message.content

        except Exception as e:
            error_msg = str(e)
            if self._is_cooldown_error(error_msg):
                self._set_cooldown(error_msg)
            else:
                print(f"[Groq] API 오류: {error_msg}")
                self._send_deduped_alert(
                    "api_error",
                    f"API 오류 발생\n{error_msg[:200]}"
                )
            raise

    def analyze(self, context: MarketContext) -> TradingDecision:
        """단일 종목 분석"""
        prompt = self._build_prompt(context)

        try:
            response_text = self._call_api(prompt)
            if response_text is None:
                # 쿨타임 중 → HOLD 폴백
                return TradingDecision(
                    action=Action.HOLD,
                    symbol=context.symbol,
                    confidence=0.0,
                    reason="Groq 쿨타임 (HOLD 폴백)",
                )
            print(f"[Groq] 분석 완료 ({context.symbol})")
            return self._parse_response(response_text, context.symbol)

        except Exception as e:
            print(f"[Groq] 분석 실패: {e}")
            return TradingDecision(
                action=Action.HOLD,
                symbol=context.symbol,
                confidence=0.0,
                reason=f"Groq API 오류: {str(e)[:100]}",
            )

    def analyze_multiple(self, contexts: List[MarketContext]) -> List[TradingDecision]:
        """여러 종목 한 번에 분석"""
        prompt = self._build_multi_prompt(contexts)

        try:
            response_text = self._call_api(prompt)
            if response_text is None:
                return [
                    TradingDecision(
                        action=Action.HOLD,
                        symbol=ctx.symbol,
                        confidence=0.0,
                        reason="Groq 쿨타임 (HOLD 폴백)",
                    )
                    for ctx in contexts
                ]
            print(f"[Groq] 배치 분석 완료 ({len(contexts)}개 심볼)")
            return self._parse_multi_response(response_text, contexts)

        except Exception as e:
            print(f"[Groq] 배치 분석 실패: {e}")
            return [
                TradingDecision(
                    action=Action.HOLD,
                    symbol=ctx.symbol,
                    confidence=0.0,
                    reason=f"Groq API 오류: {str(e)[:100]}",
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

        parsed_list = None
        try:
            json_match = re.search(r'```json\s*(\[.*?\])\s*```', response_text, re.DOTALL)
            if json_match:
                parsed_list = json.loads(json_match.group(1))
        except Exception:
            pass

        if parsed_list is None:
            try:
                json_match = re.search(r'\[.*\]', response_text, re.DOTALL)
                if json_match:
                    parsed_list = json.loads(json_match.group())
            except Exception:
                pass

        if not parsed_list or not isinstance(parsed_list, list):
            print(f"[Groq] multi_response 파싱 실패 → 전체 HOLD")
            return [
                TradingDecision(
                    action=Action.HOLD,
                    symbol=ctx.symbol,
                    confidence=0.0,
                    reason="멀티 응답 파싱 실패",
                )
                for ctx in contexts
            ]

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
                print(f"[Groq] multi_response에서 {ctx.symbol} 누락 → HOLD")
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
            "in_cooldown": self._is_in_cooldown(),
        }
