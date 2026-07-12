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
