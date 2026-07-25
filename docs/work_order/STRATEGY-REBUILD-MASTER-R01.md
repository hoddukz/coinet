<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/STRATEGY-REBUILD-MASTER-R01.md -->

# STRATEGY-REBUILD-MASTER-R01: SHORT 전략 구조 재건 마스터 플랜

**작성일:** 2026-07-04
**목표:** "이기는 장에서 벌고, 지는 장에서 안 하는" 전천후 구조 구축
**전제:** 모든 장에서 수익 내는 전략은 없다. 현금 보유도 포지션이다.

---

## 0. 이 문서의 사용법 (다른 모델/새 세션 대비)

이 문서는 **이 문서만 읽고도 가이드라인을 벗어나지 않고 작업할 수 있도록** 작성됨.

**세션 시작 시 반드시:**
1. `docs/SCHEDULE.md` 읽기
2. `docs/WORKLOG.md` + `git log --oneline -10`으로 실제 완료 내용 파악
3. 이 문서의 §8 진행 체크리스트와 비교 → **완료 기준(날짜 기준 아님)**으로 다음 항목 결정
4. 다음 할 일을 사용자에게 보고 후 시작

**작업 방식 (절대 규칙):**
- **한 번에 한 항목만.** 항목 완료 → 문서에 기록 → 다음 항목.
- 코드 수정 전 **사전 보고** (수정 예상 내용) → 사용자 승인 → 수정 → **사후 비교 보고**
- 조사/리뷰 단계에서는 **수정 금지, 리스트업만** → 사용자 확정 후 반영
- 명세에 없는 파일 수정 금지. 작업 중 다른 버그 발견 시 **고치지 말고 §8 하단 "발견 사항"에 기록**만.

---

## 1. 배경 및 진단 (2026-07-04, 5/27 이후 실거래 107건 데이터 기준)

### 1.1 성적표

| 청산 사유 | 건수 | 합계 | 평균 |
|---|---|---|---|
| stop_loss | 48건 (44%) | -48,085원 | -1.79% |
| timeout | 29건 (27%) | -6,251원 | -0.35% |
| trailing_stop | 28건 (26%) | +9,631원 | +0.66% |
| take_profit | 2건 (2%) | +2,755원 | +2.84% |
| breakeven | 1건 | +122원 | +0.17% |
| **합계** | ~108건 | **약 -42,000원** | **EV -0.7%/거래** |

- 평균 승 +0.66% vs 평균 패 -1.79% → **손익분기 승률 73% 필요, 실제 29%**
- 진입 RSI 15~35 집중 = 하락 중인 코인의 과매도 물타기 (칼날 잡기)
- SL 48건 중 ~10건은 MFE(최고 도달 수익) +0.5% 이상 찍고 풀 SL 맞음

### 1.2 발견된 구조적 버그 (파라미터 문제가 아님)

**버그 1 — T2 Break-even 방향 반전** `src/strategies/short_track.py:1049`
```python
pnl_pct = (pos.entry_price - current_price) / pos.entry_price  # ← 공매도식 (틀림)
```
- 이 봇의 SHORT은 공매도가 아니라 **매수→매도 단타**. 수익 = 가격 상승.
- 현재 동작: **-0.5% 손실 시** 발동 → BE SL(진입가+0.1%) 설정 → 반등하면 `check_exit:855`의 `current_price >= sl_price` 조건으로 **+0.1%에서 강제 청산**
- 결과: 이길 거래를 +0.1%로 깎고, 정작 보호해야 할 상황(+0.5% 후 하락)은 방치
- `check_exit` 855행의 부등호(`>=`)와 `price_watcher.py:77`의 로그용 pnl 계산도 같이 반전되어 있음

**버그 2 — 가드레일이 실제 손익을 못 봄** (안전장치 무력화)
- `short_guardrail_state.json`의 `daily_pnl`이 매일 거래 2~5건인데 **전부 0원**
- 원인: `short_track.py:1041` → `clear_position(reason=f"closed_{reason.value}")` 호출 시 **exit_price 미전달** → `short_position_state.close_position()`에서 pnl=0 계산 → `record_trade_result(pnl=0)` 호출
- 결과: 연속 손절 쿨다운(`consecutive_sl`), 일일 손실 한도가 **한 번도 작동한 적 없음**

**버그 3 — position_history 이중 기록** (버그 2와 같은 뿌리)
- 거래 1건당 레코드 2개 생성:
  - `closed_stop_loss` 등 (pnl=0, MFE/RSI 있음) ← `short_position_state.close_position()` (exit_price=0 경로)
  - `stop_loss` 등 (실제 pnl, allocation_pct 있음) ← `multi_positions.close_position()` (order_executor 경유)
- 결과: 거래 수 2배 부풀림, 승률/통계 왜곡 (pnl=0 유령 레코드가 trading_stats에서 "승"으로 집계)

### 1.3 설계 문제 — 추세 필터 무용지물

`src/filters/trend_filter.py:236-242` + 호출부 `short_track.py:594`
- SHORT 필터가 **BTC 1시간봉만** 봄 → WLD/XLM이 폭락해도 모름
- 임계값 0.90 = BTC 1H MA20이 MA60보다 **10% 아래**여야 차단 → 사실상 대폭락 전용
- 증거: `trend_filter_short_1h.json` → `confirm_count: 2770, state: "allow"` (한 번도 차단 안 함)

---

## 2. 절대 가드레일 (모든 Phase 공통)

### 2.1 작업 규칙
- 파일 생성 시 맨 위 태그 주석 필수 (`# Tag: core|config|testfile|debug|docs|util|temp` + `# Path:`)
- 전략 로직은 거래소 종류를 몰라야 함. 거래소 API 호출은 `src/adapters/`에만 (신규 작업부터)
- `select_trading_symbol()` 반환값 3-tuple `(symbol, source, count)` **변경 금지**
- `_last_scan_top_candidates` 모듈 변수 전달 방식 **변경 금지**
- 코드 수정 후 `python -m py_compile <수정파일들>` 문법 체크 필수

### 2.2 환경변수 규칙
- 로컬 마스터: `coinet.env.master` / NAS 실제: `/volume2/data1/my_project/coinet/.env` — **양쪽 모두 수정**
- `SHORT_SCAN_MIN_VOLUME_KRW`는 **억 단위** 입력 (코드가 `* 1e8` 곱함. `100` = 100억)

### 2.3 NAS 배포 규칙
- SSH: `ssh vpn_hodduk` (직접 IP 접속 금지), Docker는 full path `/usr/local/bin/docker`
- **`docker restart`로는 .env 반영 안 됨** → `docker rm -f coinet-phase3` 후 `docker run` 재생성
- 빌드/실행 모두 `--network host` 필수 (bridge DNS 문제)
- 재생성 명령 (검증된 형태):
```bash
ssh vpn_hodduk "cd /volume2/data1/my_project/coinet && git pull origin main && /usr/local/bin/docker build --network host -t coinet-phase3 . && /usr/local/bin/docker rm -f coinet-phase3 && /usr/local/bin/docker run -d --name coinet-phase3 --network host --env-file /volume2/data1/my_project/coinet/.env -v /volume2/data1/my_project/coinet-phase3/archive:/app/archive coinet-phase3 bash -lc 'while true; do cd /app && python main.py --loop --symbol KRW-BTC; echo 재시작 대기 5초; sleep 5; done'"
```
- 상태 파일: `/volume2/data1/my_project/coinet-phase3/archive/` (db/position_history.json, state/*.json)

### 2.4 Git 규칙
- 커밋 메시지에 co-author / generated-by **금지**
- Phase별 브랜치 (§7), 기능 정상 확인 후 푸시 권유
- main 직접 커밋 금지 — 반드시 브랜치 → DRY_RUN 검증 → merge

### 2.5 판단 기준
- DRY_RUN 관찰로 "정상"을 판정하는 기준: **코드 에러 0건** + **해당 기능의 로그 패턴 확인** (막연히 "잘 도는 것 같음" 금지)
- 네트워크성 Traceback (`urllib3`, `Temporary failure in name resolution`)은 NAS DNS 이슈로 **코드 에러로 치지 않음**

---

## 3. Phase A: 계기판·안전장치 수리 (최우선, 튜닝 전 필수)

> 이유: 통계가 왜곡되고 안전장치가 죽은 상태에서의 파라미터 튜닝은 무의미.

### A1. T2 Break-even 방향 수정

**수정 파일/위치:**
| 파일 | 위치 | 현재 | 수정 |
|---|---|---|---|
| `src/strategies/short_track.py` | 1049행 | `(entry - current) / entry` | `(current - entry) / entry` |
| `src/strategies/short_track.py` | 855행 | `current_price >= sl_price` | `current_price <= sl_price` |
| `src/price_watcher.py` | 77행 | `(entry - current) / entry * 100` | `(current - entry) / entry * 100` |

**수정 후 의미:** +0.5% 도달 시 BE SL(진입가+0.1%) 활성화 → 가격이 진입가+0.1%로 **되돌아오면** 청산 (본래 T2 의도)

**주의:** 기존 Phase 1.2 `breakeven_guard`(+1.5% 터치 → 0% 이하 청산)와 기능이 겹침. **이번 작업에서는 방향만 고치고 통합하지 않는다** (통합은 Phase C에서 데이터 보고 결정).

**검증:**
- 단위: 진입가 100, 현재가 100.5 → activated=True, sl=100.1 / 현재가 99.5 → False (수정 전과 반대)
- DRY_RUN: `[PriceWatcher] BREAKEVEN` 로그가 **수익 중 포지션**에서만 발생하는지, `t2_breakeven_sl triggered` 청산이 +0.1% 근처 pnl로 기록되는지

### A2 + A3. 가드레일 pnl 전달 + 히스토리 단일 기록 (한 작업으로 처리 — 같은 뿌리)

**사전조사 (수정 전 반드시 확인 후 사용자에게 보고):**
1. `short_track.py` `close_position()` (1027행 부근)의 시그니처와 모든 호출부 (`order_executor.py:448` 등)
2. `order_executor.py` SELL 경로에서 `multi_positions.close_position()` 호출 지점 (532행 부근)
3. LONG 트랙도 같은 구조인지 (`long_position_state` + `multi_positions` 이중 기록 여부)

**수정 방향 (원칙: 거래 1건 = position_history 레코드 1개 = "단일 기록자"):**
1. `order_executor` SELL 경로에서 `short_engine.close_position()`에 **`exit_price=result.price` 전달** → `short_track.py:1041`의 `clear_position()`에 exit_price 연결
2. 이로써 `short_position_state.close_position()`이 실제 pnl 계산 → **가드레일이 실제 pnl 수신** (버그 2 해결)
3. 이중 기록 제거: MFE/RSI가 있는 `short_position_state` 레코드를 **정본**으로 유지하고, `multi_positions.close_position()`의 history append를 SHORT 경로에서 중단 (또는 flag 파라미터). **어느 쪽을 정본으로 할지는 사전조사 결과 보고 후 사용자 확정을 받고 진행**
4. 히스토리 reason에서 `closed_` 접두사 제거 (정본 단일화 후 원래 reason 사용)

**검증:**
- DRY_RUN 거래 1건 발생 시 position_history에 레코드 **1개만** 추가되는지
- 그 레코드에 실제 pnl + MFE + entry_rsi 모두 포함되는지
- `short_guardrail_state.json`의 `daily_pnl`에 **0이 아닌 실제 값** 누적되는지
- 손절 발생 시 `consecutive_sl` 증가하는지

**주의:** 기존 히스토리 파일(오염된 323건)은 **삭제/수정하지 않는다.** 수정 배포 시점 이후 데이터만 신뢰 대상으로 삼고, 분석 시 `exit_time >= 배포일` 필터 사용.

### Phase A 완료 조건
- [ ] A1, A2+A3 코드 수정 + 문법 체크 통과
- [ ] NAS 배포 후 3일 DRY_RUN: 코드 에러 0건
- [ ] BREAKEVEN 로그 방향 정상 + 히스토리 단일 기록 + 가드레일 pnl 누적 확인
- [ ] main merge + WORKLOG/SCHEDULE 반영

---

## 4. Phase B: 레짐 필터 실효화 ("안 잃는 구조")

> 목표: 하락 추세 심볼은 RSI 과매도여도 진입하지 않는다. SL 48건의 상당수가 여기서 제거될 것으로 추정.

### B1. SHORT 추세 필터를 거래 심볼 기준으로 전환

**현재:** `short_track.py:594` → `trend_filter_4h.evaluate()` (기본값 KRW-BTC만 평가, 임계값 0.90)

**수정 방향:**
1. 호출부에서 **진입 후보 심볼 전달**: `trend_filter_4h.evaluate(symbol=진입심볼)`
2. 임계값 상향: `TREND_FILTER_RATIO_THRESHOLD_SHORT=0.99` (env, 양쪽 파일)
   - 의미: 1H MA20이 MA60의 99% 미만(뚜렷한 하락)이면 진입 차단
3. **히스테리시스 상태 공유 문제 처리 필수**: 현재 `confirm_count`가 상태 파일 하나에 저장되어 심볼이 바뀌면 다른 심볼의 확인 횟수를 이어받음 → 심볼별 in-memory dict로 분리하거나 confirm_n 로직을 심볼 키 기반으로 수정 (설계안 사전보고 후 진행)

**검증:**
- DRY_RUN에서 `[TREND_FILTER] SHORT_1H` 로그에 실제 진입 후보 심볼의 MA가 찍히는지
- 하락 추세 심볼에서 `state=block` 발생 + 진입 차단되는지
- 차단이 과도해 후보가 전멸하지 않는지 (`candidates > 0` 관찰, 필요 시 임계값 0.985~0.995 조정)

### B2. 가드레일 한도 동작 확인 (코드 수정 아님, 검증 작업)

Phase A2에서 실제 pnl이 흐르기 시작한 후:
- `.env`의 일일 손실 한도 / 연속 SL 쿨다운 설정값 확인 및 보고
- DRY_RUN에서 연속 손절 시 쿨다운 발동 로그 확인
- 미설정/미작동이면 별도 명세로 리스트업 (임의 수정 금지)

### Phase B 완료 조건
- [ ] B1 코드 수정 + 검증 3항목 확인 (3~5일 DRY_RUN)
- [ ] B2 가드레일 동작 보고
- [ ] main merge + 문서 반영

---

## 5. Phase C: 손익비 재설계 (측정 후 결정 — 지금 파라미터 확정 금지)

> **선행조건: Phase A+B 배포 후 최소 7일 또는 30거래 누적.** 그 전에 파라미터를 건드리지 않는다.

**측정 지표 (깨끗한 데이터 기준):**
- 평균 승 / 평균 패 / 승률 / EV per trade / 청산 사유 분포 / MFE 분포
- 목표: **EV > +0.15%/거래** (수수료 0.1% 왕복 감안)

**현재 파라미터 현황 (코드 기본값, NAS .env가 우선하므로 작업 시 실제값 확인):**
| 파라미터 | env | 코드 기본값 |
|---|---|---|
| 손절 | SHORT_SL_PCT | 0.020 (NAS 실측 -1.5% → env 0.015 추정) |
| 익절 | SHORT_TP_PCT | 0.050 |
| 트레일 활성화 | SHORT_TRAIL_ON_PCT | 0.020 (5/4 수정 후 0.012) |
| 트레일 콜백 | SHORT_TRAIL_OFF_PCT | 0.010 (5/4 수정 후 0.008) |
| 조기 트레일 | SHORT_TRAIL_EARLY_PCT | 0.010 |
| 본절 가드 | SHORT_BREAKEVEN_GUARD_PCT | 0.015 |
| T2 BE 트리거 | SHORT_BREAKEVEN_TRIGGER_PCT | 0 (NAS: 0.005) |
| 최대 보유 | SHORT_MAX_HOLD_MINUTES | 240 |

**검토 후보 (측정 결과에 따라 택1~2, 동시 변경 금지):**
- breakeven_guard(1.5%)와 T2 BE(0.5%)의 통합/역할 정리
- 트레일 콜백 확대(승리 거래 평균 키우기) vs 조기 트레일 하향(승률 키우기) — 상충하므로 데이터로 결정
- timeout 240분 적정성 (timeout 청산 29건 평균 -0.35%의 개선 여지)

**2026-07-12 추가 후보 (7/4~12 데이터 근거, 우선 검증 대상 ①②):**
- ① **조기 포기 규칙 (dead trade cut)** — **2026-07-17 사전 분석 완료** (`scripts/analyze_timeout_curve.py`, 51일/125세션):
  - 순효과 매트릭스: 30분 컷 전 구간 양수 (+5.4~+8.9%p), 90분+ 컷 전 구간 음수 — "빨리 판정할수록 유리"
  - **후보 1순위: N=30분/MFE<0.3% (+6.8%p, 컷 60/125건)** / 2순위: 30분/0.5% (+8.9%p, 컷 73건 — 공격적)
  - 주의: T2 고장 시절 데이터 포함, 수수료 전 기준 — Phase C 깨끗한 데이터로 재검증 후 채택
- ② **부분 익절 (scale-out)**: +1%에서 절반 익절 + 잔여 트레일 — 근거: MFE +1.0~2.3% 도달 거래들이 +0.06~1.13%로 마감 (고점 반납)
- 콜백 축소 0.8→0.5% (big winner 차단 리스크 — 백테스트 필수) / TP 5%→2.5~3% 현실화 (108건 중 2회 발동) — ①② 대비 근거 약함
- WebSocket 전환(LIVE-6)은 전략 아닌 인프라 — 10초 폴링 반납 갭 축소, 상충 없음
- 섀도 채점 결과 GPT 유의미 우위 시 "모델 교체" 자체가 EV 후보
- ③ **무장 대기 진입 (armed entry, 2026-07-17 추가)**: 30분 사이클은 후보 선정·필터 심사만, 통과 심볼은 10초~1분 정밀 감시로 눌림 순간 진입
  - **측정 완료 (2026-07-17, 130거래)**: 신선도 세금 중앙값 **+0.77%/거래** (평균 승리 +0.66%보다 큼, 절반 회수만으로 EV 반전 크기) / 눌림은 진입 중앙값 24분 전 발생 / 3분위 단조: 신선 T1 승률 43.2%·pnl -0.33% vs 식음 T3 34.9%·-0.69%
  - **채택 조건: SHORT 생존 판정 통과 시 LIVE-6(WebSocket)와 묶어 구현** (측정 근거 확보됨)

### AI 모델 섀도 비교 (2026-07-04 결정, 병렬 진행 — 기간 추가 없음)
- 배경: "GPT 수익률이 낫다"는 외부 실험은 근거 불충분 → 우리 전략·프롬프트·시장에서 직접 채점 후 교체 결정
- 방식: 실매매 판단은 Groq 유지. 같은 시점·같은 MarketContext를 후보 모델(GPT 등)에도 질의하고 **판단만 로그 저장** (실행 없음, 전체 try/except 격리 — 섀도 실패가 본 매매에 영향 0)
- 배포: **Phase B 배포에 포함** (추가 배포 없음), Phase B~C 기간 동안 기록
- 채점: 체결 거래가 아닌 **판단 단위** — "BUY/SELL/HOLD 판단 후 N시간 뒤 실제 가격 방향" (시간당 배치 ×5심볼 = 일 ~120판단, 2주 ~1,500샘플)
- 판정: Phase C 측정 종료 시점에 모델별 적중률 비교 → 교체 여부 결정

---

## 6. Phase D: 검증 방법론 교체

**문제:** 3~5일 DRY_RUN은 한 가지 장세만 경험 → "그 장에서만 통하는 튜닝"을 반복하게 됨.

**개선:**
1. 파라미터 변경 전 `scripts/backtest/`의 기존 스크립트로 **상승/하락/횡보 3개 구간** 각각 백테스트 (구간은 BTC 기준으로 최근 데이터에서 선정)
2. position_history 누적 데이터(Phase A 배포 이후분)로 필터 아이디어 사전 검증 (예: "1H 하락추세 진입을 빼면 성적이 어떻게 변했나" 리플레이)
3. DRY_RUN은 최종 스모크 테스트로만 (에러 0건 + 로그 패턴 확인)

---

## 7. 브랜치/배포 전략

```
main ── fix/short-a-bugs (A1 → A2+A3 커밋 순차) ── DRY_RUN 3일 ── main merge
     └─ (A merge 후) tuning/short-b-regime (B1) ── DRY_RUN 3~5일 ── main merge
     └─ (측정 7일/30건 후) tuning/short-c-* ── 백테스트 + DRY_RUN ── main merge
```
- 각 merge 후 브랜치 삭제 (로컬+리모트)
- **Phase 간 순서 엄수: A → B → (측정) → C.** 건너뛰기 금지.

---

## 8. 진행 체크리스트 (완료 시 이 문서에 직접 체크 + 날짜 기입)

### Phase A
- [x] A1: T2 breakeven 방향 수정 (3개 위치) — 2026-07-04, Sonnet implementer 구현 + Fable 검증 (단위 3케이스 통과)
- [x] A2+A3 사전조사 보고 → 정본 기록자 확정 (short/long_position_state 정본) — 2026-07-04
- [x] A2+A3: exit_price 전달 + 단일 기록자 + 가드레일 실 pnl — 2026-07-04, Sonnet implementer 구현 + Fable 검증
- [x] NAS 배포 + 8일 관찰 — 신규 에러 0, 18거래=18레코드, 가드레일 실손익 누적 확인 — 2026-07-12 판정 통과
- [x] main merge (`18c235a`) + 브랜치 삭제 — 2026-07-12

### Phase B
- [x] B1 설계안 보고 (stateless 무상태 평가로 히스테리시스 오염 제거) — 2026-07-05 승인
- [x] B1: 심볼별 추세 필터 + 임계값 0.99 + AI 섀도 로깅 (`tuning/short-b-regime` `12c34f6`) — 2026-07-05
- [x] B2: 가드레일 한도 동작 검증 보고 — 2026-07-12. 자본 전달·한도 4종·연속SL 매칭 정상. 발견 2건 하단 기록
- [x] NAS 배포 (2026-07-12, T2 트리거 env 복구 포함) — 3~5일 관찰 중
- [ ] main merge + 문서 반영

### Phase C (선행조건: A+B 후 7일 or 30거래)
- [ ] 깨끗한 데이터로 손익비 재측정 보고
- [ ] 변경안 1~2개 확정 (사용자 승인)
- [ ] 백테스트(Phase D 방식) → DRY_RUN → merge

### 발견 사항 (작업 중 발견한 범위 외 문제 — 고치지 말고 여기 기록)
- `order_executor.py:483,498` — `mgr.close_position(id, "ai_sell", result.price)` 위치 인자 오매핑: `"ai_sell"`→exit_price, `result.price`→exit_quantity로 들어감 (시그니처는 `(position_id, exit_price, exit_quantity, reason)`). record_history=False 처리로 현재 실질 영향 없으나 인자 순서 자체는 기존 버그 — 2026-07-04 발견
- `_cleanup_general_sell`/`_cleanup_halt_sell`이 SHORT 청산 시 `short_position_state`를 직접 닫아 `short_engine`의 in-memory 포지션(`_position`)과 desync 가능성 — 2026-07-04 발견
- `short_track.py:634` — 가드레일 체크 예외 시 **fail-open**(진입 허용). 북극성 1순위(안 녹는다) 관점에서 fail-closed(차단)가 맞음 — 2026-07-12 발견 (B2 검증 중)
- `short_guardrail_state.py:29-31` — 한도값 하드코딩 (일 -1%/주 -3%/연속SL 2회), env 조정 불가. LIVE 전 env화 검토 (낮음) — 2026-07-12 발견
- NAS `.env`에서 `SHORT_BREAKEVEN_TRIGGER_PCT` 소실돼 있었음 (시점 불명) → 7/4~7/12 관찰 기간 T2 비활성 상태였음. 2026-07-12 복구 (`0.005`). 교훈: 배포 시 핵심 env를 `docker exec printenv`로 확인하는 절차 필요 — 2026-07-12 발견
- **`trading_stats.py` 가상장부 복원 누락 — 2026-07-17 수사 완료·수정 코드 완성**: 원인 = reconcile 경로(매도 없이 포지션 제거)가 record_buy 차감분을 미복원. 실측 4건 302,320원 (4/29 ETH 147K, 5/17-19 BTC/ETH 155K — 일별 드리프트와 수수료 단위까지 일치). LONG 쪽 2개 지점 동일 패턴 추가 발견. 수정: `fix/ledger-reconcile` 브랜치 (restore_open_cost + 4개 지점, 테스트 5개) — **배포는 Phase C 파라미터 배포에 동승**. (기존 기록) 4/19~7/12 장부 드리프트 **-223,393원** (실손익 -56,216원과 별개의 회계 증발). 5/23 수정 이후에도 지속 (6/27 -70K, 7/7 -62K — **거래 0건인 날 -62K 증발이 단서**, 자정 이월/reconcile 경로 의심). 검산: 500,000 -56,216 -223,393 = 220,392(장부 일치). LIVE에선 거래소가 잔고 진실이라 실금전 영향 없음 — 통계 오염 문제. 대시보드는 2026-07-12 자체 계산으로 전환해 회피 — 2026-07-12 발견

---

## 9. 완료 보고서 형식 (각 항목 완료 시)

1. **완료 항목**: 무엇을 수정했나 (파일:라인, 전/후)
2. **사전조사 결과**: 조사에서 확인된 사실
3. **검증 결과**: 명세의 검증 기준 각각에 대한 실제 확인 내용 (로그 원문 포함)
4. **범위 이탈 여부**: 명세 외 수정이 있었다면 명시 (없으면 "없음")
5. **WORKLOG 메모**: WORKLOG.md에 추가할 한 줄 요약
