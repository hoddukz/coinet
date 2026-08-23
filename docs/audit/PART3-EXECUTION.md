<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/audit/PART3-EXECUTION.md -->

# [3] 실행 파트 현황 감사

- **감사일**: 2026-08-23
- **대상 커밋**: `137c2da` (main, working tree clean)
- **성격**: 읽기 전용 현황 기록. 개선안·리팩토링 방안은 의도적으로 쓰지 않는다.
- **대상**: `src/trader.py` (1,078줄), `src/order_executor.py` (578줄), `src/price_watcher.py` (120줄)
- **경계 확인만**: `src/cycle/long_cycle.py`, `src/cycle/short_cycle.py`, `main.py`의 호출부
- **표기 규칙**: 사실은 파일:라인 근거와 함께 기술. 코드로 확인되지 않은 것은 `추정:` 접두사를 붙인다.
- **배경 문서**: `docs/work_order/CLEANUP-R02-BACKLOG.md`, `docs/audit/PART4-RECORD.md`
- **범위 밖**: `src/adapters/kis/` — main 브랜치에 소스가 없다. `git ls-files src/adapters` 결과 0건이며 디렉토리에는 `__pycache__`만 남아 있다. 소스는 `kis/adapter-skeleton` 브랜치에만 존재. 존재 사실만 기록하고 다루지 않는다.

---

## 0. 요약

| 항목 | 수치 |
|---|---|
| 암묵적 가정 (전체) | **44개** (E01–E44) |
| `execute_buy()` 호출부 | **4곳** (전부 `src/cycle/`) |
| `execute_sell()` 호출부 | **5곳** (`src/cycle/` 3 + `main.py` 1 + `price_watcher.py` 1) |
| `Trader` 인스턴스 생성 지점 | **7곳** — 사이클마다 최소 2개가 새로 생성됨 |
| DRY_RUN / LIVE 동작이 갈리는 지점 | **16개** |
| 메인 스레드 ↔ 워처 스레드 공유 상태 | **10종** (락 있는 것 1종) |
| 새로 발견한 위험 지점 | **11건** (X-01 ~ X-11) |
| 데드 코드 / 도달 불가 경로 | **5건** |

**핵심 관찰 두 가지.**
1. 배경 문서의 "[3]은 P2-REFACTOR 이후 버그 0건"은 **주문 실행 자체(`trader` 호출 + 결과 판정)에 한해 사실**이다. 그러나 `order_executor.py`가 커밋 이력에서 받은 수정 5건은 전부 `_cleanup_*` — 즉 **[4] 기록의 책임이 [3]의 파일 안에 들어와 있는 부분**에서 났다 (§3.3).
2. `set_closing()` 기반 상호배제는 **단방향**이다. PriceWatcher는 반환값을 검사하지만(`price_watcher.py:101`) 메인 사이클은 검사하지 않는다(`short_cycle.py:238`). 그리고 `check_exit()`가 부수효과로 status를 `OPEN`으로 되돌린다 (§4.3, X-01).

---

## 1. 모듈별 현황

### 1.1 `src/trader.py` (1,078줄)

#### 책임
- 업비트 REST 주문 실행 단일 지점: `execute_buy()` (L395), `execute_sell()` (L644).
- 체결 재확인: `_fetch_fill_info()` (L305) — uuid 폴링, `_check_recent_fills()` (L224) — uuid 없이 최근 체결에서 복구.
- 중복 주문 가드: `_check_dup_guard()` (L196) / `_record_order_time()` (L219).
- DRY_RUN 시뮬레이션: 인라인 분기(L481–512, L746–764) + 테스트 모드 별도 함수 `_simulate_buy/_simulate_sell` (L110, L154).
- DRY_RUN 가상 잔고 추적: `_dry_run_balance` (L105, L498, L750, L975).
- 조회: `get_balance` (L971), `get_position` (L987), `get_holdings` (L1011), `get_holdings_detail` (L1034), `get_recent_sell_price` (L896).
- 샌드박스 훅 반영: L426, L676, L990, L1014, L1042.

#### 하지 않는 것
- 포지션 상태를 모른다. 어떤 state 파일도 읽거나 쓰지 않는다 (`grep "state" src/trader.py` → 주석·문자열뿐).
- 히스토리/장부를 건드리지 않는다. `trading_stats`를 import하지 않는다.
- 텔레그램을 모른다. notifier 인자가 없다.
- 지정가/조건부 주문이 없다. `buy_market_order`/`sell_market_order`만 쓴다 (L523, L775).
- 재시도를 하지 않는다 — 체결 **조회**만 재시도하고 주문 자체는 1회.
- 락을 걸지 않는다.

**이것이 [3]이 건강한 첫 번째 구조적 이유다.** trader.py는 거래소 이외의 어떤 상태도 소유하지 않는다 (예외: `_dry_run_balance`, `_last_order_time` 두 개의 인스턴스 필드).

#### 경계 — 호출부 전수 (`grep -rn --include="*.py"`)
| 호출부 | 라인 | 호출 |
|---|---|---|
| `src/order_executor.py` | 127, 299, 301 | `execute_buy` / `execute_sell` ×2 |
| `main.py` | 221, 262 | `get_holdings` (CLOSING 복구, **`Trader(dry_run=False)` 새 인스턴스**) |
| `main.py` | 357 | `get_position` (sync 체크) |
| `main.py` | 628, 635–637 | `get_balance` / `get_holdings` / `get_holdings_detail` / `get_position` |
| `main.py` | 633 | **`trader._dry_run_balance` 외부 직접 대입** |
| `main.py` | 1165–1166 | `get_balance` / `get_holdings` (데일리 리포트, 새 인스턴스) |
| `main.py` | 1265, 1328 | `Trader(dry_run=dry_run).get_holdings()` — **매 사이클 일회용 인스턴스** |
| `src/cycle/long_cycle.py` | 120, 165 | `get_recent_sell_price` (reconcile) |
| `src/cycle/short_cycle.py` | 137–138, 146, 163 | `get_holdings` / `get_holdings_detail` / `get_recent_sell_price` |
| `src/strategies/short_track.py` | (인자로 주입) | `close_position(trader=...)` 경유 |
| `src/ai/base_provider.py` | 220 | `trader.execute_buy(...)` — **주석/예시 코드 블록** (§1.1 데드 코드) |

`Trader` 생성 지점 전수: `main.py` L220, L261, L579, L1164, L1235, L1265, L1328. **7곳.**

#### 인스턴스 수명 (사실)
- `main.py:579` — `run_trading_cycle()` 안. **사이클마다 새 인스턴스.**
- `main.py:1235` — `_watcher_trader`. **프로세스당 1개, PriceWatcher 전용.**
- `main.py:1265` / `1328` — `pre_holdings` 조회용 **일회용 인스턴스**, 사이클마다 생성 후 버림.

→ 인스턴스 필드 `_dry_run_balance`(L105)와 `_last_order_time`(L98)은 **인스턴스마다 독립**이다. `_dry_run_balance`는 `main.py:628–633`이 매 사이클 `trading_stats`의 `ending_balance`로 되씌워 봉합하고 있다. `_last_order_time`에는 그런 봉합이 없다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| E01 | `pyupbit.get_current_price()`는 주문 경로 안에서 동기 호출해도 되는 저비용 연산이다 (L460, L694) | 네트워크 지연이 주문 지연이 된다. `main.py:861`의 SIGALRM 5분 타임아웃이 이 호출 도중에도 터질 수 있다 (X-06) |
| E02 | 현재가가 falsy가 아니면 신뢰할 수 있다 (L461, L695) | 지연/이상 시세 검증이 없다. DRY_RUN에서는 이 값이 **체결가 그 자체**가 되므로 (L477, L755) 오염이 곧 pnl 오염 |
| E03 | **DRY_RUN에서 거래소 보유수량은 0이다** (L997–999) | `sell_all=True`가 DRY_RUN에서 **항상 실패**한다 (L710–725). HALT 경로(`main.py:668`)가 그 형태 (X-02) |
| E04 | DRY_RUN에서 `get_holdings()`는 `{}` 다 (L1019–1020) | reconcile이 항상 "실잔고 0"을 본다 → `short_track.py:300–310`의 CLEARED 분기가 DRY_RUN에서 유일하게 도달 가능한 분기 |
| E05 | `_dry_run_balance`는 인스턴스 상태여도 된다 (L105) | 인스턴스가 사이클마다 새로 생기므로 `main.py:628–633`의 재동기화가 없으면 매 사이클 `INITIAL_BALANCE`로 리셋. `_watcher_trader`는 **재동기화 대상이 아니다** (X-04) |
| E06 | `_last_order_time` 중복가드도 인스턴스 상태여도 된다 (L98) | 인스턴스가 다르면 서로의 주문을 못 본다. **메인 사이클 trader와 워처 trader는 다른 인스턴스** → 15초 dup guard가 두 스레드 사이에서 작동하지 않는다 (X-01의 2차 방어선 부재) |
| E07 | DRY_RUN에선 중복 주문 가드가 불필요하다 (L204) | DRY_RUN 관찰 기간 동안 dup guard의 동작을 한 번도 검증하지 못한다 |
| E08 | `FEE_RATE` env = 실제 체결 수수료 (L89) | pnl이 체계적으로 치우친다. PART4 A08 참조 |
| E09 | 슬리피지는 DRY_RUN에서만 모델링한다 (L476, `slippage = SLIPPAGE if dry_run else 0.0`) | LIVE 체결가는 실제 체결로 반영된다는 전제. 매도에는 DRY_RUN에서도 슬리피지가 없다 (L755는 `current_price` 그대로) → **DRY_RUN 매수만 불리하고 매도는 이상적** |
| E10 | DRY_RUN 매수 수수료는 잔고에서 빼지 않아도 된다 | L478에서 `fee`를 계산해 `TradeResult`에 담지만 L498은 `amount`만 차감한다. `record_buy(result.amount)`도 fee 미포함 → DRY_RUN 장부에서 **매수 수수료가 영원히 청구되지 않는다** |
| E11 | `TradeResult.amount`의 의미가 모드마다 같아도 된다 | 실제로 다르다. DRY=요청 KRW(L506), LIVE=`avg_price*filled_qty`(L552, 수수료 제외). `record_buy()`가 이 값을 그대로 쓴다 (order_executor L144) |
| E12 | 체결 확인 실패(UNKNOWN)는 미체결과 같다 (L532–549, L784–801) | 실제로 체결됐는데 조회만 실패하면 **거래소엔 포지션이 있고 봇 상태엔 없다**. `_check_recent_fills` 폴백(L383–387)이 있으나 그것마저 실패하면 유령 잔고 |
| E13 | 시장가 주문은 전량 즉시 체결된다 | `TradeStatus.PARTIAL`(L26)을 설정하는 코드가 **repo 전체에 없다** (`grep "TradeStatus.PARTIAL"` → 정의 1건뿐). `state='done'`이면 `executed_volume` 그대로 FILLED 처리(L343–363) |
| E14 | `_check_recent_fills`가 찾은 체결은 우리 봇 것이다 (L289–295) | 같은 계정에서 수동 매매나 다른 봇이 돌면 **남의 체결을 우리 주문 결과로 기록**한다. 판별 근거는 `_last_order_time`뿐이고 그건 인스턴스 상태다(E06) |
| E15 | 업비트 `created_at` 타임존 보정이 옳다 (L263–271) | 컨테이너 로컬이 KST라는 전제. `get_recent_sell_price`(L936–938)는 **다른 방식**으로 파싱한다 — 같은 파일 안에 타임존 처리가 2벌 |
| E16 | 샌드박스는 LIVE에서만 주문을 막으면 된다 (L427, L677 `and not self.dry_run`) | 반면 `get_position`/`get_holdings`의 샌드박스 오버라이드(L991, L1015)에는 dry_run 조건이 없다 → **DRY_RUN + 샌드박스 조합에서는 잔고는 오버라이드되고 주문은 안 막힌다** |
| E17 | LIVE 초기화 시 키가 없으면 예외를 던져도 된다 (L82) | `Trader(dry_run=False)`는 `main.py:220,261` CLOSING 복구에서 호출된다. 키가 없으면 **부팅 중 복구 로직 안에서 ValueError** — 상위 try(`main.py:243`)가 잡아 `rollback_closing()`으로 떨어진다 |

#### 데드 코드 / 도달 불가
- `TradeStatus.PARTIAL` (L27) — 설정하는 코드 0건.
- `TradeResult.__str__` (L47–49) — 호출부 0건 (`grep "str(result)"`, f-string 직접 삽입 없음).
- `_simulate_buy`/`_simulate_sell` (L110, L154) — `TRADER_TEST_MODE` env가 `.env`에 없다. 도달 불가 상태.
- `src/ai/base_provider.py:220`의 `trader.execute_buy(...)` — 파일 확인 결과 실행 경로가 아니다. (추정: 문서/예시 목적)

---

### 1.2 `src/order_executor.py` (578줄)

#### 책임
파일 헤더(L5–23)가 스스로 밝히는 대로, **매수/매도 후속 처리의 순서를 고정하는 단일 관문**이다.

`execute_buy()` (L82) 순서:
1. `trader.execute_buy()` (L127) → 실패면 즉시 반환(L129–137)
2. `trading_stats.record_buy()` (L144)
3. 트랙별 상태 저장 (L147–152)
4. `position_manager.open_position()` — LONG/GENERAL만 (L155–165)
5. `multi_position_helper.record_position_opened()` (L168–181)
6. `trading_stats.record_short_entry()` — SHORT만 (L184–185)
7. `logger.log_trade_execution()` (L188)
8. 텔레그램 (L195–205)

`execute_sell()` (L259) 순서:
1. `trader.execute_sell()` (L298–301) → 실패면 **CLOSING 롤백 후** 반환 (L303–319)
2. pnl 계산 (L321–332)
3. `trading_stats.record_trade()` (L337–350)
4. 트랙별 상태 정리 `_cleanup_*` (L352–360)
5. `logger.log_trade_execution()` (L363)
6. 텔레그램 (L370–382)

#### 하지 않는 것
- **`set_closing()`을 호출하지 않는다.** 호출부가 미리 부른다 (`long_cycle.py:314`, `short_cycle.py:238`, `price_watcher.py:101`). 반면 `rollback_closing()`은 스스로 부른다 (L309, L312). **비대칭.**
- 거래소를 직접 부르지 않는다. `pyupbit`를 import하지 않는다.
- 진입/청산 여부를 판단하지 않는다. 판단은 전부 호출부가 끝내고 온다.
- 재시도하지 않는다. SHORT 재시도 정책은 호출부(`short_cycle.py:262–264`)에 있다.
- `dry_run` 인자를 받지만(L273) **본문에서 한 번도 쓰지 않는다** (검색 결과 0건). 순수 장식 인자.

#### 경계 — 호출부 전수
| 호출부 | 라인 | track | 형태 |
|---|---|---|---|
| `src/cycle/long_cycle.py` | 280 | `LONG` | **부분 매도** (`partial=True`, `quantity=partial_qty`) |
| `src/cycle/long_cycle.py` | 316 | `LONG` | 전량 매도 (`set_closing` 선행) |
| `src/cycle/long_cycle.py` | 352 | `LONG` | DCA 추가매수 |
| `src/cycle/long_cycle.py` | 457 | `LONG` | 신규 진입 |
| `src/cycle/short_cycle.py` | 241 | `SHORT` | 청산 (`set_closing` 선행, **반환값 미검사**) |
| `src/cycle/short_cycle.py` | 484 | `SHORT` | 신규 진입 |
| `src/cycle/short_cycle.py` | 609 | `SHORT` | 분산 진입 (`SHORT_DIVERSIFY_ENABLED` 게이트) |
| `main.py` | 665 | `HALT` | 긴급 손절 (`sell_all=True`) |
| `src/price_watcher.py` | 105 | `SHORT` | **워처 스레드** 청산 |

`OrderExecutor` 인스턴스 생성: `main.py:661`, `main.py:1236`(워처용), `long_cycle.py:279,315,351,449`, `short_cycle.py:240,483,608`. **매수/매도 시점마다 새로 만든다** — 인스턴스가 상태를 갖지 않으므로 무해하다(§3.2).

**`track="GENERAL"`을 넘기는 호출부는 0건이다** (`grep -rn 'track="'` 전수 확인). 따라서 다음이 현재 도달 불가:
- `_record_general_buy()` (L248–254)
- `_cleanup_general_sell()` (L490–527)
- `execute_buy`의 `effective_track` GENERAL 분기 (L123–124)
- `execute_sell`의 `reason_prefix` GENERAL 분기 (L371–372)

→ **PART4 R-03(`_cleanup_general_sell`이 `Position` dataclass에 `.get()` 호출)은 현재 호출 경로가 없어 발현하지 않는다.** 코드는 남아 있으므로 GENERAL 트랙을 되살리는 순간 부활한다.

#### 상태 소유권
- **직접 소유: 없음.** 인스턴스 필드는 주입받은 4개 참조(`trader`, `trading_stats`, `position_manager`, `notifier`) + `logger`뿐 (L73–77).
- **간접 쓰기 대상** (execute_buy 1회당): `trading_stats.json`, `long_position_state.json` 또는 `short_position_state.json`, `long_state.json`(cooldown), `positions.json`, `{long,short}_positions.json`, `logs/trading.log`. **최대 6개 파일.**
- **간접 쓰기 대상** (execute_sell 1회당): 위 + `position_history.json` + `short_guardrail_state.json`.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| E18 | 호출부가 매도 전에 `set_closing()`을 불러줬다 (L306–312가 롤백만 함) | 안 불렀는데 매도가 실패하면 `rollback_closing()`이 **CLOSING이 아닌 상태를 롤백**한다. partial 경로는 이를 알고 `not partial` 가드를 뒀다(L307). SHORT에는 그 가드가 없다(L310) |
| E19 | **매도 실패 = 아무 일도 일어나지 않았다** (L303–319에서 즉시 반환) | `TradeStatus.UNKNOWN`(체결 여부 불명)도 여기로 온다 → 실제 체결됐는데 상태는 OPEN으로 롤백. E12의 하류 결과 |
| E20 | `entry_price` 인자는 호출부가 옳게 넘긴다 | 출처가 3계통이다: LONG=`exit_decision.entry_price`(long_cycle:285,322), SHORT=`pos.entry_price`(short_cycle:246), HALT=`position_manager` pos(main.py:663). 셋이 서로 다른 소스를 본다 |
| E21 | `entry_price <= 0`이면 장부에 기록하지 않아도 된다 (L341 `if effective_entry > 0`) | **`record_trade()`는 스킵되는데 `_cleanup_*`(히스토리 기록 포함)는 그대로 실행된다** (L352). → 히스토리엔 있고 장부엔 없는 레코드 (X-07) |
| E22 | pnl의 정의는 하나다 | 두 벌이다. executor L326–327은 **매수+매도 수수료** 차감. `trading_stats.record_trade()` L212는 **매도 수수료만**. 같은 거래가 `position_history`와 `trading_stats`에 서로 다른 pnl로 남는다 (X-08) |
| E23 | `_cleanup_*`는 예외를 던지지 않는다 (L352–360이 try 밖) | 던지면 **매도 체결 + 장부 기록까지 끝난 뒤** 텔레그램(L370)과 `SellResult` 반환이 통째로 스킵된다. 호출부는 매도 실패로 오인. PART4 R-03이 정확히 이 형태 |
| E24 | 하위 기록 실패는 무시해도 된다 | `position_manager` 등록(L164–165), multi_position 기록(L180–181), partial 히스토리(L431–432), `_close_multi_position`(L576–577) — 전부 `except → print WARN`. **4곳이 조용히 실패 가능** |
| E25 | `track` 문자열이 상태 정리 대상을 결정한다 (L353–360) | 오타/새 트랙 값이 들어오면 **어떤 정리도 하지 않고 조용히 통과**한다. else 분기가 없다 |
| E26 | `partial=True`면 `set_closing()`이 없었다 (L306–307 주석) | partial 매도는 CLOSING 마커를 남기지 않는다 → 부분매도 도중 프로세스가 죽으면 흔적이 없다. PART4 R-07 참조 |
| E27 | partial 매도는 포지션 상태를 건드리지 않아도 된다 (L401–443이 `return`) | 수량 차감은 `long_cycle.py:301`의 `record_partial_tp()`가 별도로 한다 → **두 함수 사이에 창이 있다** (PART4 R-07) |
| E28 | partial 히스토리의 `entry_price`는 매도 **후에도** 읽을 수 있다 (L410 `load_position()`) | 이 시점에 state는 아직 살아 있으므로 성립. 단 `close_position()` 경로와 달리 **state를 읽는 시점이 매도 이후**라 DCA가 그 사이 평단을 바꾸면 어긋난다 |
| E29 | `record_buy()`는 성공한 매수만 받는다 (L144, L129의 조기 반환) | 성립. 단 `result.amount`의 척도가 모드마다 다르다(E11) |
| E30 | SHORT 진입 통계는 `track == "SHORT"`일 때만 기록한다 (L184) | GENERAL→SHORT 진입(L124의 `effective_track`)은 `record_short_entry()`가 **안 불린다**. 현재 GENERAL 호출부가 없어 잠복 |
| E31 | `notifier`가 없어도 거래는 진행한다 (L195, L370) | 알림 없는 무성 거래. 로그(L188, L363)에는 남는다 |
| E32 | `_close_multi_position()`의 예외는 전부 삼켜도 된다 (L559–577) | 같은 로직이 `_cleanup_general_sell`(L509–512, L524–527)에는 **try 밖**에 복사돼 있다. 한쪽은 안전, 한쪽은 위험 — 동일 코드의 두 사본이 서로 다른 예외 정책을 가진다 |
| E33 | `display_reason`(L372)은 쓰인다 | 계산만 하고 L379가 다른 문자열을 쓴다. `'ai_decision' in dir()`은 지역 스코프 검사라 항상 False. PART4 §4.3에서 이미 지적, 이번에도 그대로 |

---

### 1.3 `src/price_watcher.py` (120줄)

#### 책임
- SHORT 포지션 보유 중 10초 간격 가격 감시 **데몬 스레드** (L39 `daemon=True`).
- 규칙 기반 청산만 수행 (`ai_decision="HOLD"` 고정, L83).
- T2 브레이크이븐 SL 활성화 시도 (L75).
- `set_closing()` 선점 후 `order_executor.execute_sell()` 호출 (L101–114).

#### 하지 않는 것
- LONG을 감시하지 않는다. `short_engine`만 받는다.
- AI를 부르지 않는다.
- 진입하지 않는다. 청산 전용.
- 알림을 보내지 않는다. `notifier`를 생성자에서 받지만(L28) **본문에서 한 번도 쓰지 않는다** (검색 0건) — 매도 실패(L118)도 예외(L120)도 print만 남는다.
- `self.trader`(L26)와 `self.trading_stats`(L27)도 쓰지 않는다. 실제 매도는 `self.order_executor`가 자기 안의 `trader`로 한다 (`main.py:1236`에서 `_watcher_trader`를 주입받은 것).
- `self.dry_run`(L29)은 `execute_sell(dry_run=...)`로 넘기지만 executor가 그 인자를 무시한다(§1.2).
- 락을 걸지 않는다.

#### 경계 — 호출부 전수
| 호출부 | 라인 | 내용 |
|---|---|---|
| `main.py` | 1234–1245 | import / `_watcher_trader` 생성 / `_watcher_executor` 생성 / `PriceWatcher(...)` / `.start()` |
| `main.py` | 1294 | `.stop()` — **KeyboardInterrupt 경로에서만.** 일반 예외 경로(L1298~)에는 없다 |

PriceWatcher가 호출하는 곳: `pyupbit.get_current_price` (L64), `short_position_state.is_closing/set_closing` (L70, L101), `short_engine.has_position/get_position/try_activate_t2_breakeven/check_exit` (L54–84), `order_executor.execute_sell` (L105).

#### 공유 객체 (main.py 기준)
| 객체 | 메인 사이클 | 워처 | 같은 객체인가 |
|---|---|---|---|
| `ShortEngine` | `get_short_engine()` (main.py:814) | `get_short_engine()` (main.py:1238) | **✅ 동일 싱글톤** (main.py:183–191) |
| `TradingStats` | `main.py:1020` 생성 → 사이클에 전달 | `main.py:1236`에 같은 참조 전달 | **✅ 동일 인스턴스** |
| `PositionManager` | 동일 | `main.py:1236`에 같은 참조 | **✅ 동일 인스턴스** |
| `TelegramNotifier` | 동일 | 동일 (미사용) | ✅ 동일 (상태 없음, `telegram_bot.py:34–51`) |
| `Trader` | `main.py:579` 사이클마다 신규 | `_watcher_trader` (L1235) 고정 | **❌ 별개 인스턴스** |
| `OrderExecutor` | 호출 시마다 신규 | `_watcher_executor` 고정 | ❌ 별개 (무상태라 무해) |
| `TradingLogger` | `get_logger()` 싱글톤 | 동일 | ✅ 동일 (`logging` 내부 락 있음) |

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| E34 | `short_engine`은 메인과 같은 객체다 | 의도된 공유. 그러나 **`_position` dataclass에 대한 동시 읽기/쓰기 보호가 없다** (§4.2) |
| E35 | **`set_closing()` 성공 = 매도 권한 획득** (L101) | 반대편(`short_cycle.py:238`)이 반환값을 검사하지 않으므로 **상호배제가 단방향**이다 (X-01) |
| E36 | `is_closing()` 체크(L70)와 `set_closing()`(L101) 사이에 상태가 안 변한다 | 두 호출 사이에 `try_activate_t2_breakeven`(L75)과 `check_exit`(L81)이 들어간다. `check_exit`는 네트워크 호출은 없지만 **파일 쓰기를 최대 3회** 한다 (short_track L850, L878, L936, L943). TOCTOU 창이 명백히 존재 |
| E37 | `check_exit()`는 조회 함수다 | **아니다.** `pos.highest_price`/`trailing_active`/`breakeven_guard_active`를 변경하고 `_save_position_state()`로 파일을 쓴다. 그리고 `save_position()`은 `"status": "OPEN"`을 **하드코딩**한다 (`short_position_state.py:189`) → **CLOSING 마커를 지운다** (X-01) |
| E38 | 루프 상단에서 캡처한 `pos`(L58)가 `_execute_exit`(L88→L105)까지 유효하다 | 그 사이 메인 스레드의 reconcile이 `short_engine._position = None`으로 만들 수 있다 (`short_track.py:307,326`). 그러면 `_cleanup_short_sell`(order_executor L474–481)이 `pos=None`을 보고 **`short_engine.close_position()`을 건너뛴다** → 히스토리·가드레일·state 삭제가 전부 누락, 파일은 CLOSING으로 고착 (X-03) |
| E39 | 가격 조회 실패는 일시적이다 (L65–67) | 심볼이 상장폐지/거래정지면 `continue`만 무한 반복. 포지션을 영원히 못 판다. 경고도 없다 |
| E40 | 예외는 삼키고 계속 돌면 된다 (L92–94, L119–120) | 매도 실패가 **텔레그램 없이 print만** 남는다. `notifier`를 받아놓고 쓰지 않는 것과 합쳐져, 워처가 낸 사고는 stdout을 뒤져야만 알 수 있다 |
| E41 | 워처가 죽으면 알 수 있다 | 데몬 스레드이고 `_watch_loop`의 while 안 전체가 try로 감싸여 있어 **사실상 죽지 않는다.** 반대로 `_running`을 False로 못 만드는 예외가 나도 아무도 모른다. `stop()`은 KeyboardInterrupt 경로에만 연결돼 있다 (main.py:1294) |
| E42 | SHORT 포지션은 항상 1개다 (L54–58) | `short_engine._position` 단일 슬롯. 그런데 `_check_diversified_entry`(short_cycle.py:608)는 슬롯 판정을 `multi_positions`(`SHORT_MAX_POSITIONS=2`)로 하고, `open_position()`은 `self._position`을 **무조건 덮어쓴다** (short_track.py:1038). → `SHORT_DIVERSIFY_ENABLED=true`가 되면 워처는 마지막 진입분만 감시하고 **앞 포지션은 감시 사각지대**로 들어간다 (X-05, 현재 env 미설정으로 봉인 중) |
| E43 | `poll_interval`은 거래소 rate limit 안이다 (L32, 기본 10초) | 심볼 1개 기준. 멀티 포지션이 되면 조회 횟수가 배수로 늘어난다 |
| E44 | 워처가 쓰는 `_watcher_trader`의 DRY_RUN 잔고는 안 봐도 된다 | `_watcher_trader._dry_run_balance`는 `INITIAL_BALANCE`에서 시작해 워처 매도마다 증가하며(trader.py:750) **어디서도 재동기화되지 않는다** (`main.py:633`은 사이클 trader만 손댐). 현재는 이 값을 읽는 곳이 없어 무해 (X-04) |

---

## 2. 경계 확인 — 호출부에서 넘어오는 것 (읽기만)

`src/cycle/*`와 `main.py`가 실행 파트에 넘기는 값의 출처.

| 인자 | LONG 전량 | LONG partial | SHORT 사이클 | SHORT 워처 | HALT |
|---|---|---|---|---|---|
| `quantity` | DRY: state qty / LIVE: None | `_sell_qty * partial_sell_pct` | `ctx.position>0`이면 None, 아니면 `pos.quantity` | `pos.quantity` (엔진 in-memory) | None |
| `sell_all` | DRY: False / **LIVE: True** | False | `ctx.position > 0` | False | **True** |
| `entry_price` | `exit_decision.entry_price` | 동일 | `pos.entry_price` | `pos.entry_price` | `position_manager` pos |
| `set_closing` 선행 | ✅ (long_cycle:314) | ❌ | ✅ (short_cycle:238, **반환값 무시**) | ✅ (**반환값 검사**) | ❌ |
| 근거 라인 | long_cycle 314–327 | long_cycle 279–290 | short_cycle 238–251 | price_watcher 101–114 | main.py 661–671 |

**확인된 사실 3가지.**

1. **`sell_all`이 DRY_RUN/LIVE에서 갈린다.** `long_cycle.py:319–320`:
   ```python
   quantity=_sell_qty if (ctx.dry_run and _sell_qty > 0) else None,
   sell_all=not (ctx.dry_run and _sell_qty > 0),
   ```
   DRY_RUN은 state 수량으로 팔고, LIVE는 `trader.get_position()`(거래소 잔고 전액)으로 판다. LONG과 SHORT가 같은 심볼을 들고 있으면 **LIVE에서 LONG 청산이 SHORT 물량까지 판다.** `LONG_SYMBOLS=KRW-BTC,KRW-ETH` 가드(`short_track.py:333–338`)가 SHORT의 ADOPT를 막지만, SHORT 스캐너가 BTC/ETH를 골라 직접 진입하는 경로까지 막는지는 이번 감사에서 확인하지 않았다. (추정: 확인 필요)

2. **`set_closing()` 반환값을 검사하는 곳은 워처 한 곳뿐이다.** `short_cycle.py:238`은 반환값을 받지도 않는다. → §4.3.

3. **HALT 경로는 DRY_RUN에서 도달 불가다.** `main.py:644`의 `if position > 0:` 블록 안에 통째로 들어 있는데(L644–685), `position = trader.get_position(symbol)`(L637)은 DRY_RUN에서 항상 0이다(trader.py:997–999). → X-02.

---

## 3. "왜 건강한가" — 구조 분석

배경 문서(`CLEANUP-R02-BACKLOG.md:94`)의 "[3] 실행 = ✅ 건강, P2-REFACTOR 매도 경로 7→1 통합 후 버그 0건"을 코드와 커밋 이력으로 검증한 결과.

### 3.1 P2-REFACTOR가 실제로 통합한 것 (커밋 `898a134`, 2026-02-12)
```
 main.py                | 1580 ++--------------------  (-1,500줄 규모)
 src/order_executor.py  |  612 ++++++++++++            (신규)
 src/cycle/*.py         | 1,502 ++++++++++++           (신규)
```
커밋 메시지: "Phase 2: OrderExecutor 통합 (매수/매도 7개 경로 → 1개)".

통합 이전에는 매수/매도 후속 처리(장부·상태·포지션매니저·멀티포지션·알림)가 `main.py` 안 7개 지점에 복붙돼 있었고, 통합 후에는 `execute_buy`/`execute_sell` 각 1개 함수의 **번호 매겨진 고정 순서**(파일 헤더 L8–23)가 되었다.

### 3.2 그 구조가 갖고 있는 성질 (사실 서술)

| # | 현재 구조의 성질 | 근거 |
|---|---|---|
| P1 | **거래소 호출층이 상태를 소유하지 않는다.** `trader.py`는 어떤 state 파일도 읽거나 쓰지 않고, `trading_stats`를 import하지 않는다 | `grep "state\|trading_stats" src/trader.py` → 주석뿐 |
| P2 | **관문 객체가 무상태다.** `OrderExecutor.__init__`은 주입받은 참조 4개만 보관한다(L73–77). 그래서 호출 지점마다 새로 만들어도 되고, 실제로 9곳에서 그렇게 한다 | order_executor L65–77 |
| P3 | **후속 처리 순서가 코드에 한 줄로 박혀 있다.** 매수 8단계·매도 6단계가 한 함수 안에 순서대로 나열돼 있고 파일 헤더가 그 순서를 문서화한다 | order_executor L5–23 vs L126–205 |
| P4 | **실패 지점이 하나다.** 매도는 `trader.execute_sell()` 결과가 실패면 그 자리에서 반환한다(L303–319). "일부 성공" 상태가 생기지 않는다 | order_executor L303 |
| P5 | **트랙별 차이가 함수 경계로 격리돼 있다.** 공통 흐름은 본문에, 트랙 차이는 `_record_*_buy` / `_cleanup_*_sell` 5개 프라이빗 메서드에 있다. 새 트랙 추가 시 본문을 안 건드린다 | order_executor L147–152, L353–360 |
| P6 | **호출부가 넘기는 것이 키워드 전용이다.** `execute_buy(self, *, track, symbol, ...)` — `*`로 위치 인자를 금지한다(L84, L261) | order_executor L84, L261 |
| P7 | **결과 타입이 dataclass 2개로 고정돼 있다.** `BuyResult`(L34)/`SellResult`(L47). 호출부 9곳이 전부 `.success`/`.price`/`.quantity`/`.pnl`만 본다 | order_executor L34–59 |

**P6이 특히 대비된다.** PART4가 지적한 위치 인자 오매핑(R-03: `close_position(id, "ai_sell", price, ...)`)은 `multi_positions.close_position()`이 위치 인자를 허용하기 때문에 가능했다. `OrderExecutor`는 `*`로 이를 원천 차단한다. 같은 파일 안에서도 `*`가 있는 함수(execute_sell)는 무사하고 없는 함수(multi_positions 호출부, L512/L527)만 오매핑돼 있다.

### 3.3 "버그 0건"의 정확한 범위 (커밋 이력 실측)

`git log --oneline -- src/order_executor.py` → P2-REFACTOR 이후 **11개 커밋**. 그중 `fix:` 성격 5건의 내용:

| 커밋 | 날짜 | 고친 곳 | 어느 층인가 |
|---|---|---|---|
| `790b2f6` | 02-24 | `effective_track` 도입, multi_position 기록 대상 확대 | 후속처리(기록) |
| `a3d0eac` | 05-23 | pnl에 수수료 반영 (L325–328) | 후속처리(계산) |
| `ca9851a` | 07-04 | `record_history=False` 3곳 추가 — **히스토리 이중기록** | 후속처리(기록) |
| `fb01ce8`/`66fca4f` | 03-09 | `sell_fee` 전달 / `record_entry` 제거 | 후속처리(기록) |
| `fa951f6` | 08-23 | partial 히스토리 누락 (L406–432) | 후속처리(기록) |

`git log -- src/trader.py` 중 P2-REFACTOR 이후 실행 로직 자체를 고친 것: **`e22caa6` (`_check_recent_fills` 타임존 버그) 1건뿐.** 나머지는 dead code 제거·bare except 정리·env 통일.

**결론 (사실):** "버그 0건"은 **1·2단계(주문 전송 + 결과 판정)에 대해 사실**이다. 반면 `order_executor.py`가 받은 수정은 예외 없이 **3~5단계(장부·히스토리·멀티포지션 기록)** — 즉 배경 문서가 [4] 기록으로 분류한 책임이 [3]의 파일 안에 들어와 있는 부분이다. 3회 재발(7/4·8/23 두 건이 이 파일에 흔적을 남겼다)은 [3]의 실패가 아니라 **[4]의 실패가 [3]의 파일에서 관찰된 것**이다.

### 3.4 [4]에 없고 [3]에 있는 것 (대조표)

설계 제안이 아니라 현재 상태의 차이 기록.

| 항목 | [3] 실행 | [4] 기록 |
|---|---|---|
| 진입점 | `execute_buy`/`execute_sell` 각 1개 | 히스토리 기록 4개 모듈, 포지션 삭제 21곳 (배경 문서 §정량실측) |
| 관문 객체의 상태 | 없음 (무상태) | 각 모듈이 파일을 소유 |
| 키워드 전용 인자 | ✅ (`*`) | ❌ (`multi_positions.close_position`이 위치 인자 허용 → 오매핑 발생) |
| 결과 타입 | dataclass 2개 고정 | dict, 스키마 4벌 (PART4 §1.5) |
| 순서 문서화 | 파일 헤더에 번호 매김 | 없음 |
| 새 개념 추가 시 | 인자 1개 추가 + 분기 1개 (`partial`, 커밋 `4a82d2d`) | 기록자마다 개별 수정 필요 |
| 원자성 | 없음 (단계마다 독립) | 없음 |
| 스레드 안전 | 없음 | 없음 |

마지막 두 줄이 중요하다. **[3]이 [4]보다 나은 점은 "단일 관문 + 무상태 + 고정 순서 + 키워드 전용"이지 원자성이나 스레드 안전이 아니다.** [3]도 그 둘은 갖고 있지 않으며, §4의 위험은 전부 거기서 나온다.

---

## 4. 동시성

프로세스에 스레드는 3개다: 메인, `PriceWatcher`(`price_watcher.py:39`), `TelegramCommandBot`(`main.py:1224`). 여기서는 앞의 둘을 다룬다.

### 4.1 공유 상태 매트릭스

| 공유 대상 | 메인 스레드가 만지는 지점 | 워처 스레드가 만지는 지점 | 락 | `set_closing`이 막나 |
|---|---|---|---|---|
| `ShortEngine._position` (dataclass 객체) | `short_cycle.py:181,215,232` → `check_exit`/`get_position`, reconcile(`short_track.py:307,326,394`) | `price_watcher.py:54,58,81` 매 10초 | ❌ | ❌ **막지 못함** |
| `ShortEngine._t2_breakeven_active/_sl_price` | `check_exit` L886, `close_position` L1094–1095 | `try_activate_t2_breakeven` L1101–1104 | ❌ | ❌ |
| `ShortEngine._symbol_exit_time/_symbol_exit_reason` | `close_position` L1090–1091 | 동일 (executor 경유) | ❌ | 부분 |
| `archive/state/short_position_state.json` | `check_exit`→`_save_position_state` (L850,878,936,943), `set_closing`, `close_position` | 동일 전부 | ❌ (파일 CAS만) | **부분 — X-01** |
| `archive/db/trading_stats.json` (+ `TradingStats` 인스턴스) | `record_buy`/`record_trade`/`record_short_*` | `record_trade`(order_executor L342), `record_short_exit`(L481) | ❌ | ❌ **PART4 R-04** |
| `archive/db/position_history.json` | `close_position` 경유, partial(order_executor L430) | `close_position` 경유 | ❌ | ❌ |
| `archive/state/short_guardrail_state.json` | `short_position_state.close_position` L318 경유 | 동일 | ❌ | ❌ |
| `archive/state/positions.json` (`PositionManager`) | `open_position`/`close_position` | 워처 경로는 SHORT라 안 건드림 (order_executor L474–488) | ❌ | n/a |
| `archive/state/{long,short}_positions.json` | `record_position_opened`, `_close_multi_position` | `_close_multi_position` (L484) | ❌ | ❌ |
| `logs/trading.log` (`TradingLogger`) | `log_trade_execution` | 동일 | ✅ **`logging` 내부 락** | n/a |

→ **락으로 보호되는 공유 자원은 로그 파일 하나뿐이다.**

### 4.2 PART4 R-04(trading_stats 스레드 경합)의 실행 파트 관점 검증

PART4 R-04는 "워처가 매도할 때 `record_trade()`가 데몬 스레드에서 실행된다"고 기록했다. 실행 파트에서 재확인한 결과 **사실이며, 범위가 더 넓다.**

- 확인: `main.py:1236`이 **같은 `trading_stats` 인스턴스**를 `_watcher_executor`에 넘긴다. 워처 매도 → `order_executor.py:342` `record_trade()` → `trading_stats._save_data()` (비원자적 `open()`+`json.dump`). 락 없음. **PART4 R-04 그대로 확인.**
- 추가 확인 ①: 워처는 `record_short_exit()`(order_executor L481)도 부른다. 이 값은 `short_daily_stats`에 들어가는데 PART4 §1.2가 밝힌 대로 **저장조차 되지 않는 필드**다. 즉 경합 여부와 무관하게 소실된다.
- 추가 확인 ②: **경합 창은 매도 순간에 국한되지 않는다.** 워처는 매 10초 `check_exit()`를 호출하고, 그 안에서 고점 갱신·트레일링 활성화 시 `_save_position_state()`가 파일을 쓴다 (short_track L850, L878, L936, L943). 메인 사이클도 같은 함수를 호출한다(short_cycle:226). → `short_position_state.json`에 대한 read-modify-write 경합은 **거래가 없어도 상시 발생**한다. PART4는 이 파일을 "쓰기 스레드 2개(설계상 의도됨)"로 분류했는데, 실행 파트에서 보면 **의도된 것은 `set_closing`뿐이고 `check_exit`의 부수효과 쓰기는 의도로 확인되지 않는다.**
- 추가 확인 ③: `TradingStats` 인스턴스는 `all_trades` 리스트(`trading_stats.py:214`)에 `.append()`한다. CPython에서 list.append 자체는 원자적이지만, 그 뒤 `_get_today_stats()` 딕셔너리에 대한 `+=` 연산 3개(L229–231)와 `_save_data()`(L259)는 아니다.

### 4.3 `set_closing()` 선점이 막는 것 / 못 막는 것

`short_position_state.set_closing()` (L211–241)의 실제 동작:
```python
data = load_position()          # L221  읽기
if data.get("status") == "CLOSING":
    return False                # L227–229  이미 CLOSING이면 거부
data["status"] = "CLOSING"
result = _save_raw(data)        # L233  쓰기
```
파일 기반 compare-and-set이며 **읽기와 쓰기 사이에 락이 없다.**

| 막는 것 | 근거 |
|---|---|
| 워처가, 메인이 이미 CLOSING을 세운 뒤에 매도하는 것 | `price_watcher.py:70` (사전 체크) + `L101` (반환값 검사) |
| 프로세스 재시작 시 "매도 중 중단" 사실을 남기는 것 | `short_position_state.py:114–120` + `main.py:205` 복구 |

| 못 막는 것 | 근거 |
|---|---|
| **메인이, 워처가 이미 CLOSING을 세운 뒤에 매도하는 것** | `short_cycle.py:238`이 반환값을 받지 않는다. False여도 L241 `execute_sell()`로 그대로 진행 |
| **CLOSING 마커 자체가 지워지는 것** | `check_exit()` → `_save_position_state()` → `save_position()`이 `"status": "OPEN"`을 하드코딩(`short_position_state.py:189`). 고점 갱신 한 번이면 CLOSING이 OPEN으로 되돌아간다 |
| `load_position()`(L221)과 `_save_raw()`(L233) 사이의 인터리빙 | 락 없음. PART4 A32와 동일 |
| 파일 쓰기 경합 (`trading_stats.json`, `position_history.json`, 멀티포지션, 가드레일) | `set_closing`은 SHORT state 파일 하나만 다룬다 |
| `ShortEngine._position` 객체의 동시 변경 | 파일이 아니라 메모리. `set_closing`의 사정권 밖 |
| **거래소 레벨 중복 주문** | 2차 방어선인 `_last_order_time` dup guard가 인스턴스 상태이고, 메인/워처가 **다른 `Trader` 인스턴스**를 쓴다 (E06). 게다가 DRY_RUN에서는 아예 비활성(L204) |

---

## 5. DRY_RUN vs LIVE 분기

`.env` 현재값: `DRY_RUN=true`, `SLIPPAGE=0.002`, `FEE_RATE=0.0005`, `INITIAL_BALANCE=500000`, `SHORT_ENGINE_ENABLED=true`, `DCA_ENABLED=false`, `TRADER_TEST_MODE` 미설정.

### 5.1 분기 지점 전수

| # | 위치 | DRY_RUN | LIVE |
|---|---|---|---|
| D01 | `trader.py:80–83` | `upbit=None` | 키 없으면 `ValueError` |
| D02 | `trader.py:105` | `_dry_run_balance = INITIAL_BALANCE` | `0` (미사용) |
| D03 | `trader.py:204` | dup guard **비활성** (test_mode 제외) | 활성 (15초) |
| D04 | `trader.py:238` | `_check_recent_fills` → `(None,None,None)` | 실제 조회 |
| D05 | `trader.py:427, 677` | 샌드박스 주문차단 **미적용** | 적용 |
| D06 | `trader.py:476` | `slippage = SLIPPAGE` (매수만) | `0.0` |
| D07 | `trader.py:483–496` | 가상 잔고 부족 시 실패 | 사전 체크 없음 (거래소가 거절) |
| D08 | `trader.py:498` | 잔고에서 `amount` 차감 (**fee 미차감**) | 해당 없음 |
| D09 | `trader.py:504` | `quantity = amount / buy_price` (계산값) | `filled_qty` (실체결) |
| D10 | `trader.py:506` | `amount` = 요청 KRW | `avg_price*filled_qty` (수수료 제외) |
| D11 | `trader.py:515` / `767` | `TRADER_TEST_MODE`면 `_simulate_*` | 해당 없음 |
| D12 | `trader.py:750` | 매도 시 `net_amount` 잔고 복원 | 해당 없음 |
| D13 | `trader.py:910` | `get_recent_sell_price` → `None` | 실제 조회 |
| D14 | `trader.py:973–975` | `get_balance` → `_dry_run_balance` | 거래소 잔고 |
| D15 | `trader.py:997–999` | `get_position` → **0** | 거래소 수량 |
| D16 | `trader.py:1019–1020, 1054–1055` | `get_holdings*` → **`{}`** | 거래소 보유현황 |
| D17 | `main.py:349–354` | `check_position_sync` **즉시 True 반환** | 실제 대조 |
| D18 | `main.py:628–633` | `_dry_run_balance`를 `trading_stats.ending_balance`로 재동기화 | 해당 없음 |
| D19 | `main.py:213–221, 254–262` | CLOSING 복구 시 `actual_qty = 0` 고정 | `Trader(dry_run=False).get_holdings()` |
| D20 | `long_cycle.py:319–320` | `quantity=state qty, sell_all=False` | `quantity=None, sell_all=True` |
| D21 | `short_track.py:300–330` | reconcile CLEARED 자동 정정 | CLEARED + 텔레그램 경고 |

### 5.2 LIVE 전환 시 위험이 되는 지점 (동작이 갈리는 것 중)

| 지점 | 관찰 불가 / 검증 불가한 것 |
|---|---|
| D15 + `main.py:644` | **HALT(긴급 손절) 트랙 전체가 DRY_RUN에서 한 번도 실행되지 않는다.** `position > 0`이 성립할 수 없다 → `_cleanup_halt_sell()`(order_executor L529–555)은 LIVE 첫날에 처음 실행된다 (X-02) |
| D15 + D20 | LIVE LONG 전량청산은 `sell_all=True` → `get_position()` 전액. **DRY_RUN에서는 이 경로를 한 번도 타지 않는다.** 심볼이 겹치면 타 트랙 물량까지 판다 |
| D17 | `check_position_sync`(유령 포지션 → HALT)가 DRY_RUN에서 **완전히 스킵**된다. `main.py:663`의 `long_state_manager.has_position` 폴백(PART4 R-09)도 DRY_RUN에선 미검증 |
| D03 | dup guard가 DRY_RUN에서 비활성 → §4.3의 중복 매도 시나리오가 **DRY_RUN 관찰로는 절대 드러나지 않는다** |
| D04 + D12 | `_fetch_fill_info` 타임아웃 → `_check_recent_fills` 복구 경로가 DRY_RUN에선 항상 `(None,None,None)`. **체결 재확인 로직 전체가 미관찰** |
| D06 | DRY_RUN은 매수에만 슬리피지를 얹고 매도는 `current_price` 그대로 → **DRY_RUN 성적은 매도 슬리피지만큼 낙관적** |
| D08 | DRY_RUN 장부는 매수 수수료를 청구하지 않는다. `INITIAL_BALANCE=500000`, `FEE_RATE=0.0005` 기준 매수 1회당 약 `amount × 0.05%`가 누락 |
| D09/D10 | `record_buy()`에 들어가는 척도가 모드마다 다르다 → LIVE 전환 시 `open_buy_costs` 기준선이 바뀐다 (PART4 A14/R-08과 결합) |
| D19 | LIVE CLOSING 복구는 `Trader(dry_run=False)`를 그 자리에서 새로 만든다 → API 키·네트워크 실패 시 `rollback_closing()`으로 떨어져 **매도가 끝난 포지션을 OPEN으로 되살릴 수 있다** |
| D21 | LIVE reconcile은 CLEARED 처리를 하면서 텔레그램만 보낸다 — 자동 정정을 막지 않는다 |

---

## 6. 위험 지점 (신규)

심각도 순. PART4와 겹치는 것은 참조로 연결한다.

### X-01 ⚠️ 최상 — `set_closing()` 상호배제가 단방향이고, `check_exit()`가 그 마커를 지운다

두 결함이 겹친다.

**(a) 반환값 비대칭.**
- `price_watcher.py:101` — `if not short_position_state.set_closing(...): return` (검사함)
- `short_cycle.py:238` — `short_position_state.set_closing(reason=exit_reason.value)` (반환값을 받지도 않음) → L241에서 그대로 `execute_sell()`

→ 워처가 매도 중(CLOSING)일 때 메인 사이클이 같은 심볼 청산 조건을 만나면, `set_closing()`이 `already_closing`으로 False를 반환해도 **메인은 그대로 매도한다.**

**(b) CLOSING 마커가 지워진다.**
`short_position_state.save_position()`은 `"status": "OPEN"`을 하드코딩한다 (L189). 그리고 `check_exit()`는 고점 갱신(short_track L849–850), 본절가드 활성화(L877–878), 트레일링 활성화(L935–936), 트레일링 고점 갱신(L942–943) 시 `_save_position_state()`를 호출한다.

→ 워처가 `set_closing()` 후 `trader.execute_sell()`에 들어가 있는 동안(LIVE는 `TRADE_CONFIRM_TIMEOUT_SEC=20`까지 폴링) 메인 사이클이 `check_exit()`를 돌면서 고점을 한 번 갱신하면, 파일 status가 **CLOSING → OPEN**으로 되돌아간다. 이후 메인의 `set_closing()`은 정상 성공하고, 두 스레드가 각자 매도한다.

2차 방어선인 `Trader._last_order_time` dup guard도 작동하지 않는다 — 메인과 워처가 **서로 다른 `Trader` 인스턴스**를 쓰기 때문이다(`main.py:579` vs `main.py:1235`, E06). DRY_RUN에서는 dup guard 자체가 꺼져 있다(D03).

발현 조건: SHORT 포지션 보유 + 메인 사이클이 도는 순간과 워처 매도 순간이 겹침. `--interval` 기본값과 10초 폴링을 감안하면 창은 좁지만 0이 아니다.

### X-02 ⚠️ 최상 — HALT(긴급 손절) 트랙이 DRY_RUN에서 도달 불가

`main.py:644`의 `if position > 0:` 블록 안에 HALT 전체(L644–685)가 들어 있다. `position = trader.get_position(symbol)`(L637)은 DRY_RUN에서 항상 0(`trader.py:997–999`).

→ 다음이 전부 미실행·미관찰 상태다:
- `position_manager.update_price()` 기반 손절/추적손절 발동 (L653)
- `execute_sell(track="HALT", sell_all=True)` (L665–671)
- `_cleanup_halt_sell()` (order_executor L529–555) — 여기서만 쓰이는 `halt_track` 판정 로직 포함

설령 도달하더라도 `sell_all=True`는 DRY_RUN에서 `quantity=get_position()=0` → "매도할 수량이 없습니다"로 항상 실패한다(trader.py:713–725). 즉 **DRY_RUN에서는 이중으로 무력화**돼 있다.

`position_manager`의 손절은 LONG/SHORT 엔진과 별개의 최후 안전망이므로 북극성 A(하방방어) 직결. LIVE 첫날에 초회 실행되는 코드다.

### X-03 ⚠️ 상 — 워처 매도 중 reconcile이 끼면 SHORT state가 CLOSING으로 고착된다

`price_watcher.py:58`이 `pos`를 캡처하고 L105에서 `execute_sell()`을 부른다. `_cleanup_short_sell`(order_executor L471–488)은 `short_engine.get_position()`을 **다시** 조회한다(L475).

그 사이 메인 스레드의 `short_track.reconcile_position()`이 `self._position = None`(L307 또는 L326)으로 만들면:
- L476 `if pos:`가 False → `short_engine.close_position()` 미호출
- → `short_position_state.clear_position()` 미호출 → **파일은 CLOSING 상태로 남는다**
- → `position_history` 레코드 없음, `short_guardrail_state.record_trade_result()` 없음, `record_short_exit()` 없음
- 이후 `is_closing()`이 계속 True → 워처는 영구 스킵(L70), 메인은 `has_position()` False라 청산 체크 자체를 안 함(short_cycle:181)
- 프로세스 재시작 전까지 유령 CLOSING 파일이 남고, 재시작 시 `main.py:205` 복구가 `exit_price=현재가`로 `recovered_closing_*` 레코드를 만든다 (PART4 A07·B10과 연결)

동시에 `_close_multi_position`(L484)과 `mark_sell_success`(L488)는 그대로 실행되므로 **부분적으로만 정리된다.**

### X-04 ⚠️ 상 — `_watcher_trader`의 DRY_RUN 잔고가 영구 발산한다

`main.py:1235`의 `_watcher_trader`는 프로세스당 1개로 `INITIAL_BALANCE`(500,000)에서 시작한다. 워처가 매도할 때마다 `trader.py:750`이 `_dry_run_balance += net_amount`로 증가시킨다.

`main.py:628–633`의 재동기화는 **사이클 trader(L579)에만** 적용된다. `_watcher_trader`는 대상이 아니다.

현재 이 값을 읽는 코드가 없어(워처는 `quantity`를 명시해 매도하므로 `get_position()`도 안 탐) 실피해는 없다. 그러나:
- `_watcher_trader`로 매수하는 경로가 생기면 즉시 잔고 판정(L483)이 틀린다
- `sell_all` 경로가 워처에 생기면 `get_position()`(DRY_RUN 0) 때문에 항상 실패한다

### X-05 ⚠️ 상 — SHORT 분산진입 시 워처의 감시 사각지대

`short_cycle.py:608`의 분산진입은 슬롯 판정을 `can_open_new_position("SHORT", ...)`(multi_position_helper L101–125)로 하며, 이는 `short_positions.json`의 카운트와 `SHORT_MAX_POSITIONS`(현재 `.env`에 **2**)를 본다.

그러나 `ShortEngine._position`은 단일 슬롯이고 `open_position()`은 무조건 덮어쓴다(`short_track.py:1038`). `short_position_state.json`도 마찬가지(L1044).

→ `SHORT_DIVERSIFY_ENABLED=true`가 되는 순간:
- 2번째 진입이 1번째 포지션의 in-memory 객체와 state 파일을 **통째로 덮는다**
- 워처(`price_watcher.py:54–58`)는 마지막 포지션만 감시한다
- 1번째 포지션은 SL/TP/타임아웃 어느 것도 발동하지 않고 거래소에만 남는다
- reconcile(`short_track.py:330–370`)이 나중에 ADOPT하거나 유령 처리한다

현재 `.env`에 `SHORT_DIVERSIFY_ENABLED`가 없어 기본값 `false`(short_cycle:535)로 봉인 중. `SHORT_MAX_POSITIONS=2`가 이미 설정돼 있어 **플래그 하나로 열린다.** PART4 A23/A31의 실행 파트 대응물.

### X-06 ⚠️ 상 — SIGALRM 5분 타임아웃이 매도 도중에 터질 수 있다

`main.py:861` `signal.signal(signal.SIGALRM, _cycle_timeout_handler)`, `main.py:1276` `signal.alarm(300)`. 핸들러는 `TimeoutError`를 raise한다(L859–860).

Python은 시그널을 **메인 스레드에만** 전달한다. 따라서:
- 워처 스레드의 매도는 중단되지 않는다 (다행)
- **메인 스레드의 `execute_sell()`은 어느 바이트코드 경계에서든 중단될 수 있다.** LIVE에서는 `_fetch_fill_info`가 최대 `TRADE_CONFIRM_TIMEOUT_SEC=20`초 폴링하므로 그 안에서 터질 확률이 유의미하다.

중단 지점에 따른 결과:
| 중단 지점 | 결과 |
|---|---|
| `trader.execute_sell()` 내부 (주문 전송 후, 체결확인 중) | 주문은 나갔고 봇은 모른다. state는 CLOSING으로 남음 → 재시작 복구 대상 |
| L342 `record_trade()` 직후, L354 `_cleanup_*` 전 | **장부는 복원됐는데 포지션 state는 그대로 살아 있다** |
| `_cleanup_long_sell` partial 분기 L430 직후 | 히스토리는 남고 `record_partial_tp()`(long_cycle:301)는 미실행 → PART4 R-07과 동일 형태 |
| `_cleanup_short_sell` L477 직후 | `short_engine.close_position()`은 끝났고 `record_short_exit`/멀티정리는 미실행 |

`TimeoutError`는 `main.py:1284`에서 잡혀 "다음 사이클에서 재시도"로 넘어간다. **중단된 매도의 잔여 처리를 복구하는 코드는 없다.**

### X-07 ⚠️ 중상 — `entry_price <= 0`이면 장부만 건너뛰고 히스토리는 남는다

`order_executor.py:341` `if effective_entry > 0:` 가드는 **`record_trade()`에만** 걸려 있다. 그 아래 L352–360의 `_cleanup_*`는 무조건 실행된다.

→ `entry_price=0`으로 매도가 들어오면:
- `trading_stats`: 거래 미기록, `open_buy_costs` 미복원 → **매수 원금이 장부에서 영구 실종**
- `position_history`: `close_position()` 경유로 레코드는 남는다 (pnl은 state의 entry_price 기준)
- 결과: 두 장부가 서로 다른 거래 건수를 갖는다

`entry_price` 출처 3계통(§2) 중 하나라도 0을 넘기면 발현한다. HALT 경로(`main.py:663`)는 `pos`가 없으면 0을 넘긴다.

### X-08 ⚠️ 중상 — 같은 거래의 pnl이 두 값으로 갈린다 (수수료 기준 불일치)

| 계산자 | 수식 | 어디로 가나 |
|---|---|---|
| `order_executor.py:326–327` | `(exit-entry)*qty - (entry+exit)*qty*fee_rate` (**매수+매도 수수료**) | `SellResult.pnl` → 텔레그램(L380), partial 히스토리(L425), LONG 가드레일(long_cycle:302) |
| `trading_stats.py:212` | `(exit-entry)*qty - sell_fee` (**매도 수수료만**) | `daily_stats.total_pnl`, `all_trades`, 일일 손실 한도 판정(`is_trading_allowed`) |
| `short_position_state.py:277–280` | (PART4 §4.1: 동일 수식 4벌 중 하나) | SHORT 전량청산 히스토리 |

차이는 `entry_price * quantity * FEE_RATE`. `FEE_RATE=0.0005` 기준 거래당 매수금액의 0.05%.

→ **`trading_stats` 쪽이 체계적으로 낙관적**이며, 그 값이 일일 손실 한도(`trading_stats.py:181`) 판정에 쓰인다. 북극성 A(하방방어)에 닿는다. PART4 A17(`pnl>=0`이면 승리)와 결합하면 손익분기 근처 거래의 승패 판정도 두 기준에서 갈릴 수 있다.

### X-09 ⚠️ 중 — 실행 파트의 실패가 조용하다 (알림 비대칭)

| 상황 | 알림 |
|---|---|
| 매수 실패 | ✅ `send_error_alert` (order_executor L136) |
| **매도 실패** | ❌ 없음 (L303–319는 print + 반환만) |
| 워처 매도 실패 | ❌ print만 (price_watcher L118). `notifier`를 받아놓고 미사용 |
| 워처 루프 예외 | ❌ print만 (L93) |
| 하위 기록 실패 4종 | ❌ print WARN만 (E24) |
| 워처 스레드 사망 | ❌ 감지 수단 없음 (E41) |

매수 실패는 알리고 매도 실패는 안 알린다. 하방방어 관점에서 반대 방향의 비대칭이다. SHORT 재시도 소진(`SAFE_HOLD`)만은 호출부에서 알린다(short_cycle:266–272).

### X-10 ⚠️ 중 — DRY_RUN 매수 수수료가 청구되지 않는다

`trader.py:478`이 `fee = amount * fee_rate`를 계산해 `TradeResult.fee`에 담지만, L498은 `self._dry_run_balance -= amount`만 한다. `order_executor.py:144`의 `record_buy(symbol, result.amount)`도 fee 미포함.

한편 `trading_stats.record_trade()`의 partial 분기(L238)는 `restore = entry*qty*(1+fee_rate)`로 **fee를 포함해 복원**한다(PART4 §1.2 재확인). 전량 청산은 `open_costs.pop(symbol, restore)`로 저장값(fee 미포함)을 되돌리므로 상쇄된다.

→ DRY_RUN 장부에서 매수 수수료는 어디서도 차감되지 않는다. 부분익절 경로에서는 오히려 **fee만큼 과대 복원**된다. 현재 관찰 중인 DRY_RUN 성적은 그만큼 낙관적이다.

### X-11 ⚠️ 하 — 실행 파트에 도달 불가 코드가 5건 있다

| 대상 | 근거 |
|---|---|
| `order_executor._cleanup_general_sell` (L490–527) + `_record_general_buy` (L248–254) | `track="GENERAL"` 호출부 0건. **PART4 R-03이 여기 잠복해 있다** |
| `trader.TradeStatus.PARTIAL` (L27) | 설정 코드 0건 |
| `trader._simulate_buy/_simulate_sell` (L110, L154) | `TRADER_TEST_MODE` 미설정 |
| `trader.TradeResult.__str__` (L47–49) | 호출부 0건 |
| `order_executor.execute_sell(dry_run=...)` 인자 (L273) | 본문 참조 0건. 5개 호출부가 전부 넘기고 있다 |

`display_reason` 미사용(L372)은 PART4 §4.3에서 이미 기록됨.

---

## 7. 전체 암묵적 가정 통합 목록

가장 넓게 공유되는 순.

| 가정 | 공유하는 곳 | 이미 깨졌나 |
|---|---|---|
| **거래소 상태 = 봇 상태** (E03, E04, E12, E15) | `trader`, reconcile 3계통, `check_position_sync` | ⚠️ DRY_RUN에서는 정의상 항상 깨져 있고, 그 위에서 관찰 중 |
| **주문은 1회 전송 = 1회 체결** (E13, E19) | `trader.execute_buy/sell`, `order_executor` 실패 분기 | 아직 (PARTIAL 미구현) |
| **단일 프로세스·단일 스레드** (E06, E34, E35, E36, E37) | `trader._last_order_time`, `ShortEngine._position`, SHORT state 파일 | ✅ 워처 도입 시점부터 부분적으로 깨져 있음 |
| **`set_closing()` = 상호배제** (E35, E36, E37) | `price_watcher`, `short_cycle`, `short_position_state` | ⚠️ 단방향 + 마커 소실 (X-01) |
| **매도 실패 = 아무 일 없음** (E19, E12) | `order_executor` L303–319, 롤백 경로 | UNKNOWN 상태가 반례 |
| **pnl의 정의는 하나** (E22) | `order_executor`, `trading_stats`, state 모듈 4벌 | ✅ 수수료 기준이 다름 (X-08) |
| **`FEE_RATE` env = 실제 수수료** (E08) | pnl 계산 전부 | PART4 A08 |
| **호출부가 전처리(set_closing)를 해준다** (E18, E20, E26) | `order_executor` ↔ `cycle/*` | partial이 반례 (설계상 예외) |
| **하위 기록 실패는 무시 가능** (E24, E31, E32, E40) | `order_executor` 4곳, `price_watcher` 2곳 | 아직 (조용해서 관측 자체가 어려움) |
| **`track` 문자열이 분기 기준** (E25, E30) | `order_executor` 전체 | GENERAL이 데드 상태로 남아 있음 |
| **포지션은 트랙당 1개** (E42) | `ShortEngine._position`, 워처 | `SHORT_MAX_POSITIONS=2`가 이미 설정됨 (X-05) |
| **DRY_RUN이 LIVE의 근사다** (D01–D21) | 관찰 기간 전체의 전제 | ⚠️ 16개 분기 중 HALT·sync·dup guard·체결재확인은 **DRY_RUN에서 0회 실행** |

---

## 8. 검증

```
$ git rev-parse --short HEAD
137c2da
$ git status --short          # 감사 시작 시점
(clean)
$ git status --short          # 감사 종료 시점
?? docs/audit/PART3-EXECUTION.md
```

- **소스 코드 수정 0건.** 신규 파일은 이 문서 1개뿐.
- `src/state/` 는 읽기만 함 (`short_position_state.py`, `long_position_state.py`, `multi_positions.py`, `trading_stats.py`).
- 호출 관계는 전부 `grep -rn --include="*.py"` 실측. 라인 번호는 커밋 `137c2da` 기준.
- `git log --oneline -- <file>`로 §3.3 커밋 이력 검증.
- `.env`는 플래그 값만 확인 (자격증명 미열람).
