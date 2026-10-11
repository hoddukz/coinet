<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/STATUS.md -->

# 상황판 (관제탑)

> **매 세션 시작 시 이 파일부터 읽는다. 매 세션 마감 시 갱신한다.**
> 세부 내용은 넣지 않는다 — 상태 한 줄 + 링크만. 1페이지 유지.
> 방향·판정 기준은 [NORTH_STAR.md](NORTH_STAR.md) (헌법, 이 문서보다 우선)

**최종 갱신:** 2026-10-11 (C5 재검증 — 10/5 결론 중 2건 정정)

## 갈래별 현재 위치 (상한 3개)

| 갈래 | 상태 | 상세 |
|---|---|---|
| ⓪ **CLEANUP-R02 시스템 재건** | **🔴 최우선 (9/12~)** — 장부 -196,941원 손상이 5개월간 주문 크기를 결정해온 것을 발견. LONG 포지션이 매일 reconcile로 지워져 **LONG 트랙이 거래를 못 하는 상태**. Phase 0(안전망) 진행 중 | [CLEANUP-R02-MASTER](work_order/CLEANUP-R02-MASTER.md) FROZEN, 브랜치 `refactor/cleanup-r02-phase0` |
| ① 전략 재건 | **SHORT 배제·관측모드 확정 (9/5)** — 4개월 153거래 EV 음수 지속, A/B 표본부족(4/6건)으로 우열 불가. 튜닝 금지, 정기점검 시 곁눈질만. 9/19 컨테이너 1개로 정리 | [NORTH_STAR §운영규칙4](NORTH_STAR.md) |
| ② KIS 주식 | **🛑 전략 연구 HOLD 확정 (9/6)** — 추세추종 엣지는 실재(동일노출 벤치마크 대비 +8.8~10.1%p)하나 **정수 주식 실행 불가**(목표 30종목 중 9~19종목만 체결, 1억원도 동일). MDD 12.5%→27~33%로 북극성 위반. 모의투자 컨테이너는 유지 | [LONG-STRATEGY-DECISION](work_order/LONG-STRATEGY-DECISION.md), [NORTH_STAR §Research Stop Rule](NORTH_STAR.md) |
| ③ 운영지원 (+파트 감사) | 대시보드 v1.2 (현금 자체계산 + 장부 드리프트 상시표시), 섀도 5일 누적(470레코드): **우세 소멸, 사실상 동률** (1h: Groq 46.5% vs GPT 46.9%) — 첫날 신호는 소표본 노이즈였음 | `scripts/score_shadow.py` |

## 예정된 판정·데드라인

| 날짜 | 이벤트 |
|---|---|
| ~~9/19~~ | ✅ **완료 (10/5)** — A 채택, B 삭제. 사전 규칙(EV 우위)은 **적용 불가**(신뢰구간 겹침, 우열 판정에 2.9년 필요) → 섀도 3,434건·변동성·의존성으로 판정 → [AB-TEST](work_order/AB-TEST-ENTRY-GATE.md) |
| 2027 상반기(예상) | SHORT 100거래 도달 시 자동 재판정 / EV +0.2%↑ 시 조기 복권 |
| ~7/27 전후 | KIS 모의투자 판정 → 소액 실전 전환 결정 (연휴로 장일 기준 계산) |

## 대기 중인 결정·백로그

- **파트별 감사 진행 중** (R02 선행, 읽기 전용): [4] 기록 ✅ `docs/audit/PART4-RECORD.md` / [3] 실행 ✅ `docs/audit/PART3-EXECUTION.md` / [1] 오케스트레이션 ✅ `docs/audit/PART1-ORCHESTRATION.md` / 남은 [5] 관측 / [2] 판단은 9/19 판정 후
- **LIVE 게이트 신규**: X-02 HALT 트랙이 DRY_RUN에서 도달 불가 — LIVE 전 별도 검증 필수
- ⚠️ **머지·배포 필요 (10/11)**: §7·§9 가드(출처 보고·테스트 격리)는 브랜치에만 있다.
  `main` 머지 + `deploy_nas.sh` 전까지 **NAS에는 적용되지 않는다**
- **KIS 실전 전환 전 필수 (10/11)**: `coinet-kis`가 암호화폐 장부를 공유한다
  (`position_history.json`에 `KIS_LONG`/`069500` 혼입). 설계 문서는 분리라고 적혀 있다 → 백로그 §9

- Phase C 검토 후보 (조기포기·부분익절 등) → [마스터플랜 §5](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- **trading_stats 장부 드리프트 -223K 원인 수사** (거래 0건 날 -62K 증발 단서) → B merge 시, [마스터플랜 §8](work_order/STRATEGY-REBUILD-MASTER-R01.md)
- 코드 부채 (포지션 3중 시스템 등) → SHORT 판정 후, [CLEANUP-R02-BACKLOG](work_order/CLEANUP-R02-BACKLOG.md)
- LONG 분할매수 설계 → Phase C 이후, [P3-LONG-DCA-TP](work_order/P3-LONG-DCA-TP.md)
- LIVE 체크리스트 (WAL/dedup/api-close/WebSocket) → [WORKLOG](WORKLOG.md) LIVE 섹션

## 2026-10-05 완료분 (CLEANUP-R02 Phase 2)

| 작업 | 커밋 | 검증 |
|---|---|---|
| A1 reconcile DRY_RUN 가드 | `88f96c3` | 운영 로그 `reason=dry_run` 확인 |
| A2 톰스톤 (이중복원 차단) | `0883ea4` | 골든마스터 -100,050원 → 0 |
| 장부 정정 +122,680원 | 스크립트 | 불변식 A 0.00원 통과 |
| 불변식 매 사이클 연결 | `980d634` 외 | 운영 로그 `[INVARIANT]` 출력 확인 |
| LONG 보호 공백 해소 (TP3 `tp_stage>=1`) | `980d634` | 운영에서 `TP3 ARMED` 1회 발동 |
| MaxHold 60일 활성화 | `.env` | `MaxHold=86400m` 반영 |
| A/B 실험 종료 (A 채택, B 삭제) | `caf6fbc` | 컨테이너 3개로 축소 |
| X-08 pnl 단일화 (6종→1종) | `6f982f7` | 현금흐름 검산 + 실측 일치 |
| 매수 기록 보장 + 즉시 검증 | `6f982f7` | 테스트 5건 |
| 설정·코드 기계 대조 4종 | `b9b4953` | C1=21 C2=2 C3=0 C4=1 |

## 2026-10-11 완료분 (SHORT 정지 · 설정 재배치)

| 작업 | 결과 |
|---|---|
| **SHORT 엔진 OFF** | NAS `.env` `SHORT_ENGINE_ENABLED=false` → 재생성. 로그 `[SHORT_CONFIG] enabled=False` 확인. **코드·설정 삭제 없음** (백업 `.env.bak_20261011_shortoff`) |
| `.env` 재배치 (NAS·로컬) | 공통[1~6] / **LONG[7]** / **SHORT[8]** / 운영[9] / 미구현[10]. 트랙 스위치를 각 섹션 맨 위로. `키=값` md5 일치 검증 후 적용 — **값 무변경** |
| 미구현 키 10개 격리 | `LIMIT_ORDER_*`·`DCA_*`·`SHORT_AI_TP_*` — 코드·쉘 어디서도 참조 0회. §10 섹션으로만 이동 |
| MA 라벨 정정 | `"200MA"`→`f"MA{period}"`. 변수 `ma_200`→`ma_trend`, 지표가 `period`를 함께 반환. 테스트 4건으로 고정 |

**라벨 규칙 신설**: **숫자를 손으로 적지 않는다. 라벨은 값에서 만든다.**
이번에 같은 뿌리의 라벨 오류가 네 건 나왔다 — `"200MA"`(실제 50일),
`"SL 기본 15%"`(실제 5%), `"ARCHIVE_DIR 분리"`(실제 공유), `"A는 rule"`(리포 `.env`는 `ai`).
→ `tests/test_label_integrity.py`가 감시한다 (역검증 완료: 나쁜 라벨 넣으면 실패)

### ⚠️ 컨테이너 분리 — 미구현 (2026-10-11 확인)
`coinet-phase3`가 `main.py --loop` 한 프로세스로 LONG·SHORT를 같은 사이클에 돌린다.
`deploy_nas.sh` 타깃은 `a`(.env)/`b`(.env.b)뿐으로 트랙별 분리 타깃이 없다.
스위치(`LONG_TRACK_ENABLED`/`SHORT_ENGINE_ENABLED`)는 있으나 지금 나누면 깨진다:
- `ARCHIVE_DIR`가 NAS `.env`에 **없다** → 두 컨테이너가 같은 `archive/` 공유 → 장부·상태 충돌
  (이미 `coinet-kis`까지 3개가 한 디렉터리를 쓴다 — 백로그 §9)
- `total_krw`를 배치에서 1회 계산해 두 트랙이 공유
→ **분리는 `ARCHIVE_DIR` 분리 + 자금 배분 분리가 선행**돼야 한다

### 🔴 정정 — `SHORT_RULE_REQUIRE_DOWNTREND`는 이미 `false`였다
NAS `.env:345`에 명시돼 있다. *"추세필터(하락 차단) vs rule(하락 요구) 정면 충돌"*이라던
설명은 **틀렸다** — 코드 기본값(`true`)만 보고 말했다. 과거 `rule_entry` 55건
(04-19~05-27)은 `true`였던 시기의 기록이다.
여전히 유효한 것: `SHORT_TRAIL_ON_PCT=0.012`의 이익 상한(+0.4%), 스캐너(변동성 30% 가중)
vs 게이트(`vol≤6%`) 모순, `rsi_slope=None`, `SHORT_BLOCK_4H_RSI` 미설정.

## 🔵 LONG MA 기간 백테스트 (2026-10-11) — `MA50`을 쓸 근거가 없다

**질문**: `LONG_MA_PERIOD`를 50(현재)으로 둘까 200으로 바꿀까.
**방법**: 진입·청산 조건을 운영 설정 그대로 재현해 MA 기간만 바꿔 비교
(`scripts/backtest_long_ma_period.py`). LONG 진입은 `LONG_REQUIRE_AI_BUY=false`라
**완전 결정론적**이어서 과거 데이터로 100% 재현된다.

### BTC·ETH 일봉 (업비트 2017-09~2026-10, 각 3,300일)

| 구간 | MA50 진입당 | MA100 | MA200 |
|---|---|---|---|
| 9년 전체 | **−0.06%** (18건) | +2.40% (40건) | +0.73% (58건) |
| 2022~ | **−2.87%** (11건) | +0.75% (31건) | +0.06% (41건) |
| 2024~ | **−3.10%** (8건) | **−1.27%** (17건) | **+0.48%** (23건) |

- **MA50은 세 구간 모두 음수**이고 악화 추세다. 9년에 18건 = 월 0.17건
- 9년 전체로는 MA100이 최고였지만 **최근으로 올수록 음수로 전환**
  → 9년 결과의 MA100 우위는 2017~2021 상승장에 끌린 것
- **MA200만 세 구간 모두 양수.** 2024~ 구간에서 승률도 가장 높다(54.5%)

### 주식 89종목 12년 (2014-06~2026-10, 상폐 포함)

| MA | 진입 | 승률 | 손익비 | 진입당 |
|---|---|---|---|---|
| 50 | 366 | 59.7% | 2.46 | +1.48% |
| 100 | 768 | 58.3% | 2.31 | +0.98% |
| 200 | 909 | 58.5% | 2.43 | +1.22% |

### 🔴 기전 — 진입 조건끼리 모순이었다
진입은 **눌림목**(RSI≤45 + BB하단±2%)을 요구한다. 그런데 눌림목까지 빠지면
**빠른 MA는 쉽게 깨지고 느린 MA는 안 깨진다.** 주식 실측:
```
눌림목 23,852회 중  close > MA50  :   604회 ( 2.5%)
눌림목 22,034회 중  close > MA200 : 4,138회 (18.8%)   ← 7.5배
```
**`MA50 + 눌림목`은 2.5% 확률로만 성립하는 거의 모순된 조건이다.**
LONG이 5.7개월에 5건만 거래한 구조적 이유로 보인다.
→ MA가 길수록 진입이 **늘어난다** (주식 366→909, 코인 18→58). 직관과 반대다.

### 결론과 한계
**`LONG_MA_PERIOD=200` 권고.** 데이터(최근 구간 유일한 양수)와 원칙
(사용자 가설 *"꾸준히 우상향하는 것의 눌림목"* = 장기 추세)이 같은 답을 가리킨다.

⚠️ **다만 "MA200이 돈을 번다"가 아니다.** 정확히는 **"MA50은 확실히 아니고
MA200이 가장 덜 나쁘다"** 다. 2024~ 구간 +0.48%/진입 × 23건은 표본이 작고
절대 수익도 미미하다. **MA를 고쳐도 LONG은 여전히 느리다** (연 8건 수준).
- 종목별 독립 시뮬레이션 — 실제는 `LONG_MAX_POSITIONS=1`
- 수수료·슬리피지 미반영 / 체결가=당일 종가 / AI청산 제외
- 백테스트는 일봉 종가만 보므로 **실거래보다 보수적**이다 (실거래는 장중 판정)

## 계좌 (2026-10-11 실측, **DRY_RUN 모의**)

| | 금액 | 비고 |
|---|---|---|
| 현금 | 388,147원 | `daily_stats.ending_balance` |
| LONG KRW-BTC 평가액 | 53,077원 | qty 0.00046992 × 112,950,000 (10/09 진입, 원가 52,929 → **미실현 +148원**) |
| **총액** | **441,224원** | 원금 500,000 대비 **−11.76%** (약 5.7개월) |

**10/05 → 10/11 (6일): −5,690원 (−1.27%)**
10/05엔 열린 포지션이 0건이어서 당시 현금 446,915원이 곧 총액이었다 (그 숫자는 맞았다).
6일간 실현 내역은 2건뿐이다:
```
10/07 13:50  SHORT KRW-ONDO  early_abandon    -375원   (30분 보유)
10/08 06:16  LONG  KRW-ETH   ai_signal      -5,464원   (10/07 진입, 20시간)
```
→ 손실 전액이 **LONG ETH를 AI 신호로 하루 만에 끊은 것**에서 나왔다.

> 🔴 **함정 — `ending_balance`는 현금만이다. 총액이 아니다.**
> 10/09에 거래 0건·손익 0인데 −52,929원이 움직였다 (매수로 현금이 포지션으로 갔다).
> `open_buy_costs`와 정확히 일치한다. 포지션이 열린 날의 `ending_balance`를
> "계좌"로 읽으면 **보유분만큼 과소계상**한다.
> 같은 이유로 **`daily_stats`로 MDD를 계산하면 안 된다** — 에쿼티 커브가 아니다.
> 총액 = `ending_balance` + Σ(보유 수량 × 현재가).

## 🔴 C5 검사가 새로 찾은 것 (2026-10-05)

`scripts/audit_config_wiring.py` C5 — 정의된 청산 사유 **18종 중 8종이 실행 흔적 0건**
(최초 보고는 9종. `take_profit_2`는 집계 결함이었고 `b2f0e1f`에서 빠졌다)

> ✅ **재검증 완료 (2026-10-11).** 정본 데이터로 돌려 **0건 8종**을 재현했다
> (`take_profit_2` 제외 후 — 아래 표 참조). **단 경로를 틀리면 숫자가 바뀐다:**
>
> | 읽은 데이터 | 0건 | 기간 |
> |---|---|---|
> | ✅ `coinet-phase3/archive/db` (컨테이너 마운트 = **정본**) | **8종** | 04-19~10-03, 395건 |
> | ❌ NAS 리포 옆 `coinet/archive/db` (03-04에 멈춘 잔재) | 12종 | 01-30~03-04 |
> | ❌ 로컬 리포 `archive/db` (149건 중 148건 테스트 합성) | 18종 | 02-12 1건 |
> 
> 로컬 오염은 **정리 완료 (10/11, 백로그 §7)** — 149→1건. 재발은 `conftest.py`가
> 막고 `tests/test_archive_isolation.py`가 감시한다. **불변식 C도 MAJOR 🚨 → OK**
> 로 돌아왔다 (오염이 `BLOCKED_INVARIANT`로 신규 진입을 막고 있었다).
>
> 같은 도구·같은 코드인데 **데이터만 바뀌어 8/12/18로 갈렸다.** NAS에서 돌리면
> `ROOT`가 리포라서 **낡은 잔재**를 읽었다. → C5가 이제 출처·건수·기간·낡음을
> 항상 출력하고 정본 경로를 1순위로 본다 (`audit_config_wiring.py` 2차 수정).

| 사유 | 상태 |
|---|---|
| ⚪ **`take_profit_2`** | **정정됨 — 0건이 아니다.** 2026-08-20에 발동했다(`all_trades`, +1,113원). `position_history`에만 누락됐던 것 (부분익절 기록 누락 버그, 8/23 `a9eabba`에서 수정). C5의 집계 결함이었고 `b2f0e1f`에서 고쳤다 |
| ⚪ `breakeven_stop` | **조사 완료 — 수정 불필요.** TP3의 백업이었고 TP3 수정으로 역할이 소멸했다 (아래) |
| 🟡 `max_hold_timeout` | 오늘 활성화(이전 OFF) — 앞으로 발동 예상 |
| ⚪ `none` (SHORT) | **조사 완료.** 청산 사유가 아님 — `no_position`/`hold`를 뜻하는 값. 0건 정상 |
| ⚪ `signal` (SHORT) | **확인 완료 (운영 로그).** `coinet-phase3` 로그가 `entry_mode=rule` → `short_track:961`(`entry_mode=="ai"` 전용)에 도달 불가. **영구 0건 맞다.** ⚠️ 단 로컬 리포 `.env`는 `ai`로 낡았다 → 아래 §`signal` |
| 🟡 `symbol_switch` (SHORT) | **조사 완료 — 미구현 기능.** 아래 참조 |
| ⚪ `force_exit_test` / `test_force_exit` / `manual` | 테스트·수동용. 0건 정상 |

~~**LONG 보호의 절반이 "TP2 도달"을 전제하는데 TP2가 발동한 적이 없다.**~~

🔴 **취소 (2026-10-11).** TP2는 08-20에 발동했다. 이 문장은 C5가 `position_history`만
집계한 결함에서 나왔고, 같은 날 `b2f0e1f`가 그 결함을 고쳤다. 오늘 TP3는
`tp_stage>=1`로 완화했고 `breakeven_stop`은 그대로 두는 것이 맞다 (아래).

### `breakeven_stop` 조사 결과 (2026-10-05, 수정 불필요)

```python
if tp_stage >= 2 and not tp3_trailing_armed and profit_pct <= 0:
```
- **과거 0건 이유**: ~~TP2에 도달한 적이 없어 1번 조건 미충족~~ → 🔴 **틀렸다
  (2026-10-11 정정).** TP2는 08-20에 발동했으므로 `tp_stage >= 2`는 충족됐다.
  안 터진 진짜 이유는 **아직 모른다** — 08-22 TP3로 먼저 닫혔거나 `profit_pct <= 0`에
  도달하지 않았을 것이다 **(미검증)**. 결론에는 영향이 없다: 아래 "오늘 수정 후"가
  결론의 유일한 근거다
- **10/5 TP3 수정 후 (코드로 확인 2026-10-11)**: TP2는 `profit_pct >= 0.20`을 요구하고
  (`long_track:898`), `LONG_TP3_ARM_PCT=0.10`이라 `tp3_arm_pct > 0`이 성립하며
  (`long_track:969`), `highest_price`는 **단조 증가만** 하고 부분익절이 건드리지 않는다
  (`long_position_state:389-391`, `record_partial_tp`). → TP2 다음 사이클에
  `_peak_pct ≥ 20% ≥ 10%`로 **TP3가 반드시 활성화** → 2번 조건(`not armed`)이
  영구 False → **도달 불가**
- **그런데 문제가 아니다**: 이 규칙의 목적이 "TP3가 활성화되지 못했을 때의 안전망"
  (RSI가 70에 안 닿는 경우)이었고, TP3를 고점 기준으로 바꿔 그 공백이 사라졌다
- **보호 수준 비교**: `breakeven_stop` 0% 이하 청산 vs TP3 고점−5% 청산 → **TP3가 더 타이트**

⚠️ 혼동 주의: 이력의 `breakeven` 12건은 **SHORT 것**이다 (`short_track` BREAKEVEN="breakeven").
LONG은 `"breakeven_stop"` — 다른 값이다.

> **C5의 "0건"이 버그가 아닌 첫 사례.** 코드 주석에 적은 *"0건은 검증 안 됨이지
> 버그가 아니다"* 가 실제로 맞았다. 0건을 보고 바로 고치려 들면 안 된다.
>
> 🔴 **그런데 교훈이 반쪽이었다 (2026-10-11 추가).** 재검증에서 더 큰 것이 드러났다 —
> **"0건" 자체가 사실이 아닐 수 있다.** `take_profit_2`는 발동했는데 집계가 0건으로
> 봤다. 즉 0건을 만나면 *"버그인가?"* 보다 **"정말 0건인가?"** 를 먼저 물어야 한다.

### ✅ `signal` — 운영에서 확인 완료, 그러나 로컬 `.env`가 낡았다 (2026-10-11)

`signal` 0건 조사는 *"A는 `rule`이므로 영구 0건"*을 **문서 근거로** 썼다. 리포의
`.env`는 `ai`라서 한때 반대로 보였다. **운영에서 직접 확인했다:**

```
coinet-phase3 로그     [SHORT_CONFIG] enabled=True entry_mode=rule   ← 확정
컨테이너 printenv      SHORT_ENTRY_MODE=rule
NAS  .env              SHORT_ENTRY_MODE=rule
로컬 리포 .env:199     SHORT_ENTRY_MODE=ai        ← 🔴 낡았다
```

→ **`signal` 영구 0건은 맞다.** `short_track:961`은 `entry_mode=="ai"` 전용이고
A는 `rule`로 돌고 있다 (DRY_RUN=true, `LONG_TP3_ARM_PCT=0.10` 반영 확인).

🔴 **남은 지뢰 — 로컬 `.env`가 NAS와 어긋난다.** `.env`는 gitignore 대상
(`.gitignore:47`)이라 두 파일이 독립이고, `deploy_nas.sh:37`은 **NAS의** `.env`를
주입하므로 지금은 안전하다. 그러나 로컬 `.env`를 NAS로 복사하면
**A/B 결론 "AI 게이트 영구 제거"(`AB-TEST:110`)가 조용히 뒤집힌다.**
→ 백로그 등재: [CLEANUP-R02-BACKLOG §8](work_order/CLEANUP-R02-BACKLOG.md)

**확인 방법 (문서·`.env` 파일로는 답이 안 된다 — 컨테이너 env는 생성 시 고정)**:
```bash
ssh vpn_hodduk '/usr/local/bin/docker exec coinet-phase3 printenv SHORT_ENTRY_MODE'
ssh vpn_hodduk '/usr/local/bin/docker logs --tail 2000 coinet-phase3 | grep SHORT_CONFIG'
```

### `symbol_switch` — 미구현 기능이 "작동하는 것처럼" 보인다 (2026-10-05)

```
선언       ExitReason.SYMBOL_SWITCH = "symbol_switch"   short_track:54
우선순위   Priority 6 등록                               short_track:67
주석       "6. SYMBOL_SWITCH - 심볼 전환 (스캐너 주도)"  short_track:43
─────────────────────────────────────────────────────
실제 발동 코드   없음  ← 선언·주석·우선순위만 있다
```

짝이 되는 설정도 죽어 있다:
```
SHORT_SWITCH_POLICY   env 존재
self.switch_policy    읽어서 **로그에만 출력** (short_track:546)
                      ↑ C2 검사가 "로그에서만 사용"으로 이미 잡았다
```

**`LONG_TRAIL`과 같은 함정** — 코드를 읽으면 "Priority 6 심볼 전환이 있다"로 보이지만
로직이 없다. 한 묶음으로 처리할 것: **기능을 구현하거나, 선언·설정·주석을 전부 제거**한다.
(지금은 §0-1 "새 기능 추가 금지"이므로 **제거 쪽**이 맞다)

### ⚠️ 감사 46건은 "위험"이 아니라 "가설"이다
확인한 6건 중 **2건이 오탐/낡음**이었다 (V-R01 오탐, 가드레일 fail-open은 7/17 수정됨).
→ **42건을 순서대로 고치면 안 된다.** C5로 1차 선별 후 **재현 테스트가 통과하는 것만** 고친다.
→ 재현 안 되는 가설은 수정하지 않는다 (없는 버그를 고치다 새 버그를 만든다)

## 🔴 남은 문제 (우선순위)

1. **중대 사건이 `error.log`에 안 남는다** — `[INVARIANT]`·`[🔴 INCONSISTENT]`가
   `print`로만 나가 `trading.log`(하루 35KB)에 섞인다. `error.log`는 7/6 이후 비어 있다.
   → "가끔 확인"의 기반이므로 가장 급함
2. **죽은 설정 23건** — C1 21건 + C2 2건(`LONG_TRAIL_ON/OFF_PCT`).
   설정만 보면 작동하는 것처럼 보여 오해를 만든다 (오늘 LONG_TRAIL이 그랬다)
3. **X-02 HALT가 DRY_RUN에서 도달 불가** — LIVE 첫날 생애 첫 실행. LIVE 전 필수
4. **Phase 3 포지션 4계통 통합** (2,081줄) — 매수 원자성의 근본 해법

### 과거 데이터 주의
과거 224건의 `pnl`은 **매수 수수료 미반영**(구 수식)으로 저장돼 있다.
합계 -53,085원 vs 올바른 값 -60,746원 (**+7,660원 과대**).
장부 일관성은 정상(불변식 A 통과) — **정정하면 오히려 깨진다.**
과거 성과 지표를 해석할 때만 감안할 것.

## 다음 세션 첫 작업

> **9/6 확정: 전략 연구 전면 중단.** 판단 기준은 [NORTH_STAR §검증 종료 조건](NORTH_STAR.md)
> **9/12~ CLEANUP-R02 시스템 재건 착수.** 정본: [CLEANUP-R02-MASTER](work_order/CLEANUP-R02-MASTER.md) (FROZEN)
> 브랜치 `refactor/cleanup-r02-phase0`. **9/19 이전 운영 배포 금지**

1. **🔴 Phase 1 — reconcile 조사** (조사 항목은 마스터 §4-1-2에 기록 완료)
   본체: **reconcile이 왜 매일 LONG을 지우는가**. 이중 복원은 증상이므로 이후에
   ⚠️ 7/17이 "증상만 급히 고쳐서 반대 버그를 만든" 사례 — 순서를 지킬 것
2. ~~A/B 정리~~ ✅ 완료 (10/5)
3. 대시보드 드리프트 — Phase 1의 장부 정정과 함께 처리

### ✅ Phase 0 완료 — Gate 0 통과 (2026-09-12, 태그 `r02-gate0`)

| 산출물 | 내용 |
|---|---|
| `scripts/replay_ledger.py` | Replay/Shadow Ledger (읽기 전용) |
| `src/monitoring/invariants.py` | 불변식 A/B/C. 위반 시 **진입만 차단, 청산은 항상 허용** |
| `tests/test_invariants.py` | 20건 — 과거 사고 4건 재현 |
| `tests/test_golden_master.py` + `tests/golden/` | 9건 — 고정 입력 주입 |

**실데이터 검출 결과** (NAS `coinet-phase3`):
- 🚨 A: -196,940원 불일치 / 🚨 B: LONG BTC 단일0.00070762 vs 멀티0 / 🚨 C: 건수+2 손익+3,826원

**이중 복원 버그 확정**: S1 정상청산 504,947.5원 vs S4b reconcile→매도 604,997.5원
→ 차이 **+100,050원**(매수원금+수수료)이 통째로 생성됨. 재현 가능


## 운영 메모 (자주 쓰는 것)

- NAS 컨테이너 **3개** (B 삭제 완료): `coinet-phase3`(A, `entry_mode=rule` ✅운영 로그 확인 10/11. ⚠️로컬 리포 `.env`는 `ai`로 낡음) / `coinet-kis`(주식 모의, env `/volume2/.../coinet/.env.kis`, 소스 worktree `coinet-kis-src`) / `coinet-dashboard` — 실측 `docker ps` 3개 일치 (10/11). ⚠️**운영 데이터는 `coinet-phase3/archive/db`** — 리포 옆 `coinet/archive/db`는 03-04에 멈춘 잔재다 (§C5 표)
- 배포: git pull → `docker build --network host` → `docker rm -f` + `docker run --env-file` (restart로는 env 반영 안 됨)
- **배포 후 핵심 env 확인 필수**: `docker exec <컨테이너> printenv SHORT_BREAKEVEN_TRIGGER_PCT AI_SHADOW_ENABLED TREND_FILTER_RATIO_THRESHOLD_SHORT`
- 로그 로테이션: 컨테이너 3개 전부 적용 완료 (7/17)
- **컨테이너 TZ=Asia/Seoul 적용 완료(8/29)** — 배포는 `scripts/deploy_nas.sh` 사용(--loop·TZ 자동). ⚠️NAS git 인증 만료 상태, 코드 배포 전 재인증 필요

- AI 게이트 존치 판정 기준 확정 (NORTH_STAR §운영규칙 4 — SHORT 판정일에 동시 판정)
