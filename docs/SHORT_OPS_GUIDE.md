<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/SHORT_OPS_GUIDE.md -->

# SHORT 엔진 운영 가이드

## 1. 포지션 정합성 불일치 (MISMATCH_WARN)

### 증상
```
[SHORT_STATE] reconcile=MISMATCH_WARN reason=state=KRW-BTC qty=0.001 but actual=0
```
또는 텔레그램 알림:
```
SHORT 포지션 정합성 불일치
state=KRW-BTC qty=0.001 but actual=0
수동 확인 필요
```

### 원인
1. **수동 매도**: 업비트 앱/웹에서 직접 매도하여 잔고가 0이 됨
2. **외부 거래**: 다른 봇이나 수동 거래로 잔고 변동
3. **주문 실패**: 매수 주문이 실패했으나 state만 업데이트됨
4. **재시작 타이밍**: 매도 직후 컨테이너 재시작으로 state 불일치

### 해결 방법

#### (1) 상태 파일 직접 확인
```bash
# NAS에서 실행
cat /volume2/data1/my_project/coinet/data/short_position_state.json
```

#### (2) 상태 파일 삭제 (포지션 없을 때)
```bash
# 실제 잔고가 0인 경우에만!
rm /volume2/data1/my_project/coinet/data/short_position_state.json
sudo docker restart coinet
```

#### (3) 실제 잔고 확인
```bash
sudo docker exec coinet python -c "
from src.trader import Trader
t = Trader()
print(t.get_holdings())
"
```

#### (4) DRY_RUN에서는 자동 정리됨
- DRY_RUN 모드: state 불일치 시 자동으로 CLEARED
- LIVE 모드: 경고만 출력, 수동 확인 필요


---

## 2. SELL 재시도 실패 (SAFE_HOLD)

### 증상
```
[SHORT_SELL_RETRY] max_reached -> SAFE_HOLD mode
```

### 원인
- 네트워크 오류로 SELL 주문 3회 실패
- 업비트 API 장애
- 잔고 부족 (이미 다른 곳에서 매도됨)

### 해결 방법

#### (1) 실제 잔고 확인
```bash
sudo docker exec coinet python -c "
from src.trader import Trader
t = Trader()
print(t.get_holdings())
"
```

#### (2) 수동 매도 후 상태 초기화
1. 업비트 앱에서 직접 매도
2. 상태 파일 삭제:
```bash
rm /volume2/data1/my_project/coinet/data/short_position_state.json
sudo docker restart coinet
```


---

## 3. LIVE 가드 발동

### 증상
```
[SHORT_GUARD] disabled_in_live reason=SHORT_LIVE_ALLOW not set
```

### 원인
- LIVE 모드에서 `SHORT_LIVE_ALLOW=YES` 미설정

### 해결 방법
```bash
# .env에 추가
echo "SHORT_LIVE_ALLOW=YES" >> /volume2/data1/my_project/coinet/.env
sudo docker restart coinet
```


---

## 4. 테스트 플래그 LIVE 차단

### 증상
```
[SHORT_GUARD][FATAL] test_flags_in_live=TEST_NO_GEMINI
[SHORT_GUARD][FATAL] Cannot run LIVE with test flags. Exiting.
```
(즉시 종료됨)

### 원인
- `.env`에 테스트 플래그가 설정된 상태로 LIVE 실행

### 해결 방법
```bash
# .env에서 테스트 플래그 제거/주석 처리
vi /volume2/data1/my_project/coinet/.env

# 아래 항목 주석 처리 확인
# TEST_NO_GEMINI=1
# TEST_NO_TELEGRAM=1
# SHORT_TEST_FORCE_OPEN=1
# SHORT_TEST_FORCE_EXIT=1
# SHORT_TEST_SKIP_RECONCILE=1

sudo docker restart coinet
```


---

## 5. 일반 운영 명령어

### 컨테이너 상태 확인
```bash
sudo docker ps | grep coinet
sudo docker logs --tail 100 coinet
```

### SHORT 설정 확인
```bash
sudo docker logs coinet 2>&1 | grep -E "\[SHORT_CONFIG\]|\[SHORT_PROFILE\]" | tail -5
```

### 현재 포지션 확인
```bash
cat /volume2/data1/my_project/coinet/data/short_position_state.json
```

### 실시간 로그 모니터링
```bash
sudo docker logs -f coinet 2>&1 | grep -E "\[SHORT"
```

### 강제 재시작
```bash
sudo docker restart coinet
```

### 1회 실행 테스트 (DRY_RUN)
```bash
sudo docker exec coinet python main.py --dry-run --once --symbol KRW-BTC
```

### 환경변수 확인
```bash
sudo docker exec coinet env | grep SHORT
```


---

## 6. 긴급 정지

### SHORT 엔진만 정지
```bash
# .env 수정
sed -i 's/SHORT_ENGINE_ENABLED=true/SHORT_ENGINE_ENABLED=false/' /volume2/data1/my_project/coinet/.env
sudo docker restart coinet
```

### 컨테이너 완전 정지
```bash
sudo docker stop coinet
```


---

## 7. 알람별 긴급도

| 알람 | 긴급도 | 조치 |
|------|--------|------|
| MISMATCH_WARN | ⚠️ 중 | 잔고 확인 후 state 정리 |
| SAFE_HOLD | 🔴 상 | 수동 매도 후 state 정리 |
| LIVE 가드 | 🟡 하 | .env 설정 추가 |
| 테스트 플래그 | 🔴 상 | .env에서 제거 |


---

## 8. LIVE 전환 3단계 (P1-582)

### 1단계: DRY 스모크 (비용 0원)
```bash
cd /volume2/data1/my_project/coinet
sudo TEST_NO_GEMINI=1 TEST_NO_TELEGRAM=1 MODE=DRY_RUN ./scripts/run_ops_smoke.sh
```
- 모든 체크 PASS 확인

### 2단계: LIVE once (1회 실행)
```bash
sudo ./scripts/run_live_once_check.sh KRW-BTC
```
- 가드 검사 자동 수행
- TEST 플래그, LIVE 가드, Upbit 키 확인
- 확인 프롬프트 후 실행

### 3단계: LIVE loop (무한 루프)
```bash
sudo ./scripts/run_live_loop.sh KRW-BTC
```
- 표준 로그 파일 생성: `logs/live/live_loop_YYYYMMDD_HHMMSS_KRW-BTC.log`
- 종료: Ctrl+C

### 주의사항
- 반드시 1→2→3 순서로 진행
- 2단계에서 문제 발생 시 3단계 진행 금지
- LIVE 실행 전 `.env`에 `SHORT_LIVE_ALLOW=YES` 필수


---

## 9. 일일 점검 체크리스트

```bash
# 1. 컨테이너 상태
sudo docker ps | grep coinet

# 2. 최근 에러 확인
sudo docker logs --tail 500 coinet 2>&1 | grep -E "ERROR|WARN|FATAL"

# 3. 포지션 상태
cat /volume2/data1/my_project/coinet/data/short_position_state.json 2>/dev/null || echo "포지션 없음"

# 4. 실제 잔고 확인
sudo docker exec coinet python -c "from src.trader import Trader; print(Trader().get_holdings())"

# 5. SHORT 설정 확인
sudo docker logs coinet 2>&1 | grep "\[SHORT_CONFIG\]" | tail -1
```
