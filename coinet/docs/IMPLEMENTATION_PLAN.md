# coinet 자동매매 봇 구현 계획서

## 프로젝트 개요

| 항목 | 내용 |
|------|------|
| 프로젝트명 | coinet |
| 목적 | 암호화폐 자동매매 봇 |
| 수익 목표 | 월 2-5% (검증 후 상향) |
| 대상 거래소 | 업비트 (Upbit) |
| 기본 전략 | MA 기울기 추세 추종 |

---

## 검증 방식

```
백테스트(간단히) → Dry Run(2-4주) → 소액 실전(2-4주)
      ↓                 ↓                  ↓
   탈락 기준만      실제 시장 검증       진짜 검증
```

**백테스트 한계 인식:**
- 과적합(Overfitting) 위험
- 과거 성과 ≠ 미래 성과
- 따라서 Dry Run과 소액 실전이 핵심

---

## 현재 완성된 모듈

| 파일 | 역할 | 상태 |
|------|------|------|
| `src/database.py` | SQLite DB 관리 | 완성 |
| `src/collector.py` | 업비트 데이터 수집 | 완성 |
| `src/strategy.py` | MA 기울기 전략 | 완성 |
| `src/risk_manager.py` | 리스크 관리 | 완성 |
| `src/backtester.py` | 백테스트 엔진 | 완성 |

---

## Phase 1: 기본 검증 + Dry Run 준비

### 1.1 백테스트 실행 (탈락 기준만)

```bash
# 데이터 수집
python src/collector.py --days 90

# 백테스트 실행
python src/backtester.py
```

**탈락 기준:**
- MDD > 30% → 전략 재검토
- 승률 < 30% → 전략 재검토

### 1.2 trader.py 구현 (신규)

**파일:** `src/trader.py`

**기능:**
- Dry Run 모드 지원 (가짜 주문)
- 실제 주문 실행 (pyupbit)
- 잔고/포지션 조회
- 최소 주문 금액 체크 (5,000원)

**핵심 메서드:**
```python
class Trader:
    def __init__(self, access_key, secret_key, dry_run=True)
    def execute_buy(self, symbol, amount)   # 시장가 매수
    def execute_sell(self, symbol, quantity) # 시장가 매도
    def get_balance(self, currency='KRW')   # 잔고 조회
    def get_position(self, symbol)          # 보유 수량 조회
```

### 1.3 main.py 구현 (수정)

**파일:** `main.py`

**기능:**
- 4시간마다 크론잡으로 실행
- 최신 데이터 수집
- 신호 확인 (기술적 분석)
- 리스크 체크 (일일 손실 한도)
- 손절/익절 자동 체크
- 주문 실행

**실행 흐름:**
```
1. 최신 데이터 수집
2. 지표 계산
3. 현재 잔고/포지션 확인
4. 일일 손실 한도 체크
5. 포지션 있으면 → 손절/익절 체크
6. 신호 확인 → BUY/SELL/HOLD
7. 주문 실행
8. 거래 로그 저장
```

### 1.4 환경 설정

**파일:** `.env`

```bash
# 업비트 API (출금 권한 OFF 필수!)
UPBIT_ACCESS_KEY=your_access_key
UPBIT_SECRET_KEY=your_secret_key

# 거래 설정
TRADING_SYMBOL=KRW-BTC
DRY_RUN=true

# 데이터베이스
DB_PATH=data/coinet.db
```

---

## Phase 2: Dry Run 테스트 (2-4주)

### 실행 방법

```bash
# 환경변수 확인
DRY_RUN=true

# 수동 실행
python main.py

# 크론잡 설정 (4시간마다)
# crontab -e
5 0,4,8,12,16,20 * * * cd /path/to/coinet && ./venv/bin/python main.py >> logs/cron.log 2>&1
```

### 검증 기준

- [ ] 2주 이상 무오류 작동
- [ ] 신호 발생 시 로그 정상 기록
- [ ] 가상 수익률 계산 정확
- [ ] 손절/익절 로직 정상 작동

---

## Phase 3: 소액 실전 (2-4주)

### 전제 조건

- Dry Run 결과가 양호할 때만 진행
- 시드: 10-30만원 (잃어도 되는 금액)
- **업비트 API 출금 권한 반드시 OFF**

### 실행 방법

```bash
# .env 수정
DRY_RUN=false

# 실행
python main.py
```

### 검증 기준

- [ ] 실제 체결 정상 확인
- [ ] 슬리피지/수수료 실측
- [ ] 손절/익절 정상 작동
- [ ] 일일 손실 한도 정상 작동

---

## Phase 4: 뉴스 필터 추가 (선택)

> Phase 3 결과가 괜찮을 때만 진행

### 핵심 개념

뉴스 필터는 **방어용**으로 사용:

| 뉴스 상태 | 행동 | 이유 |
|-----------|------|------|
| 호재 뉴스 | 매수 차단 | 이미 늦음 (선반영) |
| 악재 뉴스 | 매수 차단 | 하락 위험 |
| 뉴스 없음 | 기술적 분석대로 | 정상 매매 |

### 구현 파일

| 파일 | 역할 |
|------|------|
| `src/news_collector.py` | RSS 뉴스 수집 |
| `src/ai_filter.py` | GPT로 악재 분석 |
| `src/database.py` (수정) | news 테이블 추가 |
| `src/strategy.py` (수정) | 뉴스 필터 통합 |

### 추가 라이브러리

```bash
pip install openai feedparser
```

### 추가 환경변수

```bash
OPENAI_API_KEY=your_openai_api_key
NEWS_FILTER_ENABLED=true
```

---

## Phase 5: 알림/리포트 (선택)

> 시스템 안정화 후 진행

### 구현 파일

| 파일 | 역할 |
|------|------|
| `src/utils/telegram_bot.py` | 매매 알림 |
| `src/utils/report.py` | 데일리 리포트 |

### 알림 종류

1. **거래 알림** - 매수/매도 시 즉시 전송
2. **데일리 리포트** - 매일 23시 자동 전송
3. **에러 알림** - 오류 발생 시 즉시 전송

---

## 리스크 관리 규칙

| 규칙 | 값 | 설명 |
|------|-----|------|
| 1회 최대 손실 | 1% | 포지션 사이즈 자동 계산 |
| 손절 | 2% | 자동 손절 |
| 익절 | 5% | 자동 익절 |
| 일일 손실 한도 | 3% | 초과 시 당일 거래 중단 |
| 슬리피지 | 0.2% | 보수적 계산 |
| 수수료 | 0.05% | 업비트 기준 |

---

## 디렉토리 구조

```
coinet/
├── main.py                 # 자동매매 메인 스크립트
├── .env                    # 환경변수 (git 제외)
├── .env.example            # 환경변수 예시
├── requirements.txt        # 의존성
├── venv/                   # 가상환경
├── data/
│   └── coinet.db          # SQLite 데이터베이스
├── logs/
│   └── cron.log           # 크론잡 로그
├── src/
│   ├── database.py        # DB 관리
│   ├── collector.py       # 데이터 수집
│   ├── strategy.py        # 매매 전략
│   ├── risk_manager.py    # 리스크 관리
│   ├── backtester.py      # 백테스트
│   ├── trader.py          # 주문 실행 (구현 예정)
│   ├── news_collector.py  # 뉴스 수집 (Phase 4)
│   ├── ai_filter.py       # AI 필터 (Phase 4)
│   └── utils/
│       ├── telegram_bot.py # 텔레그램 (Phase 5)
│       └── report.py       # 리포트 (Phase 5)
└── docs/
    ├── IMPLEMENTATION_PLAN.md  # 이 문서
    └── ...
```

---

## 체크리스트

### Phase 1 체크리스트
- [ ] 가상환경 생성 및 패키지 설치
- [ ] 데이터 수집 (90일)
- [ ] 백테스트 실행 및 결과 확인
- [ ] trader.py 구현
- [ ] main.py 구현
- [ ] .env 설정

### Phase 2 체크리스트
- [ ] 크론잡 설정
- [ ] 2주 Dry Run 무오류 작동
- [ ] 가상 수익률 분석

### Phase 3 체크리스트
- [ ] 업비트 API 출금 권한 OFF 확인
- [ ] 소액 (10-30만원) 입금
- [ ] DRY_RUN=false 설정
- [ ] 2주 소액 실전 테스트

---

## 주의사항

1. **API 키 보안**
   - `.env` 파일 절대 git에 커밋 금지
   - 출금 권한 절대 부여 금지

2. **손실 관리**
   - 처음엔 잃어도 되는 금액만 투자
   - 일일 손실 한도 (3%) 절대 해제 금지

3. **과신 금지**
   - 백테스트 결과 ≠ 실전 결과
   - 항상 보수적으로 접근

---

*마지막 업데이트: 2024-12-30*
