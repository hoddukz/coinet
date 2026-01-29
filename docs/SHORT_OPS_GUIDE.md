<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/SHORT_OPS_GUIDE.md -->

# Coinet 운영 가이드

## 목차
1. [Docker 운영 명령어](#1-docker-운영-명령어)
2. [로그 확인 및 분석](#2-로그-확인-및-분석)
3. [포지션 상태 관리](#3-포지션-상태-관리)
4. [포지션 히스토리 (P1-608)](#4-포지션-히스토리-p1-608)
5. [LONG/SHORT 듀얼 트랙](#5-longshort-듀얼-트랙)
6. [장애 대응](#6-장애-대응)
7. [환경변수 설정](#7-환경변수-설정)
8. [일일 점검 체크리스트](#8-일일-점검-체크리스트)

---

## 1. Docker 운영 명령어

### 컨테이너 시작/중지
```bash
# 시작 (권장: ops 스크립트 사용)
./scripts/ops_start.sh

# 상태 확인
./scripts/ops_status.sh

# 정지 (안전)
./scripts/ops_stop.sh

# 강제 정지
./scripts/ops_stop.sh --force
```

### 직접 Docker 명령어
```bash
# 컨테이너 상태 확인
sudo docker ps | grep coinet

# 컨테이너 재시작
sudo docker restart coinet

# 컨테이너 중지
sudo docker stop coinet

# 컨테이너 삭제 후 재시작
sudo docker rm -f coinet
sudo docker run -d --name coinet \
  --env-file .env \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/logs:/app/logs \
  coinet
```

### 이미지 빌드
```bash
# 일반 빌드
docker build -t coinet .

# 네트워크 문제 시 (NAS 환경)
sudo docker build --network=host -t coinet .

# 캐시 없이 빌드
sudo docker build --no-cache -t coinet .
```

---

## 2. 로그 확인 및 분석

### 기본 로그 명령어
```bash
# 실시간 로그 (전체)
sudo docker logs -f coinet

# 최근 100줄
sudo docker logs --tail 100 coinet

# 최근 500줄 + 에러만
sudo docker logs --tail 500 coinet 2>&1 | grep -E "ERROR|WARN|FATAL"

# 타임스탬프 포함
sudo docker logs --tail 100 -t coinet
```

### 특정 패턴 검색
```bash
# SHORT 관련 로그
sudo docker logs coinet 2>&1 | grep "\[SHORT"

# LONG 관련 로그
sudo docker logs coinet 2>&1 | grep "\[LONG"

# 상태 변경 로그
sudo docker logs coinet 2>&1 | grep -E "\[SHORT_STATE\]|\[LONG_STATE\]"

# 매매 체결 로그
sudo docker logs coinet 2>&1 | grep -E "BUY|SELL|EXECUTED"

# 정합성 체크 로그
sudo docker logs coinet 2>&1 | grep "reconcile"

# AI 분석 로그
sudo docker logs coinet 2>&1 | grep -E "\[AI\]|\[GEMINI\]"
```

### 시간대별 필터링
```bash
# 오늘 로그만 (시간 포맷에 따라 조정)
sudo docker logs coinet 2>&1 | grep "$(date +%Y-%m-%d)"

# 최근 1시간 이내 에러
sudo docker logs --since 1h coinet 2>&1 | grep ERROR
```

### 로그 파일 직접 접근
```bash
# 로그 디렉토리 확인
ls -la logs/

# 거래 로그
cat logs/trading.log | tail -100

# 에러 로그
cat logs/error.log | tail -50

# 일별 리포트
ls logs/reports/
cat logs/reports/*/daily_*.md
```

---

## 3. 포지션 상태 관리

### 상태 파일 확인
```bash
# SHORT 포지션 상태
cat data/short_position_state.json

# LONG 포지션 상태
cat data/long_position_state.json

# 포지션 히스토리 (최근 5건)
cat data/position_history.json | jq '.records[-5:]'

# JSON 포맷팅 (jq 필요)
cat data/short_position_state.json | jq .
```

### 포지션 상태 필드 설명
```json
{
  "version": 2,
  "status": "OPEN",        // OPEN, CLOSING, (삭제 시 CLOSED)
  "symbol": "KRW-BTC",
  "entry_price": 130000000,
  "quantity": 0.0001,
  "entry_time": "2026-01-29T10:00:00",
  "exit_reason": null,     // CLOSING 시 설정됨
  "trailing_active": false,
  "entry_reason": "rule_based_entry"
}
```

### 거래소 실제 잔고 확인
```bash
# 전체 보유 자산
sudo docker exec coinet python -c "
from src.trader import Trader
t = Trader()
print(t.get_holdings())
"

# 특정 심볼 잔고
sudo docker exec coinet python -c "
from src.trader import Trader
t = Trader()
holdings = t.get_holdings()
for h in holdings:
    if 'BTC' in h.get('currency', ''):
        print(h)
"
```

### 상태 파일 정리 (주의!)
```bash
# 실제 잔고가 0인 경우에만 실행!
# 반드시 거래소 잔고 먼저 확인할 것

# SHORT 상태 초기화
rm data/short_position_state.json
sudo docker restart coinet

# LONG 상태 초기화
rm data/long_position_state.json
sudo docker restart coinet
```

---

## 4. 포지션 히스토리 (P1-608)

### 히스토리 파일 구조
```bash
# 파일 위치
cat data/position_history.json

# 레코드 수 확인
cat data/position_history.json | jq '.count'

# 마지막 업데이트 시간
cat data/position_history.json | jq '.last_update'
```

### 히스토리 레코드 스키마
```json
{
  "track": "SHORT",           // SHORT 또는 LONG
  "symbol": "KRW-ETH",
  "entry_price": 4500000,
  "exit_price": 4600000,
  "quantity": 0.001,
  "entry_time": "2026-01-27T10:00:00",
  "exit_time": "2026-01-27T14:30:00",
  "exit_reason": "take_profit",
  "pnl_pct": 2.22,            // 손익률 (%)
  "entry_reason": "rule_based"
}
```

### 히스토리 조회 명령어
```bash
# 최근 10건
cat data/position_history.json | jq '.records[-10:]'

# SHORT 트랙만
cat data/position_history.json | jq '[.records[] | select(.track=="SHORT")][-5:]'

# LONG 트랙만
cat data/position_history.json | jq '[.records[] | select(.track=="LONG")][-5:]'

# 수익 거래만
cat data/position_history.json | jq '[.records[] | select(.pnl_pct > 0)][-5:]'

# 손실 거래만
cat data/position_history.json | jq '[.records[] | select(.pnl_pct < 0)][-5:]'

# 청산 사유별 통계
cat data/position_history.json | jq '.records | group_by(.exit_reason) | map({reason: .[0].exit_reason, count: length})'
```

### 상태 라이프사이클 (P1-608)
```
OPEN → set_closing() → CLOSING → close_position() → 히스토리 기록 + 삭제
                         ↓
              (체결 실패 시)
                         ↓
              rollback_closing() → OPEN
```

### CLOSING 상태 복구
```bash
# CLOSING 상태 확인
cat data/short_position_state.json | jq '.status'

# CLOSING 상태일 때 복구 방법:
# 1. 거래소 잔고 확인
# 2. 잔고 있으면 → 컨테이너 재시작 (자동 OPEN 복구)
# 3. 잔고 없으면 → 컨테이너 재시작 (자동 CLOSED 처리)

sudo docker restart coinet
```

---

## 5. LONG/SHORT 듀얼 트랙

### 심볼 분리 확인 (P1-607)
```bash
# LONG 심볼 설정 확인
grep LONG_SYMBOLS .env

# SHORT 스캐너에서 LONG 심볼 제외 로그
sudo docker logs coinet 2>&1 | grep "P1-607"

# 예상 출력:
# [SHORT_SCANNER][P1-607] LONG 심볼 제외: ['KRW-BTC', 'KRW-ETH']
```

### 트랙별 상태 확인
```bash
# LONG 트랙 상태
echo "=== LONG ===" && cat data/long_position_state.json 2>/dev/null || echo "포지션 없음"

# SHORT 트랙 상태
echo "=== SHORT ===" && cat data/short_position_state.json 2>/dev/null || echo "포지션 없음"

# 양쪽 동시 확인
echo "=== LONG ===" && cat data/long_position_state.json 2>/dev/null | jq '{symbol, status, quantity}' || echo "없음"
echo "=== SHORT ===" && cat data/short_position_state.json 2>/dev/null | jq '{symbol, status, quantity}' || echo "없음"
```

### 트랙별 로그 필터
```bash
# LONG 트랙 로그
sudo docker logs coinet 2>&1 | grep -E "\[LONG|\[LONG_STATE\]|\[LONG_TRACK\]"

# SHORT 트랙 로그
sudo docker logs coinet 2>&1 | grep -E "\[SHORT|\[SHORT_STATE\]|\[SHORT_TRACK\]"

# 스캐너 로그
sudo docker logs coinet 2>&1 | grep "\[SHORT_SCAN"
```

---

## 6. 장애 대응

### 6.1 포지션 정합성 불일치 (MISMATCH_WARN)

**증상:**
```
[SHORT_STATE] reconcile=MISMATCH_WARN reason=state=KRW-BTC qty=0.001 but actual=0
```

**대응:**
```bash
# 1. 실제 잔고 확인
sudo docker exec coinet python -c "from src.trader import Trader; print(Trader().get_holdings())"

# 2. 잔고가 정말 0이면 상태 파일 삭제
rm data/short_position_state.json
sudo docker restart coinet
```

### 6.2 SELL 재시도 실패 (SAFE_HOLD)

**증상:**
```
[SHORT_SELL_RETRY] max_reached -> SAFE_HOLD mode
```

**대응:**
```bash
# 1. 업비트 앱에서 수동 매도

# 2. 상태 파일 삭제 후 재시작
rm data/short_position_state.json
sudo docker restart coinet
```

### 6.3 CLOSING 상태로 멈춤

**증상:**
```
[SHORT_STATE] load ok status=CLOSING symbol=KRW-ETH (매도 시도 중 중단됨 — 복구 필요)
```

**대응:**
```bash
# 컨테이너 재시작 (자동 복구)
sudo docker restart coinet

# 또는 수동 복구:
# 1. 거래소 잔고 확인
# 2. 잔고 있으면 state를 OPEN으로 수정
# 3. 잔고 없으면 state 파일 삭제
```

### 6.4 LIVE 가드 발동

**증상:**
```
[SHORT_GUARD] disabled_in_live reason=SHORT_LIVE_ALLOW not set
```

**대응:**
```bash
echo "SHORT_LIVE_ALLOW=YES" >> .env
sudo docker restart coinet
```

### 6.5 테스트 플래그 LIVE 차단

**증상:**
```
[SHORT_GUARD][FATAL] test_flags_in_live=TEST_NO_GEMINI
```

**대응:**
```bash
# .env에서 테스트 플래그 주석 처리
vi .env

# 아래 항목들 주석 확인:
# TEST_NO_GEMINI=1
# TEST_NO_TELEGRAM=1

sudo docker restart coinet
```

---

## 7. 환경변수 설정

### 필수 설정 (.env)
```bash
# 업비트 API
UPBIT_ACCESS_KEY=your_access_key
UPBIT_SECRET_KEY=your_secret_key

# 운영 모드
DRY_RUN=false

# LONG 트랙
LONG_SYMBOLS=KRW-BTC,KRW-ETH
LONG_TRADE_AMOUNT=50000
LONG_TRACK_ENABLED=true

# SHORT 트랙
SHORT_TRADE_AMOUNT=50000
SHORT_ENGINE_ENABLED=true
SHORT_LIVE_ALLOW=YES
SHORT_EXCLUDE_SYMBOLS=KRW-USDT

# AI
GEMINI_API_KEY=your_gemini_key

# 알림
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

### 환경변수 확인
```bash
# 컨테이너 내 환경변수 확인
sudo docker exec coinet env | grep -E "LONG|SHORT|DRY_RUN"

# .env 파일 확인
cat .env | grep -v "^#" | grep -v "^$"
```

### 설정 변경 후 적용
```bash
# 환경변수 변경 후 반드시 재시작
sudo docker restart coinet

# 또는 삭제 후 재실행
sudo docker rm -f coinet
./scripts/ops_start.sh
```

---

## 8. 일일 점검 체크리스트

```bash
#!/bin/bash
echo "=== Coinet 일일 점검 ==="

echo ""
echo "1. 컨테이너 상태"
sudo docker ps | grep coinet

echo ""
echo "2. 최근 에러"
sudo docker logs --tail 500 coinet 2>&1 | grep -E "ERROR|WARN|FATAL" | tail -10

echo ""
echo "3. LONG 포지션"
cat data/long_position_state.json 2>/dev/null | jq '{symbol, status, quantity, entry_price}' || echo "없음"

echo ""
echo "4. SHORT 포지션"
cat data/short_position_state.json 2>/dev/null | jq '{symbol, status, quantity, entry_price}' || echo "없음"

echo ""
echo "5. 오늘 거래 히스토리"
cat data/position_history.json | jq "[.records[] | select(.exit_time | startswith(\"$(date +%Y-%m-%d)\"))]"

echo ""
echo "6. P1-607 심볼 분리 확인"
sudo docker logs coinet 2>&1 | grep "P1-607" | tail -1

echo ""
echo "=== 점검 완료 ==="
```

---

## 알람별 긴급도

| 알람 | 긴급도 | 조치 |
|------|--------|------|
| MISMATCH_WARN | ⚠️ 중 | 잔고 확인 후 state 정리 |
| SAFE_HOLD | 🔴 상 | 수동 매도 후 state 정리 |
| CLOSING 복구 필요 | ⚠️ 중 | 컨테이너 재시작 |
| LIVE 가드 | 🟡 하 | .env 설정 추가 |
| 테스트 플래그 | 🔴 상 | .env에서 제거 |

---

## 운영 금지 패턴

```bash
# 🚫 절대 금지 (프리플라이트 체크 우회)
./run.sh
./run.sh live
docker run coinet
docker exec coinet python main.py --live

# ✅ 허용된 경로
./scripts/ops_start.sh
./scripts/ops_stop.sh
./scripts/ops_status.sh
```
