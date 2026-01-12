# coinet - AI 암호화폐 자동매매 봇

## 프로젝트 개요
AI(Gemini/GPT)를 활용한 암호화폐 자동매매 봇. 소액 시드로 **자산 생존**을 최우선으로 합니다.

**핵심 철학**: AI 분석 + 뉴스 필터로 방어적 트레이딩

## 주요 기능
- ✅ AI 기반 매매 판단 (Gemini/OpenAI 선택 가능)
- ✅ 기술적 지표 분석 (RSI, MA, 볼린저밴드)
- ✅ 뉴스 필터 (뉴스 있으면 매수 차단)
- ✅ 텔레그램 알림
- ✅ 로그 저장 (일별 로테이션)
- ✅ Dry Run 모드 (시뮬레이션)

---

## 빠른 시작

### 1. 환경 설정
```bash
# 가상환경 생성 및 활성화
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 라이브러리 설치
pip install -r requirements.txt

# 환경변수 설정
cp .env.example .env
# .env 파일 편집 (API 키 입력)
```

### 2. 환경변수 설정 (.env)
```bash
# AI API 키 (필수 - 하나 이상)
GEMINI_API_KEY_1=your_gemini_api_key
GEMINI_API_KEY_2=your_backup_key  # 선택

# 업비트 API 키 (실거래 시 필수)
UPBIT_ACCESS_KEY=your_access_key
UPBIT_SECRET_KEY=your_secret_key

# 텔레그램 알림 (선택)
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id

# 거래 설정
TRADING_SYMBOL=KRW-BTC
DRY_RUN=true
```

### 3. 실행
```bash
# 1회 실행 (Dry Run)
python main.py

# 30분마다 반복 실행
python main.py --loop

# 다른 종목
python main.py --symbol KRW-ETH

# 실거래 모드 (주의!)
python main.py --live
```

---

## 디렉토리 구조

```
coinet/
├── main.py                   # 메인 실행 파일
├── src/
│   ├── ai/                   # AI Provider
│   │   ├── __init__.py
│   │   ├── base_provider.py  # 추상 클래스
│   │   ├── gemini_provider.py
│   │   └── openai_provider.py
│   │
│   ├── prompts/              # AI 프롬프트
│   │   └── trading_prompt.py
│   │
│   ├── utils/                # 유틸리티
│   │   ├── telegram_bot.py   # 텔레그램 알림
│   │   └── logger.py         # 로그 저장
│   │
│   ├── market_analyzer.py    # 시장 분석
│   ├── news_filter.py        # 뉴스 필터
│   ├── trader.py             # 매매 실행
│   ├── database.py           # DB 관리
│   └── collector.py          # 데이터 수집
│
├── data/                     # 데이터 저장
│   └── coinet.db
│
├── logs/                     # 로그 파일
│   ├── trading.log
│   └── error.log
│
├── .env                      # 환경변수 (비공개)
├── .env.example              # 환경변수 예시
└── requirements.txt
```

---

## AI 매매 로직

### 분석 흐름
1. 시장 데이터 수집 (가격, 거래량, 기술 지표)
2. AI에게 분석 요청 (Gemini/GPT)
3. AI 판단: BUY / SELL / HOLD
4. 뉴스 필터 체크 (매수 시에만)
5. 매매 실행 또는 관망

### 뉴스 필터 로직
```
호재 뉴스 → 매수 차단 (이미 늦음)
악재 뉴스 → 매수 차단 (하락 위험)
뉴스 없음 → AI 판단대로 진행
```

### 안전 조건
- RSI > 70: 매수 금지 (과매수)
- RSI < 30: 매도 금지 (과매도)
- 뉴스 필터 발동: 매수 차단

---

## 명령어 옵션

```bash
python main.py [옵션]

옵션:
  --symbol TEXT    거래 종목 (기본: KRW-BTC)
  --ai TEXT        AI Provider (gemini, openai)
  --loop           30분마다 반복 실행
  --interval INT   반복 간격 (분, 기본: 30)
  --dry-run        Dry Run 모드 강제 활성화
  --live           실거래 모드 (주의!)
```

---

## Docker 무인 환경 실거래

Docker detached 모드(`-d`)에서는 STDIN이 없으므로 `--live` 단독 실행 시 프로세스가 종료됩니다.
무인 운용 실거래는 **`LIVE_CONFIRM=yes` 환경변수가 반드시 필요**합니다.

### 환경변수 설정 (.env)
```bash
# 무인 환경 실거래 승인
LIVE_CONFIRM=yes
```

### Docker 실행 예시
```bash
# 방법 1: .env 파일에 LIVE_CONFIRM=yes 설정 후 실행
docker run -d --env-file .env coinet python main.py --live --loop

# 방법 2: -e 옵션으로 직접 지정
docker run -d -e LIVE_CONFIRM=yes --env-file .env coinet python main.py --live --loop
```

### 주의
- `LIVE_CONFIRM` 없이 Docker detached + `--live` 실행 시 자동으로 종료됩니다.
- 로컬 터미널에서는 기존대로 y/N 대화형 확인이 작동합니다.
- `LIVE_CONFIRM=yes`는 실거래 진입에 대한 **명시적 동의**입니다.

---

## 로그 확인

```bash
# 거래 로그
tail -f logs/trading.log

# 에러 로그
tail -f logs/error.log
```

---

## 텔레그램 설정

### 1. 봇 생성
1. 텔레그램에서 @BotFather 검색
2. `/newbot` 입력
3. 봇 이름, username 설정
4. 받은 토큰을 `.env`에 저장

### 2. Chat ID 확인
1. 텔레그램에서 @userinfobot 검색
2. 아무 메시지 보내기
3. 받은 Id를 `.env`에 저장

---

## API 키 발급

### Gemini API
1. https://aistudio.google.com/app/apikey 접속
2. Create API Key 클릭
3. 무료: 분당 15회 (여러 키로 라운드 로빈 가능)

### 업비트 API
1. https://upbit.com/mypage/open_api_management 접속
2. API 키 발급
3. **중요: 출금 권한 절대 부여 금지!**

---

## 주의사항

### 리스크 관리
- 반드시 Dry Run으로 먼저 테스트
- 소액으로 시작 (잃어도 되는 금액)
- 레버리지 절대 금지
- 손실 한도 설정 권장

### AI 분석의 한계
- AI 분석은 참고용이며, 100% 정확하지 않습니다
- 시장 상황에 따라 손실이 발생할 수 있습니다
- 투자의 책임은 본인에게 있습니다

---

## 버전 히스토리

### v0.2.0 (2024-12-30)
- AI 기반 매매로 전환 (Gemini/OpenAI)
- 뉴스 필터 구현
- 텔레그램 알림 구현
- 로그 저장 기능

### v0.1.0 (2024-12-29)
- MA 기울기 기반 전략 (백테스트용)
- 데이터 수집기
- 백테스터

---

**라이센스**: MIT
**개발자**: hodduk
