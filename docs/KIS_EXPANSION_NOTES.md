<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/KIS_EXPANSION_NOTES.md -->

# KIS(주식) 확장 대비 노트

주식 자동매매(KIS API) 확장 착수 시 반드시 반영할 설계 요구사항.
(2026-07-04 CALC-ACCURACY-REVIEW + STRATEGY-REBUILD Phase A 작업 중 식별)

## 1. 수수료 모델 — 대칭 단일 요율 가정 제거 (필수)

현재 코드는 매수·매도 동일 요율을 가정:
```python
fees = (entry_price + exit_price) * quantity * fee_rate  # FEE_RATE env 단일값
```
- 코인(업비트): 매수 0.05% = 매도 0.05% → 현재 공식 정확
- 주식: 위탁수수료(~0.015%) + **매도에만 증권거래세(0.15~0.23%)** → 비대칭

**적용 위치 (2026-07-04 기준):**
- `src/state/short_position_state.py` (pnl 계산)
- `src/state/long_position_state.py` (동일)
- `src/state/multi_positions.py` (동일)
- `src/order_executor.py` (텔레그램 알림용 pnl)
- `src/trading_stats.py` (open_buy_costs fallback)

**권장 해법:** env 요율로 재계산하지 말고 **체결 결과(`TradeResult.fee`)를 기록 경로에 전달**하는 구조로 전환.
어댑터가 시장별 수수료를 알아서 계산 → 하위 레이어는 전달받은 fee만 사용 → 시장별 분기 자체가 불필요.

## 2. 수량 단위 (어댑터 레이어에서 처리)

- 코인: 소수점 수량 (`quantity = amount / price` 그대로)
- 주식: 1주 단위 정수 → KIS 어댑터에서 `floor(amount / price)` + 잔액 처리

## 3. position_history에 market 필드 추가

- A2+A3(2026-07-04)로 히스토리 기록이 `short/long_position_state` 단일 지점으로 정리됨
- KIS 확장 시 이 지점에 `market: "upbit" | "kis"` 필드 1곳만 추가하면 됨

## 4. 재사용 가능 확인된 레이어 (수정 불필요)

- 전략 로직 (T2 breakeven 등 — 매수→매도 구조 시장 무관)
- pnl_pct 유도 공식 (`pnl / (entry * qty)`)
- 가드레일 (KRW 절대금액 기준 — 국내주식도 KRW)
- 텔레그램 알림 / 히스토리 저장 / 듀얼 트랙 구조

## 참고: API 후보 조사 결과 (2026-07-04)

- **1순위 한국투자증권 KIS**: REST, 모의투자 지원(DRY_RUN 검증 재사용), 공식 GitHub, `python-kis` 라이브러리
- 대안: 키움 REST(신규), LS증권 REST, 토스증권 OpenAPI(2026 신규)
- 대신증권(COM/Windows 전용) 탈락 — NAS 리눅스 Docker 운영 불가
