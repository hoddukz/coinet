<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/WORKLOG.md -->

# coinet 워크로그

## 긴급 처리 필요 (없음)
현재 긴급 이슈 없음

---

## 오류/수정사항/해야할 작업

### 테스트 미완료
- [ ] P1-501: NAS 테스트 (TC5.1, TC5.3 - LIVE_CONFIRM 환경변수)
- [ ] P1-502: NAS 테스트 (rowcount, mtime 검증 - DB seed 저장)
- [ ] P1-507: NAS 테스트 (에러 리포트 저장 확인)

### 후속 작업 후보 (미착수)
- [ ] P1-509: Ollama Provider Skeleton (비활성 상태로 뼈대만)
- [ ] P1-510: LLM 결과 정규화 레이어 (action enum 강제, confidence clamp)
- [ ] P1-511: LLM 비교 로그 (Gemini vs Local, DRY RUN only)
- [ ] 에러 리포트 텔레그램 즉시 전송 기능
- [ ] 로그 로테이션/삭제 정책

---

## 날짜별 작업 내역

### 2026-01-14 (오늘)
- **P1-508-R01-00**: LLM Provider 확장 대비 구조 정비
  - `disabled_provider.py` 신규 생성 (항상 HOLD 반환)
  - `__init__.py` 수정: `LLM_PROVIDER` 환경변수 지원, `disabled` 옵션 추가
  - `.env.example` 수정: 미래 LLM 설정 주석 추가 (OLLAMA_BASE_URL 등)
  - Provider 선택 우선순위: 파라미터 → LLM_PROVIDER → AI_PROVIDER → gemini
  - 상태: ✅ 완료 (커밋 대기)

### 2026-01-13
- **P1-507**: 에러 발생 즉시 Error Report 저장
  - `error_reporter.py` 신규 모듈
  - `sys.excepthook` + `threading.excepthook` 설치
  - 민감정보 화이트리스트 필터링
  - 저장 경로: `logs/errors/YYYYMM/error_*.log`
  - 상태: ✅ 완료 (83ebb87)

- **P1-506**: daily_report.sh 개선 - 크론/수동 모드 분리
  - 기본 실행: 콘솔 출력만 (옵션 안내 포함)
  - `--save-only`: 저장만 (크론용)
  - `--save`: 저장 + 콘솔 출력
  - 저장 경로: `logs/reports/daily/YYYYMM/`
  - 상태: ✅ 완료 (30d6f8f)

- **P1-504**: 운영 안정성 및 관측성 강화 묶음
  - `scripts/` 디렉토리 생성 및 스크립트 이동
  - `whyhold.sh` 파일 저장 옵션 추가
  - `daily_report.sh` 24시간 요약 리포트
  - `migrate_ohlcv_pk.py` DB 스키마 마이그레이션
  - `rebuild.sh` Docker 재빌드 스크립트
  - HOLD BudgetContext 로그 강화 (min_order, can_buy, INSUFFICIENT_KRW)
  - 상태: ✅ 완료 (d2856d8)

- **P1-503**: LIVE 운용 관측 가시성 강화
  - DecisionContext 로그 추가 (mode, trend, ma_alignment, rsi)
  - BudgetContext 로그 추가 (total_krw, max_buy_ratio, limit_applied)
  - BUY_PREVIEW / HOLD_SUMMARY 로그 추가
  - 상태: ✅ 완료 (d4dcaf1)

### 2026-01-12
- **P1-502**: DB empty fallback 시 OHLCV 영속 저장
  - `market_analyzer.py` 수정: DB 비어있을 때 수집 데이터 저장
  - 상태: ✅ 완료 (64af96e)

- **P1-501**: LIVE_CONFIRM 환경변수 비대화형 승인 지원
  - Docker detached 모드 지원
  - EOFError 안전 처리
  - 상태: ✅ 완료 (b2ae2bc)

- Dockerfile merge conflict 해결
- docker 명령어 오류로 생성된 쓰레기 파일 삭제

### 2026-01-10
- P0 패치 완료 및 P1-107 live test 설정
- Dockerfile 주기 실행 추가 (10분 간격)

### 2025-12-30
- 전략 최적화 완료 및 dry-run 테스트
- BudgetManager 추가 (4:3:3 포트폴리오)
- 포트폴리오 구조 40/30/30으로 변경
- 트레일링 스탑 추가
- 크래시 필터 포함 트레이딩 봇 핵심 모듈 추가

### 2025-12-29
- 첫 커밋: 로컬 환경 설정

---

## 완료된 작업 이력

| 날짜 | 작업번호 | 제목 | 커밋 |
|------|----------|------|------|
| 2026-01-14 | P1-508 | LLM Provider 확장 대비 구조 정비 | (대기) |
| 2026-01-13 | P1-507 | 에러 발생 즉시 Error Report 저장 | 83ebb87 |
| 2026-01-13 | P1-506 | daily_report.sh 크론/수동 모드 분리 | 30d6f8f |
| 2026-01-13 | P1-504 | 운영 안정성 및 관측성 강화 묶음 | d2856d8 |
| 2026-01-13 | P1-503 | LIVE 운용 관측 가시성 강화 | d4dcaf1 |
| 2026-01-12 | P1-502 | DB empty fallback OHLCV 저장 | 64af96e |
| 2026-01-12 | P1-501 | LIVE_CONFIRM 환경변수 지원 | b2ae2bc |
