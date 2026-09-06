<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/STATUS.md -->

# 상황판 (관제탑)

> **매 세션 시작 시 이 파일부터 읽는다. 매 세션 마감 시 갱신한다.**
> 세부 내용은 넣지 않는다 — 상태 한 줄 + 링크만. 1페이지 유지.
> 방향·판정 기준은 [NORTH_STAR.md](NORTH_STAR.md) (헌법, 이 문서보다 우선)

**최종 갱신:** 2026-09-06

## 갈래별 현재 위치 (상한 3개)

| 갈래 | 상태 | 상세 |
|---|---|---|
| ① 전략 재건 | **SHORT 배제·관측모드 확정 (9/5)** — 4개월 153거래 EV 음수 지속, A/B 표본부족(4/6건)으로 우열 불가. 튜닝 금지, 정기점검 시 곁눈질만. 9/19 컨테이너 1개로 정리 | [NORTH_STAR §운영규칙4](NORTH_STAR.md) |
| ② KIS 주식 | **🛑 전략 연구 HOLD 확정 (9/6)** — 추세추종 엣지는 실재(동일노출 벤치마크 대비 +8.8~10.1%p)하나 **정수 주식 실행 불가**(목표 30종목 중 9~19종목만 체결, 1억원도 동일). MDD 12.5%→27~33%로 북극성 위반. 모의투자 컨테이너는 유지 | [LONG-STRATEGY-DECISION](work_order/LONG-STRATEGY-DECISION.md), [NORTH_STAR §Research Stop Rule](NORTH_STAR.md) |
| ③ 운영지원 (+파트 감사) | 대시보드 v1.2 (현금 자체계산 + 장부 드리프트 상시표시), 섀도 5일 누적(470레코드): **우세 소멸, 사실상 동률** (1h: Groq 46.5% vs GPT 46.9%) — 첫날 신호는 소표본 노이즈였음 | `scripts/score_shadow.py` |

## 예정된 판정·데드라인

| 날짜 | 이벤트 |
|---|---|
| **9/19** | **A/B 중 EV 우위 1개만 존치, 나머지 컨테이너 정리** (판정 아님 — 정리 작업) |
| 2027 상반기(예상) | SHORT 100거래 도달 시 자동 재판정 / EV +0.2%↑ 시 조기 복권 |
| ~7/27 전후 | KIS 모의투자 판정 → 소액 실전 전환 결정 (연휴로 장일 기준 계산) |

## 대기 중인 결정·백로그

- **파트별 감사 진행 중** (R02 선행, 읽기 전용): [4] 기록 ✅ `docs/audit/PART4-RECORD.md` / [3] 실행 ✅ `docs/audit/PART3-EXECUTION.md` / [1] 오케스트레이션 ✅ `docs/audit/PART1-ORCHESTRATION.md` / 남은 [5] 관측 / [2] 판단은 9/19 판정 후
- **LIVE 게이트 신규**: X-02 HALT 트랙이 DRY_RUN에서 도달 불가 — LIVE 전 별도 검증 필수

- Phase C 검토 후보 (조기포기·부분익절 등) → [마스터플랜 §5](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- **trading_stats 장부 드리프트 -223K 원인 수사** (거래 0건 날 -62K 증발 단서) → B merge 시, [마스터플랜 §8](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- 코드 부채 (포지션 3중 시스템 등) → SHORT 판정 후, [CLEANUP-R02-BACKLOG](work_order/CLEANUP-R02-BACKLOG.md)
- LONG 분할매수 설계 → Phase C 이후, [P3-LONG-DCA-TP](work_order/P3-LONG-DCA-TP.md)
- LIVE 체크리스트 (WAL/dedup/api-close/WebSocket) → [WORKLOG](WORKLOG.md) LIVE 섹션

## 다음 세션 첫 작업

> **9/6 확정: 전략 연구 전면 중단.** 주식·코인 모두 새 백테스트·파라미터 탐색 금지.
> 판단 기준은 [NORTH_STAR §검증 종료 조건](NORTH_STAR.md) — "이 발견이 북극성을 위협하는가?"

1. **🔴 R01-C: ETH 사이징 추적** — LONG 예산 150,000원인데 실제 주문 26,440원(17.6%). **코드 수정 없이 흐름만 추적**(budget → 가용현금 → sizing → 주문). 전략 연구 아님, 시스템 감사 → [COIN-AUDIT-R01](work_order/COIN-AUDIT-R01.md)
   - ⚠️ **"버그냐 설계냐"로 끝나지 않음.** 설계대로라면 → 이 설계가 111일 2거래(=판정까지 3년)를 만든다는 뜻 → 별도 판단 필요 ([NORTH_STAR §표본 획득 속도](NORTH_STAR.md))
2. **9/19 A/B 정리** — 컨테이너 1개로 복귀 (판정 아님, 정리 작업). 13일 남음
3. 대시보드 드리프트 -291,935원 분해 — 표시 버그(KIS 모의거래가 코인 현금에 혼입) vs 실제 장부 증발. ※ 오늘 감사(`position_history.json`)와는 **다른 파일**(`trading_stats.json`)이라 감사 결과 오염 아님
4. [2] 판단 파트 감사 (9/19 이후) — [5] 관측은 완료됨


## 운영 메모 (자주 쓰는 것)

- NAS 컨테이너 4개 (A/B 기간 한시): `coinet-phase3`(A, rule) / `coinet-phase3b`(B, ai, env `.env.b`, 아카이브 `coinet-phase3b/archive`) / `coinet-kis`(주식 모의, env `/volume2/.../coinet/.env.kis`, 소스 worktree `coinet-kis-src`) / `coinet-dashboard`
- 배포: git pull → `docker build --network host` → `docker rm -f` + `docker run --env-file` (restart로는 env 반영 안 됨)
- **배포 후 핵심 env 확인 필수**: `docker exec <컨테이너> printenv SHORT_BREAKEVEN_TRIGGER_PCT AI_SHADOW_ENABLED TREND_FILTER_RATIO_THRESHOLD_SHORT`
- 로그 로테이션: 컨테이너 3개 전부 적용 완료 (7/17)
- **컨테이너 TZ=Asia/Seoul 적용 완료(8/29)** — 배포는 `scripts/deploy_nas.sh` 사용(--loop·TZ 자동). ⚠️NAS git 인증 만료 상태, 코드 배포 전 재인증 필요

- AI 게이트 존치 판정 기준 확정 (NORTH_STAR §운영규칙 4 — SHORT 판정일에 동시 판정)
