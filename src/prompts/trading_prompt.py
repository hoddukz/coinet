# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/prompts/trading_prompt.py

"""
트레이딩 프롬프트
- AI에게 전달할 프롬프트 템플릿
- Dynamic Market Regime: 시장 변동성에 따른 AI 가이드라인 동적 적용
"""

from typing import List, TYPE_CHECKING

# Dynamic Market Regime: MarketRegimeManager import
from src.analysis.volatility_regime import get_regime_manager

if TYPE_CHECKING:
    from ..ai.base_provider import MarketContext


def _get_market_regime_instruction() -> tuple:
    """
    Dynamic Market Regime: AI에게 전달할 시장 상황 안내문 생성
    MarketRegimeManager에서 직접 현재 레짐을 조회

    Returns:
        tuple: (regime_name, instruction_text)
    """
    try:
        regime_manager = get_regime_manager()
        current_config = regime_manager.get_current_config()
        regime = current_config.get("regime", "STANDARD")
        volatility = current_config.get("volatility", 0) * 100

        # 로그 출력
        print(f"[PROMPT][REGIME] Injecting market context: Mode={regime}, Volatility={volatility:.2f}%")

    except Exception as e:
        print(f"[PROMPT][REGIME] Failed to get regime, using STANDARD: {e}")
        regime = "STANDARD"
        volatility = 0

    if regime == "SCALPING":
        instruction = f"""
================================================================================
[CRITICAL MARKET CONTEXT]
================================================================================
Current Market Mode: ⚡ SCALPING (Low Volatility = {volatility:.2f}%)

- The market is moving sideways with low volatility.
- DO NOT wait for big trends. They won't come.
- Be AGGRESSIVE on entries. Aim for small reversals (1.5% ~ 2.0%).
- Accept lower confidence setups (50%+ is enough).
- Ignore weak trend signals. Focus on RSI/Bollinger Band bounces.
================================================================================
"""
    elif regime == "DEFENSE":
        instruction = f"""
================================================================================
[CRITICAL MARKET CONTEXT]
================================================================================
Current Market Mode: 🛡️ DEFENSE (High Volatility = {volatility:.2f}%)

- The market is extremely volatile and dangerous.
- Capital preservation is the #1 priority.
- DO NOT trade unless confidence is extremely high (85%+).
- Avoid catching falling knives. Wait for stabilization.
================================================================================
"""
    else:  # STANDARD
        instruction = f"""
================================================================================
[CRITICAL MARKET CONTEXT]
================================================================================
Current Market Mode: 📊 STANDARD (Normal Volatility = {volatility:.2f}%)

- Follow standard trend-following rules.
- Balance risk and reward normally.
- RSI < 35 for oversold entries, confidence 70%+ recommended.
================================================================================
"""

    return regime, instruction


def get_trading_prompt(context: "MarketContext") -> str:
    """단일 종목 분석용 프롬프트 생성 (P1-606: strategy 분기)"""

    # P1-606: LONG 전략이면 LONG 전용 프롬프트
    if getattr(context, 'strategy', 'SHORT') == "LONG":
        return _get_long_trading_prompt(context)

    return _get_short_trading_prompt(context)


def _format_common_data(context: "MarketContext"):
    """공통 데이터 포맷팅 (SHORT/LONG 공용)"""
    # 가격 히스토리 포맷팅 (최근 12개 = 4시간봉 2일치)
    price_history = ""
    if context.price_history:
        recent = context.price_history[-12:] if len(context.price_history) > 12 else context.price_history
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

    return price_history, indicators_text, holdings_text, news_text


def _format_multi_position_context(context: "MarketContext") -> str:
    """P1-610: 멀티 포지션 컨텍스트 포맷팅"""
    if not hasattr(context, 'available_budget') or context.available_budget is None:
        return ""

    positions_text = "없음"
    if context.current_positions:
        positions_text = "\n"
        for pos in context.current_positions:
            positions_text += f"  - {pos.get('symbol', 'N/A')}: 진입가 {pos.get('entry_price', 0):,.0f}원, "
            positions_text += f"수량 {pos.get('quantity', 0):.8f}\n"

    return f"""
--------------------------------------------------------------------------------
💼 포트폴리오 상태 (멀티 포지션)
--------------------------------------------------------------------------------
  가용 예산: {context.available_budget:,.0f}원
  예비자금: {context.reserve_fund:,.0f}원 (최대 {context.max_reserve_use*100:.0f}% 사용 가능)
  현재 보유: {len(context.current_positions or [])}개 / 최대 {context.max_positions}개
  보유 포지션: {positions_text}
"""


def _get_short_trading_prompt(context: "MarketContext") -> str:
    """SHORT 전략 프롬프트 (P1-610: 멀티 포지션 지원 + Dynamic Market Regime)"""

    price_history, indicators_text, holdings_text, news_text = _format_common_data(context)
    multi_position_text = _format_multi_position_context(context)

    # Dynamic Market Regime: MarketRegimeManager에서 직접 레짐 조회
    regime_name, regime_instruction = _get_market_regime_instruction()

    prompt = f"""
당신은 암호화폐 트레이딩 전문가입니다. 아래 시장 데이터를 분석하고 매매 판단을 내려주세요.
{regime_instruction}

================================================================================
📊 분석 대상: {context.symbol}
================================================================================

💰 현재가: {context.current_price:,.0f}원
💵 보유 원화: {context.balance:,.0f}원 (사용 가능)
📦 보유 코인: {holdings_text}
{multi_position_text}

--------------------------------------------------------------------------------
📈 가격 히스토리 (4시간봉, 최근 12개)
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
    "allocation": 0.0 ~ 1.0,
    "use_reserve": true | false,
    "reserve_allocation": 0.0 ~ 0.15,
    "expected_gain_pct": 0.0 ~ 0.20,
    "reason": "판단 이유 (한 문장)",
    "stop_loss": 손절가 (선택),
    "take_profit": 익절가 (선택),
    "analysis": "상세 분석 내용"
}}
```

**필드 설명:**
- action: "BUY", "SELL", "HOLD" 중 하나
- allocation: 가용 예산의 몇 %를 투입할지 (0.0~1.0, 예: 0.5 = 50%)
- use_reserve: 예비자금 사용 여부 (확신도 80% 이상일 때만 true)
- reserve_allocation: 예비자금의 몇 %를 추가 투입할지 (최대 0.15 = 15%)
- expected_gain_pct: BUY 시 예상 상승폭 (0.0~0.20, 예: 0.035 = 3.5% 상승 예상) - 익절가 설정용

**주의사항:**
- 확신이 없으면 HOLD를 선택하세요
- allocation은 리스크에 비례하여 조절 (높은 확신 = 높은 allocation)
- 예비자금은 80% 이상 확신일 때만 사용 가능
- BUY 판단 시 expected_gain_pct를 반드시 제공 (현재가 대비 예상 상승폭)
"""
    return prompt


def _get_long_trading_prompt(context: "MarketContext") -> str:
    """P1-606: LONG 전략 프롬프트 (P1-610: 멀티 포지션 지원 + Dynamic Market Regime)"""

    price_history, indicators_text, holdings_text, news_text = _format_common_data(context)
    multi_position_text = _format_multi_position_context(context)

    # Dynamic Market Regime: MarketRegimeManager에서 직접 레짐 조회
    regime_name, regime_instruction = _get_market_regime_instruction()

    prompt = f"""
당신은 암호화폐 장기 투자 전문가입니다. LONG(매수 후 보유) 관점에서 아래 시장 데이터를 분석하고 매매 판단을 내려주세요.
{regime_instruction}

================================================================================
📊 분석 대상: {context.symbol} [LONG 전략]
================================================================================

💰 현재가: {context.current_price:,.0f}원
💵 보유 원화: {context.balance:,.0f}원 (사용 가능)
📦 보유 코인: {holdings_text}
{multi_position_text}

--------------------------------------------------------------------------------
📈 가격 히스토리 (4시간봉, 최근 12개)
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
🎯 LONG 전략 핵심 원칙
================================================================================

**투자 관점**: 수일~수주 보유를 목표로 하는 장기 매수 전략
**진입 타이밍**: 과매도 구간에서의 반등 포착

1. **매수(BUY) 조건** - 다음이 동시 충족될 때만 BUY
   - RSI가 과매도 구간 (RSI ≤ 35) 진입 또는 근접
   - 장기 이동평균(MA60) 대비 현재가가 크게 하락한 상태
   - 거래량이 평균 이상 (매집 징후)
   - 일봉/4시간봉 추세가 바닥 형성 또는 반등 초기

2. **매도(SELL) 조건** - 다음 중 하나라도 해당 시 SELL
   - 장기 상승 추세 꺾임 (MA20 하향 전환 + RSI 고점 하락)
   - 매크로 악재로 추가 하락 예상
   - 목표가 도달 (장기 저항선 근접)

3. **관망(HOLD) 조건**
   - 추세 불명확
   - 횡보 구간
   - 확신이 65% 미만

================================================================================
🚨 필수 안전 조건 (반드시 준수)
================================================================================

1. **과열 구간 매수 금지**
   - RSI > 65인 경우 BUY 금지 (LONG은 과매도 반등 노림)
   - 급등 직후 매수는 고점 물릴 위험

2. **매크로 트렌드 확인** (매우 중요!)
   - MA20/MA60 정배열 + 상승 기울기 → 유리한 환경
   - MA20/MA60 역배열 + 하락 기울기 → 보수적 접근
   - 장기 지지선 확인 필수

3. **보수적 진입**
   - 확신이 없으면 HOLD 선택 (무리한 진입 금지)
   - 손익비 2:1 이상인 경우에만 진입
   - LONG은 인내가 핵심 - 명확한 신호가 아니면 대기

4. **기술적 제약**
   - 최소 매수 금액: 10,000원
   - 최소 매도 금액: 5,000원
   - 시장가 거래만 가능

================================================================================
🧠 분석 요청 사항 (LONG 관점)
================================================================================

다음을 종합적으로 분석하세요:

1. **매크로 트렌드**: 일봉 기준 장기 추세 방향 (상승/하락/횡보)
2. **지지/저항 분석**: 주요 지지선/저항선 가격대
3. **이동평균 분석**: MA20/MA60 배열 및 기울기, 골든/데드크로스
4. **RSI 분석**: 과매도(<35) 여부, RSI 다이버전스
5. **거래량 분석**: 매집/분산 패턴, 거래량 추세
6. **뉴스/매크로 영향**: 장기적 영향 판단
7. **종합 판단**: 위 분석을 바탕으로 LONG 관점 최종 결정

================================================================================
📝 응답 형식 (반드시 JSON으로 응답)
================================================================================

```json
{{
    "action": "BUY" | "SELL" | "HOLD",
    "symbol": "{context.symbol}",
    "confidence": 0.0 ~ 1.0,
    "allocation": 0.0 ~ 1.0,
    "use_reserve": true | false,
    "reserve_allocation": 0.0 ~ 0.15,
    "expected_gain_pct": 0.0 ~ 0.20,
    "reason": "판단 이유 (한 문장)",
    "stop_loss": 손절가 (선택),
    "take_profit": 익절가 (선택),
    "analysis": "상세 분석 내용"
}}
```

**필드 설명:**
- action: "BUY", "SELL", "HOLD" 중 하나
- allocation: 가용 예산의 몇 %를 투입할지 (0.0~1.0, 예: 0.5 = 50%)
- use_reserve: 예비자금 사용 여부 (확신도 80% 이상일 때만 true)
- reserve_allocation: 예비자금의 몇 %를 추가 투입할지 (최대 0.15 = 15%)
- expected_gain_pct: BUY 시 예상 상승폭 (0.0~0.20, 예: 0.035 = 3.5% 상승 예상) - 익절가 설정용

**주의사항:**
- LONG 전략에서 BUY = 장기 보유 목적 매수
- LONG 전략에서 SELL = 보유 포지션 청산 권고
- 확신이 없으면 반드시 HOLD를 선택하세요
- 장기 투자이므로 보수적으로 판단하세요
- 높은 확신일수록 allocation을 높게, 낮은 확신이면 낮게 설정
- BUY 판단 시 expected_gain_pct를 반드시 제공 (현재가 대비 예상 상승폭)
"""
    return prompt


def get_multi_trading_prompt(contexts: List["MarketContext"]) -> str:
    """
    다중 종목 통합 분석용 프롬프트 생성

    LONG + SHORT 심볼을 한번에 분석.
    각 종목별 OHLCV, 지표, 포트폴리오 상태를 포함하여
    AI가 시장 전체를 보고 상대적 강/약세를 비교 판단.
    """
    # Dynamic Market Regime
    regime_name, regime_instruction = _get_market_regime_instruction()

    # 각 종목별 상세 데이터 블록 생성
    symbols_blocks = ""
    for ctx in contexts:
        strategy = getattr(ctx, 'strategy', 'SHORT')
        strategy_label = "LONG 전략" if strategy == "LONG" else "SHORT 전략"

        # 가격 히스토리 (멀티코인이므로 최근 6개로 압축)
        price_history = ""
        if ctx.price_history:
            recent = ctx.price_history[-6:] if len(ctx.price_history) > 6 else ctx.price_history
            for candle in recent:
                price_history += f"    {candle.get('timestamp', 'N/A')}: "
                price_history += f"O={candle.get('open', 0):,.0f} "
                price_history += f"H={candle.get('high', 0):,.0f} "
                price_history += f"L={candle.get('low', 0):,.0f} "
                price_history += f"C={candle.get('close', 0):,.0f} "
                price_history += f"V={candle.get('volume', 0):,.1f}\n"

        # 지표
        indicators_text = ""
        if ctx.indicators:
            for key, value in ctx.indicators.items():
                if isinstance(value, float):
                    indicators_text += f"    {key}: {value:.4f}\n"
                else:
                    indicators_text += f"    {key}: {value}\n"

        symbols_blocks += f"""
--------------------------------------------------------------------------------
📌 {ctx.symbol} [{strategy_label}]
--------------------------------------------------------------------------------
  현재가: {ctx.current_price:,.0f}원

  📈 가격 히스토리 (4시간봉, 최근 6개):
{price_history}
  📉 기술적 지표:
{indicators_text}
"""

    # 멀티 포지션 컨텍스트 (첫 번째 context에서 가져옴)
    multi_ctx = ""
    if contexts and hasattr(contexts[0], 'available_budget') and contexts[0].available_budget is not None:
        ctx0 = contexts[0]
        positions_text = "없음"
        if ctx0.current_positions:
            positions_text = "\n"
            for pos in ctx0.current_positions:
                positions_text += f"    - {pos.get('symbol', 'N/A')}: 진입가 {pos.get('entry_price', 0):,.0f}원\n"

        multi_ctx = f"""
--------------------------------------------------------------------------------
💼 포트폴리오 상태
--------------------------------------------------------------------------------
  가용 예산: {ctx0.available_budget:,.0f}원
  보유 원화: {ctx0.balance:,.0f}원
  예비자금: {ctx0.reserve_fund:,.0f}원 (최대 {ctx0.max_reserve_use*100:.0f}% 사용 가능)
  현재 보유 포지션: {positions_text}
"""

    prompt = f"""
당신은 암호화폐 포트폴리오 매니저입니다.
여러 종목을 한번에 분석하고, 각각에 대해 독립적으로 매매 판단을 내려주세요.
특히 SHORT 후보들 사이의 상대적 강약을 비교하여 가장 유리한 타점을 찾아주세요.
{regime_instruction}

================================================================================
📊 분석 대상 종목들
================================================================================
{symbols_blocks}
{multi_ctx}

================================================================================
🎯 전략별 판단 기준
================================================================================

**LONG 전략 (장기 매수 보유)**:
- 매수: RSI ≤ 35 과매도 + MA60 대비 하락 + 거래량 평균 이상
- 매도: 장기 추세 꺾임 or 목표가 도달
- 보수적 접근. 확신 65% 미만이면 HOLD

**SHORT 전략 (단기 매매)**:
- 매수: 추세 분석 + RSI + 이동평균 + 거래량 종합 판단
- RSI > 70이면 BUY 금지 (과열)
- SHORT 후보 중 가장 차트가 깨진(약한) 종목을 우선 추천
- 확신도 높은 상위 1~2개만 BUY 권고, 나머지는 HOLD

================================================================================
🚨 필수 안전 조건
================================================================================

1. **과열 구간 매수 금지**: RSI > 70이면 절대 BUY 금지
2. **뉴스 기반 방어**: 호재/악재 뉴스 있으면 BUY 금지
3. **확신 없으면 HOLD**: 무리한 진입 금지
4. **상대 비교**: 여러 종목을 보고 있으니, 가장 매력적인 타점만 BUY
5. **최소 주문**: 10,000원 이상

================================================================================
🧠 분석 요청
================================================================================

각 종목별로 독립적으로 분석하되, 시장 전체 흐름도 고려하세요:
1. 각 종목의 추세, RSI, 이평선, 거래량 분석
2. SHORT 후보끼리 상대적 강약 비교
3. BTC/ETH(LONG)의 흐름이 알트(SHORT)에 미치는 영향 판단
4. 가장 승률 높은 진입 타점 추천

================================================================================
📝 응답 형식 (반드시 JSON 배열로 응답)
================================================================================

```json
[
    {{
        "action": "BUY" | "SELL" | "HOLD",
        "symbol": "KRW-BTC",
        "confidence": 0.0 ~ 1.0,
        "allocation": 0.0 ~ 1.0,
        "use_reserve": true | false,
        "reserve_allocation": 0.0 ~ 0.15,
        "expected_gain_pct": 0.0 ~ 0.20,
        "reason": "판단 이유 (한 문장)",
        "analysis": "상세 분석"
    }},
    ...
]
```

**필드 설명:**
- action: "BUY", "SELL", "HOLD" 중 하나
- symbol: 해당 종목 (반드시 입력된 종목과 동일하게)
- confidence: 확신도 (0.0~1.0)
- allocation: 가용 예산 대비 투입 비율 (0.0~1.0)
- use_reserve: 예비자금 사용 여부 (확신도 80%+ 일 때만 true)
- reserve_allocation: 예비자금 투입 비율 (최대 0.15)
- expected_gain_pct: BUY 시 예상 상승폭 (0.0~0.20) - 익절가 설정용
- reason: 판단 이유
- analysis: 상세 분석

**주의:** 반드시 입력된 모든 종목에 대해 각각 JSON 객체를 반환하세요.
"""
    return prompt
