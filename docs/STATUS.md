<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/STATUS.md -->

# 상황판 (관제탑)

> **매 세션 시작 시 이 파일부터 읽는다. 매 세션 마감 시 갱신한다.**
> 세부 내용은 넣지 않는다 — 상태 한 줄 + 링크만. 1페이지 유지.
> 방향·판정 기준은 [NORTH_STAR.md](NORTH_STAR.md) (헌법, 이 문서보다 우선)

**최종 갱신:** 2026-11-28 (Groq 키 정지 → AI 호출 차단. **유출 대응 4건 미처리**)

> ⚠️ **이 문서를 고칠 때**: 아래 "진행 중"과 "다음 세션 첫 작업"을 **먼저** 고친다.
> 새 섹션만 아래에 덧붙이고 상단 길잡이를 안 고치면, 다음 세션이 낡은 지시를 읽는다.
> 2026-11-07에 실제로 그 사고가 났다 (내용은 11/06까지 최신인데 상단은 9/12 기준).

---

## 🔴🔴 보안 — 미처리 (2026-11-28)

**Groq 에서 "API 키가 노출된 것 같아 사용 정지한다"는 메일을 받았다.**
운영 로그에 `401 Invalid API Key` 가 주기적으로 찍히고 있었다
(키 3개 라운드 로빈 중 일부 정지. #3 은 아직 살아 있었음).

### 오늘 한 것 — AI 호출만 차단

```
NAS .env   AI_PROVIDER=groq -> disabled    (1줄. 코드 변경 0)
백업       .env.bak_20261128_aioff
컨테이너   stop -> rename(보존) -> run
검증       [AI] DisabledProvider initialized / 🧠 AI: DisabledProvider
           사이클 정상 (INVARIANT 동작, S3 조건 평가 중)
```

`DisabledProvider` 는 **네트워크 호출이 0**이고 항상 HOLD 를 돌려준다.
HOLD 는 소비처가 전부 `SELL` 만 보므로 **어떤 청산·차단도 일으키지 않는다.**
되돌리려면 `groq` 로 바꾼다 — **단 키를 먼저 재발급할 것.**

### ⚠️ 끄기 전에 확인한 것 — AI 결과를 쓰는 경로가 하나도 없었다

```
LONG 진입   momentum 이 AI 게이트(631행)보다 앞인 530행에서 즉시 반환
            + LONG_REQUIRE_AI_BUY 미설정(기본 false)이라 어차피 차단 안 함
LONG 청산   LONG_EXIT_MIN_AI_CONF=101 -> 확신도 0~100 이라 도달 불가 (11/07 설정)
LONG DCA    long_track.py:795 에 하드코딩 >=70 이 있으나 DCA_ENABLED=false
SHORT       SHORT_ENGINE_ENABLED=false
```

→ **돈과 오류만 쓰고 결과는 버려지고 있었다.** 끄는 데 손실이 없다.

### 🔴 잠복 — DCA 를 켜면 제어 안 되는 AI 경로가 살아난다

`long_track.py:795` 의 `ai_decision == "SELL" and ai_confidence >= 70` 은
**`LONG_EXIT_MIN_AI_CONF` 로 제어되지 않는 하드코딩**이다.
지금은 `DCA_ENABLED=false` 라 안 돌지만, **DCA 를 켜는 순간 되살아난다.**
11/07 에 "AI 청산을 101 로 막았다"고 적은 것은 청산 경로(1098행)에만 해당한다.

### 🔴 아직 처리하지 않은 유출 대응 (사장님 결정 대기)

```
1. [ ] Groq · Gemini · OpenAI · Telegram 키 **전부 재발급**
       (2026-11-07 세션에서 내가 printenv 로 키 3개를 출력한 적도 있다)
2. [ ] .env.bak_20261011_prereorg 를 추적에서 제거 + .gitignore 에 .env.bak* 추가
3. [ ] 커밋 이력 정리 — 되돌릴 수 없어 확인 후 진행
4. [ ] GitHub 비밀 스캔 켜기
```

**확인된 사실 / 확인 못 한 것을 구분한다:**

| | |
|---|---|
| 확인됨 | `.env.bak_20261011_prereorg` 가 git 에 추적되어 **origin/main 에 있다** (11/07 발견, 미처리) |
| 확인됨 | GitHub 비밀 스캔이 **꺼져 있다** → GitHub 가 알려준 것이 아니다 |
| 확인됨 | 저장소는 PRIVATE |
| **미확인** | **그 파일에 Groq 키가 들어 있는지** — 자격증명 읽기가 차단돼 확인하지 못했다. 우회하지 않았다 |
| **미확인** | PRIVATE 저장소인데 Groq 가 어떻게 알았는지. **다른 경로일 수도 있다** |

→ **유출 경로를 단정하지 않는다.** 사장님이 그 파일을 직접 열어 확인해야 한다.

### 남은 자잘한 것

- `ai_throttle_state.json` 에 옛 Groq 오류 2건이 캐시로 남아 `[CACHED] 401` 로 찍힌다.
  **새 호출이 아니다.** 다음 배치(매시 01분)에 HOLD 로 자동으로 덮인다. 조치 불필요
  (정리를 시도했으나 권한 장치에 막혔다 — 상태 파일 수정이라 적절한 차단이다)
- 보존 중인 구 컨테이너 3개: `...-OLD-SAFE-TO-DELETE-20261107`, `-20261107b`, `-20261128`
  각 1.4MB. 지워도 된다. 남긴 이유는 롤백 + 구 운영 로그(`print` 는 컨테이너에 묶인다)

---

## 🔴 진행 중 (2026-11-07 세션)

**발견: 기록 스키마 분산이 구조적 결함으로 확정됐다 (4번째 재발).**

```
스키마 정의      없음        REQUIRED_FIELDS·HISTORY_SCHEMA 부재
기록 지점        4곳         각자 손으로 dict 조립
필드 검증        없음        append_history()는 받은 dict를 그대로 append
테스트           없음
docstring        9필드 기재  실제 13~16필드 — 문서가 낡음
```

| 기록 지점 | 필드 수 | 분석 필드 |
|---|---|---|
| `src/state/short_position_state.py:315` | 16 | `mfe_pct`·`highest_price`·`entry_rsi`·`entry_rsi_slope`·`target_tp_pct` ✅ |
| `src/state/multi_positions.py:358` (LONG) | 13 | **전부 없음** ❌ (`allocation_pct`·`used_reserve`만) |
| `src/state/long_position_state.py:310` | — | 미확인 |
| `src/order_executor.py:487` (부분청산) | — | 미확인 |

**영향**: LONG 20건 전부에 `mfe_pct`·`highest_price`가 없다 →
**S3 전진 검증의 핵심("꼬리가 자라는가")을 측정할 수 없다.**
`highest_price`는 런타임엔 존재한다 (`multi_positions.py:46,73,372` 트레일링용). **기록만 누락.**

**작업 순서 (이 순서를 지킨다 — momentum을 먼저 켜면 또 못 재는 거래가 쌓인다)**

1. [x] **STATUS 상단 갱신** ✅ (11/07)
2. [~] ~~작업명세서~~ — **사용자 지시로 생략** (11/07). STATUS에 작업 단위로 기록하는 방식으로 대체
3. [x] **스키마 계약 + 검증 + 4곳 전수 테스트** ✅ (11/07)
4. [x] **기록 지점 3곳에 `highest_price`·`mfe_pct` 추가** ✅ (11/07, SHORT는 이미 있었음)
4b. [x] **기록 조립 단일화 4곳 → 1곳** ✅ (11/07) — 71줄이었다. 2,081줄이 아니었다
4c. [x] **`error.log` 연결** ✅ (11/07) — `log_critical()` 신설, 중대사건 3곳 연결
4d. [x] **중복 기록 원인 추적 + reconcile 중복 차단(b안)** ✅ (11/07)

### ✅ E단계 완료 + 2차 배포 (2026-11-07) — 진입 차단이 ops/ 에 쌓인다

`_log_entry_block()` 독스트링에 *"데이터 수집용 / Phase 2에서 **왜 거래 안 했는지**
분석에 활용"* 이라 적혀 있었으나 **`print` 로만 나갔다** → 컨테이너 재생성 시 소멸.
**수집 목적을 달성하지 못하고 있었다.**

S3 전진 검증 중에는 이것이 **핵심 데이터**다. 운영 실측:

```
{"kind":"ENTRY_BLOCK","source":"LONG","message":"s3_below_ma50,vol_x0.12<2.0,hi_dist11.5%>3%",
 "detail":{"symbol":"KRW-BTC"}}
{"kind":"ENTRY_BLOCK","source":"LONG","message":"s3_below_ma50,vol_x0.17<2.0,hi_dist18.5%>3%",
 "detail":{"symbol":"KRW-ETH"}}
```

**"조건에서 얼마나 멀었나"가 값째로** 심볼별·사이클별로 영구 저장된다.

| | |
|---|---|
| 연결 | 깔때기 2개(LONG/SHORT `_log_entry_block`)에 호출부 12곳 — 함수 2개만 고쳤다 |
| 집계 | `scripts/ops_report.py` — kind·severity 별 건수, 일별 추이, MAJOR 이상만 따로 |
| 테스트 | 210건 (207 → 210) |

**1,197개 `print` 를 다 옮기지 않았다.** 전부 올리면 찾기가 더 어려워진다.
지금 값어치가 가장 큰 것만 올렸고, 나머지는 필요해질 때 같은 방식으로 추가한다.

> 테스트가 내 f-string 중괄호 오류(`symbol={symbol}` 가 문자 그대로 출력)를 잡았다.
> 같은 오류를 오늘 아침 만든 `_write_failures` 장치도 잡았다 — 둘 다 작동했다.

#### 컨테이너 현황

```
coinet-phase3                                 Up        ← 운영
coinet-phase3-OLD-SAFE-TO-DELETE-20261107b    Exited    ← 1차 배포본
coinet-phase3-OLD-SAFE-TO-DELETE-20261107     Exited    ← 오늘 아침 운영본
coinet-kis / coinet-dashboard                 Up
```

구 컨테이너 2개는 **지워도 된다** (각 1.4MB, 이미지 레이어는 공유라 중복 아님).
남겨둔 이유: 롤백 수단 + 구 운영 로그가 거기 붙어 있다(`print` 는 컨테이너에 묶인다).
지울 때는 필요한 로그를 먼저 파일로 뽑을 것.

### 🚀 1차 배포 (2026-11-07) — S3 전진 검증 착수 + 기록 수집 시작

```
NAS git   bd54996 → 599a028
이미지    coinet-phase3 재빌드 (d8e313103e2f)
컨테이너  stop → rename(coinet-phase3-old-20261107, **보존**) → run
          rm -f 를 쓰지 않았다. 롤백은 rename 되돌리고 start 하면 된다
```

#### `.env` 변경 2줄 (NAS `/volume2/data1/my_project/coinet/.env`)

```
LONG_ENTRY_MODE=momentum       추가  — S3 전진 검증 (코드는 11-06 d199277 에 이미 있었다)
LONG_EXIT_MIN_AI_CONF=60→101   AI 청산 차단 (확신도는 0~100 이라 도달 불가)
```

**AI 청산을 끈 이유** — 백테스트 S3 에는 AI 청산이 없었다. 수익원이 `trail_stop`
(평균 +20.6%)·`max_hold`(+23.0%)인데 AI 가 conf 60 에서 끊으면 **S3 의 수익원인
꼬리가 잘려 실험이 오염된다.** 유지 근거였던 "트레일링보다 좋다"도 실측 1승 3패
(-2,748원)로 소멸했다. 되돌리려면 60 으로 바꾸면 된다 — 코드 변경 0.

백업: `.env.bak_20261107_momentum`

#### 운영 검증 (실행 흔적)

```
[LONG_CONFIG] entry_mode=momentum (S3: vol≥x2.0 hi≤3% MA50)     ✅
[LONG_CONFIG] AI: mode=OPTIONAL entry_min_conf=70 exit_min_conf=101.0  ✅
[LONG_CONFIG] mode=DRY (source=cli)                              ✅
[Long][ENTRY_CHECK][S3] vol=x0.11(≥2.0) hi_dist=11.46%(≤3%) MA50위=False
   → S3 조건을 실제로 평가 중. 현재 미충족(정상)

[INVARIANT]
  ✅ A:현금보존  통과 (오차 +0.00원)
  ✅ B:포지션일치 통과       ← 오늘 수정이 운영에 반영됐다 (이전엔 MINOR)
  ⚠️ C:기록대조  기준선 유지 (변동 없음)

기록 저장소: 컨테이너 안에서 write_trade/write_ops/read_events 동작 확인
             archive/log/ 는 첫 쓰기 때 생성된다 (아직 사건 없음 = 정상)
```

#### 이제부터 쌓이는 것

```
거래 발생 시   archive/log/coin/trades/2026/11.jsonl   BUY·SELL 양쪽
사건 발생 시   archive/log/coin/ops/2026/11.jsonl      불변식·스키마·장부·HALT
대조           python scripts/records_reconcile.py
```

**다음 세션 첫 확인**: `records_reconcile.py` 가 "✅ 일치"를 말하는가.
말하면 C단계(어댑터가 여기서 잔고·보유 재계산)로 승격한다.

### ✅ B단계 완료 (2026-11-07) — 기록 저장소 + 3곳 연결 (섀도 모드)

```
archive/log/
  coin/ ops/2026/11.jsonl      돈이 아닌 사건
        trades/2026/11.jsonl   체결 — 매수·매도 양쪽
  kis/  ...                    exchange 인자만 바꿔 재사용
```

| 산출물 | 내용 |
|---|---|
| `src/records/store.py` | `resolve_path` / `write_trade` / `write_ops` / `read_events` |
| `tests/test_records_store.py` | 15건 — 경로·분류·안전성 |
| `tests/test_records_integration.py` | 6건 — 연결 3곳 |
| `scripts/records_reconcile.py` | 섀도 ↔ 장부 대조 (읽기 전용) |

#### 연결점은 셋뿐이다

```
BUY   order_executor 매수 블록        result 가 price·qty·fee 를 들고 있다
SELL  trading_stats.record_trade 내부  호출부 3곳이 자동으로 따라온다
OPS   logger.log_critical 내부         오늘 연결한 4곳이 자동으로 따라온다
```

**오늘 아침에 조립을 1곳으로 모아둔 덕이다.** 흩어져 있었으면 연결점이 7곳이었다.

#### 설계 결정

- **월별 파일** — 기존 저장소는 전부 과거를 버린다(`MAX_HISTORY=500` 롤링 /
  로그 30일 로테이션 / `print` 는 컨테이너 재생성 시 소멸). 월별은 버리지 않는다.
  → **#5 MAX_HISTORY 문제가 여기서 구조적으로 해소된다**
- **JSONL** — append 가 한 줄 단위라 파손돼도 그 줄만 잃는다
- **`dry_run` 필드** — 모드는 *지우는 것이 아니라 기록하는 것*(사용자 설계).
  같은 파일에 쌓고 필드로 구분한다
- **분류는 ops/trades 둘뿐** — `resolve_path` 가 다른 kind 를 `ValueError` 로 막는다.
  층을 늘리려 하면 거기서 걸린다
- **쓰기 실패가 거래를 막지 않는다** — 세 연결점 모두 예외를 삼킨다
- `trades` 스키마는 죽어 있던 `coinet.db/trade_logs` 설계를 재사용했다
  (`side`·`fee`·`balance_after` — 전부 기존 JSON 장부에 없던 것)

#### 검증 (실행 흔적)

```
① SELL: record_trade → trades/ 에 pnl·fee·entry_price·balance_after 기록
   balance_after 가 장부 ending_balance 와 일치 (장부 갱신 뒤에 달았다)
② BUY : execute_buy 전체 경로 통과, write_failures=[] ,
   BUY 1건 기록 (price·qty·amount·fee·track·reason·balance_after)
③ OPS : log_critical → ops/ + error.log 양쪽. kind 추론 동작
④ 대조 도구: 일치 시 "✅ 일치", 섀도에만 1건 넣으니
   "건수 -1 / 손익 +5,000원 ⚠️ 불일치" 로 잡아냄
⑤ 전체 207건 통과 (201 → 207)
⑥ 운영 아카이브 오염 0 (all_trades 0건, 2~3월 데이터 그대로)
```

#### 아직 아무도 읽지 않는다 (의도)

읽는 쪽이 없는 저장소는 죽는다 — `coinet.db/trade_logs` 가 0행으로 남은 이유다.
그래서 **대조 도구를 같이 만들었다.** 운영에서 한동안 쌓은 뒤 `records_reconcile.py`
가 계속 "일치"를 말하면, 그때 C단계(어댑터가 여기서 잔고·보유를 재계산)로 승격한다.

### 📏 B·C단계 크기 측정 (2026-11-07) — 착수 판단용

**추측하지 않고 쟀다.** (오늘 "2,081줄"로 71줄 작업을 미룬 전례가 있다)

#### 어댑터 내부 (`src/trader.py` 1,078줄)

```
execute_buy          248줄 / dry_run 참조 24   ← 실제 주문 전송. 분기가 남는 게 정당
execute_sell         251줄 /              21   ← 동일
──────────────────────────────────────────────  이 499줄은 손대지 않는다
get_balance           15줄 /               2
get_position          23줄 /               1
get_holdings          22줄 /               1
get_holdings_detail   42줄 /               1
  조회 4개 합계      102줄 /               5   ← C단계의 실제 범위
```

**가장 위험한 부분(주문 전송 499줄)이 범위 밖이다.** C는 "조회가 진실을 말하게"
하는 것이고, 그건 102줄이다.

#### 어댑터 밖 32곳의 분류

```
표시·설정용 약 11곳   mode 문자열, CLI 인자 파싱, 생성자 기본값
                      예: f"{'DRY RUN' if dry_run else 'LIVE'}"
                      → 제거 대상이 아니다. 모드를 화면에 보여주는 것은 정당하다
동작 분기  약 20곳    multi_positions:433(A1 가드) / main:682,753(잔고·총자산)
                      long_position_state:732,753,775 / long_cycle:105,320
                      long_track:177,257,287 / short_track:305,379 등
                      → 상당수가 "어댑터가 {} 를 돌려주니 보정"하는 코드다
```

**목표를 다시 쓴다: 51 → 19(어댑터) + 11(표시) = 30.** 없앨 것은 **약 20곳**이다.

#### B단계 (trades/ 기록 체계)

```
신규   경로 해석(exchange × ops|trades × 연/월) + write 함수
       오늘 만든 position_history.py 가 참고가 된다 (123 → 약 300줄로 자람)
연결   build_history_record 1곳 + record_trade 3곳 = 4곳
       ← 오늘 조립을 1곳으로 모아둔 덕에 연결점이 적다
```

#### 남은 미측정

- replay(사실 → 잔고·보유) 구현 비용. `scripts/replay_ledger.py` 재사용 가능 여부 미확인
- 동작 분기 20곳 각각이 어댑터 수정만으로 없어지는지 (하나씩 읽어야 함)

### ✅ A단계 결과 (2026-11-07) — 6건 중 5건 완료, 1건 판단 대기

| # | 항목 | 결과 |
|---|---|---|
| 1 | 불변식 B 상시 "검증 불가" | ✅ **수정.** 단일 계통은 청산 시 `os.remove` 하므로(`long_position_state.py:319`) 부재 = 포지션 없음. **부재만 면제**하고 빈 파일·파손·멀티 부재는 그대로 보고. NAS 실데이터에서 `MINOR` → **`✅ 통과`** |
| 2 | X-08 기준선 미정리 | ✅ **동결 + 구성 명시.** "0으로 되돌리라"는 이전 주석은 **따르지 않았다** — 과거 레코드를 못 고쳐 영구 MAJOR가 된다. 실측 4,277원으로 동결 |
| 3 | all_trades 228 vs history 226 | ✅ **해결** — `KRW-ETH 8/19 tp1·8/20 tp2`. 8/23 `a9eabba` 버그 잔재. **진행 중 누락 0건** |
| 4 | `rsi_slope` 죽은 필드 | ✅ **제거 + 역방향 누락 2건 발견·수정** |
| 5 | `MAX_HISTORY=500` 롤링 | ⏸ **판단 대기** — B단계(월별 파일)가 구조적으로 해소. 그때까지 102건 여유 |
| 6 | `Exception(reason)` 편법 | ✅ **제거** (2곳). 전수 확인 결과 다른 가짜 예외 없음 |
| 7 | `reconcile_*` 09-17 중단 원인 | ✅ **규명** |

#### #2 상세 — X-08 수정은 실제로 작동했다 (10-03 경계 분할 실측)

```
수정 전  history 221건  all_trades 223건   괴리 건수 +2  손익 +4,250원
수정 후  history   5건  all_trades   5건   괴리 건수  0  손익    +27원
```

27원의 정체도 건별로 확인했다:
```
10-03T19:11 ETH  +26.45원  ← 수정 당일, 배포 전 거래
10-07 ONDO        +0.22
10-08 ETH         +0.43
10-16 BTC         -0.25
10-21 BTC         +0.46    ← 전부 ±0.5원 = 반올림 차이
```
→ **반올림 불일치도 제거했다.** `position_history`만 `round(pnl,0)` 해서 226건이면
최대 ±113원 잡음이었고, 불변식 C가 합계를 대조하므로 작은 실제 괴리가 묻혔다.
이제 **기준선은 늘지 않아야 한다. 늘면 새 사고다.**

#### #4 상세 — 양방향 누락이었다

```
rsi_slope         수집 안 됨(None 하드코딩) · 읽는 곳 0곳   → 제거
ai_confidence     수집됨 · 기록 안 됨                       → 추가
volatility_pct    수집됨 · 기록 안 됨                       → 추가
```
`entry_meta`가 모으는데 `build_history_record`가 안 꺼내 **수집해놓고 버리고 있었다.**
조립을 1곳으로 모은 덕에 드러났다.

#### #7 상세 — 18일 공백의 정체

```
9/17 09:16   ETH 진입 → 멀티 등록
9/17 09:47   reconcile 삭제 (A1 버그)         ← 마지막 reconcile_cleared
9/17~10/07   LONG 신규 진입 0건 → 멀티가 비어 reconcile 대상 없음
             (reconcile은 get_open_positions() 가 있을 때만 돈다)
10/05        A1 수정 배포
10/07~       신규 진입 3건(10/07·10/09·10/16) → 전부 삭제 안 됨
```

**공백은 "진입이 없던 기간"이다.** 그리고 공백이 끝난 시점엔 이미 수정이 들어가 있었다.
→ **A1 수정이 실제로 작동한다는 증거다.** 10/5에는 단정할 수 없다고 적었던 것이
이제 3건의 실행 흔적으로 확인됐다.

**테스트 181 → 186건.** NAS 실데이터: A ✅ / B ✅ / C 기준선 유지.

### A단계 — 원래 목록

| # | 항목 | 상태 |
|---|---|---|
| 1 | 불변식 B 상시 "검증 불가" — 단일 계통 파일은 청산 시 삭제가 정상인데 `_Unreadable` 처리 | [ ] |
| 2 | X-08 기준선 미정리 — `INVARIANT_C_BASELINE_COUNT=2/PNL=4250`, 실측 2건/4,277원 | [ ] |
| 3 | ~~all_trades 228 vs history 226~~ | [x] **해결** — `KRW-ETH 8/19 tp1·8/20 tp2`. 8/23 `a9eabba`로 고친 버그의 잔재. **진행 중 누락 0건** |
| 4 | `rsi_slope`가 `None` 하드코딩 (`short_cycle.py:483,620`) — 378건 전부 빈 필드 | [ ] |
| 5 | `MAX_HISTORY=500` 롤링 (398건) | ✅ **B에서 해소** — 월별 파일은 버리지 않는다. 구 `position_history` 는 C단계에서 파생물로 전환 |
| 6 | `main.py:386,458` `Exception(reason)` 편법 → `log_critical` | [ ] |
| 7 | `reconcile_*`가 09-17에 멈춘 이유 불명 (A1 가드는 10/05 — 18일 미설명) | [ ] 조사 |
| 8 | 포지션 저장 통합 2,112줄 / 88곳 | → **C단계에 흡수** (어댑터 수정이 선행) |
| 9 | `coinet.db/trade_logs` 죽은 저장소 | → **B단계에 흡수** (스키마를 `trades/`로 재사용, 테이블은 삭제) |
| 10 | `positions.json` (`PositionManager`) 5번째 포지션 계통 | → **C단계에 흡수** |
| ~~11~~ | ~~Ledger가 주문을 결정~~ | [x] **철회** — 내 오판. LIVE는 거래소, DRY_RUN만 장부 |

`ai_shadow_log.jsonl`은 **완료된 측정 도구**다(A/B 판정 근거 3,434건). 조치 불필요.

4e. [ ] **확인 필요**: `LONG_MAX_POSITIONS=2`가 실제로 도는가 (읽기만, 위험 0)
5. [x] **NAS 배포 완료** ✅ (11/07) — momentum + AI 청산 차단 + 기록 저장소
6. [x] **AI 호출 차단** ✅ (11/28) — `AI_PROVIDER=disabled`. 결과를 쓰는 경로가 0이라 손실 없음
7. [ ] **S3 전진 검증 중간 점검** — 11/07 배포 후 3주. `records_reconcile.py` 와
       `ops_report.py` 로 진입 차단 기록이 쌓였는지, 진입이 걸렸는지 확인

### ✅ `error.log` 연결 완료 (2026-11-07) — 내 이전 진단이 틀렸다

**정정**: 백로그에 *"`error.log`는 7/6 이후 비어 있음"*이라 적혀 있었다. **틀렸다.**

```
error.log     1,368 B   최종 10-19 05:43   ← 내용 있음. Upbit 타임아웃 4건이 정상 기록
debug.log    20,604 B   최종 10-19 05:43   ← 같이 멈춤 (log_error가 둘 다 쓴다. 정상)
trading.log  19,602 B   최종 11-07 13:34   ← 계속 돈다
```

`error.log`는 **정상 작동한다.** 10/19 이후 멈춘 건 ERROR급 예외가 없었기 때문이다.
**진짜 문제는 중대 사건이 그쪽으로 가지 않았던 것이다:**

```
[INVARIANT]                 main.py:602,617,619      print → trading.log 뿐
[🔴 INCONSISTENT]            order_executor.py:225    print → trading.log 뿐
[POSITION_HISTORY][SCHEMA]  (오늘 추가한 것도 동일)     print → trading.log 뿐
```

**원인**: `log_error()`가 `Exception` 객체를 요구한다. 불변식 위반·스키마 누락은
**예외가 아니라 탐지된 조건**이라 쓸 수 없었다. `main.py:386,458`은 `Exception(reason)`
으로 **가짜 예외를 만들어** 우회하고 있었다.

**조치**: `logger.log_critical(context, message, details)` 신설 → 3곳 연결

| 연결 지점 | 내용 |
|---|---|
| `main.py` 불변식 MAJOR | `"불변식 검사 \| MAJOR 위반 — 신규 진입 차단 \| <위반내역>"` |
| `main.py` 불변식 **검사 실패** | `"검사 자체가 실패 — 감시 공백"` ← 감시기가 죽은 것을 조용히 넘기지 않는다 |
| `order_executor.py:225` | `"장부 대조[트랙] \| 기록 불일치"` |
| `position_history.py` | `"기록 스키마 \| 필드 누락"` |

**`print`는 유지했다** (docker logs로 실시간 확인용). **추가만** 했다.
세 곳 모두 `try/except: pass`로 감쌌다 — **로깅 실패가 거래·기록을 막지 않는다.**

**검증 (실행 흔적)**

```
① log_critical → error.log 에 3줄 기록 확인, trading.log 는 0B (안 섞임)
② 경로 전체: append_history(불완전 레코드) → error.log 에
   "기록 스키마 | 필드 누락 | track=LONG ... missing=..." 도달 확인
③ 로거를 일부러 터뜨림(RuntimeError) → append_history 가 True 반환하고 기록 1건 유지
   ← try/except: pass 가 실패를 삼키는 구조라, 이 테스트가 없으면 로깅이
     조용히 죽어도 알 수 없다. 그래서 테스트로 고정했다
④ 전체 174건 통과 (171 → 174)
⑤ 테스트가 리포 archive 를 오염시키지 않음 확인 (10/11 §7 규칙)
```

**남은 것**: `main.py:386,458`의 `Exception(reason)` 편법은 그대로 두었다
(동작은 하므로 범위 밖). `log_critical`로 바꾸면 더 깔끔하다 — 백로그.

### 🔴 미해결 의문 — `LONG_MAX_POSITIONS=2`가 실제로 도는가 (2026-11-07 발견)

기록 주체를 필드 지문으로 가르다 나왔다.

```
LONG 실거래 7건이 전부 단일 계통(long_position_state)에 기록됐다
  long_position_state  6건  05-28 ~ 10-21   (stop_loss·tp3·ai_signal)
  order_executor       1건  09-21           (tp1 부분청산)
멀티 계통(multi_positions) LONG 13건은 전부 reconcile_cleared (= 지운 기록)
  마지막 09-17 — reconcile_cleared 마지막 날짜와 일치
```

**단일 계통은 포지션을 하나만 들 수 있다** (상태 파일 최상위에 `symbol` 하나).
그럼 슬롯 2번 포지션은 어디에 사는가?

| 가능성 | |
|---|---|
| ① | 열 때 두 계통에 동시 기록하고, 단일은 최신 것만 들고 있다 |
| ② | 슬롯 2가 실제로는 안 쓰인다 (LONG이 2종목 동시 보유한 적이 없어 드러나지 않았다) |

**어느 쪽인지 모른다 — 미검증.** 10/25에 슬롯을 1→2로 올린 것이 효과가 있는지가
여기 걸린다. 읽기만으로 확인 가능하므로 **위험 0**. momentum 전진 검증 전에 확인할 것.

### 📐 확정된 설계 방향 (2026-11-07) — 기록 체계 + DRY_RUN 느슨한 결합

**사용자 결정이다. 다음 세션은 이 방향을 전제로 작업한다.**

#### 1. 기록 폴더 구조 (사용자 설계)

```
archive/log/
  coin/ ops/2026/11.jsonl      돈 관련을 제외한 모든 것
        trades/2026/11.jsonl   돈의 흐름 = Ledger 대체
  kis/  ops/2026/11.jsonl      같은 모듈을 exchange 인자만 바꿔 재사용
        trades/2026/11.jsonl
```

- **분류는 둘뿐이다**: `trades`(돈) / `ops`(그 외). 5번째 층 신설안은 **철회**했다
  — 사용자 지적: *"4개 층도 제대로 작동하지 않는데 층수만 늘리는 게 의미 없다"*
- 월별 파일 → `MAX_HISTORY=500` 롤링과 30일 로테이션 문제가 **구조적으로 사라진다**
- `trades` 스키마는 죽어 있던 `coinet.db/trade_logs` 설계를 재사용한다
  (`side` 매수·매도 양쪽 / `fee` / `balance_after` / 판단근거) — JSON 장부는 **매도만** 기록한다
- `position_history`는 `trades`에서 **계산되는 파생물**이 된다
  → 중복 160건·500건 롤링·필드 갈라짐이 구조적으로 소멸

#### 2. DRY_RUN을 느슨하게 (사용자 그림)

```
드라이런  →  라이브모드  →  로그
"드라이런 스위치 작동 시 라이브모드에서 작동하되,
 드라이런이라는 상태 표시하에 모든 것을 기록"
```

**CLAUDE.md의 거래소 추상화 원칙을 DRY_RUN/LIVE 축에 적용한 것이다** —
*전략·기록·감시는 모드를 모른다. 아는 것은 어댑터 하나뿐.*

**실측된 현재 상태**

```
dry_run 참조 179곳 / 실제 if 분기 51곳 / 13개 파일
  src/trader.py        19   ← 어댑터. 여기 있는 것은 정당하다
  main.py              12
  long_track.py         5   ← 전략이 모드를 안다
  long_position_state   3   ← 기록이 모드를 안다
  multi_positions       2   ← 10/5에 내가 넣은 A1 가드
  기타                   10
목표: 51 → 19 (어댑터만)
```

**🔴 근본 원인을 찾았다 — 어댑터가 반쪽 구현이다**

```python
get_balance()   → self._dry_run_balance   ✅ 시뮬레이션 (단 메모리 러닝토탈, 재시작 시 리셋)
get_holdings()  → {}                       ❌ 시뮬레이션 없음  (trader.py:1019)
get_position()  → 0                        ❌ 시뮬레이션 없음
```

**현금은 흉내 내는데 보유는 안 흉내 낸다.** 어댑터가 거짓을 말하니 하류가 전부
분기로 보정해야 했다. 파생된 증상들:

| 증상 | 실체 |
|---|---|
| `reconcile_all` A1 DRY_RUN 가드 (10/5) | 보유가 `{}`라 전 포지션을 지우려 함 → **증상 치료였다** |
| X-02 HALT가 DRY_RUN에서 도달 불가 | `if position > 0`이 영원히 거짓 → **LIVE 첫날 생애 첫 실행** |
| `main.py:679,681` 잔고 꽂아넣기 | 메모리 러닝토탈이 재시작 시 리셋되므로 |

#### 3. 둘을 잇는 통합 그림

```
trades/*.jsonl            append-only 사실
      ↓ replay
DRY_RUN 어댑터            잔고 = 초기 + Σ현금변동 / 보유 = Σ(매수-매도)
LIVE 어댑터               거래소 조회 (실패 시 신규진입 차단, 청산은 허용)
      ↓
전략·기록·감시·불변식      모드를 모른다
```

**상태값이 사라지는 것이 핵심이다.** 지금은 러닝토탈이 2개(메모리 `_dry_run_balance`,
파일 `ending_balance`)이고 `main.py:681`이 매 사이클 동기화한다. 한 번 틀어지면
다음 값의 출발점이 되어 계속 틀어진다 — **-196,941원이 5개월 유지된 구조가 이것이다.**
사실에서 매번 재계산하면 그 구조가 없어진다. 도구는 이미 있다(`scripts/replay_ledger.py`).

#### 4. LIVE 잔고 조회 규칙 (확정)

- 주문 크기 결정 전 **매번 조회**. 돈의 진실은 거래소에만 있다
- **조회 실패 시 신규 진입 차단, 청산은 항상 허용** (10/19 Upbit 타임아웃 4건 실측)
- 캐시는 표시용만. 마스터 §168 *"캐시가 authoritative가 되면 안 된다"*

#### 5. 🔧 정정 — "Ledger가 주문을 결정한다"는 내 오판이었다

`main.py:676`은 `trader.get_balance()`(거래소)를 쓰고, **`if dry_run:`일 때만**
장부 값으로 덮는다. `total_krw`도 `if dry_run / else`로 갈린다.
**LIVE는 거래소, DRY_RUN은 장부** — 원칙을 이미 지키고 있다.

따라서 STATUS의 *"장부 손상이 5개월간 주문 크기를 결정했다"*는 **DRY_RUN 주문
크기**를 말한다. 실제 돈이 아니라 **5개월치 측정을 왜곡한 것**이다. 심각하지만
"돈이 녹을 경로"는 아니었다.

#### 작업 순서 (사용자 지시: 지금 하던 것 먼저 끝내고 바로 이어서)

```
A. 남은 기록 항목 마무리 (아래 목록)
B. trades/ 스키마 + 경로 모듈
C. DRY_RUN 어댑터가 trades 에서 보유·잔고 재계산   ← 핵심
D. 외부 32곳 분기 제거 (하나씩, 테스트로 고정)
E. ops/ 로 운영 기록 이전
```

B·C의 크기는 **아직 재지 않았다.** 착수 전 측정한다.

### ✅ reconcile 중복 차단 완료 (2026-11-07) — b안 채택

사용자 선택: **b (기록은 하되 이미 최종 청산된 것은 건너뜀)**.
a(기록 제외)는 "잔재 정리"와 "진짜 유실"을 구분 못 해 실제 사건을 잃는다.
c(방치)는 분석 장부가 계속 오염된다 — 오늘 승률 오보가 그 결과였다.

**b의 함정을 먼저 막았다**: `(symbol, entry_time)` 일치만으로 건너뛰면
**부분청산 기록이 진짜 유실을 가린다**(TP1 기록 후 남은 수량이 외부 매도되면
기록해야 할 실제 사건인데 놓친다). 그래서 판정에서 제외한다:
- `partial=True` 레코드 → 최종 청산으로 **세지 않음**
- 과거 유령 레코드 → **세지 않음** (유령이 유령을 승인하는 것을 막는다)

| 산출물 | 내용 |
|---|---|
| `position_history.has_final_close_record()` | 최종 청산 기록 유무 판정. 조회 실패 시 **False**(기록하는 쪽) — 중복은 지울 수 있고 누락은 못 만든다 |
| `position_history.GHOST_EXIT_PREFIXES` | 유령 접두사 정본. `invariants.GHOST_PREFIXES`와 **테스트로 동기 고정** |
| `multi_positions.reconcile_all()` | 기록 전 판정 → `record_history=not _already_closed`. **포지션 정리는 어느 쪽이든 그대로** |

**설계 결정**: 감시기(`invariants.py`)는 의도적으로 src 의존성이 없다(파일을 직접
읽는다). 감시기가 감시 대상을 import하면 그 독립성이 깨지므로 값을 복제하고
`test_ghost_prefixes_stay_in_sync`로 고정했다 — 오늘 쓴 "계약 + 테스트" 방식.

**검증 (실행 흔적)**

```
① 변이: 가드 제거 → "중복 기록이 생겼다: ['ai_signal', 'reconcile_cleared']"
   원복 후 전체 181건 통과 (174 → 181)
② 실제 과거 사례 재현 (NAS에서 9/17 ETH 레코드 3건 가져와 시간순 주입)
   take_profit_1(partial) → ai_signal → [reconcile 시점]
   has_final_close_record = True → 기록 건너뜀  ← 실제 중복이 차단된다
③ 반증: 부분청산만 있던 상태라면
   has_final_close_record = False → 기록함  ← 진짜 유실은 보존된다
④ 부수 확인: 실제 과거 레코드에 [SCHEMA] missing=highest_price,mfe_pct 경고가
   떴다 → 오늘 만든 검사기가 과거 누락을 정확히 잡는다는 증거
```

### 중복 원인 추적 (2026-11-07) — 3층으로 갈라졌다

**결론: 주된 중복(159건)은 2026-07-04에 이미 고쳐졌다.** 잠복이 아니라 코드 제거다.

```
closed_*      159건   04-19 ~ 07-02   ← 종료. SHORT는 10/07까지 더 돌았는데 0건
reconcile_*    13건   04-29 ~ 09-17   ← 종료(원인 미확정)
일반          226건   04-19 ~ 10-21   ← 현재 계통
```

**수정 커밋**: `ca9851a` (2026-07-04) *"A2+A3 히스토리 단일 기록자"*
> - `short_engine.close_position`에 exit_price 추가 → **closed_ 접두사 제거**
> - `multi_positions.close_position`에 **`record_history` 플래그** → order_executor 지점 False
> - **거래 1건 = position_history 레코드 1개** (정본: short/long_position_state)

→ CLAUDE.md 재발 목록의 "7/04"가 바로 이것이다. **설계가 이미 정해져 있었다**:
**정본 = 단일 계통, 멀티는 기록하지 않는다.**

#### 층별 원인과 현재 상태

| 층 | 건수 | 원인 | 상태 |
|---|---|---|---|
| ① `closed_*` | 159 | 두 계통이 각자 기록 | ✅ 07-04 수정 |
| ② `reconcile_*` | 13 | 멀티가 단일과 동기 안 돼, 이미 청산된 포지션을 "사라졌다"고 보고 정리 기록 | ⚠️ 설계상 유령 취급(`GHOST_PREFIXES`), 불변식 C에서 제외. DRY_RUN은 A1 가드로 스킵 — **LIVE에서는 재발 가능** |
| ③ 부분청산+최종청산 | — | 한 포지션의 **두 이벤트** | ✅ 정상 (중복 아님) |

#### 플래그 전수 확인 (AST로 수신 객체까지 특정)

```
멀티 계통(MultiPositionManager) close_position 호출
  order_executor.py:578   long_mgr    record_history=False  ✅
  order_executor.py:594   short_mgr   record_history=False  ✅
  multi_position_helper.py:248  manager  record_history=<인자 전달>
  multi_positions.py:462  self        미지정 → True   🔴 ← reconcile_all 안
```

**462행이 ②의 유령을 만드는 유일한 지점이다.** `reconcile_all(dry_run=True)`면
전체가 스킵되므로 DRY_RUN에서는 안 돈다. **LIVE 전에 판단이 필요하다** —
"거래소에서 사라진 포지션"은 기록할 가치가 있지만, **이미 단일 계통이 청산을
기록한 포지션을 또 기록하면 중복**이다. 실측 사례:

```
KRW-ETH 2026-09-17T09:16:34 — 한 포지션에 3개 레코드
   partial       take_profit_1      +2278   정상
   long_single   ai_signal          +4646   정상
   multi         reconcile_cleared     +0   ← 이미 청산된 것을 또 정리
```

#### 미해결

`reconcile_*`가 **09-17에 멈춘 이유를 모른다.** A1 DRY_RUN 가드는 10/05 수정이라
18일이 설명되지 않는다. **"내 수정이 막았다"고 단정하지 않는다.**

### 🔴 중복 기록 160건 — 실측 (2026-11-07)

같은 포지션이 **두 계통에서 각각 한 번씩** 기록된다.

```
KRW-SOL 2026-04-19T02:01:51  x2
   short_single   closed_timeout   pnl=     +0    ← 구계통이 pnl 없이
   multi          timeout          pnl=   +157    ← 멀티가 실제 pnl로

KRW-ETH 2026-09-17T09:16:34  x3
   multi          reconcile_cleared  pnl=     +0  ← 이건 버그 (지운 기록)
   partial        take_profit_1      pnl=  +2278  ← 정상 (부분청산)
   long_single    ai_signal          pnl=  +4646  ← 정상 (최종청산)
```

중복 의심(symbol+entry_time 동일) **160건**. `closed_*` 접두사 계통이
pnl·exit_price를 안 남기는 쪽이다. 이것이 앞서 발견한 **"SHORT 172건 pnl=0"**
과 **`all_trades` 228 vs `position_history` 398** 의 정체다.

**🔴 내 보고 숫자 정정**

| | 내가 보고한 값 | 정정 (중복 제거) |
|---|---|---|
| SHORT 승률 | 21.4% | **39.3%** |
| LONG 승률 | 15.0% | **42.9%** |
| 손익 합계 | -63,526 / -1,605 | **동일** (중복 쪽 pnl=0이라 영향 없음) |

정정값 39.3%가 `all_trades` 39.5%와 거의 일치한다 → **중복 제거가 옳다는 교차 검증.**
단 **SHORT EV는 여전히 음수(-63,526원)이므로 SHORT 배제 판정은 변하지 않는다.**

**계좌는 안전하다.** 현금과 일치하는 장부는 `all_trades`(228건)이고 그쪽은 정상이다
(500,000 − 60,854 = 439,146). 오염된 것은 **분석용 장부**다.

**현재 활동 여부**: multi 계통 마지막 기록 09-17, short_single 10-07.
SHORT 정지(10/11) 이후 신규 중복은 없다 — **잠복 상태다. SHORT를 켜면 재개된다.**

### 호출부가 4개인 이유 — 측정값 (2026-11-07)

기록 **조립**은 1곳이 됐지만 `append_history()` **호출**은 여전히 4곳이다.
이유: **LONG·SHORT 각각이 포지션을 두 계통에 동시 저장**하고, 각 계통이 자기
`close_position()`과 기록 호출을 갖고 있다.

```
long_position_state.py     784줄   호출부 50곳 / 참조 11파일
short_position_state.py    436줄   호출부 38곳 / 참조 13파일
multi_positions.py         547줄   호출부  3곳 / 참조  9파일
multi_position_helper.py   345줄
──────────────────────────────────
합계                     2,112줄   호출부 88곳
```

**인용했던 2,081줄의 출처가 이것이고, 직접 세어 2,112줄로 확인됐다 — 그 숫자는 맞았다.**
기록 조립(71줄/4곳)과 달리 이건 반나절에 안 된다. 포지션 상태는 곧 돈이다.

### ✅ 기록 조립 **단일화 완료** (2026-11-07) — 4곳 → 1곳

**🔴 내가 틀린 숫자로 미뤘다.** "통합은 2,081줄이라 반나절에 안 끝난다"고 했는데,
그건 **Phase 3(포지션 상태 관리 전체)**이다. 사용자가 요구한 **기록 조립**은 실측
**71줄**이었다 (dict 리터럴 4개: 19+18+16+18줄). 큰 작업에 묶어서 미룬 것이고,
내가 바로 위에 적은 연기 원인 ①을 그대로 반복했다.

사용자 지적: *"왜 아직도 4곳으로 나눠저있니"* → 재측정 후 즉시 통합했다.

```
변경 전   4곳이 각자 dict 조립 (71줄). exit_time·반올림·MFE 계산이 4번 복사됨
변경 후   build_history_record() 1곳. 호출부는 값만 넘긴다
```

`src/state/position_history.py` `build_history_record()`가 책임지는 것:
`exit_time` 생성 / `pnl_pct` 계산 / `mfe_pct` 계산 / `meta`→`entry_rsi`·`entry_rsi_slope`·
`target_tp_pct` 추출 / 반올림 자리수 통일 / **계약 필드를 항상 채움**

| 변경 지점 | |
|---|---|
| `short_position_state.py:285` | 손 조립 19줄 → 호출 14줄. MFE·메타 추출 로직 제거(함수로 이동) |
| `multi_positions.py:340` | 손 조립 18줄 → 호출. `extras={allocation_pct, used_reserve}` |
| `long_position_state.py:295` | 손 조립 16줄 → 호출. `entry_time` 하위호환(`opened_at`)은 호출부 유지 |
| `order_executor.py:470` | 손 조립 18줄 → 호출. `extras={partial: True}` |

**부수 개선**: LONG도 이제 `entry_rsi`·`entry_rsi_slope`·`target_tp_pct`를 남긴다
(같은 함수를 쓰므로 자동. SHORT에만 있던 필드였다).

**테스트 불변식이 더 강해졌다** (167건 → **171건**)

```
변경 전 불변식: "4곳의 dict에 계약 필드가 있나"
변경 후 불변식: "4곳이 조립 함수를 쓰나" + "src/ 어디에도 손 조립이 없나"
                → 조립 지점이 하나면 필드가 갈라질 수 없다
```

**검증 (실행 흔적)**

```
① 변이: long_position_state 를 손 조립으로 되돌림
   → test_write_site_uses_builder 실패 ("build_history_record() 를 쓰지 않는다")
   → test_nobody_hand_builds_history_record 실패 ({'...long_position_state.py': [295]})
   2건이 동시에 잡았다. 원복 후 15건 통과
② 회귀: 전환 전과 같은 시나리오(highest=112M, exit=110M)
   highest_price 112,000,000 / mfe_pct 12.0 / pnl 990.0 / pnl_pct 9.895
   → 전환 전 값과 **네 항목 모두 일치**. extras(allocation_pct·used_reserve)도 보존
③ SHORT 경로: meta{rsi 71.5, slope -0.3, tp 0.03} 주입
   → entry_rsi 71.5 / entry_rsi_slope -0.3 / target_tp_pct 0.03 / mfe_pct 12.0 전부 통과
④ 전체 171건 통과
```

**남은 것**: `append_history()` 자체는 여전히 4곳에서 호출된다(= 어디서 기록하는지는
분산). 하지만 **무엇을 기록하는지는 1곳**이 됐다. 필드 갈라짐은 이것으로 끝난다.

### ✅ 3·4 완료 — 기록 스키마 계약 (2026-11-07)

**테스트 156건 → 167건** (신규 11건, 전체 통과)

| 산출물 | 내용 |
|---|---|
| `src/state/position_history.py` | `REQUIRED_FIELDS`(11) + `ANALYSIS_FIELDS`(2) + `KNOWN_OPTIONAL_FIELDS` + `NO_EXIT_DATA_REASONS` 계약 정의, `validate_history_record()`, `append_history()`가 누락 시 `[POSITION_HISTORY][SCHEMA]` 경고 |
| `src/state/multi_positions.py` | history_record에 `highest_price`·`mfe_pct` (LONG 운영 경로) |
| `src/state/long_position_state.py` | 동일 |
| `src/order_executor.py` | 동일 (부분청산 경로) |
| `tests/test_history_schema.py` | 11건 — AST로 **기록 지점 4곳 전수** 검사 |

**검증 (실행 흔적으로 확인, 코드 읽기 아님)**

```
① 변이 시험 — multi_positions 에서 mfe_pct 를 일부러 제거
   → "src/state/multi_positions.py:349 기록 지점에 계약 필드 누락: ['mfe_pct']"
   파일·줄·필드까지 지목하고 실패했다. 원복 후 11건 통과
② 런타임 — add_position → update_position(highest=112M) → close_position(exit=110M)
   기록된 레코드: highest_price=112,000,000  mfe_pct=12.0  pnl=990  pnl_pct=9.895
   계약 검사 누락 0 (기대 MFE 12.0과 일치)
③ 경고 — 불완전 레코드 투입 시 missing=10개 출력 + 반환 True (**기록을 막지 않는다**)
④ 면제 — reconcile_cleared 는 청산 의존 필드를 요구하지 않아 경고 없음
⑤ 전체 167건 통과
```

**설계 결정 2개**
- **거부하지 않고 경고만 한다.** 기록을 막으면 장부가 더 나빠진다 (북극성: 기록·청산 경로를 막지 않는다)
- **정적 분석(AST)을 주 수단으로 썼다.** 막아야 할 회귀가 "한 곳에만 필드를 추가하고
  나머지를 빼먹는 것"이고, 그건 dict 리터럴을 보면 드러난다. 4계통 런타임을 전부
  주입하는 것보다 확실하고 싸다. `test_write_site_count_unchanged`가 **기록 지점 수를
  고정**해서, 5번째 지점이 조용히 생기는 것도 막는다

**남은 한계 (해결 안 됨 — 숨기지 않는다)**
- 여전히 4곳이 각자 dict를 조립한다. **누락을 조용히 넘기지 않게** 만든 것뿐이다
- 과거 기록은 소급 복원 불가 (당시 런타임 데이터 없음)
- `MAX_HISTORY=500` 롤링 — 현재 398건. **102건 뒤부터 과거가 영구 탈락한다.**
  장부 용도로 상한이 있는 것 자체가 설계 결함이다 (신규 발견, 미처리)

### ⛔ Phase 3 (포지션 4계통 통합) — **5회 연기됨**

```
P2-REFACTOR        "포지션 생성·업데이트·청산은 PositionService 한 곳을 통해서만"
                   → class PositionService 가 존재하지 않음 (미실행)
LEDGER-REPAIR-R01  "Phase 3 복원 경로 단일화 (선택, 위험도 높음)"  → "선택" 분류
CLEANUP-R02-MASTER "Phase 3 포지션 단일화 ⭐"  → X-01·X-03을 여기로 미룸
```

**연기 원인 (2026-11-07 분석)**
1. 통합이 항상 **마지막 Phase**에 배치됨 → 앞 단계에서 새 버그가 나와 거기서 세션 종료
2. 미루는 동안 나오는 버그가 "통합하면 사라질 버그" → 증상을 고치면 긴급도가 **더** 내려감
3. STATUS 상단이 낡아 다음 세션이 **되돌아감**
4. 세션마다 "지금 가장 급한 것"을 새로 판단 → **눈앞의 버그가 항상 이김**

> ⚠️ **2026-11-07 정정**: "Phase 3 = 2,081줄"을 근거로 **기록 조립 통합(71줄)까지
> 같이 미뤘다.** 둘은 다른 작업이다. 기록 조립은 당일 완료했다(위 참조).
> **"통합은 크다"는 주장이 나오면 그 자리에서 줄 수를 세라.** 섞여 있을 수 있다.

**대책**: ① 다음 통합 단위는 **가장 먼저** 배치 ② 이 카운터를 지운다면 완료했을 때만
③ 통합 미완 상태에서 새 전략 작업 금지 (북극성 금지 목록 반영 대기)

**백로그 67행이 이미 답을 적어놨다**: *"통합한 영역(주문 실행)은 버그 0건.
통합 안 한 영역(기록)만 3회 재발"* — 그런데 순서를 바꾸지 않았다.

### 오늘 확인한 운영 상태 (NAS)

```
coinet-phase3   Up (이미지 11-06 22:10)   DRY_RUN=true
  LONG_MAX_POSITIONS=2 ✅   SHORT_ENGINE_ENABLED=false ✅
  LONG_ENTRY_MODE 미설정 → confluence  (momentum 코드는 이미지에 있음)
아카이브 마운트 분리 ✅   phase3/archive · kis-data/archive
NAS git  bd54996 (main보다 2커밋 뒤 — 문서·스크립트뿐, 런타임 영향 0)

계좌  500,000 → 439,146원  -12.17%  (6.5개월, DRY_RUN 모의)
  최고점 500,217원 ← 한 번도 의미있게 플러스였던 적 없음
  MDD -12.21% (실현손익 누적 기준. ending_balance 기준 -68.56%는 허수)
  손실 출처: SHORT -63,526원(97.5%) / LONG -1,605원
  마지막 거래 10-21 → 이후 0건 (SHORT 정지 + LONG 월 1.2건)
```

**LONG 실질 거래는 20건이 아니라 7건** (13건은 `reconcile_cleared` pnl=0).
`reconcile_cleared` 마지막은 **09-17**, 이후 0건 — 단 **10/5 수정보다 앞서 멈췄으므로
그 수정이 원인이라고 단정할 수 없다.**

### AI 청산 — 유지 근거가 소멸했다

[AB-TEST-ENTRY-GATE](work_order/AB-TEST-ENTRY-GATE.md)는 AI 제거를 **SHORT에 한정**했고,
LONG 청산 AI는 *"측정된 적이 없고 10-03 실적이 트레일링보다 좋았다"*는 이유로 남겼다.

```
LONG ai_signal 청산 실측
  10-03 ETH  +4,646원  +8.94%   ← 판정 당시 유일한 근거
  10-08 ETH  -5,464원  -4.08%
  10-16 BTC    -759원  -1.43%
  10-21 BTC  -1,171원  -0.89%
  ──────────────────────────
  합계       -2,748원   1승 3패
```

⚠️ 4건은 극소 표본이다. **"AI 청산이 나쁘다"가 아니라 "유지 근거가 사라졌다"**가 정확하다.
또한 백테스트 S3에는 AI 청산이 **없었다** (`trail_stop` 평균 +20.6% / `max_hold` +23.0%가
수익원). AI가 conf 60에서 끊으면 **S3의 수익원인 꼬리가 잘린다** → 전진 검증이 오염된다.

### 기록 결측 실측 (복원 불가)

```
SHORT 172건  pnl = 0      청산사유는 실제 청산 (closed_stop_loss 56건 포함)
                          closed_* 접두사 계통(157건)이 pnl·exit_price를 안 남김
      159건  mfe_pct·highest_price·entry_rsi_slope 키 자체가 없음
      378건  entry_rsi_slope 실값 0건 (선언만 있고 안 채워짐)
LONG   20건  mfe_pct·highest_price 키 자체가 없음
all_trades 228건  vs  position_history 398건
```

현금은 `all_trades`와 정확히 일치한다 (500,000 − 60,854 = 439,146) → **불변식 A 성립.**
과거 기록은 당시 런타임 데이터가 없어 **소급 복원 불가.** 앞으로만 막을 수 있다.

### 별건 (미처리)

- 🔐 `.env.bak_20261011_prereorg`가 git에 추적되어 **origin/main까지 푸시됨**.
  `.gitignore`는 `.env`만 막고 `.env.bak*`은 안 막는다. 저장소는 PRIVATE. 내용 미확인
- 🔐 2026-11-07 세션에서 `printenv` 필터가 넓어 **API 키 3개가 출력됨** → 교체 검토 권고
- `/volume2/.../coinet-phase3/.env` (5월 잔재)에 `SHORT_ENGINE_ENABLED=true`.
  현재 미사용이나 실수로 `--env-file` 지정하면 SHORT가 되살아난다
- "Phase 3"이 **전략용(Phase 3B/3C)과 정리용(CLEANUP Phase 3)** 두 가지로 쓰여 혼동

---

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

### 🔴 시드 500만원 복리 시뮬레이션 — **MA200 권고를 철회한다**

앞서 "진입당 손익"으로 MA200을 권고했는데, **시드를 넣고 복리로 돌리니 결론이
반대로 나왔다.** `LONG_MAX_POSITIONS=1`을 지키고 전액 투입, 시드 500만원:

| | MA50 | MA100 | MA200 | 단순보유 |
|---|---|---|---|---|
| **코인** BTC·ETH 9.0년 | −4.9% (16진입) | **−4.6%** (30) | **−9.0%** (41) | **+1,732.8%** |
| 코인 MDD | −50.6% | −37.0% | −55.8% | — |
| **주식** 89종목 12.4년 | −8.7% (97진입) | **+144.3%** (116) | +28.2% (116) | **+160.3%** |
| 주식 MDD | −66.4% | −54.0% | −76.8% | — |

- **코인은 MA 무엇이든 음수**이고 단순보유에 완패한다
- 주식은 MA100이 최선(+144%, 연 +7.5%)이나 **단순보유(+160%)에 미달**
- **MDD −37~77%** — 북극성 기준(15%)을 크게 위반
- **MA200은 코인에서 최악**(−9.0%)이다. 제 앞선 권고와 반대다

### 왜 결론이 뒤집혔나 — "진입당 손익"은 전략 판정 지표가 아니다
진입당 손익은 각 청산의 손익률을 **단순 평균**한다. 그래서 자본이 커진 뒤의
큰 손실을 작은 자본에서의 이익과 **동등하게 센다.** 복리에서는 치명적이다.
> 실례: 코인 MA200에서 2019-07-11 진입 6,756,887원 → −15.34%로 −1,036,574원.
> 자본이 불어난 상태의 한 번 손절이 그 전 이익 여러 건을 지웠다.

### 공통 구조 — 손절 1종이 익절 4종을 삼킨다
```
코인 MA200 (63 청산)          주식 MA200 (158 청산)
  take_profit_3  +5,507,648     take_profit_3  +6,623,475
  take_profit_1  +2,366,509     max_hold       +4,647,255
  take_profit_2  +2,284,283     take_profit_1  +4,248,924
  max_hold         +402,647     take_profit_2  +2,918,674
  stop_loss     -11,016,135 ←   stop_loss     -17,044,232 ←
  ───────────────────────       ───────────────────────
  합계             -455,048     합계          +1,410,078
```
`LONG_SL_PCT=0.05`인데 **실제 손절 평균은 −8.05%(코인) / −6.72%(주식)** 다.
일봉 종가 판정이라 갭을 못 막는다 (코인은 하루 15% 하락이 흔하다).

### 진입 조건 자체의 문제 — "눌림목"이 아니었다
```
코인 MA200 진입 41회:  RSI 중앙 40.3  BB하단 +0.80%  MA이격 중앙 +14.8% (최대 +83.4%)
```
**MA200 위로 83% 떠 있는데 BB하단에 닿은 것은 "눌림목"이 아니라 급등 후 조정**이다.
그게 손절로 이어진다. 사용자 가설(*"꾸준히 우상향하는 것이 눌렸을 때"*)과 다르다.

### 그리고 현재 주문 크기로는 아무 일도 안 일어난다
`LONG_ORDER_KRW=10000` 고정으로 시드 500만원에 9년을 돌리면:
```
MA50  5,001,330원 (+0.0%)      MA200  5,002,615원 (+0.1%)
```
**9년에 2,615원.** 주문이 시드의 0.2%라 MA를 무엇으로 바꿔도 계좌가 움직이지 않는다.

### 결론
**MA 기간 선택 문제가 아니다.** LONG 전략은 어느 MA에서도 단순보유에 열위이고
MDD가 북극성을 크게 위반한다. `LONG_MA_PERIOD`를 바꾸는 것은 **우선순위가 아니다**.

### "단순보유를 넘는 설정이 아예 없나" — 코인은 없고, 주식은 하나 있다

MA(50/100/200) × 손절(5%/10%/15%/OFF) 전수 스윕. 시드 500만, 동시 1포지션.

**코인 — 20개 조합 전부 열위**

| 유니버스 | 최선 | 최악 | 체류율 | 단순보유 |
|---|---|---|---|---|
| BTC·ETH 2종 (9.0년) | −4.6% | −61.3% | 9~35% | **+1,732.8%** |
| + 알트 10종 = 12종 | −40.1% | −92.0% | 35~57% | +719.2% |

- 손절을 넓히면 **더 나빠진다** (MA50: 5%→−4.9%, 15%→−61.3%). 코인은 큰 하락을 그대로 먹는다
- **체류율 가설 기각**: 종목을 2→12개로 늘려 체류율을 35~57%로 올렸으나 수익률은 −40~92%로 **악화**.
  알트를 추가하면 체류는 늘지만 **알트가 녹는다** — SHORT에서 본 것과 같다 (알트엔 바닥이 없다)

**주식 — `MA200 + 손절 10%` 하나가 살아남았다**

| 구간 | 전략 | 단순보유 | MDD |
|---|---|---|---|
| 전체 12.4년 | **+516.4%** (연 +15.9%) | +160.3% | −67.8% |
| A 2014-01~2020-06 | +53.8% (연 +7.3%) | +13.7% | −53.5% |
| B 2019-09~2026-10 | +338.8% (연 +23.2%) | +206.3% | −59.6% |

**표본 외 검증을 통과한 유일한 조합이다.** 다른 우위 조합은 뒤집혔다:
`MA100+OFF`는 A에서 +108.9%(우위)였으나 B에서 +135.3% vs 단순보유 +206.3%로 **열위**.
`MA100+10%`도 A 우위 → B 열위. → **과최적화였다.**

> ⚠️ 비단조성이 경고 신호였다: MA200에서 손절 5%→+28%, 10%→+516%, 15%→+146%, OFF→−5.9%.
> 2.5%p 차이로 3.5배 변하는 것은 신호가 아니라 노이즈일 수 있다. 그래서 구간을 쪼갰다.

### 🔴 그러나 북극성에는 쓸 수 없다
살아남은 `MA200+SL10%`도 **MDD −53~68%** 다. 북극성 기준(15%)의 **4배**다.
**"단순보유를 이긴다"와 "안 녹는다"는 다른 문제다.** 사용자 목표는 후자다.

### 그리고 아이러니
**지금 LONG이 돌고 있는 코인(BTC·ETH)에는 이길 설정이 없고, 있는 쪽은 주식이다.**
그런데 KIS 주식 트랙은 HOLD 상태다 (정수 주식 30종목 분산 실행 불가).
단 그 HOLD 판정은 "30종목 분산" 전제였고, 여기서 우위가 난 건 **동시 1포지션**이다.

### 🔵 분할매수(DCA) 검증 (2026-10-25) — 설계는 3분할인데 운영은 꺼져 있다

**발견**: `long_track.py:181-187`에 3분할 매수가 **구현돼 있다**
(40%/30%/30%, 진입가 −2%/−4%에서 추가, 중단조건 4가지). 그런데:
```
코드가 읽는 키   LONG_DCA_ENABLED   (기본값 false)
  .env          ❌ 없음  /  컨테이너 ❌ 미설정   → **꺼져 있다**
.env에 있는 키   DCA_ENABLED=false  → 코드가 안 읽는다. **아무 효과 없음**
```
접두사 하나 차이다. 10/11에 `.env` [10] 섹션으로 격리하며 "미구현"이라 적었는데
**기능은 구현돼 있고 키 이름이 틀린 것**이었다. 정정한다.

**백테스트 (DCA 3분할 + 중단조건 3가지 재현, AI중단은 재현 불가라 제외)**

| | 전액 투입 | | 주문 250만(50%) | |
|---|---|---|---|---|
| 주식 MA100+SL10% | off **+290.6%** / MDD −52.3% | ON +257.3% / −42.3% | off +89.0% / **−21.4%** | ON +77.3% / −21.1% |
| 주식 MA100+SL5% | off +144.3% / −54.0% | ON +71.4% / **−35.5%** | | |
| 코인 MA200+SL5% | off −9.2% / −55.8% | ON −9.8% / **−29.6%** ✅ | | |

1. **DCA는 MDD를 확실히 낮춘다** (전액 투입 시 −54%→−35.5%, −55.8%→−29.6%). 수익률은 조금 낮아진다
2. **그러나 포지션 크기가 더 강한 레버다.** 주문을 50%로 줄이면 MDD가 −21%로 떨어지고,
   그 상태에서 DCA를 켜도 −21.4%→−21.1%로 거의 차이가 없다
3. 🔴 **`MA200+SL10%`(+516.4%)가 DCA를 켜자 −17.2%로 붕괴했다.**
   메커니즘을 조금 바꿨을 뿐인데 결과가 뒤집힌다 → **그건 신호가 아니라 노이즈였다.**
   10/11에 "표본 외 검증을 통과한 유일한 조합"이라 했으나 **강건하지 않다.**
   상대적으로 `MA100+SL10%`는 +290.6%→+257.3%로 버틴다

**단순보유 MDD도 처음 쟀다 — 코인 −90.7% / 주식 −37.2%.**
전략의 MDD −30~55%는 "나쁘다"가 아니라 **단순보유보다는 낫다**. 다만 수익이 안 난다.

### 한계
- 수수료·슬리피지 미반영 (반영하면 더 나빠진다)
- 체결가=당일 종가 / AI청산 제외 / 일봉 종가 판정이라 실거래보다 보수적
- 상폐 종목은 마지막 종가로 강제 청산 처리 (현실은 정리매매)
- 주식 구간 B는 43종목만 남아 생존편향이 일부 재유입된다

## 🔵 전략 5종 라운드 1 (2026-10-25) — 사용자 가설이 최상위 2개였다

데이터: 코인 294종목 + 주식 2,709종목 수집 완료, NAS 백업(md5 일치).
**봉인 분할 생성** — 주식 VAL 1,352 / 🔒HOLD 1,351, 코인 VAL 153 / 🔒HOLD 129.
🔒봉인은 아직 **열지 않았다**.

### 🔴 먼저 — 백테스트를 거짓말하게 만들던 결함 2개를 고쳤다

**① 거래정지 종목을 사고 있었다**
```
093230  2024-03~2025-08 18개월간 주가 1,392원에 고정 (거래정지)
        가격이 멈추니 MA200이 따라 내려와 1,391에 수렴
        close 1,392 > MA200 1,391  → "상향돌파" 신호 (1원 차이)
        2025-09 거래재개 33원 (-97.6%)  → 단일 거래로 전략 MDD -80.8%
```
**현실에서는 거래정지 종목을 살 수 없다.** 존재할 수 없는 거래였다.
→ `tradable` 필터 추가(20일간 거래량 0 또는 가격 무변동이면 진입 금지).
   S2 수익률이 −62.1% → −10.7%로 바뀌었다.

**② `LONG_MAX_POSITIONS=1`이 전략을 죽이고 있었다 — 이번 라운드 최대 발견**

| S1_이격상한 | 동시보유 1 | 3 | 5 | 10 |
|---|---|---|---|---|
| 수익률 | **−10.7%** | **+57.5%** | +49.4% | +25.1% |
| MDD | **−47.8%** | **−20.8%** | −21.2% | −13.5% |

1→3개로 늘리자 **수익과 MDD가 동시에** 개선됐다. 진입 규칙을 바꾼 게 아니다.
단순보유는 78종목 분산인데 전략은 1종목 집중이었다 — 애초에 불공정한 싸움이었다.

### 전략 5종 결과 (주식 DEV 78종목, 상폐 포함, 동시보유 5)

| 전략 | 근거 | 수익률 | 연환산 | MDD | 수익/MDD | 판정 |
|---|---|---|---|---|---|---|
| S3_모멘텀 | **사용자 가설**(거래량+상승추세) | +148.4% | +7.6% | −28.5% | **0.268** | ✅합격 |
| S4_우량눌림 | **사용자 가설**(우량주 눌림목) | +72.0% | +4.5% | −14.1% | **0.319** | △수익부족 |
| S1_이격상한 | 진입이 "급등 후 조정"이던 결함 | +49.4% | +3.3% | −21.2% | 0.156 | △수익부족 |
| S5_변동성타게팅 | MDD는 크기가 정한다 | +20.9% | +1.6% | −44.0% | 0.035 | ❌ |
| S2_추세추종 | 기준선 | +10.6% | +0.8% | −45.1% | 0.018 | ❌ |
| *단순보유* | — | *+160.3%* | *+8.1%* | *−37.2%* | *0.216* | — |

**사용자가 말한 두 가설이 1·2위다.** 내가 결함에서 뽑은 S1보다 높다.

### VAL 검증 — S4는 무너지고 S3는 살아남았다

| | DEV 주식 | VAL 주식(1,352, 미열람) | 판정 |
|---|---|---|---|
| S4_우량눌림 80%/8 | +97.0% / MDD −19.1% / 0.295 | **+9.4% / −42.9% / 0.012** | ❌ 과최적화 |
| S3_모멘텀 50%/8 | +187.5% / −26.4% / 0.338 | **+258.0% / −34.8% / 0.227** | ✅ 생존 |

### S3 — 네 데이터셋 전부에서 단순보유를 이긴다

| | 주식 DEV 78 | 주식 VAL 1,352 | 코인 DEV 12 | 코인 VAL 106 |
|---|---|---|---|---|
| S3 수익률 | +187.5% | +258.0% | +422.0% | +92.8% |
| S3 MDD | −26.4% | −34.8% | **−12.1%** | −54.8% |
| **S3 수익/MDD** | **0.338** | **0.227** | **1.663** | **0.137** |
| 단순보유 수익/MDD | 0.216 | 0.058 | 0.271 | −0.113 |

⚠️ **코인 VAL(알트 106종) 단순보유는 −65.2%, MDD −97.6%다.** 알트는 대부분
0으로 간다 — SHORT에서 본 "알트엔 바닥이 없다"가 여기서도 확인됐다.
S3는 그 −65.2%를 +92.8%로 바꾼다.

### ✅ 적용 — `LONG_MAX_POSITIONS` 1 → 2 (2026-10-25)

**적용 전 전제를 다시 쟀다.** 백테스트의 "1→3슬롯에 +57.5%"는 **총 노출을
고정하고 쪼갰을 때**의 값이다. 운영은 주문이 **고정액**(`LONG_ORDER_KRW=10000`)이라
슬롯을 늘리면 노출이 **늘어난다** — 전제가 다르다. 운영 조건 그대로 모델링:

```
실제 계좌 439,146원 · BTC·ETH 2종목 · 9년
  주문 10,000원 × 1슬롯 = 노출 2.3%   수익 −0.51%   MDD −1.23%
  주문 10,000원 × 2슬롯 = 노출 4.6%   수익 +0.45%   MDD −1.27%   ← 적용
  주문 100,000원 × 2슬롯 = 노출 45.5%  수익 +4.54%   MDD −12.56%  (미적용)
```

→ **부호는 뒤집히지만(−0.51% → +0.45%) 크기가 9년에 1%p다.** MDD는 사실상 불변이라
적용 비용이 0이어서 넣었다. 하지만 **이걸로 계좌가 움직이지는 않는다.**

🔴 **진짜 원인은 `LONG_ORDER_KRW=10,000`이 계좌의 2.3%라는 것이다.**
2배로 늘려도 4.6%다. 노출을 키우면 효과가 커지지만(100,000원×2 → +4.54%/MDD −12.6%),
**전략에 확신이 없는 상태에서 노출을 10배로 키우는 것은 순서가 거꾸로다.** 보류한다.

적용: NAS `.env` `LONG_MAX_POSITIONS=2` + 컨테이너 재생성.
확인: `printenv LONG_MAX_POSITIONS`=2, SHORT=false 유지, 불변식 A통과·C drift 0.
백업 `.env.bak_20261025_maxpos`.

### S3 검증 완료 (2026-10-25) — B-2 실패, 그런데 문제 전제가 틀렸다

**B-2(변동성 타게팅) 결과: 실패.** 고정비중보다 낫지 않다.
```
S3V 목표0.013   주식 -17.5%/+5.4%   코인 -7.3%/+12.1%   편차 10.2%p
S3  고정 25%    주식 -14.1%/+4.5%   코인 -6.2%/+10.0%   편차  7.9%p  ← 고정이 낫다
```
⚠️ 첫 시도는 범위를 잘못 잡아 무의미했다 — 목표변동성 0.015~0.04는 전부
`max_pct` 상한에 걸리는 구간이라(87~97%) 타게팅이 **개입조차 못 했다**.
올바른 범위(0.003~0.013)로 다시 돌려 위 결론을 얻었다.

🔴 **그리고 "MDD 편차"라는 문제 설정 자체가 틀렸다.**
편차는 전략 결함이 아니라 **내가 50% 비중으로 테스트했기 때문**이었다.
MDD는 비중에 거의 비례하므로, 비중을 낮추면 함께 내려간다.
그리고 **실제 운영은 이미 21~24%** 다 (거래 226건 실측).

### VAL 최종 (3회차, 마지막) — S3 고정 25% = 운영 실측 비중

| | 진입 | 수익률 | 연환산 | MDD | 수익/MDD | 판정 |
|---|---|---|---|---|---|---|
| **주식 VAL** 1,352종 | 2,644 | +101.0% | +4.2% | **−18.6%** | **0.229** | ✅선호 / 수익 4.2% |
| *단순보유* | — | *+73.6%* | *+3.3%* | *−57.6%* | *0.058* | |
| **코인 VAL** 106종 | 1,230 | +52.1% | +4.7% | **−31.8%** | **0.149** | 합격선 턱걸이 |
| *단순보유* | — | *−65.2%* | *−11.0%* | *−97.6%* | *−0.113* | |

- **위험조정으로는 단순보유를 압도한다** — 주식 4배(0.229 vs 0.058),
  코인은 단순보유가 돈을 잃으므로 비교 자체가 안 된다
- **MDD는 목표권에 들어왔다** (주식 18.6% 선호, 코인 31.8% 턱걸이)
- **연환산 4.2~4.7%** — 내가 제안했던 5% 기준엔 못 미치나,
  사용자 목표(*"예·적금보다 조금 더"*, 예금 ~3%)는 충족한다

### 판정: 봉인을 열 조건이 충족됐다
- 후보가 **1개**로 좁혀졌다 (S4 탈락, S1·S2·S5 기준 미달, S3V 실패)
- VAL 3회 사용 완료 — **더 쓰면 VAL이 오염된다**
- 개선 시도(B-2)가 실패했으므로 **더 손대면 과최적화**다
→ 다음은 🔒봉인 1회. 설정은 **S3 고정 25% / 8슬롯**으로 고정한다

### 남은 문제와 다음
- **MDD가 유니버스에 따라 −12%~−55%로 흔들린다.** 주식 VAL −34.8%, 코인 VAL −54.8%는
  기준(30%) 초과다. 포지션 크기로 낮출 수 있으나(코인 30%/8 → MDD −37.0%)
  **크기를 VAL에서 맞추면 VAL이 오염된다**
- 🔒 **봉인은 아직 안 열었다.** S3 하나로 좁혀졌으니 열 조건은 충족된다
- S4는 탈락. S1/S2/S5는 기준 미달

## 🔵 데이터 자산 · 봉인 체계 (2026-10-25 재정비)

### 보유 데이터
| | 종목 | 기간 | 생존편향 | 용도 |
|---|---|---|---|---|
| 한국 상폐포함 | **91** (81종이 상폐) | 2014-06~ | **없음** | **절대 성능 판정** |
| 한국 주식 | 2,709 | 12.2년 (fdr 3,000행 캡) | 있음 | 강건성 · 봉인 |
| 코인 | 294 | 2017-09~ | 있음 | 강건성 · 봉인 |
| 미국 주식 | 2,572 | 1980~ (최장 45년) | 있음 | **개발 · 강건성** |

### 봉인 방식을 바꿨다 — "안 보겠다"가 아니라 "받지 않는다"
```
이전    전부 받아두고 split.json + 가드로 막는다   → 약속에 의존
이후    필요한 만큼만 받고 **나머지는 받지 않는다** → 물리적으로 볼 수 없다
```
사용자 제안. 실제로 10/25에 내가 코인 봉인의 유동성·상장일을 무심코 계산했다
(성적은 아니지만 범위 정의에 썼다). **안 받은 데이터는 그런 실수가 불가능하다.**

```
미국   DEV 1,549  /  VAL 1,023  /  🔒봉인풀 3,949종 **미수집**
       → 라운드마다 500종씩 받아 쓰면 7~8라운드
한국   DEV 6(+상폐91)  /  VAL 1,352  /  🔒HOLD 1,351   (이미 받아둠)
코인   DEV 12  /  VAL 153  /  🔒HOLD 129               (이미 받아둠)
```

### 🔴 상장폐지 데이터 — 무료로는 불가 (4개 경로 전수 실패)
`yfinance`(리먼·엔론·SVB·BBBY·위워크 전부 0행) / `Stooq`(JS 차단) /
`pykrx`(과거 목록 실패) / `KRX 직접`(HTTP 400).
유료 Sharadar $9/월(21,000종·1997~·상폐 15,000 포함)은 싸지만
**해지 후 30일 내 전량 삭제 의무**라 "한 달 받고 영구 보관"은 약관 위반이다.
→ 당분간 무료로 간다. **실전 전환 직전 최종 검증 때** 구독을 검토한다.

⚠️ 그래서 미국·한국 2,709종·코인은 **절대 수익률을 믿으면 안 된다.**
망한 종목이 빠져 단순보유가 실제보다 좋아 보인다. 다만 전략과 벤치마크가
같은 편향을 공유하므로 **상대 비교와 봉인 용도로는 유효**하다.

### 다른 시장은 포기
일본·홍콩·독일·영국은 가격은 받히나 **종목 목록이 지수 구성종목(40~100종)뿐**이다.
표본이 작고 그 자체가 생존편향이라 봉인으로 못 쓴다.

## 🔒 봉인 개봉 결과 (2026-10-25) — 주식 실패 / 코인은 "판정 불가"

| 컷 | 종목 | 연환산 | MDD | 수익/MDD | 단순보유 | |
|---|---|---|---|---|---|---|
| ① 주식 | 1,351 | **−1.65%** | −37.0% | −0.045 | 연 +3.99% / 0.077 | ❌ |
| ② 코인 전체 | 63 | +8.27% | −29.5% | 0.281 | 연 −13.17% / −0.134 | △ |
| ③ 코인 유동성상위 | 26 | +5.79% | **−14.4%** | 0.403 | 연 −11.89% / −0.120 | △ |

**주식은 버렸다.** VAL(+4.2%/0.229)에서 봉인(−1.65%/−0.045)으로 뒤집혔다.
손절 1,023건 −15,538,900원이 익절 합을 삼켰다. 고치지 않는다.

### 🔴 코인 ✅합격 판정을 철회한다 — 상위 10건이 전부였다
```
코인 전체 856거래 순손익 +5,321,518원
  상위 10건 빼면  →  −1,470,024원   🔴 적자전환
코인 상위 334거래 순손익 +3,351,748원
  상위 10건 빼면  →    −475,212원   🔴 적자전환
```
표본이 856건이어도 **실질 표본은 10건**이다. 운인지 구조인지 이 데이터로는
구분되지 않는다. 정확한 표현은 *"봉인 구간에서 플러스였다. 재현될지는 모른다."*

### 왜 코인만 되는가 — 원인은 "꼬리 크기"다 (추세 아님)
내가 커밋에 "코인은 추세적이라서"라고 적었는데 **틀렸다.** 실측:
```
자기상관     주식 +0.0081 / 코인 +0.0069   ← 거의 같다. 오히려 코인이 낮다
손절vs익절   주식 45.3/49.1 / 코인 50.4/49.1 ← 거의 같다
신호후 20일 상위10%   주식 +21.6% / 코인 +62.1%   ← **3배. 여기가 차이**
신호후 20일 중앙값    주식 −2.08% / 코인 −2.81%   ← 둘 다 마이너스
```
**S3는 "작게 여러 번 잃고 가끔 크게 번다"는 구조**라, 상위 10% 거래가
+40% 이상 갈 수 있는 시장에서만 성립한다. 이것을 **꼬리 조건**이라 부른다.

상세: `docs/holdout/20261025_S3_result.md`, `20261025_why_coin_not_stock.md`

## ✅ 꼬리 조건 측정 완료 (2026-11-06) — S3는 코인 전용이다

봉인을 쓰지 않고 측정했다. 신호 후 20일 수익률 분포만 본다(전략 성적 아님).

| 시장 | 종목 | 신호 | 중앙20일 | **상위10%** | 판정 |
|---|---|---|---|---|---|
| 미국 DEV | 1,436 | 144,210 | +0.19% | **+14.14%** | ❌ 미달 |
| 한국주식 DEV | 78 | 3,042 | −0.77% | **+20.29%** | ❌ 미달 |
| 코인 DEV(메이저) | 12 | 901 | +2.64% | **+60.83%** | ✅ 충족 |

**대조군이 봉인 실측과 일치한다** (한국 20.29 vs 21.6 / 코인 60.83 vs 62.1)
→ 측정을 신뢰할 수 있다.

🔴 **미국이 한국보다 낮다** (14.14% vs 20.29%). 미국이 더 좋을 거라 예상했는데
반대였다. 큰 시장일수록 개별 종목이 덜 폭등하는 것으로 보인다.

```
보유기간별 상위10%        5일      10일     20일     40일
  미국                 +7.05%   +9.90%  +14.14%  +20.59%
  한국주식            +10.75%  +14.90%  +20.29%  +28.77%
  코인                +23.30%  +38.07%  +60.83%  +73.74%   ← 5일에 미국 40일치
```

### 결론 — S3 적용 범위가 확정됐다
```
✅ 코인(메이저)   조건 충족
❌ 한국 주식      봉인으로 확인 (연 -1.65%)
❌ 미국 주식      이번 측정으로 확인 — **봉인을 쓰지 않고 걸러냈다**
```
→ 미국 봉인풀 3,949종은 **쓸 이유가 없어졌다.** 자원 보존.
→ 주식 트랙에 S3를 올리지 않는다. 주식은 별도 전략이 필요하다.

상세: `docs/holdout/20261106_tail_condition.md`

## ✅ KIS ↔ 코인 아카이브 분리 완료 (2026-11-06)

**문제**: 두 컨테이너가 같은 디렉터리를 마운트해 **장부를 공유**하고 있었다.
```
coinet-phase3  /volume2/.../coinet-phase3/archive → /app/archive
coinet-kis     /volume2/.../coinet-phase3/archive → /app/archive   ← 같은 곳
```
실제 혼입: `position_history.json`에 `KIS_LONG` 1건(069500, 07-15, +98,721원).
지금은 불변식 C가 `LONG/SHORT`만 세서(`invariants.py:237`) 무해했으나,
**KIS 실전 전환 시 건수 대조가 어긋나 MAJOR → 신규진입 차단**으로 이어진다.
(10/25 테스트 오염으로 겪은 것과 같은 증상)

**조치** — 코드 변경 0. 마운트 경로만 바꿨다.
```
① 공유 장부 백업            *.bak_kissep_20261106_2216
② KIS 전용 아카이브 생성     /volume2/.../coinet-kis-data/archive/{state,db,logs,reports}
③ 상태 파일 복사            kis_token / kis_holidays_cache / kis_long_positions
                           (원본도 남김 — 롤백용)
④ 장부 분리                코인 398건 {SHORT 378, LONG 20} / KIS 1건 {KIS_LONG 1}
⑤ 컨테이너 재생성           scripts/kis_recreate.sh
```
**검증**: KIS 기동 정상(Traceback 0, 토큰 재인증 불필요) / 코인 불변식 A통과·C drift 0 /
양쪽 장부 혼입 0.

⚠️ `docker rm -f`는 승인 장치에 막혀 사용자가 직접 실행했다.
되돌리려면 `kis_recreate.sh`에서 마운트를 `coinet-phase3/archive`로 되돌리면 된다.

### 분리 현황
| | 분리됨 |
|---|---|
| 컨테이너·이미지·진입점 | ✅ `coinet-phase3`(main.py) / `coinet-kis`(main_kis.py) |
| 설정 | ✅ `.env` / `.env.kis` |
| 전략 로직 | ✅ 파일 자체가 다름 |
| 상태 파일 | ✅ 접두사 구분 + 이제 경로도 분리 |
| **장부(db)** | ✅ **이번에 분리** |

## 🔜 다음 세션 할 일

1. **S3 전진 검증 — 코인만 DRY_RUN에 올린다** (주식은 적용 대상 아님)
   현재 운영은 여전히 POST-7이다. S3는 올라가 있지 않다.
   이게 운(A)과 구조(B)를 가를 **유일한 방법**이다.
   ⚠️ 봉인 9년에 큰 거래가 10건 = 연 1건꼴. 6개월에 0건이어도 결론이 안 난다.
   볼 것: 단순 플러스가 아니라 **+40% 이상 거래가 주기적으로 나오는가**
2. **꼬리 조건 확인 — 미국 DEV 1,549종** (봉인 불필요, 빠름)
   신호 후 20일 상위10%가 +40%를 넘는지 보면 S3 적용 가능성을 바로 안다
3. 미국 봉인풀 3,949종은 **미수집 상태 유지**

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

> **2026-11-07 갱신.** 아래 1~5는 **상단 "🔴 진행 중"과 같은 목록**이다. 둘을 함께 고친다.
> 전략 연구 재개 여부: 10/25~11/06에 실제로 전략 연구(S3·봉인·꼬리조건)가 진행됐다.
> 9/6 "전략 연구 전면 중단"과 형식상 어긋나나, 사용자 승인하에 진행된 것으로 확인됨(11/07).

**현재 갈래는 "기록 스키마 수정 → momentum 전진 검증 착수" 하나다.**

**🔴 0. 유출 대응 4건** (위 "보안 — 미처리" 참조). 키 재발급은 사장님 손이고,
   `.env.bak` 제거·비밀스캔 켜기는 내가 할 수 있다. 이력 정리는 되돌릴 수 없어 상의 후.

1. [x] STATUS 상단 갱신 ✅ (11/07)
2. [~] 작업명세서 — 사용자 지시로 생략 (11/07)
3. [x] **스키마 계약 + 검증 + 4곳 전수 테스트** ✅ (11/07, 167건 통과)
4. [x] **기록 지점 3곳에 `highest_price`·`mfe_pct` 추가** ✅ (11/07)
5. [ ] **← 여기부터** NAS `.env`(`/volume2/data1/my_project/coinet/.env`)
       `LONG_ENTRY_MODE=momentum` 추가 + AI 청산 차단 → 컨테이너 재생성
       재생성 방식: `stop` → `rename`(백업) → `run` (롤백 1줄, `rm -f` 회피)
       스펙: IMAGE=`coinet-phase3` NETWORK=host RESTART=unless-stopped
             BIND=`/volume2/data1/my_project/coinet-phase3/archive:/app/archive`
             CMD=`bash -lc "while true; do cd /app && python main.py --loop --symbol KRW-BTC; sleep 5; done"`

**순서를 지킨다.** 5를 먼저 하면 "매수는 되는데 꼬리를 못 재는" 거래가 또 쌓인다.

### 하지 않기로 한 것 (이번 세션)

- ⛔ **Phase 3 전체 통합(2,081줄)을 약속하지 않는다** — 4~5회 약속하고 미실행.
  반나절에 안 끝나고, 안 끝나면 6번째가 된다. 상단 "⛔ Phase 3" 카운터만 유지
- ⛔ 과거 기록 소급 복원 — 런타임 데이터가 없어 **불가**
- ⛔ 전략 파라미터 변경 — momentum은 **스위치만** 켠다 (코드는 11/06에 이미 커밋됨)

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
