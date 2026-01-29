# Coinet - 업비트 자동 매매 봇

## 개요
Coinet은 업비트 거래소에서 LONG/SHORT 듀얼 트랙으로 자동 매매를 수행하는 트레이딩 봇입니다.

- **LONG 트랙**: 지정 심볼(BTC, ETH 등)에 대해 AI 기반 매수/매도 판단
- **SHORT 트랙**: 자동 스캔된 알트코인에 대해 규칙 기반 단타 매매

## 주요 기능

### 듀얼 트랙 매매 (P1-595+)
- LONG/SHORT 트랙이 독립적으로 동작
- P1-607: LONG 심볼은 SHORT에서 자동 제외 (충돌 방지)
- P1-608: 포지션 상태 라이프사이클 (OPEN → CLOSING → CLOSED)

### 포지션 상태 관리
- `data/long_position_state.json` - LONG 포지션 상태
- `data/short_position_state.json` - SHORT 포지션 상태
- `data/position_history.json` - CLOSED 포지션 히스토리 (최근 500건)

### 자동 심볼 스캐닝 (SHORT)
- 거래량/변동성 기반 후보 선정
- LONG 심볼 자동 제외
- 제외 심볼 설정 지원

## 환경 설정

### 필수 환경변수 (.env)
```bash
# 업비트 API
UPBIT_ACCESS_KEY=your_access_key
UPBIT_SECRET_KEY=your_secret_key

# LONG 트랙 설정
LONG_SYMBOLS=KRW-BTC,KRW-ETH
LONG_TRADE_AMOUNT=50000

# SHORT 트랙 설정
SHORT_TRADE_AMOUNT=50000
SHORT_EXCLUDE_SYMBOLS=KRW-USDT

# AI (Gemini)
GEMINI_API_KEY=your_gemini_key

# 알림 (Telegram)
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

### Docker 실행
```bash
# 이미지 빌드
docker build -t coinet .

# 컨테이너 실행
docker run -d --name coinet \
  --env-file .env \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/logs:/app/logs \
  coinet
```

## 운영 명령어

### 로그 확인
```bash
# 실시간 로그
docker logs -f coinet

# 최근 100줄
docker logs --tail 100 coinet

# 특정 패턴 검색
docker logs coinet 2>&1 | grep "LONG_STATE"
docker logs coinet 2>&1 | grep "SHORT_STATE"
```

### 컨테이너 관리
```bash
# 재시작
docker restart coinet

# 중지
docker stop coinet

# 삭제 후 재시작
docker rm -f coinet && docker run -d --name coinet ...
```

### 상태 확인
```bash
# 현재 포지션 상태
cat data/long_position_state.json
cat data/short_position_state.json

# 히스토리 확인
cat data/position_history.json | jq '.records[-5:]'
```

## 디렉토리 구조
```
coinet/
├── main.py                 # 메인 엔트리포인트
├── src/
│   ├── state/              # 상태 관리
│   │   ├── long_position_state.py
│   │   ├── short_position_state.py
│   │   └── position_history.py
│   ├── strategies/         # 매매 전략
│   │   ├── long_track.py
│   │   └── short_track.py
│   ├── short_symbol_scanner.py
│   └── utils/
├── data/                   # 상태 파일 (영속)
├── logs/                   # 로그 파일
├── tests/                  # 테스트
└── docs/                   # 문서
    └── work_order/         # 작업명세서
```

## 최근 업데이트

### P1-608 (2026-01-29)
- 포지션 상태 라이프사이클 개선 (OPEN → CLOSING → CLOSED)
- 히스토리 분리 저장 (position_history.json)
- 컨테이너 다운 시 CLOSING 상태 복구 로직

### P1-607 (2026-01-29)
- LONG/SHORT 동일 심볼 충돌 방지
- 스캐너 + 엔진 2중 가드

### P1-606 (2026-01-28)
- LONG 전용 AI 프롬프트 기반 매매

## 문서
- [운영 가이드](docs/SHORT_OPS_GUIDE.md)
- [AI 프롬프트 참조](docs/LLM_PROMPTS.md)
- [작업명세서](docs/work_order/)

## 주의사항
- 투자의 책임은 본인에게 있습니다
- 반드시 소액으로 테스트 후 운영하세요
- 업비트 API 키 발급 시 **출금 권한 절대 부여 금지**

---
**라이센스**: MIT
**개발자**: hodduk
