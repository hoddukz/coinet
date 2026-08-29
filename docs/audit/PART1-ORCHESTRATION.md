<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/audit/PART1-ORCHESTRATION.md -->

# [1] 오케스트레이션 파트 현황 감사

- **감사일**: 2026-08-29
- **대상 커밋**: `2bea87b` (main, working tree clean)
- **성격**: 읽기 전용 현황 기록. 개선안·리팩토링 방안은 의도적으로 쓰지 않는다.
- **대상**: `main.py` (1,356줄), `src/cycle/short_cycle.py` (631줄), `src/cycle/long_cycle.py` (490줄), `src/cycle/general_cycle.py` (103줄), `src/cycle/symbol_selector.py` (307줄), `src/cycle/__init__.py` (73줄)
- **경계 확인만**: `src/state/entry_state_manager.py`, `src/state/ai_throttle_state.py`, `src/price_watcher.py`, 런처(`Dockerfile`, `docker-compose*.yml`, `run.sh`, `scripts/ops/ops_console.sh`)
- **표기 규칙**: 사실은 파일:라인 근거와 함께 기술. 코드로 확인되지 않은 것은 `추정:` 접두사를 붙인다.
- **가정 번호**: PART4(A01~A41), PART3(E01~E44)에 이어 **O01부터** 사용. 위험 지점은 **O-R01부터**.
- **배경 문서**: `docs/work_order/CLEANUP-R02-BACKLOG.md`, `docs/audit/PART3-EXECUTION.md`, `docs/audit/PART4-RECORD.md`
- **범위 밖**: `main_kis.py` — main 브랜치에 없다. `git ls-files | grep main_kis` → 0건, `git ls-tree --name-only origin/kis/adapter-skeleton | grep kis` → `main_kis.py` 1건. 소스는 `kis/adapter-skeleton` 브랜치에만 존재. 배경 문서(`CLEANUP-R02-BACKLOG.md:84`)가 [1]의 구성요소로 열거하지만 **이번 감사에서는 다루지 않는다.**
- **`src/state/runtime_state.py`는 존재하지 않는다.** `ls src/state/` 결과 11개 파일 중 해당 파일 없음. 배경 문서 §2 "방향: runtime_state 패턴으로 글로벌 정리"는 **아직 착수되지 않은 계획**이며, 현재 전역 상태는 전부 `main.py` 모듈 스코프에 있다.

---

## 0. 요약

| 항목 | 수치 |
|---|---|
| 암묵적 가정 (전체) | **45개** (O01–O45) |
| `main.py` 모듈 레벨 변수 | **7개** (상수 2 + 가변 5) |
| 그중 **여러 함수가 읽고 쓰는 것** | **3개** (`_trading_halted`, `_halt_reason`, `_error_context`) |
| `global` 선언 지점 (main.py) | **4곳** (L188, L334, L525, L586) |
| 오케스트레이션이 의존하는 **타 모듈 전역 싱글톤** | **12개** |
| 사이클을 조기 종료시키는 `return` 지점 | **15곳** (main.py 6 + long_cycle 4 + short_cycle 5) |
| 시간 기반 로직 계열 | **6계열** (사이클 간격 / AI 배치 슬롯 / 4H 캔들 / 데일리 리포트 / SIGALRM / 워처 폴링) |
| 프로세스 실행 형태 | **2가지 공존** (`--loop` vs 셸 `while true` 단발) — 런처마다 다름 |
| 새로 발견한 위험 지점 | **12건** (O-R01 ~ O-R12) |
| 타임존을 명시 지정하는 코드 | **0건** (전부 `datetime.now()` — 컨테이너 `TZ`에 의존) |

**핵심 관찰 세 가지.**

1. **런처가 두 가지고, 그 둘은 서로 다른 봇이다.** `README.md:67`과 `docs/work_order/STRATEGY-REBUILD-MASTER-R01.md:97`은 `python main.py --loop`를 쓰지만, `Dockerfile:23` / `docker-compose.yml:15` / `docker-compose.prod.yml:22` / `run.sh:338` / `scripts/ops/ops_console.sh:766`은 **`--loop` 없이** 단발 실행을 셸 `while true`로 감싼다. `--loop` 없이 뜨면 **PriceWatcher와 TelegramCommandBot이 아예 생성되지 않는다** (둘 다 `if args.loop:` 블록 안, main.py:1214–1245). → O-R01.

2. **전역 변수 자체보다 "전역 변수가 프로세스 수명을 전제한다"는 점이 결합의 본체다.** `_trading_halted`(L170)는 True로 만드는 코드만 있고 False로 되돌리는 코드가 **repo 전체에 없다**. `--loop` 모드에서는 SYNC 오류 1회로 재시작까지 영구 중단되고, 단발 모드에서는 **매 사이클 리셋되어 HALT가 사실상 무력**하다. 같은 변수가 실행 형태에 따라 정반대로 동작한다.

3. **트랙 간 경계는 `CycleContext` dataclass 하나로 얇게 유지되고 있으나, 순차 실행 + 조기 return이 그 얇음을 상쇄한다.** LONG 트랙이 성공적으로 매매하면(4개 지점) `run_trading_cycle`이 그 자리에서 `return`하여 **SHORT 청산 체크가 그 사이클 동안 실행되지 않는다.** `--loop` 모드에서는 PriceWatcher가 메워주지만 단발 모드에서는 메울 것이 없다. → O-R02.

---

## 1. 모듈별 현황

### 1.1 `main.py` (1,356줄)

#### 책임 (하는 일 전수)

| # | 책임 | 라인 |
|---|---|---|
| 1 | `pyupbit` HTTP 타임아웃 15초 몽키패치 | L42–60 |
| 2 | CLI 인자 파싱 (11개 플래그) | L866–926 |
| 3 | LIVE 실행 가드 3중 (`OPS_LAUNCHED` / LONG 테스트플래그 / `LONG_LIVE_ALLOW`) | L928–953 |
| 4 | DRY_RUN/LIVE 최종 확정 + 대화형 승인 | L969–1007 |
| 5 | 심볼 enabled 체크 (`--symbol` 우회 차단) | L960–967 |
| 6 | SIGALRM 핸들러 설치 + 사이클 5분 타임아웃 | L857–861, L1274, L1337 |
| 7 | `install_excepthook` (uncaught exception 리포트) | L855 |
| 8 | 부팅 시 CLOSING 복구 (`_recover_closing_state`) | L194–284, 호출 L1023 |
| 9 | 포지션/잔고 정합성 검사 + HALT (`check_position_sync`) | L288–488, 호출 L596 |
| 10 | 최상위 객체 생성 (TradingStats/PositionManager/Notifier/Scanner) | L1020–1038 |
| 11 | 심볼 선택 호출 (`select_trading_symbol` 또는 `scan_and_select_coin`) | L1048–1110, L1260–1267 |
| 12 | 사이클 1회 조립 (`run_trading_cycle`) | L503–849 |
| 13 | 잔고·보유·포지션 스냅샷 + DRY_RUN 잔고 재동기화 | L628–637 |
| 14 | HALT(긴급 손절) 매도 직접 실행 | L644–682 |
| 15 | `total_krw` 계산 (LONG/SHORT 공용) | L694–706 |
| 16 | **배치 AI 분석** (컨텍스트 생성 → `analyze_multiple` → 캐시 기록 → 섀도 로깅) | L689–808 |
| 17 | `CycleContext` 조립 | L816–836 |
| 18 | 트랙 순차 호출 (LONG → SHORT → GENERAL) | L838–849 |
| 19 | 데일리 리포트 발송 (하루 2회, 파일 기반 디듀프) | L1112–1212 |
| 20 | 메인 루프 (`--loop`) + PriceWatcher/CommandBot 기동 + 예외 복구 | L1214–1315 |
| 21 | 단발 실행 경로 | L1316–1352 |

#### 하지 않는 것
- 트랙별 매매 판단을 하지 않는다 — LONG/SHORT 진입·청산 판정은 전부 `src/cycle/`로 위임 (L839–849). **예외 1건: HALT 손절만 main.py가 직접 `execute_sell`을 호출한다** (L665).
- 상태 파일을 직접 열지 않는다 — 단 `send_daily_report_if_needed`가 `daily_report_state.json`을 `open()`으로 직접 읽고 쓴다 (L1133–1135, L1209–1210). 전용 state 모듈 없음.
- 락을 걸지 않는다.
- 워처 스레드의 생사를 감시하지 않는다 (PART3 E41).
- `--interval` 이외의 시간 설정을 env에서 읽지 않는다 — `.env`의 `INTERVAL_SEC=600`은 **main.py가 읽지 않는다** (`grep INTERVAL_SEC main.py` → 0건). 셸 런처만 쓴다.

#### 경계 — `main.py`가 `src/cycle/`에 넘기는 것

`CycleContext` (`src/cycle/__init__.py:16–56`) 필드 17개. 출처:

| 필드 | 출처 | 사이클 중 갱신되나 |
|---|---|---|
| `symbol` | `select_trading_symbol()` 반환값 (L1267/L1330) | ❌ 고정 ("pinned_symbol", L1271) |
| `dry_run` | CLI/env 확정값 (L969–1002) | ❌ |
| `balance` | `trader.get_balance()` (L628) + DRY_RUN 재동기화 (L630–634) | ❌ |
| `holdings` | `trader.get_holdings()` (L635) | ✅ **short_cycle이 덮어씀** (L133, L139) |
| `holdings_detail` | `trader.get_holdings_detail()` (L636) | ✅ **short_cycle이 덮어씀** (L134, L140) |
| `position` | `trader.get_position(symbol)` (L637) | ❌ |
| `total_krw` | L694–706 (1회 계산) | ❌ |
| `trader` | `Trader(dry_run)` (L579) — **사이클마다 신규** | ❌ |
| `ai` | `get_ai_provider()` (L569) | ❌ |
| `trading_stats` | 인자 주입 (L1281/L1344) 또는 `TradingStats()` 폴백 (L565) | — |
| `position_manager` | 인자 주입 (L1280/L1343) 또는 `PositionManager()` 폴백 (L561) | — |
| `notifier` / `logger` / `analyzer` | L1030 / `get_logger()` L552 / L578 | ❌ |
| `cycle_summary` | 지역 dict `_cycle_summary` (L538) | ✅ 세 트랙 모두 변경 |
| `short_candidates` | `symbol_selector._last_scan_top_candidates` (L1283/L1346) | ❌ |
| `short_engine` | `get_short_engine()` 싱글톤 (L814) | — |
| `entry_guard_fn` / `entry_record_fn` | `can_enter_trade` / `record_entry_attempt` 함수 참조 (L834–835) | ❌ |
| `market_context` / `decision` / `indicators` / `ai_failed` | **트랙 간 전달용 — SHORT가 쓰고 GENERAL이 읽는다** (short_cycle L117–118, L192–193 → general_cycle L25–27) | ✅ |

→ `CycleContext`는 **입력 컨테이너이자 트랙 간 출력 채널**을 겸한다. `market_context`/`decision`/`indicators`/`ai_failed` 4필드는 SHORT→GENERAL 단방향 전달 전용이고, `holdings`/`holdings_detail`은 SHORT가 **뒤늦게 갱신**한다 (LONG은 이미 옛 값을 쓴 뒤).

#### 암묵적 가정

| # | 가정 | 깨지면 |
|---|---|---|
| O01 | **운영 실행 형태는 `--loop`다** | `Dockerfile:23`/`docker-compose*.yml`/`run.sh:338`/`ops_console.sh:766`은 `--loop` 없이 뜬다. 그 경로에서는 **PriceWatcher(L1237)와 TelegramCommandBot(L1225)이 생성 자체가 안 된다.** SHORT 10초 감시·텔레그램 명령 전부 부재 (O-R01) |
| O02 | 모듈 전역은 프로세스 수명 동안 유지되고, 그 수명은 "여러 사이클"이다 | 단발 모드에서는 **1사이클 = 1프로세스**. `_trading_halted`·`_short_engine`·`_error_context`·`symbol_selector._last_scan_top_candidates`가 매번 초기화된다 (O-R03) |
| O03 | `_trading_halted`는 재시작 전까지 유지되어야 한다 (해제 코드 없음) | 해제 코드가 repo 전체에 0건(`grep "_trading_halted"` → True 대입 2곳, 읽기 1곳뿐). `--loop`에서 SYNC 오류 1회 = **영구 정지, 텔레그램 재개 명령도 없음** |
| O04 | HALT는 봇 전체에 적용된다 | `_trading_halted`를 읽는 곳은 `main.py:589` 하나뿐. **PriceWatcher는 이 변수를 모른다** (`price_watcher.py`에 `main` import 0건) → HALT 중에도 워처는 계속 매도한다 (O-R04) |
| O05 | `check_position_sync`는 사이클당 1심볼만 검사하면 된다 (L596은 `symbol` 하나) | LONG은 `LONG_SYMBOLS=KRW-BTC,KRW-ETH` 2심볼을 돌고(long_cycle L76), SHORT 분산진입은 최대 2심볼을 더 본다. **검사 대상 밖 심볼의 유령/미추적 포지션은 감지되지 않는다** |
| O06 | 사이클 시작 시 조회한 `balance`/`holdings`/`position`이 사이클 끝까지 유효하다 (L628–637 → L816–836) | 사이클은 AI 호출·다중 심볼 분석을 포함해 수 분이 걸릴 수 있다. 그 사이 워처가 매도하면 `ctx.position`은 이미 사라진 물량을 가리킨다 → `short_cycle.py:244–245`의 `sell_all` 판정 근거가 낡는다 |
| O07 | `total_krw`는 사이클 1회 계산으로 충분하다 (L694–706) | LONG 진입 → SHORT 진입이 같은 사이클에서 일어나면 SHORT는 **LONG이 이미 쓴 돈을 포함한 총자산**으로 배분을 계산한다. `calculate_buy_amount_from_decision`이 이 값을 받는다 (long_cycle:418, short_cycle:441) |
| O08 | `trader.get_holdings()` 결과는 사이클 내내 한 벌이다 | 실제로 **한 사이클에 2번 조회된다.** L635(main) → LONG이 사용(long_cycle:111), 그 뒤 short_cycle:137이 **다시 조회해 `ctx.holdings`를 덮는다.** LONG reconcile과 SHORT reconcile이 서로 다른 스냅샷을 본다 |
| O09 | DRY_RUN에서 `ctx.holdings = {}`로 만들어도 무해하다 (short_cycle:133) | LONG 트랙은 이미 실행이 끝난 뒤라 영향 없음. 그러나 **GENERAL 트랙과 이후 어떤 코드도 `ctx.holdings`를 실제 보유로 믿으면 안 된다** — 값이 트랙 실행 순서에 의존한다 |
| O10 | 배치 AI는 트랙 실행 전에 끝난다 (L689–808 → L838) | 배치 실패 시에도 `record_batch_ai_call`로 슬롯을 갱신한다(L789, 주석 "cascading AI call 방지"). 그러면 **그 시간대 정기 호출이 소진되고 트랙은 빈 캐시로 HOLD 폴백**한다 (short_cycle:359–365) |
| O11 | `short_candidates`는 이번 사이클 스캔 결과다 (L713, L1283) | `_last_scan_top_candidates`는 `symbol_selector.py:103`에서만 갱신되는데, 그 줄 앞에 **조기 return이 3개** 있다 (L69 orphan_priority, L80 position_lock, L83 scanner 비활성). 그 경로로 빠지면 **이전 사이클 후보가 그대로 남아** 배치 AI(L719)와 분산진입(short_cycle:544)에 쓰인다 (O-R05) |
| O12 | 배치 대상 심볼 수집 실패는 무시해도 된다 (L747–748 `except → print WARN`) | 컨텍스트 생성이 전부 실패하면 L806 "유효한 컨텍스트 없음 - 배치 스킵"이고, 슬롯도 갱신 안 되어 다음 사이클에 재시도된다. 여기까진 의도대로. 단 **일부만 실패하면 그 심볼은 캐시가 없는 채 슬롯만 소진**된다 |
| O13 | `run_trading_cycle`의 `position_manager`/`trading_stats` None 폴백은 도달하지 않는다 (L560–565) | 현재 호출부 2곳(L1275, L1338) 모두 주입한다. 외부 import도 0건(`grep "from main import"` → 0). **폴백이 살아나면 `TradingStats` 두 번째 인스턴스가 같은 파일을 last-write-wins로 덮는다** (PART4 §1.2 동일 지적) |
| O14 | `_recover_closing_state()`는 프로세스당 1회면 충분하다 (L1023, 루프 밖) | `--loop`에서는 부팅 1회. **단발 모드에서는 매 사이클 실행**되며, 이때 DRY_RUN 분기(L214–217)가 `actual_qty=0`을 고정하므로 **CLOSING이 남아 있으면 매번 "매도 성공"으로 간주해 `record_trade()`를 반복 호출**할 수 있다 (O-R06) |
| O15 | `_error_context`는 현재 사이클을 서술한다 (L556–557, L640–641) | 워처 스레드가 예외를 내도 이 dict를 쓰지 않는다(워처는 print만). 반대로 excepthook(L855)은 **어느 스레드 예외든 이 dict를 붙인다** → 워처 예외 리포트에 메인 사이클의 심볼/잔고가 실린다 |
| O16 | `MIN_POSITION_VALUE=5000`(L174)은 유일한 dust 기준이다 | `symbol_selector.py:64`의 주석이 이 상수를 **이름으로만 참조하고 실제로는 `qty <= 0`만 검사한다**(L66). 두 곳의 판정 기준이 다르다 |
| O17 | `CANDLE_4H_SECONDS`(L180)는 쓰인다 | **참조 0건.** `grep -rn CANDLE_4H_SECONDS` → 정의 1건뿐. 4H 계산은 전부 `entry_state_manager.py`가 한다. 데드 상수 |
| O18 | `load_dotenv()`(L864)는 모든 env 소비보다 먼저 실행된다 | **아니다.** L62–106의 import가 먼저 실행되고, 그 안에 모듈 레벨 env 읽기가 3건 있다: `src/paths/paths.py:20` `ARCHIVE_DIR`, `src/error_reporter.py:25` `ERROR_REPORT_DIR`, `src/state/short_guardrail_state.py:33` `DAILY_TRADE_LIMIT`(=`SHORT_DAILY_TRADE_LIMIT`). Docker는 `--env-file`로 `os.environ`을 미리 채우므로 가려져 있다. **`.env`만 두고 `python main.py`로 돌리면 이 3개는 기본값으로 고정된다** (현재 `.env`에 셋 다 없어 실피해 없음. `.env.example:163`에는 `SHORT_DAILY_TRADE_LIMIT=20`이 있다 — 하방방어 한도) |

#### 데드 코드 / 도달 불가 (main.py)
| 대상 | 근거 |
|---|---|
| `CANDLE_4H_SECONDS` (L180) | 참조 0건 |
| `_original_call_get` / `_original_call_post` (L45–46) | 저장만 하고 복원하는 코드 0건 |
| `_pick_rsi` (L125) / `_norm_expected_gain` (L141) | **`short_cycle.py:32,46`에 동일 함수가 복사돼 있고, main.py 쪽은 호출부 0건** (`grep "_pick_rsi(" main.py` → 정의 1건). long_cycle.py:34에도 세 번째 사본이 있다 (RSI 키 후보가 `('RSI',)` 하나뿐이라 **short 사본과 동작이 다름**) |
| `scan_and_select_coin()` (L1048–1110) | `--multi` 플래그 전용. 어떤 런처도 `--multi`를 넘기지 않는다 (`grep -- "--multi" run.sh Dockerfile docker-compose*` → 0건) |
| `check_position_sync`의 `exchange_qty`/`exchange_value`/`has_exchange_position` DRY_RUN 대입 (L350–352) | L354에서 즉시 `return True, ""` → 계산값 미사용 |
| `--dry-run` 플래그 (L891–896) | `default=None`이며 셸 런처들은 `--dry-run` 또는 `--live`를 py_flag로 넘긴다(run.sh:265) — 도달함. 단 `Dockerfile:23`/`docker-compose*.yml`은 아무 플래그도 안 넘겨 **env `DRY_RUN`만으로 결정**된다 (L1000–1002) |

---

### 1.2 `src/cycle/__init__.py` (73줄)

#### 책임
- `CycleContext` dataclass (L16–56) — 트랙 공유 컨텍스트
- `CycleResult` 상수 클래스 (L58–61) — `CONTINUE` / `RETURN` 문자열 2개
- `TrackResult` dataclass (L64–68)
- `print_cycle_summary()` (L71–73)

#### 하지 않는 것
- 트랙 실행 순서를 모른다. 순서는 `main.py:839–849`에 하드코딩돼 있다.
- 트랙 등록·조회 메커니즘이 없다. 레지스트리도 플러그인 지점도 없다.
- 어떤 검증도 하지 않는다. 필드 기본값과 타입 힌트(`Any` 9개)뿐.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| O19 | 트랙 결과는 "계속" / "사이클 종료" 두 값이면 충분하다 (L60–61) | "이 트랙만 스킵하고 다음 트랙" 을 표현할 수 없다. 실제로 short_cycle이 `market_data_fail`에 `RETURN`을 쓴다(L98) → **시장 데이터 1회 실패가 GENERAL 트랙까지 통째로 날린다** |
| O20 | `TrackResult.reason`은 소비된다 | `main.py:840,845`는 `.action`만 본다. `reason` 문자열 15종이 전부 **버려진다** (`grep "\.reason" main.py` → 트랙 결과에 대한 참조 0건) |
| O21 | `ctx` 필드는 트랙 간 읽기 전용이다 | 아니다. `holdings`/`holdings_detail`(short_cycle:133–140), `cycle_summary`(3트랙 전부), `market_context`/`decision`/`indicators`/`ai_failed`(short_cycle:117–118,192–193)가 쓰기 대상. **어느 필드가 쓰기 가능한지 표시가 없다** |
| O22 | `print_cycle_summary()`는 사이클당 1회 호출된다 | 호출부 3곳: `general_cycle.py:37`, `short_cycle.py:257`, `short_cycle.py:503`, `short_cycle.py:626`. **SHORT가 RETURN하면 GENERAL이 안 돌므로 각각 1회씩만 찍히지만, 함수 사본이 `main.py:547`에도 있다**(`_print_cycle_summary`, 호출부 0건 — 데드) |

---

### 1.3 `src/cycle/long_cycle.py` (490줄)

#### 책임
`run(ctx)` (L47) → `long_strategy.symbols` 전 심볼에 대해 `_run_long_symbol()` (L90) 반복. 심볼당 순서:
1. `MarketAnalyzer` 신규 생성 (L94) — **심볼마다 새 인스턴스**
2. LONG state 로드 + 노출 계산 (L97–102)
3. reconcile (DRY_RUN은 스킵, L105–129)
4. 멀티포지션 reconcile — **첫 심볼에서만** (L160–170)
5. LONG 전용 AI (스로틀/캐시, L178–250)
6. EXIT 체크 → 부분매도 또는 전량매도 (L255–337)
7. DCA 체크 (L342–371)
8. ENTRY 체크 (L376–488)

#### 하지 않는 것
- `ctx.symbol`(사이클 pinned 심볼)을 **쓰지 않는다.** LONG은 `LONG_SYMBOLS` env로 자기 심볼 목록을 따로 갖는다(`long_strategy.symbols`, L76). → **사이클의 "한 심볼" 개념과 무관하게 돈다.**
- `ctx.analyzer`를 쓰지 않는다. 자체 `MarketAnalyzer`를 만든다 (L94).
- `ctx.position`을 쓰지 않는다. 매도 수량은 state의 `quantity`를 쓴다 (L269).
- `set_closing()`의 반환값을 검사하지 않는다 (L313).
- 4H 캔들 가드를 쓰지 않는다 — `ctx.entry_guard_fn`은 SHORT만 호출한다(short_cycle:413).
- 예외를 위로 던지지 않는다 — `run()` 전체가 try로 감싸여 있다 (L64–84).

#### 경계
| 호출 | 대상 | 라인 |
|---|---|---|
| `executor.execute_sell` | partial / 전량 | 280, 316 |
| `executor.execute_buy` | DCA / 신규 | 352, 457 |
| `long_position_state` | `load_position`/`reconcile_position`/`record_partial_tp`/`set_closing`/`record_dca_fill`/`init_dca_info` | 97, 122, 300, 313, 361, 471 |
| `ctx.logger.log_cycle_end` | 4개 RETURN 지점 전부 | 307, 332, 368, 478 |
| `get_long_manager().reconcile_all` | 멀티포지션 | 163 |

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| O23 | LONG 트랙 예외는 사이클을 죽이면 안 된다 (L81–84 `except Exception`) | **SIGALRM `TimeoutError`도 여기서 잡힌다.** `TimeoutError`는 `OSError` → `Exception` 하위. alarm은 one-shot이라 한 번 삼켜지면 재발화하지 않는다 → **5분 상한이 사라진다** (O-R07) |
| O24 | 심볼 루프는 조기 종료해도 된다 (L77–79) | 첫 심볼(`KRW-BTC`)이 매매에 성공하면 `RETURN` → **두 번째 심볼(`KRW-ETH`)은 그 사이클에 아예 평가되지 않는다.** 청산 조건 충족 중이어도 다음 사이클까지 대기 |
| O25 | 멀티포지션 reconcile은 첫 심볼에서 한 번만 하면 된다 (L160) | 첫 심볼 처리 중 `RETURN`이 나면(L308/333/369/479) **그 사이클에는 멀티 reconcile이 이미 끝난 뒤**라 무해. 반대로 첫 심볼이 예외로 죽으면 멀티 reconcile도 건너뛴다 |
| O26 | `long_state`는 EXIT 시점까지 유효하다 (L97 로드 → L255 사용) | 그 사이에 reconcile이 파일을 바꾸면 L132가 재로드한다. **단 `reconcile_result == KEEP`이면 재로드하지 않는다**(L131 가드) — DRY_RUN은 항상 KEEP이므로(L107) 재로드 없음 |
| O27 | `_sell_qty`(L269)는 state 수량이고 그게 실제 잔량이다 | DCA·부분익절 이력이 반영된 값이라는 전제. PART4 A04(`record_dca_fill`이 부분매도분을 되살린다)와 직결 |
| O28 | `long_strategy` 싱글톤의 `dry_run`은 첫 호출로 확정된다 (`long_track.py:1140–1143`) | `get_long_strategy(dry_run=...)`가 **두 곳에서 호출된다**: `main.py:709`, `long_cycle.py:54`. 인자는 같지만 **첫 호출만 반영**된다는 사실이 코드에 드러나 있지 않다 |
| O29 | LONG 심볼과 SHORT 심볼은 겹치지 않는다 | `.env`: `LONG_SYMBOLS=KRW-BTC,KRW-ETH`, `SHORT_EXCLUDE_SYMBOLS=KRW-XRP,KRW-DOGE`. **SHORT 스캐너 exclude에 BTC/ETH가 없다** → 스캐너가 BTC를 고르면 같은 심볼을 두 트랙이 동시에 잡는다. PART3 §2가 "확인 필요"로 남긴 항목이며, **이번 감사에서 `.env` 수준의 차단이 없음을 확인했다** (O-R08) |
| O30 | `_pick_rsi`(L34)는 다른 트랙 것과 같다 | 다르다. long은 `'RSI'` 키 1개만(L38), short는 5개 후보(`short_cycle.py:36`). **같은 지표 dict에서 LONG만 RSI를 못 찾을 수 있다** → `should_run_ai(..., None)` → RSI 패닉콜 비활성 |

---

### 1.4 `src/cycle/short_cycle.py` (631줄)

#### 책임
`run(ctx)` (L61) 순서:
1. 시장 데이터 수집 → `ctx.market_context`/`ctx.indicators` 설정 (L79–118)
2. LIVE 가드 (`apply_live_guard`) + reconcile (L123–169)
3. 청산 체크 `_check_short_exit` (L181–184)
4. AI 분석 `_run_short_ai` → `ctx.decision`/`ctx.ai_failed` 설정 (L189–193)
5. 진입 체크 `_check_short_entry` (L198–200)
6. 분산 진입 `_check_diversified_entry` (L205–207)

#### 하지 않는 것
- **예외를 잡지 않는다.** `run()`에 top-level try가 없다. `try`는 L80(시장데이터)과 L309/324(AI) 두 군데뿐. 그 밖의 예외는 `run_trading_cycle` → `main()`의 `except Exception`(L1299)까지 올라간다.
- 4H 캔들 가드를 직접 구현하지 않는다 — `ctx.entry_guard_fn`(=`can_enter_trade`)을 호출한다 (L413).
- `set_closing()` 반환값을 검사하지 않는다 (L238) — PART3 X-01.
- `ctx.analyzer`를 그대로 쓴다 (L81) — LONG과 달리 자체 analyzer를 만들지 않는다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| O31 | 시장 데이터 실패는 사이클 전체를 끝낼 사유다 (L98 `RETURN`) | GENERAL 트랙이 스킵되어 **`log_cycle_end`도 `print_daily_summary`도 실행되지 않는다.** 로그상 사이클이 "끝나지 않은" 것으로 남는다 (O-R09) |
| O32 | `sys.exit(1)`은 안전한 정지다 (L124–126, `EXIT_TEST_FLAGS`) | `SystemExit`는 `BaseException`이라 `main.py:1299`의 `except Exception`이 **잡지 못한다** → `--loop` 프로세스가 그 자리에서 죽는다. 셸 `while true` 래퍼가 있으면 재시작되고 **같은 조건에서 무한 재시작 루프**가 된다. 텔레그램 종료 알림(L1297)도 없다 (O-R10) |
| O33 | reconcile은 LIVE에서만 필요하다 (L131–135) | DRY_RUN에서는 `ctx.holdings={}`로 만들고 스킵. **DRY_RUN 관찰 기간 내내 SHORT reconcile 경로가 0회 실행**된다 (PART3 E04와 결합) |
| O34 | 청산 체크는 진입 체크보다 먼저 와야 한다 (L181 → L198) | 순서는 지켜진다. 단 `has_position()`이 False면 청산 체크 자체를 안 하므로, **워처가 in-memory 포지션을 지운 직후(PART3 X-03)라면 청산도 진입도 아무 일도 안 일어난다** |
| O35 | `ctx.position`은 SHORT 포지션 심볼의 잔고다 (L233, L244–245) | `ctx.position`은 **사이클 pinned 심볼**의 잔고(main.py:637)다. `pos.symbol != ctx.symbol`이면 CROSS_SYMBOL_GUARD(L217–221)가 `should_exit=False`로 막아 현재는 성립. **가드가 없어지면 다른 심볼 수량으로 `sell_all`을 결정한다** |
| O36 | AI 분석은 매 사이클 필요하다 (L300) | `should_run_ai`가 `THROTTLED`면 캐시를 쓰고, 캐시가 없으면 `create_fallback_decision`(L359)으로 HOLD. **HOLD 폴백도 `ctx.decision`에 들어가 GENERAL이 "AI 판단"으로 출력한다**(general_cycle:57 `ai_action=HOLD`) |
| O37 | 캐시된 결정은 실시간 지표와 같은 시점의 것이다 | 분산진입(L562)은 캐시만 쓰고 **RSI는 아예 `None`을 기록한다**(L595 주석 "캐시 기반이므로 실시간 RSI 불가"), `volatility_pct=0`(L602). → `entry_meta`가 진입 심볼별로 품질이 다르다 |
| O38 | 진입 성공 = 사이클 종료여도 된다 (L504, L627) | 진입 직후 `RETURN` → GENERAL 스킵 → `log_cycle_end` 없음(O-R09). 또한 **같은 사이클에서 두 번째 SHORT 슬롯을 채울 수 없다** (`SHORT_MAX_POSITIONS=2`인데 사이클당 최대 1진입) |
| O39 | 분산 진입은 `SHORT_DIVERSIFY_ENABLED`로만 통제된다 (L535–537) | `.env`에 이 키가 없어 기본 `false`. **`SHORT_MAX_POSITIONS=2`는 이미 설정돼 있다** → 플래그 하나로 PART3 X-05(워처 감시 사각지대)가 열린다 |

---

### 1.5 `src/cycle/general_cycle.py` (103줄)

#### 책임
- `ctx.decision`이 있으면 HOLD 사유 분석 출력 (`_handle_hold`, L45–103)
- 사이클 요약 출력 (L37) + `log_cycle_end()` (L38) + `print_daily_summary()` (L40)

#### 하지 않는 것
- 매매하지 않는다. 파일 헤더(L8)가 "Task 2-A-2: BUY/SELL 핸들러 제거"라고 밝힌다. `execute_buy`/`execute_sell` 호출 0건.
- 4H 캔들 가드를 하지 않는다 — short_cycle로 이동됨 (L9).
- 상태를 쓰지 않는다.
- **자기 입력을 만들지 않는다.** `ctx.decision`/`ctx.indicators`는 전부 SHORT가 채워준 것 (L20 주석 명시).

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| O40 | GENERAL 트랙은 **항상 마지막에 실행되어 사이클을 닫는다** | `log_cycle_end`(L38) + `print_daily_summary`(L40)가 여기에만 있다. **LONG이 RETURN하면 long_cycle이 자체 `log_cycle_end`를 부르지만 `print_daily_summary`는 안 부른다. SHORT가 RETURN하면 둘 다 없다** (O-R09) |
| O41 | `decision is None`은 정상 스킵이다 (L30–32) | SHORT가 시장데이터 실패로 RETURN하면 GENERAL은 아예 호출되지 않으므로 이 분기는 **`short_engine.enabled=false` 같은 경우에만** 도달한다. 그때도 사이클 마감 로그가 안 나온다(L32에서 조기 return) |
| O42 | `indicators.get('RSI', 0)`은 숫자다 (L56 `:.1f` 포맷) | `MarketContext.indicators`에 RSI가 문자열 `'N/A'`로 들어오면 **포맷 예외**. long_cycle:39가 `'N/A'`를 명시적으로 걸러내는 것으로 보아 그런 값이 실제로 존재한다. 여기엔 가드가 없다 |

---

### 1.6 `src/cycle/symbol_selector.py` (307줄)

#### 책임
`select_trading_symbol()` (L21) — 6가지 source로 심볼 1개 결정: `orphan_priority`(L69) / `position_lock`(L80) / `fallback`(L83, L166) / `sticky_hold`(L153, L224, L247, L288) / `scanner`·`priority`(L183, L203, L215, L238, L262, L281).

#### 하지 않는 것
- 거래하지 않는다. 조회·판정만.
- 예외를 잡지 않는다. `scanner.scan_with_meta()`(L101)가 던지면 그대로 위로 → `main()`의 `except Exception`(L1299). **`signal.alarm` 밖이다** (main.py:1267 vs alarm at 1274) → O-R11.

#### 상태 소유권
- **쓰기**: 모듈 전역 `_last_scan_top_candidates`(L18) + `short_scan_state`(파일, L159/173/194/206/228/252/271).
- **읽기**: `main.py:1283`, `main.py:1346` (모듈 속성 직접 접근 — 접근자 함수 없음).

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| O43 | `_last_scan_top_candidates`는 매 호출마다 갱신된다 | L103은 조기 return 3개(L69/L80/L83) 뒤에 있다. **갱신 안 되고 이전 값이 남는다.** 이 값을 읽는 `main.py:1283`은 그 사실을 모른다 (O-R05) |
| O44 | 심볼 선택은 사이클 시작 전 1회다 (main.py:1267) | 성립. 단 **`signal.alarm` 밖**이라 여기서 멈추면 5분 타임아웃이 걸리지 않는다 (O-R11) |
| O45 | `short_engine.get_position()`(L54, L190)은 in-memory 상태다 | 워처 스레드가 같은 객체를 만진다. **심볼 선택 판정 중에 포지션이 사라지면 `position_lock`이 풀려 다른 심볼로 전환된다** — PART3 §4.1의 `ShortEngine._position` 무보호 공유 |

---

## 2. 실행 형태 — 런처 전수 (사실)

`grep -rn "main.py" Dockerfile docker-compose*.yml run.sh scripts/ops/*.sh README.md docs/`

| 런처 | 실행 문자열 | `--loop` | PriceWatcher | CommandBot | 사이클 간격 |
|---|---|---|---|---|---|
| `Dockerfile:23` | `while true; do python main.py --symbol KRW-BTC; sleep ${INTERVAL_SEC}; done` | ❌ | ❌ | ❌ | `INTERVAL_SEC`=600s |
| `docker-compose.yml:12–16` | 동일 (+ tee 로그) | ❌ | ❌ | ❌ | `INTERVAL_SEC` |
| `docker-compose.prod.yml:19–23` | 동일 | ❌ | ❌ | ❌ | `INTERVAL_SEC` |
| `run.sh:338` | `while true; do ... python main.py ${py_flag} --symbol '$SYMBOL'; sleep ${INTERVAL_SEC}; done` | ❌ | ❌ | ❌ | `INTERVAL_SEC` (run.sh:54 기본 1800) |
| `scripts/ops/ops_console.sh:766` | 동일 + `telegram_command_bot.py`를 **별도 프로세스로** 백그라운드 기동 | ❌ | ❌ | ✅ (별도 프로세스) | `INTERVAL_SEC` |
| `README.md:67` | `while true; do cd /app && python main.py --loop --symbol KRW-BTC; sleep 5; done` | ✅ | ✅ | ✅ | `args.interval` **기본 30분** |
| `docs/work_order/STRATEGY-REBUILD-MASTER-R01.md:97` | 동일 | ✅ | ✅ | ✅ | 30분 |

**확인된 사실 4가지.**

1. **`--loop`를 쓰는 것은 문서(README, 워크오더) 뿐이고, repo의 실행 스크립트는 전부 단발 모드다.** (추정: NAS 운영 컨테이너는 README 명령으로 수동 기동됐고 스크립트 쪽은 갱신되지 않았다. 컨테이너 실제 command는 이번 감사 범위 밖 — 로컬 파일만 확인)
2. **`.env`의 `INTERVAL_SEC=600`(10분)은 main.py가 읽지 않는다.** 단발 모드에서만 셸이 쓴다. `--loop` 모드의 간격은 `argparse` 기본값 30분(main.py:888)이며 README 명령은 `--interval`을 넘기지 않는다. → **같은 봇의 사이클 주기가 런처에 따라 10분 vs 30분이다.**
3. **단발 모드에서는 `--loop` 블록 전체(main.py:1214–1315)가 실행되지 않는다.** 그 안에 있는 것: PriceWatcher 기동, CommandBot 기동, 시작 알림(`send_startup_message`, L1250), KeyboardInterrupt 처리, 루프 레벨 예외 복구 + `save_error_report`(L1303) + dedup 알림(L1306).
4. **단발 모드는 `run.sh:338`처럼 `sleep`이 셸에 있으므로, 사이클이 죽어도 셸이 계속 돈다.** 반대로 `--loop` 모드에서 `sys.exit(1)`(short_cycle:126)이나 uncaught `BaseException`이 나면 **README 명령의 `sleep 5` 래퍼가 5초 뒤 재시작**한다.

---

## 3. 전역 상태 전수

### 3.1 `main.py` 모듈 레벨 변수 (7개)

| 변수 | 정의 | 종류 | 읽는 곳 | 쓰는 곳 | `global` 선언 |
|---|---|---|---|---|---|
| `_original_call_get` / `_original_call_post` | L45–46 | 함수 참조 | **0곳** | L45–46만 | — |
| `_error_context` | L109 | dict (가변) | `get_error_context()` L166 → `install_excepthook` L855, `save_error_report` L1303 | `run_trading_cycle` L556–557, L640–641 | L525 (**불필요 — 재바인딩 없음, 항목 대입뿐**) |
| `_trading_halted` | L170 | bool | `run_trading_cycle` L589 | `check_position_sync` L382, L454 | L334, L586 |
| `_halt_reason` | L171 | str | `run_trading_cycle` L590 | `check_position_sync` L383, L455 | L334, L586 |
| `MIN_POSITION_VALUE` | L174 | int 상수 | `check_position_sync` L360 | — | — |
| `CANDLE_4H_SECONDS` | L180 | int 상수 | **0곳 (데드)** | — | — |
| `_short_engine` | L183 | `ShortEngine` 싱글톤 | `get_short_engine()` L189 | `get_short_engine()` L190 | L188 |

`get_short_engine()` 호출부 6곳: L715(배치 쿨다운 필터), L814(ctx 조립), L1156(데일리 리포트), L1238(**워처 주입**), L1267·L1330(심볼 선택). → **메인 사이클과 워처 스레드가 같은 객체를 본다** (PART3 E34 재확인).

### 3.2 `main.py` 밖의 전역 — 오케스트레이션이 실제로 의존하는 것 (12개)

`grep -rn "^\s*global " --include="*.py" .` 결과 중 실행 경로에 있는 것:

| 전역 | 파일 | 성격 | 오케스트레이션에서의 접점 |
|---|---|---|---|
| `_last_scan_top_candidates` | `symbol_selector.py:18` | list | **`main.py:1283,1346`이 모듈 속성으로 직접 읽는다** (접근자 없음) |
| `_long_strategy` | `long_track.py:1126` | 싱글톤 | `main.py:709`, `long_cycle.py:54` — `dry_run`은 첫 호출만 반영 |
| `_scanner_instance` | `short_symbol_scanner.py:435` | 싱글톤 | `main.py:1026` |
| `_long_state_manager` | `long_state.py:241` | 싱글톤 | `main.py:419` |
| `_long_manager` / `_short_manager` | `multi_positions.py:503–504` | 싱글톤 ×2 | `long_cycle.py:161`, `short_cycle.py:159` |
| `_logger_instance` | `logger.py:256` | 싱글톤 | `main.py:337,552` — **워처/메인 공유, `logging` 내부 락 있음** |
| `_alert_dedup` | `alert_dedup.py:299` | 싱글톤 (파일 영속) | `send_deduped_alert` 호출 7곳 |
| `_tracker_instance` | `news_block_tracker.py:194` | 싱글톤 | `main.py:75` import만, 호출 0건 |
| `_saved_this_cycle` | `error_reporter.py:34` | bool | `main.py:528` `reset_cycle_flag()` — **사이클당 에러 리포트 1건 제한** |
| `_min_order_warned` / `_multi_position_warned` | `config.py:199,250` | dict | 경고 1회 제한 |
| `_cooldown_parse_warned` | `groq_provider.py:20`, `gemini_provider.py:21` | bool ×2 | 경고 1회 제한 |
| `_shadow_provider` / `_shadow_provider_init_failed` | `shadow_logger.py:34–35` | 섀도 AI | `main.py:795` |

**→ "사이클당 1회" 의미를 갖는 전역이 4개다** (`_saved_this_cycle`, `_min_order_warned`, `_multi_position_warned`, `_cooldown_parse_warned`). 이들은 **프로세스가 여러 사이클을 산다는 전제**로 쓰이며, 그중 리셋 함수가 있는 것은 `_saved_this_cycle` 하나뿐(`reset_cycle_flag`, main.py:528). 나머지 3종은 프로세스당 1회 경고다. 단발 모드에서는 전부 매 사이클 초기화된다.

### 3.3 파일 기반 상태 — 오케스트레이션이 직접 여는 것

| 파일 | 여는 코드 | 전용 모듈 |
|---|---|---|
| `archive/state/daily_report_state.json` | `main.py:1133–1135` (읽기), `L1209–1210` (쓰기) — `json.load`/`json.dump` 직접 | **없음** |
| `archive/state/entry_state.json` | `entry_state_manager.py:80,157` | ✅ 있음 |
| `archive/state/ai_throttle_state.json` | `ai_throttle_state.py:83,121` | ✅ 있음 |
| `archive/state/short_scan_state.json` | `short_scan_state.py` | ✅ 있음 |

`daily_report_state.json`은 state 모듈 없이 main.py가 직접 다루는 **유일한 상태 파일**이다. 원자적 쓰기 아님(`open()` + `json.dump`, L1209–1210), 예외는 `except: pass`(L1139–1140) 또는 print(L1212).

---

## 4. 사이클 실행 순서와 조건부 분기

### 4.1 순서 (사실)

```
main()                                              main.py:852
├─ install_excepthook / SIGALRM 핸들러 등록          855, 861
├─ load_dotenv()                                    864
├─ argparse + LIVE 가드 3중 + DRY_RUN 확정           866–1007
├─ TradingStats() / _recover_closing_state()        1020, 1023   ← 프로세스당 1회
├─ scanner / notifier / position_manager 생성        1026–1033
└─ [--loop 인 경우만] CommandBot / PriceWatcher 기동  1222–1245
   └─ while True:                                   1252
      ├─ send_daily_report_if_needed()              1255  ◄── alarm 밖
      ├─ select_trading_symbol(...)                 1267  ◄── alarm 밖 (스캐너 네트워크 호출 포함)
      ├─ signal.alarm(300)                          1274
      ├─ run_trading_cycle(...)                     1275
      └─ signal.alarm(0) / sleep(interval*60)       1289, 1291

run_trading_cycle()                                 main.py:503
├─ reset_cycle_flag() / ohlcv_cache.set_cycle()     528, 533
├─ AI provider 초기화 (실패 시 return)               568–576
├─ Trader / MarketAnalyzer / Database 생성           578–580
├─ log_cycle_start                                  583
├─ if _trading_halted: return                       589–593        ① 조기 종료
├─ check_position_sync → 불일치면 return             596–609        ②
├─ trading_stats.is_trading_allowed → 불가면 return  612–625        ③
├─ balance/holdings/holdings_detail/position 조회    628–637
├─ if position > 0 and pm.has_position:
│   └─ 손절 발동 시 execute_sell(HALT) → return      644–682        ④  (DRY_RUN 도달 불가 — PART3 X-02)
├─ total_krw 계산                                    694–706
├─ 배치 AI (TIME_SCHEDULED 일 때만)                  721–808
├─ CycleContext 조립                                 816–836
├─ long_cycle.run(ctx)   → RETURN이면 return         839–841       ⑤
├─ short_cycle.run(ctx)  → RETURN이면 return         844–846       ⑥
└─ general_cycle.run(ctx)                            849
```

### 4.2 조기 종료 지점 전수 (15곳)

| # | 위치 | 조건 | 이후 스킵되는 것 |
|---|---|---|---|
| 1 | main.py:576 | AI provider 초기화 실패 | 사이클 전체 (log_cycle_start 이전) |
| 2 | main.py:593 | `_trading_halted` | 전 트랙 |
| 3 | main.py:609 | SYNC 불일치 | 전 트랙 |
| 4 | main.py:625 | 일일 손실 한도 | 전 트랙 |
| 5 | main.py:682 | HALT 손절 실행 후 | 배치 AI + 전 트랙 |
| 6 | long_cycle:276 | `partial_qty=0` | **`CONTINUE`** — 사이클은 계속 |
| 7 | long_cycle:308 | LONG TP 부분익절 성공 | SHORT + GENERAL |
| 8 | long_cycle:333 | LONG 전량청산 성공 | SHORT + GENERAL |
| 9 | long_cycle:369 | LONG DCA 성공 | SHORT + GENERAL |
| 10 | long_cycle:479 | LONG 신규진입 성공 | SHORT + GENERAL |
| 11 | short_cycle:98 | 시장 데이터 수집 실패 | GENERAL (+ SHORT 나머지 전부) |
| 12 | short_cycle:258 | SHORT 청산 성공 | GENERAL |
| 13 | short_cycle:417 | 4H 캔들 가드 차단 | **`CONTINUE`** — 사이클은 계속 |
| 14 | short_cycle:504 | SHORT 진입 성공 | GENERAL |
| 15 | short_cycle:627 | SHORT 분산진입 성공 | GENERAL |

→ **7–10번(LONG 매매 성공 4종)이 SHORT 청산 체크를 통째로 건너뛴다.** LONG과 SHORT는 서로 다른 심볼을 다루므로 "LONG이 매매했으니 이번 사이클은 끝"이라는 판단이 SHORT 포지션의 SL/TP/타임아웃 평가를 미룬다. → O-R02.

### 4.3 예외 경계 (한 트랙 예외가 어디까지 가나)

| 발생 위치 | 잡히는 곳 | 결과 |
|---|---|---|
| `long_cycle` 내부 어디든 | `long_cycle.py:81` `except Exception` | LONG만 실패, **SHORT/GENERAL 정상 진행** |
| `short_cycle` 시장데이터 | `short_cycle.py:95` | `RETURN` → GENERAL 스킵 |
| `short_cycle` AI 호출 | `short_cycle.py:324` | fallback decision, 계속 진행 |
| `short_cycle` **그 밖** (reconcile, 청산, 진입, 분산진입) | ❌ 없음 → `run_trading_cycle` → `main()` L1299 | **사이클 전체 중단 + `interval`분 대기** |
| `general_cycle` 내부 | ❌ 없음 → 동상 | 사이클 중단 |
| `select_trading_symbol` | ❌ 없음 → `main()` L1299 | 사이클 중단, **alarm 미적용** |
| `send_daily_report_if_needed` 내부 조회 | `main.py:1174` | fallback, 계속 |
| `short_cycle.py:126` `sys.exit(1)` | **어디서도 안 잡힘** (`SystemExit`는 `BaseException`) | 프로세스 종료 (O-R10) |
| SIGALRM `TimeoutError` | 발화 시점의 **가장 가까운 `except Exception`** — `long_cycle:81`, `short_cycle:95/324`, `main.py:534/747/801/1174/243/282` 중 하나 | 삼켜지면 5분 상한 소멸 (O-R07) |

**비대칭이 명확하다: LONG 트랙만 전체를 try로 감싼다.** SHORT는 두 조각만, GENERAL은 전무.

---

## 5. 타이머·스케줄 계열 전수

| 계열 | 구현 | 시간 기준 | 소유자 |
|---|---|---|---|
| ① 사이클 간격 | `time.sleep(args.interval * 60)` (main.py:1291, 1315) — `--loop`<br>`sleep ${INTERVAL_SEC}` (셸) — 단발 | 상대 시간 | main.py / 셸 |
| ② AI 배치 슬롯 | `AI_SCHEDULED_MINUTE=1` → `_compute_scheduled_slot()` (`ai_throttle_state.py:134–146`) | `datetime.now()` **로컬** | `ai_throttle_state` |
| ③ 4H 캔들 가드 | `get_4h_candle_key()` (`entry_state_manager.py:21–48`) — `(hour//4)*4` | `datetime.now()` **로컬** (docstring L26: "KST 기준으로 계산") | `entry_state_manager` |
| ④ 데일리 리포트 | `now.hour == 0/12 and now.minute < 30` (main.py:1121–1122) | `datetime.now()` **로컬** | main.py |
| ⑤ 사이클 타임아웃 | `signal.alarm(300)` (main.py:1274, 1337), 핸들러 L858–859 | OS 타이머, **메인 스레드 전용** | main.py |
| ⑥ 워처 폴링 | `SHORT_WATCH_INTERVAL_SEC=10` (`price_watcher.py:32`) | 상대 시간 | PriceWatcher 스레드 |

부가 타이머(오케스트레이션 밖): `GROQ_COOLDOWN_SEC=60`, `ALERT_DEDUP_SEC=1800`, `SHORT_SCAN_STICKY_MINUTES=120`, `TRADE_CONFIRM_TIMEOUT_SEC=20`, `SHORT_MAX_HOLD_MINUTES=120`, `LONG_BUY_COOLDOWN_HOURS=24`, `scan_interval=3600`(main.py:1043, `--multi` 전용 데드).

### 5.1 시간대 취급 (사실)

- **repo 전체에서 `datetime.utcnow()` / `tzinfo` / `astimezone()` / `ZoneInfo` 사용 0건** (`grep -rn "utcnow\|astimezone\|tzinfo\|ZoneInfo" main.py src/cycle/ src/state/`).
- 모든 시각 로직은 **naive `datetime.now()`** = 컨테이너 로컬 타임존.
- 타임존을 주입하는 곳은 **`run.sh:328` `-e "TZ=Asia/Seoul"` 하나뿐**. 주석 L326: "P1-611: TZ=Asia/Seoul로 KST 타임존 설정".
- **`Dockerfile` / `docker-compose.yml` / `docker-compose.prod.yml`에는 `TZ` 설정이 없다** (`grep -n "TZ" Dockerfile docker-compose*.yml` → 0건). `.env`에도 없다.

→ **`docker compose up`으로 뜨면 컨테이너는 UTC로 돈다.** 그 상태에서:
- ③ 4H 캔들 경계가 KST 기준 00/04/08/12/16/20시가 아니라 **09/13/17/21/01/05시**가 된다 (KST 환산). docstring이 약속한 "KST 기준"이 깨진다.
- ④ 데일리 리포트가 KST 09:00 / 21:00에 발송된다.
- ② AI 배치 슬롯은 분 단위라 영향 없음.
- PART3 E15(`trader.py`의 업비트 `created_at` 타임존 보정이 "컨테이너 로컬=KST"를 전제)가 함께 깨진다.

→ **O-R12.**

### 5.2 SIGALRM 커버리지 (사실)

`signal.alarm(300)`은 `run_trading_cycle()` **만** 감싼다 (main.py:1274–1289).

| alarm 밖에서 실행되는 것 | 라인 | 네트워크 호출 |
|---|---|---|
| `send_daily_report_if_needed()` | 1255 | `pyupbit.get_current_price` × 보유종목 수, 텔레그램 발송 |
| `Trader(dry_run).get_holdings()` (pre_holdings) | 1265 | 업비트 잔고 조회 |
| `select_trading_symbol()` → `scanner.scan_with_meta()` | 1267 | **전 종목 스캔** (`SHORT_SCAN_TOP_N=20`, `lookback 24h`) |
| `scan_and_select_coin()` (`--multi`) | 1260 | CoinScanner 전체 스캔 |
| `time.sleep(interval*60)` | 1291 | — |

pyupbit 몽키패치(main.py:48–56)가 HTTP 타임아웃 15초를 보장하므로 개별 호출은 무한 대기하지 않는다. 그러나 **호출 횟수 상한이 없어 총 소요시간 상한도 없다.** → O-R11.

---

## 6. PriceWatcher와의 관계

### 6.1 기동 (사실)

```python
# main.py:1233–1245  — if args.loop: 블록 안
from src.price_watcher import PriceWatcher
_watcher_trader   = Trader(dry_run=dry_run)                                    # L1235
_watcher_executor = OrderExecutor(_watcher_trader, trading_stats,
                                  position_manager, notifier)                  # L1236
price_watcher = PriceWatcher(
    short_engine=get_short_engine(),   # ← 싱글톤, 메인과 동일 객체
    order_executor=_watcher_executor,  # ← 워처 전용
    trader=_watcher_trader,            # ← 워처 전용 (메인은 L579 사이클마다 신규)
    trading_stats=trading_stats,       # ← 동일 인스턴스
    notifier=notifier,                 # ← 동일 인스턴스
    dry_run=dry_run,
)
price_watcher.start()                                                          # L1245
```

`price_watcher.stop()` 호출부: **`main.py:1294` 한 곳 — `except KeyboardInterrupt` 경로에만.** 일반 예외 경로(L1299–1315)에도, `--loop`가 아닌 경로에도 없다.

### 6.2 넘기는 객체의 공유 여부

PART3 §1.3의 표를 오케스트레이션 관점에서 재확인한 결과 **동일**하다. 추가로 확인한 것:

| 항목 | 사실 | 근거 |
|---|---|---|
| `ShortEngine` 싱글톤 | 메인·워처 동일 객체 | `main.py:189–191` + L814 / L1238 |
| `Trader` | **별개** — 워처는 프로세스당 1개, 메인은 사이클마다 신규 | L1235 vs L579 |
| `TradingStats` / `PositionManager` / `TelegramNotifier` | 동일 인스턴스 | L1020/L1033/L1030 → L1236, L1241–1242 |
| `_trading_halted` | **워처는 모른다** | `price_watcher.py`에 `main` import 0건 |
| `dry_run` | 같은 값 전달 (L1243) | — |
| 워처 시작 시점 | **`_recover_closing_state()`(L1023) 이후, 첫 사이클 전** | L1023 < L1245 < L1252 |

→ 시작 순서상 **CLOSING 복구는 워처 기동 전에 끝난다.** 반대로 워처는 **첫 `run_trading_cycle` 전부터 이미 돌고 있다** — 즉 `check_position_sync`도 `is_trading_allowed`도 통과하지 않은 상태에서 매도할 수 있다.

### 6.3 PART3 X-01 / X-03과의 연결 (오케스트레이션 관점 추가분)

- **X-01(상호배제 단방향)**: `short_cycle.py:238`이 `set_closing()` 반환값을 안 본다는 사실은 PART3에서 기록됨. **오케스트레이션 관점에서 추가로 확인된 것: 메인 사이클이 그 지점에 도달하기까지 `long_cycle.run()`(최대 2심볼 × AI 호출)을 통과해야 하므로, 사이클 시작~SHORT 청산 사이의 시간이 짧지 않다.** 그 구간 내내 워처는 10초마다 돈다.
- **X-03(워처 매도 중 reconcile)**: reconcile 호출부는 `short_cycle.py:149`이며, **LIVE에서만** 실행된다(L131 분기). 즉 X-03은 DRY_RUN에서 발현하지 않는다 — 관찰 기간 중 검증 불가.
- **신규**: `--loop`가 아니면 워처가 없으므로 X-01/X-03/X-04/X-05가 **전부 발현하지 않는다.** 반대로 SHORT 포지션의 10초 감시도 없다. → O-R01은 이 두 얼굴을 동시에 갖는다.

---

## 7. 위험 지점 (신규)

심각도 순. PART3/PART4와 겹치는 것은 참조로 연결한다.

### O-R01 ⚠️ 최상 — 런처가 둘이고, 하나에는 PriceWatcher가 없다

`PriceWatcher`와 `TelegramCommandBot`은 `if args.loop:`(main.py:1214) 블록 안에서만 생성된다(L1225, L1237).

repo의 실행 스크립트 5개(`Dockerfile:23`, `docker-compose.yml:15`, `docker-compose.prod.yml:22`, `run.sh:338`, `scripts/ops/ops_console.sh:766`)는 **전부 `--loop` 없이** 뜬다. `--loop`를 쓰는 것은 `README.md:67`과 `docs/work_order/STRATEGY-REBUILD-MASTER-R01.md:97` 뿐이다.

`--loop` 없이 뜬 경우:
- SHORT 포지션의 10초 감시 없음 → SL/TP/트레일링/MaxHold가 **사이클 간격(10분 또는 30분) 해상도**로만 평가된다
- `SHORT_MAX_HOLD_MINUTES=120`, `SHORT_SL_PCT=0.015` 기준으로 손절 지연 폭이 사이클 간격만큼 벌어진다 — 북극성 A(하방방어) 직결
- 텔레그램 명령 봇 없음 (단 `ops_console.sh:766`은 별도 프로세스로 띄운다)
- 시작 알림(`send_startup_message`, L1250) 없음 → **재시작을 알 방법이 없다**
- 루프 레벨 `save_error_report`(L1303)와 dedup 알림(L1306) 없음 → 사이클 예외가 조용히 지나간다

(추정: 실제 NAS 컨테이너는 README 명령으로 기동되어 `--loop`일 가능성이 높다. 그러나 **repo만 보고 `docker compose up` 또는 `run.sh`로 재기동하면 워처 없는 봇이 된다.** 코드로 확인 가능한 것은 여기까지)

### O-R02 ⚠️ 최상 — LONG 트랙이 매매하면 SHORT 청산 체크가 그 사이클에서 실행되지 않는다

`main.py:839–841`:
```python
long_result = long_cycle.run(ctx)
if long_result.action == CycleResult.RETURN:
    return
```

`long_cycle`이 `RETURN`을 내는 지점 4곳: L308(TP 부분익절), L333(전량청산), L369(DCA), L479(신규진입). 전부 **매수/매도가 성공한 직후**다.

→ LONG이 `KRW-BTC`를 매매하면 `short_cycle.run()`이 호출되지 않고, 따라서:
- `_check_short_exit`(short_cycle:182) 미실행 → SL/TP/트레일링/MaxHold 미평가
- SHORT reconcile(L149) 미실행
- SHORT AI(L189) 미실행 → 캐시만 낡아감

`--loop` 모드에서는 워처가 SL/TP를 메운다. **`--loop`가 아니면 아무것도 메우지 않는다** (O-R01과 결합). `LONG_SYMBOLS`가 2개이므로 LONG 매매 기회도 2배다.

`DCA_ENABLED=false`, `LONG_MAX_POSITIONS=1`이 현재 빈도를 낮추고 있으나, **부분익절(L308)은 DCA와 무관하게 발생한다.**

### O-R03 ⚠️ 상 — `_trading_halted`가 실행 형태에 따라 정반대로 동작한다

`_trading_halted`(main.py:170)를 `True`로 만드는 코드는 `check_position_sync` 안 2곳(L382, L454). **`False`로 되돌리는 코드는 repo 전체에 0건**이다.

| 실행 형태 | 동작 |
|---|---|
| `--loop` | SYNC 오류 1회 → **프로세스가 죽을 때까지 모든 사이클이 L589에서 즉시 return.** 텔레그램으로 해제할 수단 없음(`telegram_command_bot.py`에 `_trading_halted` 참조 0건). 매도도 안 된다 |
| 단발 (셸 루프) | 프로세스가 매 사이클 새로 뜨므로 **HALT가 다음 사이클에 사라진다.** 같은 불일치가 계속 있으면 매 사이클 HALT→재시작→HALT 반복 (텔레그램 알림은 `alert_dedup` 파일 상태로 억제됨) |

전자는 "포지션을 못 파는 상태로 고착", 후자는 "안전장치 무력화". 둘 다 의도된 동작으로 보이지 않는다.

### O-R04 ⚠️ 상 — HALT 중에도 PriceWatcher는 계속 매도한다

`_trading_halted`를 읽는 곳은 `main.py:589` 하나뿐이다. `price_watcher.py`는 `main`을 import하지 않으며(`grep "import main" src/price_watcher.py` → 0건), `_trading_halted`도 `is_trading_allowed()`도 검사하지 않는다.

→ SYNC 오류로 HALT가 걸린 상태(= 봇 상태와 거래소 잔고가 불일치한다고 판단된 상태)에서도 워처는 `short_engine`의 in-memory 포지션을 근거로 10초마다 청산 조건을 평가하고 매도한다.

`trading_stats.is_trading_allowed()`(일일 손실 한도)도 마찬가지다 — 워처 매도 경로(`price_watcher.py:105` → `order_executor.execute_sell`)에 한도 체크가 없다. (청산은 손실 한도의 대상이 아니라는 해석도 가능하나, **코드에 그 판단의 흔적이 없다.** 추정: 미고려)

### O-R05 ⚠️ 상 — `_last_scan_top_candidates`가 갱신 없이 재사용된다

`symbol_selector.py:103`이 유일한 갱신 지점인데, 그 앞에 조기 return 3개가 있다:

| 라인 | 조건 | 갱신 |
|---|---|---|
| L69 | orphan 감지 (`orphan_priority`) | ❌ |
| L80 | 포지션 보유/재시도 대기 (`position_lock`) | ❌ |
| L83 | `scanner.enabled=false` (`fallback`) | ❌ |
| L103 | 스캔 수행 후 | ✅ |

**`SHORT_SCAN_BLOCK_SWITCH_WHEN_POSITION=true`이고 `should_block_switch()`가 포지션 보유 시 True를 돌려주므로(short_track.py:501–502), SHORT 포지션을 들고 있는 동안 L80으로 빠져 후보가 영원히 갱신되지 않는다.**

이 값을 읽는 곳:
- `main.py:713` → 배치 AI 대상 심볼 (`_raw_short_symbols`) → **낡은 심볼을 AI가 분석하고 캐시에 넣는다**
- `short_cycle.py:544` → 분산진입 후보 → **낡은 심볼로 진입한다** (`SHORT_DIVERSIFY_ENABLED=true`일 때)

단발 모드에서는 프로세스가 매번 새로 뜨므로 `[]`가 되어 `_raw_short_symbols = [symbol]`(main.py:713 else 분기)로 폴백된다 — **실행 형태에 따라 배치 AI 대상 심볼 집합이 달라진다.**

### O-R06 ⚠️ 상 — 단발 모드에서 CLOSING 복구가 매 사이클 실행된다

`_recover_closing_state()`(main.py:1023)는 `if args.loop:` **밖**에 있어 두 모드 모두 실행되지만, 단발 모드에서는 **프로세스가 매 사이클 새로 뜨므로 매 사이클 실행**된다.

DRY_RUN 분기(L214–217, L257–258)는 `actual_qty = 0`을 고정한다. 따라서 CLOSING 상태가 남아 있으면 매번:
1. `pyupbit.get_current_price()` 조회 (L226/L266)
2. `trading_stats.record_trade(exit_reason="RECOVERY_CLOSE")` 호출 (L227/L267) — **잔고 복원 + 거래 1건 기록**
3. `close_position(reason="recovered_closing_...")` (L236/L276) — 히스토리 1건 기록

3번이 성공하면 상태가 지워져 2회차는 없다. **그러나 `close_position()`이 예외를 던지면 L243의 `except`가 `rollback_closing()`을 부르고**(L245), 다음 사이클에 `is_closing()`이 다시 True → **`record_trade()`가 다시 호출된다.** PART4 A07·B10(유령 `recovered_closing_*` 레코드)의 반복 생성 경로.

`--loop` 모드에서는 프로세스당 1회라 이 반복이 없다.

### O-R07 ⚠️ 상 — SIGALRM `TimeoutError`가 내부 `except Exception`에 삼켜진다

`main.py:858–859`:
```python
def _cycle_timeout_handler(signum, frame):
    raise TimeoutError("[CYCLE_TIMEOUT] 사이클이 5분을 초과하여 강제 종료")
```

`TimeoutError`는 `OSError`의 하위, `OSError`는 `Exception`의 하위다. 시그널은 **그 순간 실행 중인 바이트코드 지점**에서 예외를 일으키므로, 그 지점이 `try:` 블록 안이면 가장 가까운 `except Exception`이 잡는다.

알람 발화 시점에 활성일 가능성이 있는 `except Exception` 핸들러:

| 위치 | 감싸는 구간 |
|---|---|
| `long_cycle.py:81` | **LONG 트랙 전체** (심볼 루프 + AI + 매수/매도) |
| `short_cycle.py:95` | 시장 데이터 수집 |
| `short_cycle.py:324` | SHORT AI 호출 |
| `main.py:801` | 배치 AI 호출 전체 (`analyze_multiple`) |
| `main.py:747` | 배치 컨텍스트 생성 (심볼당) |
| `main.py:534` | ohlcv 캐시 초기화 |
| `order_executor.py` 내부 try 4곳 (PART3 E24) | 하위 기록 |

`signal.alarm(300)`은 **one-shot**이다 (재무장 코드 없음). 한 번 삼켜지면 `signal.alarm(0)`(L1289)까지 다시 발화하지 않는다 → **그 사이클은 상한 없이 돈다.**

가장 위험한 조합은 `long_cycle.py:81`이다. LONG 트랙이 alarm 발화 시점의 대부분을 차지하고(2심볼 × MarketAnalyzer + AI 호출), 삼킨 뒤 "LONG 평가 실패"로 로그를 남기고 SHORT/GENERAL로 진행한다 — **타임아웃이 발생했다는 사실 자체가 기록되지 않는다.**

### O-R08 ⚠️ 중상 — LONG/SHORT 심볼 충돌을 막는 것이 env 값 하나뿐이다

`.env`: `LONG_SYMBOLS=KRW-BTC,KRW-ETH`, `SHORT_EXCLUDE_SYMBOLS=KRW-XRP,KRW-DOGE`.

- SHORT 스캐너의 exclude 목록에 **BTC/ETH가 없다.** 스캐너가 BTC를 상위로 뽑으면 `select_trading_symbol`이 그것을 반환한다.
- `short_track.py:333–338`의 LONG_SYMBOLS 가드는 **reconcile의 ADOPT만** 막는다 (PART3 §2에서 "확인 필요"로 남긴 부분).
- 진입 경로(`short_cycle.py:409` `_check_short_entry`)에는 LONG 심볼 배제 검사가 없다 (`grep "LONG_SYMBOLS" src/cycle/` → `symbol_selector.py:49` orphan 감지용 1건뿐).
- `symbol_selector.py:49–50`의 `long_symbols` 집합은 **orphan 감지에만** 쓰인다(L60 `continue`). 스캐너 선택 결과에는 적용되지 않는다.

같은 심볼을 두 트랙이 잡으면 PART3 §2-1의 문제가 발현한다: LIVE LONG 전량청산은 `sell_all=True`(long_cycle:320) → `trader.get_position()` 전액 → **SHORT 물량까지 팔린다.**

DRY_RUN에서는 `sell_all=False`(state 수량 사용)이므로 발현하지 않는다.

### O-R09 ⚠️ 중상 — 매매가 일어난 사이클일수록 로그가 닫히지 않는다

`log_cycle_start`(main.py:583)와 짝을 이루는 `log_cycle_end` 호출부 전수:

| 경로 | `log_cycle_end` |
|---|---|
| SYNC/한도/HALT 조기 종료 | ✅ main.py:592, 608, 624, 681 |
| LONG 매매 성공 4종 | ✅ long_cycle:307, 332, 368, 478 |
| **SHORT 청산 성공** (short_cycle:258) | ❌ |
| **SHORT 진입 성공** (short_cycle:504) | ❌ |
| **SHORT 분산진입 성공** (short_cycle:627) | ❌ |
| **시장 데이터 실패** (short_cycle:98) | ❌ |
| 정상 종료 (GENERAL 도달) | ✅ general_cycle:38 |

→ **SHORT가 실제로 매매한 사이클에서만 `trading.log`에 cycle_end가 없다.** `print_daily_summary()`(general_cycle:40)도 같은 조건으로 빠진다.

배경 문서 `CLEANUP-R02-BACKLOG.md`의 "2026-07-17 timeout 분석 시 `[SHORT_EXIT]`가 print라 trading.log에 없어 타임스탬프 없는 stdout 덤프를 파싱" 기록과 **같은 뿌리**다. 분석에 가장 필요한 사이클이 로그상 미완결로 남는다.

### O-R10 ⚠️ 중 — `sys.exit(1)`이 사이클 모듈 안에 있다

`short_cycle.py:124–126`:
```python
guard_result = short_engine.apply_live_guard(is_live=not ctx.dry_run)
if guard_result == "EXIT_TEST_FLAGS":
    import sys
    sys.exit(1)
```

- `SystemExit`는 `BaseException` 하위 → `main.py:1299`의 `except Exception`이 잡지 못한다.
- `finally: signal.alarm(0)`(L1288–1289)은 실행되지만, `price_watcher.stop()`(L1294)도 `notifier.send_shutdown_message()`(L1297)도 실행되지 않는다.
- 셸 `while true` 래퍼가 있으면 **같은 조건에서 무한 재시작**한다 (`run.sh:338`은 `sleep ${INTERVAL_SEC}`, README 명령은 `sleep 5`).
- 발현 조건: LIVE 모드 + SHORT 테스트 플래그 존재 (`apply_live_guard`, short_track.py:472–478). DRY_RUN에서는 L469에서 조기 `return "OK"` → **도달 불가**.

부차: `apply_live_guard`는 `self._live_guard_applied` 래치(short_track.py:464–467)로 **첫 호출만 실제 검사**한다. `--loop`에서는 첫 사이클에서만 판정되므로, 이후 env가 바뀌어도(컨테이너 재생성 없이는 불가하나) 재검사되지 않는다.

### O-R11 ⚠️ 중 — 사이클 5분 타임아웃 밖에 네트워크 작업이 있다

`signal.alarm(300)`(main.py:1274)은 `run_trading_cycle()`만 감싼다. 그 앞의 L1255–1267은 **알람 밖**이다:

- `send_daily_report_if_needed()` — 보유종목마다 `pyupbit.get_current_price()`(L1152, L1159, L1170) + 텔레그램 발송(L1188)
- `Trader(dry_run).get_holdings()` (L1265) — **매 사이클 일회용 인스턴스** (PART3에서도 지적)
- `select_trading_symbol()` → `scanner.scan_with_meta()` (symbol_selector:101) — `SHORT_SCAN_TOP_N=20`, `SHORT_SCAN_LOOKBACK_HOURS=24` 전 종목 스캔

pyupbit 몽키패치(main.py:48–56)가 개별 HTTP 호출에 15초 타임아웃을 걸어두어 무한 대기는 없다. 그러나 **호출 횟수 × 15초**의 상한만 있을 뿐 총 시간 상한이 없고, 이 구간의 예외는 `main.py:1299`로 올라가 `interval`분 대기로 이어진다.

단발 모드에서는 `signal.alarm`이 L1337에 있고 그 앞도 동일 구조(L1319–1330)라 같은 문제가 있다.

### O-R12 ⚠️ 중 — 타임존이 런처에 따라 달라지고, 4H 캔들 경계가 그에 따라 이동한다

- 시간 로직 전부가 naive `datetime.now()`다 (§5.1).
- `TZ=Asia/Seoul`을 주입하는 곳은 **`run.sh:328` 하나뿐**.
- `Dockerfile`, `docker-compose.yml`, `docker-compose.prod.yml`, `.env` **어디에도 `TZ`가 없다.**

→ `docker compose up`으로 뜬 컨테이너는 UTC로 돈다. 그러면:

| 로직 | KST 의도 | UTC 컨테이너 실제 |
|---|---|---|
| 4H 캔들 경계 (`entry_state_manager.py:39`) | 00/04/08/12/16/20 KST | 09/13/17/21/01/05 KST |
| 데일리 리포트 (`main.py:1121–1122`) | 00:00–00:30, 12:00–12:30 KST | 09:00–09:30, 21:00–21:30 KST |
| `daily_stats` 날짜 키 (`trading_stats`, `main.py:1127`) | KST 자정 롤오버 | 09:00 KST 롤오버 → **일일 손실 한도 리셋 시각이 바뀐다** |
| 업비트 `created_at` 보정 (`trader.py:263–271`, PART3 E15) | 컨테이너 로컬=KST 전제 | 전제 붕괴 |

`entry_state_manager.py:26`의 docstring "KST 기준으로 계산"은 **코드로 보장되지 않는 주석**이다.

---

## 8. 전체 암묵적 가정 통합 목록

가장 넓게 공유되는 순.

| 가정 | 공유하는 곳 | 이미 깨졌나 |
|---|---|---|
| **프로세스는 여러 사이클을 산다** (O02, O03, O14, O43) | `_trading_halted`, `_short_engine`, `_last_scan_top_candidates`, `_saved_this_cycle`, `_min_order_warned`, `_cooldown_parse_warned`, `_recover_closing_state` | ⚠️ **런처 5개 중 5개가 단발 모드** — 전제가 성립하지 않는 경로가 다수 (O-R01, O-R03, O-R06) |
| **트랙은 순차 실행되고 하나가 끝나면 사이클도 끝나도 된다** (O19, O24, O31, O38, O40) | `main.py:839–849`, `TrackResult.RETURN` 15지점 | ⚠️ SHORT 청산 누락(O-R02), 사이클 마감 로그 누락(O-R09) |
| **한 사이클 = 한 심볼** (O05, O07, O29, O35) | `symbol`(pinned), `ctx.position`, `check_position_sync`, `total_krw` | ✅ **이미 깨져 있다** — LONG 2심볼 + SHORT 1 + 분산 최대 2 = 최대 5심볼. `ctx`의 심볼 종속 필드는 pinned 심볼 것뿐 |
| **사이클 시작 시 스냅샷이 끝까지 유효하다** (O06, O07, O08, O09) | `balance`, `holdings`, `position`, `total_krw` | ⚠️ SHORT가 `holdings`를 사이클 중간에 덮는다. 워처가 잔고를 바꾼다 |
| **전역 변수는 메인 스레드만 건드린다** (O04, O45, PART3 E34) | `_trading_halted`, `_short_engine`, `_logger_instance` | ✅ **워처 도입 시점부터 깨져 있음.** `_short_engine`은 양쪽이 쓰고, `_trading_halted`는 워처가 읽지 않는다 |
| **시간은 KST다** (§5.1 — 별도 가정 번호 없음. 코드에 명시 지점이 아예 없어서다) | 4H 캔들, 데일리 리포트, `daily_stats` 키, `trader.py` `created_at` 보정 | ⚠️ `TZ` 주입이 `run.sh`에만 있다 (O-R12) |
| **`signal.alarm(300)`이 사이클 상한이다** (O23, O44) | main.py:1274/1337 | ⚠️ 내부 `except Exception` 8곳이 삼킬 수 있고(O-R07), 알람 밖 네트워크 작업이 있다(O-R11) |
| **예외 1개는 다음 사이클에서 회복된다** (O23, O31, O32) | `long_cycle:81`, `main.py:1299` | ⚠️ `sys.exit(1)`(O-R10)과 `TimeoutError` 삼킴(O-R07)은 이 전제 밖 |
| **`load_dotenv()`가 모든 env 소비보다 먼저다** (O18) | `src/paths`, `error_reporter`, `short_guardrail_state` | ⚠️ import 시점 읽기 3건. Docker `--env-file`이 가리고 있다 |
| **cycle 모듈은 무상태다** (O43) | `long_cycle`, `short_cycle`, `general_cycle` = ✅ 무상태 / `symbol_selector` = ❌ 전역 1개 | ⚠️ 예외 1건이 배치 AI와 분산진입에 영향 (O-R05) |
| **HALT는 전체에 적용된다** (O03, O04) | `check_position_sync` → `_trading_halted` | ⚠️ 워처 미적용 (O-R04), 해제 수단 없음 (O-R03) |
| **DRY_RUN이 LIVE의 근사다** (O33, PART3 D01–D21) | 관찰 기간 전체 | ⚠️ 오케스트레이션 층에서 추가 확인: **SHORT reconcile(short_cycle:131)·LONG reconcile(long_cycle:105)·HALT(main.py:644)가 DRY_RUN에서 0회 실행** |

---

## 9. 이번 감사에서 확인한 배경 문서 대조

`CLEANUP-R02-BACKLOG.md:96` "[1] 오케스트레이션 | ⚠️ main.py 글로벌 결합 | CLEANUP-R01 2-C-2에서 분리 실패", `:105` "3. [1] main.py 분리 — 통증은 있으나 **버그로 이어지진 않음**, 후순위".

코드로 확인한 것:

| 배경 문서 진술 | 확인 결과 |
|---|---|
| "main.py 글로벌 결합" | ✅ 사실. 단 **가변 전역은 3개뿐**(`_trading_halted`/`_halt_reason`/`_error_context`)이고, 실제 결합의 본체는 전역 개수가 아니라 **"프로세스가 여러 사이클을 산다"는 전제**(§8 첫 줄)와 **트랙 순차+조기return 구조**(§4.2)다 |
| "runtime_state 패턴으로 글로벌 정리" | ⚠️ `src/state/runtime_state.py` **미존재**. 미착수 |
| "버그로 이어지진 않음" | ⚠️ **정정 필요.** O-R01(워처 미기동)·O-R02(SHORT 청산 누락)·O-R03(HALT 양면성)·O-R09(로그 미완결)은 전역 변수가 아니라 **오케스트레이션 구조 자체**에서 나오며, 하방방어(북극성 A)와 측정(북극성 C)에 직접 닿는다. 다만 **이 중 실피해가 기록으로 확인된 것은 없다** — O-R09는 2026-07-17 timeout 분석 난항의 형태로 이미 비용을 치렀다(배경 문서 기록) |
| "[1] = main.py + main_kis.py + cycle/" | ⚠️ `main_kis.py`는 main 브랜치에 없다. `kis/adapter-skeleton` 브랜치 전용 |
| "[3]의 성공 요인: 단일 관문·무상태·키워드 전용" (PART3 §3.2) | 대조: **[1]에는 단일 관문이 없다.** 트랙 호출 3줄(main.py:839–849)이 관문에 가장 가깝지만 순서가 하드코딩이고, `TrackResult.reason`은 소비되지 않으며(O20), `CycleContext`는 입출력을 겸한다(O21) |

---

## 10. 검증

```
$ git rev-parse --short HEAD
2bea87b
$ git status --short          # 감사 시작 시점
(clean)
$ git status --short          # 감사 종료 시점
?? docs/audit/PART1-ORCHESTRATION.md
```

- **소스 코드 수정 0건.** 신규 파일은 이 문서 1개뿐.
- 호출·참조 관계는 전부 `grep -rn --include="*.py"` 실측. 라인 번호는 커밋 `2bea87b` 기준.
- 전역 변수 목록은 `grep -rn "^\s*global " --include="*.py" .` + `grep -n "^[A-Za-z_][A-Za-z0-9_]* *[:=]" main.py` 전수.
- 런처 목록은 `grep -rn "main.py" Dockerfile docker-compose*.yml run.sh scripts/ops/*.sh README.md docs/` 전수.
- 타임존 확인은 `grep -rn "utcnow\|astimezone\|tzinfo\|ZoneInfo\|TZ" main.py src/cycle/ src/state/ Dockerfile docker-compose*.yml run.sh .env`.
- `main_kis.py` 부재는 `git ls-files` + `git ls-tree origin/kis/adapter-skeleton`로 확인.
- `.env`는 플래그 값만 확인 (자격증명 미열람).
- `src/state/`, `src/strategies/`, `src/price_watcher.py`, `src/order_executor.py`는 읽기만 함.
