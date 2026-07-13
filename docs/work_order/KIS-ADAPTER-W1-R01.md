<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/KIS-ADAPTER-W1-R01.md -->

# KIS-ADAPTER-W1-R01: KIS 어댑터 골격 (키 불필요 부분)

**상위 문서:** `KIS-EXPANSION-MASTER-R01.md` 1주차 / **선행:** `KIS_EXPANSION_NOTES.md`
**브랜치:** `kis/adapter-skeleton` (main 분기), 커밋 prefix `kis:`
**범위:** API 키 없이 가능한 전부 — 골격 + 단위 테스트. 실제 API 연결 테스트는 7/6 키 발급 후.

## 제약 (절대 준수)

- **전부 신규 파일** — 기존 봇 코드(main.py, src/trader.py, 전략 등) 수정 금지
- KIS 코드는 `src/adapters/` 밖으로 나가지 않음
- 신규 외부 의존성 금지 (`requests`는 기존 사용 중이라 허용)
- 파일마다 태그 주석

## 파일 구성

```
src/adapters/
├── __init__.py
├── base.py              # ExchangeAdapter 추상 인터페이스
└── kis/
    ├── __init__.py
    ├── auth.py           # 토큰 발급/캐시/만료 재발급
    ├── throttle.py       # rate limiter
    ├── fees.py           # 수수료 모델 (비대칭)
    ├── market_hours.py   # 장운영시간/휴장 판정
    └── kis_adapter.py    # ExchangeAdapter 구현
tests/adapters/
    ├── test_throttle.py
    ├── test_fees.py
    ├── test_market_hours.py
    └── test_kis_adapter.py   # fixture 응답 기반 파싱 테스트
```

## 상세 명세

### base.py — ExchangeAdapter (추상)
메서드: `get_current_price(symbol)`, `get_balance()`, `buy_market(symbol, amount_krw)`, `sell_market(symbol, quantity)`, `get_order_status(order_id)`, `is_market_open()`
- 반환 타입은 기존 `TradeResult`와 호환되는 dataclass (신규 `AdapterOrderResult` — fee 필드 포함 필수, `KIS_EXPANSION_NOTES.md` §1의 "체결 기반 fee 기록" 원칙)

### auth.py
- 실전/모의 base URL 분리: 실전 `https://openapi.koreainvestment.com:9443` / 모의 `https://openapivts.koreainvestment.com:29443`
- env: `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ACCOUNT_NO`, `KIS_PAPER_APP_KEY`, `KIS_PAPER_APP_SECRET`, `KIS_PAPER_ACCOUNT_NO`, `KIS_MODE=paper|live`
- 토큰: `POST /oauth2/tokenP` → 24시간 유효 → 만료 5분 전 자동 재발급, 파일 캐시(`archive/state/kis_token.json`) — KIS는 토큰 발급 자체에 분당 제한이 있으므로 재시작마다 재발급 금지
- 키가 없으면 생성 시점이 아니라 **첫 호출 시점에** 명확한 에러 (골격 테스트가 키 없이 통과해야 함)

### throttle.py
- 슬라이딩 윈도우 rate limiter: env `KIS_RATE_LIMIT_PER_SEC` 기본 10 (실전 한도 20의 절반, 모의는 5로 설정)
- 초과 시 sleep 후 진행 (예외 아님), thread-safe (Lock)

### fees.py
- 매수: `amount * KIS_BUY_FEE_RATE` (기본 0.00015)
- 매도: `amount * (KIS_SELL_FEE_RATE + KIS_TAX_RATE)` (기본 0.00015 + 0.0015 증권거래세는 2026년 세율을 구현 시 확인해 기본값 설정, env로 덮어쓰기 가능)
- `calc_buy_fee(amount)`, `calc_sell_fee(amount)` 순수 함수

### market_hours.py
- 정규장 09:00~15:30 KST, 주말 휴장, `is_market_open(now=None)` (now 주입 가능하게 — 테스트용)
- 공휴일: env `KIS_HOLIDAYS=2026-01-01,...` 수동 리스트 (자동 조회는 2단계)
- 동시호가 구간(08:30~09:00, 15:20~15:30) 판별 함수 별도 제공 (`is_auction_time`)

### kis_adapter.py
- ExchangeAdapter 구현. 시세: `FHKST01010100`(현재가), 주문: 시장가 매수/매도, 잔고 조회, 주문 체결 조회
- TR ID는 실전/모의가 다름 (모의는 `V` prefix) — mode에 따라 매핑 테이블로 분리
- 수량: `floor(amount / price)` 정수 주 (0주면 주문 거부 반환)
- 모든 API 응답은 fixture 기반 파싱 함수로 분리 (`_parse_price_response` 등) → 키 없이 테스트 가능
- 주문 거부(VI, 상하한가, 장마감 등)는 예외가 아니라 실패 결과 반환 (`success=False` + 사유)

### 단위 테스트 (키 불필요)
- throttle: 15개 요청 시 10/s 제한 준수 (시간 측정)
- fees: 매수/매도 비대칭 계산
- market_hours: 장중/장외/주말/동시호가/휴일 케이스 (now 주입)
- kis_adapter: KIS 공식 문서의 응답 예시 JSON을 fixture로 파싱 검증 + 0주 주문 거부
- 실행: `venv/bin/python -m pytest tests/adapters/ -v` (pytest 없으면 unittest로)

## 검증 기준
- [ ] 단위 테스트 전부 통과 (키 없이)
- [ ] `python -m py_compile` 전체 통과
- [ ] 기존 봇 파일 diff 0건 (`git diff --stat`으로 신규 파일만인지 확인)
- [ ] (7/6 키 발급 후) 모의투자 토큰 발급 + 삼성전자 현재가 조회 1회 성공

## 스코프 밖 (하지 말 것)
- 전략 연결(main_kis.py) — W1-3에서 별도
- WebSocket, 종목 스캐너, 호가단위 최적화 (시장가만 쓰므로 호가단위는 1단계 불필요)
- 기존 trader.py의 어댑터 이행

---

## 실계좌 검증 결과 (2026-07-13, 모의투자)

- [x] 토큰 발급 (paper) — JWT 정상, 파일 캐시 작동
- [x] 현재가 조회 — 삼성전자 257,000원 (TR FHKST01010100 정확)
- [x] 잔고 조회 — 모의 시드 1,000만원, **계좌번호는 `-01` 상품코드 필수** (env 형식: `50196294-01`)
- [x] 일봉 OHLCV — 5봉 정상 수신
- [x] 시장가 매수 — 1주 체결 (주문번호 수신, V-prefix TR 정확)
- [x] 시장가 매도 — 1주 체결, 원상복구 확인
- [x] **수수료 비대칭 실측**: 매수 39원(0.015%) vs 매도 424원(수수료+거래세) — fees.py 모델과 일치
- 골격의 TODO 7개 전부 해소. 수정 필요했던 것: 계좌번호 형식 1건뿐

## 알려진 수용 리스크
- coinet 코인 봇과 archive 볼륨 공유 시 position_history.json 동시 쓰기 레이스 가능 (양쪽 동시 청산 시) — 거래 빈도 낮아 수용, CLEANUP-R02에서 근본 처리
