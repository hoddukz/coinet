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

## 5. 운영 명령어 (P1-588 표준)

### 공식 운영 인터페이스
```bash
# 시작 (프리플라이트 체크 포함)
./scripts/ops_start.sh

# 상태 확인 (1줄 요약)
./scripts/ops_status.sh

# 정지 (상태 요약 출력 후 안전 종료)
./scripts/ops_stop.sh
./scripts/ops_stop.sh --force  # SIGKILL 필요 시
```

### 출력 포맷 (통일)
```
[OPS_STATUS] mode=LIVE short=ON profile=standard symbol=KRW-BTC pos=OPEN uptime=1h30m
```

### 보조 명령어
```bash
# 최근 로그 확인
sudo docker logs --tail 100 coinet

# SHORT 설정 확인
sudo docker logs coinet 2>&1 | grep -E "\[SHORT_CONFIG\]|\[SHORT_PROFILE\]" | tail -5

# 현재 포지션 확인
cat /volume2/data1/my_project/coinet/data/short_position_state.json

# 실시간 로그 모니터링
sudo docker logs -f coinet 2>&1 | grep -E "\[SHORT"

# 환경변수 확인
sudo docker exec coinet env | grep SHORT
```


---

## 6. 긴급 정지

### 표준 정지 (권장)
```bash
./scripts/ops_stop.sh
# → 상태 요약 출력 → CYCLE_SUMMARY 표시 → 포지션 경고 → SIGTERM
```

### 강제 정지
```bash
./scripts/ops_stop.sh --force
# → SIGTERM 실패 시 SIGKILL
```

### SHORT 엔진만 비활성화 (컨테이너 유지)
```bash
# .env 수정
sed -i 's/SHORT_ENGINE_ENABLED=true/SHORT_ENGINE_ENABLED=false/' /volume2/data1/my_project/coinet/.env
sudo docker restart coinet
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

## 8. LIVE 전환 (P1-587/588 표준)

### .env 설정
```bash
# 필수 설정
DRY_RUN=false
SHORT_ENGINE_ENABLED=true
SHORT_LIVE_ALLOW=YES

# 테스트 플래그 전부 주석 처리 확인
# TEST_NO_GEMINI=1  ← 주석 상태여야 함
# TEST_NO_TELEGRAM=1
# SHORT_TEST_FORCE_OPEN=1
# SHORT_TEST_FORCE_EXIT=1
# SHORT_TEST_SKIP_RECONCILE=1
```

### 시작 (단일 명령)
```bash
./scripts/ops_start.sh
```

#### ops_start.sh 자동 체크 항목
1. .env 파일 존재
2. 테스트 플래그 차단
3. LIVE 보호 가드 (SHORT_LIVE_ALLOW=YES)
4. Upbit API 키 설정
5. 유령 포지션 체크
6. 확인 프롬프트

### 주의사항
- ops_start.sh가 프리플라이트 체크를 모두 수행
- 체크 실패 시 시작 불가 (안전)
- LIVE 관련 가드는 ops_start에만 존재


---

## 9. 일일 점검 체크리스트

```bash
# 1. 상태 요약 (1줄)
./scripts/ops_status.sh

# 2. 최근 에러 확인
sudo docker logs --tail 500 coinet 2>&1 | grep -E "ERROR|WARN|FATAL"

# 3. 포지션 상태
cat /volume2/data1/my_project/coinet/data/short_position_state.json 2>/dev/null || echo "포지션 없음"

# 4. 실제 잔고 확인
sudo docker exec coinet python -c "from src.trader import Trader; print(Trader().get_holdings())"

# 5. SHORT 설정 확인
sudo docker logs coinet 2>&1 | grep "\[SHORT_CONFIG\]" | tail -1
```


---

## 10. 운영 금지 패턴 (P1-589)

아래 명령어는 프리플라이트 체크를 우회하므로 **운영 중 절대 금지**:

```bash
# 🚫 절대 금지
./run.sh                          # OPS_CONTEXT 가드로 차단됨
./run.sh dry
./run.sh live
docker run coinet                 # OPS_LAUNCHED 없음
docker exec coinet python main.py --live  # OPS_LAUNCHED 가드로 차단됨
```

### 허용된 유일한 경로
```bash
# ✅ 운영 시작
./scripts/ops_start.sh

# ✅ 운영 중지
./scripts/ops_stop.sh

# ✅ 상태 확인
./scripts/ops_status.sh
```

### 가드 동작 원리
1. `run.sh` 직접 실행 → `OPS_CONTEXT != DEV` → 즉시 차단
2. `ops_start.sh` → `export OPS_CONTEXT=DEV` → `run.sh` 실행 허용
3. `run.sh` → `docker run -e OPS_LAUNCHED=1` → `main.py` 가드 통과
4. `docker exec python main.py --live` → `OPS_LAUNCHED` 없음 → 차단
