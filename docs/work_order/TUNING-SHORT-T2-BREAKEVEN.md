<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/TUNING-SHORT-T2-BREAKEVEN.md -->

# TUNING-SHORT-T2: Break-even SL 이동

## 목적
수익 +0.5% 도달 시 손절가를 진입가로 이동 → 수익이 손실로 전환되는 케이스 제거.

## 배경
- Phase 3 결과: +0.08~+0.24% 소액 익절 7건 → 트레일링 ON(1.2%) 이전에 AI HOLD로 나온 케이스
- 손익비 개선 핵심: 최소한 수익 구간에서 진입한 거래는 손실로 안 끝나야 함
- 업비트 수수료 0.05% × 2 = 0.1% → 실질 break-even은 진입가 × 1.001

## 브랜치
```
git checkout -b tuning/short-t2-breakeven tuning/short-t1-bull-filter
```
(t1 위에서 분기)

## 환경변수 추가
```
SHORT_BREAKEVEN_TRIGGER_PCT=0.005   # 수익률 이 값 초과 시 SL을 진입가+수수료로 이동 (0=비활성)
```

## 구현 범위

### 1. `src/strategies/short_track.py` 또는 `src/price_watcher.py`
- PriceWatcher 10초 루프 내에서 현재 수익률 체크
- `current_pnl_pct >= SHORT_BREAKEVEN_TRIGGER_PCT` 이면 SL을 `entry_price * 1.001`로 상향
- 이미 SL이 진입가 이상이면 스킵 (중복 실행 방지)
- 로그 출력:
  ```
  [PriceWatcher] BREAKEVEN symbol=KRW-SOL pnl=+0.52% → SL 이동: 126,000 → 126,126
  ```

### 2. `coinet.env.master`
- `SHORT_BREAKEVEN_TRIGGER_PCT=0.005` 추가

## 검증 기준
- `grep "BREAKEVEN" logs` → SL 이동 로그 확인
- SL 이동 후 가격 하락 시 진입가 근처에서 청산되는지 확인
- 에러 0건 (3~5일 DRY_RUN)

## 완료 조건
- [ ] `SHORT_BREAKEVEN_TRIGGER_PCT` 환경변수 동작 확인
- [ ] +0.5% 도달 시 SL 이동 로그 출력
- [ ] 3~5일 DRY_RUN 에러 0건
- [ ] main merge 안 함 (t3 브랜치가 이 위에서 분기)
