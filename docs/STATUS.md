<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/STATUS.md -->

# 상황판 (관제탑)

> **매 세션 시작 시 이 파일부터 읽는다. 매 세션 마감 시 갱신한다.**
> 세부 내용은 넣지 않는다 — 상태 한 줄 + 링크만. 1페이지 유지.
> 방향·판정 기준은 [NORTH_STAR.md](NORTH_STAR.md) (헌법, 이 문서보다 우선)

**최종 갱신:** 2026-09-05

## 갈래별 현재 위치 (상한 3개)

| 갈래 | 상태 | 상세 |
|---|---|---|
| ① 전략 재건 | **SHORT 배제·관측모드 확정 (9/5)** — 4개월 153거래 EV 음수 지속, A/B 표본부족(4/6건)으로 우열 불가. 튜닝 금지, 정기점검 시 곁눈질만. 9/19 컨테이너 1개로 정리 | [NORTH_STAR §운영규칙4](NORTH_STAR.md) |
| ② KIS 주식 | **W2 모의투자 — 첫 거래 익절** (KODEX200 +98,721원/+10.26%, 7/15). ⚠️청산가 118,130 실세 여부 연휴 후 검증. **휴장일 API 자동화 완료** (CTCA0903R, 3단 폴백 — 7/17~19 연휴 자동 인식, 사람 개입 불필요) | [KIS-ADAPTER-W1-R01](work_order/KIS-ADAPTER-W1-R01.md), 브랜치 `kis/adapter-skeleton` |
| ③ 운영지원 (+파트 감사) | 대시보드 v1.2 (현금 자체계산 + 장부 드리프트 상시표시), 섀도 5일 누적(470레코드): **우세 소멸, 사실상 동률** (1h: Groq 46.5% vs GPT 46.9%) — 첫날 신호는 소표본 노이즈였음 | `scripts/score_shadow.py` |

## 예정된 판정·데드라인

| 날짜 | 이벤트 |
|---|---|
| 9/19 | A/B 중 EV 우위 1개만 존치, 나머지 컨테이너 정리 (판정 아님 — 정리 작업) |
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

1. **LONG 집중 전환** — KIS 주식 설정 재검토 (백테스트에서 현행 눌림목이 6전략 중 꼴찌 CAGR 0.99%, 추세추종이 31년 위기 4개 방어하며 유일하게 B&H 상회)
2. 중단된 백테스트 재개 (`scripts/backtest_long_robustness.py` — 시작시점 무작위화, 사용량 한도로 중단됨)
3. 대시보드 드리프트 -291,935원 분해 (KIS 모의거래가 코인 현금에 섞이는 표시 버그 vs 실제 장부 증발)
4. [5] 관측 파트 감사 (마지막 남은 파트)


## 운영 메모 (자주 쓰는 것)

- NAS 컨테이너 4개 (A/B 기간 한시): `coinet-phase3`(A, rule) / `coinet-phase3b`(B, ai, env `.env.b`, 아카이브 `coinet-phase3b/archive`) / `coinet-kis`(주식 모의, env `/volume2/.../coinet/.env.kis`, 소스 worktree `coinet-kis-src`) / `coinet-dashboard`
- 배포: git pull → `docker build --network host` → `docker rm -f` + `docker run --env-file` (restart로는 env 반영 안 됨)
- **배포 후 핵심 env 확인 필수**: `docker exec <컨테이너> printenv SHORT_BREAKEVEN_TRIGGER_PCT AI_SHADOW_ENABLED TREND_FILTER_RATIO_THRESHOLD_SHORT`
- 로그 로테이션: 컨테이너 3개 전부 적용 완료 (7/17)
- **컨테이너 TZ=Asia/Seoul 적용 완료(8/29)** — 배포는 `scripts/deploy_nas.sh` 사용(--loop·TZ 자동). ⚠️NAS git 인증 만료 상태, 코드 배포 전 재인증 필요

- AI 게이트 존치 판정 기준 확정 (NORTH_STAR §운영규칙 4 — SHORT 판정일에 동시 판정)
