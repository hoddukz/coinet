<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/SCHEDULE.md -->

# CLEANUP 일자별 작업 스케줄

> ⚠️ **아카이브됨 (2026-07-12)**: 이 문서의 역할은 [STATUS.md](STATUS.md)(관제탑)로 대체됨.
> CLEANUP-R01 ~ Phase 3.5 기간의 일자별 기록 보존용으로만 유지. 더 이상 갱신하지 않음.

**기준 문서:** `docs/work_order/CLEANUP-MASTER-R01-00.md`
**최종 수정:** 2026-03-10

> 범례: ⬜ 미착수 | 🔄 진행중 | ✅ 완료 | ❌ 실패(사유 기록)

---

## 브랜치 전략

### Phase 2-A: 병렬 (독립 파일이라 충돌 없음)
```
main ─┬─ cleanup/independent-modules ─── DRY_RUN ─── merge to main
      └─ cleanup/general-track ────────── DRY_RUN ─── merge to main (순서: 2번째)
```

### Phase 2-B: 누적 브랜치 (이전 단계 위에 쌓음, 최종 b5만 main merge)
```
main ── b1 ── b2 ── b3 ── b4 ── b5 ── merge to main
       │     │     │     │     │
       DRY   DRY   DRY   DRY   DRY
```
- b1: `git checkout -b cleanup/short-b1-dynamic-regime main`
- b2: `git checkout -b cleanup/short-b2-phase3c cleanup/short-b1-dynamic-regime`
- b3: `git checkout -b cleanup/short-b3-profiles cleanup/short-b2-phase3c`
- b4: `git checkout -b cleanup/short-b4-timeout-class cleanup/short-b3-profiles`
- b5: `git checkout -b cleanup/short-b5-regime-switch cleanup/short-b4-timeout-class`
- **최종: b5만 main에 merge** (b1~b4는 merge 안 함)

### Phase 2-C: 순차 (각각 main merge)
```
main ── trader-cleanup ── DRY_RUN ── merge to main ── main-split ── DRY_RUN ── merge to main
```

---

## Phase 0: 관찰 + merge 준비

### 3/10 (월) — 세팅

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 환경 | MCP `.env` → `SHORT_ENTRY_MODE=rule` 변경 + 컨테이너 재생성 | ✅ |
| 2 | 문서 | 작업명세서 `docs/work_order/CLEANUP-MASTER-R01-00.md` 복사 | ✅ |
| 3 | 문서 | `docs/WORKLOG.md` + `docs/SCHEDULE.md` 커밋 + push (`9de1fc1`) | ✅ |
| 4 | 관찰 | DRY_RUN 관찰 확인 — SHORT ETH +0.97% trailing 활성, 에러 0건 | ✅ |

### 3/11 (화) — Phase 4 판정

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 판정 | **Phase 4 컨테이너 로그 확인** — 에러 0건, **통과** | ✅ |
| 2 | 확인 | SHORT rule 모드 — 진입 1건 성공, 차단 14건 (UPTREND 차단 정상) | ✅ |
| 3 | 확인 | LONG 평가 — RSI 57~64 HOLD, 로직 정상 동작 | ✅ |

### 3/12 (수) — POST-7 LONG 진단

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 진단 | LONG 200MA 직접 테스트 — RSI=57.4, above_ma=False, near_bb_lower=False | ✅ |
| 2 | 확인 | SHORT rule 통계 — 진입 1건 / 차단 14건, 조건 적절 | ✅ |
| 3 | 판단 | **(B) 시장 조건 미충족** — 코드 정상, Phase 3까지 관찰 | ✅ |

### 3/13 (목) — Phase 5 판정

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 판정 | **Phase 5 컨테이너 로그 확인** — 에러 0건, **통과** | ✅ |
| 2 | 준비 | merge 전 diff — 변경 3파일 (technical_indicators, long_cycle, long_track) 확인 | ✅ |

### 3/14 (금) — main merge

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | **post7-fixes → main merge** (Fast-forward, 46e93cc) | ✅ |
| 2 | 정리 | Phase 4/5 DRY_RUN 컨테이너 제거 (`docker rm -f`) | ✅ |
| 3 | 정리 | **phase1~5 + post7-fixes 브랜치 삭제** (로컬 + 리모트) | ✅ |
| 4 | 정리 | **MCP 정리** — 컨테이너 + 이미지 제거 완료 | ✅ (일부) |
|   |      | (a) 컨테이너: phase4/5 제거 완료 | |
|   |      | (b) 이미지: phase2~5 + python:3.11-slim 제거 완료 | |
|   |      | ⬜ (c~f) 볼륨/디렉토리/파일 정리는 미진행 | |

---

## Phase 2-A: 독립 파일 제거 (병렬)

### 3/14 (금) — Task 2-A-1 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | 기존 브랜치 삭제 후 재생성 (post7-fixes merge 후 새 main 기준) | ✅ |
|   |      | `git branch -D cleanup/independent-modules` | |
|   |      | `git push origin --delete cleanup/independent-modules` | |
|   |      | `git checkout -b cleanup/independent-modules main` | |
| 2 | 코드 | **Task 2-A-1: 독립 모듈 제거** | ✅ |
|   |      | (a) `src/backtester.py` 삭제 (567줄, 참조 0건 확인됨) | |
|   |      | (b) `src/news_filter.py` — `_analyze_simple()`에 RuntimeWarning 추가 | |
|   |      | ~~(c) `src/orders/` 삭제~~ → **2-B로 이동** (short_track.py 3곳 참조 중) | |
| 3 | 검증 | `grep -rn "from src.backtester" src/ main.py` → 결과 0건 | ✅ |
| 4 | Git | 커밋 + push (`60c63a8`) | ✅ |

### 3/15 (토) — Task 2-A-2 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | 브랜치 생성: `git checkout -b cleanup/general-track main` | ✅ |
| 2 | 코드 | **Task 2-A-2: GENERAL 트랙 리팩토링** (359줄→103줄, 256줄 제거) | ✅ |
|   |      | (a) `general_cycle.py`에서 4H 캔들 가드 코드 파악 | |
|   |      | (b) 4H 캔들 가드 → `short_cycle.py` 진입 직전으로 이동 | |
|   |      | (c) `general_cycle.py`에서 BUY/SELL 핸들러 제거 | |
|   |      | (d) `main.py` GENERAL 참조 유지 (사이클 요약 출력 역할) | |
| 3 | 검증 | `grep "execute_buy\|execute_sell" src/cycle/general_cycle.py` → 결과 0건 | ✅ |
| 4 | Git | 커밋 + push (`f1456af`) | ✅ |

### 3/15~3/16 — 두 브랜치 DRY_RUN 배포 + 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 배포 | MCP에 git worktree로 두 브랜치 분리 배포 | ✅ |
|   |      | `coinet-cleanup-2a` (2-A-1) + `coinet-cleanup-2b` (2-A-2) | |
|   |      | 첫 사이클 에러 0건 확인 완료 | |
| 2 | 테스트 | `coinet-cleanup-2a` 에러 0건, 49사이클 | ✅ |
| 3 | 테스트 | `coinet-cleanup-2b` 에러 0건, 48사이클 | ✅ |
| 4 | 테스트 | 정상 사이클 확인 (각 컨테이너 최소 3회 이상) | ✅ |

### 3/17 (월) — Phase 2-A 완료

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 판정 | 두 컨테이너 모두 에러 0건 확인 | ✅ |
| 2 | Git | main merge (781da54) + 브랜치 삭제 (로컬+리모트) | ✅ |
| 3 | 정리 | 컨테이너 2개 + worktree + post7 + phase1~5 디렉토리 전부 제거 | ✅ |

---

## Phase 2-B: short_track.py 순차 제거 (누적 브랜치)

> **규칙: b1→b2→b3→b4→b5 순서. 각 단계는 이전 브랜치에서 분기. 최종 b5만 main merge.**

### 3/17 (월) — 2-B-1 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | `git checkout -b cleanup/short-b1-dynamic-regime main` | ✅ |
| 2 | 코드 | **Task 2-B-1: Dynamic Regime 제거** (436줄 삭제, 참조 3파일 수정) | ✅ |
|   |      | (a) `src/analysis/volatility_regime.py` 삭제 (436줄) | |
|   |      | (b) `short_track.py` — regime import/호출/조건 제거, STANDARD 고정 | |
|   |      | (c) `long_track.py` — regime import/호출/조건 제거, STANDARD 고정 | |
|   |      | (d) `trading_prompt.py` — regime import 제거, STANDARD 고정 | |
| 3 | 검증 | `grep -rn "volatility_regime\|VolatilityRegime" src/ main.py` → 결과 0건 | ✅ |
| 4 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b1` 생성 (MCP) — 첫 사이클 에러 0건 | ✅ |

### 3/18~3/19 (화~수) — 2-B-1 관찰 + 2-B-2 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-1 DRY_RUN 로그 확인 — b2 배포 시 b1 컨테이너 이미 제거됨 | ✅ |
| 2 | 판정 | 2-B-1 통과 (main merge 안 함 — 누적 브랜치) | ✅ |
| 3 | Git | **b1 위에서 분기**: `git checkout -b cleanup/short-b2-phase3c cleanup/short-b1-dynamic-regime` | ✅ |
| 4 | 코드 | **Task 2-B-2: Phase 3C 필터 제거** (`60072a8`) | ✅ |
|   |      | (a) `short_track.py` — Phase 3C 블록 전체 제거 (~58줄) | |
|   |      | BAD_ENTRY 블랙리스트, 저변동성(<2%), RSI-VOL 콤보 필터 제거 | |
|   |      | `ShortSymbolScanner` import 제거, `dynamic_phase3c_enabled`/`dynamic_min_volatility`/`dynamic_filter_skip` 변수 제거 | |
| 5 | 검증 | `grep "phase3c\|Phase3C\|ShortSymbolScanner\|dynamic_phase3c" short_track.py` → 0건 | ✅ |
| 6 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b2` 생성 — 첫 사이클 에러 0건 | ✅ |

### 3/20~3/22 (목~토) — 2-B-2 관찰 + 2-B-3 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-2 DRY_RUN 로그 확인 — 45사이클, 에러 0건 | ✅ |
| 2 | 판정 | 2-B-2 통과 (main merge 안 함 — 누적 브랜치) | ✅ |
| 3 | Git | **b2 위에서 분기**: `git checkout -b cleanup/short-b3-profiles cleanup/short-b2-phase3c` | ✅ |
| 4 | 코드 | **Task 2-B-3: SHORT 프로파일 3종 제거** (`43966ee`) | ✅ |
|   |      | PROFILE_DEFAULTS dict 삭제 (conservative/standard/aggressive) | |
|   |      | `_resolve_profile`, `_parse_with_profile`, `_log_profile_applied` 삭제 | |
|   |      | standard 기본값을 `_parse_float`/`_parse_int`로 직접 적용 | |
| 5 | 검증 | `grep "AGGRESSIVE\|DEFENSIVE\|BALANCED\|SHORT_PROFILE\|PROFILE_DEFAULTS" short_track.py` → 0건 | ✅ |
| 6 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b3` 생성 + b1/b2 컨테이너 제거 | ✅ |

### 3/23~3/25 (일~화) — 2-B-3 관찰 + 2-B-4 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-3 DRY_RUN 로그 확인 — 186사이클, 에러 0건 | ✅ |
| 2 | 판정 | 2-B-3 통과 (main merge 안 함 — 누적 브랜치) | ✅ |
| 3 | Git | **b3 위에서 분기**: `git checkout -b cleanup/short-b4-timeout-class cleanup/short-b3-profiles` | ✅ |
| 4 | 코드 | **Task 2-B-4: TIMEOUT 분류 제거** (`c51800d`) | ✅ |
|   |      | (a) `short_track.py` — BAD_ENTRY/PARTIAL/MISS 세분류, 쿨다운 체크, 정책 파라미터 제거 (-132줄) | |
|   |      | (b) `src/analysis/timeout_analyzer.py` 삭제 (390줄) | |
|   |      | (c) `src/state/timeout_block_state.py` 삭제 (217줄) | |
|   |      | (d) `src/order_executor.py` — `record_timeout_exit()` 호출 제거 | |
|   |      | (e) `src/analysis/__init__.py` — timeout_analyzer export 제거 | |
| 5 | 검증 | `grep "timeout_analyzer\|timeout_block_state\|_classify_timeout\|MISS_BY_TIME" src/` → 0건 | ✅ |
| 6 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b4` 생성 + b3 제거 — 22사이클 코드에러 0건 | ✅ |

### 3/26~3/28 (수~금) — 2-B-4 관찰 + 2-B-5 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-4 DRY_RUN 로그 확인 — 22사이클 코드에러 0건 (네트워크 Traceback은 bridge DNS 문제) | ✅ |
| 2 | 판정 | 2-B-4 통과 (main merge 안 함 — 누적 브랜치) | ✅ |
| 3 | Git | **b4 위에서 분기**: `git checkout -b cleanup/short-b5-regime-switch cleanup/short-b4-timeout-class` | ✅ |
| 4 | 코드 | **Task 2-B-5: DEFENSE/ATTACK 레짐 스위치 제거** (`80c9f31`) | ✅ |
|   |      | (a) `short_track.py` — regime init/ATTACK HOLD 연장/update_regime/get_regime_info 등 제거 (-304줄) | |
|   |      | (b) `src/analysis/market_regime.py` 삭제 (271줄) | |
|   |      | (c) `src/state/market_regime_state.py` 삭제 (116줄) | |
|   |      | (d) `short_cycle.py` — `update_regime()` 호출 + limit_tp 체크/취소 제거 (-27줄) | |
| 5 | 코드 | **src/orders/ 제거 + limit_tp 전체 제거** | ✅ |
|   |      | (a) `src/orders/` 디렉토리 삭제 (846줄) | |
|   |      | (b) `short_track.py` — register/check/cancel_limit_order + calculate_target_price 제거 | |
|   |      | (c) `order_executor.py` — register_limit + handle_limit_tp_fill 제거 (-89줄) | |
|   |      | (d) `short/long_position_state.py` — limit_tp 파라미터/필드 제거 | |
| 6 | 검증 | `grep "DEFENSE\|ATTACK\|market_regime_state\|from src.orders\|limit_tp" src/` → 0건 | ✅ |
| 7 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b5` 생성 + b4 제거 | ⬜ |

### 3/29~3/30 (토~일) — 2-B-5 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-5 DRY_RUN 로그 확인 → 0건 | ⬜ |
| 2 | 측정 | **short_track.py 최종 줄 수 확인** | ⬜ |
|   |      | `wc -l src/strategies/short_track.py` → 목표: 700줄 이하 | |
|   |      | `find src/ -name "*.py" \| xargs wc -l \| tail -1` → 목표: 15,000줄 이하 | |

### 3/31 (월) — Phase 2-B 완료

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 판정 | 2-B-5 통과 확인 | ⬜ |
| 2 | Git | **b5만 main merge** (b1~b4는 merge 안 함) | ⬜ |
|   |      | `git checkout main && git merge cleanup/short-b5-regime-switch && git push origin main` | |
| 3 | 정리 | b1~b5 브랜치 삭제 + DRY_RUN 컨테이너 제거 | ⬜ |

---

## Phase 2-C: 큰 파일 정리

### 3/31 (월) — Task 2-C-1 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | `git checkout -b cleanup/trader-cleanup main` | ✅ |
| 2 | 코드 | **Task 2-C-1: trader.py dead code 제거 + strategy.py 삭제** (`9c5485f`) | ✅ |
|   |      | (a) dead code 11개 항목 삭제: execute_limit_buy/sell, cancel_order, get_order_status 등 | |
|   |      | (b) `LimitOrderResult`, `OrderStatusResult`, `OrderState` 클래스 삭제 | |
|   |      | (c) `strategy.py` 삭제 (참조 0건) | |
|   |      | (d) 코드리뷰 반영: `_dynamic_config`, `ohlcv_df`, `update_regime` stub 정리 (`3b2f9c6`) | |
| 3 | 검증 | `wc -l src/trader.py` → 1,059줄 (목표 1,000줄 수정 — 핵심 로직이라 추가 삭제 불가) | ✅ |
| 4 | 배포 | DRY_RUN 컨테이너 생성 — 49사이클 에러 0건 | ✅ |

### 4/1~4/2 — 2-C-1 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | DRY_RUN 로그 확인 — 49사이클 에러 0건 | ✅ |
| 2 | 판정 | 2-C-1 통과 → main merge (`3b2f9c6`) | ✅ |

### 3/24 — Task 2-C-2 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | `git checkout -b cleanup/main-split main` | ✅ |
| 2 | 코드 | **Task 2-C-2: main.py 분리** (`26ac606`) | ✅ |
|   |      | (a) 4H 캔들 + 엔트리 상태 → `src/state/entry_state_manager.py` 이동 (-226줄) | |
|   |      | (b) `select_trading_symbol()` + 헬퍼 3개 → `src/cycle/symbol_selector.py` 이동 (-289줄) | |
|   |      | ❌ `check_position_sync()` — 글로벌 변수 결합으로 main.py 유지 | |
|   |      | ❌ `run_trading_cycle()` — 글로벌 변수 결합으로 main.py 유지 | |
| 3 | 검증 | `wc -l main.py` → 1,340줄 (글로벌 변수 결합으로 800줄 목표 미달성) | ✅ |
| 4 | 배포 | DRY_RUN 컨테이너 생성 — 37사이클 에러 0건 | ✅ |
| 5 | 판정 | 2-C-2 통과 → main merge (`26ac606`) | ✅ |
| 6 | 정리 | cleanup/* 브랜치 + 컨테이너 + worktree 전부 삭제 | ✅ |

---

## Phase 3: LONG 검증 (2주)

### 3/25~4/7 — DRY_RUN 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 판정 | **코드 안정성 검증 통과** — 264사이클 코드에러 0건 | ✅ |
| 2 | 관찰 | LONG 진입 — **0건** (RSI 45 미충족 + BB 하단 미충족 + 200MA 아래) | ✅ |
| 3 | 관찰 | SHORT 거래 — 10건 (3승 7패, 전부 timeout 청산, 누적 -6,252원 DRY_RUN) | ✅ |
| 4 | 설정 | SHORT 스캐너가 BTC만 선택 버그 발견 → `LONG_SYMBOLS=KRW-BTC,KRW-ETH` 추가 | ✅ |
| 5 | 진단 | 조건 완화 결정 → **A+C 조합 채택** (RSI 45→55 + 200MA→100MA) | ✅ |
| 6 | 환경변수 | `.env` 수정 — `LONG_BUY_RSI_THRESHOLD=55`, `LONG_MA_PERIOD=100` | ⬜ (아이맥 복구 후) |
| 7 | 배포 | 컨테이너 재생성 + LONG 진입 흐름 재검증 | ⬜ (아이맥 복구 후) |

**Phase 3 판정 결과:**
- ✅ **코드 안정성**: 통과 (566사이클 에러 0건, NAS 2주 관찰)
- ⚠️ **LONG 흐름 검증**: 미완 (BTC/ETH RSI 2주 내내 55 이상 — 시장 조건 미충족)
- ✅ **조건 완화 적용**: A+C 조합 (RSI 45→55 + 200MA→100MA) NAS 배포 완료 (4/19~)
- ⚠️ **SHORT 성과**: 19건 11승 8패, 순손익 -6,646원 (손익비 문제 — Phase 3.5에서 튜닝)
- ⚠️ **Trail 버그**: SHORT_TRAIL 기본값(2%/1%) 2주 적용 → 5/4 수정 완료 (1.2%/0.8%)

---

## Phase 3.5: SHORT 파라미터 튜닝 (누적 브랜치)

> **브랜치 전략**: t1 → t2(t1 위) → t3(t2 위) → t3만 main merge
> **관찰 기간**: 단계별 3~5일 (총 약 2주)
> **작업명세**: TUNING-SHORT-T1~T3.md

### 5/16~ — T0: 심볼별 재진입 쿨다운 (스케줄 외 추가)

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 명세 | 작업명세서 작성 — `TUNING-SHORT-T0-SYMBOL-COOLDOWN.md` | ✅ |
| 2 | Git | `tuning/short-t1-bull-filter` 위에서 T0 누적 구현 | ✅ |
| 3 | 코드 | `short_track.py` — 심볼별 `_symbol_exit_time/reason` + `is_symbol_in_cooldown()` | ✅ |
| 4 | 환경변수 | `SHORT_COOLDOWN_SL_MIN=240` / `TIMEOUT_MIN=120` / `TRAIL_MIN=60` 추가 | ✅ |
| 5 | 배포 | NAS DRY_RUN 배포 (`coinet-phase3`) | ✅ |
| 6 | 관찰 | 5/17~5/19 로그 — 동일 심볼 반복 진입 패턴 → 쿨다운으로 차단 확인 | ✅ |

### T1: Bull Market Short Filter

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 명세 | 작업명세서 작성 — `TUNING-SHORT-T1-BULL-FILTER.md` | ✅ |
| 2 | Git | `git checkout -b tuning/short-t1-bull-filter main` | ✅ |
| 3 | 코드 | `short_track.py` — 4H RSI > 65 시 SHORT 진입 차단 | ✅ |
| 4 | 환경변수 | `SHORT_BLOCK_4H_RSI=65` 추가 | ✅ |
| 5 | 배포 | NAS DRY_RUN 배포 | ✅ |
| 6 | 관찰 | 4H RSI 36~63 — 전부 65 미만, 차단 조건 미발동 (정상) | ✅ |

### T2: Break-even SL 이동

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 명세 | 작업명세서 작성 — `TUNING-SHORT-T2-BREAKEVEN.md` | ✅ |
| 2 | Git | `git checkout -b tuning/short-t2-breakeven tuning/short-t1-bull-filter` | ✅ |
| 3 | 코드 | `price_watcher.py` — +0.5% 도달 시 SL → 진입가+수수료 이동 | ✅ |
| 4 | 환경변수 | `SHORT_BREAKEVEN_TRIGGER_PCT=0.005` 추가 | ✅ |
| 5 | 배포 | NAS DRY_RUN 배포 (5/21~) | ✅ |
| 6 | 관찰 | 5/21 이후 실거래 검증 대기 중 (포지션 미발생) | 🔄 |

### T3: 소형코인 거래대금 필터

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 명세 | 작업명세서 작성 — `TUNING-SHORT-T3-VOLUME-FILTER.md` | ✅ |
| 2 | Git | `git checkout -b tuning/short-t3-volume-filter tuning/short-t2-breakeven` | ✅ |
| 3 | 환경변수 | `SHORT_SCAN_MIN_VOLUME_KRW=100` (100억, **억 단위 입력**) | ✅ |
| 3-1 | 버그 | 코드가 `* 1e8` 곱함 → 억 단위 입력 필요 (raw KRW 입력 시 threshold 10^19 → 전 코인 차단) | ✅ 수정완료 |
| 4 | 배포 | NAS DRY_RUN 배포 (5/23~), 후보 5개 정상 출력 확인 | ✅ |
| 5 | 관찰 | 3~5일 에러 0건 확인 (5/23~5/27, 8건 거래, 에러 0건) | ✅ |
| 6 | Git | **t3 → main merge** + t0~t3 브랜치 삭제 (5/27) | ✅ |

---

## Phase 4: NAS 실전 배포

### 4/21~

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 체크 | LIVE 필수 체크리스트 | ⬜ |
|   |      | LIVE-2: NAS WAL 모드 SQLite lock 확인 | |
|   |      | LIVE-3: Groq 유료 전환 결정 | |
|   |      | LIVE-4: dedup 파일 기반 저장 | |
|   |      | LIVE-5: POST /api/close 엔드포인트 | |
|   |      | LIVE-6: PriceWatcher WebSocket 전환 (현재 10초 REST 폴링 → 실시간 틱) | |
| 2 | 배포 | NAS DRY_RUN 1일 확인 | ⬜ |
| 3 | 배포 | **LIVE 전환** (초기 10만원) | ⬜ |
|   |      | 중단 조건: 단일 -5% 초과, 누적 -15% 초과, CRITICAL 로그 | |
| 4 | 관찰 | 2주 소액 실전 테스트 후 금액 조정 결정 | ⬜ |
