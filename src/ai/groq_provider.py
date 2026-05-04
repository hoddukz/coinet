# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/ai/groq_provider.py

"""
Groq AI Provider
- Groq API를 사용한 매매 판단 (Llama 3.3 70B 등)
- 무료 티어: 카드 미등록 시 과금 불가, 한도 초과 시 429 에러
- 429/503 에러 시 텔레그램 알림 발송
- P2-REFACTOR Phase1: 멀티키 라운드 로빈 (GeminiProvider 동일 패턴)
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
        from src.utils.telegram_bot import TelegramNotifier
        notifier = TelegramNotifier()
        notifier.send_message(f"⚠️ [Groq] {message}")
    except Exception as e:
        print(f"[Groq][ALERT] 텔레그램 알림 실패: {e}")


class GroqProvider(AIProvider):
    """
    Groq API Provider (Llama 3.3 70B 등 오픈소스 모델)
    P2-REFACTOR Phase1: 멀티키 라운드 로빈 + 키별 독립 쿨타임

    환경변수:
        GROQ_API_KEY: 기본 API 키 (호환성 유지)
        GROQ_API_KEY_1, GROQ_API_KEY_2, ...: 추가 API 키들
        GROQ_MODEL: 사용할 모델 (기본: llama-3.3-70b-versatile)
        GROQ_COOLDOWN_SEC: 429 에러 시 쿨타임 (기본: 60초)
    """

    # 클래스 변수 (인스턴스 간 공유)
    _current_key_index = 0   # analyze() 전용 인덱스 (단일 종목 호출)
    _batch_key_index = 0     # analyze_multiple() 전용 인덱스 (배치 호출)
    _key_cooldown: Dict[int, Dict] = {}  # {index: {"cooldown_until": datetime, "last_error": str}}
    _alert_sent: Dict[str, datetime] = {}  # 알림 중복 방지

    COOLDOWN_SECONDS = _parse_cooldown_seconds()
    ALERT_DEDUP_SEC = 1800  # 같은 종류 알림 30분 간격

    def __init__(self):
        super().__init__()
        self.name = "Groq"
        self.model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

        # 멀티키 수집
        self.api_keys = self._collect_api_keys()

        if not self.api_keys:
            raise ValueError("GROQ_API_KEY 환경변수가 설정되지 않았습니다.")

        # Groq SDK 임포트
        try:
            from groq import Groq
            self._Groq = Groq
        except ImportError:
            raise ImportError("groq 패키지를 설치해주세요: pip install groq")

        print(f"[Groq] {len(self.api_keys)}개의 API 키 로드됨 (라운드 로빈, model={self.model})")

    def _collect_api_keys(self) -> List[str]:
        """환경변수에서 모든 API 키 수집"""
        keys = []

        # GROQ_API_KEY_1, _2, _3, ... 형태로 수집
        for i in range(1, 10):  # 최대 9개까지
            key = os.getenv(f"GROQ_API_KEY_{i}", "").strip()
            if key:
                keys.append(key)

        # GROQ_API_KEY도 추가 (있으면, 중복 제거)
        default_key = os.getenv("GROQ_API_KEY", "").strip()
        if default_key and default_key not in keys:
            keys.insert(0, default_key)

        return keys

    def _get_client(self, api_key: str):
        """API 키로 Groq 클라이언트 생성"""
        return self._Groq(api_key=api_key)

    # --- 쿨타임 관련 메서드 (GeminiProvider 동일 패턴) ---

    def _is_cooldown_error(self, error_msg: str) -> bool:
        """쿨타임 진입 조건 에러인지 확인"""
        error_lower = error_msg.lower()
        cooldown_patterns = [
            "429", "rate_limit", "rate limit", "quota",
            "503", "unavailable", "overloaded",
        ]
        return any(pattern in error_lower for pattern in cooldown_patterns)

    def _set_cooldown(self, key_index: int, error_msg: str):
        """키를 쿨타임 상태로 설정 + 텔레그램 알림"""
        cooldown_until = datetime.now() + timedelta(seconds=self.COOLDOWN_SECONDS)
        GroqProvider._key_cooldown[key_index] = {
            "cooldown_until": cooldown_until,
            "last_error": error_msg,
        }
        minutes = self.COOLDOWN_SECONDS / 60
        err_summary = error_msg[:120] if len(error_msg) > 120 else error_msg
        print(f"[Groq][COOLDOWN] API key #{key_index + 1} disabled for {minutes:.1f}m (err=\"{err_summary}\")")

        # 텔레그램 알림 (중복 방지)
        self._send_deduped_alert(
            "rate_limit",
            f"API key #{key_index + 1} Rate Limit → {minutes:.0f}분 쿨타임\n{err_summary}"
        )

    def _is_in_cooldown(self, key_index: int) -> bool:
        """키가 쿨타임 상태인지 확인"""
        if key_index not in GroqProvider._key_cooldown:
            return False
        cooldown_info = GroqProvider._key_cooldown[key_index]
        return datetime.now() < cooldown_info["cooldown_until"]

    def _get_remaining_cooldown_seconds(self, key_index: int) -> int:
        """남은 쿨타임 시간(초) 반환"""
        if key_index not in GroqProvider._key_cooldown:
            return 0
        cooldown_info = GroqProvider._key_cooldown[key_index]
        remaining = (cooldown_info["cooldown_until"] - datetime.now()).total_seconds()
        return max(0, int(remaining))

    def _clear_cooldown(self, key_index: int):
        """키의 쿨타임 해제"""
        if key_index in GroqProvider._key_cooldown:
            del GroqProvider._key_cooldown[key_index]
            print(f"[Groq][RECOVER] API key #{key_index + 1} 쿨타임 해제")

    def _get_next_key(self) -> Optional[str]:
        """쿨타임을 고려한 다음 API 키 반환 — analyze() 전용 (_current_key_index 사용)"""
        checked = 0

        while checked < len(self.api_keys):
            key_index = GroqProvider._current_key_index
            GroqProvider._current_key_index = (GroqProvider._current_key_index + 1) % len(self.api_keys)

            # 쿨타임 만료 체크 → 자동 해제
            if key_index in GroqProvider._key_cooldown:
                if not self._is_in_cooldown(key_index):
                    self._clear_cooldown(key_index)
                else:
                    remaining_sec = self._get_remaining_cooldown_seconds(key_index)
                    print(f"[Groq][SKIP] API key #{key_index + 1} in cooldown (remaining={remaining_sec}s)")
                    checked += 1
                    continue

            return self.api_keys[key_index]

        # 모든 키가 쿨타임
        return None

    def _get_next_batch_key(self) -> Optional[str]:
        """쿨타임을 고려한 다음 API 키 반환 — analyze_multiple() 전용 (_batch_key_index 사용)"""
        checked = 0

        while checked < len(self.api_keys):
            key_index = GroqProvider._batch_key_index
            GroqProvider._batch_key_index = (GroqProvider._batch_key_index + 1) % len(self.api_keys)

            # 쿨타임 만료 체크 → 자동 해제
            if key_index in GroqProvider._key_cooldown:
                if not self._is_in_cooldown(key_index):
                    self._clear_cooldown(key_index)
                else:
                    remaining_sec = self._get_remaining_cooldown_seconds(key_index)
                    print(f"[Groq][SKIP][BATCH] API key #{key_index + 1} in cooldown (remaining={remaining_sec}s)")
                    checked += 1
                    continue

            return self.api_keys[key_index]

        # 모든 키가 쿨타임
        return None

    def _send_deduped_alert(self, alert_type: str, message: str):
        """중복 방지 텔레그램 알림"""
        now = datetime.now()
        last_sent = GroqProvider._alert_sent.get(alert_type)
        if last_sent and (now - last_sent).total_seconds() < self.ALERT_DEDUP_SEC:
            return
        GroqProvider._alert_sent[alert_type] = now
        _send_groq_alert(message)

    # --- 분석 메서드 (멀티키 라운드 로빈) ---

    def analyze(self, context: MarketContext) -> TradingDecision:
        """단일 종목 분석 (멀티키 라운드 로빈 + 쿨타임 폴백)"""
        prompt = self._build_prompt(context)

        last_error = None
        for attempt in range(len(self.api_keys)):
            api_key = self._get_next_key()

            # 모든 키가 쿨타임이면 HOLD 폴백
            if api_key is None:
                print(f"[Groq] 모든 API 키가 쿨타임 상태입니다")
                return TradingDecision(
                    action=Action.HOLD,
                    symbol=context.symbol,
                    confidence=0.0,
                    reason="모든 Groq API 키 쿨타임 (HOLD 폴백)",
                )

            key_index = self.api_keys.index(api_key)
            key_num = key_index + 1

            try:
                client = self._get_client(api_key)
                response = client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    max_tokens=4096,
                )
                response_text = response.choices[0].message.content
                print(f"[Groq] API 키 #{key_num} 사용 성공 ({context.symbol})")
                return self._parse_response(response_text, context.symbol)

            except Exception as e:
                error_msg = str(e)
                last_error = e

                if self._is_cooldown_error(error_msg):
                    self._set_cooldown(key_index, error_msg)
                    continue
                else:
                    print(f"[Groq] API 키 #{key_num} 오류: {e}")
                    self._send_deduped_alert(
                        "api_error",
                        f"API 오류 발생\n{error_msg[:200]}"
                    )
                    break

        # 모든 키 실패
        print(f"[Groq] 모든 API 키 실패: {last_error}")
        return TradingDecision(
            action=Action.HOLD,
            symbol=context.symbol,
            confidence=0.0,
            reason=f"Groq API 오류: {str(last_error)[:100]}",
        )

    def analyze_multiple(self, contexts: List[MarketContext]) -> List[TradingDecision]:
        """여러 종목 한 번에 분석 (멀티키 라운드 로빈 + 쿨타임 폴백)"""
        prompt = self._build_multi_prompt(contexts)

        last_error = None
        for attempt in range(len(self.api_keys)):
            api_key = self._get_next_batch_key()

            # 모든 키가 쿨타임이면 HOLD 폴백
            if api_key is None:
                print(f"[Groq] 모든 API 키가 쿨타임 상태입니다")
                return [
                    TradingDecision(
                        action=Action.HOLD,
                        symbol=ctx.symbol,
                        confidence=0.0,
                        reason="모든 Groq API 키 쿨타임 (HOLD 폴백)",
                    )
                    for ctx in contexts
                ]

            key_index = self.api_keys.index(api_key)
            key_num = key_index + 1

            try:
                client = self._get_client(api_key)
                response = client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    max_tokens=4096,
                )
                response_text = response.choices[0].message.content
                print(f"[Groq] API 키 #{key_num} 배치 분석 완료 ({len(contexts)}개 심볼)")
                return self._parse_multi_response(response_text, contexts)

            except Exception as e:
                error_msg = str(e)
                last_error = e

                if self._is_cooldown_error(error_msg):
                    self._set_cooldown(key_index, error_msg)
                    continue
                else:
                    print(f"[Groq] API 키 #{key_num} 오류: {e}")
                    self._send_deduped_alert(
                        "api_error",
                        f"API 오류 발생\n{error_msg[:200]}"
                    )
                    break

        # 모든 키 실패
        print(f"[Groq] 모든 API 키 실패: {last_error}")
        return [
            TradingDecision(
                action=Action.HOLD,
                symbol=ctx.symbol,
                confidence=0.0,
                reason=f"Groq API 오류: {str(last_error)[:100]}",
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
            "api_keys_count": len(self.api_keys),
            "single_key_index": GroqProvider._current_key_index,
            "batch_key_index": GroqProvider._batch_key_index,
        }
