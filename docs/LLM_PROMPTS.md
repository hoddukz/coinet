<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/LLM_PROMPTS.md -->

# LLM 프롬프트 모음

다른 LLM(ChatGPT, Claude, Gemini 등)에게 복사해서 붙여넣기용

---

## 1. 프로젝트 컨텍스트 주입용 (기본)

```
나는 암호화폐 자동매매 봇 "coinet"을 개발 중이야.

## 프로젝트 개요
- 목적: 소액(50만원)으로 BTC/ETH 자동매매
- 철학: 수익보다 자산 생존 최우선, 방어적 트레이딩
- 거래소: 업비트 (한국)
- 매매 주기: 4시간 봉 기준

## 현재 시스템 구조
1. 시장 분석: pyupbit으로 OHLCV 수집 → RSI, MA, 볼린저밴드 계산
2. AI 판단: Gemini API에 시장 데이터 전달 → BUY/SELL/HOLD 결정
3. 뉴스 필터: RSS로 뉴스 수집 → 악재 감지 시 매수 차단
4. 리스크 관리: 손절 2%, 익절 5%, 일일 한도 3%

## 핵심 설정
- RSI < 35 → 매수 검토
- RSI > 70 → 매도 검토
- 포트폴리오: 숏트랙 40% (BTC 60% + ETH 40%) / 롱트랙 30% / 예비금 30%

## 백테스트 결과 (2024년)
- BTC: +13.28%, 승률 56.2%, MDD 6.36%
- ETH: +21.32%, 승률 52.2%, MDD 7.7%

## 기술 스택
- Python 3.11, SQLite, pandas, pyupbit, Gemini API

이 맥락을 이해하고 내 질문에 답해줘.
```

---

## 2. 코드 작업 요청용 (상세)

```
나는 암호화폐 자동매매 봇 "coinet"을 개발 중이야.

## 프로젝트 구조
coinet/
├── main.py                 # 메인 실행 (30분마다 반복)
├── src/
│   ├── ai/                 # AI Provider (Gemini/OpenAI)
│   │   ├── base_provider.py    # 추상 클래스
│   │   ├── gemini_provider.py  # Gemini API 연동
│   │   └── openai_provider.py  # OpenAI API 연동
│   ├── market_analyzer.py  # 시장 분석 (RSI, MA, BB)
│   ├── news_filter.py      # 뉴스 필터 (RSS 악재 감지)
│   ├── trader.py           # 매매 실행 (업비트 API)
│   ├── position_manager.py # 포지션/손절 관리
│   ├── risk_manager.py     # 리스크 관리
│   ├── strategy.py         # 매매 전략
│   ├── config.py           # 설정값
│   └── database.py         # SQLite DB

## 시스템 흐름
1. main.py 실행
2. MarketAnalyzer로 시장 데이터 수집
3. AI Provider(Gemini)에게 BUY/SELL/HOLD 판단 요청
4. BUY 신호면 NewsFilter로 악재 체크
5. 악재 없으면 Trader로 매수 실행
6. PositionManager로 손절/익절 모니터링

## 핵심 설정
RSI_BUY = 35, RSI_SELL = 70
STOP_LOSS = 2%, TAKE_PROFIT = 5%
FEE = 0.05%, SLIPPAGE = 0.1%

이 구조를 이해하고 내 질문/요청에 답해줘.
```

---

## 3. ML/로컬 LLM 자문용

```
나는 암호화폐 자동매매 봇을 개발 중인데, ML 또는 로컬 LLM 도입을 검토하고 있어.

## 현재 시스템
- 기술적 분석: RSI, MA, 볼린저밴드 (규칙 기반)
- AI 판단: Gemini API로 BUY/SELL/HOLD 결정
- 뉴스 필터: RSS 키워드 기반 악재 감지
- 백테스트 결과: BTC +13%, ETH +21% (2024년)

## 검토 중인 옵션

### A. 로컬 LLM
- Ollama + Llama3/Mistral
- 장점: 비용 0, 오프라인
- 걱정: Gemini 대비 성능 저하?

### B. 트레이딩 ML
- XGBoost/RandomForest (가격 방향 예측)
- LSTM (시계열 예측)
- 강화학습 (매매 전략 학습)
- 걱정: 과적합, 실전 적용 어려움?

## 제약 조건
- 하드웨어: MacBook M1/M2, 16~32GB RAM
- 예산: 월 $5 이하
- 시드: 50만원 (소액)
- 시간: 사이드 프로젝트

## 질문
1. 로컬 7B~13B 모델로 트레이딩 판단이 실용적인가?
2. 소액 개인이 ML로 알파를 얻을 수 있나?
3. 현재 시스템을 먼저 검증하는 게 맞나, ML 병행이 좋나?
4. 추천하는 접근법이 있나?

솔직하고 현실적인 의견을 줘.
```

---

## 4. 버그 수정 / 디버깅용

```
coinet 암호화폐 자동매매 봇에서 버그가 발생했어.

## 프로젝트 개요
- Python 3.11 기반 자동매매 봇
- 업비트 API, Gemini AI 사용
- 주요 모듈: main.py, trader.py, market_analyzer.py, ai/gemini_provider.py

## 에러 상황
[여기에 에러 메시지 붙여넣기]

## 관련 코드
[여기에 관련 코드 붙여넣기]

## 시도한 것
-

## 환경
- macOS, Python 3.11
- 가상환경 사용 중

원인 분석과 해결책을 알려줘.
```

---

## 5. 새 기능 구현 요청용

```
coinet 암호화폐 자동매매 봇에 새 기능을 추가하려고 해.

## 현재 시스템 요약
- main.py: 30분마다 실행, 시장 분석 → AI 판단 → 매매 실행
- Gemini API로 BUY/SELL/HOLD 판단
- 뉴스 필터로 악재 감지 시 매수 차단
- 손절 2%, 익절 5%, 트레일링 스탑

## 추가하고 싶은 기능
[기능 설명]

## 요구사항
- 기존 코드 구조 유지
- src/ 폴더에 새 모듈 추가 가능
- 테스트 가능하도록 모듈화

## 파일 상단 주석 규칙
# Tag: core/config/util/testfile/debug
# Path: 파일 경로

구현 방법을 알려줘. 코드 예시 포함해서.
```

---

## 6. 전략 개선 자문용

```
암호화폐 자동매매 봇의 전략을 개선하고 싶어.

## 현재 전략
- 진입: RSI < 35 + 상승 추세
- 청산: RSI > 70 또는 손절(-2%) 또는 익절(+5%)
- 트레일링 스탑: +2% 수익 후 -2% 하락 시 청산

## 백테스트 결과
- BTC 2024: +13.28%, 승률 56.2%, MDD 6.36%, 16거래
- ETH 2024: +21.32%, 승률 52.2%, MDD 7.7%, 23거래

## 문제점
- 횡보장에서 잦은 손절 (Whipsaw)
- SIGNAL 청산(AI 판단) 후 가격이 더 오르는 경우 있음
- SOL 같은 변동성 큰 코인에서 손실

## 질문
1. 횡보장 감지 방법은?
2. 청산 타이밍 개선 아이디어?
3. 다른 지표 추가 제안? (MACD, 스토캐스틱 등)
4. 포지션 사이징 개선 방법?

실용적인 조언을 줘.
```

---

## 7. 코드 리뷰 요청용

```
coinet 자동매매 봇의 코드를 리뷰해줘.

## 프로젝트 맥락
- 암호화폐 자동매매 봇
- Python 3.11, 업비트 API, Gemini AI
- 소액(50만원) 방어적 트레이딩

## 리뷰할 코드
[코드 붙여넣기]

## 중점 확인 사항
- 버그 가능성
- 예외 처리 누락
- 성능 개선점
- 보안 이슈 (API 키 노출 등)
- 가독성/유지보수성

솔직하게 문제점과 개선점을 알려줘.
```

---

## 사용법

1. 위 프롬프트 중 상황에 맞는 것 선택
2. `[여기에...]` 부분 채우기
3. ChatGPT, Claude, Gemini 등에 붙여넣기
4. 답변 받고 작업 진행

---

**팁**:
- 첫 대화에서 "1. 프로젝트 컨텍스트 주입용" 먼저 보내고
- 이후 구체적인 질문/요청 보내면 맥락을 이해한 상태로 답변함
