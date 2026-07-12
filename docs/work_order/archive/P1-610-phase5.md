<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/P1-610-phase5.md -->

# P1-610 Phase 5: 방식 3 - AI 미래 주문 계획

## 목표
AI가 단순 즉시 매매가 아닌, 미래 주문 계획을 수립하고 조건부 주문을 실행하는 시스템

## 주요 기능

### 1. 지정가 주문 지원
- 현재: 시장가 즉시 체결
- 변경: AI가 목표가 지정 → 지정가 주문 제출
- 미체결 관리: 일정 시간 후 취소 또는 시장가 전환

### 2. AI 미래 주문 계획
```json
{
  "immediate": {
    "action": "BUY",
    "allocation": 0.3,
    "price_type": "market"
  },
  "planned": [
    {
      "condition": "price_drop_5%",
      "action": "BUY",
      "allocation": 0.2,
      "price_type": "limit",
      "target_price": 95000000
    },
    {
      "condition": "price_rise_10%",
      "action": "SELL",
      "allocation": 0.5,
      "price_type": "limit",
      "target_price": 105000000
    }
  ]
}
```

### 3. 조건부 추가 매수 (물타기)
- 기존 포지션 보유 중 추가 하락 시 물타기
- AI가 물타기 조건/비율 결정
- 평단가 관리

## 구현 계획

### Phase 5-1: 지정가 주문 인프라
1. `src/trader.py` 확장
   - `execute_limit_buy(symbol, amount, price)` 추가
   - `execute_limit_sell(symbol, quantity, price)` 추가
   - `cancel_order(order_id)` 추가
   - `get_order_status(order_id)` 추가

2. 미체결 주문 관리
   - `data/pending_orders.json` 상태 파일
   - 주문 제출 시간, 만료 시간, 상태 추적

### Phase 5-2: AI 응답 스키마 확장
```json
{
  "action": "BUY",
  "price_type": "limit",       // "market" | "limit"
  "target_price": 95000000,    // limit일 때 목표가
  "expire_minutes": 60,        // 미체결 시 취소 시간
  "fallback": "market",        // 만료 시 처리: "market" | "cancel"
  "planned_orders": [...]      // 미래 계획 주문
}
```

### Phase 5-3: 조건부 주문 엔진
1. `src/orders/conditional_engine.py` 신규
   - 조건 평가 (price_drop, price_rise, time_based 등)
   - 조건 충족 시 주문 실행
   - 메인 루프에서 매 사이클 조건 체크

2. 물타기 로직
   - 기존 포지션 대비 하락률 계산
   - AI가 결정한 물타기 조건 충족 시 추가 매수
   - 평단가 업데이트

### Phase 5-4: 메인 루프 통합
1. 미체결 주문 체크 (사이클 시작)
2. 조건부 주문 평가
3. AI 분석 (즉시 + 계획 주문)
4. 주문 실행

## 환경변수 추가

```bash
# 지정가 주문 설정
LIMIT_ORDER_ENABLED=false          # 지정가 주문 활성화
LIMIT_ORDER_EXPIRE_MIN=60          # 기본 만료 시간 (분)
LIMIT_ORDER_FALLBACK=cancel        # 만료 시 처리 (market/cancel)

# 물타기 설정
DCA_ENABLED=false                  # 물타기 활성화
DCA_MAX_COUNT=3                    # 최대 물타기 횟수
DCA_MIN_DROP_PCT=0.05              # 물타기 최소 하락률 (5%)
```

## 리스크

1. **복잡도 증가**: 주문 상태 관리, 조건 평가 로직
2. **미체결 리스크**: 지정가 주문 미체결 시 기회 손실
3. **물타기 리스크**: 하락장에서 손실 확대 가능

## 완화 방안

1. `LIMIT_ORDER_ENABLED=false` 기본값으로 점진적 활성화
2. 미체결 시 자동 시장가 전환 옵션
3. 물타기 최대 횟수 제한

## 작업 순서

| 순서 | 작업 | 파일 |
|------|------|------|
| 1 | 지정가 주문 함수 추가 | trader.py |
| 2 | 미체결 주문 상태 관리 | pending_orders.py |
| 3 | AI 응답 스키마 확장 | base_provider.py |
| 4 | AI 프롬프트 수정 | trading_prompt.py |
| 5 | 조건부 주문 엔진 | conditional_engine.py |
| 6 | 메인 루프 통합 | main.py |
| 7 | 테스트 | test_method3.py |
