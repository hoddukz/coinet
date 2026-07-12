<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/STATUS.md -->

# 상황판 (관제탑)

> **매 세션 시작 시 이 파일부터 읽는다. 매 세션 마감 시 갱신한다.**
> 세부 내용은 넣지 않는다 — 상태 한 줄 + 링크만. 1페이지 유지.
> 방향·판정 기준은 [NORTH_STAR.md](NORTH_STAR.md) (헌법, 이 문서보다 우선)

**최종 갱신:** 2026-07-12

## 갈래별 현재 위치 (상한 3개)

| 갈래 | 상태 | 상세 |
|---|---|---|
| ① 전략 재건 | **Phase B 관찰 중** (7/12 배포: B1 필터 + T2 복구 + 섀도) | [STRATEGY-REBUILD-MASTER-R01](work_order/STRATEGY-REBUILD-MASTER-R01.md) |
| ② KIS 주식 | W1 완료 (골격+LONG v0, 테스트 63개) — **키 연결 테스트 대기** | [KIS-EXPANSION-MASTER-R01](work_order/KIS-EXPANSION-MASTER-R01.md), 브랜치 `kis/adapter-skeleton` |
| ③ 운영지원 | 대시보드 가동 중 (http://100.81.3.49:8080), 섀도 채점기 완성 | [DASHBOARD-V1-R01](work_order/DASHBOARD-V1-R01.md), `scripts/score_shadow.py` |

## 예정된 판정·데드라인

| 날짜 | 이벤트 |
|---|---|
| ~7/15-17 | Phase B 관찰 판정 (에러 0 + 필터/T2 동작) → main merge |
| ~7/17-24 | Phase C 측정 (30거래) → 파라미터 1~2개 확정 = "최종 설정" |
| **판정일: 최종설정+100거래 또는 8주 (늦어도 9월 중하순)** | **SHORT 생존 판정** — 기준은 NORTH_STAR §운영규칙 (기계적 적용) |
| KIS: 모의투자 1~2주 후 | 소액 실전 전환 판정 |

## 대기 중인 결정·백로그

- Phase C 검토 후보 (조기포기 규칙·부분 익절 등) → [마스터플랜 §5](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- 코드 부채 (포지션 3중 시스템 등, **SHORT 판정 후 착수**) → [CLEANUP-R02-BACKLOG](work_order/CLEANUP-R02-BACKLOG.md)
- 미수정 발견사항 (fail-open 가드레일은 B merge 시 선처리 권장) → [마스터플랜 §8](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- LONG 분할매수 설계 (Phase C 이후 백테스트 거쳐) → [P3-LONG-DCA-TP](work_order/P3-LONG-DCA-TP.md)
- LIVE 전환 체크리스트 (WAL/dedup/api-close/WebSocket) → [WORKLOG](WORKLOG.md) LIVE 섹션

## 다음 세션 첫 작업

1. **KIS 키 연결 테스트** (사용자가 사무실에서 키 가져오면) — 토큰 발급 + 삼성전자 현재가 1회 → 어댑터 TODO 7개 실검증
2. 섀도 채점 스팟체크 (`scripts/score_shadow.py` — 첫 실채점 결과 확인)
3. Phase B 관찰 로그 점검 (~7/15 판정 준비)

## 운영 메모 (자주 쓰는 것)

- NAS 배포: `ssh vpn_hodduk` → git pull → `docker build --network host` → `docker rm -f` + `docker run --env-file` (restart로는 env 반영 안 됨)
- **배포 후 핵심 env 확인 필수**: `docker exec coinet-phase3 printenv SHORT_BREAKEVEN_TRIGGER_PCT AI_SHADOW_ENABLED TREND_FILTER_RATIO_THRESHOLD_SHORT` (7/12 env 소실 사고 교훈)
- 다음 컨테이너 재생성 시 `--log-opt max-size=50m` 추가할 것
