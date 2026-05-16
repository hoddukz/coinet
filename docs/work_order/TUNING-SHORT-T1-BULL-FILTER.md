<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/TUNING-SHORT-T1-BULL-FILTER.md -->

# TUNING-SHORT-T1: Bull Market Short Filter

## 목적
강세장(4H RSI 과열)에서 SHORT 진입을 차단해 손익비 개선.
19건 실거래 분석 결과 순손익 -6,646원 — 상승장 역추세 진입이 주 원인.

## 배경
- Phase 3 DRY_RUN: SHORT 19건, 11승 8패, 평균 수익 +0.39% vs 평균 손실 -1.00%
- BTC/ETH 4H RSI가 지속적으로 높은 상태에서 SHORT 진입 → 달리는 기차 역방향
- 4H RSI > 65 구간에서 SHORT 차단 시 손실 건수 감소 예상

## 브랜치
```
git checkout -b tuning/short-t1-bull-filter main
```

## 환경변수 추가
```
SHORT_BLOCK_4H_RSI=65   # 4H RSI 이 값 초과 시 SHORT 진입 차단 (0=비활성)
```

## 구현 범위

### 1. `src/strategies/short_track.py`
- 진입 결정 직전, 4H RSI 조회 로직 추가
- `SHORT_BLOCK_4H_RSI` 환경변수 읽기
- 4H RSI > threshold 이면 진입 차단 + 로그 출력
  ```
  [LONG_ENTRY_BLOCK] symbol=KRW-SOL reason=bull_market_filter (4H_RSI=71.2 > 65.0)
  ```

### 2. `src/technical_indicators.py` (또는 기존 RSI 계산 위치)
- 4H 캔들 기준 RSI 계산 함수 확인 / 재사용

### 3. `coinet.env.master`
- `SHORT_BLOCK_4H_RSI=65` 추가

## 검증 기준
- `grep "bull_market_filter" logs` → 차단 로그 정상 출력
- 차단 없을 시: 4H RSI 실제값 로그로 확인
- 에러 0건 (3~5일 DRY_RUN)

## 완료 조건
- [ ] `SHORT_BLOCK_4H_RSI` 환경변수 동작 확인
- [ ] 4H RSI 과열 시 진입 차단 로그 출력
- [ ] 3~5일 DRY_RUN 에러 0건
- [ ] main merge 안 함 (t2 브랜치가 이 위에서 분기)
