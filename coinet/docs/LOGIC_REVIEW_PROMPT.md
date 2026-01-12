<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/LOGIC_REVIEW_PROMPT.md -->

# 로직 검증용 프롬프트

다른 LLM에게 복사해서 붙여넣기용 - 전체 로직 검증 요청

---

## 아래 전체를 복사해서 사용하세요

```
나는 암호화폐 자동매매 봇을 개발했고, 실전 투입 전에 로직 검증을 받고 싶어.
솔직하고 비판적인 시각으로 검토해줘. 문제점이 있으면 명확히 지적해줘.

================================================================================
프로젝트 개요
================================================================================

- 목적: 소액(50만원)으로 BTC/ETH 자동매매
- 철학: 수익보다 자산 생존 최우선, 방어적 트레이딩
- 거래소: 업비트 (한국)
- 매매 주기: 30분마다 체크, 4시간봉 기준 분석
- 현재 상태: Dry Run 테스트 완료, 실거래 API 연동 완료

================================================================================
백테스트 결과 (2024년 데이터)
================================================================================

| 코인 | 수익률 | 승률 | MDD | 거래 횟수 |
|------|--------|------|-----|----------|
| BTC | +13.28% | 56.2% | 6.36% | 16회 |
| ETH | +21.32% | 52.2% | 7.7% | 23회 |

================================================================================
시스템 흐름
================================================================================

1. 30분마다 main.py 실행
2. 시장 데이터 수집 (pyupbit)
3. 기술적 지표 계산 (RSI, MA, 볼린저밴드)
4. AI(Gemini)에게 BUY/SELL/HOLD 판단 요청
5. BUY 신호 시 뉴스 필터 체크 (악재 있으면 차단)
6. 매매 실행 + 손절/익절 모니터링

================================================================================
핵심 설정값
================================================================================

# 진입 조건
RSI_BUY_THRESHOLD = 35      # RSI < 35일 때 매수 검토
RSI_SELL_THRESHOLD = 70     # RSI > 70일 때 매도 검토
TREND_FILTER = True         # DOWNTREND면 매수 금지

# 리스크 관리
STOP_LOSS = 2%              # 손절
TAKE_PROFIT = 5%            # 익절
TRAILING_START = 2%         # +2% 수익 시 트레일링 시작
TRAILING_STOP = 2%          # 고점 대비 -2% 하락 시 청산
DAILY_LOSS_LIMIT = 3%       # 일일 손실 한도
MAX_LOSS_PER_TRADE = 1%     # 1회 최대 손실

# 비용
FEE_RATE = 0.05%            # 업비트 수수료
SLIPPAGE = 0.1%             # 슬리피지

================================================================================
[코드 1] 전략 모듈 - strategy.py (핵심 로직)
================================================================================

class Strategy:
    def __init__(self, ma_period=20, ma_slope_threshold=0.001, block_downtrend=True,
                 crash_filter_lookback=6, crash_filter_threshold=-0.05):
        self.ma_period = ma_period
        self.ma_slope_threshold = ma_slope_threshold
        self.block_downtrend = block_downtrend
        self.crash_filter_lookback = crash_filter_lookback  # 6봉 = 24시간
        self.crash_filter_threshold = crash_filter_threshold  # -5%

    def calculate_indicators(self, df):
        """기술적 지표 계산"""
        df = df.copy()

        # 이동평균선
        df['MA5'] = df['close'].rolling(window=5).mean()
        df['MA20'] = df['close'].rolling(window=20).mean()
        df['MA60'] = df['close'].rolling(window=60).mean()
        df['MA'] = df['MA20']
        df['MA_slope'] = df['MA'].pct_change()

        # 추세 판단
        df['trend'] = 'NEUTRAL'
        df.loc[(df['close'] > df['MA5']) & (df['MA5'] > df['MA20']), 'trend'] = 'UPTREND'
        df.loc[(df['close'] < df['MA5']) & (df['MA5'] < df['MA20']), 'trend'] = 'DOWNTREND'

        # 볼린저 밴드
        df['BB_std'] = df['close'].rolling(window=self.ma_period).std()
        df['BB_upper'] = df['MA'] + (df['BB_std'] * 2)
        df['BB_lower'] = df['MA'] - (df['BB_std'] * 2)

        # RSI
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        df['RSI'] = 100 - (100 / (1 + rs))

        # 거래량 비율
        df['volume_ma'] = df['volume'].rolling(window=20).mean()
        df['volume_ratio'] = df['volume'] / df['volume_ma']

        return df

    def _is_crash_zone(self, df):
        """급락 구간 감지 - 최근 N봉 내 고점 대비 X% 이상 급락 시 진입 금지"""
        if len(df) < self.crash_filter_lookback:
            return False
        recent = df.tail(self.crash_filter_lookback)
        recent_high = recent['high'].max()
        current_price = df.iloc[-1]['close']
        drop_rate = (current_price - recent_high) / recent_high
        return drop_rate < self.crash_filter_threshold

    def check_signal(self, df):
        """매매 신호 생성"""
        if len(df) < self.ma_period + 1:
            return "HOLD", None

        latest = df.iloc[-1]
        trend = latest.get('trend', 'NEUTRAL')
        rsi = latest.get('RSI', 50)
        volume_ratio = latest.get('volume_ratio', 1.0)

        indicator_values = {
            'price': latest['close'],
            'rsi': rsi,
            'trend': trend,
            'volume_ratio': volume_ratio,
        }

        # [핵심] 하락장 진입 차단
        if self.block_downtrend and trend == 'DOWNTREND':
            return "SELL", indicator_values

        # 급락 필터
        if self._is_crash_zone(df):
            indicator_values['crash_zone'] = True
            return "HOLD", indicator_values

        # 매수 신호: UPTREND/NEUTRAL + RSI < 35 + 거래량 OK
        if trend in ['UPTREND', 'NEUTRAL'] and rsi < 35 and volume_ratio > 0.8:
            return "BUY", indicator_values

        # 매도 신호: RSI 과매수
        if rsi > 70:
            return "SELL", indicator_values

        return "HOLD", indicator_values

================================================================================
[코드 2] 리스크 관리 - risk_manager.py
================================================================================

class RiskManager:
    def __init__(
        self,
        initial_balance=500000,
        max_loss_per_trade=0.01,    # 1회 최대 손실 1%
        stop_loss_pct=0.02,         # 손절 2%
        take_profit_pct=0.05,       # 익절 5%
        daily_loss_limit=0.03,      # 일일 한도 3%
        fee_rate=0.0005,            # 수수료 0.05%
        slippage=0.001              # 슬리피지 0.1%
    ):
        self.initial_balance = initial_balance
        self.max_loss_per_trade = max_loss_per_trade
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.daily_loss_limit = daily_loss_limit
        self.fee_rate = fee_rate
        self.slippage = slippage

        # 트레일링 스탑
        self.trailing_start_pct = 0.02  # +2%부터 시작
        self.trailing_stop_pct = 0.02   # 고점 대비 -2%
        self.highest_profit_pct = 0

    def calculate_position_size(self, current_balance, entry_price):
        """포지션 사이즈 계산 (1회 손실 1% 제한)"""
        max_loss_amount = current_balance * self.max_loss_per_trade
        max_position_value = max_loss_amount / self.stop_loss_pct
        max_position_value = min(max_position_value, current_balance * 0.5)  # 50% 상한
        if max_position_value < 5000:
            return 0
        return max_position_value

    def check_trailing_stop(self, current_pnl):
        """트레일링 스탑 체크"""
        if current_pnl >= self.trailing_start_pct:
            if current_pnl > self.highest_profit_pct:
                self.highest_profit_pct = current_pnl
            drop_from_high = self.highest_profit_pct - current_pnl
            if drop_from_high >= self.trailing_stop_pct:
                return True, self.highest_profit_pct
        return False, self.highest_profit_pct

    def check_daily_loss(self, current_total_value):
        """일일 손실 한도 체크"""
        daily_loss = (self.daily_start_balance - current_total_value) / self.daily_start_balance
        if daily_loss >= self.daily_loss_limit:
            self.is_stopped = True
            return True, daily_loss
        return False, daily_loss

================================================================================
[코드 3] AI 프롬프트 - trading_prompt.py (핵심 부분만)
================================================================================

prompt = """
당신은 암호화폐 트레이딩 전문가입니다. 아래 시장 데이터를 분석하고 매매 판단을 내려주세요.

📊 분석 대상: {symbol}
💰 현재가: {current_price}원
💵 보유 원화: {balance}원

📉 기술적 지표:
- RSI: {rsi}
- MA20: {ma20}
- 추세: {trend}
- 거래량 비율: {volume_ratio}

🚨 필수 안전 조건 (반드시 준수):
1. RSI > 70인 경우 절대 BUY 금지 (과열 구간)
2. 호재 뉴스가 있으면 BUY 금지 (이미 반영됨)
3. 악재 뉴스가 있으면 BUY 금지 (하락 위험)
4. 확신이 없으면 HOLD 선택

📝 응답 형식 (JSON):
{
    "action": "BUY" | "SELL" | "HOLD",
    "confidence": 0.0 ~ 1.0,
    "reason": "판단 이유",
    "amount": 매수금액 (BUY일 때만)
}
"""

================================================================================
검증 요청 사항
================================================================================

1. **전략 로직 검토**
   - RSI < 35 + UPTREND/NEUTRAL 조건이 적절한가?
   - 하락장 진입 차단 로직이 올바른가?
   - 급락 필터 (-5%, 24시간) 설정이 적절한가?
   - 놓친 엣지 케이스가 있는가?

2. **리스크 관리 검토**
   - 손절 2%, 익절 5% 비율이 적절한가?
   - 트레일링 스탑 (+2% 시작, -2% 청산) 로직이 올바른가?
   - 1회 손실 1% 제한 계산이 맞는가?
   - 일일 손실 한도 3%가 적절한가?

3. **AI 프롬프트 검토**
   - 프롬프트가 명확한가?
   - 빠진 조건이나 모순되는 조건이 있는가?
   - AI가 오판할 수 있는 상황은?

4. **전체 시스템 검토**
   - 병목이나 실패 지점이 있는가?
   - 보안 이슈는 없는가?
   - 실전에서 발생할 수 있는 문제는?

5. **개선 제안**
   - 추가하면 좋을 기능이나 조건은?
   - 제거하거나 단순화할 부분은?
   - 백테스트 결과(+13%, 승률 56%)가 실전에서도 유지될 가능성은?

================================================================================
추가 정보
================================================================================

- 소액(1만원)으로 실거래 테스트 완료 (매수/매도 정상 작동)
- 텔레그램 알림 연동 완료
- 뉴스 필터: RSS로 악재 키워드 감지 → 매수 차단

솔직하고 비판적인 피드백 부탁해. 문제점이 있으면 가감 없이 지적해줘.
```

---

## 사용법

1. 위 전체를 복사
2. ChatGPT, Claude, Gemini 등에 붙여넣기
3. 검증 의견 받기
4. 여러 LLM에게 물어보고 공통 의견 취합
