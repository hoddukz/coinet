<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/WORKLOG.md -->

# coinet 워크로그

## 긴급 처리 필요 (없음)
현재 긴급 이슈 없음 (Phase 0 핫픽스 적용 완료)

---

## 오류/수정사항 (리팩토링 시 수정)

### 2026-09-06 Coin Audit R01 발견 (→ [COIN-AUDIT-R01](work_order/COIN-AUDIT-R01.md))
- [ ] **🔴 R01-C: LONG 사이징 추적** — LONG 예산 150,000원인데 ETH 실제 주문 26,440원(17.6%). 설계대로인지 버그인지 미확인. **다음 세션 첫 작업**. 코드 수정 없이 흐름 추적만 (budget → 가용현금 → sizing → 주문)
- [ ] **TP1/TP2 히스토리 누락이 과거 데이터를 계속 왜곡** — 2026-08-23에 코드는 고쳤으나 그 이전 거래 기록은 여전히 부분 청산분만 남아 있음. 이 히스토리로 수익률을 계산하면 **전략이 과소평가됨**(ETH: 기록 +2,883원 vs 실제 +2,883~5,884원). 과거 데이터 분석 시 매번 보정 필요
- [ ] **`audit_coin_long.py` 벤치마크가 분할익절 미반영** — 진입액을 청산일까지 고정. 엄밀한 동적 동일노출이 아님 (R01-B, 후순위)
- 관측 사실: Time Exposure 29.7% vs **Capital Exposure 2.5%** (12배 격차) / 최소주문금액 문제 0건 / 표본 2건이라 판정 불가

### 리포트/통계 버그
- [x] **PnL 수수료 반영** — `trading_stats.record_trade()`에 `sell_fee` 파라미터 추가, `order_executor`에서 매도 수수료 전달 ✅
- [ ] **일일 손익 vs 총 자산 불일치** — 일일 손익은 실현(매도 완료)만 집계, 총 자산은 미실현(보유 코인 평가) 포함. "1승 +0원인데 총 자산 감소" 같은 혼동 유발
- [ ] **PnL=0 승/패 분류** — `pnl >= 0`이면 무조건 승. 본전(0원)도 승 처리됨. 무승부 분리 또는 수수료 반영 후 재판정 필요

### P2-REFACTOR 전면 리팩토링 (작업명세: `docs/work_order/P2-REFACTOR-R01-01.md`)
- [x] Phase 0: DRY_RUN CLOSING recovery 잔고 복원 핫픽스 ✅ (2026-03-04, `9190a57`)
- [ ] Phase 1: AppConfig + PositionService + Lock + Gateway — 브랜치 `phase1` (`164dfce`)
  - `src/config/app_config.py` — 환경변수 단일 진입점 (167줄)
  - `src/services/position_service.py` — 포지션 SSOT + threading.Lock (624줄)
  - `src/gateway/market_data_gateway.py` — 시세 캐시 게이트웨이 (186줄)
  - `src/gateway/snapshot_reader.py` — state 파일 스냅샷 리더 (130줄)
  - `gateway_main.py` — 게이트웨이 메인 (175줄)
  - `order_executor.py` — PositionService 사용으로 교체 (124줄 변경)
  - 테스트 인프라: `docker-compose.test.yml`, `envs/phase*.env`, `scripts/verify_phase.sh`, `scripts/compare_phases.sh`
- [ ] Phase 2: pending_orders 만료 지정가 주문 처리 — 브랜치 `phase2` (`30dc25c`)
  - `src/cycle/short_cycle.py` — pending_orders 연결 (80줄 추가)
- [ ] Phase 3: DRY_RUN get_holdings → PositionService 위임 — 브랜치 `phase3` (`7acf8c1`)
  - `src/trader.py` — DRY_RUN 분기 제거, PositionService 위임 (8줄 변경)
- [ ] Phase 4: main.py 분리 — 브랜치 `phase4` (`7de1fdb`)
  - `src/state/runtime_state.py` — 전역 변수 분리 (43줄 신규)
  - `src/utils/candle_utils.py` — 4h 캔들 키 유틸 (28줄 신규)
  - `src/utils/pyupbit_patch.py` — pyupbit 패치 코드 분리 (30줄 신규)
  - `main.py` — 18줄 감소
- [ ] Phase 5: 테스트 커버리지 — 브랜치 `phase5` (`3522569`)
  - `tests/test_position_service.py` — PositionService 10개 테스트 케이스 (272줄)
  - `tests/conftest.py` — 싱글톤 리셋 fixture (39줄)

### P1-630: REST API 서버 (웹 대시보드 연동)
- [x] API 서버 구현 (`api_server.py`) — Flask, read-only state 접근
- [x] Phase별 테스트 컨테이너 API (포트 8771~8775)
- [x] GET 3개 엔드포인트 phase1~5 전부 정상 동작 확인 (2026-03-05)
- [ ] `bot.status: unknown` 이슈 — 포지션 state 파일 미존재 시 unknown 표시. 잔고/PnL/히스토리는 정상. 판단 기준을 `trading_stats.json` mtime 기반으로 변경 검토
- [ ] POST /api/close, /api/close-all — Phase 테스트 완료 후 추가 예정
- API 문서: `docs/api_reference.md`

---

## ⚠️ 중요: LIVE 모니터링 확인 필요 사항

### 1. NAS Cron 경로 확인 (필수)
```bash
# /etc/crontab 내용
0 9,21 * * *   root    cd /volume2/data1/my_project/coinet && /usr/bin/python3 scripts/live_monitor.py --daily >> ./logs/cron_monitor.log 2>&1
0 */2 * * *    root    cd /volume2/data1/my_project/coinet && /usr/bin/python3 scripts/live_monitor.py --check-risk >> ./logs/cron_monitor.log 2>&1
```
- **경로**: `/volume2/data1/my_project/coinet` (NAS 실제 경로와 일치하는지 확인)
- **Python**: `/usr/bin/python3` (Synology에서 python3 위치 확인)
- **로그 디렉토리**: `./logs/` 존재 여부 확인

### 2. 데이터 파일 위치 (혼동 주의)
| 파일 | 위치 | 용도 |
|------|------|------|
| `position_history.json` | `archive/db/` | 거래 히스토리 (Phase 4 분석용) |
| `short_guardrail_state.json` | `archive/state/` | 가드레일 상태 |
| `cron_monitor.log` | `logs/` | 크론 실행 로그 |
| `live_monitor.log` | `archive/logs/` | 모니터 스크립트 내부 로그 |

### 3. entry_rsi 기록 상태
- 현재: 0/15 (재시작 전 거래라서 정상)
- **확인 시점**: 다음 거래 발생 후 entry_rsi 값이 기록되는지 확인
- 만약 새 거래에서도 entry_rsi=null이면 main.py entry_meta wiring 점검

### 4. Cron 활성화 후 확인
```bash
# 1) crond 재시작 (변경사항 적용)
sudo synoservice --restart crond

# 2) 다음 스케줄 시간 후 로그 확인
cat /volume2/data1/my_project/coinet/logs/cron_monitor.log

# 3) 텔레그램 메시지 수신 확인
```

---

## 코드 점검 이슈 (2026-03-06)

### ✅ NOW — 테스트 중 적용 완료 (동작 변경 없음)
- [x] **CC-1** 뉴스 필터 AI 배치 분석 교체 + fail-open — `src/news_filter.py`
- [x] **CC-2** SHORT_DAILY_TRADE_LIMIT 환경변수화 — `src/state/short_guardrail_state.py`
- [x] **NOW-1** SQLite WAL 모드 + reconnect 로직 — `src/database.py` ✅
- [x] **NOW-2** guardrail JSON 날짜 키 무한 누적 cleanup — `src/state/short_guardrail_state.py` ✅
- [x] **NOW-3** ai_throttle_state 심볼별 키 무한 누적 cleanup — `src/state/ai_throttle_state.py` ✅
- [x] **NOW-4** DIVERSIFY entry_meta null → 빈 dict 기본값 — `src/order_executor.py` ✅

### ⏳ POST — 테스트 종료 후 처리 (동작 변경 수반)
- [x] **POST-1** guardrail record_entry 데드코드 제거 — `short_guardrail_state.py` ✅ (실제 이중카운팅 아님, 호출부 없는 데드코드 → 삭제)
- [x] **POST-2** capital 추정값 오류 (order_krw * 5) — `short_track.py` ✅ (`INITIAL_BALANCE` env var 사용으로 수정)
- [x] **POST-3** consecutive_sl 쿨다운 만료 시 자동 리셋 — `short_guardrail_state.py` ✅ (쿨다운 만료 감지 → consecutive_sl=0 리셋)
- [ ] **POST-4** AppConfig 싱글톤 핫리로드 없음 — `app_config.py` 🟢
- [x] **POST-5** LONG RSI 1D 데이터 조회 재시도 — `long_track.py` ✅ (3회 재시도 + 1초 간격)
- [x] **POST-6** LONG 환경변수 우선 적용 — `long_track.py` ✅ (env var가 기본값 45와 다르면 dynamic_config 무시)
- [ ] **POST-7** LONG 전략 전면 재설계 — `long_track.py`, `long_rsi_state.py` 🟡 (설계 확정 2026-03-09, Phase 테스트 종료 후 구현)
  - **진입**: 일봉 RSI ≤ 45 + BB 하단 ±2% + 200일 MA 위 → 세 조건 충족 시 즉시 1차 40% 진입 (ARMED 로직 제거)
  - **DCA**: 2차 1차진입가 -2% → 30% / 3차 1차진입가 -4% → 30%
  - **DCA 중단 조건**: ① RSI ≤ 30 2캔들 연속 ② 평균단가 기준 손실 -15% 초과 ③ 1차 진입 후 7일 내 평단 +3% 반등 실패 ④ 급락 뉴스/이벤트 감지 (보조)
  - **익절**: 평단 +10% → 30% / 평단 +20% → 30% / 잔여 40% → RSI ≥ 70 도달 시 trailing arm → 고점 대비 -5% 이탈 시 청산
  - **손절**: 평균단가 기준 -15% → 전량 청산
  - **후속 개선 후보**: ATR 기반 DCA 간격, BB 정확 접촉/이탈 복귀 조건
- [x] **POST-8** 스캐너 low_quality_count 보존 — `short_scan_state.py` ✅ (같은 심볼 재선택 시 count 유지, 심볼 변경 시 리셋)
- [x] **POST-9** CYCLE_SUMMARY selected_by 업데이트 — `main.py` ✅ (4곳 모두 cycle_source 반영)
- [ ] **POST-10** GENERAL 트랙 리팩토링 — `general_cycle.py`, `short_cycle.py` 🟡 (진입 가드 체크를 short_cycle.py 진입 직전으로 이관, 레거시 BUY/SELL 핸들러 제거, 뉴스필터/사이클요약/일일요약은 유지)

### 🚀 LIVE — 나스 실거래 배포 전 필수
- [x] **LIVE-1** POST-1, POST-2 선행 처리 ✅ (POST-1,2,3,5,6 모두 완료)
- [ ] **LIVE-2** NOW-1 (WAL) 나스 볼륨 마운트 환경 검증 🔴
- [ ] **LIVE-3** Groq 유료 전환 여부 결정 🟡
- [ ] **LIVE-4** dedup 파일 기반 저장 (현재 메모리 기반 → 재시작 시 중복 알림) 🟡
- [ ] **LIVE-5** POST /api/close 엔드포인트 구현 🟡
- [ ] **LIVE-6** PriceWatcher WebSocket 전환 (현재 10초 REST 폴링 → 실시간 틱) 🟡

---

## TODO (AI Provider)
- [ ] **2of3 멀티 AI 투표 시스템** — Groq + Cerebras + Gemini 3개 동시 호출, 2개 이상 동의 시 진입
  - 장점: 장애 내성 (1개 다운돼도 2개로 판단), 노이즈 필터링, AI 편향 상쇄
  - 현재 `ai_provider` 단일 객체 구조 → 리팩토링 필요
  - 키 보유 현황: Groq 3개, Cerebras 1개(+추가 가능), Gemini 2개
  - 시기: P2-REFACTOR 완료 후 다음 개발 사이클
- [ ] **Cerebras 폴백 모드** — `AI_FALLBACK_PROVIDER=cerebras` 설정으로 Groq 실패 시 자동 전환
  - phase1 uncommitted에 `_FallbackProvider` 코드 이미 구현됨
  - 실거래(컨테이너 1개)에서는 Groq TPD 충분 → 우선순위 낮음

## TODO (Phase 3 이후 리팩토링)
- [ ] **trader.py 헬퍼 메서드 추출** — `execute_buy`/`execute_sell` 내 실패 케이스마다 `TradeResult(...)` 반복 구성 (5~6회). `_make_failed_buy_result()` 등 헬퍼로 묶으면 ~150줄 추가 감소 가능 (1,061줄 → ~900줄)
- [ ] **short_track.py 잔여 stub 정리** — `_dynamic_config`, `get_dynamic_config()`, `ohlcv_df` 파라미터, `long_track.py`의 `update_regime()` stub
- [ ] **MA 변수명 리네이밍** — `ma_200` → `ma_long` 또는 `ma` (technical_indicators.py, long_track.py, long_cycle.py 등 일괄 변경 필요, 동작에는 영향 없음)

## TODO (Phase 4 준비)
- [ ] **P1-623 검증**: 다음 진입 후 entry_rsi, target_tp_pct, mfe_pct 채워지는지 확인
- [ ] rsi_slope 계산 로직 추가 (ohlcv_cache 연동)
- [ ] LIVE 데이터 20~30건 축적 후 Phase 4 분석 시작
- [ ] expected_gain_pct가 AI에서 None 반환 시 대응 (현재 BUY 시에만 제공됨)
- [x] **LONG 분할매수/분할익절 전략 설계 검토** ✅ → POST-7로 이관 (설계 확정 2026-03-09)

## 참고: Ross Cameron RSI 전략 메모 (2026-03-09)
> RSI를 직접 진입 신호가 아닌 **필터**로만 사용하는 접근법

**전략 1: RSI + 볼린저 밴드 + 캔들 패턴**
- RSI 30 이하 / 70 이상 확인 (필터)
- 볼린저 밴드 하단/상단 터치 또는 이탈 확인
- 쌍바닥/쌍봉 + 장악형 캔들 나올 때 진입

**전략 2: RSI 다이버전스 + MACD**
- 가격 하락 + RSI 상승 다이버전스 포착
- MACD 골든크로스로 진입 확정

**리스크 관리**
- 손익비 1:1 ~ 1:2 기계적 설정
- 직전 저점 또는 볼린저 밴드 하단으로 손절선

**Coinet과의 차이**
- coinet SHORT: RSI를 직접 트리거로 사용
- Cameron: RSI는 필터, 패턴/캔들로 진입 타이밍 결정
- 향후 SHORT 진입 로직 개선 시 참고 (RSI 필터 + 캔들 패턴 조합 검토)

---

## TODO (백테스트 추가 분석)
- [ ] 나머지 심볼 수집: OP, POL, ADA, BCH, XLM, TRX, ETC
- [x] Walk-forward 롤링 테스트 (3개월 창 × 4회) ✅ 4/4 통과
- [x] 레짐 분리 테스트 (상승/횡보/하락 구간) ✅ 완료

---

## 완료된 작업

### 2026-08-23 - A/B 복구 + 버그 3건 수정 + 파트 감사 2건 (기록·실행)
- [x] **LONG ETH 분할익절 성공** (핵심 갈래 첫 수익): TP1 +13.6% / TP2 +20.1% / TP3 +22.3%, 실제 +5,085원. 양쪽 컨테이너 독립 동일 판단
- [x] **A/B 실험 복구**: A(rule)가 6일 0건 — 원인은 rule이 하락신호를 2번(trend+MA) 요구하는데 B1 필터가 하락심볼 차단 → 교집합 0 + 상승장이라 RSI≤35 부재. `SHORT_RULE_REQUIRE_DOWNTREND=false`(A만)로 **RSI 규율만 테스트**하도록 복구
- [x] **LONG 부분익절 버그 2건 수정** (`a9eabba`): 히스토리 43% 누락(+2,202원) / 장부 과대복원(+18,517원). 회귀 테스트 추가
- [x] **R-02 긴급 수정·배포** (`137c2da`): reconcile이 연속SL 24h 쿨다운을 오해제하던 문제. **전수조사로 추가 발견** — `recovered_closing_stop_loss`가 SL로 인식 안 돼 오히려 쿨다운 해제하던 것도 해소. 검증 4케이스 통과
- [x] **[4] 기록 파트 감사** → `docs/audit/PART4-RECORD.md` (523줄): 암묵적 가정 41개, 위험 12건, 상태파일 중복소유 5건. 부수 확인 — `short_daily_stats` 저장코드 부재, LONG 가드레일 in-memory 전용
- [x] **[3] 실행 파트 감사** → `docs/audit/PART3-EXECUTION.md` (625줄): 가정 44개, 위험 11건. **가설 정정** — "[3] 버그 0건"은 부정확, order_executor fix 5건이 전부 기록층이었음. 건강 요인 3가지(상태 미소유/무상태 관문/키워드전용 인자) 도출
- [x] **LIVE 게이트 신규**: X-02 — HALT(긴급손절) 트랙이 DRY_RUN에서 도달 불가, 실행이력 0회. 최후 안전망이 LIVE 첫날 초회 실행되는 상태
- [x] **작업 규칙 확립**: 버그 수정 3단계(가정 명시 → 전수 조사 → 좁은 수정+전량 기록)를 `.claude/CLAUDE.md`에. 사용자 지적("작은 범위만 봐서 재발") 타당성 입증 — 7/17에 partial을 6주 먼저 잡을 수 있었음
- 관찰 노트: B(ai) SHORT 4건 +433원(EV +0.63%, 표본 4건·CAP 편중). 8/17 "RSI>35는 손실" 판단과 배치 — 양쪽 다 소표본

### 2026-07-25 - Phase C 최종 설정 배포 = SHORT 생존 판정 시계 시작 (~9/19)
- [x] **Tailscale 장애 규명·복구**: NAS 키 만료 아닌 것으로 판명될 뻔했으나 실제로는 키 만료+랩탑 로그아웃 복합 — 사용자 재인증으로 복구. 봇은 하루 종일 정상 가동이었음 (다운타임 ~40분뿐)
- [x] **KODEX 청산가 118,130 검증**: 7/15 실제 일봉 범위(115,550~119,470) 내 — 실세 확인. V반등 꼭대기 근처 +10% TP 정상 작동
- [x] **Phase C 측정**: 깨끗한 8일 4건 (EV -0.41%, T2 2건 방어, timeout 0) — 표본 부족으로 125거래 분석을 근거로 파라미터 확정
- [x] **조기포기 규칙 배포** (30분/MFE 0.3%, `b2b7cb6`): priority 1.8, env 조정 가능, 검증 5케이스 통과
- [x] **장부 수정(`fix/ledger-reconcile`) 동승 배포**: reconcile 4개 지점 복원 — 대시보드 드리프트 멈춤이 성공 지표
- [x] 코인봇에 `--restart unless-stopped` 추가 (재부팅 자동복구)
- [x] **판정 시계 공식 시작**: 최종 설정일 7/25 → 판정 100거래 or 2026-09-19 (NORTH_STAR 기록)
- 관찰 노트: 7/17~ 진입 4건 전부 RSI 72~79 과열권 — 다음 세션 조사

### 2026-07-17 - Phase B 판정·merge + Phase C 진입 + 드리프트 근본수정 + timeout 분석
- [x] **Phase B 판정 통과 → main merge** (`f3e283e`): 5일 에러 0, 필터/T2 실동작, +551원. fail-closed 가드레일 선처리. 코인봇 main 재배포 (로그 로테이션 전 컨테이너 적용 완료)
- [x] **섀도 5일 채점 (470레코드)**: Groq 46.5% vs GPT 46.9% — 첫날 GPT 우세는 소표본 노이즈, 동률 수렴
- [x] **AI 게이트 존치 판정 기준 확정** (NORTH_STAR): SHORT 판정일 동시 판정, 엣지 없으면 순수 규칙 전환. LLM 추가 용도 결론(공지 키워드 필터로 충분) 기록
- [x] **KIS 휴장일 자동화**: 휴장일 API(CTCA0903R) 3단 폴백, 실호출 검증 (7/17~19 연휴 자동 인식). 갱신 주 1회로 실전토큰 알림 축소
- [x] **KIS 보안알림 2통 규명**: 12:20/12:26 = 우리 토큰 발급 (침해 아님, 시각 일치 확인)
- [x] **장부 드리프트 수사 완결**: reconcile 미복원 확정 (4건 302K, LONG 2곳 추가 발견) → `fix/ledger-reconcile` 수정 완성 (배포는 Phase C 시점)
- [x] **timeout pnl 곡선 도구 + 51일 분석**: 30분 컷 유리/90분+ 컷 불리 발견. 조기포기 후보 30분/0.3% (+6.8%p) 확정
- [x] **진입 신선도 측정** (130거래): 지각 세금 중앙값 +0.77%/거래, 눌림은 진입 24분 전 발생, 신선할수록 성과 우수 (단조) → 무장 대기 진입(후보 ③) 근거 확보

### 2026-07-13 - KIS 모의투자 가동 + 장부 드리프트 발견 + 문서 재편
- [x] **KIS 실계좌 검증 완료**: 토큰/시세/잔고/일봉/매수/매도 전부 성공 (TODO 7개 해소). 왕복 모의거래 1주 — 수수료 비대칭 실측 (매수 39원 vs 매도 424원). 계좌번호 `-01` 형식 확인
- [x] **KST 버그 발견·수정**: UTC 컨테이너에서 장시간 판정 어긋남 → `market_hours.py` 명시적 KST (`ae7f7cd`)
- [x] **`coinet-kis` 모의투자 컨테이너 가동** (KODEX 200+삼성전자, 30분 사이클, 모의 1천만원) — W2 진입, 7/14부터 본격
- [x] **trading_stats 장부 드리프트 발견**: 4/19~ 누적 -223,393원 회계 증발 (실손실 -56,216과 별개). 수정 후에도 지속 (거래 0건 날 -62K 단서) → B merge 시 수사. 대시보드 v1.2로 자체계산 전환 (현금 44.3만 정확 표시 + 드리프트 상시 감시)
- [x] **섀도 채점기** (`scripts/score_shadow.py`) + 첫날 결과: GPT 방향적중 63.6%(11건) vs Groq 35.3%(34건) — GPT 우세 신호, 판정은 Phase C에
- [x] **문서 체계 재편**: STATUS.md 관제탑 신설, README 현행화, work_order 116→13개 (archive 분리), 북극성 유지
- [x] 코인봇 24h 점검: 에러 0, 추세필터 차단 15회, 폭락장 무거래 (설계 의도 작동)

### 2026-07-12 - Phase A 판정 통과 + B1 배포 + KIS W1-3
- [x] **Phase A 판정 통과** (8일 관찰): 신규 에러 0, 18거래=18레코드(유령 0), 가드레일 실손익 누적 확인 → main merge (`18c235a`)
- [x] **성과 분석** (7/4~7/12, 18건): EV -0.7% → **-0.36%/거래** (개선, 아직 음수). timeout 12/18(67%)이 주 손실원, 손익비 역전 지속 (평균 승 +117 vs 패 -419)
- [x] **중대 발견**: NAS `.env`에서 `SHORT_BREAKEVEN_TRIGGER_PCT` 소실 → 관찰 기간 내내 T2 비활성이었음 → 복구(0.005) 후 재배포. 교훈: 배포 시 `docker exec printenv` 핵심 env 확인 절차 필요
- [x] **B1 배포** (`tuning/short-b-regime`): 심볼별 추세 필터(임계 0.99) + AI 섀도 로깅(gpt-5.4, OpenAI 무료 한도 프로그램) — 3~5일 관찰 시작
- [x] **B2 가드레일 검증**: 자본 전달·한도 4종·연속SL 매칭 정상. 발견 2건(fail-open, 한도 하드코딩) 마스터 플랜에 기록
- [x] **KIS W1-3** (`kis/adapter-skeleton`): main_kis.py + kis_long_track + OHLCV 조회, 테스트 63개 통과, 코인봇 0 수정. 키 연결 테스트는 내일

### 2026-07-04 - STRATEGY-REBUILD Phase A + 웹 대시보드 v1/v1.1 + KIS 로드맵
- [x] **전략 재건 진단**: 5/27 이후 107건 분석 — EV -0.7%/거래, 구조 버그 3개 발견
  - 마스터 플랜: `docs/work_order/STRATEGY-REBUILD-MASTER-R01.md`
- [x] **Phase A 수정 + 배포** (`fix/short-a-bugs`, DRY_RUN 관찰 시작, 7/7 판정)
  - A1: T2 breakeven 방향 반전 버그 (공매도식 계산 → 매수 기준, 3개 위치)
  - A2+A3: 히스토리 단일 기록자 + exit_price 전달 → 가드레일 실제 pnl 수신
  - 이중 기록 유령 레코드(`closed_*`) 원인 제거 (기존 323건 중 159건이 유령)
- [x] **웹 대시보드 v1/v1.1** (main 머지 완료, `dashboard/`)
  - NAS 별도 컨테이너 (RAM 32MB), archive 읽기 전용 마운트
  - 접속: http://100.81.3.49:8080 (Tailscale) — 손익곡선/거래내역/계좌현황/보유종목 평가
- [x] **KIS 주식 확장 로드맵**: `docs/work_order/KIS-EXPANSION-MASTER-R01.md` (7/6 시작, 3주, 모노레포 유지)
- [x] **AI 모델 섀도 비교 결정**: Groq 유지 + GPT 병렬 채점 (Phase B 배포에 포함, 기간 추가 없음)
- [x] **협업 방식 전환**: 구현=Sonnet implementer 에이전트, 검증=감독 세션 (토큰 절감)

### 2026-05-23 - Phase 3.5 SHORT 파라미터 튜닝 T0~T3 배포 완료
- [x] **T0**: 심볼별 재진입 쿨다운 구현 (`short_track.py`)
  - SL 후 4시간, 타임아웃 후 2시간, 트레일링/익절 후 1시간 쿨다운
  - `_symbol_exit_time/reason` dict + `is_symbol_in_cooldown()` 메서드 추가
  - main.py 배치 분석에서 쿨다운 심볼 제외 로직 추가
- [x] **T1**: 강세장 SHORT 차단 필터 (`short_track.py`)
  - 4H RSI > 65 시 진입 차단 (`SHORT_BLOCK_4H_RSI=65`)
- [x] **T2**: Break-even SL 이동 (`price_watcher.py`, `short_track.py`)
  - +0.5% 수익 도달 시 SL → 진입가+수수료(0.1%)로 이동
  - `try_activate_t2_breakeven()` + `_t2_breakeven_active` 플래그
  - 실거래 검증 대기 중 (5/21 배포 후 포지션 미발생)
- [x] **T3**: 소형코인 거래대금 필터 + 단위 버그 수정
  - **버그 발견**: `short_symbol_scanner.py` line 99가 env값에 `* 1e8` 곱함 → 억 단위 입력 필요
  - raw KRW 값(`100000000000`) 입력 시 threshold = 10^19 → 전 코인 차단 (0 candidates)
  - 수정: `SHORT_SCAN_MIN_VOLUME_KRW=100` (100억, 억 단위)
  - 배포 후 후보 5개 정상 출력 확인 (SUI 375억, SOL 210억, ADA 116억 등)
  - 3~5일 관찰 중 → 이상 없으면 t3 → main merge 예정

### 2026-04-08 - Phase 3 판정 통과 + LONG 조건 완화 결정
- [x] Phase 3 관찰 결과
  - 코드 안정성: **264사이클 에러 0건** → 통과
  - LONG 진입: **0건** (RSI 55~56 > 45, BB 하단 미충족, 200MA 아래)
  - SHORT 거래: 10건 (3승 7패, 전부 timeout, 누적 -6,252원 DRY_RUN)
- [x] 설정 버그 발견 + 수정
  - SHORT 스캐너가 BTC만 진입하는 문제 → `.env`에 `LONG_SYMBOLS=KRW-BTC,KRW-ETH` 추가하여 LONG 심볼이 SHORT 스캐너에서 제외되도록 수정
- [x] **LONG 조건 완화 결정 (A+C 조합)**
  - A. RSI 45 → 55 (조건 완화로 진입 기회 확대)
  - C. 200MA → 100MA (장기 추세 기준 단기화)
  - 이유: 현재 BTC가 200MA 아래라 기존 조건으로는 진입 자체가 불가능, LONG 흐름 검증을 위해 임계값 완화 필수
- [ ] 아이맥 복구 후 `.env` 수정 + 컨테이너 재생성 + LONG 진입 재검증
- [ ] Phase 4 전환은 LONG 흐름 재검증 후 진행
- **이슈**: MCP 아이맥 네트워크 끊김 (부트캠프 설치 후 Tailscale 연결 문제), 환경변수 수정 및 배포는 복구 후 진행

### 2026-03-25 - Phase 2-C 완료
- [x] 2-C-1 판정 통과 (49사이클 에러 0건) → main merge
- [x] 2-C-2 판정 통과 (37사이클 에러 0건) → main merge (`26ac606`)
- [x] Phase 2-C 완료: trader.py 정리 + main.py 분리
  - `trader.py`: 1,640줄 → 1,059줄 (dead code 11개 + strategy.py 삭제, 929줄 제거)
  - `main.py`: 1,855줄 → 1,340줄 (entry_state_manager.py + symbol_selector.py 분리, 515줄 이동)
  - check_position_sync, run_trading_cycle은 글로벌 변수 결합으로 분리 불가 → main.py 유지
- [x] 코드리뷰 반영: _dynamic_config, ohlcv_df, update_regime, expected_gain_pct 잔여 stub 정리
- [x] 전체 cleanup 브랜치 + 컨테이너 + worktree 정리 완료

### 2026-03-20 - Task 2-B-4 판정 + Task 2-B-5 코드 작업
- [x] 2-B-4 판정 통과 (22사이클 코드에러 0건, 네트워크 Traceback은 bridge DNS → --network host로 해결)
- [x] Task 2-B-4 완료: TIMEOUT 분류 제거 (`c51800d`, 758줄 삭제)
- [x] Task 2-B-5 완료: DEFENSE/ATTACK 레짐 + src/orders/ + limit_tp 전체 제거 (`80c9f31`, 1,694줄 삭제)
  - `market_regime.py` (271줄) + `market_regime_state.py` (116줄) 삭제
  - `src/orders/` 디렉토리 전체 삭제 (846줄)
  - `short_track.py` 레짐 스위치 + limit_tp 메서드 제거 (-304줄)
  - `order_executor.py` limit_tp 호출부 제거 (-89줄)
  - `short/long_position_state.py` limit_tp 파라미터 제거

### 2026-03-19 - Task 2-B-3 완료 + 판정 통과
- [x] 2-B-2 판정 통과 (45사이클, 에러 0건)
- [x] 2-B-3 판정 통과 (186사이클, 에러 0건)
- [x] Task 2-B-3 완료: SHORT 프로파일 3종 제거 (`43966ee`)
  - `PROFILE_DEFAULTS` dict 삭제 (conservative/standard/aggressive, 32줄)
  - `_resolve_profile`, `_parse_with_profile`, `_log_profile_applied` 메서드 삭제
  - standard 기본값을 `_parse_float`/`_parse_int`로 직접 적용
  - 총 82줄 삭제, 12줄 추가
- [x] b1/b2 컨테이너 + worktree + 이미지 정리 완료
- [x] DRY_RUN 환경 NAS → 아이맥 이전 완료

### 2026-03-12 - Phase 2-A 완료 + Task 2-B-1/2-B-2 코드 작업
- [x] 2-A-1 DRY_RUN 판정 통과 (에러 0건, 49사이클)
- [x] 2-A-2 DRY_RUN 판정 통과 (에러 0건, 48사이클)
- [x] Phase 2-A main merge (781da54) — `cleanup/independent-modules` + `cleanup/general-track`
- [x] 2-A 브랜치 삭제 (로컬 + 리모트)
- [x] MCP 전면 정리: phase1~5 디렉토리, post7 컨테이너/이미지, WORKLOG*.md, docker-compose 삭제
- [x] Task 2-B-1 완료: Dynamic Regime 제거 (`ef7478f`)
  - `src/analysis/volatility_regime.py` 삭제 (436줄)
  - `short_track.py`, `long_track.py`, `trading_prompt.py` — regime 참조 제거, STANDARD 고정
  - 총 삭감: 564줄 삭제, 23줄 추가
- [x] MCP DRY_RUN 컨테이너 `coinet-cleanup-b1` 생성 — 첫 사이클 에러 0건
- [x] Task 2-B-2 완료: Phase 3C 필터 제거 (`60072a8`)
  - `short_track.py` — Phase 3C 블록 전체 제거 (~58줄): BAD_ENTRY 블랙리스트, 저변동성(<2%), RSI-VOL 콤보 필터
  - `ShortSymbolScanner` import 제거, `dynamic_phase3c_enabled`/`dynamic_min_volatility`/`dynamic_filter_skip` 변수 제거
- [x] MCP DRY_RUN 컨테이너 `coinet-cleanup-b2` 생성 — 첫 사이클 에러 0건 (b1 컨테이너 미존재 상태)

### 2026-03-11 - Phase 0 완료 + Task 2-A-1/2-A-2 코드 작업
- [x] Phase 4/5 DRY_RUN 판정 통과 (에러 0건)
- [x] `post7-fixes` → `main` merge (Fast-forward, 46e93cc) + push
- [x] phase1~5 + post7-fixes 브랜치 삭제 (로컬 + 리모트)
- [x] MCP Phase 4/5 컨테이너 + 이미지 제거
- [x] Task 2-A-1 완료: `cleanup/independent-modules` 브랜치 재생성 (새 main 기준, 60c63a8)
  - `src/backtester.py` 삭제, `src/news_filter.py` 경고 추가, SCHEDULE/WORKLOG/CLEANUP 로드맵 포함
- [x] Task 2-A-2 완료: `cleanup/general-track` 브랜치 (f1456af)
  - `general_cycle.py` BUY/SELL 핸들러 제거 (359줄→103줄, 256줄 제거)
  - 4H 캔들 가드 `short_cycle.py` `_check_short_entry()` 진입 직전으로 이동
  - 미사용 import 제거 (`Action`, `OrderExecutor`, `re`, `news_block_tracker`)
- [x] MCP DRY_RUN 컨테이너 2개 생성: `coinet-cleanup-2a` (2-A-1), `coinet-cleanup-2b` (2-A-2)
  - 둘 다 첫 사이클 에러 0건 확인, 내일 판정 예정

### 2026-03-10 - CLEANUP 로드맵 수립 + Task 2-A-1 선행 작업
- [x] `SHORT_ENTRY_MODE=rule` MCP 컨테이너 반영 (`.env` 변경 + 컨테이너 재생성)
- [x] `docs/SCHEDULE.md` 신규 생성 — CLEANUP 일자별 작업 스케줄 (Phase 0~4, 브랜치 전략 포함)
- [x] `docs/work_order/CLEANUP-MASTER-R01-00.md` — 복잡도 제거 + 실전 배포 로드맵 작업명세서
- [x] Task 2-A-1 선행: `src/backtester.py` 삭제 (567줄, 외부 참조 0건)
- [x] Task 2-A-1 선행: `src/news_filter.py` `_analyze_simple()` RuntimeWarning 추가
- [x] `src/orders/` 삭제 불가 확인 — `short_track.py` 3곳 참조 → Phase 2-B로 이동
- [x] 사실관계 확인: post7-fixes(46e93cc) vs main(0066ebd) 커밋 2개 차이, 변경 파일 3개
- [x] 구 브랜치(feature/p1-610-method3, audit/* 4개) 삭제 완료 (이전 세션)
- [x] DRY_RUN 로그 사전 확인: Phase 4/5 에러 0건 (통과 확실), LONG/SHORT 정상 동작
- **메모**: LONG 200MA 조건 재검토 필요 — BTC 현재가(102M) < 200MA(107M)로 above_ma=False. "장기 상승 추세 위에서 눌림목 매수" 의도에 부합하는지 Phase 3에서 논의
- **참고**: 향후 작업은 `docs/SCHEDULE.md` 스케줄 참조

### 2026-03-09 - POST-7 LONG 전략 전면 재설계 + MCP DRY_RUN 배포
- [x] Phase 1: `src/analysis/technical_indicators.py` 신규 — BB, 200MA, RSI 통합 지표 모듈
- [x] Phase 2: ARMED 로직 제거 (`long_rsi_state` import 끊음)
- [x] Phase 3: 진입 3조건 동시 충족 즉시 진입으로 교체
- [x] Phase 4: DCA 중단 조건 4개 추가
- [x] Phase 5: 분할 익절 TP1/TP2/TP3 + 부분 매도 처리 (`long_cycle.py`, `order_executor.py`)
- [x] Phase 6: 환경변수 정리 (SL 기본값 15%, TP1/TP2/TP3 환경변수 추가)
- [x] 코드리뷰 5건 반영 (TP stage dict, TP3 highest, BB ddof=0, dust 방지, pyupbit count=200)
- [x] main.py `_cycle_summary` NameError 수정 (main 스코프 참조 제거)
- [x] MCP(iMac) DRY_RUN 컨테이너 배포 — 프로덕션 환경변수 복원, 30분 사이클, 초기잔고 50만원
- [x] 테스트 기간: ~3/12 (3-4일)

### 2026-03-09 - POST 긴급수정 일괄 처리 + MCP Phase 판정
- [x] **POST-1** `short_guardrail_state.py` — `record_entry()` 데드코드 삭제 (호출부 없음 확인)
- [x] **POST-2** `short_track.py` — 가드레일 capital을 `INITIAL_BALANCE` env var로 수정 (기존 order_krw*5=50,000 → 500,000)
- [x] **POST-3** `short_guardrail_state.py` — `check_guardrails()` 쿨다운 만료 시 `consecutive_sl=0` 자동 리셋 추가
- [x] **POST-5** `long_track.py` — `get_rsi_and_change()` 3회 재시도 로직 추가 (1초 간격)
- [x] **POST-6** `long_track.py` — env var(`LONG_BUY_RSI_THRESHOLD`)가 기본값(45)과 다르면 dynamic_config 무시
- [x] **수수료** `trading_stats.py` — `record_trade()`에 `sell_fee` 파라미터 추가, PnL에서 매도 수수료 차감
- [x] **수수료** `order_executor.py` — `execute_sell()` 호출 시 `sell_fee=fee` 전달
- [x] **position_history** `order_executor.py` — BUY 시 불완전 `record_entry()` 호출 제거 (SELL 시 complete record만 기록)
- [x] **position_history** `position_history.py` — `record_entry()` 함수 데드코드 삭제
- [x] Phase 1,2 판정 (3/8) → 안정, 수익 → 컨테이너 내림
- [x] Phase 3 판정 (3/9) → 안정, 수익 → 컨테이너 내림
- [x] Phase 4,5 상태 확인 → SL 쿨다운 중, 판정일 대기 (4: 3/11, 5: 3/13)
- [x] MCP phase1 컨테이너 재생성 → 수정 코드 DRY_RUN 테스트 시작
- [x] **POST-8** `short_scan_state.py` — `set_selected_symbol()`에서 같은 심볼이면 `low_quality_count` 보존
- [x] **POST-9** `main.py` — `_cycle_summary["selected_by"]` 4곳에 `cycle_source` 반영
- [x] Ross Cameron RSI 전략 메모 워크로그 추가

### 2026-03-06 - 코드 점검 이슈 (CC/NOW) 일괄 처리
- [x] **CC-1** `src/news_filter.py` — 키워드 매칭 → AI 배치 분석 교체, fail-open 폴백
- [x] **CC-2** `src/state/short_guardrail_state.py` — `DAILY_TRADE_LIMIT` 하드코딩 → `os.getenv("SHORT_DAILY_TRADE_LIMIT", "5")`
- [x] **NOW-1** `src/database.py` — WAL 모드 + busy_timeout=5000 + `_ensure_connection()` 재연결 래퍼 (7개 메서드)
- [x] **NOW-2** `src/state/short_guardrail_state.py` — `_cleanup_old_keys()` 추가 (daily 7일, weekly 2주 보관), `_save_state()`에서 자동 호출
- [x] **NOW-3** `src/state/ai_throttle_state.py` — `_cleanup_old_keys()` 추가 (last_ai_time 3일 초과 심볼 키 삭제), `_save_state()`에서 자동 호출
- [x] **NOW-4** `src/order_executor.py` — GENERAL 트랙 `entry_meta = None` → `entry_meta = {}` 방어적 수정
- [x] GROQ_API_KEY_3 `.env.example` + NAS .env 등록

### 2026-03-05 - P1-630 REST API 서버 구현
- [x] Flask 기반 API 서버 (`api_server.py`) — 봇과 별도 프로세스, state read-only 접근
- [x] GET `/api/health`, `/api/status`, `/api/history?days=N` 구현 완료
- [x] Phase별 테스트 컨테이너 API (포트 8771~8775)
- API 문서: `docs/api_reference.md`

### 2026-03-05 - Phase 1~5 병렬 테스트 1일차
- [x] 전 Phase 정상 가동 확인

### 2026-03-04 - 보고서 크론 버그 수정 3건
- [x] cron PATH 문제 수정
- [x] Groq rate limit 분산 처리
- [x] Cerebras 모델 변경

### 2026-03-04 - P2-REFACTOR 병렬 테스트 인프라 구축
- [x] Phase 0 핫픽스 적용 (`9190a57`) — DRY_RUN CLOSING recovery 잔고 복원 버그 수정
- [x] git worktree로 phase1~5 브랜치 독립 디렉토리 분리
- [x] `docker-compose.all-phases.yml` — gateway 1개 + phase 컨테이너 5개 + named volume 격리
- [x] `envs/` — phase별 독립 .env (AI 호출 시간 분산: 1·13·25·37·49분)
- [x] .env.example NAS 운영값 동기화
- [x] Cerebras API 키 NAS .env 등록

#### 병렬 테스트 판단 기준
- 지표: CLOSING 잔류, 재시작 횟수, CRITICAL 로그
- 판단 일정:
  - Phase 1: 3/8 (Solo 2일)
  - Phase 2+3: 3/9
  - Phase 4: 3/11
  - Phase 5: 3/13
  - **최선 3/14 main 머지 완료**

### 2026-02-24 - P0 버그 수정 + LONG B안 + NAS 배포

#### P0 버그 수정
- [x] **HALT multi_position 누락** — `_cleanup_halt_sell()`에서 multi_position close + state close 추가
- [x] **GENERAL BUY 기록 누락** — multi_position, position_history에 모든 트랙 기록 추가
- [x] **GENERAL pos_type 하드코딩** — "SHORT" → effective_track 동적 결정
- [x] **open_buy_costs 경고** — 같은 심볼 누적 시 경고 로그 추가 (DCA 정상, 크로스트랙 주의)
- [x] **Limit TP UUID 유실 방어** — state 파일 저장을 PendingManager 등록보다 우선 처리

#### LONG 진입조건 B안 적용
- [x] **트렌드 필터 → Crash Guard 교체** — MA20/MA60≥0.95 대신 24h 급락(-8%) 시에만 차단
- [x] **RSI 임계값 완화** — 35 → 45로 상향 (.env 반영 완료)
- [x] **AI 필수조건 제거** — LONG_REQUIRE_AI_BUY=false (기본값), 환경변수로 복원 가능

#### NAS 배포 + 1시간 안정성 검증 (17:14)
- 컨테이너: Up ~1시간, 3사이클 완료, 오류 0건
- Groq 멀티키: #1 3회, #2 1회 (라운드 로빈 정상)
- Crash Guard: 6회 체크 전부 통과 (BTC -2.5~-2.9%, ETH -1.9~-2.4%)
- LONG: BTC RSI=30.1, ETH RSI=31.5 → 둘 다 ARMED (돌파 대기)
- SHORT: KRW-ENSO AI=HOLD → SKIP
- 잔고: 506,073원 유지

---

### 2026-02-17 - 버그 수정 + Groq 멀티키 + 리팩토링 계획

#### 버그 수정 (이전 세션)
- [x] 리포트 AM/PM 2회 발송 — `send_daily_report_if_needed()` 오전(00:00)/오후(12:00) 윈도우
- [x] DRY RUN 리포트 잔고 — `Trader.get_balance()` 대신 `trading_stats.ending_balance` 사용
- [x] 리포트 보유 현황 표시 — `position_manager` + `short_engine`에서 조회
- [x] 잔고 추적 시스템 — `record_buy()` 매수 차감, `open_buy_costs` 원금 추적, 매도 시 복원
- [x] LONG EXIT `record_trade()` 누락 — LONG 매도 경로에 거래 기록 추가
- [x] 텔레그램 알림 금액 오류 — 3개 매수 경로 `long_decision_amount` → `result.amount`
- [x] DRY RUN LONG 매도 실패 — `quantity=long_state.get("quantity")` 명시 전달
- [x] Groq import 오류 — `from src.notification` → `from src.utils.telegram_bot`
- [x] `.gitignore` 오타 — `gh#` → `#` 수정

#### Groq 멀티키 (Phase 1 코드 작성)
- [x] `src/ai/groq_provider.py` — GeminiProvider 패턴 복제 (멀티키 라운드 로빈 + 키별 독립 쿨타임)

#### 리포트 버그 발견
- PnL 수수료 미반영, 일일 손익 vs 총 자산 불일치, PnL=0 승 처리 — 리팩토링 시 수정 예정

---

### 2026-02-04 - Walk-forward 롤링 + 레짐 분리 테스트

#### 작업 내용
1. **Walk-forward 롤링 테스트** (`scripts/walkforward_rolling.py`)
   - 3개월 Train / 1개월 Val × 4회 롤링
   - 결과: **4/4 윈도우 일관성 통과**
   - 평균 Train 승률: 49.0%, Val 승률: 47.2%

2. **레짐 분리 테스트** (`scripts/regime_separated_test.py`)
   - BTC 14일 수익률 기반 레짐 분류 (상승/횡보/하락)
   - 레짐 분포: SIDEWAYS 46.9%, UPTREND 29.9%, DOWNTREND 21.2%

#### 레짐별 성과 결과

| 레짐 | 거래 수 | 승률 | PNL | TIMEOUT | BAD_ENTRY |
|------|---------|------|-----|---------|-----------|
| UPTREND | 4,897 | 49.2% | +0.02% | 75.4% | 24.1% |
| SIDEWAYS | 8,761 | 47.0% | -0.04% | 78.4% | 27.9% |
| DOWNTREND | 4,548 | 48.1% | +0.03% | 73.9% | 22.6% |

#### 결론
- RSI < 35 기반 역추세 전략 특성상 하락장 성과가 약간 더 좋음
- 상승장 vs 하락장 PNL 차이: -0.01%p (거의 없음)
- 모든 레짐에서 TIMEOUT 73-78%로 일관됨
- **레짐 스위칭보다 정적 필터(Phase 3C) 강화가 더 효과적**

---

### 2026-02-03 - 12개월 백테스트 데이터 수집 + Baseline 비교

#### 작업 내용
1. **12개월 30분봉 데이터 수집** (`scripts/collect_ohlcv_12mo.py`)
   - 기간: 2025-02-08 ~ 2026-02-03
   - 수집 심볼: BTC, ETH, SOL, SEI, PEPE, SUI, AVAX, LINK, NEAR, APT (10개)
   - 미수집: OP, POL, ADA, BCH, XLM, TRX, ETC (API 제한 또는 상장일 문제)

2. **Baseline 비교 백테스트** (`scripts/backtest_baseline_compare.py`)
   - Phase 1.2 vs 2.2 vs 3B 동일 기간 비교
   - 3개월 vs 12개월 결과 비교

#### 12개월 백테스트 결과 (핵심)

| 지표 | Phase 1.2 | Phase 2.2 | Phase 3B |
|------|-----------|-----------|----------|
| 거래 수 | 312 | 321 | **137** |
| 총손익 | -1,519,205 | -1,398,155 | **-668,154** |
| Profit Factor | 0.19 | **0.28** | **0.28** |
| R:R | 0.83 | 0.89 | **0.90** |
| LIMIT_TP | 0% | 9.3% | **11.7%** |

#### 3개월 vs 12개월 비교 (Phase 3B)

| 지표 | 3개월 | 12개월 | 결론 |
|------|-------|--------|------|
| 거래 수 | 43 | 137 | 표본 충분 |
| PF | 0.32 | 0.28 | 3개월 과대평가 |
| R:R | 1.23 | 0.90 | 3개월 과대평가 |

#### 결론
- 3개월 결과(PF 0.32, R:R 1.23)는 표본 부족으로 과대평가였음
- 12개월 기준 Phase 3B는 Phase 2.2와 구조 지표 동등
- Phase 3B RSI 필터는 "덜 잃는 구조"는 맞지만, 구조적 개선은 미미

#### 파일 위치
- 12개월 데이터: `archive/ohlcv/{SYMBOL}_30m_12mo.csv`
- 수집 스크립트: `scripts/collect_ohlcv_12mo.py`
- 비교 스크립트: `scripts/backtest_baseline_compare.py`
- 결과 로그: `logs/backtest_baseline_12mo_*.log`

---

### 2026-02-03 - P1-623: Phase 4 데이터 파이프라인 정상화

#### 문제 진단
position_history.json에 entry_rsi, target_tp_pct, mfe_pct가 전부 None/0으로 기록됨
- Phase 4 분석 결과: TIMEOUT 100% BAD_ENTRY, avgMFE=0%
- 원인 추적 결과: 파이프라인 자체는 정상, **값 생성/보존 단계에서 버그**

#### 발견된 버그 (3개)

**Bug 1: `_save_position_state()` meta 덮어쓰기** (치명적)
- 위치: `src/strategies/short_track.py:_save_position_state()`
- 원인: trailing/BE 상태 저장 시 meta 파라미터 미전달 → `{}` 로 덮어씀
- 결과: entry_rsi, target_tp_pct 전부 None

**Bug 2: highest_price trailing 조건부 업데이트**
- 위치: `src/strategies/short_track.py:check_exit()`
- 원인: `if pos.trailing_active:` 안에서만 고점 갱신
- 결과: trailing 미활성 시 highest_price = entry_price 고정 → MFE = 0%

**Bug 3: BUY 이벤트 history 오염**
- 원인: `record_entry()` 함수가 exit 필드 비운 채로 history에 저장
- 결과: Phase 4 분석 시 미청산 레코드까지 포함

#### 적용된 패치

**Patch 1: meta 보존** (`ec3e405`)
```python
existing = short_position_state.load_position() or {}
existing_meta = existing.get("meta") or {}
meta_to_save = pos_meta if pos_meta else existing_meta
short_position_state.save_position(..., meta=meta_to_save)
```

**Patch 2: highest_price 무조건 갱신** (`ec3e405`)
```python
# check_exit() 시작부, trailing 블록 밖
if current_price > pos.highest_price:
    pos.highest_price = current_price
    self._save_position_state()
```

**Patch 4: BUY 이벤트 필터링** (`ec3e405`)
```python
records = [r for r in records if r.get("exit_reason") and r.get("exit_time")]
```
- 적용 파일: market_regime.py, timeout_analyzer.py, live_monitor.py, phase4_readiness.py

**Patch 5: RSI/expected_gain_pct 정규화** (`af6e120`)
```python
def _pick_rsi(indicators): ...  # 키 fallback
def _norm_expected_gain(x): ...  # 범위 정규화 (0~20%)
# + [SHORT][META_DEBUG] 로그 추가
```

#### 검증 상태
| 항목 | 상태 |
|------|------|
| RSI 키 확인 | ✅ `'RSI'` (대문자), 값 정상 반환 |
| 코드 배포 | ✅ NAS 적용 완료 |
| 실제 테스트 | ⏳ 진입 대기 (trend_block) |

#### 다음 진입 후 확인 명령어
```bash
# META_DEBUG 로그 확인
sudo docker logs coinet | grep META_DEBUG

# history 최신 레코드 확인
sudo docker exec coinet python3 -c "import json; r=json.load(open('/app/archive/db/position_history.json'))['records'][-1]; print(f\"rsi={r.get('entry_rsi')} tp={r.get('target_tp_pct')} mfe={r.get('mfe_pct')}\")"
```

**커밋:**
- `ec3e405`: fix(P1-623): Phase4 데이터 파이프라인 정상화
- `af6e120`: fix(P1-623): entry_meta RSI/expected_gain_pct 정규화 + 디버그 로그

**상태:** ✅ 코드 완료, ⏳ 실제 진입 시 검증 예정

---

### 2026-02-02 (오후) - Phase 3B LIVE 전환

#### Phase 3B 백테스트 및 LIVE 전환

**Phase 3B: RSI 반전 필터 (tolerance=0)**
- 조건: `curr_rsi > prev_rsi` (RSI 상승 전환 시에만 진입)
- 결과: 거래 43건, 손익 -218,297원, R:R 1.23
- 필터 차단: 360회

**Phase 3B.1 테스트 (tolerance=1, 완화)**
- 결과: 거래 55건, 손익 -261,448원 (악화), R:R 1.05 (하락)
- 결론: 완화가 나쁜 진입 허용 → **3B 원본(tolerance=0) 확정**

**LIVE 가드레일 추가**
- 일 손실 한도: -1.0%
- 주 손실 한도: -3.0%
- 연속 SL 2회 → 24시간 중지
- 하루 최대 거래: 2회
- KST 타임존 적용

**entry_meta wiring (Phase 4 재료)**
- 진입 시 저장: rsi, expected_gain_pct, ai_confidence, volatility_pct
- 청산 시 저장: mfe_pct, highest_price, target_tp_pct, exit_reason
- rsi_slope: TODO (현재 None)

**버그 수정**
- ops_console.sh: `docker restart` → `$DOCKER_CMD restart` (sudo 권한 문제)

**수정 파일:**
1. `main.py` - entry_meta 전달 (2곳)
2. `src/state/short_guardrail_state.py` - 신규 (가드레일 상태 관리)
3. `src/state/short_position_state.py` - 가드레일 기록 + MFE 히스토리
4. `src/state/__init__.py` - guardrail 모듈 export
5. `src/strategies/short_track.py` - 가드레일 체크 + entry_meta 파라미터
6. `scripts/reset_guardrail_for_live.py` - 신규 (가드레일 리셋 스크립트)
7. `scripts/ops_console.sh` - docker restart 버그 수정
8. `scripts/backtest_phase2.py` - Phase 3B 설정 (tolerance=0)

**커밋:**
- cd05c0a: feat(Phase3B): LIVE 가드레일 + entry_meta wiring
- f9071a4: fix(ops_console): docker restart에 DOCKER_CMD 적용

**상태:** ✅ LIVE 전환 완료, 가드레일 작동 확인

#### Phase 4 준비 패키지 구현
- `src/analysis/market_regime.py` - **시장 레짐 감지기**
  - 최근 N건 거래 기반 공격 허가 판단
  - 조건: LIMIT_TP >= 15%, TIMEOUT MFE >= 1.5%, SL <= 25%
  - `check_market_regime(trades)` → `MarketRegime` 반환
  - CLI: `python src/analysis/market_regime.py`

- `src/analysis/timeout_analyzer.py` - **TIMEOUT 사후 평가기**
  - TIMEOUT 거래 분류: MISS_BY_TIME / PARTIAL_SUCCESS / BAD_ENTRY
  - RSI 구간별 분석 (`analyze_timeout_by_rsi`)
  - Phase 4 인사이트 자동 생성

- `scripts/phase4_readiness.py` - **준비 상태 점검**
  - `--check`: 체크리스트 (Claude 끊어도 되는지)
  - `--regime`: 시장 레짐 분석
  - `--timeout`: TIMEOUT 분석
  - `--all`: 전체 실행

**Phase 4 준비 체크리스트:**
- [x] Phase 3B LIVE 안정화
- [x] entry_meta + history 저장 구조
- [x] Guardrail 정상 작동
- [x] Market Regime Trigger 코드
- [x] TIMEOUT 사후 분석기 코드
- [x] Phase 4 로직 OFF 상태

**핵심 철학:**
> "Phase 4 = 새 전략 ❌ / 시장 전환 시 자동 공격 모드 스위치 ⭕"
> 코딩은 지금, 활성화는 시장이 허락할 때.

#### LIVE 모니터링 자동화
- `scripts/live_monitor.py` 신규 생성
  - `--daily`: 일일 리포트 (가드레일 상태 + 당일 거래 + 데이터 품질)
  - `--check-risk`: 위험 신호 감지 (파일 갱신, TIMEOUT 패턴, 비정상 TP)
  - `--phase4`: Phase 4 분석 (30건 이상 축적 시)
- .env 자동 로드 (텔레그램 크레덴셜)
- 로그: `archive/logs/live_monitor.log`
- **NAS Cron 등록**: 09:00/21:00 일일리포트, 2시간마다 위험감지
- 텔레그램 발송 정상 확인

**수정 파일:**
- `scripts/live_monitor.py` (신규)

---

### 2026-02-02 (오전)

#### Phase 1.2 SHORT 엔진 개선 (프로덕션 적용)

**Phase 1.2: 본절 가드 + 조기 트레일링 + 모멘텀 기반 타임아웃 연장**

백테스트 결과 (30분봉 고해상도):
- BE(본절) 청산: 0 → 7건
- TRAIL 청산: 2 → 16건
- TIMEOUT 비율: 89% → 67%

수정 파일:
1. `src/strategies/short_track.py`
   - ShortPosition에 `breakeven_guard_active` 필드 추가
   - EXIT_PRIORITY에 BREAKEVEN 추가 (Priority 1.5)
   - 환경변수 추가:
     - `SHORT_BREAKEVEN_GUARD_PCT` (기본 1.5%)
     - `SHORT_TRAIL_EARLY_PCT` (기본 1.0%)
     - `SHORT_EXTENDED_HOLD_MINUTES` (기본 480분)
   - `check_exit()` 메서드 개선:
     - 본절 가드: +1.5% 터치 시 활성화, 이후 0% 이하로 떨어지면 본절 청산
     - 조기 트레일링: +1.0%에서 트레일링 활성화
     - 모멘텀 기반 타임아웃: 고점 갱신 또는 트레일링 활성 시 연장 타임아웃 적용
   - 상태 저장/복구에 `breakeven_guard_active` 포함
   - `print_status_oneline()`, `print_status()` 출력 개선

2. `src/state/short_position_state.py`
   - `save_position()` 함수에 `breakeven_guard_active` 파라미터 추가
   - 저장 시 be_guard 상태 로그 추가

상태: ✅ 구현 완료, NAS 배포 대기

---

### 2026-01-30

#### 세션 2: LONG 독립 체크 + reconcile 버그 수정 + ops_console 개선

**P1-620: LONG 심볼 독립 체크 (SHORT 스캐너 분리)**
- 문제: LONG이 SHORT 선택 심볼에 종속되어 BTC/ETH 매매 안 함
- 해결: 매 사이클마다 LONG 심볼(BTC/ETH)을 독립적으로 체크
- 커밋: 1de194f
- 상태: ✅ 완료

**P1-621: LONG reconcile 심볼 불일치 버그 수정**
- 문제: BTC 루프에서 ETH state가 CLEARED되는 버그
  - state에 ETH가 있는데 BTC 잔고=0으로 체크 → ETH state 삭제됨
- 해결: `actual_symbol != state_symbol`이면 SKIPPED 반환
- 수정 파일: `src/state/long_position_state.py` (Case 2, Case 4)
- 커밋: 4c63148
- 상태: ✅ 완료, 리빌드 후 테스트 필요

**ops_console 개선**
- 보유현황 표시 형식 변경: "심볼1" → "1." 숫자만 표시, 헤더/구분선 추가
- 컨테이너 시작 시 모드 표시 수정: DRY_RUN_MODE 변수 미사용 버그 → dry_run_val 기반으로 수정
- 커밋: a957918, 58a494a
- 상태: ✅ 완료

**매수 내역 거래 히스토리 기록**
- 문제: 청산(SELL)만 기록되고 매수(BUY)는 기록 안 됨
- 해결:
  - `src/state/position_history.py`: `record_entry()` 함수 추가
  - `main.py`: LONG/SHORT 매수 시 `record_entry()` 호출 추가
  - `scripts/ops_console.sh`: BUY/SELL 구분 표시
- 커밋: 39dbe9d
- 상태: ✅ 완료

#### 세션 1: (오전)
- [x] **P1-616: Sticky 로직 개선**
  - 포지션 없으면 항상 최고점수 심볼 선택 (sticky 무시)
  - 품질 추적: AI 확신도 < 30% 또는 가격 0원 시 low_quality_count 증가
  - SHORT_SCAN_SWITCH_MIN_IMPROVEMENT_PCT: 20%→10% 변경
- [x] **P1-615: SHORT 진입 로직 수정 (SELL→BUY) + 확신도 상향**
  - 문제: AI가 "BUY"(반등 예상) 추천해도 진입 안 됨 (SELL 대기)
  - 수정: short_track.py에서 진입 조건 SELL→BUY로 변경
  - 확신도: 65%→75% 상향 (반등 플레이는 높은 확신 필요)
  - 환경변수 동기화: 로컬 .env.example ↔ NAS .env 일치
- [x] **P1-614: 멀티 포지션 청산 시 상태 동기화 버그 수정**
  - 문제: SHORT/LONG 청산 시 multi_positions.json에서 포지션이 제거되지 않음
    - 결과: AI가 "최대 포지션 2/2" 잘못 인식 → 신규 진입 불가
  - 원인: `close_multi_position()` 호출 누락
  - 수정: main.py에 LONG/SHORT 청산 시 multi_positions 정리 코드 추가
  - 즉시 조치: NAS short_positions.json 수동 클린업 완료
- [x] **P1-611: LONG 정합성 체크 강화 + KST 타임존**
  - main.py: LONG position_state 체크 추가 (SHORT과 동일 패턴)
  - logger.py: KSTFormatter 클래스 추가 (UTC→KST 변환)
  - run.sh: Docker 컨테이너에 TZ=Asia/Seoul 환경변수 추가
- [x] **SHORT_ENTRY_MODE=ai 변경** (NAS .env)
  - 기존: rule 모드 (RSI 기반, AI 무시)
  - 변경: ai 모드 (AI BUY 판단 시에만 진입)
  - 배경: AI가 HOLD 판단했는데 rule 모드로 GLM 진입 → 손실

---

## 오류/수정사항/해야할 작업

### 근시일 작업 예정
- [ ] **스크립트 의존성 정리** (P1-612 예정)
  - 현재: `ops_console.sh` → `ops_start.sh` → `run.sh` → `docker run` 체인 의존
  - 문제: 스크립트 하나 삭제/수정 시 연쇄 장애 가능
  - 목표: 각 스크립트가 독립 실행 가능하도록 리팩토링

- [ ] **SHORT Stagnation Exit (정체 청산)** (P1-613 예정)
  - 배경: 가격이 횡보/정체 시 MaxHold(4시간)까지 자금 묶임
  - 제안: 일정 시간(예: 60분) 동안 가격 변동률 < 0.5% 면 조기 청산
  - 기대효과: 자금 회전율 개선, 기회비용 절감

### 확인 필요
- [ ] ops_console 로그 분석: 과거 로그 파일(trading.log.*)도 포함하도록 수정 (현재 오늘 것만 표시)
- [ ] 텔레그램 명령어 봇 기능 정상 작동 확인 (메뉴 표시, 리포트 데이터 등)
- [ ] 뉴스 차단 원장 개수 vs daily_report 24h 집계 비교
- [x] ~~NAS .env에 MIN_BUY_ORDER_KRW=5000, MIN_SELL_ORDER_KRW=5000 추가 (P1-538)~~ → 검증 완료
- [x] ~~NAS 컨테이너 재시작 후 P1-514 로그 품질 검증~~ → P1-518에서 확인 완료
- [x] ~~NAS 컨테이너 재시작 후 P1-515/P1-517 쿨타임 동작 검증~~ → P1-518에서 확인 완료
- [x] ~~NAS 컨테이너 재시작 후 P1-516 로그 구조 자동 복구 검증~~ → P1-518에서 확인 완료
- [x] ~~NAS 컨테이너 재시작 후 P1-518 권한 자가치유 검증~~ → P1-518 완료

### 작업 방향성: LONG_TRACK MVP (3:4:3 완성)

**현재 상태 진단:**
- SHORT 트랙: 엔진 안정, BTC 단일 심볼만 운영 중 (1단계)
- LONG 트랙: **미구현** (뼈대부터 필요)
- 3:4:3 자금 배분: 설계에만 존재, 코드 없음

**LONG_TRACK MVP 정의:**
- 목표: 3:4:3 중 LONG 30%를 코드로 분리/운용 가능하게
- 대상: KRW-BTC (단일 심볼로 시작, 이후 ETH 추가)
- 철학: 단기 변동 무시, 저점 DCA
- **배포 원칙**: 기본값 OFF → 실거래 영향 0, ON하면 바로 검증 가능

**핵심 설계:**
1. **자금 분리**: RESERVE 30% / SHORT 40% / LONG 30%
2. **포지션 분리**: `track: "LONG"|"SHORT"` 필드로 동일 심볼도 별도 관리
   - data/positions.json에 track 태깅
   - 실제 Upbit 잔고는 하나, 봇 내부에서 "분리 회계"
3. **매수 트리거 (규칙 기반, LLM 없음)**:
   - RSI(1D) ≤ 35
   - 심볼별 24h 쿨다운
   - 고정 금액 DCA (LONG_ORDER_KRW)
   - reserve 절대 침범 금지
4. **익절/손절**: MVP에서 제외, **후속 단계**
   - MVP는 매수 + 보유만
   - long_track.py에 placeholder만 생성:
     - `should_take_profit(...)` → pass
     - `should_stop_loss(...)` → pass
   - 후속에서 LONG_TP_PCT, LONG_SL_PCT 등으로 확장

**구현 순서:**
1. P1-522: allocator.py + exposure.py (자금/노출 계산 기반)
2. P1-523: long_track.py + long_state.json (트리거 + 상태)
3. P1-524: main.py 통합 + dry-run 테스트
4. P1-525: LIVE 전환 + 모니터링

**파일 구조:**
```
# 새로 만들 파일
src/portfolio/allocator.py      # 3:4:3 자금 분리 (reserve/short/long 예산 계산)
src/portfolio/exposure.py       # 트랙별 노출 계산 + 포지션 태깅
src/strategies/long_track.py    # 매수 트리거 + 주문 실행 (익절은 placeholder)
src/state/long_state.py         # 쿨다운/마지막 매수 시각 관리 모듈
data/long_state.json            # 상태 저장 파일

# 수정할 파일
main.py                         # LONG 평가 로직 앞단에 삽입 (토글 OFF면 스킵)
```

**환경변수 추가 예정:**
```bash
RESERVE_RATIO=0.30
SHORT_TRACK_RATIO=0.40
LONG_TRACK_RATIO=0.30
LONG_TRACK_ENABLED=false
LONG_SYMBOLS=KRW-BTC
LONG_ORDER_KRW=10000
LONG_BUY_RSI_THRESHOLD=35
LONG_BUY_COOLDOWN_HOURS=24
```

---

### 후속 작업 후보 (우선순위 정렬)

**[1순위] LONG_TRACK MVP** - ✅ 완료
- [x] P1-522: allocator.py + exposure.py
- [x] P1-523: long_track.py + long_state.json
- [x] P1-524: main.py 통합 + dry-run
- [x] P1-525: LIVE 전환
- [x] P1-535-R01: 익절 + 스코프 잠금
- [x] P1-536/537: 테스트 인프라

**[1순위 신규] LONG_TRACK 안정화**
- [ ] NAS LIVE 통합 테스트 (샌드박스 러너 활용)
- [ ] LONG 손절 로직 (후속 단계)
- [ ] 멀티 심볼 확장 (ETH 추가)

**[2순위] SHORT 확장** - ✅ 완료
- [x] SHORT 멀티 심볼 스캐너 (P1-540 ~ P1-544)
- [x] 안전 필터 (변동성/거래대금/allowlist)
- [x] SHORT 심볼 변경 안정화 (Stickiness) - P1-545, P1-546 완료
- [ ] universe.py (시총/거래량/추세 필터) - 보류

**[3순위] 인프라/부가기능**
- [ ] 에러 리포트 텔레그램 즉시 전송
- [ ] 로그 로테이션/삭제 정책
- [ ] P1-5XX: Ollama Provider Skeleton
- [ ] P1-5XX: LLM 결과 정규화 레이어

### 기술 부채 / 확장 시 이관 필요 (Tech Debt)
- **P1-515 쿨타임 상태 저장**: 현재 메모리 기반 (클래스 변수)
  - 현재: 단일 프로세스 → 문제 없음, 재시작 시 초기화 허용
  - **확장 시**: 멀티프로세스/멀티컨테이너 → `data/gemini_key_state.json` 또는 Redis로 이관 필요
  - 트리거: 봇 인스턴스 2개 이상 운영할 때

### 의도적 보류 항목 (Backlog)

아래는 **의도적으로 미루기로 합의된 항목**들이다.

#### 1. 뉴스 필터 완화 관련

**(a) 옵션 2: Soft Gate (비율 감점 매수)**
- 상태: 보류
- 이유: 전략 변경에 해당 → 백테스트/데이터 없이 위험
- 재개 조건: 뉴스 차단 빈도 vs 실제 수익 기회 상관관계 데이터 확보 후 (최소 1~2주 계측 데이터 필요)
- 핵심: "위험하면 약하게 들어간다" (의사결정 단계 변경)

**(b) 옵션 3: 마이크로 BUY**
- 상태: 보류 (1회성 검증용 후보)
- 이유: 테스트 구멍이 정책으로 굳어질 위험
- 재개 조건: end-to-end 파이프라인 검증이 필요할 때 단 1회
- 핵심: 실행 단계 예외, 지속 사용 금지

#### 2. 뉴스 필터 Hard / Soft 분리 (옵션 4)
- 상태: 보류 (중기 설계)
- 이유: 구조 설계 작업, 당장 수익/안정성에 영향 없음
- 재개 조건: Soft Gate를 도입하기로 결정된 이후
- 핵심: Hard = 무조건 차단, Soft = 감점/비율 조정

#### 3. run.sh 관련 확장 작업
- 상태: 보류
- 이유: 현재 운영 안정, 정책/계측은 코드 레벨에서 충분
- 보류된 아이디어: 관측 모드 플래그 (NEWS_FILTER_MODE=observe), 테스트/운영 phase 분리
- 재개 조건: 운영 모드가 2개 이상으로 갈 때

#### 4. Gemini / LLM 관련 추가 정리
- 상태: 보류
- 이유: P1-308으로 Provider 확장 대비 구조 정비 완료 (실사용은 Gemini 고정), 지금은 안정성 > 확장성
- 보류 항목: 로컬 LLM 전환, LLM 장애 시 리포트 표현 개선

### 현재 진행 중 (Active)
- **P1-610: AI 자율 멀티 포지션 매매 시스템** - 🔄 진행 중
  - Phase 1-4 (방식 2): ✅ main 브랜치 배포 완료
    - N개 코인 동시 거래, AI가 배분 비율/타이밍 결정
    - 예비자금 80% 확신도 이상 시 15%까지 사용
  - Phase 5 (방식 3): ✅ 인프라 구현 완료 (`feature/p1-610-method3` 브랜치)
    - 지정가 주문 (execute_limit_buy/sell)
    - 미체결 주문 관리 (pending_orders.py)
    - 조건부 주문 엔진 (conditional_engine.py)
    - **다음**: main.py 통합 + 테스트 후 머지
- **SHORT 엔진 SSOT 정리** - ✅ 완료 (P1-584)
  - 포지션 SSOT: `short_position_state.json` 단일화
  - PositionManager SHORT 가드 추가 (충돌 방지)
  - reconcile 결과 KEEP/CLEARED/FIXED 표준화
  - 상태: LIVE 운영 안전
- **일일 운영 리포트** - ✅ 완료 (P1-583)
  - `scripts/make_daily_report.sh`
  - 거래요약, 포지션, 에러로그 자동 리포트 생성
- **SHORT 멀티심볼 스캐너** - ✅ 구현 완료 (P1-540 ~ P1-546)
  - 거래대금/변동성 기반 점수화
  - 안전 필터 (변동성 상한, 거래대금 하한, allowlist)
  - Stickiness (심볼 회전 억제) + 로그 정합성
  - 상태: 기본값 OFF, SHORT_SCAN_ENABLED=true로 활성화 가능
- **LONG_TRACK MVP** - ⚠️ 비활성화 권고
  - P1-522~525: allocator, exposure, long_track, long_state 구현
  - P1-535-R01: 익절 로직 + 스코프 잠금
  - **주의**: 손절 로직 미구현, LONG_TRACK_ENABLED=false 유지
  - 다음 스텝: LONG 손절 로직 구현
- **P1-536/537: 테스트 인프라** - ✅ 구축 완료
  - Balance Sandbox + Test Runner
  - 회귀 테스트 1커맨드 실행 가능
- **P1-520: 관측 자동화** - 백그라운드 동작 중
  - 크론: 4시간마다 자동 스냅샷
  - 산출물: `logs/reports/YYYYMM/p1_519_snapshot_*.txt`
- **SHORT 트랙** - LIVE 운영 중 (안정)
  - 상태: 정상 동작, SSOT 정리 완료

---

## 날짜별 작업 내역

### 2026-01-29

#### 세션 2: P1-610 Phase5 - 지정가/조건부 주문 인프라 (브랜치: feature/p1-610-method3)

**P1-610 Phase5-1: 지정가 주문 인프라 (trader.py)**
- `execute_limit_buy(symbol, price, amount/volume)` 추가
- `execute_limit_sell(symbol, price, quantity)` 추가
- `cancel_order(uuid)` 추가
- `get_order_status(uuid)` 추가
- `get_open_orders(symbol)` 추가
- `LimitOrderResult`, `OrderStatusResult`, `OrderState` 데이터클래스 추가
- 커밋: db68a5e
- 상태: ✅ 완료

**P1-610 Phase5-2: 미체결 주문 상태 관리 (src/orders/pending_orders.py)**
- `PendingOrderManager` 클래스 신규 생성
- 미체결 주문 추가/조회/갱신/삭제
- 만료 주문 체크 (`get_expired_orders`)
- 자동 정리 (`cleanup_old_orders`)
- 상태 파일: `data/pending_orders.json`
- 상태: ✅ 완료

**P1-610 Phase5-3: AI 응답 스키마 확장 (base_provider.py)**
- `TradingDecision`에 새 필드 추가:
  - `price_type`: "market" | "limit"
  - `target_price`: 지정가
  - `expire_minutes`: 만료 시간
  - `fallback`: "market" | "cancel"
  - `planned_orders`: 미래 계획 주문 목록
- `PlannedOrder` 데이터클래스 추가
- 상태: ✅ 완료

**P1-610 Phase5-4: 조건부 주문 엔진 (src/orders/conditional_engine.py)**
- `ConditionalOrderEngine` 클래스 신규 생성
- 조건 유형 지원:
  - `price_drop_N%`: 기준가 대비 N% 하락 시
  - `price_rise_N%`: 기준가 대비 N% 상승 시
  - `price_below_N`: N원 이하 시
  - `price_above_N`: N원 이상 시
  - `time_after_Nm/Nh`: N분/시간 후
- `evaluate_all()`: 매 사이클 조건 평가
- 상태 파일: `data/conditional_orders.json`
- 상태: ✅ 완료

**새 파일:**
- `src/orders/__init__.py`
- `src/orders/pending_orders.py`
- `src/orders/conditional_engine.py`
- `docs/work_order/P1-610-phase5.md`

**브랜치 현황:**
- `feature/p1-610-method3` 브랜치에서 작업 (main 영향 없음)
- 다음 스텝: main.py 통합 + 테스트 후 머지

---

#### 세션 1: 포지션 상태 라이프사이클 개선 (P1-607, P1-608)

**P1-607: LONG/SHORT 동일 심볼 충돌 방지**
- 문제: LONG(KRW-BTC)과 SHORT이 같은 심볼 동시 매매 시 충돌
  - SHORT 청산 시 `sell_all=True`로 LONG 물량까지 매도 위험
- 해결: 2중 가드 도입
  - `src/short_symbol_scanner.py`: `LONG_SYMBOLS` 자동 제외
  - `src/strategies/short_track.py`: `should_enter()`에 LONG 심볼 가드
- 커밋: 12f3573
- 상태: ✅ 완료

**P1-608: 포지션 상태 라이프사이클 개선 (OPEN → CLOSING → CLOSED)**
- 문제: `clear_position()`이 상태 파일 삭제 → 컨테이너 다운 시 orphan 발생
- 해결:
  - 상태 라이프사이클 3단계: OPEN → CLOSING → CLOSED
  - 히스토리 분리 저장: `data/position_history.json` (최근 500건 롤링)
  - 컨테이너 다운 시 CLOSING 상태 감지 → 거래소 잔고 확인 후 복구
- 수정 파일:
  - `src/state/position_history.py` (신규)
  - `src/state/short_position_state.py`: `set_closing()`, `close_position()`, `rollback_closing()` 추가
  - `src/state/long_position_state.py`: 동일 패턴 적용
  - `main.py`: 매도 플로우에 CLOSING 단계 삽입, 시작 시 복구 로직 추가
- 테스트: `tests/test_p1_608_state_lifecycle.py` 8개 TC 전부 PASS
- 커밋: a1f9ff1
- 상태: ✅ 완료

**운영 환경 반영**
- NAS Docker 리빌드 및 배포
- `.env` 수정: `LONG_SYMBOLS=KRW-BTC,KRW-ETH`, `SHORT_PRIORITY_SYMBOLS=` (클리어)
- P1-607 정상 동작 확인: `[SHORT_SCANNER][P1-607] LONG 심볼 제외: ['KRW-BTC', 'KRW-ETH']`

---

### 2026-01-25

#### 세션 1: 알림 디듀프 확장 및 운영 안정화 (P1-601 ~ P1-604)

**P1-601: 텔레그램/로그 알림 디듀프 확장**
- `ALERT_DEDUP_ENABLED` 환경변수 (비활성화 옵션)
- `ALERT_DEDUP_MAX_SUPPRESS=50` (최대 억제 횟수)
- 억제 횟수 누적 → TTL 만료/MAX_SUPPRESS 시 요약 전송
- `format_ops_summary()` 헬퍼 함수 추가
- TC04~TC06 테스트 케이스 추가
- 커밋: cc2154a, 42a6501, 9222443
- 상태: ✅ 완료

**P1-602: 정합성 알림 폭주 종단 차단**
- 모든 SYNC ERROR 경로에 dedup 적용 확인
- SHORT SELL (SAFE_HOLD, SELL_RETRY) → dedup 적용
- LONG reconcile (GHOST_STATE, QTY_DIFF) → 알림 추가 + dedup 적용
- AI 분석 실패 (AI_FAIL) → dedup 적용
- 메인 루프 에러 (LOOP_{ErrorType}) → dedup 적용
- TC07 종단 테스트 추가 (가짜 notifier로 10회 호출 → 1회만 send)
- 커밋: cf62ade
- 상태: ✅ 완료

**P1-603: 상태 파일 권한·손상 자동복구 표준화**
- `src/utils/state_utils.py` 신규 생성
  - `atomic_write_json()` - 원자적 쓰기 (임시파일 → rename)
  - `backup_corrupt_file()` - 월별 백업 (`data/backup/YYYY-MM/`)
  - `check_state_health()` - 전체 state 파일 점검
  - `fix_file_permissions()` - 권한 통일 (0o666)
- alert_dedup.py, long_position_state.py에 원자적 쓰기 적용
- ops_start.sh STEP 5 "State Health Check" 추가
- 커밋: 2e380fd
- 상태: ✅ 완료

**P1-604: ops_health.sh 운영 상태 종합 진단**
- `sudo ./scripts/ops_health.sh` 단일 명령으로 전체 상태 확인
- 출력 항목: container, mode, short/long, symbol, pos, errors, state, uptime
- `-v` 옵션: 상세 모드 (watchdog, 최신 daily report 등)
- 이상 시 exit code 1
- 커밋: d972526, cd6b54f, a858213, 8c8de69
- 상태: ✅ 완료

---

### 2026-01-24

#### 세션 1: SHORT SSOT 정리 및 운영 안정화

**전체 코드 리뷰**
- SHORT 엔진: 95% 완성도, LIVE 운영 가능
- LONG 엔진: 50% 완성도, 비활성화 권고 (익절/손절 미구현)
- 포지션 추적 이중성 문제 발견 (position_manager ↔ short_engine)
- 상태: 분석 완료

**P1-583: 일일 운영 리포트 생성**
- `scripts/make_daily_report.sh` 생성
- 리포트 내용: 거래 요약, 포지션, SHORT_SCAN 상태, 에러 로그, 로그 통계
- 출력 위치: `logs/reports/YYYYMM/daily_YYYYMMDD.md`
- 버그 수정: `set -euo pipefail` → `set -uo pipefail` (grep 실패 시 종료 방지)
- 버그 수정: `|| echo "0"` → `|| true` (출력 중복 문제)
- 커밋: a86fc8d, e43eb41
- 상태: ✅ 완료

**P1-584: SHORT 포지션 SSOT 정리 및 충돌 방지**
- R1: SHORT 포지션 SSOT = `short_position_state.json` 단일화
- R2: PositionManager에 SHORT 가드 추가 (`[BLOCKED]` 로그)
- R3: reconcile 결과 KEEP/CLEARED/FIXED 표준화
- R4: 표준 로그 패턴 (`[SHORT_STATE]`, `[SHORT_RECONCILE]`)
- R5: JSON 파싱 실패 시 크래시 방지, 백업 후 복구
- main.py에서 SHORT 포지션 position_manager 호출 제거
- 커밋: 1bc92ae
- 테스트: T1(기본 실행), T2(깨진 JSON) PASS
- 상태: ✅ 완료

**포지션 정합성 불일치 해결 (운영)**
- 증상: state=KRW-SOL OPEN, 실제 잔고=0
- 조치: `rm short_position_state.json` + `docker restart coinet`
- 결과: 정상 복구

---

### 2026-01-21

#### P1-538: 최소주문금액 환경변수화 (BUY/SELL 분리)
- `src/config.py`: `get_min_buy_order_krw()`, `get_min_sell_order_krw()` 함수 추가
- `main.py`: 5곳 하드코딩 → 함수 호출로 교체
- `src/budget_manager.py`: 1곳 하드코딩 → 함수 호출로 교체
- `src/trader.py`: 2곳 하드코딩 → 함수 호출로 교체
- `.env.example`: `MIN_BUY_ORDER_KRW`, `MIN_SELL_ORDER_KRW` 추가
- 비정상 값(<=0, 파싱 실패) → 기본값 5000 폴백 + WARN 1회
- 커밋: d030c8e
- 상태: ✅ 완료

#### P1-539: LIVE_TEST_PARAMS deprecated + MIN_ORDER 로그
- `src/config.py`: LIVE_TEST_PARAMS에 deprecated 주석 추가, min_order_krw 필드 제거
- `main.py`: `[MIN_ORDER] buy=X sell=Y` 시작 로그 추가
- 상태: ✅ 완료

#### P1-540: SHORT 멀티심볼 스캐너
- `src/short_symbol_scanner.py` 신규 생성
  - 거래대금(70%) + 변동성(30%) 기준 점수화
  - 환경변수: SHORT_SCAN_ENABLED, SHORT_SCAN_TOP_N, SHORT_PRIORITY_SYMBOLS, SHORT_EXCLUDE_SYMBOLS
  - 기본값 OFF → 기존 KRW-BTC 단일 동작
- `main.py`: 스캐너 초기화 + 심볼 설정 로직 추가
- `.env.example`: SHORT 스캐너 환경변수 섹션 추가
- 상태: ✅ 완료

#### P1-540-R01: 스캐너 결과 실 적용
- `main.py`: `select_trading_symbol()` 함수 추가
- 스캐너 결과를 실제 트레이딩 사이클에 적용
- `[SHORT_SCAN] selected=... source=scanner candidates=N` 로그
- 상태: ✅ 완료

#### P1-541: SHORT 스캐너 로그 표준화
- `ScanResult` 데이터클래스 추가 (메타정보 포함)
- `scan_with_meta()` 메서드 추가
- 상세 로그: enabled, priority, exclude, topK 랭킹, selected
- 상태: ✅ 완료

#### P1-541-R01: scan_with_meta() 로그 누락 회귀 수정
- **문제**: `scan_with_meta()`가 `scan()`의 로그를 출력하지 않음
- **해결**: `_scan_core(verbose)` 공용 코어 함수 추가
- `scan()`, `scan_with_meta()` 모두 `_scan_core()` 래핑
- verbose 조건: `SHORT_SCAN_LOG_TOPK > 0`
- 커밋: 8f21bff
- 상태: ✅ 완료

#### P1-542: SHORT 멀티심볼 사이클 단위 운영
- 시작 시 심볼 고정 제거 → 매 사이클마다 `select_trading_symbol()` 호출
- 사이클 내에서는 `pinned_symbol` 유지
- 로그: `[CYCLE] symbol=... source=...`, `[CYCLE] pinned_symbol=... (cycle-fixed)`
- 상태: ✅ 완료

#### P1-543: SHORT 스캐너 topK 로그 안정화
- 후보 부족 시 사유 출력: `(no candidates after filter)`, `(only N candidates)`
- selected가 topK에 없을 때 WARN 출력
- 상태: ✅ 완료

#### P1-544: SHORT 스캐너 안전 필터
- **신규 환경변수**:
  - `SHORT_SCAN_MAX_VOLATILITY_PCT`: 변동성 상한 (%, 0=비활성)
  - `SHORT_SCAN_MIN_VOLUME_KRW`: 거래대금 하한 (KRW, 0=비활성)
  - `SHORT_SCAN_EXCLUDE_STABLES`: 스테이블코인 자동 제외
  - `SHORT_SCAN_ALLOWLIST`: 허용 심볼 목록 (빈값=비활성)
- **필터 로직**: `_scan_core()` 내 안전 필터 단계 추가
- **필터 로그**: `filtered_by_volatility=N`, `filtered_by_volume=N`, `filtered_by_allowlist=N`
- **fallback**: 후보 0개 시 `[SHORT_SCAN][WARN] no candidates after safety filter → fallback`
- 커밋: 56018de
- 상태: ✅ 완료

#### P1-545: SHORT 심볼 Stickiness (회전 억제)
- **목적**: 매 사이클마다 심볼 플립 방지 → 포지션/주문 안정성 유지
- **신규 모듈**: `src/state/short_scan_state.py`
  - `load_state()`, `save_state()`: 상태 파일 관리
  - `get_selected_info()`, `set_selected_symbol()`: 선택 심볼 저장/조회
  - `is_within_ttl()`: TTL 기반 유지 판단
  - 환경변수 파서: `parse_sticky_minutes()`, `parse_switch_min_improvement_pct()`, `parse_block_switch_when_position()`
- **상태 파일**: `data/short_scan_state.json`
- **신규 환경변수**:
  - `SHORT_SCAN_STICKY_MINUTES=60`: 고정 유지 기간 (분)
  - `SHORT_SCAN_SWITCH_MIN_IMPROVEMENT_PCT=0.20`: 교체 최소 개선폭
  - `SHORT_SCAN_BLOCK_SWITCH_WHEN_POSITION=true`: 포지션 보유 시 교체 차단
- **main.py 수정**:
  - `select_trading_symbol()` 내 stickiness 로직 추가
  - TTL 내 유지, 점수 개선 판단, 포지션 보유 판단
- **로그**:
  - `[SHORT_SCAN] sticky_hold symbol=... reason=within_ttl|position_open|no_candidates`
  - `[SHORT_SCAN] sticky_switch from=... to=... reason=score_improved`
- 커밋: ec81dda
- 상태: ✅ 완료

#### P1-546: SHORT_SCAN/CYCLE source 라벨 정합성
- **문제**: no-candidates + sticky_hold 상황에서
  - selected 라인: `source=sticky_hold`
  - cycle 라인: `source=fallback` (불일치)
- **해결**: sticky_hold 케이스에서 반환값 source를 `"sticky_hold"`로 통일
- **변경 위치**: `main.py` `select_trading_symbol()` 내 3곳
  - position_open 케이스: `return current_state.symbol, "sticky_hold", 0`
  - within_ttl 케이스: `return current_state.symbol, "sticky_hold", 0`
  - no_improvement 케이스: `return current_state.symbol, "sticky_hold", len(scan_result.top_symbols)`
- 커밋: 8dd35f8
- 상태: ✅ 완료

#### 오늘 작업 성격 요약
- ✅ SHORT 멀티심볼 스캐너 정식 도입 (P1-540 ~ P1-544)
- ✅ 스캐너 로그/가시성 강화 (P1-541, P1-541-R01, P1-543)
- ✅ 안전 필터 도입 (변동성/거래대금/allowlist)
- ✅ 사이클 단위 심볼 선택 로직 (P1-542)
- ✅ 심볼 Stickiness 도입 (P1-545)
- ✅ 로그 source 정합성 수정 (P1-546)
- ❌ 전략/정책 변경: 스캐너 기본값 OFF 유지

> SHORT 멀티심볼 스캐너 + 안전 필터 + Stickiness + 로그 정합성까지 완성.
> 기본값 OFF 상태로 배포되어 기존 KRW-BTC 운영에 영향 없음.
> LIVE에서 ON 시 즉시 멀티심볼 스캔 동작.

### 2026-01-20

#### 세션 1: LONG_TRACK MVP 구현 착수

**디렉토리 구조 정리**
- **문제**: `coinet/coinet/...` 중첩 구조로 인한 혼란
- **해결**: coinet/ 내용을 루트로 이동, 중복 파일 삭제
- 커밋: 760affe
- 상태: ✅ 완료

**LONG_TRACK MVP 설계 검토**
- SHORT: BTC 단일 심볼, 엔진 안정
- LONG: 미구현 → MVP 구현 착수
- 배포 원칙: 기본값 OFF → 실거래 영향 0
- 상태: 설계 완료

**P1-522~P1-525: LONG_TRACK MVP 구현**
- P1-522: allocator.py + exposure.py (자금/노출 계산)
- P1-523: long_track.py + long_state.json (트리거 + 상태)
- P1-524: main.py 통합 + dry-run 테스트
- P1-525: LIVE 전환
- 상태: MVP 코어 완료, 후속 작업 진행

**예산 산출 조사**
- 3:4:3 자금 배분 공식 확정
- LONG 트랙 예산: `total_krw × 0.30 - long_exposure`
- 최소 주문금액 방어 로직 추가

#### 세션 2: SYNC 안정화 + LONG 익절 + 샌드박스

**P1-527/P1-532: DRY_RUN 모드 일관성**
- 문제: LIVE 컨테이너에서 DRY_RUN=true가 중복 주입
- 해결: temp env 파일에서 DRY_RUN 라인 필터링
- 커밋: 7e82926
- 상태: ✅ 완료

**P1-528: SYNC 안정성 강화**
- 미추적 포지션 감지 시 LONG 상태 확인 로직 추가
- long_state.json에 해당 심볼 기록이 있으면 SYNC OK 처리
- "LONG 상태 존재 - 거래소 잔고 인정" 로그 출력
- 커밋: d0877f4 (R01)
- 상태: ✅ 완료

**P1-529: LONG 실매수 체결 시 PositionManager 등록**
- LONG 매수 체결 시 포지션 자동 등록
- position_type="LONG" 필드 추가
- 커밋: e86f3f6
- 상태: ✅ 완료

**P1-531: Telegram HTML 파싱 오류 제거**
- 특수문자(<, >, &)로 인한 HTML 파싱 에러 해결
- parse_mode를 HTML에서 plain text로 전환
- 커밋: 7e82926
- 상태: ✅ 완료

**P1-533/R01: LIVE exec 단발 실행 시 LONG 주문 금지**
- ALLOW_LONG_LIVE_EXEC 환경변수 가드 추가
- R00: 초기 설계 (컨테이너 레벨 ENV → 설계 결함)
- R01: 명령 레벨로 수정 (`ALLOW_LONG_LIVE_EXEC=yes python main.py`)
- 커밋: 669af84
- 상태: ✅ 완료

**P1-534: LONG 전략 설정 요약 출력**
- run.sh 시작 시 LONG 설정값 표시
- 위험 설정 경고 (쿨다운 < 6시간)
- 커밋: (P1-533과 동일 커밋)
- 상태: ✅ 완료

**P1-535/R01: LONG 익절(Take Profit) MVP**
- LONG_TAKE_PROFIT_RATE 환경변수 추가 (기본값 0.20 = 20%)
- check_take_profit() 메서드 구현
- ExitReason.TAKE_PROFIT enum 추가
- R01: 스코프 잠금 - LONG 포지션에만 익절 적용
  - Position 데이터클래스에 position_type 필드 추가
  - is_long 프로퍼티 추가
- 커밋: 19d4570
- 상태: ✅ 완료

**P1-536: Balance Sandbox Hook**
- 실거래 없이 포지션/잔고 케이스 재현용 샌드박스
- src/utils/sandbox.py 신규 생성
- 환경변수: BALANCE_SANDBOX, SANDBOX_SYMBOL, SANDBOX_QTY, SANDBOX_PRICE
- trader.py에 샌드박스 오버라이드 + 주문 차단 로직 추가
- 커밋: 7b95dfd
- 상태: ✅ 완료

**P1-537: 샌드박스 테스트 러너**
- scripts/run_sandbox_tests.sh 신규 생성
- 표준 TC 5개 1커맨드 실행 + 결과 요약 출력
  - TC-1: SANDBOX ON 표시
  - TC-2: SYNC 미추적 포지션 → HALT
  - TC-3: SYNC long_state 존재 → OK
  - TC-4: SYNC 유령 포지션 → HALT
  - TC-5: TAKE_PROFIT 스코프 잠금 (SHORT 미발동)
- 데이터 백업/복원 메커니즘 포함
- 커밋: 7b95dfd
- 상태: ✅ 완료 (Docker exec 수정은 후속)

#### 오늘 작업 성격 요약
- ✅ LONG_TRACK MVP 코어 구현 완료
- ✅ SYNC 안정성 강화 (LONG 상태 인식)
- ✅ LONG 익절 로직 추가 (스코프 잠금)
- ✅ 테스트 인프라 구축 (Balance Sandbox + Test Runner)
- ❌ 전략/정책 변경: LONG 트랙 활성화 (LONG_TRACK_ENABLED=true 시)

> LONG_TRACK MVP가 코드로 완성되었다. 기본값 OFF 상태로 배포되어 기존 SHORT 운영에 영향 없음.
> 샌드박스와 테스트 러너로 회귀 테스트 인프라 구축 완료.

### 2026-01-19

#### P1-520 관측 자동화 스크립트 안정화
- **R01-02**: `grep -c` 0매칭 시 `0\n0` 중복 출력 버그 수정
- **R01-03**: `umask 022` 추가로 root cron 실행 시 파일 권한 644 보장
- **R01-04**: Last 24h 뉴스 차단 이벤트 정확 계산 (python3)
- 크론 등록: 4시간 단위 (`0 */4 * * *`)
- 4시간 크론 정상 동작 확인 (스냅샷 누적 중)

#### 현재 BUY 0 상태 분석 결과
- 시장 하락 추세(TREND_DOWN) 100%
- 뉴스 차단 및 시스템 폴백 영향 없음
- 정책/로직 변경 없이 관측 유지 결정

#### 결론
- 지금은 의도적으로 아무것도 바꾸지 않는 단계
- 관측 자동화 완료 → 데이터 축적 대기
- **현재 상태: "사면 안 되는 장에서 정확히 안 사고 있는 상태"**

### 2026-01-18

#### P1-517: Gemini API Key 쿨타임 파라미터화 + 파싱 방어 (P1-515 기반)
- `coinet/src/ai/gemini_provider.py` 수정
- **R01-00**: 환경변수 `GEMINI_COOLDOWN_SEC` 파라미터화
  - 기본값: 3600초 (60분)
  - 최소 60초 방어 (잘못된 값 자동 보정)
- **R01-01**: 파싱 방어 강화
  - 빈 값 / 문자열 / 음수 → 기본값 폴백
  - `_parse_cooldown_seconds()` 유틸 함수 분리
  - 경고 1회만 출력 (스팸 방지)
- **로그 포맷 개선**:
  - `[COOLDOWN]`: 분(소수점 1자리) + err 요약
  - `[SKIP]`: remaining=초 단위
  - `[RECOVER]`: cooldown=초 단위
- 상태: 구현 완료, 검증 대기

#### P1-516: 로그 디렉토리 구조 표준화 + 자동 복구
- `scripts/fix_logs_layout.sh` 신규 생성
- **R01-00**: 로그 구조 자동 복구 스크립트
  - 디렉토리 강제 생성: logs/{debug,error,trading,reports_daily,reports}
  - 루트 파일 안전 이동: `debug.log.*`, `error.log.*`, `trading.log.*`만 대상
  - 심링크 보장: debug.log → debug/debug.log 등
  - 레거시 호환: logs/reports/daily → ../reports_daily
  - 권한 완화: chmod g+rwX
- **R01-01**: 심링크 교체 원자적 처리
  - `rm -f` + `ln -s` → `ln -sfn` (원자적 교체)
- `run.sh`에서 컨테이너 시작 전 자동 실행
- 상태: 구현 완료, 검증 대기

#### P1-518: 런타임 권한 Self-heal 강화
- `run.sh` `fix_runtime_perms()` 강화
- **핵심 기능**:
  - 핵심 디렉토리 8개 개별 생성 (data, logs, logs/{debug,error,trading,...,errors})
  - chown -R 시도 (실패 시 WARN, 중단 없음)
  - 디렉토리 권한: u+rwX,g+rwX
  - 핵심 파일 권한: trading_stats.json, news_blocked_events.json, 로그 파일들
  - 심링크 타겟(readlink -f) 실제 파일까지 chmod
  - 쓰기 검증: .perm_test 생성/삭제
- **로그 태그**: `[PERMS]`
- **목적**: NAS/Docker/root 생성물 권한 문제로 인한 운영 중단 방지
- 상태: 구현 완료, 검증 대기

#### P1-518: 완료 상태 확인
- 권한 self-heal, 로그 구조, 재시작 내구성 모두 정상
- LIVE 환경에서 안정 동작 확인
- 상태: ✅ 완료

#### P1-519: BUY 부재 원인 1차 관측 분석
- 분석 기간: 약 6시간 (13→14 사이클)
- 결과:
  - BUY 0 / HOLD 100%
  - HOLD 사유 100% = TREND_DOWN
  - 뉴스 차단: 최근 24h 0건
  - 시스템 폴백/LLM 실패 0건
- 결론:
  - BUY 부재 원인은 정책/시스템이 아니라 **시장 하락 추세**
  - 전략이 의도대로 정상 동작 중임을 확인
- 상태: ✅ 완료

#### P1-520: P1-519 관측 자동화 구축
- 관측 스크립트 작성: `scripts/p1_520_observe_p1_519.sh`
- 크론잡 등록: **4시간마다** 실행 (`0 */4 * * *`)
- 산출물: `logs/reports/YYYYMM/p1_519_snapshot_*.txt`
- 목적:
  - 동일 분석 결과를 시간 축으로 누적
  - 24~48시간 후 패턴 반복성 비교
- 상태: ✅ 완료

#### P1-520-R01-02: 버그 수정
- **문제**: `grep -c` + `|| echo 0`로 인해 `0\n0` 출력되는 버그
- **수정**: `VAR="$(cmd)" || VAR=0` 패턴으로 변경
- **추가**: `chmod 644` - root 실행 시에도 일반 사용자가 스냅샷 읽기 가능
- 상태: ✅ 완료

#### Git / NAS 환경 개선 (운영 영향 없음)
- credential cache 경고 완화: `~/.cache`, `~/.cache/git/credential` 권한 0700 조정
- **NAS credential helper 정상 동작 확인**: SSH를 통한 원격 git pull 가능
- coinet 운영/크론/트레이딩에는 영향 없음

#### 오늘 작업 성격 요약
- ❌ 전략/정책 변경 없음
- ❌ 매매 로직 변경 없음
- ✅ 운영 내구성 강화 (P1-518 확인)
- ✅ 관측 자동화 구축 (P1-519, P1-520)
- → **운영 인프라 Phase 종료, 관측 Phase 진입**

> 운영 안정화(P1-518) 이후 BUY 부재 원인을 관측으로 확정(P1-519)했고,
> 동일 분석을 자동으로 누적하기 위한 관측 크론(P1-520)을 구축했다.
> 현재는 전략이 정상 동작 중이며, 다음 판단은 시간과 데이터에 맡기는 단계다.

**현재 coinet 상태: "사면 안 되는 장에서 정확히 안 사고 있는 상태"**

#### 다음 판단 트리거
- BUY 발생
- UPTREND + 뉴스 차단 재등장
- HOLD reason 분포 변화

### 2026-01-16
- **P1-512**: database.py ORDER BY 버그 수정 (Critical)
  - 문제: `ORDER BY timestamp ASC LIMIT 100` → 가장 오래된 100개 반환
  - 원인: DB에 223개 데이터 중 오래된 100개만 사용 → 48시간 동결된 시세 데이터
  - 수정: 서브쿼리로 최신 N개 선택 후 시간순 정렬
  - 상태: 완료 (0d49b99)

- **run.sh**: fix_runtime_perms() 권한 자가치유 추가
  - Synology root 생성물 권한 문제 사전 방지
  - 상태: 완료 (0d49b99)

- **워크오더 카테고리 재배정** (10개 파일)
  - P0-101~104 → P0-201~204 (2XX Exchange)
  - P0-105~106 → P0-305~306 (3XX AI/Decision)
  - P1-501 → P1-101 (1XX Runtime)
  - P1-502 → P1-402 (4XX Data/DB)
  - P1-508 → P1-308 (3XX AI/Decision)
  - 상태: 완료 (0d49b99)

- **P1-509**: 뉴스 필터 차단 계측 강화
  - `news_block_tracker.py` 신규: 차단 이벤트 JSON 저장
  - `main.py` 수정: 뉴스 차단 시 계측 로직 추가
  - `daily_report.sh` 수정: [5] News Filter 통계 섹션 추가
  - 상태: 완료 (0d49b99)

- **P1-510**: 뉴스 필터 차단 계측 유지 및 데이터 축적 단계 고정
  - 코드 변경 없는 운영 정책 고정/관측 단계 선언용 문서 작업
  - 정책 변경 없이 데이터 수집만 진행
  - 의사결정 보류 항목 문서화 (Soft Gate, Micro BUY 등)
  - 상태: 완료 (문서화)

- **P1-509 검증 완료**
  - 저장/집계/리포트 정상 동작 확인
  - `data/news_blocked_events.json` 누적 데이터 정상
  - 상태: ✅ 완료

- **P1-513**: 로그 디렉토리 구조 표준화 + 심링크 (NAS 작업)
  - `logs/` 하위: trading/, debug/, error/, reports_daily/ 분리
  - 심링크 하위호환: logs/trading.log → trading/trading.log 등
  - logs/reports/daily → ../reports_daily 심링크
  - 상태: ✅ 완료 (NAS 직접 작업, 코드 변경 없음)

- **P1-514**: 로그 품질/분류 개선 (bc06fd2)
  - `logger.py`: log_error() 예외 컨텍스트 체크 (NoneType: None 방지)
  - `logger.py`: log_policy_block() 메서드 추가 (INFO 레벨)
  - `main.py`: EntryGuard 차단 → log_policy_block() 변경 (ERROR→INFO)
  - `daily_report.sh`: [1] Errors 필터 강화 + EntryGuard 제외
  - 상태: ✅ 완료

- **미적용 소소한 개선 (다음 작업 시)**
  - news_blocked_events.json 파일 끝 개행 추가 (가독성/툴링용, 기능 무관)

### 2026-01-14
- **P1-308**: LLM Provider 확장 대비 구조 정비 (구 P1-508)
  - `disabled_provider.py` 신규 생성 (항상 HOLD 반환)
  - `__init__.py` 수정: `LLM_PROVIDER` 환경변수 지원, `disabled` 옵션 추가
  - `.env.example` 수정: 미래 LLM 설정 주석 추가 (OLLAMA_BASE_URL 등)
  - Provider 선택 우선순위: 파라미터 → LLM_PROVIDER → AI_PROVIDER → gemini
  - 상태: 완료 (0d49b99)

### 2026-01-13
- **P1-507**: 에러 발생 즉시 Error Report 저장
  - `error_reporter.py` 신규 모듈
  - `sys.excepthook` + `threading.excepthook` 설치
  - 민감정보 화이트리스트 필터링
  - 저장 경로: `logs/errors/YYYYMM/error_*.log`
  - 상태: 완료 (83ebb87)

- **P1-506**: daily_report.sh 개선 - 크론/수동 모드 분리
  - 기본 실행: 콘솔 출력만 (옵션 안내 포함)
  - `--save-only`: 저장만 (크론용)
  - `--save`: 저장 + 콘솔 출력
  - 저장 경로: `logs/reports/daily/YYYYMM/`
  - 상태: 완료 (30d6f8f)

- **P1-504**: 운영 안정성 및 관측성 강화 묶음
  - `scripts/` 디렉토리 생성 및 스크립트 이동
  - `whyhold.sh` 파일 저장 옵션 추가
  - `daily_report.sh` 24시간 요약 리포트
  - `migrate_ohlcv_pk.py` DB 스키마 마이그레이션
  - `rebuild.sh` Docker 재빌드 스크립트
  - HOLD BudgetContext 로그 강화 (min_order, can_buy, INSUFFICIENT_KRW)
  - 상태: 완료 (d2856d8)

- **P1-503**: LIVE 운용 관측 가시성 강화
  - DecisionContext 로그 추가 (mode, trend, ma_alignment, rsi)
  - BudgetContext 로그 추가 (total_krw, max_buy_ratio, limit_applied)
  - BUY_PREVIEW / HOLD_SUMMARY 로그 추가
  - 상태: 완료 (d4dcaf1)

### 2026-01-12
- **P1-402**: DB empty fallback 시 OHLCV 영속 저장 (구 P1-502)
  - `market_analyzer.py` 수정: DB 비어있을 때 수집 데이터 저장
  - 상태: 완료 (64af96e)

- **P1-101**: LIVE_CONFIRM 환경변수 비대화형 승인 지원 (구 P1-501)
  - Docker detached 모드 지원
  - EOFError 안전 처리
  - 상태: 완료 (b2ae2bc)

- Dockerfile merge conflict 해결
- docker 명령어 오류로 생성된 쓰레기 파일 삭제

### 2026-01-10
- P0 패치 완료 및 P1-107 live test 설정
- Dockerfile 주기 실행 추가 (10분 간격)

### 2026-01-09
- **P1-107**: 소액 실전 운용 플랜 설정 (운영 체크리스트/중단 기준)
  - config.py: LIVE_TEST_PARAMS 추가 (max_buy_krw=20,000원, min_order_krw=5,000원)
  - main.py: 매수 금액 클램프 로직 추가
  - 실행 명령어: `python3 main.py --live --loop --interval 30`
  - 상태: 완료

- **P0-306 (구 P0-106)**: AI 분석 실패 시 HOLD 폴백 및 안전한 사이클 지속 처리
  - validate_decision(): confidence 클램프(0~1), amount 검증
  - create_fallback_decision(): HOLD 생성 + 민감 정보 마스킹
  - main.py: AI 예외 시 return 제거, HOLD로 처리하고 사이클 계속
  - 상태: 완료

- **P0-305 (구 P0-105)**: 지표 계산 NaN/inf 방어 및 신호 생성 안전화
  - calculate_indicators(): RSI loss=0 클램프, volume_ma=0 클램프, inf→유한값 치환
  - _validate_indicators(): 핵심 지표 NaN/inf 검증 헬퍼 함수 추가
  - check_signal(): 무효 지표 시 HOLD 반환 + reason/invalid 플래그
  - 상태: 완료

- **P0-204 (구 P0-104)**: 트레일링 스탑 설정 충돌 제거 및 SSOT 정립
  - config.py: `trailing_start_pct` → `trailing_activation_pct` 명칭 통일
  - position_manager.py: config.RISK_PARAMS에서 직접 참조
  - 최종 설정: 트레일링 활성화 +2%, 고점 대비 -2% 청산
  - 상태: 완료

- **P0-203 (구 P0-103)**: 중복 매수 방지: 포지션 가드 + 동일 4시간봉 재진입 차단
  - can_enter_trade(): 진입 가드 함수 (포지션 + 동일봉 체크)
  - record_entry_attempt(): 진입 시도 기록 (영구 저장)
  - data/entry_state.json: 진입 상태 영구 저장 파일
  - 상태: 완료

- **P0-202 (구 P0-102)**: 포지션/잔고 정합성 동기화 구현 및 테스트
  - check_position_sync() 함수 추가
  - 매 사이클 시작 시 내부 포지션 vs 거래소 잔고 비교
  - 불일치 감지 시 거래 중지 + 텔레그램 알림
  - 상태: 완료

- **P0-201 (구 P0-101)**: 체결가/체결수량 기반 포지션 기록 구현
  - `_fetch_fill_info()` 함수로 UUID 기반 체결 정보 폴링
  - Live 테스트: 매수/매도 2회 정상 동작
  - 상태: 완료

- **로직 검증 및 P0 이슈 도출**
  - P0 (치명적) 6개, P1 (중요) 4개, P2 (개선) 3개 확인
  - 문서: `docs/LOGIC_REVIEW_PROMPT.md`
  - 상태: 완료

### 2025-12-30
- 드라이런 통합 테스트 (BTC/ETH 매수, 익절/손절 확인)
- BudgetManager 방화벽 구현 (숏 트랙 40% 제한)
- 포트폴리오 4:3:3 구조 확정 (숏 40% + 롱 30% + 예비금 30%)
- 다양한 상황 백테스트 (BTC/ETH 양호, SOL 제외 결정)
- RSI 진입 조건 강화 (40 → 35)
- 슬리피지 최적화 (0.2% → 0.1%)

### 2025-12-29
- 첫 커밋: 로컬 환경 설정

---

## 참고 정보

### 백테스트 최종 결과

| 코인 | 수익률 | 승률 | MDD | 거래 |
|------|--------|------|-----|------|
| BTC | +13.28% | 56.2% | 6.36% | 16회 |
| ETH | +21.32% | 52.2% | 7.7% | 23회 |

### 핵심 설정값

```python
# 전략
RSI_BUY_THRESHOLD = 35
RSI_SELL_THRESHOLD = 70
STOP_LOSS = 2%
TAKE_PROFIT = 5%
TRAILING_START = 2%
TRAILING_STOP = 2%

# 비용
FEE_RATE = 0.05%
SLIPPAGE = 0.1%

# 배분
SHORT_TRACK = 40%  # BTC 60% + ETH 40%
LONG_TRACK = 30%   # 추후
RESERVE = 30%      # 현금
```

### 메모
- SIGNAL 청산 분석 결과: 10봉 홀딩 시 +0.44%p 개선 가능 → LLM 필터로 선별
- SOL은 변동성 너무 높아서 손절 과다 (17회) → 제외 결정
- 예비금 30%는 당분간 현금 보유, 급락 시에만 투입

---

## 완료된 작업 이력

*(최근 처리 내역이 위로)*

| 날짜 | 작업번호 | 제목 | 커밋 |
|------|----------|------|------|
| 2026-01-30 | P1-621 | LONG reconcile 심볼 불일치 버그 수정 | 4c63148 |
| 2026-01-30 | - | 매수 내역 거래 히스토리 기록 | 39dbe9d |
| 2026-01-30 | - | ops_console 보유현황/모드 표시 개선 | a957918, 58a494a |
| 2026-01-30 | P1-620 | LONG 심볼 독립 체크 | 1de194f |
| 2026-01-29 | P1-610-Phase5 | 지정가/조건부 주문 인프라 | db68a5e |
| 2026-01-29 | P1-608 | 포지션 상태 라이프사이클 (OPEN→CLOSING→CLOSED) | a1f9ff1 |
| 2026-01-29 | P1-607 | LONG/SHORT 동일 심볼 충돌 방지 | 12f3573 |
| 2026-01-24 | P1-584 | SHORT 포지션 SSOT 정리 및 충돌 방지 | 1bc92ae |
| 2026-01-24 | P1-583 | 일일 운영 리포트 생성 | e43eb41 |
| 2026-01-21 | P1-546 | SHORT_SCAN/CYCLE source 라벨 정합성 | 8dd35f8 |
| 2026-01-21 | P1-545 | SHORT 심볼 Stickiness (회전 억제) | ec81dda |
| 2026-01-21 | P1-544 | SHORT 스캐너 안전 필터 | 56018de |
| 2026-01-21 | P1-543 | SHORT 스캐너 topK 로그 안정화 | bc2b8fa |
| 2026-01-21 | P1-542 | SHORT 멀티심볼 사이클 단위 운영 | bc2b8fa |
| 2026-01-21 | P1-541-R01 | scan_with_meta() 로그 누락 회귀 수정 | 8f21bff |
| 2026-01-21 | P1-541 | SHORT 스캐너 로그 표준화 | - |
| 2026-01-21 | P1-540-R01 | 스캐너 결과 실 적용 | - |
| 2026-01-21 | P1-540 | SHORT 멀티심볼 스캐너 | - |
| 2026-01-21 | P1-539 | LIVE_TEST_PARAMS deprecated | - |
| 2026-01-21 | P1-538 | 최소주문금액 환경변수화 | d030c8e |
| 2026-01-20 | P1-537 | 샌드박스 테스트 러너 | 7b95dfd |
| 2026-01-20 | P1-536 | Balance Sandbox Hook | 7b95dfd |
| 2026-01-20 | P1-535-R01 | LONG 익절 스코프 잠금 | 19d4570 |
| 2026-01-20 | P1-535 | LONG Take Profit MVP | 19d4570 |
| 2026-01-20 | P1-534 | LONG 전략 설정 요약 출력 | 669af84 |
| 2026-01-20 | P1-533-R01 | LONG LIVE guard (명령 레벨) | 669af84 |
| 2026-01-20 | P1-532 | DRY_RUN 중복 제거 | 7e82926 |
| 2026-01-20 | P1-531 | Telegram HTML 파싱 오류 제거 | 7e82926 |
| 2026-01-20 | P1-529 | LONG 실매수 체결 시 포지션 등록 | e86f3f6 |
| 2026-01-20 | P1-528-R01 | SYNC 안정성 강화 (LONG 상태 인식) | d0877f4 |
| 2026-01-20 | P1-522~525 | LONG_TRACK MVP 코어 | - |
| 2026-01-20 | - | 디렉토리 구조 정리 (coinet/ 중첩 제거) | 760affe |
| 2026-01-19 | P1-520-R01-04 | Last 24h 뉴스 차단 정확 계산 | 4d7a92c |
| 2026-01-19 | P1-520-R01-03 | umask 022 권한 보장 | 9888433 |
| 2026-01-18 | P1-520-R01-02 | 스냅샷 grep 버그 + chmod 644 수정 | 6c657ea |
| 2026-01-18 | P1-520 | P1-519 관측 자동화 (크론 4시간마다) | 87531db |
| 2026-01-18 | P1-519 | BUY 부재 원인 1차 관측 분석 | - |
| 2026-01-18 | P1-518 | 런타임 권한 Self-heal 강화 + 검증 완료 | 9219aff |
| 2026-01-16 | P1-512 | database.py ORDER BY 버그 수정 | 0d49b99 |
| 2026-01-16 | P1-510 | 뉴스 필터 데이터 축적 단계 고정 | 0d49b99 |
| 2026-01-16 | P1-509 | 뉴스 필터 차단 계측 강화 | 0d49b99 |
| 2026-01-16 | - | 워크오더 카테고리 재배정 | 0d49b99 |
| 2026-01-14 | P1-308 | LLM Provider 확장 대비 구조 정비 (구 P1-508) | 0d49b99 |
| 2026-01-13 | P1-507 | 에러 발생 즉시 Error Report 저장 | 83ebb87 |
| 2026-01-13 | P1-506 | daily_report.sh 크론/수동 모드 분리 | 30d6f8f |
| 2026-01-13 | P1-504 | 운영 안정성 및 관측성 강화 묶음 | d2856d8 |
| 2026-01-13 | P1-503 | LIVE 운용 관측 가시성 강화 | d4dcaf1 |
| 2026-01-12 | P1-402 | DB empty fallback OHLCV 저장 (구 P1-502) | 64af96e |
| 2026-01-12 | P1-101 | LIVE_CONFIRM 환경변수 지원 (구 P1-501) | b2ae2bc |
| 2026-01-09 | P1-107 | 소액 실전 운용 플랜 설정 | - |
| 2026-01-09 | P0-306 | AI 분석 실패 시 HOLD 폴백 (구 P0-106) | - |
| 2026-01-09 | P0-305 | 지표 NaN/inf 방어 (구 P0-105) | - |
| 2026-01-09 | P0-204 | 트레일링 스탑 SSOT 정립 (구 P0-104) | - |
| 2026-01-09 | P0-203 | 중복 매수 방지 구현 (구 P0-103) | - |
| 2026-01-09 | P0-202 | 포지션/잔고 동기화 (구 P0-102) | - |
| 2026-01-09 | P0-201 | 체결가 기반 포지션 기록 (구 P0-101) | - |
| 2025-12-30 | - | 드라이런 통합 테스트 완료 | - |
| 2025-12-30 | - | BudgetManager 방화벽 구현 | - |
| 2025-12-30 | - | 포트폴리오 4:3:3 구조 확정 | - |
| 2025-12-30 | - | 백테스트 완료 | - |
| 2025-12-29 | - | 첫 커밋 | - |
