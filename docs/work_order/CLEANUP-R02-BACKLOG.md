<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/CLEANUP-R02-BACKLOG.md -->

# CLEANUP-R02 백로그 (예약된 정리 — 착수 금지)

**진단일:** 2026-07-12
**착수 조건:** SHORT 생존 판정(2026-09월, NORTH_STAR.md) **직후** — 그 전에는 이 문서에 기록만 한다.
**착수 금지 이유:** ① 판정 결과가 제거 대상 코드를 대량 결정 (SHORT 폐기 시 관련 엔진·상태·워처 통째 제거 — 지금 리팩토링하면 곧 버릴 코드를 다듬는 낭비) ② Phase B/C 관찰 기간 코드 변경 금지

## 배경

CLEANUP-R01(2026-02~04)에서 ~5,600줄 제거 완료. 이후 T0~T3 튜닝, Phase A/B, 대시보드, KIS 확장이 쌓이며 새로 진단한 부채 목록.

## 부채 목록 (심각도 순)

### 1. 포지션 추적 3중 시스템 (구조적 — R02의 본체)
```
position_manager(레거시) + short/long_position_state(단일) + multi_positions(멀티)
→ order_executor가 53개 지점에서 3계통 동기화
```
- **실증된 피해**: 이중 히스토리 기록(A3에서 수정), 가드레일 pnl=0(A2에서 수정), 인자 오매핑·in-memory desync (발견사항, 미수정)
- 방향: 단일 진실 소스로 통합. SHORT 판정 결과 반영해 범위 확정 후 설계
- KIS 확장이 `kis_long_state`로 4번째 계통을 추가했음 — 통합 설계 시 함께 고려 (단, KIS 것은 "체결 기반 fee" 원칙으로 설계돼 통합의 기준점으로 삼을 만함)

### 2. main.py 글로벌 결합 (1,345줄)
- CLEANUP-R01 2-C-2에서 `check_position_sync()`/`run_trading_cycle()`이 글로벌 변수 결합으로 분리 실패했던 부분
- 방향: runtime_state 패턴으로 글로벌 정리 후 분리 재시도

### 3. 기능 중복 (Phase C에서 먼저 다뤄질 수 있음)
- breakeven_guard(+1.5%→0%) vs T2 BE(+0.5%→+0.1%) — 역할 정리/통합 (Phase C 후보에 등재됨)

### 4. 미수정 발견사항 이관 (STRATEGY-REBUILD §8에서)
- `order_executor.py:483,498` 위치 인자 오매핑
- general/halt 청산 경로의 short_engine in-memory desync
- 가드레일 fail-open (`short_track.py:634`) — **이것만은 Phase B merge 시 선처리 권장** (1줄, 하방방어 직결)
- 가드레일 한도 하드코딩 → env화

### 5. 잔부스러기 (2026-07-12 즉시 처리됨)
- [x] 루트 `price_watcher.py` 0바이트 빈 파일 삭제
- [x] `docs/PHASE-2C-WORKORDER.md` 중복본 삭제 (work_order 쪽 커밋 보존)
- [x] `docs/IMPROVEMENT_SUGGESTIONS_REVIEW.md`, `.claude/CLAUDE.md` 커밋 보존
- WORKLOG의 죽은 참조 (api_server.py — 파일 없음) — WORKLOG는 기록물이라 수정 안 함, 참고만

## 하지 않기로 한 것

- 관찰 기간 중 어떤 리팩토링도 착수하지 않음
- trader.py/short_track.py 축소를 위한 축소 — 실증된 피해가 없는 정리는 R02에서도 후순위

---

## 2026-08-23 추가 조사 (3번째 재발 계기)

### 이번 재발: LONG 부분익절 (partial TP)
- 증상: TP1/TP2 수익이 position_history에 미기록(실제 +5,085 중 +2,883만 기록, 43% 누락) + 장부 과대복원(+18,517원)
- 뿌리: **"청산 = 포지션 종료" 가정.** 히스토리 기록이 `close_position()`에, 장부 복원이 `record_trade()`에 묶여 있어 "청산했지만 포지션 유지" 상태를 표현 못 함
- 수정 완료(`a9eabba`): partial 히스토리 기록 + 수량 비례 복원. **구조는 그대로** — R02 대상

### 정량 실측 (2026-08-23)
| 항목 | 수치 | 평가 |
|---|---|---|
| 히스토리 기록 지점 | **4개 모듈** (order_executor / multi_positions / long_position_state / short_position_state) | ❌ 분산 |
| 장부 수정 지점 | trading_stats.py 1파일 | ✅ 응집 |
| 매도 실행 경로 | 5개 호출부 → `OrderExecutor.execute_sell()` 단일 관문 | ✅ P2-REFACTOR 성과 |
| 포지션 삭제 호출 | 21곳 | ⚠️ |
| `print()` 직접 호출 | **1,156회** (TradingLogger 존재하나 7개 파일만 사용) | ❌ 분산 |

**결정적 관찰**: 통합한 영역(주문 실행)은 P2-REFACTOR 이후 버그 0건. 통합 안 한 영역(기록)만 3회 재발(7/4, 7/17, 8/23). → **리팩토링의 목표는 "코드 줄이기"가 아니라 "책임 단일화"여야 함**

### 예측된 다음 위험 지점 (전수 조사 결과)
1. **LONG DCA (분할매수)** — 구현 존재, 현재 `DCA_ENABLED=false`. 오늘 버그의 대칭("수량 증가인데 새 포지션 아님"). `record_dca_fill()`이 평단을 재계산하는데 `trading_stats.record_buy()`가 별도 기록 → 같은 "두 모듈 각자 기록" 구조. **북극성에 LONG 분할매수 도입이 예정돼 있어 켜는 순간 발현 가능**. 특히 DCA(평단 변경) + partial(평단 기준 복원) 동시 활성 시 장부 불일치
2. **KIS 분할익절** — 현재 없음(안전). `P3-LONG-DCA-TP` 설계가 주식에 이식되면 5번째 기록자로 재발
3. **`multi_positions` 이중기록** — `record_history=False`로 꺼둔 상태일 뿐, 누가 켜면 부활

### R02 목표 (재정의)
> **거래 이벤트 1건 → 기록자 1개.** 전량·부분·reconcile·DCA 어느 경로든 하나의 함수를 통과하고, 그 안에서 히스토리·장부·통계·포지션이 원자적으로 갱신된다.

부차 목표: 로그 통합 — 1,156회 전수 치환은 비효율. **①신규/수정 코드는 TradingLogger 의무화 ②분석 대상 핵심 이벤트(진입/청산/가격추적 ~50줄)만 우선 이관**. 근거: 2026-07-17 timeout 분석 시 `[SHORT_EXIT]`가 print라 trading.log에 없어 타임스탬프 없는 stdout 덤프를 파싱 → 조기포기 규칙 근거가 "시간 근사치"로 약화됨

## 시스템 파트 구분 (2026-08-23 실측, R02 작업 단위 기준)

총 30,498줄 (tests·venv 제외). 데이터 흐름 순:

```
[1] 오케스트레이션 ── main.py(1,356) + main_kis.py + cycle/(3,208)
[2] 판단          ── strategies/(5,294) + filters/(830) + analysis/(400) + ai/(3,156) + prompts/(1,022)
[3] 실행          ── trader.py(1,078) + order_executor.py(578) + adapters/kis
[4] 기록 ★        ── state/(7,300) + trading_stats.py(617)
[5] 관측          ── telegram_command_bot.py(982) + dashboard/(882) + utils/logger
[별도] 분석도구    ── scripts/(10,346) 운영 무관·읽기 전용
```

| 파트 | 상태 | 근거 |
|---|---|---|
| [3] 실행 | ✅ 건강 | P2-REFACTOR 매도 경로 7→1 통합 후 **버그 0건** |
| [2] 판단 | ⚠️ 중복 있으나 격리 | short/long/kis 각자 구현 — 서로 망가뜨리진 않음 |
| [1] 오케스트레이션 | ⚠️ main.py 글로벌 결합 | CLEANUP-R01 2-C-2에서 분리 실패 |
| **[4] 기록** | ❌ **분산, 3회 재발** | 히스토리 4모듈 / 포지션 상태 4중 / 삭제 21곳 |
| [5] 관측 | ⚠️ print 1,156회 | TradingLogger 존재하나 7파일만 사용 |

**핵심 논리**: [3]이 건강하고 [4]가 아픈 것은 우연이 아님 — [3]은 단일 관문이 있고 [4]는 없다. 새 개념(부분청산·reconcile·멀티포지션·DCA)이 들어올 때마다 [4]에서만 터진다.

### R02 작업 우선순위
1. **[4] 기록 통합** — 실피해 발생 중, 범위 명확(4지점), [3]의 성공 선례 적용
2. **[5] 로그** — 신규 코드 의무화 + 핵심 이벤트(~50줄)만 이관, 전수 치환 안 함
3. **[1] main.py 분리** — 통증은 있으나 버그로 이어지진 않음, 후순위
4. **[2] 판단 중복** — SHORT 판정 결과에 따라 재평가

⚠️ SHORT가 2026-09-19 판정에서 삭제되면 [2]·[4]에서 상당량이 통째 제거됨 (short_track 1,124줄 + short state + PriceWatcher + 가드레일) — **R02를 판정 후로 미룬 실질적 이유**

### 작업 방식 규칙 (2026-08-23 사용자 지적 반영)
사용자 지적: "필요한 부분 + 연관된 작은 범위만 확인해서 문제가 계속 생기는 것 같다" → **타당함이 입증됨**.
근거: 2026-07-17 reconcile 수정 시 "포지션이 줄어드는 모든 경로"까지 봤다면 partial을 6주 먼저 발견 가능했음. 조사 범위를 수정 범위와 함께 좁힌 것이 원인(조사는 읽기 전용이라 위험 0인데도).

> **버그 수정 3단계 의무**
> 1. 이 버그가 **깨뜨린 가정**을 명시 (예: "청산=종료")
> 2. **그 가정을 공유하는 코드를 전수 조사** (읽기 전용이므로 범위 좁히지 않음)
> 3. 수정은 좁게, **발견은 전부 기록**

이 규칙을 8/23에 적용한 결과 DCA 위험을 사전 발견함 (위 "예측된 다음 위험 지점" 참조).

### [4] 기록 파트 감사 완료 (2026-08-23) → `docs/audit/PART4-RECORD.md`
- 암묵적 가정 **41개** 추출. 최다 공유 축: "청산=포지션 종료"(5모듈), "트랙·심볼당 포지션 1개"(4모듈), "단일 프로세스·단일 스레드"(전 모듈)
- 상태 파일 중복 소유 **5건** — position_history 쓰기 4모듈 / guardrail 사건 5종 / trading_stats 쓰기 스레드 2개(락·원자적쓰기 없음) / telegram·dashboard가 모듈 우회 직접 파싱 / 고아 파일 2건
- 신규 위험 **12건**(R-01~R-12). R-02는 즉시 수정·배포 완료
- 부수 확인: `short_daily_stats`는 저장·로드 코드 자체가 없어 재시작마다 소실 / LONG 가드레일은 in-memory 전용(SHORT는 파일 영속, 비대칭) / `long_state.py`와 `long_position_state.py`는 중복 아님(전자=심볼 쿨다운, 후자=포지션 실물)

### [3] 실행 파트 감사 완료 (2026-08-23) → `docs/audit/PART3-EXECUTION.md`
- 암묵적 가정 **44개**(E01~E44), 신규 위험 **11건**(X-01~X-11), DRY_RUN/LIVE 분기 16지점 전수 기록
- **가설 정정(중요)**: "[3]은 버그 0건" 전제가 부정확. `order_executor.py`가 P2-REFACTOR 이후 받은 fix 5건이 **전부 `_cleanup_*`(=기록 층)**, `trader.py` 실행 로직 수정은 타임존 1건뿐. → **[3] 파일에서 난 버그조차 실은 [4]의 책임 부분**이었음. "기록이 문제"라는 진단을 오히려 강화
- **[3]이 건강한 실제 요인 3가지** (R02에 이식할 패턴):
  1. **거래소 호출층이 상태를 소유하지 않음** — `trader.py`는 state 파일을 읽지도 쓰지도 않고 `trading_stats`를 import조차 안 함
  2. **관문 객체 무상태 + 순서가 코드에 고정** — `OrderExecutor`는 주입 참조만 보관, 9곳에서 매번 생성해도 무해. 매수 8단계·매도 6단계가 한 함수에 나열
  3. **키워드 전용 인자(`*`)가 오매핑 원천 차단** — PART4 R-03(위치 인자 오매핑)은 `*`가 없는 함수에서만 발생
- **단, [3]도 원자성·스레드 안전은 없음** — 공유 상태 10종 중 락 보호는 로그 파일 하나뿐
- **LIVE 전환 게이트 추가 필요**: X-02 — **HALT(긴급 손절) 트랙 전체가 DRY_RUN에서 도달 불가**(`main.py:644` `if position > 0`이 DRY_RUN에선 항상 거짓, `sell_all=True`도 DRY_RUN 실패). 최후 안전망이 LIVE 첫날 초회 실행됨. 실행 이력 0회 확인. **LIVE 전 반드시 별도 검증 필요**
- X-01(set_closing 단방향 + `save_position()`의 `status="OPEN"` 하드코딩이 CLOSING 마커 삭제) — **실제 중복 청산 이력 0건 확인**, 잠재 위험으로 R02 처리

### [1] 오케스트레이션 파트 감사 완료 (2026-08-29) → `docs/audit/PART1-ORCHESTRATION.md`
- 전역 변수 **7개**(가변 5, 데드 2), `global` 선언 4곳. **`src/state/runtime_state.py`는 존재하지 않음** — 백로그의 "runtime_state 패턴 정리"는 미착수 상태였음(기록 정정)
- 암묵적 가정 **45개**(O01~O45), 위험 **12건**(O-R01~O-R12)

**감사 후 실운영 검증 결과 (2026-08-29, Fable 직접 확인)**:
| 위험 | 감사 지적 | 실측 | 판정 |
|---|---|---|---|
| O-R01 `--loop` 누락 | 실행 스크립트 5개 전부 `--loop` 없음 → PriceWatcher 미기동 | **현재 컨테이너는 `--loop` 사용, PriceWatcher 정상 기동 확인** | ✅ **2026-08-29 부분 조치** — `scripts/deploy_nas.sh` 신설(--loop·TZ·restart 정책 고정 + 배포 후 자동 검증). Dockerfile CMD/compose는 여전히 `--loop` 없음 → **R02에서 정리 필요** |
| O-R12 TZ 미주입 | Dockerfile/compose에 `TZ` 없음 → UTC 구동 | **컨테이너 TZ 미설정, UTC 확인** | ✅ **2026-08-29 조치 완료** — `-e TZ=Asia/Seoul` 적용, 두 시계 정렬 검증(`date.today()` == `datetime.now(KST)`). 원인: `trading_stats`는 컨테이너 TZ를 따르고(`date.today()`) 가드레일은 코드에 KST 박음(`datetime.now(KST)`) → TZ 미설정 시 KST 00~09시에 서로 다른 날짜 참조 |
| O-R03 `_trading_halted` 해제 불가 | 되돌리는 코드 0건 | 발동 이력 **0회** | 잠복 |

- 기타 주요: O-R02(LONG 성공 시 조기 return으로 SHORT 청산 체크 스킵 — `--loop`면 워처가 메움) / O-R07(SIGALRM TimeoutError가 `except Exception` 8곳에 삼켜지고 one-shot이라 상한 소멸) / O-R09(SHORT 매매 성공 사이클에만 `log_cycle_end` 없음 — 7/17 분석 난항과 동일 뿌리) / O-R05(`_last_scan_top_candidates`가 포지션 보유 중 영구 미갱신) / O-R08(LONG 심볼이 SHORT 스캐너 exclude에 없음 — PART3 §2-1 미결 항목의 답: **차단 없음**)
- 감사의 정정 의견: "[1]은 통증뿐, 버그로 안 이어짐"은 부정확. 결합의 본체는 전역 변수 개수가 아니라 **"프로세스가 여러 사이클을 산다"는 전제 + 트랙 순차·조기 return 구조**이며 하방방어·측정에 직접 닿음

### 인프라 메모 (2026-08-29)
- **NAS git 인증 만료**: `git pull` 시 "Invalid username or token". NAS에 `git_auth.sh` 존재. 소스가 이미 최신이면 pull 생략하고 배포 가능하나, **다음 코드 배포 전 재인증 필요**
- 배포는 이제 `ssh vpn_hodduk 'bash -s' < scripts/deploy_nas.sh [a|b|all]`로 표준화

---

## 2026-09-12 추가 (CLEANUP-R02 Phase 1 전수 조사 중 발견)

### 🟡 잠복 위험 — `short_track.reconcile_position()`이 DRY_RUN에서 포지션을 지운다

`src/strategies/short_track.py:305-311` — `if dry_run:` 분기가 "자동 정정"으로
`self._position = None` + `clear_position(reason="reconcile_cleared")`를 실행한다.

현재는 `short_cycle.py:131`이 DRY_RUN에서 `reconcile_position()`을 **호출하지 않아** 도달하지 않는다.
**호출 경로가 하나만 늘어도 SHORT가 LONG과 같은 증상**(포지션 매일 소멸)을 겪는다.

깨진 가정: *"holdings가 비어 있으면 포지션이 청산된 것"* — DRY_RUN에서 `get_holdings()`는 항상 `{}`.

→ Phase 2에서 `multi_positions.reconcile_all()` 수정 시 **함께 검토**. 지금 고치지 않는다.
→ 상세: `CLEANUP-R02-MASTER.md` §4-1-2 전수 조사표

## 2026-10-03 추가 (Phase 2 수행 중)

### ✅ 기재 정정 — 가드레일 fail-open은 이미 수정됨
백로그 §4가 `short_track.py:634` 가드레일 fail-open을 미수정으로 기재했으나,
**2026-07-17 `f240fd2`에서 이미 fail-closed로 수정됐다.**
```python
except Exception as e:
    # 북극성 1순위(하방 방어): 안전장치 상태를 모르면 진입하지 않는다 (fail-closed)
    return False, 0, f"guardrail_error_failclosed: {e}"
```
추세필터(L624-627)도 동일하게 fail-closed. → 해당 항목 종료.

### 🟡 신규 — LONG 쪽 `except: pass` 2건 (저위험, 현재 미발현)
전수 조사에서 발견. 둘 다 시간 파싱 실패 시 조용히 넘어간다.

| 위치 | 내용 | 영향 | 발현 조건 |
|---|---|---|---|
| `long_track.py:708` | DCA 중단 조건(7일 내 +3% 반등 실패) 판정을 건너뜀 → **DCA가 계속된다** | 하방방어 우회 | `LONG_DCA_ENABLED=true` (현재 false) |
| `long_track.py:819` | `hold_minutes=0`으로 처리 → **시간 기반 청산 판정이 안 걸린다** | 타임아웃 미발동 | `entry_time` 파싱 실패 (ISO 포맷이라 드묾) |

둘 다 **fail-open 성격**이다(실패 시 보수적으로 막지 않고 통과). 가드레일과 반대 방향.
→ DCA 활성화 전에 708은 반드시 처리. 819는 Phase 3에서 시간 계산 단일화 시 함께.

## 2026-10-11 추가 (C5 감사 재검증 중 발견)

### ✅ 7. 테스트가 **운영 이력 파일에 직접 쓴다** — 해결 (2026-10-11)

`archive/db/position_history.json` 149건 중 **148건이 테스트 합성 레코드**다.
실거래는 1건(`reconcile_live_cleared`, 02-12)뿐인데 `take_profit` 46건으로 보였다.

```
4건 1세트가 테스트 실행마다 추가된다 (2026-10-05 하루에 11세트 = 44건):
  take_profit      pnl 1404   entry_reason=test_buy
  test             pnl  990   entry_reason=test_0
  reconcile_cleared ×2        entry_reason=테스트 진입
모두 entry_time ≈ exit_time (보유 1초 미만) ← 실거래 불가능한 서명
```

**원인**: `src/state/position_history.py:20` `HISTORY_FILE = get_db_path(...)`가
모듈 수준 상수라서, 상태 파일 경로만 `tmp_path`로 바꾼 테스트가 히스토리는
**운영 경로에 쓴다.**

| 범인 | 비고 |
|---|---|
| `tests/test_p1_610_multi_position.py:54,79` | `entry_reason="test_buy"` |
| `tests/test_reconcile_dry_run_guard.py:51` | `entry_reason="테스트 진입"` |
| `tests/test_pnl.py` | `test`/`take_profit` 세트 |

**영향**: 위생 문제가 아니었다 — **거래가 멈출 수 있었다.**
불변식 C는 테스트 레코드를 걸러내지 않는다(`invariants.py:234-239`는 `track`과
ghost 접두사만 본다). 오염된 로컬 데이터로 돌리면:

```
C:기록대조 MAJOR 🚨 건수 -92건 / 손익 -115,207원 추가 괴리
  → BLOCKED_INVARIANT  (long_cycle.py:418, short_cycle.py:407)
  → LONG·SHORT 신규 진입 전면 차단 (청산은 허용)
```

C5도 같은 파일로 "18종 중 18종 0건"을 보고했다 (정본으로는 8종).
⚠️ **NAS 정본은 깨끗하다**(제외 0건) — 리포 옆 아카이브에서만 터졌다. 운이 좋았다:
`deploy_nas.sh`가 마운트하는 경로(`coinet-phase3/archive`)와 리포 경로가 **달라서**
NAS에서 pytest를 돌려도 운영 마운트에 닿지 않았다 (§9가 그 경로 어긋남이다).
**해결(2026-10-11)**

| 무엇 | 어디 |
|---|---|
| 재발 차단 — 테스트 세션 전체를 임시 아카이브로 격리 | `conftest.py` (신규) |
| 격리가 깨지면 즉시 실패하는 가드 | `tests/test_archive_isolation.py` (신규, 3건) |
| 이미 생긴 오염 제거 (판별은 C5와 공유) | `scripts/ops/clean_test_records.py` (신규) |
| 집계 쪽 완화 — 합성 제외 + 출처·기간·낡음 보고 | `audit_config_wiring.py` `_synthetic_why()` |

**왜 테스트 안에서는 막을 수 없었나** — 경로가 **import 시점에** 굳는다:
`paths.py:20` → `paths.py:24` → `position_history.py:20`이 전부 모듈 수준이다.
그래서 `tests/test_reconcile_dry_run_guard.py:39`의
`monkeypatch.setenv("ARCHIVE_DIR", ...)`는 **아무 일도 하지 않았다** (그 줄이 있는데도
오염됐다). conftest는 테스트 모듈보다 먼저 로드되므로 거기서만 막을 수 있다.
→ **운영 코드는 한 줄도 안 고쳤다.**

**A/B 실증**: 워크트리에 운영 파일 사본(149건)을 놓고 전체 테스트를 돌렸다.
```
conftest 있음 → 147 passed,  파일 149건 그대로 ✅
conftest 없음 →   3 failed,  파일 149 → 154건 (오염 5건) ← 가드가 정확히 잡았다
```

**정리 결과**: `position_history` 149 → **1건**(실거래만), `all_trades` 2 → 0건.
백업 `*.bak_20261011_143950` 보존. **불변식 C: MAJOR 🚨 → OK (통과)** —
경보 전체가 테스트 오염이었다.
**방향**: `append_history`에 경로를 주입할 필요도 없다 — 테스트가
**`ARCHIVE_DIR`를 `tmp_path`로 설정**하면 된다 (`src/paths/paths.py:20`). 단
`ARCHIVE_DIR`는 import 시점에 읽히므로 `monkeypatch.setenv` + 모듈 리로드 또는
conftest에서 세션 단위로 지정해야 한다. 겸사겸사 오염된 148건 정리 필요
(불변식 재계산 주의).

✅ **실증(2026-10-11)**: `ARCHIVE_DIR=<tmp> pytest tests/`로 전체 144건을 돌렸더니
오염 레코드 4건이 전부 tmp로 가고 **운영 파일은 149건 그대로**였다. 1줄로 막힌다.

### 🟡 8. 로컬 리포 `.env`가 NAS와 어긋난다 — A/B 결론이 조용히 뒤집힐 수 있다

```
로컬 리포 .env:199   SHORT_ENTRY_MODE=ai     ← 낡았다 (mtime 10/3)
NAS  .env            SHORT_ENTRY_MODE=rule   ← 운영 실제
coinet-phase3 로그   entry_mode=rule         ← 확정
```

`.env`는 gitignore(`.gitignore:47`) 대상이라 두 파일이 독립이고, `deploy_nas.sh:37`은
**NAS의** `.env`를 주입하므로 **지금은 안전하다.** 그러나 로컬 `.env`를 NAS로 복사하면
A/B 결론 *"AI 게이트 영구 제거"*(`AB-TEST-ENTRY-GATE.md:110`)가 조용히 무효화된다.

**이번 세션에서 실제로 오판을 유발했다**: `signal` 0건 조사가 "A는 rule"을 *문서*
근거로 썼고, 리포 `.env`를 보면 반대로 보여 결론을 의심해야 했다. 운영 로그로 확인함.

**방향**: ① 로컬 `.env`를 `rule`로 맞추거나 ② `.env.local-stale` 같은 이름으로
혼동을 차단. 어느 쪽이든 **"설정의 정본이 어디인가"를 한 줄로 명시**할 것.
(중간 완화: `deploy_nas.sh` 배포 후 `printenv SHORT_ENTRY_MODE` 자동 출력)

### 🔴 9. NAS 리포 옆 `archive/db`가 **7개월 전에 멈춘 잔재**다 — 감사가 이걸 읽었다

```
/volume2/.../coinet-phase3/archive/db   ← 컨테이너 마운트 = 정본 (10-03까지, 395건)
/volume2/.../coinet/archive/db          ← 🔴 last_update 2026-03-04 (215일 낡음, 227건)
<로컬 리포>/archive/db                   ← 🔴 149건 중 148건 테스트 합성 (§7)
```

`deploy_nas.sh:22-29`가 마운트하는 경로는 `/volume2/data1/my_project/**$arch**/archive`
이고 `$arch=coinet-phase3`이다. 그런데 **리포는 `/volume2/.../coinet`** 에 있다.
따라서 리포 기준(`ROOT`)으로 데이터를 찾는 도구는 전부 **잔재를 읽는다.**

**실측 — 같은 도구·같은 코드인데 데이터만 바꿔 결과가 갈렸다:**

| 읽은 데이터 | C5 0건 | 기간 |
|---|---|---|
| 정본 `coinet-phase3/archive/db` | **8종** | 2026-04-19 ~ 10-03 (395건) |
| NAS 리포 옆 `coinet/archive/db` | 12종 | 2026-01-30 ~ 03-04 |
| 로컬 리포 `archive/db` | 18종 | 2026-02-12 (운영 1건) |

**왜 7개월간 아무도 몰랐나**: 집계가 *멀쩡한 숫자*를 냈다. 에러도 경고도 없었다.
**완화(2026-10-11 적용)**: C5가 ① 정본 경로를 1순위로 보고 ② 출처·건수·기간을 항상
출력하고 ③ 최신 기록이 14일보다 낡으면 경고한다. 장부는 **히스토리와 같은 디렉터리**
에서 찾는다(서로 다른 세대를 짝지으면 "한쪽에만 있다" 탐지가 통째로 거짓이 된다).

**원인은 안 고쳤다** — 리포 옆 잔재 자체. 불변식 검사·대시보드·정정 스크립트가
같은 함정을 공유하는지 **전수 확인 필요** (읽기 전용이라 위험 0).
**뿌리**: 새 설정이 필요한 게 아니다 — **`ARCHIVE_DIR` env가 이미 있다**
(`src/paths/paths.py:20`, 기본값 `"archive"` = **cwd 상대**). 즉 도구를 **어디서
돌리느냐가** 어떤 데이터를 읽느냐를 결정해왔다.

함정이 하나 더 있다: `ensure_archive_dirs()`가 디렉터리를 **자동 생성**한다.
그래서 잔재를 지우면 도구가 빈 `archive/`를 만들고 "0건"을 멀쩡하게 보고한다.
**없는 데이터와 0건인 데이터를 구분해야 한다.**

---

## 전수 조사 — 경로 해석 지점 (2026-10-11, 읽기 전용)

깨뜨린 가정: **"도구가 읽는 데이터 = 운영 데이터"**

### 운영 런타임은 정상이다
세 컨테이너 모두 `/volume2/.../coinet-phase3/archive`를 마운트하고
(`phase3`·`kis` → `/app/archive`, `dashboard` → `/data`), **전부 `ARCHIVE_DIR` 미설정**
→ cwd(`/app`) 상대 `archive`가 마운트에 정확히 떨어진다. 운영 불변식 실측:
`A:통과 / B:검증 불가 1건 / C:MINOR(기준선 대비 drift 0)`.
> ⚠️ 조사 중 "C가 MAJOR일 수 있다"고 의심했으나 **아니었다.** 운영은 건강하다.

### 도구별 판정

| 지점 | 방식 | 판정 |
|---|---|---|
| `main.py:599` `DB_DIR/STATE_DIR` | `paths.py` (cwd 상대) | ✅ 컨테이너 cwd=/app → 마운트 |
| `scripts/score_shadow.py` | 경로를 **필수 인자**로 받음 | ✅ 가장 안전한 설계 |
| `scripts/apply_ledger_adjustment.py:79` | 기본 `/app/archive` | ✅ 호스트에선 없는 경로 → fail-loud |
| `scripts/repair_multi_position.py:134` | 기본 `/app/archive/state` | ✅ fail-loud |
| `dashboard/app.py:47` | `DATA_DIR` 기본 `/data` | ✅ 호스트엔 없음 → 빈 데이터+error (PART5 V22) |
| `scripts/replay_ledger.py:212` | 기본 `"."` (cwd) | 🟡 조용히 cwd를 읽는다 |
| `src/filters/trend_filter.py:47` | `Path("archive/state")` 하드코딩 | 🟡 `ARCHIVE_DIR` 무시. 지금은 마운트 격리라 무해 (PART4 §3 기지적) |
| `scripts/ops/live_monitor.py` | `ARCHIVE_DIR` cwd 상대, 경고 없음 | 🔴 **수정함** (아래) |
| `scripts/util/phase4_readiness.py` | `PROJECT_ROOT + ARCHIVE_DIR` | 🔴 **죽어 있었다** (아래) |

### 🔴 조사가 찾은 실제 버그 2건 — `PROJECT_ROOT`가 한 단계 어긋났다

두 파일 모두 `scripts/<하위>/`에 있는데 `dirname`을 **2번만** 한다
→ `PROJECT_ROOT`가 `scripts/`를 가리킨다. 파일을 하위 디렉터리로 옮길 때
깊이를 안 고친 탓이다.

```
phase4_readiness.py   → ModuleNotFoundError: No module named 'src'
                         **아예 돌지 않는다.** archive 경로도 `scripts/archive`(없는 경로)
live_monitor.py       → `scripts/.env`를 읽으려 해 .env가 **한 번도 로드되지 않았다**
                         게다가 레코드 **1건**짜리 아카이브로 "✅ 위험 신호 없음" 보고
                         ← 가장 나쁜 종류의 통과
```

**수정(2026-10-11)**: `dirname` 3번으로 교정 + 두 도구가 시작할 때 **데이터 출처를
먼저 출력**하게 했다. `live_monitor` 실행 결과:
```
── 데이터 출처 ──
  데이터 출처: /Users/.../coinet/archive
  레코드 1건  2026-02-12~2026-02-12
  🔴 최신 기록이 2026-02-12 — 241일 낡았다. 컨테이너가 쓰는 경로가 맞는지 확인할 것
  ⚠️ 정본이 아니다. 정본은 /volume2/.../coinet-phase3/archive
```

판정은 `scripts/data_source.py`(신규) 한 곳에 모았다 — C5의 낡음 판정도 여기서
가져간다. 같은 판정을 여러 벌 두면 갈라진다(X-08 교훈).

**`phase4_readiness.py`는 삭제했다 (2026-10-11).** import가 삭제된 모듈을 가리켰다
(`market_regime` ← `80c9f31`, `timeout_analyzer` ← `c51800d`). CLEANUP 때 호출처를
안 지운 잔재다.

되살리지 않은 이유: CLEANUP이 **의도적으로** 지운 것들이다 — TIMEOUT 세분류
(`c51800d`), DEFENSE/ATTACK 레짐 스위치(`80c9f31`, 1,694줄 삭제). 복원은
§0-1 "새 기능 추가 금지"에 걸린다.

잃은 기능 없음 — `live_monitor.py`에 독립적인 `phase4_analysis()`가 있고 정상 작동한다
(실측: "총 SHORT 거래 1건, 30건 미만 - 분석 보류"). 코드 참조도 0건이었다
(문서 언급만 있었다).

### 🟡 신규 — `coinet-kis`가 암호화폐 장부를 공유한다

```
coinet-phase3  /volume2/.../coinet-phase3/archive -> /app/archive   ARCHIVE_DIR 미설정
coinet-kis     /volume2/.../coinet-phase3/archive -> /app/archive   ARCHIVE_DIR 미설정  ← 같은 곳
```

`KIS-AB-DESIGN.md:63`은 *"아카이브 `coinet-kis-a/archive` / `coinet-kis-b/archive`
(ARCHIVE_DIR 분리)"*라 적었으나 **실제로는 분리돼 있지 않다.** 증거 — 운영
`position_history.json`에 주식 거래가 섞여 있다:

```
track 분포   SHORT 377 / LONG 17 / **KIS_LONG 1**
심볼         069500 (KODEX 200)   ← KRW- 아닌 유일한 심볼
```

**지금은 영향이 작다**: 불변식 C는 `track in ("LONG","SHORT")`만 세므로
(`invariants.py:237`) `KIS_LONG`은 집계에서 빠진다. 1건이라 무해하다.
**실전 전환 시 건수 대조가 조용히 어긋난다.** 장부 4층 분리 원칙
(`project_ledger_principles`) 위반이기도 하다.
또한 `trend_filter.py:47` 하드코딩이 여기서 의미를 갖는다 — KIS와 암호화폐가
같은 `archive/state`를 쓰므로 `trend_filter_*.json`을 **공유**한다.

**방향**: KIS 실전 전환 **전에** `ARCHIVE_DIR`를 실제로 분리하고, 불변식 C가
`KIS_LONG`을 어떻게 다룰지 정한다(별도 집계 or 명시적 제외). 설계 문서도 정정.

### ✅ 잔재 디렉터리 이름 변경 — 완료 (2026-10-11, 사용자 실행)

`/volume2/.../coinet/archive` (20M, db·logs·reports·state, `last_update 2026-03-04`)

안전 검증 완료:
- **어떤 컨테이너도 마운트하지 않는다** (`docker inspect` 전수 확인)
- coinet 관련 cron은 **전부 주석 처리**됨 (활성은 `coinet-phase3/dump_logs.sh` 하나, 무관)

```bash
ssh vpn_hodduk 'cd /volume2/data1/my_project/coinet && mv archive _stale_archive_20260304'
# 되돌리기
ssh vpn_hodduk 'cd /volume2/data1/my_project/coinet && mv _stale_archive_20260304 archive'
```
sudo는 불필요했다 — 부모가 `drwxrwxrwx`이고 대상 소유자가 접속 사용자(`ddongwonzz`)다.

**변경 후 확인 (2026-10-11)**
```
coinet/archive                       없음  ✅
coinet/_stale_archive_20260304       존재  (20M, Jan 30 생성)
coinet-phase3/archive/db/..._history 196,965 bytes Oct 8  ← 정본 무변경
컨테이너                              phase3 / kis / dashboard 3개 전부 Up
불변식                                A 통과 / B 검증불가 1건 / C MINOR(drift 0)  ← 변동 없음
archive 경로 관련 에러                없음
빈 archive 재생성                     없음 (아직 아무도 리포에서 도구를 안 돌렸다)
```

⚠️ **이름 변경만으로는 끝이 아니다.** `ensure_archive_dirs()`가 디렉터리를
**자동 생성**하므로, 누가 리포에서 도구를 돌리면 빈 `archive/`가 생기고 "0건"이
보고된다. 그래서 **출처 보고가 선행 조건이었다** — "파일이 없다 = 빈 아카이브다"를
외친다. 단 **그 가드는 아직 NAS에 없다**: 이 브랜치가 `main`에 머지되고
`deploy_nas.sh`(= `git pull origin main`)가 돌아야 적용된다.

---

## 2026-11-28 추가 — AI 차단 중 발견

### B-2811-1. `long_track.py:795` 하드코딩 AI 임계값 (잠복)

```python
# 조건 4: AI SELL + confidence >= 70
if ai_decision == "SELL" and ai_confidence >= 70:   # <- 하드코딩
```

`evaluate_dca()` 안의 DCA 중단 조건이다. **`LONG_EXIT_MIN_AI_CONF` 로 제어되지 않는다.**
지금은 `DCA_ENABLED=false` 라 안 돌지만 **DCA 를 켜는 순간 되살아난다.**

2026-11-07 에 "AI 청산을 101 로 막았다"고 기록한 것은 청산 경로(1098행)에만 해당한다.
`long_track.py:655` 에도 하드코딩 70 이 있으나 그쪽은 **로그 전용**(`[Long][AI_REF] ... 차단 안 함`)이다.

**조치안**: DCA 를 켜기 전에 이 값을 설정으로 빼거나, `exit_min_ai_conf` 를 재사용한다.

### B-2811-2. 비밀값이 git 에 남아 있다 (🔴 최우선)

`.env.bak_20261011_prereorg` 가 추적되어 **origin/main 에 있다.** 2026-11-07 에
발견해 보고했으나 처리하지 않았다. 2026-11-28 에 Groq 가 키 노출을 통보했다.

**인과를 단정하지 않는다** — 저장소는 PRIVATE 이고 GitHub 비밀 스캔은 꺼져 있어,
Groq 가 어떻게 알았는지 설명되지 않는다. 다른 경로일 수 있다.

```
[ ] 키 전부 재발급 (Groq·Gemini·OpenAI·Telegram)
[ ] .env.bak* 추적 제거 + .gitignore 추가
[ ] 커밋 이력 정리 (되돌릴 수 없음 — 확인 후)
[ ] GitHub 비밀 스캔 켜기
```

### B-2811-3. AI 호출이 결과를 쓰지 않는 채로 돌고 있었다

`AI_PROVIDER=groq` 로 매시 배치 호출을 하면서 **결과를 소비하는 경로가 하나도 없었다**
(진입은 momentum 이 앞에서 반환, 청산은 101 로 차단, DCA 는 꺼짐, SHORT 는 정지).
비용과 오류만 발생했다. 2026-11-28 에 `AI_PROVIDER=disabled` 로 차단했다.

**교훈**: 설정이 켜져 있다고 해서 그 결과가 쓰이는 것은 아니다.
"무엇이 켜져 있나"가 아니라 **"그 출력을 누가 읽나"** 를 확인해야 한다.
(CLAUDE.md 원칙 4-4: 존재하는 코드와 실행되는 코드를 구분한다 — 그 변형이다)
