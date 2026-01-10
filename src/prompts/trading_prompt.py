# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/prompts/trading_prompt.py

"""
트레이딩 프롬프트
- AI에게 전달할 프롬프트 템플릿
"""

from typing import List, TYPE_CHECKING

if TYPE_CHECKING:
    from ..ai.base_provider import MarketContext


def get_trading_prompt(context: "MarketContext") -> str:
    """단일 종목 분석용 프롬프트 생성"""

    # 가격 히스토리 포맷팅 (최근 24개 = 4일치)
    price_history = ""
    if context.price_history:
        recent = context.price_history[-24:] if len(context.price_history) > 24 else context.price_history
        for candle in recent:
            price_history += f"  - {candle.get('timestamp', 'N/A')}: "
            price_history += f"시가 {candle.get('open', 0):,.0f}, "
            price_history += f"고가 {candle.get('high', 0):,.0f}, "
            price_history += f"저가 {candle.get('low', 0):,.0f}, "
            price_history += f"종가 {candle.get('close', 0):,.0f}, "
            price_history += f"거래량 {candle.get('volume', 0):,.2f}\n"

    # 지표 포맷팅
    indicators_text = ""
    if context.indicators:
        for key, value in context.indicators.items():
            if isinstance(value, float):
                indicators_text += f"  - {key}: {value:.4f}\n"
            else:
                indicators_text += f"  - {key}: {value}\n"

    # 보유 현황 포맷팅
    holdings_text = "없음"
    if context.holdings:
        holdings_text = "\n"
        for symbol, qty in context.holdings.items():
            holdings_text += f"  - {symbol}: {qty:.8f}\n"

    # 뉴스 포맷팅
    news_text = "없음"
    if context.news:
        news_text = "\n"
        for headline in context.news[:10]:  # 최근 10개
            news_text += f"  - {headline}\n"

    prompt = f"""
당신은 암호화폐 트레이딩 전문가입니다. 아래 시장 데이터를 분석하고 매매 판단을 내려주세요.

================================================================================
📊 분석 대상: {context.symbol}
================================================================================

💰 현재가: {context.current_price:,.0f}원
💵 보유 원화: {context.balance:,.0f}원 (사용 가능)
📦 보유 코인: {holdings_text}

--------------------------------------------------------------------------------
📈 가격 히스토리 (4시간봉, 최근 24개)
--------------------------------------------------------------------------------
{price_history}

--------------------------------------------------------------------------------
📉 기술적 지표
--------------------------------------------------------------------------------
{indicators_text}

--------------------------------------------------------------------------------
📰 최근 뉴스
--------------------------------------------------------------------------------
{news_text}

================================================================================
🚨 필수 안전 조건 (반드시 준수)
================================================================================

1. **과열 구간 매수 금지**
   - RSI > 70인 경우 절대 BUY 금지 (과열 구간)
   - 급등 직후 매수는 고점 물릴 위험

2. **뉴스 기반 방어 필터** (매우 중요!)
   - 호재 뉴스가 있으면 → BUY 금지 (이미 가격에 반영됨, 늦은 진입)
   - 악재 뉴스가 있으면 → BUY 금지 (하락 위험)
   - 뉴스가 없거나 중립이면 → 기술적 분석대로 진행

3. **리스크 관리**
   - 확신이 없으면 HOLD 선택 (무리한 진입 금지)
   - 손익비를 고려한 진입만 허용

4. **기술적 제약**
   - 최소 매수 금액: 10,000원
   - 최소 매도 금액: 5,000원
   - 시장가 거래만 가능

================================================================================
🧠 분석 요청 사항
================================================================================

다음을 종합적으로 분석하세요:

1. **추세 분석**: 상승/하락/횡보 추세 판단
2. **이동평균 관계**: 골든크로스/데드크로스 패턴
3. **RSI 분석**: 과매수(>70)/과매도(<30) 여부
4. **거래량 분석**: 거래량 변화와 가격 관계
5. **뉴스 영향**: 호재/악재/중립 판단 및 가격 영향
6. **종합 판단**: 위 분석을 바탕으로 최종 결정

================================================================================
📝 응답 형식 (반드시 JSON으로 응답)
================================================================================

```json
{{
    "action": "BUY" | "SELL" | "HOLD",
    "symbol": "{context.symbol}",
    "confidence": 0.0 ~ 1.0,
    "reason": "판단 이유 (한 문장)",
    "amount": 매수 금액 (BUY일 때만, 원화),
    "quantity": "all" 또는 매도 수량 (SELL일 때만),
    "stop_loss": 손절가 (선택),
    "take_profit": 익절가 (선택),
    "analysis": "상세 분석 내용"
}}
```

**주의사항:**
- action은 반드시 "BUY", "SELL", "HOLD" 중 하나
- 확신이 없으면 HOLD를 선택하세요
- amount는 보유 원화의 50% 이내로 설정 (리스크 관리)
"""
    return prompt


def get_multi_trading_prompt(contexts: List["MarketContext"]) -> str:
    """다중 종목 분석용 프롬프트 생성"""

    symbols_info = ""
    for ctx in contexts:
        # 간략한 정보만 포함
        indicators = ctx.indicators or {}
        symbols_info += f"""
### {ctx.symbol}
- 현재가: {ctx.current_price:,.0f}원
- RSI: {indicators.get('RSI', 'N/A')}
- MA20: {indicators.get('MA', 'N/A')}
- MA 기울기: {indicators.get('ma_slope', 'N/A')}
"""

    prompt = f"""
당신은 암호화폐 포트폴리오 매니저입니다. 아래 여러 종목을 분석하고 각각에 대한 매매 판단을 내려주세요.

================================================================================
📊 분석 대상 종목들
================================================================================
{symbols_info}

================================================================================
🚨 필수 안전 조건
================================================================================

1. RSI > 70인 종목은 BUY 금지
2. 하루에 너무 많은 종목 매수 금지 (최대 2-3개)
3. 확신 없으면 HOLD

================================================================================
📝 응답 형식 (JSON 배열로 응답)
================================================================================

```json
[
    {{
        "action": "BUY" | "SELL" | "HOLD",
        "symbol": "KRW-BTC",
        "confidence": 0.0 ~ 1.0,
        "reason": "판단 이유"
    }},
    ...
]
```
"""
    return prompt
