<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/PROJECT_OVERVIEW.md -->

# coinet 프로젝트 개요

## 한 줄 요약
**AI 기반 암호화폐 자동매매 봇** - 소액(50만원)으로 방어적 트레이딩

---

## 핵심 철학
> "수익보다 자산 생존이 먼저. 수익은 부작용처럼 따라오는 것."

- 공격적 수익 추구 ❌
- 손실 최소화 ✅
- 규칙 기반 리스크 관리 ✅

---

## 시스템 구조

```
┌─────────────────────────────────────────────────────────────┐
│                        main.py                               │
│                    (30분마다 실행)                            │
└─────────────────────────────────────────────────────────────┘
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
┌───────────────┐    ┌───────────────┐    ┌───────────────┐
│  Market       │    │  AI Provider  │    │  News Filter  │
│  Analyzer     │    │  (Gemini)     │    │  (RSS)        │
├───────────────┤    ├───────────────┤    ├───────────────┤
│ - 가격 수집    │    │ - BUY/SELL    │    │ - 악재 감지   │
│ - RSI, MA     │    │ - HOLD 판단   │    │ - 매수 차단   │
│ - 볼린저밴드   │    │ - 이유 설명   │    │               │
└───────────────┘    └───────────────┘    └───────────────┘
        │                     │                     │
        └─────────────────────┼─────────────────────┘
                              ▼
                    ┌───────────────┐
                    │    Trader     │
                    ├───────────────┤
                    │ - 업비트 API  │
                    │ - Dry Run     │
                    │ - 실거래      │
                    └───────────────┘
                              │
                              ▼
                    ┌───────────────┐
                    │ Risk Manager  │
                    ├───────────────┤
                    │ - 손절 2%     │
                    │ - 익절 5%     │
                    │ - 일일 한도 3%│
                    └───────────────┘
```

---

## 핵심 설정값

```python
# 전략
RSI_BUY_THRESHOLD = 35      # RSI < 35 → 매수 검토
RSI_SELL_THRESHOLD = 70     # RSI > 70 → 매도 검토
STOP_LOSS = 2%              # 손절
TAKE_PROFIT = 5%            # 익절
TRAILING_START = 2%         # 트레일링 시작
TRAILING_STOP = 2%          # 트레일링 손절

# 비용
FEE_RATE = 0.05%            # 업비트 수수료
SLIPPAGE = 0.1%             # 슬리피지

# 포트폴리오 (4:3:3)
SHORT_TRACK = 40%           # BTC 60% + ETH 40%
LONG_TRACK = 30%            # 추후 구현
RESERVE = 30%               # 현금 보유
```

---

## 백테스트 결과 (2024년)

| 코인 | 수익률 | 승률 | MDD | 거래 |
|------|--------|------|-----|------|
| BTC | +13.28% | 56.2% | 6.36% | 16회 |
| ETH | +21.32% | 52.2% | 7.7% | 23회 |

---

## 파일 구조

```
coinet/
├── main.py                     # [core] 메인 실행
├── src/
│   ├── ai/                     # [core] AI Provider
│   │   ├── base_provider.py    #   추상 클래스
│   │   ├── gemini_provider.py  #   Gemini API
│   │   └── openai_provider.py  #   OpenAI API
│   │
│   ├── prompts/                # [core] AI 프롬프트
│   │   └── trading_prompt.py
│   │
│   ├── utils/                  # [util] 유틸리티
│   │   ├── telegram_bot.py     #   텔레그램 알림
│   │   └── logger.py           #   로그 저장
│   │
│   ├── market_analyzer.py      # [core] 시장 분석
│   ├── news_filter.py          # [core] 뉴스 필터
│   ├── trader.py               # [core] 매매 실행
│   ├── position_manager.py     # [core] 포지션/손절 관리
│   ├── trading_stats.py        # [core] 거래 통계
│   ├── budget_manager.py       # [core] 예산 방화벽
│   ├── strategy.py             # [core] 매매 전략
│   ├── risk_manager.py         # [core] 리스크 관리
│   ├── coin_scanner.py         # [core] 멀티 코인 스캔
│   ├── config.py               # [config] 설정값
│   ├── database.py             # [core] DB 관리
│   ├── collector.py            # [core] 데이터 수집
│   │
│   ├── backtester.py           # [testfile] 백테스트
│   ├── dry_run.py              # [testfile] 드라이런 테스트
│   ├── entry_test.py           # [debug] 진입 조건 테스트
│   ├── multi_test.py           # [debug] 멀티 상황 테스트
│   ├── multi_test2.py          # [debug] 멀티 상황 테스트 v2
│   └── signal_analysis.py      # [debug] 청산 분석
│
├── docs/                       # 문서
├── data/                       # SQLite DB
└── logs/                       # 로그 파일
```

---

## 현재 진행 상황

### ✅ 완료
- 시장 데이터 수집 (업비트 API)
- 기술적 지표 계산 (RSI, MA, BB)
- AI 판단 (Gemini API)
- 뉴스 필터 (RSS + 키워드)
- 리스크 관리 (손절/익절/일일 한도)
- 포지션 관리 (트레일링 스탑)
- 텔레그램 알림
- 백테스트 엔진
- Dry Run 모드

### ⏳ 다음 단계
1. 업비트 API 연결 테스트
2. 소액 실전 테스트 (1~2만원)
3. 1주일 모니터링

### 🔮 검토 중
- 로컬 LLM 도입 (Ollama)
- ML 모델 도입 (가격 예측/신호 생성)

---

## 기술 스택

- **언어**: Python 3.11+
- **DB**: SQLite
- **API**: 업비트, Gemini AI
- **라이브러리**: pandas, numpy, pyupbit, python-telegram-bot

---

## 환경 설정 (.env)

```bash
# AI
AI_PROVIDER=gemini
GEMINI_API_KEY_1=your_key

# 업비트
UPBIT_ACCESS_KEY=your_key
UPBIT_SECRET_KEY=your_key

# 텔레그램
TELEGRAM_BOT_TOKEN=your_token
TELEGRAM_CHAT_ID=your_id

# 거래
TRADING_SYMBOL=KRW-BTC
DRY_RUN=true
INITIAL_BALANCE=500000
```

---

## 실행 방법

```bash
# 1회 실행 (Dry Run)
python main.py

# 반복 실행 (30분마다)
python main.py --loop

# 멀티 코인 모드
python main.py --loop --multi

# 실거래 (주의!)
python main.py --live
```

---

**최종 업데이트**: 2024-12-30
