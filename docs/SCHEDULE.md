<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/SCHEDULE.md -->

# CLEANUP 일자별 작업 스케줄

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
| 1 | Git | **post7-fixes → main merge** | ⬜ |
|   |      | `git checkout main && git merge post7-fixes && git push origin main` | |
| 2 | 정리 | Phase 4/5 DRY_RUN 컨테이너 정리 (필요 시) | ⬜ |
| 3 | 정리 | **phase1~5 브랜치 삭제** (로컬 + 리모트) | ⬜ |
|   |      | `git branch -d phase1 phase2 phase3 phase4 phase5` | |
|   |      | `git push origin --delete phase1 phase2 phase3 phase4 phase5` | |
| 4 | 정리 | **MCP 정리** (phase1~5 판정 완료 후) | ⬜ |
|   |      | (a) 컨테이너: `docker rm -f coinet-phase4 coinet-phase5` | |
|   |      | (b) 이미지: `docker rmi coinet_bot:phase4 coinet_bot:phase5 coinet_bot:latest python:3.11-slim` | |
|   |      | (c) 볼륨: `docker volume rm coinet-phase1_phase1_archive coinet-test_phase1_archive ... phase5_archive coinet-phase1_shared_market_data` | |
|   |      | (d) 디렉토리: `rm -rf /Users/mcp/coinet-test/coinet-phase1 ... coinet-phase5` | |
|   |      | (e) 파일: `rm /Users/mcp/coinet-test/WORKLOG.md /Users/mcp/coinet-test/WORKLOG_edit.md` | |
|   |      | (f) `docker-compose.all-phases.yml` 삭제 | |
|   |      | 유지: `coinet-post7/`, `coinet-test_shared_market_data`, `scripts/` (확인 후 판단) | |

---

## Phase 2-A: 독립 파일 제거 (병렬)

### 3/14 (금) — Task 2-A-1 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | 기존 브랜치 삭제 후 재생성 (post7-fixes merge 후 새 main 기준) | ⬜ |
|   |      | `git branch -D cleanup/independent-modules` | |
|   |      | `git push origin --delete cleanup/independent-modules` | |
|   |      | `git checkout -b cleanup/independent-modules main` | |
| 2 | 코드 | **Task 2-A-1: 독립 모듈 제거** | ⬜ |
|   |      | (a) `src/backtester.py` 삭제 (567줄, 참조 0건 확인됨) | |
|   |      | (b) `src/news_filter.py` — `_analyze_simple()`에 RuntimeWarning 추가 | |
|   |      | ~~(c) `src/orders/` 삭제~~ → **2-B로 이동** (short_track.py 3곳 참조 중) | |
| 3 | 검증 | `grep -rn "from src.backtester" src/ main.py` → 결과 0건 | ⬜ |
| 4 | Git | 커밋 + push | ⬜ |

### 3/15 (토) — Task 2-A-2 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | 브랜치 생성: `git checkout -b cleanup/general-track main` | ⬜ |
| 2 | 코드 | **Task 2-A-2: GENERAL 트랙 리팩토링** | ⬜ |
|   |      | (a) `general_cycle.py`에서 4H 캔들 가드 코드 파악 | |
|   |      | (b) 4H 캔들 가드 → `short_cycle.py` 진입 직전으로 이동 | |
|   |      | (c) `general_cycle.py`에서 BUY/SELL 핸들러 제거 | |
|   |      | (d) `main.py`에서 GENERAL 포지션 처리 코드 제거 | |
| 3 | 검증 | `grep "execute_buy\|execute_sell" src/cycle/general_cycle.py` → 결과 0건 | ⬜ |
| 4 | Git | 커밋 + push | ⬜ |

### 3/15~3/16 — 두 브랜치 DRY_RUN 배포 + 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 배포 | MCP에 git worktree로 두 브랜치 분리 배포 | ⬜ |
|   |      | `cd /Users/mcp/coinet-test` | |
|   |      | `git worktree add coinet-cleanup-2a cleanup/independent-modules` | |
|   |      | `git worktree add coinet-cleanup-2b cleanup/general-track` | |
|   |      | 각각 `docker build` + `docker run -d --name coinet-cleanup-2a/2b` | |
| 2 | 테스트 | `coinet-cleanup-2a` 로그 확인 (1일 1회) | ⬜ |
|   |        | `ssh MCP "/usr/local/bin/docker logs coinet-cleanup-2a 2>&1 \| grep -E 'ERROR\|CRITICAL\|ImportError\|ModuleNotFound'"` | |
|   |        | 판정: 0건 → 통과 | |
| 3 | 테스트 | `coinet-cleanup-2b` 로그 확인 (1일 1회) | ⬜ |
|   |        | `ssh MCP "/usr/local/bin/docker logs coinet-cleanup-2b 2>&1 \| grep -E 'ERROR\|CRITICAL\|ImportError\|ModuleNotFound'"` | |
|   |        | 판정: 0건 → 통과 | |
| 4 | 테스트 | 정상 사이클 확인 (각 컨테이너 최소 3회 이상) | ⬜ |
|   |        | `ssh MCP "/usr/local/bin/docker logs coinet-cleanup-2a 2>&1 \| grep '다음 실행' \| wc -l"` | |

### 3/17 (월) — Phase 2-A 완료

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 판정 | 두 컨테이너 모두 에러 0건 확인 | ⬜ |
| 2 | Git | main merge (순서대로) | ⬜ |
|   |      | `git checkout main` | |
|   |      | `git merge cleanup/independent-modules` | |
|   |      | `git merge cleanup/general-track` | |
|   |      | `git push origin main` | |
| 3 | 정리 | DRY_RUN 컨테이너 2개 + worktree 2개 제거 | ⬜ |
|   |      | `ssh MCP "/usr/local/bin/docker rm -f coinet-cleanup-2a coinet-cleanup-2b"` | |
|   |      | `cd /Users/mcp/coinet-test && git worktree remove coinet-cleanup-2a && git worktree remove coinet-cleanup-2b` | |

---

## Phase 2-B: short_track.py 순차 제거 (누적 브랜치)

> **규칙: b1→b2→b3→b4→b5 순서. 각 단계는 이전 브랜치에서 분기. 최종 b5만 main merge.**

### 3/17 (월) — 2-B-1 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | `git checkout -b cleanup/short-b1-dynamic-regime main` | ⬜ |
| 2 | 코드 | **Task 2-B-1: Dynamic Regime 제거** | ⬜ |
|   |      | (a) `src/analysis/volatility_regime.py` 삭제 (436줄) | |
|   |      | (b) `short_track.py` — regime import/호출/조건 제거 | |
|   |      | (c) `long_track.py` — regime import/호출/조건 제거 | |
|   |      | (d) `trading_prompt.py` — regime 정보 전달 제거 | |
| 3 | 검증 | `grep -rn "volatility_regime\|VolatilityRegime" src/ main.py` → 결과 0건 | ⬜ |
| 4 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b1` 생성 (MCP) | ⬜ |

### 3/18~3/19 (화~수) — 2-B-1 관찰 + 2-B-2 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-1 DRY_RUN 로그 확인 | ⬜ |
|   |        | `ssh MCP "/usr/local/bin/docker logs coinet-cleanup-b1 2>&1 \| grep -E 'CRITICAL\|ImportError\|NameError'"` → 0건 | |
| 2 | 판정 | 2-B-1 통과 확인 (main merge 안 함 — 누적 브랜치) | ⬜ |
| 3 | Git | **b1 위에서 분기**: `git checkout -b cleanup/short-b2-phase3c cleanup/short-b1-dynamic-regime` | ⬜ |
| 4 | 코드 | **Task 2-B-2: Phase 3C 필터 제거** | ⬜ |
|   |      | `short_track.py`에서 RSI 방향 체크(rsi_slope, prev_rsi, rsi_reversal) 제거 | |
|   |      | RSI ≤ 35 값 판정만 남김 | |
| 5 | 검증 | `grep "rsi_reversal\|rsi_slope\|prev_rsi" src/strategies/short_track.py` → 0건 | ⬜ |
| 6 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b2` 생성 + b1 컨테이너 제거 | ⬜ |

### 3/20~3/22 (목~토) — 2-B-2 관찰 + 2-B-3 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-2 DRY_RUN 로그 확인 → 0건 | ⬜ |
| 2 | 판정 | 2-B-2 통과 확인 (main merge 안 함) | ⬜ |
| 3 | Git | **b2 위에서 분기**: `git checkout -b cleanup/short-b3-profiles cleanup/short-b2-phase3c` | ⬜ |
| 4 | 코드 | **Task 2-B-3: SHORT 프로파일 3종 제거** | ⬜ |
|   |      | AGGRESSIVE/BALANCED/DEFENSIVE 프로파일 스위치 제거 | |
|   |      | 단일 파라미터 세트(환경변수 직접 참조)로 단순화 | |
| 5 | 검증 | `grep "AGGRESSIVE\|DEFENSIVE\|BALANCED\|SHORT_PROFILE" src/strategies/short_track.py` → 0건 | ⬜ |
| 6 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b3` 생성 + b2 컨테이너 제거 | ⬜ |

### 3/23~3/25 (일~화) — 2-B-3 관찰 + 2-B-4 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-3 DRY_RUN 로그 확인 → 0건 | ⬜ |
| 2 | 판정 | 2-B-3 통과 확인 (main merge 안 함) | ⬜ |
| 3 | Git | **b3 위에서 분기**: `git checkout -b cleanup/short-b4-timeout-class cleanup/short-b3-profiles` | ⬜ |
| 4 | 코드 | **Task 2-B-4: TIMEOUT 분류 제거** | ⬜ |
|   |      | (a) `short_track.py` — BAD_ENTRY/PARTIAL/MISS 세분류 제거, TIMEOUT 단일화 | |
|   |      | (b) `src/analysis/timeout_analyzer.py` 삭제 | |
|   |      | (c) `src/analysis/market_regime.py` — TIMEOUT 의존 코드 제거 또는 파일 삭제 | |
| 5 | 검증 | `grep "BAD_ENTRY\|MISS_BY_TIME\|PARTIAL_SUCCESS\|timeout_analyzer" src/` → 0건 | ⬜ |
| 6 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b4` 생성 + b3 컨테이너 제거 | ⬜ |

### 3/26~3/28 (수~금) — 2-B-4 관찰 + 2-B-5 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | 2-B-4 DRY_RUN 로그 확인 → 0건 | ⬜ |
| 2 | 판정 | 2-B-4 통과 확인 (main merge 안 함) | ⬜ |
| 3 | Git | **b4 위에서 분기**: `git checkout -b cleanup/short-b5-regime-switch cleanup/short-b4-timeout-class` | ⬜ |
| 4 | 코드 | **Task 2-B-5: DEFENSE/ATTACK 레짐 스위치 제거** | ⬜ |
|   |      | (a) `short_track.py` — regime 기반 동적 파라미터 조정 제거 | |
|   |      | (b) `src/state/market_regime_state.py` 삭제 | |
|   |      | (c) `main.py` — market_regime_state 초기화/업데이트 제거 | |
| 5 | 코드 | **src/orders/ 제거** (2-A-1에서 이동됨 — short_track.py 의존성) | ⬜ |
|   |      | (a) `short_track.py` — `set_limit_tp()`, `check_limit_order_fill()`, `cancel_limit_order()` 메서드 제거 | |
|   |      | (b) `short_cycle.py` — 위 메서드 호출부 제거 | |
|   |      | (c) `src/orders/` 디렉토리 전체 삭제 | |
| 6 | 검증 | `grep "DEFENSE\|ATTACK\|market_regime_state" src/ main.py` → 0건 | ⬜ |
|   |      | `grep -rn "from src.orders\|pending_orders\|limit_tp\|limit_order_fill" src/ main.py` → 0건 | |
| 7 | 배포 | DRY_RUN 컨테이너 `coinet-cleanup-b5` 생성 + b4 컨테이너 제거 | ⬜ |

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
| 1 | Git | `git checkout -b cleanup/trader-cleanup main` | ⬜ |
| 2 | 코드 | **Task 2-C-1: trader.py 역할 정리** | ⬜ |
|   |      | (a) 미사용 메서드 제거: `execute_limit_buy/sell`, `cancel_order`, `get_order_status` 등 | |
|   |      | (b) `LimitOrderResult`, `OrderStatusResult`, `OrderState` 데이터클래스 제거 | |
|   |      | (c) DRY_RUN 분기 단순화 | |
|   |      | 각 메서드 제거 전: `grep -rn "메서드명" src/ main.py` 로 호출부 확인 필수 | |
| 3 | 검증 | `wc -l src/trader.py` → 목표: 1,000줄 이하 | ⬜ |
| 4 | 배포 | DRY_RUN 컨테이너 생성 | ⬜ |

### 4/1~4/2 — 2-C-1 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | DRY_RUN 로그 확인 → 에러 0건 | ⬜ |
| 2 | 판정 | 2-C-1 통과 → main merge | ⬜ |
|   |      | `git checkout main && git merge cleanup/trader-cleanup && git push origin main` | |

### 4/3~4/4 — Task 2-C-2 코드 작업

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | Git | `git checkout -b cleanup/main-split main` | ⬜ |
| 2 | 코드 | **Task 2-C-2: main.py 분리** (순서대로, 하나씩) | ⬜ |
|   |      | (a) `select_trading_symbol()` → `src/cycle/symbol_selector.py` 이동 (~270줄) | |
|   |      | (b) `check_position_sync()` → `src/state/position_sync.py` 이동 (~200줄) | |
|   |      | (c) 4H 캔들 + 엔트리 상태 → `src/state/entry_state_manager.py` 이동 (~200줄) | |
|   |      | (d) `run_trading_cycle()` → `src/cycle/trading_cycle.py` 이동 (~330줄) — 마지막에 | |
| 3 | 검증 | `wc -l main.py` → 목표: 800줄 이하 | ⬜ |
| 4 | 배포 | DRY_RUN 컨테이너 생성 | ⬜ |

### 4/5~4/6 — 2-C-2 관찰

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 테스트 | DRY_RUN 로그 확인 → 에러 0건 | ⬜ |
| 2 | 판정 | 2-C-2 통과 → main merge | ⬜ |
|   |      | `git checkout main && git merge cleanup/main-split && git push origin main` | |
| 3 | 정리 | cleanup/* 브랜치 전부 삭제 | ⬜ |

---

## Phase 3: LONG 검증 (2주)

### 4/7~4/21

| # | 구분 | 작업 | 상태 |
|---|------|------|------|
| 1 | 진단 | LONG 200MA 진입 조건 재확인 | ⬜ |
|   |      | 2주 관찰 중 LONG 진입 0건이면 → RSI/MA 임계값 완화 결정 | |
| 2 | 테스트 | LONG + SHORT 동시 DRY_RUN | ⬜ |
|   |        | 관찰 항목: LONG 진입 최소 1회, DCA 정상 동작, 동시 포지션 잔고 계산 | |
| 3 | 측정 | 최종 코드 줄 수 측정 | ⬜ |
|   |      | `find src/ -name "*.py" \| xargs wc -l \| tail -1` | |
|   |      | `wc -l main.py src/strategies/short_track.py src/trader.py` | |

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
| 2 | 배포 | NAS DRY_RUN 1일 확인 | ⬜ |
| 3 | 배포 | **LIVE 전환** (초기 10만원) | ⬜ |
|   |      | 중단 조건: 단일 -5% 초과, 누적 -15% 초과, CRITICAL 로그 | |
| 4 | 관찰 | 2주 소액 실전 테스트 후 금액 조정 결정 | ⬜ |
