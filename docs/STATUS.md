<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/STATUS.md -->

# 상황판 (관제탑)

> **매 세션 시작 시 이 파일부터 읽는다. 매 세션 마감 시 갱신한다.**
> 세부 내용은 넣지 않는다 — 상태 한 줄 + 링크만. 1페이지 유지.
> 방향·판정 기준은 [NORTH_STAR.md](NORTH_STAR.md) (헌법, 이 문서보다 우선)

**최종 갱신:** 2026-07-17 (2차)

## 갈래별 현재 위치 (상한 3개)

| 갈래 | 상태 | 상세 |
|---|---|---|
| ① 전략 재건 | **Phase B 판정 통과·merge 완료 (7/17) → Phase C 측정 시작** — 30거래 누적 후 파라미터 확정. fail-closed 가드레일 선처리 완료 | [STRATEGY-REBUILD-MASTER-R01](work_order/STRATEGY-REBUILD-MASTER-R01.md) |
| ② KIS 주식 | **W2 모의투자 — 첫 거래 익절** (KODEX200 +98,721원/+10.26%, 7/15). ⚠️청산가 118,130 실세 여부 연휴 후 검증. **휴장일 API 자동화 완료** (CTCA0903R, 3단 폴백 — 7/17~19 연휴 자동 인식, 사람 개입 불필요) | [KIS-ADAPTER-W1-R01](work_order/KIS-ADAPTER-W1-R01.md), 브랜치 `kis/adapter-skeleton` |
| ③ 운영지원 | 대시보드 v1.2 (현금 자체계산 + 장부 드리프트 상시표시), 섀도 5일 누적(470레코드): **우세 소멸, 사실상 동률** (1h: Groq 46.5% vs GPT 46.9%) — 첫날 신호는 소표본 노이즈였음 | `scripts/score_shadow.py` |

## 예정된 판정·데드라인

| 날짜 | 이벤트 |
|---|---|
| 7/17~ | **Phase C 측정 중** (30거래 누적 대기) → "최종 설정" 확정 |
| **늦어도 9월 중하순** | **SHORT 생존 판정** — 거래 희소해져 8주 시간상한에 걸릴 가능성 높음 (설계대로) |
| ~7/27 전후 | KIS 모의투자 판정 → 소액 실전 전환 결정 (연휴로 장일 기준 계산) |

## 대기 중인 결정·백로그

- Phase C 검토 후보 (조기포기·부분익절 등) → [마스터플랜 §5](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- **trading_stats 장부 드리프트 -223K 원인 수사** (거래 0건 날 -62K 증발 단서) → B merge 시, [마스터플랜 §8](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- 코드 부채 (포지션 3중 시스템 등) → SHORT 판정 후, [CLEANUP-R02-BACKLOG](work_order/CLEANUP-R02-BACKLOG.md)
- LONG 분할매수 설계 → Phase C 이후, [P3-LONG-DCA-TP](work_order/P3-LONG-DCA-TP.md)
- LIVE 체크리스트 (WAL/dedup/api-close/WebSocket) → [WORKLOG](WORKLOG.md) LIVE 섹션

## 다음 세션 첫 작업 (연휴 중 가능 순)

1. **trading_stats 장부 드리프트 -223K 원인 수사** (착수 가능 — 거래 0건 날 -62K 증발 단서)
2. **timeout pnl 곡선 분석 도구** (Phase C 조기포기 규칙 임계값 결정용, 읽기 전용)
3. 백테스트 사전 스크리닝 준비 (Phase D 방식 — 조기포기·부분익절 3구간 검증)
4. (월 7/20 개장 후) KODEX200 청산가 118,130 검증 + KIS 모의 재개 확인

## 운영 메모 (자주 쓰는 것)

- NAS 컨테이너 3개: `coinet-phase3`(코인봇, main) / `coinet-kis`(주식 모의, env `/volume2/.../coinet/.env.kis`, 소스 worktree `coinet-kis-src`) / `coinet-dashboard`
- 배포: git pull → `docker build --network host` → `docker rm -f` + `docker run --env-file` (restart로는 env 반영 안 됨)
- **배포 후 핵심 env 확인 필수**: `docker exec <컨테이너> printenv SHORT_BREAKEVEN_TRIGGER_PCT AI_SHADOW_ENABLED TREND_FILTER_RATIO_THRESHOLD_SHORT`
- 로그 로테이션: 컨테이너 3개 전부 적용 완료 (7/17)
- 컨테이너는 UTC — 시간 판정 코드는 반드시 명시적 KST 사용 (7/13 KIS 버그 교훈)

- AI 게이트 존치 판정 기준 확정 (NORTH_STAR §운영규칙 4 — SHORT 판정일에 동시 판정)
