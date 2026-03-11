# [CLEANUP-MASTER-R01-00] Coinet 복잡도 제거 + 실전 배포 로드맵

**작업명:** CLEANUP (복잡도 제거 + 실전 배포)
**리비전:** R01-00
**작성일:** 2026-03-10
**배경:** Phase 1~5 병렬 테스트 + post7-fixes 브랜치 안정화 완료 이후,
검증되지 않은 기능들을 제거하고 코드베이스를 단순화하여 실전 배포까지 진행하는 전체 로드맵.
**목표:** 전체 코드에서 **40% 이상 제거**, 핵심 4개 트랙(SCANNER / SHORT / LONG / GENERAL) 명확화

---

## ⚠️ 최우선 원칙 (Claude Code 필독)

1. **제거 작업이 기본이다.** 이 로드맵의 모든 작업은 새 기능 추가가 아닌 기존 코드 제거/단순화다.
   - 작업 중 "이것도 개선하면 어떨까" 라는 판단이 생기면 → **하지 말고 WORKLOG에 기록만**
2. **범위를 절대 넘지 않는다.** 각 Phase/Task의 `적용 범위 - 제외` 항목은 건드리지 않는다.
3. **DRY_RUN 테스트가 필수다.** 각 Task 완료 후 반드시 DRY_RUN 컨테이너로 최소 1일 관찰.
4. **short_track.py를 건드리는 작업들은 절대 병렬 처리 안 한다.** 순차 처리만.
5. **P2-REFACTOR(AppConfig/PositionService 등)는 이 로드맵과 무관하다.** 혼동 금지.

---

## 현재 상태 (2026-03-10 기준)

```
브랜치: post7-fixes (origin과 동기화됨)
커밋: 46e93cc (코드리뷰 5건 반영)

완료된 작업:
- POST-1~3, POST-5~9: 완료
- CC-1, CC-2, NOW-1~4: 완료
- POST-7 (LONG 전략 재설계): 구현 완료, DRY_RUN 테스트 중 (~3/12)

진행 중:
- coinet-post7: rule 모드, DRY_RUN 관찰 중
- Phase 4 판정 대기: 3/11
- Phase 5 판정 대기: 3/13
- 목표 main merge: 3/14
```

---

## 전체 일정 요약

| Phase | 기간 | 내용 | 병렬 여부 |
|-------|------|------|-----------|
| **0 (완료 대기)** | ~3/14 | Phase 4/5 판정 + post7-fixes → main merge | - |
| **2-A** | 3/14~3/17 | 독립 파일 제거 (병렬 가능) | ✅ 2브랜치 동시 |
| **2-B** | 3/17~3/28 | short_track.py 순차 제거 (5단계) | ❌ 순차만 |
| **2-C** | 3/28~4/7 | trader.py 정리 + main.py 분리 | ❌ 순차 |
| **3** | 4/7~4/21 | LONG 트랙 실제 작동 검증 | - |
| **4** | 4/21~ | NAS 실전 배포 준비 | - |

---

## Phase 0: 마무리 대기 (이미 진행 중)

### 체크리스트
- [ ] Phase 4 판정 (3/11)
- [ ] POST-7 DRY_RUN 결과 확인 (3/12): LONG 200MA 조건 실제 충족 여부
- [ ] Phase 5 판정 (3/13)
- [ ] WORKLOG.md 로컬 최신 버전 git push
- [ ] **post7-fixes → main merge (3/14)**

### merge 전 확인사항
```bash
# 1) 컨테이너 안전 확인
docker ps | grep coinet

# 2) git 상태
cd /Users/mcp/coinet-test/coinet-post7
git log --oneline -5
git diff origin/main..HEAD --name-only

# 3) main merge
git checkout main
git merge post7-fixes
git push origin main
```

---

## Phase 2-A: 독립 파일 제거 (병렬 처리 가능)

> short_track.py를 **건드리지 않는** 작업들. 두 브랜치 동시에 진행하고 각각 DRY_RUN 후 merge.

---

### Task 2-A-1: 독립 모듈 제거

**브랜치:** `cleanup/independent-modules`
**예상 제거량:** ~1,100줄
**short_track.py 수정 여부:** ❌ 없음

#### 제거 대상

**1. `src/backtester.py` (567줄) — 전면 삭제**
- 이유: main.py에서 임포트하거나 호출하는 곳 없음. 독립 스크립트로만 사용됨.
- 확인: `grep -rn "backtester\|Backtester" src/ main.py`
- 결과: `src/backtester.py`, `src/orders/__init__.py`, `src/orders/conditional_engine.py` 3개 파일에만 존재
- 조치: 파일 삭제

**2. `src/orders/` 디렉토리 전체 삭제**
- 포함 파일:
  - `src/orders/__init__.py`
  - `src/orders/pending_orders.py`
  - `src/orders/conditional_engine.py`
- 이유: P1-610 Phase5로 구현됐으나 main.py에 통합된 적 없음. 미사용 dead code.
- 확인: `grep -rn "pending_orders\|conditional_engine\|PendingOrderManager\|ConditionalOrderEngine" src/ main.py`
- 조치: `src/orders/` 전체 삭제

**3. `src/news_filter.py` — `_analyze_simple()` 수동테스트 전용 격하 (CC-3)**
- 이유: AI 배치 분석(CC-1)으로 교체 완료됐으나 `_analyze_simple()`이 여전히 코드에 존재.
  운영 중 실수로 호출될 경우 의도치 않은 동작 가능.
- 조치:
  ```python
  # 기존 def _analyze_simple(self, ...):
  # 함수 본문 첫 줄에 추가:
  # ⚠️ 수동 테스트 전용 — 운영 사이클에서 절대 호출 금지
  import warnings
  warnings.warn("_analyze_simple() is for manual testing only", RuntimeWarning, stacklevel=2)
  ```
- 주의: 함수 삭제가 아닌 경고 추가만. 삭제하면 기존 테스트 스크립트 깨질 수 있음.

#### 완료 조건
```bash
# 아래가 모두 "검색 결과 없음"이어야 함
grep -rn "from src.backtester\|import backtester" src/ main.py
grep -rn "from src.orders\|import pending_orders\|import conditional_engine" src/ main.py

# backtester.py, orders/ 없어야 함
ls src/backtester.py 2>&1  # "No such file"
ls src/orders/ 2>&1        # "No such file"

# news_filter.py에 경고 있어야 함
grep "_analyze_simple" src/news_filter.py  # warnings.warn 포함되어야 함
```

#### DRY_RUN 검증
```bash
# 컨테이너 재시작 후 로그에서 import 에러 없는지 확인
docker logs coinet-cleanup-2a 2>&1 | grep -i "error\|import\|ModuleNotFound" | head -20

# 정상 사이클 최소 3회 확인
docker logs coinet-cleanup-2a 2>&1 | grep "CYCLE" | tail -10
```

#### 금지 사항
- `src/orders/` 파일들을 "나중에 쓸 수도 있으니" main.py에 통합하는 행위 금지
- `_analyze_simple()` 삭제 금지 (경고 추가만)
- 이 브랜치에서 short_track.py, long_track.py, short_cycle.py 수정 금지

---

### Task 2-A-2: POST-10 GENERAL 트랙 리팩토링

**브랜치:** `cleanup/general-track`
**예상 작업량:** ~200줄 제거, ~50줄 이동
**short_track.py 수정 여부:** ❌ 없음
**건드리는 파일:** `general_cycle.py`, `short_cycle.py`, `main.py`

#### 배경
GENERAL 트랙의 기존 BUY/SELL 핸들러는 SHORT 트랙과 역할이 겹치는 dead code다.
WORKLOG에 명시된 대로: "뉴스필터/사이클요약/일일요약은 유지, BUY/SELL 핸들러 제거"

#### 현재 구조 (변경 전)
```
main.py
  └── run_trading_cycle()
        ├── LONG 트랙
        ├── SHORT 트랙
        └── GENERAL 트랙 (general_cycle.py 호출)
              ├── AI BUY/SELL 판단 ← 제거 대상
              ├── 뉴스 필터 ← 유지
              ├── 사이클 요약 출력 ← 유지
              └── 일일 요약 ← 유지

short_cycle.py
  └── run_short_cycle()
        ├── ...
        └── 진입 직전 4h 캔들 가드 체크 ← 현재 general_cycle.py에 있음, 이동 필요
```

#### 구현 요구사항

**R1: 4H 캔들 진입 가드 이동 (short_cycle.py로)**

현재 위치 파악:
```bash
grep -n "4h\|4H\|candle\|entry_guard\|can_enter_trade\|entry_state" src/cycle/general_cycle.py
grep -n "4h\|4H\|candle\|entry_guard\|can_enter_trade\|entry_state" src/cycle/short_cycle.py
```

이동 원칙:
- `general_cycle.py`에서 4H 캔들 가드 관련 코드를 찾아 `short_cycle.py`의 진입 시도 직전으로 이동
- `short_cycle.py`에서 SHORT 진입 시도 전 `can_enter_trade()` 또는 동등한 체크가 반드시 수행되어야 함
- 이동 후 `general_cycle.py`에서 해당 코드 제거

**R2: GENERAL BUY/SELL 핸들러 제거**

제거 대상 패턴:
```python
# general_cycle.py에서 아래 패턴 찾아 제거
# - AI decision이 BUY/SELL일 때 주문 실행하는 블록
# - multi_position에 포지션 추가하는 블록
# - order_executor.execute_buy() 또는 execute_sell() 호출 블록
```

확인:
```bash
grep -n "execute_buy\|execute_sell\|BUY\|SELL" src/cycle/general_cycle.py
```

제거 후 `general_cycle.py`가 남겨야 할 것:
- 뉴스 필터 호출
- 사이클 요약 로그 출력
- 일일 요약/리포트 (시간 기반 트리거)
- HOLD 결과 로깅

**R3: main.py에서 GENERAL 트랙 호출 단순화**

`general_cycle.py`가 더 이상 매수/매도를 하지 않으므로,
`main.py`에서 GENERAL 결과로 포지션 처리하는 코드가 있다면 제거.

#### 완료 조건
```bash
# general_cycle.py에서 주문 실행 없어야 함
grep "execute_buy\|execute_sell" src/cycle/general_cycle.py
# → 결과 없어야 함

# short_cycle.py에 4h 가드 있어야 함
grep "can_enter_trade\|entry_state\|4h\|4H" src/cycle/short_cycle.py
# → 결과 있어야 함

# DRY_RUN에서 GENERAL 트랙이 뉴스/요약만 출력하는지 확인
docker logs coinet-cleanup-2b 2>&1 | grep "GENERAL" | tail -20
```

#### 주의사항
- 뉴스 필터 로직(AI 분석, fail-open 폴백) 건드리지 말 것
- 일일 요약 스케줄러(시간 기반 트리거) 건드리지 말 것
- main.py의 다른 부분(LONG/SHORT 처리) 건드리지 말 것

---

### Phase 2-A DRY_RUN 방법

두 브랜치를 **각각 별도 컨테이너**로 테스트:

```bash
# 브랜치 1 테스트
cd /Users/mcp/coinet-test
git worktree add coinet-cleanup-2a cleanup/independent-modules
cd coinet-cleanup-2a
docker build -t coinet-cleanup-2a .
docker run -d --name coinet-cleanup-2a \
  --env-file envs/phase1.env \
  -e DRY_RUN=true \
  coinet-cleanup-2a

# 브랜치 2 테스트 (동시에)
git worktree add coinet-cleanup-2b cleanup/general-track
cd coinet-cleanup-2b
docker build -t coinet-cleanup-2b .
docker run -d --name coinet-cleanup-2b \
  --env-file envs/phase1.env \
  -e DRY_RUN=true \
  coinet-cleanup-2b
```

**판정 기준 (최소 1일 관찰 후):**
- CRITICAL 로그 없음
- import 에러 없음
- ModuleNotFoundError 없음
- 정상 사이클 진행 확인

**두 브랜치 모두 통과 시 순서대로 main merge:**
```bash
git checkout main
git merge cleanup/independent-modules
git merge cleanup/general-track
git push origin main
```

---

## Phase 2-B: short_track.py 순차 제거

> **핵심 규칙: 절대 병렬 처리 안 함. 하나 완료 후 다음 진행.**
> 각 단계는 이전 단계 위에 쌓이는 누적 브랜치 방식.

현재 `short_track.py` = **1,596줄**. 목표: ~700줄 수준으로 감소.

---

### Task 2-B-1: Dynamic Regime 제거

**브랜치:** `cleanup/short-b1-dynamic-regime`
**제거 대상 파일:** `src/analysis/volatility_regime.py` (436줄) — 전면 삭제
**건드리는 파일:** `short_track.py`, `long_track.py`, `trading_prompt.py`, `volatility_regime.py`
**예상 제거량:** ~500줄 (volatility_regime.py 436줄 + 각 파일 참조 코드)

#### 제거 전 현황 파악

```bash
# volatility_regime.py 참조 위치 전수 조사
grep -rn "volatility_regime\|VolatilityRegime\|DynamicRegime\|dynamic_regime\|get_volatility_regime\|regime_type" \
  src/ main.py --include="*.py"
```

예상 결과:
- `src/analysis/volatility_regime.py` — 정의 파일 (삭제)
- `src/strategies/short_track.py` — import + 호출
- `src/strategies/long_track.py` — import + 호출
- `src/prompts/trading_prompt.py` — 프롬프트에 regime 정보 포함

#### 구현 요구사항

**R1: `src/analysis/volatility_regime.py` 삭제**

**R2: `src/strategies/short_track.py` 에서 regime 관련 코드 제거**
- `from src.analysis.volatility_regime import ...` import 제거
- `get_volatility_regime()` 호출 제거
- regime 결과를 조건으로 사용하는 모든 if/else 블록 제거
- regime을 AI 프롬프트에 전달하는 코드 제거
- ⚠️ regime 제거 후 해당 조건 블록의 **기본 동작이 유지**되어야 함
  - "AGGRESSIVE 모드에서만 진입" 같은 조건이 있다면 → 조건 제거하고 항상 진입 가능으로 변경
  - "DEFENSIVE 모드에서는 tp 축소" 같은 조건이 있다면 → 조건 제거하고 기본값 사용

**R3: `src/strategies/long_track.py` 에서 regime 관련 코드 제거 (동일 패턴)**

**R4: `src/prompts/trading_prompt.py` 에서 regime 정보 전달 코드 제거**
- 프롬프트 내 "현재 변동성 레짐: {regime}" 같은 부분 제거

#### 완료 조건
```bash
# 아래 모두 결과 없어야 함
grep -rn "volatility_regime\|VolatilityRegime\|dynamic_regime\|DynamicRegime" src/ main.py
ls src/analysis/volatility_regime.py 2>&1  # "No such file"

# DRY_RUN 사이클 정상
docker logs coinet-cleanup-b1 2>&1 | grep -E "CRITICAL|ImportError|NameError" | head -10
# → 결과 없어야 함
```

#### 금지 사항
- regime 제거하면서 "그러면 이 부분은 어떤 값으로 대체할까" 고민해서 새 로직 추가 금지
- short_track.py 외의 다른 로직(BREAKEVEN, TRAILING, TP 계산 등) 건드리지 말 것
- long_track.py의 진입 조건(RSI, BB, MA) 건드리지 말 것

---

### Task 2-B-2: Phase 3C 필터 제거

**브랜치:** `cleanup/short-b2-phase3c` (2-B-1 위에 쌓음)
**건드리는 파일:** `short_track.py` 위주
**예상 제거량:** ~200줄

#### 사전 조사
```bash
grep -n "phase3c\|Phase3C\|PHASE3C\|rsi_slope\|rsi_prev\|rsi_reversal\|tolerance\|RSI_REVERSAL\|entry_filter" \
  src/strategies/short_track.py src/cycle/short_cycle.py main.py
```

#### Phase 3C 정의
RSI 상승 전환 필터: `curr_rsi > prev_rsi` 조건만 진입 허용 (tolerance=0 기준).
WORKLOG 2026-02-02 기록에서 Phase 3B로 도입됨.

#### 구현 요구사항
**R1:** short_track.py의 `should_enter()` 또는 진입 조건에서 "RSI 이전 대비 상승 체크" 블록 제거
- RSI 방향 체크 없이 RSI 값 자체(≤35)만 보는 방식으로 단순화
- `rsi_slope`, `prev_rsi`, `rsi_reversal` 관련 변수/필드 제거

**R2:** 관련 환경변수 `SHORT_RSI_REVERSAL_TOLERANCE` 등이 있다면 제거

#### 완료 조건
```bash
# 아래 결과 없어야 함
grep -n "rsi_reversal\|rsi_slope\|prev_rsi\|RSI_REVERSAL" src/strategies/short_track.py
# SHORT 진입 조건이 단순히 rsi <= threshold 인지 확인
grep -n "should_enter\|rsi" src/strategies/short_track.py | head -30
```

---

### Task 2-B-3: SHORT 프로파일 3종 제거

**브랜치:** `cleanup/short-b3-profiles` (2-B-2 위에 쌓음)
**건드리는 파일:** `short_track.py` 위주
**예상 제거량:** ~100줄

#### 사전 조사
```bash
grep -n "profile\|PROFILE\|AGGRESSIVE\|DEFENSIVE\|BALANCED\|SHORT_PROFILE" \
  src/strategies/short_track.py src/cycle/short_cycle.py main.py envs/phase1.env
```

#### 구현 요구사항
SHORT 트랙에 AGGRESSIVE/BALANCED/DEFENSIVE 같은 프로파일 스위치가 있다면 모두 제거.
단일 파라미터 세트(환경변수 직접 참조)로 단순화.

- 프로파일 선택 로직 제거
- 프로파일별 TP/SL 오버라이드 로직 제거
- `SHORT_PROFILE` 환경변수 참조 제거

**주의:** 환경변수 직접 참조(`SHORT_TP_PCT`, `SHORT_SL_PCT` 등)는 유지.

---

### Task 2-B-4: TIMEOUT 분류 (BAD_ENTRY/PARTIAL/MISS) 제거

**브랜치:** `cleanup/short-b4-timeout-class` (2-B-3 위에 쌓음)
**건드리는 파일:** `short_track.py`, `src/analysis/timeout_analyzer.py`, `src/analysis/market_regime.py`
**예상 제거량:** ~150줄

#### 사전 조사
```bash
grep -rn "BAD_ENTRY\|MISS_BY_TIME\|PARTIAL_SUCCESS\|timeout_class\|TimeoutClass\|timeout_analyzer" \
  src/ main.py --include="*.py" -l
```

#### 구현 요구사항
TIMEOUT 분류는 Phase 4 데이터 분석용으로 설계됐으나 실제 매매 로직에 영향을 주지 않음.
데이터 수집/분류 코드는 복잡도만 추가.

**R1:** `short_track.py`에서 TIMEOUT 청산 시 BAD_ENTRY/PARTIAL/MISS 분류 코드 제거
- TIMEOUT은 단순히 TIMEOUT으로만 기록. 세분류 없음.
- `position_history.json` 기록 시 `exit_reason: "timeout"` 단순화

**R2:** `src/analysis/timeout_analyzer.py` 전면 삭제
- 확인: `grep -rn "timeout_analyzer\|TimeoutAnalyzer" src/ main.py`
- 호출부 없으면 바로 삭제

**R3:** `src/analysis/market_regime.py` — 삭제 또는 단순화
- TIMEOUT 분류에 의존하는 코드 있으면 제거
- 파일 자체가 TIMEOUT 분석 전용이라면 삭제

**주의:** `exit_reason: "timeout"` 자체는 유지. 분류 세분화만 제거.

---

### Task 2-B-5: DEFENSE/ATTACK 레짐 스위치 제거

**브랜치:** `cleanup/short-b5-regime-switch` (2-B-4 위에 쌓음)
**건드리는 파일:** `short_track.py`, `src/state/market_regime_state.py`
**예상 제거량:** ~100줄

#### 사전 조사
```bash
grep -rn "DEFENSE\|ATTACK\|regime_switch\|RegimeSwitch\|attack_mode\|defense_mode\|market_regime_state" \
  src/ main.py --include="*.py"
```

#### 구현 요구사항
시장 레짐(공격/방어 모드)에 따라 가드레일이나 포지션 사이즈를 동적 변경하는 로직 제거.
모든 설정은 환경변수 고정값으로만 동작.

**R1:** `short_track.py`에서 regime 기반 동적 파라미터 조정 코드 제거
**R2:** `src/state/market_regime_state.py` 삭제 (호출부 없으면)
**R3:** `main.py`에서 market_regime_state 초기화/업데이트 코드 제거

#### 2-B 전체 완료 후 검증
```bash
# short_track.py 줄 수 확인
wc -l src/strategies/short_track.py
# 목표: 700줄 이하

# 전체 src 줄 수
find src/ -name "*.py" | xargs wc -l | tail -1
# 목표: 15,000줄 이하 (기존 23,440줄에서 35% 감소)
```

---

## Phase 2-C: 큰 파일 정리

### Task 2-C-1: trader.py 역할 정리

**브랜치:** `cleanup/trader-cleanup`
**현재:** `src/trader.py` 1,640줄
**예상 제거량:** ~600줄

#### 배경
`trader.py`는 Upbit API 래퍼지만 다음이 혼재해 있음:
- 실제 주문 실행 (유지)
- DRY_RUN 분기 로직 (정리)
- CLOSING 상태 관련 복잡한 로직 (단순화)
- P1-610 Phase5용 지정가 주문 (`execute_limit_buy/sell`) — 미사용이므로 제거

#### 구현 요구사항

**R1:** 지정가 주문 관련 미사용 메서드 제거
```bash
# 확인
grep -rn "execute_limit_buy\|execute_limit_sell\|cancel_order\|get_order_status\|get_open_orders" \
  src/ main.py --include="*.py" | grep -v "trader.py"
# → 결과 없으면 trader.py에서 해당 메서드 삭제
```

**R2:** `LimitOrderResult`, `OrderStatusResult`, `OrderState` 데이터클래스 제거 (미사용 확인 후)

**R3:** DRY_RUN 분기를 단순화
- 기존: `if DRY_RUN: ... else: 실제 주문`이 메서드마다 중복
- 목표: DRY_RUN 처리를 한 곳에서만 (가능하면)

**R4:** 사용되지 않는 `get_holdings()` 오버로드나 deprecated 경로 정리

#### 주의
- 현재 실제로 사용 중인 메서드는 절대 건드리지 말 것
- 각 메서드 제거 전 반드시 `grep -rn "메서드명" src/ main.py`로 호출부 확인

---

### Task 2-C-2: main.py 분리

**브랜치:** `cleanup/main-split`
**현재:** `main.py` 1,855줄
**목표:** ~800줄
**전제 조건:** POST-10 (Task 2-A-2) 완료 후에만 진행

#### WORKLOG에 명시된 분리 계획
```
select_trading_symbol() (~270줄) → src/cycle/symbol_selector.py
4H 캔들 + 엔트리 상태 관리 (~200줄) → src/state/entry_state.py
check_position_sync() (~200줄) → src/state/position_sync.py
run_trading_cycle() (~330줄) → src/cycle/trading_cycle.py
```

#### 구현 요구사항

**R1: 분리 전 의존성 전수 파악**
```bash
# main.py 내에서 모듈 변수 공유 패턴 파악
grep -n "_last_scan\|_cycle_summary\|_pinned_symbol\|global " main.py | head -30
```

**R2: `select_trading_symbol()` 분리**
- `main.py`의 함수를 `src/cycle/symbol_selector.py`로 이동
- 내부에서 사용하는 상태 변수들을 파라미터 또는 클래스 필드로 명시화
- `main.py`에서는 `from src.cycle.symbol_selector import select_trading_symbol` 로 대체

**R3: `check_position_sync()` 분리**
- `src/state/position_sync.py`로 이동
- `main.py`에서 import해서 호출

**R4: 4H 캔들 + 엔트리 상태 관리 분리**
- entry_state.json을 읽고 쓰는 로직
- `src/state/entry_state_manager.py` (기존 파일 있으면 통합)

**R5: `run_trading_cycle()` 분리 — 마지막에 진행**
- 내부 중첩 함수(`_print_cycle_summary` 등)가 있으면 먼저 분리
- 가장 복잡하므로 R2~R4 완료 후 진행

#### 완료 조건
```bash
wc -l main.py
# 목표: 800줄 이하

# 분리된 파일들 존재 확인
ls src/cycle/symbol_selector.py
ls src/state/position_sync.py
ls src/cycle/trading_cycle.py

# DRY_RUN 정상 동작
docker logs coinet-cleanup-main 2>&1 | grep "CRITICAL\|ImportError\|AttributeError" | head -10
```

---

## Phase 3: LONG 트랙 실제 작동 검증

### 배경
POST-7에서 LONG 전략이 재설계되고 코드 구현은 완료됐으나,
**200MA 조건이 구조적으로 충족되지 않는 문제** 가능성이 있음.
Phase 2-C 완료 후 LONG + SHORT 동시 DRY_RUN으로 2주 관찰.

### Task 3-1: LONG 200MA 문제 진단 및 해결

**전제 조건:** Phase 2-C 완료

#### 현재 LONG 진입 조건 (POST-7 설계)
1. RSI(1D) ≤ 45
2. 볼린저 밴드 하단 ±2% 이내
3. 200일 MA 위 (현재가 > MA200)

#### 문제 의심 시나리오
- `technical_indicators.py`에서 200MA 계산 시 pyupbit API가 최대 200개 데이터만 반환
  → 200일 MA 계산에 정확히 200일치가 필요한데 첫 번째 값이 NaN일 수 있음
- 확인된 사실: count=200으로 수정했으나 (커밋 cadb031), 실제 진입이 한 번도 없었음

#### 진단 방법
```bash
# DRY_RUN 로그에서 LONG 평가 결과 확인
docker logs coinet-post7 2>&1 | grep "LONG\|long" | grep -i "ma\|200\|rsi\|bb\|condition" | tail -30

# technical_indicators.py 직접 테스트
docker exec coinet-post7 python3 -c "
from src.analysis.technical_indicators import get_long_entry_indicators
result = get_long_entry_indicators('KRW-BTC')
print(result)
"
```

#### 판단 기준
| 상황 | 조치 |
|------|------|
| 200MA 계산 자체 오류 | technical_indicators.py 수정 |
| 200MA는 정상인데 조건 충족 안 함 | 조건 완화 검토 (RSI ≤ 50으로 상향 등) |
| 코드 버그 아니고 시장 조건의 문제 | 2주 더 관찰 |

### Task 3-2: LONG + SHORT 동시 DRY_RUN

- 기간: 1~2주
- 환경: coinet-post7 컨테이너 (이미 두 트랙 모두 활성화됨)
- 관찰 지표:
  - LONG 진입이 최소 1회 발생하는지
  - LONG 진입 후 DCA 로직 정상 동작
  - SHORT + LONG 동시 포지션 시 잔고 계산 정상 여부

---

## Phase 4: NAS 실전 배포 준비

### Task 4-1: LIVE 필수 체크리스트 (WORKLOG LIVE 항목)

| 항목 | 내용 | 완료 기준 |
|------|------|-----------|
| **LIVE-2** | NAS 볼륨 마운트 환경에서 WAL 모드 정상 동작 확인 | SQLite lock 에러 없음 |
| **LIVE-3** | Groq 유료 전환 여부 결정 | 결정 및 적용 완료 |
| **LIVE-4** | dedup 파일 기반 저장 구현 | 재시작 후 중복 알림 없음 |
| **LIVE-5** | POST /api/close 엔드포인트 구현 | curl로 수동 청산 가능 |

### Task 4-2: NAS 배포

```bash
# NAS에서 실행
cd /volume2/data1/my_project/coinet
git pull origin main

# 이미지 재빌드
docker build -t coinet:latest .

# DRY_RUN 1일 확인 후 LIVE 전환
docker run -d --name coinet \
  --env-file .env \
  -e DRY_RUN=true \
  coinet:latest

# 안정 확인 후
docker stop coinet
docker run -d --name coinet \
  --env-file .env \
  -e DRY_RUN=false \
  coinet:latest
```

### Task 4-3: 소액 실전 테스트

- 초기 금액: 10만원
- 관찰 기간: 2주
- 중단 조건:
  - 단일 거래 손실 -5% 초과
  - 누적 손실 -15% 초과
  - 시스템 오류(CRITICAL 로그) 발생
- 결과 보고 후 금액 조정

---

## 보류 항목 (이 로드맵에서 다루지 않음)

아래 항목은 **이 워크오더 범위 밖**이다. Phase 4 이후 별도 논의.

| 항목 | 이유 |
|------|------|
| P2-REFACTOR (AppConfig, PositionService, Lock) | 복잡도 추가 방향, 현재 기조와 반대 |
| P1-610 지정가/조건부 주문 | 검증 안 된 기능, Phase 2-C에서 코드 제거 |
| 2of3 멀티 AI 투표 시스템 | P2-REFACTOR 이후 장기 보류 |
| Phase 4 분석 (entry_rsi, rsi_slope, MFE) | LIVE 데이터 30건+ 필요 |
| 리포트/통계 버그 (손익 불일치, PnL=0) | Phase 4 이후 |
| universe.py (시총/거래량/추세 필터) | 보류 |

---

## WORKLOG 업데이트 규칙

각 Task 완료 시 WORKLOG.md에 반드시 기록:

```markdown
### 2026-MM-DD - [Task 번호] [작업명]
- [x] 제거한 파일/함수 목록
- [x] 수정한 파일 목록
- [x] DRY_RUN 결과 (기간, 오류 없음 확인)
- [x] merge 커밋 해시
```

---

*최종 수정: 2026-03-10*
*다음 리뷰 시점: Phase 2-A 완료 후*
