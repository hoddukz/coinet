<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/audit/PART5-OBSERVABILITY.md -->

# [5] 관측 파트 현황 감사

- **감사일**: 2026-09-05
- **대상 커밋**: `b13ec93` (main, working tree clean)
- **성격**: 읽기 전용 현황 기록. 개선안·리팩토링 방안은 의도적으로 쓰지 않는다.
- **대상(깊게)**: `src/telegram_command_bot.py` (982줄), `dashboard/app.py` (441줄) + `dashboard/static/index.html` (522줄), `src/utils/logger.py` (281줄), `src/utils/telegram_bot.py` (298줄)
- **대상(간략)**: `src/utils/alert_dedup.py` (455줄), `src/error_reporter.py` (222줄), `src/ai/shadow_logger.py` (108줄), `scripts/report/generate_dashboard.py` (475줄), `scripts/ops/live_monitor.py` (일부)
- **표기 규칙**: 사실은 파일:라인 근거와 함께 기술. 코드로 확인되지 않은 것은 `추정:` 접두사를 붙인다.
- **가정 번호**: PART4(A01~A41), PART3(E01~E44), PART1(O01~O45)에 이어 **V01부터**. 위험 지점은 **V-R01부터**.
- **배경 문서**: `docs/work_order/CLEANUP-R02-BACKLOG.md`, `docs/audit/PART1-ORCHESTRATION.md`, `PART3-EXECUTION.md`, `PART4-RECORD.md`
- **[5]는 마지막 파트다.** [4]는 기록 책임 분산으로 3회 재발, [3]은 단일 관문·무상태로 상대적 건강, [1]은 전역 결합. **[5]는 "읽기 쪽 분산"** — 쓰는 쪽이 4벌인 히스토리를, 읽는 쪽이 **각자 다른 규칙으로 다시 4벌** 해석한다.

---

## 0. 요약

| 항목 | 수치 |
|---|---|
| 암묵적 가정 (전체) | **43개** (V01–V43) |
| state/db JSON **직접 파싱 지점** | **12곳** (텔레그램 봇 4 + 대시보드 5 + 스크립트 3) |
| 같은 지표를 **다른 계산식**으로 내는 항목 | **7종** (청산완료 판정 / 승·패 정의 / 승률 분모 / PF 예외 / 평균손실 부호 / "이번 주" 정의 / 현금 잔고) |
| "청산 완료 거래" 필터 구현 | **4가지** (텔레그램 / 대시보드 / PNG 리포트 / live_monitor) — 서로 다름 |
| 현금 잔고 산출 계통 | **3가지** (텔레그램 / 대시보드 / 데일리 리포트) |
| 보유 포지션 표시의 데이터 소스 | **4가지** (단일슬롯 state / 멀티 state / position_manager+in-memory / 없음) |
| `print()` 직접 호출 | **1,157회** / 51개 파일 (`src/` 1,019 + `main.py` 138). 배경 문서 기재 1,156과 일치 (+1) |
| `logging` 모듈 사용 파일 (`src/`+`main.py`+`dashboard/`) | **1개** (`src/utils/logger.py`) |
| `TradingLogger` 실사용 파일 | **5개** (`main.py`, `order_executor.py`, `cycle/{short,long,general}_cycle.py`) — import/재수출 포함 시 7개 |
| `TradingLogger`가 제공하나 **아무도 안 쓰는** 메서드 | **4개** (`log_ai_decision`은 SHORT만, `log_news_filter`/`log_regime_change`/`log_entry_check`/`log_debug` 호출 0건) |
| `trading_stats.py`의 기간통계 API 중 **호출부 0건** | **6개** (`get_overall_stats`, `get_weekly/monthly/yearly_stats`, `get_all_period_stats`, `_get_period_stats`, `print_overall_stats`, `print_all_stats`) |
| 관측 모듈 테스트 | **0건** (`tests/`에 dashboard·telegram 관련 파일 없음) |
| 새로 발견한 위험 지점 | **15건** (V-R01 ~ V-R15) |

**핵심 관찰 세 가지.**

1. **대시보드는 존재하지 않는 파일을 "포지션의 진실"로 삼고 있다.** `dashboard/app.py:51–52`는 `state/short_positions.json` / `state/long_positions.json`을 읽는데, PART4 §1.3이 이미 기록했듯 **두 파일은 로컬 `archive/state/`에 존재하지 않는다**(재확인: `ls archive/state/` 결과 10개 파일 중 없음). 반면 실제로 갱신되는 건 `short_position_state.json`(단일 슬롯)이고 이건 **텔레그램 봇만** 읽는다(`telegram_command_bot.py:76,87`). → 같은 순간에 텔레그램은 "SHORT 보유 중", 대시보드는 "포지션 없음"을 표시할 수 있고, 나아가 `computed_cash`(`app.py:417`)의 `invested_total`이 0이 되어 **현금이 매입원가만큼 과대 표시**된다. → V-R01

2. **"청산 완료 거래"의 정의가 소비자마다 다르고, 그 차이는 이미 화면에 나와 있다.** 로컬 `archive/db/position_history.json`(29건, 실측)으로 각 소비자의 필터를 그대로 돌리면:

   | 소비자 | 필터 | 건수 | 승률 |
   |---|---|---|---|
   | `telegram_command_bot._get_closed_trades` (L98) | `exit_price>0 and exit_time` | 28 | **100.0%** |
   | `scripts/report/generate_dashboard.load_records` (L50) | `exit_price>0` | 28 | **100.0%** |
   | `dashboard/app._load_trade_records` (L170) | `not exit_reason.startswith("closed_")` | 29 | **96.6%** |
   | `scripts/ops/live_monitor.phase4_analysis` (L240) | `exit_reason and exit_time` | 29 | — |

   차이를 만든 레코드는 `exit_price=0.0, pnl=0, exit_reason="reconcile_live_cleared"` 1건이다. **PART4 A07/A17이 예고한 "pnl=0 유령 레코드"가 관측 계층에서 승률 3.4%p 차이로 실현되어 있다.** 2026-07-12에 한 번 고친 "승률 분모 불일치"는 같은 뿌리의 다른 가지였다. → V-R03

3. **판단 근거는 여전히 로그 파일에 없다.** `[SHORT_EXIT]`(short_track.py:838–890 등), `[LONG_EXIT]`(long_track.py:847–1005)는 **전부 `print()`**다. `TradingLogger`에 남는 것은 "체결이 일어났다"(`log_trade_execution`)뿐이고, "왜 나갔는가"는 stdout에만 있다. 2026-07-17 timeout 분석이 타임스탬프 없는 stdout 덤프를 파싱해야 했던 구조가 **그대로 남아 있다**. → V-R07

---

## 1. 모듈별 현황

### 1.1 `src/telegram_command_bot.py` (982줄)

#### 책임
- 텔레그램 명령 폴링(`getUpdates`, 롱폴링 30초) + 콜백(인라인 버튼) 처리 — `_poll_loop()` L919–967
- `/stats` 보유 현황 + 잔고 (L400–499)
- `/status` 봇 상태 (L540–571)
- `/daily` `/weekly` `/monthly` `/yearly` `/report`(전체) 기간 통계 (L576–724)
- `/chart_pnl` `/chart_daily` `/chart_pie` matplotlib 차트 PNG (L729–879)
- `/dashboard` — `scripts/report/generate_dashboard.py`를 **subprocess로 실행**(L510–514)하고 stdout 1줄을 PNG 경로로 해석(L520)
- `setMyCommands` 등록 (L884–902)

#### 하지 않는 것
- **쓰기를 하지 않는다.** 어떤 상태 파일도 갱신하지 않는다 (grep: 이 파일에 `open(..., "w")` 0건).
- 매매를 조작하는 명령이 없다 (강제청산·HALT 해제·엔진 토글 없음). PART1 O-R03이 지적한 "`_trading_halted`를 텔레그램으로 해제할 수단 없음"은 여기서 재확인된다 — 이 파일에 `_trading_halted` 참조 0건.
- 가드레일 상태(`short_guardrail_state.json`)를 보여주지 않는다. 대시보드에만 있다.
- 유령 레코드(`closed_` 접두사) 필터를 적용하지 않는다.
- `market` 필드를 보지 않는다.

#### 경계 — 호출부 전수 (`grep -rn --include="*.py"`)
| 호출부 | 라인 | 내용 |
|---|---|---|
| `main.py` | 1224–1226 | `from src.telegram_command_bot import TelegramCommandBot` / `TelegramCommandBot()` / `.start()` — **`if args.loop:` 블록 안** (PART1 O-R01) |
| `main.py` | 1298 | `cmd_bot.stop()` (KeyboardInterrupt 시) |
| `scripts/ops/ops_console.sh` | — | 별도 프로세스로 기동 (PART1 §2 기재) |

이 모듈이 호출하는 곳: `src.paths`(L34 `get_db_path`, `get_state_path`), `pyupbit`(L402, L446 — 지연 import), `matplotlib`(L29–32), `subprocess`(L510).

#### 데이터 소스 — **모듈을 우회한 직접 파싱 4곳**
| 라인 | 파일 | 정식 모듈 | 우회 결과 |
|---|---|---|---|
| L63–69 | `db/position_history.json` | `src.state.position_history.load_history()` | 500건 롤링 상한·손상 처리 로직을 공유하지 않음 |
| L76–81 | `state/short_position_state.json` | `src.state.short_position_state.load_position()` | 스키마 마이그레이션·손상파일 백업 미적용 |
| L87–92 | `state/long_position_state.json` | `src.state.long_position_state.load_position()` | 상동 (PART4 §3 기재분) |
| L373–383 | `db/trading_stats.json` | `TradingStats` | `daily_stats` 내부 구조에 직접 의존 |

네 곳 모두 `except Exception: return None/[]` — **파싱 실패가 "데이터 없음"과 구분되지 않는다.**

#### 확인된 사실
- **`_get_closed_trades()`(L98)는 유령 레코드를 거르지 않는다.** 대시보드는 `closed_` 접두사를 거르고(app.py:170–173), 이 봇은 `exit_price>0 and exit_time`만 본다. 7/4 유령 레코드는 `pnl=0`이었으므로, 만약 `exit_price>0`이었다면 **이 봇의 승률 분모에 그대로 들어간다** (`_calculate_stats` L147은 분모가 `len(trades)`).
- **승/무/패 처리가 대시보드와 다르다.** L129–130에서 `wins = pnl>0`, `losses = pnl<0`이고 무승부(`pnl==0`)는 어느 쪽에도 안 들어가는데, 승률 분모는 `len(trades)`(L147)다. → `wins + losses ≠ total_trades`인 상태로 "승/패: {wins}/{losses}"와 "승률"을 같은 메시지에 나란히 출력한다(L592–593).
- **평균 손실의 부호가 PNG 리포트와 반대다.** 봇 L150 `avg_loss = -total_loss / len(losses)` (음수), `generate_dashboard.calc_stats` L78 `avg_loss = total_loss_pnl / len(losses)` (양수). 라벨은 각각 "평균 손실"/"Avg Loss".
- **Profit Factor 예외 처리가 `trading_stats`와 다르다.** 봇 L136–141: 손실 0 & 이익 0 → `0`. `trading_stats.get_overall_stats` L427: 손실 0 → **무조건 `float('inf')`**. 같은 상황에서 하나는 `0.00`, 하나는 `inf`.
- **`/stats`의 현금은 장부값이다.** DRY_RUN 분기(L371–386)가 `trading_stats.json`의 `daily_stats[최신 날짜].ending_balance`를 그대로 쓴다. **이 값은 `dashboard/app.py:14–17`이 "봇 버그로 드리프트가 누적되어 신뢰할 수 없음"이라 명시하고 폐기한 바로 그 값이다.** 대시보드는 `computed_cash`로 대체했고, 텔레그램은 대체하지 않았다.
- **최신 날짜 잔고를 "지금"으로 표시한다.** L382 `sorted(daily.keys())[-1]` — 오늘 거래가 없으면 며칠 전 값이 나오는데 **기준일을 표시하지 않는다.** 대시보드는 같은 값을 `balance_date` 필드로 병기한다(app.py:429, index.html:362–363).
- **`/stats`의 포지션 손익은 롱 방향 공식 하나뿐이다.** L453 `pnl_pct = (current_price - entry_price)/entry_price*100`. SHORT 트랙도 현물 매수(단타) 계통이므로 방향은 맞으나(PART4 §4.1의 pnl 수식 4벌과 동일 방향), **수수료가 빠져 있다.** 히스토리에 기록되는 실현 pnl은 매수·매도 수수료를 뺀 값이므로(`short_position_state.py:277–280`), 청산 직전 `/stats`가 보여주던 평가손익과 청산 후 `/daily`가 보여주는 실현손익은 **수수료 2회분만큼 체계적으로 어긋난다.**
- **`import pyupbit`가 함수 안에 있다**(L402) — 데몬 스레드에서 실행된다. 메인 매매 루프도 같은 프로세스에서 `pyupbit`를 쓴다(`main.py` 다수). Upbit 공개 시세 레이트리밋을 **명령 봇과 매매 루프가 공유**하며, 봇 쪽에는 스로틀이 없다.
- **matplotlib을 데몬 스레드에서 쓴다.** L757 `plt.subplots()` → L781 `plt.close()`. `matplotlib.use('Agg')`(L30)로 GUI는 없지만 `pyplot`의 figure 매니저는 모듈 전역이다. 메인 스레드가 `pyplot`을 쓰지 않으므로 현재는 단독 사용이지만, `/chart_*`를 연속으로 누르면 같은 전역을 재진입한다. (추정: 텔레그램은 명령을 순차 처리하므로 실제 동시 진입 가능성은 낮다 — 코드상 순차 보장은 `_poll_loop`의 단일 스레드 구조뿐)
- **명령 처리 예외가 사용자에게 전달되지 않는다.** `handle_command`(L247)에 try가 없다. 예외는 `_poll_loop`의 최상위 except(L963)로 올라가 **`5s→10s→…→300s` 지수 백오프**(L965)로 이어진다. 사용자는 "명령을 눌렀는데 아무 반응이 없다"만 본다. 알림도 없다.
- `stop()`(L914)은 `_running = False`만 세운다. `get_updates()`의 롱폴링 35초 타임아웃이 끝날 때까지 스레드는 살아있다 — 데몬이라 프로세스 종료 시 정리된다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| V01 | **히스토리 레코드는 모두 코인(업비트) 거래다** — `market` 필드를 보지 않는다 | KIS 주식 레코드가 코인 통계·차트·PnL에 섞인다. `market:"kis"`는 `kis/adapter-skeleton` 브랜치 `main_kis.py:312`가 **같은 `position_history.json`에 쓴다**. → V-R02 |
| V02 | `exit_price>0 and exit_time` = 청산 완료 (L98) | `exit_price=0` 유령 레코드는 빠지지만, `exit_price>0`인 `closed_` 유령은 통과한다. 대시보드와 건수·승률이 갈린다 |
| V03 | 승률의 분모는 전체 거래, 승은 `pnl>0` (L129, L147) | 무승부가 분모에만 들어가 `wins+losses ≠ total`. `trading_stats`(`pnl>=0`이 승)와 반대 |
| V04 | `datetime.fromisoformat(exit_time).date()`가 그 거래의 날짜다 (L108) | `exit_time`은 4개 기록자 모두 **naive `datetime.now()`**(long_position_state:297, short_position_state:296, multi_positions:343, order_executor:422) = 컨테이너 로컬 시각. `date.today()`(L580)도 로컬. Dockerfile에 `TZ` 설정이 없으므로 UTC. → 대시보드의 KST 집계와 하루 9시간 어긋난다. → V-R08 |
| V05 | **포지션은 LONG 1개 + SHORT 1개** — 단일 슬롯 파일 2개가 전부다 (L406–429) | `{long,short}_positions.json`(멀티)을 보지 않는다. 멀티 포지션이 활성화되면 표시 누락 |
| V06 | **state 파일은 읽는 순간 일관된 상태다** (L80, L91) | `trading_stats.json`·`short_guardrail_state.json` 등은 비원자적 쓰기(PART4 R-12). 쓰기 중 읽으면 `json.load` 예외 → `except: return None` → **"보유 중인 포지션이 없습니다"로 조용히 오보**. → V-R06 |
| V07 | DRY_RUN 현금 = `trading_stats.json`의 `ending_balance` (L379–383) | 대시보드가 이미 "신뢰 불가"로 판정한 값. 두 화면의 현금이 구조적으로 다르다 |
| V08 | `sorted(daily.keys())[-1]`이 "지금"의 잔고다 (L382) | 오늘 거래가 없으면 과거 값. 기준일 미표시 |
| V09 | 모든 심볼을 `pyupbit.get_current_price()`로 조회할 수 있다 (L446) | KIS 종목(`005930` 등)이 state에 들어오면 `None` 반환 → `continue`(L448)로 **조용히 목록에서 빠진다** |
| V10 | 평가손익에 수수료를 넣지 않아도 실현손익과 비교 가능하다 (L452–453) | 수수료 2회분 체계적 편차 |
| V11 | 500건 롤링 이전 거래는 존재하지 않는다 | `/report` "전체", `/yearly`, `chart_pnl`의 누적 곡선이 조용히 절단된다 (`position_history.py:23` MAX_HISTORY=500) |
| V12 | 명령 처리가 매매에 영향을 주지 않는다 | 같은 프로세스·같은 pyupbit 레이트리밋·같은 GIL. 차트 렌더링(수 초)이 GIL을 잡는다 |
| V13 | 봇 프로세스와 매매 루프의 env가 같다 (L369, L545–547) | 같은 프로세스이므로 사실이다. 단 `/status`가 읽는 `LONG_TRACK_ENABLED`·`SHORT_ENGINE_ENABLED`는 **env일 뿐 실제 엔진 인스턴스 상태가 아니다** |
| V14 | `getUpdates`의 `update_id`가 단조 증가한다 (L928, L161) | 예외로 배치 중간에서 끊기면 남은 update는 다음 폴링에서 재수신된다 (offset 미전진) — 명령 중복 실행 가능 |

---

### 1.2 `dashboard/app.py` (441줄)

#### 책임
- **별도 프로세스**의 읽기 전용 FastAPI 앱 (`dashboard/Dockerfile`: `uvicorn app:app --host 0.0.0.0 --port 8080 --workers 1`)
- `/` 정적 HTML (L183–188)
- `/api/summary` 오늘/7일/전체 PnL·승률 + SHORT 가드레일 (L195–254)
- `/api/history?days=N` 거래 목록 (L257–283)
- `/api/equity?days=N` 누적손익 포인트 (L286–315)
- `/api/positions` 보유 포지션 (L318–324)
- `/api/account` 현금·평가액·총자산 + **장부 드리프트 감시** (L327–441)

#### 하지 않는 것
- **archive에 쓰지 않는다** (모듈 docstring L6이 명시, 실제로 `open(..., "w")` 0건).
- 봇 코드를 import하지 않는다 — `src.paths`도 안 쓰고 `DATA_DIR` env로 경로를 재정의한다(L47).
- 인증·인가가 없다. 전 엔드포인트 공개.
- `market` 필터가 없다 (배경 문서 기재: 2026-08-17 발견, 미수정 — **재확인**).
- 단일 슬롯 state(`{long,short}_position_state.json`)를 읽지 않는다.

#### 경계 — 호출부
프로세스가 분리되어 있어 **Python 호출부는 0건**이다. 결합은 오직 **파일시스템 경로**로만 존재한다:

| 상수 | 라인 | 경로 |
|---|---|---|
| `POSITION_HISTORY_PATH` | 49 | `$DATA_DIR/db/position_history.json` |
| `TRADING_STATS_PATH` | 50 | `$DATA_DIR/db/trading_stats.json` |
| `SHORT_POSITIONS_PATH` | 51 | `$DATA_DIR/state/short_positions.json` |
| `LONG_POSITIONS_PATH` | 52 | `$DATA_DIR/state/long_positions.json` |
| `SHORT_GUARDRAIL_PATH` | 53 | `$DATA_DIR/state/short_guardrail_state.json` |

→ **직접 파싱 5곳.** 봇의 `ARCHIVE_DIR`(`src/paths/paths.py:20`)과 대시보드의 `DATA_DIR`(L47, 기본 `/data`)은 **서로를 모르는 두 개의 경로 규약**이다. 어긋나면 `_load_json`이 `file_not_found`를 돌려주고 화면엔 빈 데이터 + error 문자열이 뜬다.

#### 확인된 사실
- **`short_positions.json` / `long_positions.json`은 존재하지 않는다.** 실측(`ls archive/state/`): `ai_throttle_state.json`, `kis_token.json`, `market_regime_state.json`, `short_guardrail_state.json`, `short_position_state.json`, `short_scan_state.json`, `trend_filter_*`, `volatility_regime.json` — 멀티 포지션 파일 없음. PART4 §1.3이 같은 사실을 기록했다. 결과:
  - `/api/positions` → 항상 `count: 0`, `errors: {SHORT: "file_not_found", LONG: "file_not_found"}`
  - `/api/account` → `invested_total = 0` → **`computed_cash = DASH_INITIAL_BALANCE + 실현손익`** (매입원가 차감 없음) → 보유 중인 포지션의 원금만큼 현금 과대
  - `holdings_value = 0` → `total_asset`도 포지션 평가액을 빼놓은 값
  - UI는 "포지션 없음"(index.html:373)을 표시하는데, `errors`는 `/api/positions` 응답에만 있고 **`renderHoldings`는 error를 화면에 띄우지 않는다.** `/api/account`의 error 문자열에는 `positions: {...}`가 붙지만(app.py:360) 이건 `acc-error`에만 나온다.
- **`_load_trade_records()`(L160)는 `exit_time`/`exit_price`를 요구하지 않는다.** `closed_` 접두사만 거른다(L172). 진행 중이거나 청산가 0인 레코드도 `total_trades`·`win_rate`·`realized_pnl_total`에 들어간다. → `computed_cash`에 `pnl=0` 레코드가 섞여도 금액은 안 변하지만 **승률 분모는 변한다**(실측 96.6% vs 100.0%).
- **승/무/패를 분리해 표시하지만 승률 분모는 전체다.** L217–221: `wins = pnl>0`, `losses = pnl<0`, `draws = pnl==0`, `win_rate = wins/total`. UI는 "28승 1무 0패 / 96.6%"로 내적 일관성은 있다(index.html:307–310). 텔레그램은 무승부 개념 자체가 없다.
- **"이번 주"의 정의가 텔레그램과 다르다.** 대시보드 `week_ago = now - 7일`(L201, **롤링 7일**), 텔레그램 `start_of_week = today - today.weekday()`(L605, **ISO 월요일 기준**). 카드 라벨은 각각 "7일 PnL", "이번 주 거래".
- **시각 처리는 KST 명시**다. `KST = timezone(+9)`(L55), `_now_kst()`(L97), `_parse_dt`는 tz-aware면 KST로 변환하고 **naive면 그대로 둔다**(L89–92). 히스토리의 `exit_time`은 naive이므로 → **"컨테이너 로컬 시각을 KST로 간주"**한다. 컨테이너 TZ가 UTC면 9시간 밀린다. 반면 같은 응답 안의 `guardrail.daily_pnl_today`는 `short_guardrail_state.py:38`이 진짜 KST로 만든 키를 조회한다(L230 `str(today)`). → **한 API 응답 안에 두 개의 시계**가 있다. → V-R08
- `/api/account`의 Upbit 시세 조회는 stdlib `urllib`, 3초 타임아웃, 1회 배치(L136–157). 실패해도 예외를 올리지 않고 `eval_value=None` → `holdings_value`에 **매입원가를 대신 더한다**(L407). 즉 시세 실패 시 총자산이 "원가 기준"으로 조용히 바뀐다 — 주석(L406)이 의도를 밝히고 있다.
- `ledger_drift = ledger_balance - computed_cash`(L418)는 **드리프트를 계산만 하고 임계값 판정·알림이 없다.** UI는 숫자를 회색 서브텍스트로 출력할 뿐이다(index.html:357–360).
- 모든 엔드포인트가 최상위 try로 감싸여 있고 실패 시 500 대신 `error` 필드 + 0값을 돌려준다 — docstring L11의 원칙이 코드와 일치한다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| V15 | **보유 포지션의 진실은 `{long,short}_positions.json`이다** (L51–52) | 현재 미존재 → 포지션 0 + 현금 과대 + 총자산 과소. → V-R01 |
| V16 | 유령 레코드는 `closed_` 접두사가 전부다 (L172) | `reconcile_live_cleared`·`recovered_closing_*` 등 pnl=0 레코드는 통과 (PART4 A40: `exit_reason` 값 사전 없음) |
| V17 | 레코드에 `exit_time`이 없어도 거래 1건이다 (L169–173) | 미청산/부분 레코드가 승률 분모에 |
| V18 | **실현손익 누적이 곧 현금 증감이다** (L417) | 수수료는 pnl에 이미 반영되지만, 입출금·미체결 잔여·부분청산 후 남은 원금은 반영 경로가 없다. PART4 R-05(부분익절이 멀티 state를 갱신 안 함)와 직결 |
| V19 | `DASH_INITIAL_BALANCE`가 시작 자산이며 이후 입출금이 없다 (L38) | 입금 시 현금·총자산이 영구히 어긋난다. 봇 쪽 `INITIAL_BALANCE`와 **별개의 env**라 값이 갈릴 수 있다 |
| V20 | naive ISO 문자열은 KST다 (L89–92) | 컨테이너가 UTC면 "오늘 PnL"이 9시간 밀린다 |
| V21 | 대시보드는 archive를 읽기만 하므로 봇과 무관하다 (L6) | 읽기 자체는 안전하나, **비원자적 쓰기 중 읽기**는 `parse_error`로 표면화된다(L72) — 60초마다 재시도하므로 일시적 |
| V22 | `DATA_DIR/db`, `DATA_DIR/state` 구조가 봇의 `ARCHIVE_DIR`과 같다 (L49–53) | 봇이 `ARCHIVE_DIR`을 바꾸면 대시보드는 모른다. 두 규약을 잇는 코드가 없다 |
| V23 | 인증이 필요 없다 (`0.0.0.0:8080`, `--network host`) | 잔고·포지션·전체 거래내역이 네트워크에 노출. `DASHBOARD-V1-R01.md:79–84`가 Tailscale 내부망을 전제 |
| V24 | 시세 실패 시 매입원가 대체로 충분하다 (L407) | 평가손익이 0으로 보이는 게 아니라 **총자산이 원가로 고정**된다 — 화면상 구분이 `current_price: null` 뿐 |
| V25 | `--workers 1`이므로 동시성 문제가 없다 | 사실. 단 브라우저 4개 API를 `Promise.all`로 동시 호출(index.html:507)하므로 **한 스냅샷이 아니다** — 4개 응답이 서로 다른 순간의 파일을 읽는다 |

---

### 1.3 `dashboard/static/index.html` (522줄)

#### 책임
- 4개 API를 60초 주기로 폴링(L256, L518)하고 카드/표/차트를 그린다.
- Chart.js 두 개: 누적손익 line(L473), 청산사유 doughnut(L441).

#### 확인된 사실
- **Chart.js를 외부 CDN에서 로드한다** — L9 `https://cdn.jsdelivr.net/npm/chart.js@4`. 이 페이지에서 유일한 외부 의존이다. NAS가 외부망에 못 나가면 `Chart is not defined`로 **두 차트만 조용히 실패**하고(에러 표시 없음) 카드·표는 정상 렌더된다. 버전 핀은 major(`@4`)뿐이다.
- **표와 차트의 모집단이 다르다.** `loadHistory()`는 `/api/history?days=0`(전체)를 받아 표에는 `slice(0,30)`(L401)만 쓰지만, `renderReasonChart(data.trades)`(L425)에는 **전체**를 넘긴다. 섹션 제목은 각각 "최근 거래 30건", "청산 사유 분포" — 후자에 기간 표기가 없다.
- `refreshAll()`은 4개 API를 `Promise.all`로 병렬 호출한다(L507–512). `/api/summary`의 `total_pnl`과 `/api/account`의 `realized_pnl_total`은 같은 파일을 **서로 다른 시점에** 읽는다.
- `fetchJson`은 실패 시 `{error: ...}`를 돌려주는데(L284), `loadSummary`/`loadAccount`/`loadHistory`는 그 error를 화면에 반영하지 않는다 — `loadEquity`만 `equity-error`에 표시(L463–465), `loadAccount`는 `data.error`(서버가 만든 문자열)만 표시(L364). **네트워크 자체가 끊기면 카드가 `-`로 바뀔 뿐 "연결 실패"라는 표시가 없다.**
- `updated-at`(L513)은 **fetch 성공 여부와 무관하게** 갱신된다. 데이터가 낡아도 "마지막 갱신: 방금"으로 보인다.
- 포지션 표에 `pnl_pct`를 `${h.pnl_pct}%`로 직접 넣는다(L385) — 서버가 `null`을 주면 `null%`가 출력된다(단 `h.pnl != null` 가드가 있어 실제로는 동시에 null).

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| V26 | CDN에 접근할 수 있다 (L9) | 차트 2개가 무표시로 사라진다 |
| V27 | 60초 갱신이면 충분하다 (L256) | 워처가 10초 간격으로 청산하는 것과 해상도가 다르다 |
| V28 | 청산사유 분포는 전체 기간 기준이어야 한다 (L425) | 표(30건)와 차트(전체)의 모집단 불일치가 라벨로 드러나지 않는다 |
| V29 | 갱신 시각 = 데이터 시각 (L513) | fetch 실패 시에도 최신으로 보인다 |

---

### 1.4 `src/utils/logger.py` — `TradingLogger` (281줄)

#### 책임
- `archive/logs/` 아래 **3개 파일**: `trading.log`(INFO), `error.log`(ERROR), `debug.log`(DEBUG)
- 각각 `TimedRotatingFileHandler(when="midnight", interval=1, backupCount=30)` (L87–93)
- `KSTFormatter`(L25–35)로 **타임스탬프만 KST**
- 싱글톤 `get_logger()` (L259–264)

#### 하지 않는 것
- **stdout으로 내보내지 않는다.** `StreamHandler`가 없고 `logger.propagate`도 손대지 않는다(L79–101). 루트 로거에 핸들러가 없으므로 INFO/DEBUG는 콘솔에 안 나온다. → **`trading.log`와 컨테이너 stdout은 서로 다른 내용을 담는다.**
- 구조화(JSON) 출력을 하지 않는다. 전부 한국어 자연어 문자열.
- 심볼·트랙·포지션ID 같은 필드를 별도 컬럼으로 남기지 않는다 — 메시지 문자열에 섞는다.
- 예외를 처리하지 않는다. `__init__`의 `os.makedirs`(L49)와 핸들러 생성이 실패하면 **`get_logger()` 호출자에게 그대로 전파**된다. 첫 호출은 `main.py:337`(`check_position_sync` 내부).

#### 경계 — `logger.log_*` 호출 전수 (`grep -rn "logger\.log_"`)
| 호출부 | 라인 | 메서드 |
|---|---|---|
| `main.py` | 386, 458 | `log_error` (SYNC 불일치 2케이스) |
| `main.py` | 573 | `log_error` (AI Provider 초기화) |
| `main.py` | 583 | `log_cycle_start` |
| `main.py` | 592, 608, 624, 681 | `log_cycle_end` |
| `main.py` | 687 | `log_balance` |
| `src/order_executor.py` | 131, 188, 363 | `log_trade_execution` (매수실패 / 매수성공 / 매도성공) |
| `src/cycle/short_cycle.py` | 97, 332 | `log_error` |
| `src/cycle/short_cycle.py` | 108 | `log_market_data` |
| `src/cycle/short_cycle.py` | 367 | `log_ai_decision` |
| `src/cycle/short_cycle.py` | 416 | `log_policy_block` |
| `src/cycle/long_cycle.py` | 83, 232 | `log_error` |
| `src/cycle/long_cycle.py` | 307, 332, 368, 478 | `log_cycle_end` |
| `src/cycle/general_cycle.py` | 38 | `log_cycle_end` |

**호출 0건인 메서드**: `log_news_filter`(L140), `log_debug`(L205), `log_regime_change`(L209), `log_entry_check`(L230). 네 개 모두 정의만 존재한다.

#### `trading.log`에 남는 것 / 남지 않는 것

| 남는다 | 근거 |
|---|---|
| 사이클 시작/종료, 종료 사유 문자열 | main.py:583, 592–681, long_cycle 307–478 |
| 잔고·보유 스냅샷 (사이클당 1회) | main.py:687 |
| **SHORT** 시장데이터(가격·RSI·추세·24h) | short_cycle.py:108 |
| **SHORT** AI 판단(액션·확신도·이유 100자) | short_cycle.py:367 |
| 매수/매도 체결 (가격·수량·금액·트랙·사유문자열) | order_executor.py:131/188/363 |
| EntryGuard 차단 | short_cycle.py:416 |
| SYNC 불일치, AI 초기화 실패, 트랙 평가 예외 | error.log + debug.log |

| **남지 않는다** | 어디에 있나 |
|---|---|
| **청산 판단 근거** (`[SHORT_EXIT]` 조건별 분기, `[LONG_EXIT]` TP/SL/트레일링/MaxHold) | `print()` → stdout only (short_track.py:838–890, long_track.py:847–1005) |
| **LONG 시장데이터·AI 판단** | 어디에도 (LONG 사이클은 `log_market_data`/`log_ai_decision`을 부르지 않는다) |
| **PriceWatcher의 감시·청산 판단** | `print()` only (`src/price_watcher.py`) — 체결 자체는 `order_executor.py:363`을 타므로 trading.log에 남는다 |
| **포지션 상태 전이** (save/set_closing/close/rollback/reconcile) | `print()` only, 그것도 `[LONG_STATE]` 접두사가 두 모듈에 중복 (PART4 R-11) |
| **가드레일 발동·해제, 연속 SL 카운터 변화** | `print()` only |
| **DCA 트랜치, 부분익절 단계 전이** | `print()` only |
| **트레일링 고점 갱신** | `print()` only |
| **배치 AI 호출/스로틀 결정** | `print()` only |
| **텔레그램 발송 성공·실패** | `print()` only (telegram_bot.py:109–111) |
| **심볼 선택 근거** (`[CYCLE] source=...`) | `print()` only (main.py:1270) |

#### 로그 파일·로테이션 현황
| 파일 | 생성자 | 로테이션 | 실측 |
|---|---|---|---|
| `archive/logs/trading.log` | TradingLogger | 자정, 30일 | 존재 (`trading.log.2026-02-12` 백업 확인) |
| `archive/logs/error.log` | TradingLogger | 자정, 30일 | 존재 |
| `archive/logs/debug.log` | TradingLogger | 자정, 30일 | 존재 |
| `archive/logs/errors/YYYYMM/error_*.log` | `error_reporter.save_error_report` | **없음** (월별 디렉토리만) | — |
| `archive/logs/live_monitor.log` | `scripts/ops/live_monitor.log_to_file` | **없음** (append only) | — |
| `archive/db/ai_shadow_log.jsonl` | `shadow_logger` | **없음** (append only) | — |
| `logs/stdout_YYYYMMDD.log` | `docker-compose*.yml`의 `tee -a` | **없음** (일별 파일 무한 누적) | `logs/` 실측 27개 항목 |
| Docker json-file 로그 | compose `logging` 옵션 | `max-size: 100m`, `max-file: 5` (= 500MB 상한) | — |

- `TimedRotatingFileHandler`의 자정 판정은 **`time.localtime` 기반**이며 `KSTFormatter`와 무관하다. 컨테이너 TZ가 UTC면 **로그 파일 경계는 UTC 자정, 파일 안의 타임스탬프는 KST**다. → V-R09

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| V30 | 로그 시각은 KST다 (L30) | 히스토리 `exit_time`(로컬 naive)과 대조할 때 9시간 어긋난다 |
| V31 | 로테이션 경계도 KST다 | 아니다 — 핸들러는 로컬시각. 파일명 날짜와 내용 날짜가 불일치 |
| V32 | 프로세스당 로거 1개 (L256–264) | 사실. 단 `_setup_logger`가 `logger.handlers = []`(L83)로 기존 핸들러를 **무조건 제거**하므로, 같은 이름(`trading`/`error`/`debug`)의 로거를 다른 코드가 설정하면 서로를 지운다 |
| V33 | 30일·3파일이면 분석에 충분하다 (L91) | 분석 대상 이벤트의 대부분이 애초에 여기 없다 (위 표) |
| V34 | 로그 디렉토리 생성은 실패하지 않는다 (L49) | 실패 시 `get_logger()` 예외 → `check_position_sync` → 사이클 전체 실패. 메모리 기재 "`__pycache__` 권한 이슈(root-owned)"와 같은 계열 |
| V35 | 한국어 자연어 로그로 사후 분석이 가능하다 | `grep`·파싱 규약이 없다. `exit_reason` 값 사전도 없다(PART4 A40) |

---

### 1.5 `src/utils/telegram_bot.py` — `TelegramNotifier` (298줄)

#### 책임
- 발신 전용. `send_message`(L70), `send_trade_alert`(L115), `send_daily_report`(L173), `send_error_alert`(L224), `send_startup_message`(L246), `send_shutdown_message`(L260), `test_connection`(L271).
- `TEST_NO_TELEGRAM`으로 전면 비활성(L34–40), 4096자 절단(L58–68), plain text 기본(L74).

#### 경계 — 호출부 전수
| 호출부 | 라인 | 메서드 |
|---|---|---|
| `main.py` | 1030 | `TelegramNotifier()` **인스턴스 생성 (유일)** |
| `main.py` | 575 | `send_error_alert` (AI 초기화 실패) |
| `main.py` | 618 | `send_message` (일일 손실 한도 거래중단) |
| `main.py` | 1086 | `send_message` (코인 스캔 결과) |
| `main.py` | 1188 | `send_daily_report` |
| `main.py` | 1250 | `send_startup_message` |
| `main.py` | 1297 | `send_shutdown_message` |
| `src/order_executor.py` | 136 | `send_error_alert` (매수 실패) |
| `src/order_executor.py` | 198 | `send_trade_alert` (BUY) |
| `src/order_executor.py` | 373 | `send_trade_alert` (SELL) |
| `src/utils/alert_dedup.py` | 363, 410 | `send_error_alert` / `send_message` (디듀프 경유) |
| `src/ai/groq_provider.py` | 53–55 | **별도 인스턴스 생성** 후 `send_message` |
| `scripts/ops/live_monitor.py` | 73–76 | **별도 인스턴스 생성** 후 `send_message` |

→ 인스턴스는 `main.py:1030` 하나가 정본이지만 **`groq_provider`와 `live_monitor`가 각자 새로 만든다**(env를 다시 읽는다). `short_track.py:279`·`price_watcher`는 인자로 주입받는다.

#### 확인된 사실
- **송신 실패는 삼켜진다.** `send_message`(L104–111)가 chat별로 try/except하고 `success_count > 0`만 반환한다. 반환값을 검사하는 호출부는 `alert_dedup.py:365, 412` **두 곳뿐**이다. 나머지 11곳은 무시한다 → **매수·매도 알림이 안 갔는지 코드도 로그도 모른다** (실패 시 `print`만, telegram_bot.py:109).
- **포매팅은 try 밖이다.** `send_trade_alert`의 f-string(L150–169)이 먼저 평가된다. `price=None`이면 `TypeError`가 **호출부로 전파**된다. `order_executor.py:373`의 SELL 알림은 try로 감싸이지 않는다 — 상태 정리(L357–364)와 로그(L367)가 끝난 뒤이므로 **매도는 완료됐는데 `SellResult` 반환이 스킵**된다. PART4 R-03과 동일한 형태의 "체결 후 예외" 구조가 알림 경로에도 있다. (추정: `result.price`가 None이 되는 실제 경로는 확인하지 못했다)
- `send_startup_message`(main.py:1250)는 `while True` 루프 **밖**이고 try도 없다. chat 수 × 최대 10초 블록.
- **알림 내용과 히스토리가 서로 다른 계통으로 만들어진다.** `send_trade_alert`의 `pnl`/`pnl_pct`는 `order_executor.execute_sell`이 계산한 값(order_executor.py:325–328)이고, `position_history`에 남는 pnl은 각 state 모듈이 다시 계산한다(PART4 §4.1 "동일 수식 4벌 복붙"). 수식이 같아 값은 일치하지만, **한쪽만 바뀌면 알림과 기록이 갈린다.**
- `send_daily_report`의 `total_value`는 `main.py:1188–1196`이 조립한다 — DRY면 `trading_stats._get_today_stats()["ending_balance"]` + `position_manager`/`short_engine` 기준 평가액, LIVE면 `Trader.get_balance()` + `Trader.get_holdings()`. → **텔레그램 `/stats`, 대시보드 `/api/account`와 또 다른 세 번째 계통.**

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| V36 | 알림 실패는 무시해도 된다 (반환값 미검사 11곳) | 체결은 됐는데 사용자만 모른다. 재전송·큐 없음 |
| V37 | 4096자 절단으로 충분하다 (L63–68) | 잘린 부분에 손익이 있으면 소실. 분할 전송 없음 |
| V38 | `TELEGRAM_CHAT_ID`가 발신·수신 양쪽의 진실이다 | `TelegramNotifier.chat_ids`(L46)와 `TelegramCommandBot.allowed_chat_ids`(L47)가 같은 env를 각자 파싱 — 둘 중 하나만 바뀌는 상황은 없지만 **두 벌 코드** |
| V39 | `datetime.now()`가 사용자 시각이다 (L169, 220, 241, 254, 267) | 컨테이너 로컬(UTC 추정) — 알림 하단 시각이 KST가 아니다 |
| V40 | plain text면 파싱 오류가 없다 (L74) | 사실 (P1-531). 단 명령봇은 반대로 `parse_mode: HTML` 고정(telegram_command_bot.py:180) — **두 봇의 렌더링 규약이 다르다.** 심볼/사유 문자열에 `<`가 들어가면 명령봇 쪽만 깨진다 |

---

### 1.6 `src/utils/alert_dedup.py` (455줄) — 간략

- **책임**: 정합성 알림의 TTL 디듀프(기본 1800초) + 억제 횟수 누적 + 복구 알림. 상태 파일 `archive/state/alert_dedup_state.json`(L55).
- **호출부**: `main.py:391, 462`(SYNC GHOST/MISSING), `main.py:1306`(메인 루프 예외). 키 형식 `{scope}:{symbol}:{case}`(L140).
- **쓰기**: 이 모듈 단독. `atomic_write_json` 사용 + 직접 쓰기 fallback(L103–106). 손상 시 월별 백업(L80–86) — state 모듈들과 같은 규약.
- `format_ops_summary()`(L418)는 `[OPS_SUMMARY]` 한 줄 요약을 만드는데 **호출부가 0건**이다 (grep: 이 파일 밖 참조 없음). 데드 코드.
- **V41**: 발송 **성공 시에만** 기록한다(L365–366). 텔레그램 API가 계속 실패하면 `record_sent`가 안 되어 → 다음 사이클에도 `should_send`가 `first`를 반환 → **매 사이클 재시도**. 디듀프가 무력화되는 조건이 곧 "알림이 안 나가는 조건"이다.
- **V42**: 30분 TTL이면 충분하다 — SYNC 오류가 지속되면 30분마다 1회 알림 + 억제 횟수 요약. PART1 O-R03의 "단발 모드에서 매 사이클 HALT 반복"이 이 파일 덕에 조용해진다(= **HALT가 반복되고 있다는 사실이 알림에서 사라진다**).

### 1.7 `src/error_reporter.py` (222줄) — 간략

- **책임**: uncaught exception을 `archive/logs/errors/YYYYMM/error_{name}_{symbol}_{ts}.log`로 저장. 민감정보 화이트리스트(`SAFE_CONTEXT_KEYS` L28–31).
- **호출부**: `main.py:74`(import), `main.py:528`(`reset_cycle_flag`, 사이클 시작), `main.py:855`(`install_excepthook`, **`main()`에서 1회**), `main.py:1303`(루프 예외 시 명시 저장).
- `sys.excepthook` + `threading.excepthook` 양쪽 등록(L194, L221) → **CommandBot/PriceWatcher 데몬 스레드의 uncaught 예외도 파일로 남는다.** 단 CommandBot의 `_poll_loop`는 최상위 except가 있어 스레드가 죽지 않으므로 여기 도달하지 않는다.
- **V43**: 사이클당 1건이면 충분하다(`_saved_this_cycle` L34, L66). 같은 사이클의 2번째 이후 예외는 `force=True`가 아니면 저장되지 않는다.
- 로테이션·상한이 없다. 월별 디렉토리만 나뉜다.

### 1.8 `src/ai/shadow_logger.py` (108줄) — 간략

- **책임**: `AI_SHADOW_ENABLED=true`일 때 OpenAI 섀도 판단을 `archive/db/ai_shadow_log.jsonl`에 append(L101–104).
- **호출부**: `main.py:795` 1곳 (배치 AI 직후).
- 함수 전체가 try로 감싸여 있고 어떤 예외도 전파하지 않는다(L74, L106) — docstring이 명시. **관측 모듈 중 격리가 가장 명확한 코드다.**
- 소비자: `scripts/score_shadow.py`(수동 실행).
- 로테이션·상한 없음. `provider`는 프로세스당 1회만 생성 시도하고 실패 시 영구 no-op(L44–45).

### 1.9 리포트 생성 계열 — 간략

**`scripts/report/generate_dashboard.py` (475줄)**
- 텔레그램 `/dashboard`가 subprocess로 호출(telegram_command_bot.py:510–514). **stdout 마지막 줄 = PNG 경로**라는 규약(L469 / 봇 L520). 진단 메시지는 전부 stderr로 보낸다(L460–466).
- `DB_PATH`를 `Path(__file__).parent.parent.parent / "archive" / "db"`로 **하드코딩**(L26) — `ARCHIVE_DIR` env를 무시한다. PART4 §3이 지적한 `filters/trend_filter.py`의 하드코딩과 같은 계열.
- 필터 `exit_price > 0`(L50), 승 `pnl>0`·무 `pnl==0`·패 `pnl<0`, 승률 분모 전체(L75), `avg_loss` **양수**(L78).
- `market` 필터 없음. 트랙 분해는 `track == "SHORT"/"LONG"`(L124–125, L307–308)이므로 **`track="KIS_LONG"` 레코드는 두 막대 어디에도 안 들어가지만 상단 카드의 Total에는 들어간다.**

**`scripts/ops/live_monitor.py`**
- 별도 실행(cron 추정). `archive/logs/live_monitor.log`에 append(L50–56) + 텔레그램 발송(L73–76, 새 Notifier 인스턴스).
- 가드레일(`short_guardrail_state.json`) + 히스토리를 직접 파싱(L42–43). `ARCHIVE_DIR` env는 존중한다(L37).
- 필터가 또 다르다: 일일 리포트는 `exit_time.startswith(today)`(L90), Phase4는 `exit_reason and exit_time`(L240).
- 데이터 품질 체크(`entry_rsi`/`mfe_pct` 기록률, L149–155)를 하는 **유일한 곳**이다.
- `market` 필터 없음.

**`scripts/analyze_entry_freshness.py`**
- `market == "kis"`를 거르는 **유일한 소비자**(L104). 나머지 전부는 이 필드를 모른다.

### 1.10 `src/trading_stats.py`의 기간통계 — 데드 코드 (PART4 §1.2 보완)

PART4는 이 파일을 [4] 기록 파트로 감사했으나, **관측용 집계 API가 통째로 죽어 있다는 사실은 기록되지 않았다.** 호출부 전수 조사 결과:

| 메서드 | 라인 | 호출부 |
|---|---|---|
| `get_daily_summary` | 385 | `print_daily_summary` 내부만 |
| `get_short_daily_summary` | 366 | `print_daily_summary` 내부만 |
| `print_daily_summary` | 441 | `main.py:615`, `cycle/general_cycle.py:40` ✅ |
| `get_overall_stats` | 403 | **0건** |
| `print_overall_stats` | 471 | **0건** |
| `_get_period_stats` | 488 | **0건** |
| `get_weekly_stats` / `get_monthly_stats` / `get_yearly_stats` | 545/551/557 | **0건** |
| `get_all_period_stats` | 563 | **0건** |
| `print_all_stats` | 567 | **0건** |

→ **약 180줄이 호출되지 않는다.** 그 사이 `telegram_command_bot.py`가 `_calculate_stats`(L115) + `_filter_by_date_range`(L100) + `cmd_weekly/monthly/yearly`(L599–687)로 **같은 기능을 `position_history.json` 기반으로 재구현**했다(모듈 docstring L5의 "P1-622: position_history 기반 통계"). 두 구현은 승 정의(`pnl>=0` vs `pnl>0`)와 PF 예외 처리가 다르다.

---

## 2. 데이터 소스 계보 (표시항목 × 출처 × 계산 주체)

**볼드 = 계산식이 소비자마다 다른 항목.**

| 표시 항목 | 표시처 | 출처 파일 | 접근 방법 | 계산 주체 |
|---|---|---|---|---|
| 보유 포지션 목록 | 텔레그램 `/stats`, `/status` | `state/short_position_state.json`, `state/long_position_state.json` | **직접 파싱** (L76, L87) | 봇 자체 (L409–429) |
| **보유 포지션 목록** | 대시보드 `/api/positions`, `/api/account` | `state/short_positions.json`, `state/long_positions.json` (**미존재**) | **직접 파싱** (app.py:51–52) | 대시보드 자체 (L101–133) |
| 보유 포지션 목록 | 데일리 리포트 (텔레그램) | `state/positions.json` + `ShortEngine` in-memory | `position_manager.get_active_positions()`, `get_short_engine()` | `main.py:1150–1161` |
| 평가손익 (미실현) | 텔레그램 `/stats` | 위 + `pyupbit.get_current_price` | 개별 호출 (L446) | 봇 (L450–453, 수수료 제외) |
| 평가손익 (미실현) | 대시보드 계좌 카드 | 위 + Upbit `/v1/ticker` 배치 | urllib (app.py:136) | 대시보드 (L378–391, 수수료 제외) |
| **현금 잔고** | 텔레그램 `/stats` | DRY: `db/trading_stats.json` `daily_stats[max].ending_balance` / LIVE: Upbit API | **직접 파싱** (L373) / `pyupbit.Upbit` (L394) | 봇 (L367–398) |
| **현금 잔고** | 대시보드 "현금" | `DASH_INITIAL_BALANCE` env + `db/position_history.json` + 멀티 state | **직접 파싱** (app.py:49, 51–52) | `computed_cash` (app.py:417) |
| **현금 잔고** | 데일리 리포트 | DRY: `trading_stats._get_today_stats()` / LIVE: `Trader.get_balance` | 메서드 호출 | `main.py:1145–1173` |
| 장부 잔고 + 드리프트 | 대시보드 서브텍스트 | `db/trading_stats.json` | **직접 파싱** (app.py:341) | `ledger_drift` (app.py:418) |
| **실현 PnL (기간)** | 텔레그램 `/daily·/weekly·/monthly·/yearly` | `db/position_history.json` | **직접 파싱** (L63) | `_calculate_stats` (L115) |
| **실현 PnL (기간)** | 대시보드 카드 | `db/position_history.json` | **직접 파싱** (app.py:49) | `api_summary` (app.py:203–216) |
| 실현 PnL (전체) | PNG 리포트 | `db/position_history.json` | **직접 파싱, 경로 하드코딩** (gen:26) | `calc_stats` (gen:55) |
| 실현 PnL (일별) | live_monitor | `db/position_history.json` | **직접 파싱** (lm:43) | `daily_report` (lm:131–147) |
| **승률 / 승·패·무** | 텔레그램·대시보드·PNG | 동일 파일 | 각자 파싱 | **3벌, 정의 상이** (§4.2) |
| **Profit Factor** | 텔레그램·PNG (+`trading_stats` 데드코드) | 동일 파일 | 각자 파싱 | **3벌, 예외 처리 상이** |
| 누적손익 곡선 | 텔레그램 `/chart_pnl` | `db/position_history.json` | 직접 파싱 | 봇 (L743–748, **정렬 없이 파일 순서**) |
| 누적손익 곡선 | 대시보드 | 동일 | 직접 파싱 | `api_equity` (app.py:301, **exit_time 정렬**) |
| 누적손익 곡선 | PNG 리포트 | 동일 | 직접 파싱 | gen:51 (**exit_time 정렬**) |
| 청산사유 분포 | 대시보드 도넛 | 동일 | `/api/history?days=0` | `renderReasonChart` (index:428) |
| MFE / target_tp / entry_rsi | 대시보드 표, live_monitor | 동일 (SHORT 레코드에만 존재) | 직접 파싱 | 표시만 |
| SHORT 가드레일 | 대시보드, live_monitor | `state/short_guardrail_state.json` | **직접 파싱** (app.py:53, lm:42) | 표시만 |
| LONG 가드레일 | **어디에도 없음** | — | — | in-memory only (PART4 §2.4) |
| SHORT 일일 운영지표 | stdout `print_daily_summary` | `TradingStats.short_daily_stats` (**영속화 안 됨**) | 메서드 | PART4 §1.2 |
| 봇 모드/엔진 ON·OFF | 텔레그램 `/status` | env (`DRY_RUN`, `*_ENABLED`) | `os.getenv` (L545–547) | 표시만 (실제 엔진 상태 아님) |
| HALT 상태 | **어디에도 없음** | `main._trading_halted` (전역) | — | PART1 O-R03 |
| 체결 기록 | `archive/logs/trading.log` | — | `TradingLogger` | order_executor:131/188/363 |
| 청산 판단 근거 | **stdout only** | — | `print()` | short_track/long_track |
| AI 섀도 비교 | `archive/db/ai_shadow_log.jsonl` | — | append | `shadow_logger:101` |
| 예외 스냅샷 | `archive/logs/errors/YYYYMM/` | — | `save_error_report` | `error_reporter:157` |

### 2.1 직접 파싱 지점 전수 (**12곳**)

| # | 파일:라인 | 대상 | 정식 모듈 존재? |
|---|---|---|---|
| 1 | `src/telegram_command_bot.py:63` | `db/position_history.json` | ✅ `state.position_history` |
| 2 | `src/telegram_command_bot.py:76` | `state/short_position_state.json` | ✅ `state.short_position_state` |
| 3 | `src/telegram_command_bot.py:87` | `state/long_position_state.json` | ✅ `state.long_position_state` |
| 4 | `src/telegram_command_bot.py:373` | `db/trading_stats.json` | ✅ `TradingStats` |
| 5 | `dashboard/app.py:49` | `db/position_history.json` | (별 프로세스) |
| 6 | `dashboard/app.py:50` | `db/trading_stats.json` | (별 프로세스) |
| 7 | `dashboard/app.py:51` | `state/short_positions.json` | (별 프로세스) |
| 8 | `dashboard/app.py:52` | `state/long_positions.json` | (별 프로세스) |
| 9 | `dashboard/app.py:53` | `state/short_guardrail_state.json` | (별 프로세스) |
| 10 | `scripts/report/generate_dashboard.py:26` | `db/position_history.json` | ✅ (+ `ARCHIVE_DIR` 무시) |
| 11 | `scripts/ops/live_monitor.py:42–43` | `state/short_guardrail_state.json`, `db/position_history.json` | ✅ |
| 12 | `scripts/analyze_entry_freshness.py:340` | `db/position_history.json` (인자로 경로) | ✅ |

PART4 §3이 "`telegram_command_bot` 4곳, `dashboard` 5곳"으로 세었던 것과 일치하며, **스크립트 3곳이 추가**된다. 대시보드는 프로세스가 분리되어 있어 직접 파싱이 불가피하지만, **텔레그램 봇 4곳은 같은 프로세스 안에서 모듈을 우회한다.**

---

## 3. 책임과 경계 — 누가 무엇을 관측하는가

| 모듈 | 관측 대상 | 출력 매체 | 호출자 | 프로세스 |
|---|---|---|---|---|
| `TradingLogger` | 사이클·체결·시장데이터(SHORT)·AI(SHORT)·에러 | `archive/logs/*.log` | main, order_executor, cycle×3 | 봇 |
| `print()` ×1,157 | 그 외 전부 | stdout → Docker json-file + `logs/stdout_*.log` | 51개 파일 | 봇 |
| `TelegramNotifier` | 체결·에러·일일리포트·기동/종료 | 텔레그램 (발신) | main, order_executor, alert_dedup, groq_provider, live_monitor | 봇 + 스크립트 |
| `AlertDedup` | 정합성 알림 억제 | `state/alert_dedup_state.json` + 텔레그램 | main×3 | 봇 |
| `TelegramCommandBot` | 포지션·잔고·기간통계·차트 | 텔레그램 (수신+발신) | main (`--loop`일 때만) | 봇 (데몬 스레드) |
| `error_reporter` | uncaught exception + 컨텍스트 | `archive/logs/errors/` | main (excepthook) | 봇 (모든 스레드) |
| `shadow_logger` | AI 판단 비교 | `db/ai_shadow_log.jsonl` | main:795 | 봇 |
| `dashboard/app.py` | PnL·승률·포지션·가드레일·계좌 | HTTP JSON → 브라우저 | 없음 (uvicorn) | **별도 컨테이너** |
| `generate_dashboard.py` | 전체 통계 PNG | `archive/reports/dashboard_*.png` | 텔레그램 `/dashboard` (subprocess) | **별도 프로세스** |
| `live_monitor.py` | 가드레일·당일거래·데이터품질 | `logs/live_monitor.log` + 텔레그램 | cron (추정) | **별도 프로세스** |

**관측 주체가 5개 프로세스에 흩어져 있고, 그 사이의 계약은 전부 "파일 경로 + JSON 스키마"다.** 스키마를 강제하는 코드는 없다 (`position_history.append_history`는 어떤 dict든 받는다 — PART4 §1.5).

---

## 4. 일관성 위험 — 계산식이 실제로 갈리는 항목

### 4.1 "청산 완료 거래" 필터 — 4가지

| 소비자 | 코드 | 필터 |
|---|---|---|
| 텔레그램 | `telegram_command_bot.py:98` | `exit_price > 0 and exit_time` |
| 대시보드 | `dashboard/app.py:170–173` | `not exit_reason.startswith("closed_")` |
| PNG 리포트 | `generate_dashboard.py:50` | `exit_price > 0` |
| live_monitor(Phase4) | `live_monitor.py:240` | `exit_reason and exit_time` |
| live_monitor(일일) | `live_monitor.py:90` | `exit_time.startswith(today)` |

**어느 것도 `closed_`와 `exit_price>0`을 동시에 보지 않는다.** 로컬 실측(29건): 텔레그램·PNG는 28건, 대시보드·live_monitor는 29건.

### 4.2 승·패·무 정의와 승률 분모 — 3가지

| 소비자 | 승 | 패 | 무 | 승률 분모 | 실측 승률 |
|---|---|---|---|---|---|
| `telegram_command_bot.py:129–147` | `pnl > 0` | `pnl < 0` | (개념 없음) | `len(trades)` | **100.0%** |
| `dashboard/app.py:217–221` | `pnl > 0` | `pnl < 0` | `pnl == 0` | `len(records)` | **96.6%** |
| `generate_dashboard.py:63–75` | `pnl > 0` | `pnl < 0` | `pnl == 0` | `len(records)` | **100.0%** |
| `trading_stats.py:415–419` (**데드코드**) | **`pnl >= 0`** | `pnl < 0` | — | `len(all_trades)` | — |
| `trading_stats.py:256` (`record_trade`, 살아있음) | **`pnl >= 0`** | `pnl < 0` | — | `trade_count` | — |

→ **`pnl == 0` 레코드를 `trading_stats`는 승으로, 나머지 셋은 승이 아닌 것으로 센다.** PART4 A17이 예고한 그대로다. 승률 차이는 필터 차이(§4.1)와 곱해져 화면마다 다른 숫자를 만든다.

### 4.3 Profit Factor 예외 처리 — 2가지
- 손실 0 & 이익 0: 텔레그램 `0`(L141), PNG `0`(L83), `trading_stats` **`inf`**(L427).
- 손실 0 & 이익 >0: 세 곳 모두 `inf`. 텔레그램은 `{pf:.2f}` 포맷(L620)이라 `inf`로 출력된다.

### 4.4 평균 손실 부호 — 2가지
- 텔레그램 L150: **음수** (`-total_loss/len`)
- PNG L78: **양수** (`total_loss_pnl/len`)

### 4.5 "이번 주" 정의 — 2가지
- 텔레그램 L605: **ISO 월요일 ~ 오늘**
- 대시보드 L201: **롤링 7일**
- `trading_stats.get_weekly_stats`(데드): ISO 월요일

### 4.6 현금 잔고 — 3가지 (§2 표)
텔레그램(장부 그대로) / 대시보드(자체 계산) / 데일리 리포트(장부 + 실시간 평가). **대시보드만 장부를 불신하고, 나머지 둘은 장부를 그대로 쓴다.**

### 4.7 누적손익 곡선의 정렬 — 2가지
- 텔레그램 `cmd_chart_pnl`(L743): `trades`를 **정렬하지 않고** 파일 순서대로 누적. `position_history`는 append 순서이므로 대체로 시간순이지만, **부분익절·reconcile 레코드가 끼면 순서가 뒤집힐 수 있다.** x축은 날짜인데 y는 파일 순서 누적 → 선이 뒤로 갈 수 있다.
- 대시보드(app.py:301), PNG(gen:51): `exit_time` 기준 정렬.

### 4.8 타임존 — 3가지 시계가 한 시스템 안에
| 계통 | 시각 기준 | 근거 |
|---|---|---|
| 히스토리 `exit_time`/`entry_time` | **컨테이너 로컬 naive** | `datetime.now()` ×4 (long_position_state:297 등) |
| 텔레그램 봇 집계 | **컨테이너 로컬** | `date.today()`(L580), `fromisoformat`(L108) |
| `trading_stats` 일자 키 | **컨테이너 로컬** | `date.today()` (trading_stats.py:125) |
| `TradingLogger` 타임스탬프 | **KST 고정** | `KSTFormatter`(logger.py:30) |
| `TradingLogger` 파일 로테이션 | **컨테이너 로컬** | `TimedRotatingFileHandler` 내부 `localtime` |
| 대시보드 집계 | **KST** (naive는 KST로 간주) | app.py:55, 89–98 |
| SHORT 가드레일 일/주 키 | **KST 명시** | short_guardrail_state.py:38, 43 |
| live_monitor | **KST 명시** | live_monitor.py:45, 83 |

`Dockerfile`·`docker-compose*.yml`·`.env.example`·`coinet.env.master` 어디에도 `TZ` 설정이 없다(grep 0건). `python:3.11-slim` 기본은 UTC. PART1 §0이 기록한 "타임존을 명시 지정하는 코드 0건"은 **관측 계층에서는 반대로 KST를 명시하는 코드가 3곳 있어서 오히려 갈라진다.**

---

## 5. 로깅 체계 현황

### 5.1 분포
| 방식 | 건수 | 파일 수 |
|---|---|---|
| `print()` (`src/` + `main.py`) | **1,157** | 51 / 61개 파일 |
| `print()` (`scripts/`) | 880 | — |
| `print()` (`dashboard/`) | **0** | — |
| `logging` 모듈 import (`src/`+`main.py`+`dashboard/`) | **1** | `src/utils/logger.py`뿐 |
| `TradingLogger` 메서드 호출 | **25곳** | 5개 파일 |

상위 print 파일: `main.py`(138), `short_track.py`(116), `long_track.py`(61), `trading_stats.py`(56), `long_position_state.py`(50), `short_cycle.py`(50), `long_cycle.py`(49).

**`short_track.py`·`long_track.py`는 판단 로직의 본체인데 `TradingLogger`를 아예 import하지 않는다** (grep: 두 파일에 `get_logger` 0건). 즉 **"왜 사고 왜 팔았는가"는 구조적으로 로그 파일에 들어갈 수 없다.**

### 5.2 분석에 필요한데 trading.log에 없는 이벤트 (§1.4 표의 요약)
1. 청산 판단 분기 (`[SHORT_EXIT]`, `[LONG_EXIT]`) — **2026-07-17 사건의 직접 원인, 미해소**
2. LONG 시장데이터·AI 판단 (SHORT만 기록됨)
3. PriceWatcher 감시 루프 (체결만 기록)
4. 포지션 상태 전이 (save/closing/close/rollback/reconcile)
5. 가드레일 발동·해제 (하방방어 = 북극성 A 직결)
6. DCA 트랜치·부분익절 단계
7. 트레일링 고점 갱신
8. 텔레그램 발송 성공/실패
9. 심볼 선택 근거 (`[CYCLE] source=`)
10. 배치 AI 스로틀 판정

### 5.3 stdout 경로
`docker-compose.yml:12–17` / `docker-compose.prod.yml:19–24`:
```
python main.py --symbol KRW-BTC 2>&1 | tee -a /app/logs/stdout_$(date +%Y%m%d).log
```
- Docker json-file 로그는 `max-size: 100m`, `max-file: 5`로 상한이 있다.
- **`logs/stdout_YYYYMMDD.log`는 상한도 정리 규칙도 없다.** 일자별 파일이 무한 누적된다. (실측: `logs/`에 27개 항목, 백테스트 로그 포함 4.4MB — 운영 stdout 파일은 로컬엔 없음)
- `tee`는 파이프이므로 `PYTHONUNBUFFERED=1`(Dockerfile:5)이 없으면 버퍼링될 수 있다 — 설정되어 있어 문제없다.
- PART1 O-R01 재확인: 이 명령에는 **`--loop`가 없다.** `--loop` 없이 뜨면 `TelegramCommandBot`이 생성되지 않는다(main.py:1221–1226). **관측 관점에서: 명령봇도, 기동 알림도, 루프 예외 알림도 없는 봇이 된다.**

### 5.4 로그 파일 종류·로테이션
§1.4 표 참조. **상한이 있는 것은 `TradingLogger` 3종(30일)과 Docker json-file(500MB)뿐**이고, `errors/`·`live_monitor.log`·`ai_shadow_log.jsonl`·`logs/stdout_*.log`는 전부 무한이다.

---

## 6. 장애 격리

| 관측 요소 | 매매 루프에 영향 | 근거 |
|---|---|---|
| **대시보드 전체** | **없음** | 별도 컨테이너/프로세스. 봇 코드 import 0건. archive 읽기만. 크래시해도 봇은 모른다 (= 대시보드가 죽은 것도 봇은 모른다) |
| **CommandBot 초기화** | **없음** | `main.py:1223–1231`이 `ValueError`/`Exception`을 각각 잡고 `cmd_bot=None`으로 계속 진행 |
| **CommandBot 실행 중 예외** | **없음** (스레드 내부 격리) | `_poll_loop` L963 최상위 except + 지수 백오프. 데몬 스레드라 프로세스 종료를 막지 않는다 |
| CommandBot의 **자원 경합** | **있음 (약)** | 같은 프로세스: pyupbit 레이트리밋 공유(L446), matplotlib 렌더링 중 GIL 점유, `/dashboard`는 subprocess 60초 타임아웃(L513) |
| **`shadow_logger`** | **없음** | 함수 전체 try (L74, L106), docstring이 명시 |
| **`error_reporter`** | **없음** | `save_error_report` 전체 try (L164–167), 실패 시 stderr만 |
| **`AlertDedup` 상태 저장** | **없음** | `_save_state` 전체 try (L107) |
| **`send_deduped_alert`** | 부분 | 함수 자체에 try 없음. 내부 `notifier.send_error_alert` → `send_message`는 chat별 try. `dedup.record_sent` → `_save_state` try. → 실질 안전 |
| **`TelegramNotifier.send_message`** | **없음** | chat별 try/except (L104–111) |
| **`TelegramNotifier.send_trade_alert` 포매팅** | **있음** | f-string(L150–169)은 try 밖. `order_executor.py:373` 호출도 try 밖 → **매도 체결 후 예외 시 `SellResult` 반환이 스킵**된다 (PART4 R-03 동형) |
| **`send_startup_message`** | 부분 | `main.py:1250`, 루프 밖·try 밖. chat당 최대 10초 블록 (예외는 `send_message` 내부에서 흡수) |
| **`send_daily_report`** | **없음** | `main.py:1255`가 `while True: try:`(L1253) 안 |
| **`TradingLogger` 초기화** | **있음** | `__init__`의 `os.makedirs`(L49)·핸들러 생성에 try 없음 → `get_logger()`가 예외를 던지면 `check_position_sync`(main.py:337)에서 사이클이 죽는다 |
| **`TradingLogger` 기록 실패** | **없음** | `logging`은 핸들러 오류를 내부에서 삼킨다 (기본 `raiseExceptions`가 stderr로만 출력) |
| **`generate_dashboard` subprocess** | **없음** | 별 프로세스, 60초 타임아웃, `TimeoutExpired`/`Exception` 모두 처리 (L532–535) |

**요약: 관측 계층의 격리는 대체로 잘 되어 있다.** 예외는 두 개 — ① `TradingLogger` 생성 실패, ② `send_trade_alert` 포매팅 예외. 둘 다 "관측이 매매를 죽이는" 방향이다. 반대 방향(매매가 관측을 죽임)은 없다. **다만 격리가 잘 된 결과, 관측이 조용히 멈춘 것을 아무도 감지하지 못한다** — 대시보드 다운·명령봇 백오프·텔레그램 발송 실패에 대한 감시가 없다.

---

## 7. 위험 지점 (V-R01 ~ V-R15)

심각도 순. 앞선 감사와 겹치면 참조로 연결한다.

### V-R01 ⚠️ 최상 — 대시보드가 존재하지 않는 파일을 포지션의 진실로 삼는다

`dashboard/app.py:51–52`가 읽는 `state/short_positions.json`·`state/long_positions.json`은 **로컬 `archive/state/`에 없다** (PART4 §1.3에서 이미 확인, 이번에 재확인). 실제로 갱신되는 것은 `short_position_state.json`(단일 슬롯)이다.

결과 (`api_account`, L358–419):
- `positions = []` → `open_positions = []` → `invested_total = 0`, `holdings_value = 0`
- `computed_cash = DASH_INITIAL_BALANCE + 실현손익` — **보유 중인 포지션의 매입원가가 차감되지 않는다**
- `total_asset = computed_cash + 0` — 포지션 평가액이 빠진다
- `ledger_drift = ledger_balance - computed_cash` — **드리프트 감시 지표 자체가 오염된다.** 드리프트가 커 보이는 원인 중 하나가 여기일 수 있다 (추정: `trading_stats` 쪽 드리프트(PART4 R-08)와 구분되지 않는다)
- UI는 `positions-wrap`에 "포지션 없음"만 표시하고 `file_not_found` 에러를 띄우지 않는다 (index.html:372–374)

동시에 텔레그램 `/stats`는 단일 슬롯 파일을 읽어 **"SHORT KRW-XXX 보유 중"**을 정상 표시한다. **같은 순간 두 화면이 정반대를 말한다.**

### V-R02 ⚠️ 최상 — KIS 레코드가 코인 통계에 섞인다 (`market` 필터 부재)

`kis/adapter-skeleton` 브랜치의 `main_kis.py:312`가 **같은 `position_history.json`에** `{"track": "KIS_LONG", "market": "kis", ...}`를 append한다(`append_history` 호출, 브랜치 확인).

`market`을 보는 소비자는 **`scripts/analyze_entry_freshness.py:104` 단 하나**다. 나머지 전부가 무필터:

| 소비자 | KIS 레코드 처리 |
|---|---|
| `dashboard/app.py:170` | 승률·PnL·`realized_pnl_total`·`computed_cash`에 **전부 포함** → 주식 손익이 코인 현금에 더해진다 |
| `telegram_command_bot.py:98` | 일/주/월/연/전체 통계에 **전부 포함** |
| `generate_dashboard.py:50` | 상단 카드 Total에 포함. 단 `track` 분해 막대(L307–308)는 `SHORT`/`LONG`만 보므로 **막대 합 ≠ Total** |
| `live_monitor.py` | 당일 거래 목록·Phase4 분석에 포함 (Phase4는 `track=="SHORT"` 필터가 있어 실질 배제) |

배경 문서 기재(2026-08-17 발견, 미수정)를 **재확인**했으며, 범위가 대시보드 1곳이 아니라 **소비자 4곳 중 3곳**임을 추가로 확인했다. `main.py`에 `market` 필드를 쓰는 코드는 main 브랜치에 없으므로 **현재는 잠복 상태**이고, KIS 병합 시점에 즉시 발현한다.

### V-R03 ⚠️ 상 — "청산 완료"와 "승"의 정의가 4벌/3벌이라 화면마다 승률이 다르다

§4.1·§4.2 참조. 로컬 실측으로 이미 **100.0% vs 96.6%**가 관측된다.

2026-07-12에 고쳤다는 "승률 분모 불일치"는 같은 뿌리(=`position_history` 레코드 해석 규약이 코드에 없다)의 다른 가지였고, **규약을 만들지 않은 채 한 소비자만 고쳤으므로 다른 소비자에서 재발했다.** PART4 A37("레코드 1개 = 거래 1건")과 A40("`exit_reason` 값 사전 없음")이 관측 계층으로 전파된 형태다.

부분익절 레코드(`partial: True`, `order_executor.py:428`)가 쌓이기 시작하면 **네 소비자 모두 부분익절 3건을 거래 3건으로 세게 된다** — `"partial"` 키를 **쓰는 곳은 `order_executor.py:428` 1곳, 읽는 곳은 0곳**이다 (`grep -rn '"partial"' src/ main.py dashboard/` → 1건).

### V-R04 ⚠️ 상 — 현금 잔고가 3계통이고, 그중 둘이 "신뢰 불가"로 판정된 장부를 쓴다

`dashboard/app.py:14–17`이 명시적으로 폐기한 `trading_stats.json`의 `ending_balance`를:
- `telegram_command_bot.py:379–383`가 `/stats`의 "🏦 현금 잔고"로 그대로 표시
- `main.py:1147`가 데일리 리포트의 `total_value` 기반값으로 사용

→ **사용자가 가장 자주 보는 두 채널(텔레그램)이 폐기된 값을 보여주고, 정정된 값은 대시보드에만 있다.** 게다가 텔레그램은 기준일(`balance_date`)조차 표시하지 않아 **며칠 전 잔고를 현재값으로 오인**할 수 있다.

### V-R05 ⚠️ 상 — 청산 판단 근거가 여전히 로그 파일에 없다 (7/17 구조 미해소)

`short_track.py`·`long_track.py`는 `TradingLogger`를 import하지 않는다. `[SHORT_EXIT] decision=EXIT reason=stop_loss priority=1`(short_track.py:866) 류가 전부 `print()`다.

→ 사후 분석은 여전히 **타임스탬프 없는 stdout**(`logs/stdout_YYYYMMDD.log` 또는 `docker logs`)에 의존한다. `trading.log`에는 체결(`log_trade_execution`, order_executor:363)만 남으므로 **"몇 시에 어떤 조건으로 나가기로 했는가"와 "몇 시에 체결됐는가"를 붙일 수 없다.**

배경 문서가 "핵심 이벤트 ~50줄만 우선 이관"으로 방향을 잡았으나 **착수되지 않았음**을 코드로 확인했다.

### V-R06 ⚠️ 상 — 텔레그램 봇의 torn read가 "포지션 없음"으로 조용히 오보한다

`_load_short_position`(L74–83)·`_load_long_position`(L85–94)은 `except Exception: return None`이다.

state 파일 중 `trading_stats.json`·`short_guardrail_state.json`·`long_state.json`·`short_scan_state.json`·`long_rsi_state.json`·`entry_state.json`은 **비원자적 쓰기**다(PART4 R-12). `{long,short}_position_state.json`은 `atomic_write_json`을 쓰지만 `long_position_state.py:119`·`:770` 두 경로는 직접 `json.dump`다.

명령봇은 **매매 프로세스와 같은 프로세스의 다른 스레드**에서 이 파일들을 읽는다. 쓰기 도중 읽으면:
- `/stats` → "보유 중인 포지션이 없습니다"
- `/status` → "SHORT 포지션: 없음"

**파싱 실패와 진짜 포지션 없음이 화면에서 구분되지 않는다.** 대시보드는 같은 상황을 `parse_error` 문자열로 표면화한다(app.py:72) — 두 소비자의 실패 처리 철학이 반대다.

### V-R07 ⚠️ 중상 — 타임존이 3계통으로 갈라져 "오늘"이 화면마다 다르다

§4.8 표 참조. 컨테이너 TZ 미설정(= UTC 추정)이면:
- 텔레그램 `/daily`의 "오늘" = UTC 날짜
- 대시보드 `today_pnl`의 "오늘" = **KST 날짜 라벨이지만 실제로는 UTC 시각을 KST로 오해석**한 결과
- 대시보드 같은 응답의 `guardrail.daily_pnl_today` = **진짜 KST 키 조회** → 두 값이 다른 하루를 가리킨다
- `trading.log` 타임스탬프 = KST, 파일 로테이션 경계 = UTC 자정

→ **한 화면 안에서 "오늘 PnL"과 "오늘 가드레일 손익"이 서로 다른 날을 말한다.** 로그 파일은 KST 09:00에 시작해서 다음날 KST 08:59에 끝난다.

(추정: 실제 NAS 컨테이너에 `TZ=Asia/Seoul`이 주입되어 있을 가능성이 있으나, repo의 어떤 파일에도 근거가 없다.)

### V-R08 ⚠️ 중상 — 알림 발송 실패를 아무도 모른다

`TelegramNotifier.send_message`의 반환값을 검사하는 곳은 `alert_dedup.py:365, 412` 두 곳뿐이다. `order_executor.py:198`(매수)·`:373`(매도)·`main.py:618, 1086, 1188, 1250, 1297`는 전부 무시한다.

발송 실패 시 남는 것은 `print(f"[Telegram] {chat_id} 전송 실패: {response.text}")`(telegram_bot.py:109) — **stdout only, trading.log에 없음.** 재전송·큐·실패 카운터 없음.

→ 텔레그램 봇 토큰 만료·네트워크 단절 시 **매매는 계속되고 사용자는 아무 알림도 못 받으며, 그 사실 자체가 어디에도 기록되지 않는다.**

### V-R09 ⚠️ 중상 — 관측이 멈춘 것을 감시하는 장치가 없다

- 대시보드 컨테이너가 죽으면: 봇은 모른다. 알림 없다.
- CommandBot이 백오프 300초로 퇴화하면: `print`만, 알림 없다(`_poll_loop` L966).
- `--loop` 없이 기동되면 CommandBot 자체가 없다(PART1 O-R01) — **`send_startup_message`도 없으므로 "봇이 다르게 떴다"는 신호가 전혀 없다.**
- `live_monitor.py --check-risk`가 `position_history.json` 24시간 미갱신을 감지하지만(L185), **이 스크립트가 실행되고 있는지를 감시하는 것은 없다** (cron 등록 여부는 repo에 없음, 추정).

### V-R10 ⚠️ 중 — 누적손익 차트가 정렬 없이 그려진다 (텔레그램)

`cmd_chart_pnl`(L743–748)은 `trades`를 `exit_time`으로 정렬하지 않고 파일 순서대로 `running_total`을 누적하면서 x축엔 `exit_time`을 찍는다.

`position_history`는 append 순서라 대체로 시간순이지만:
- reconcile 청산은 **과거 진입의 뒤늦은 정리**라 `exit_time`이 최신이어도 순서가 어긋날 수 있고
- 부분익절 레코드(`order_executor.py:409–430`)와 전량청산 레코드가 다른 경로로 append된다
- PriceWatcher 스레드와 메인 사이클이 락 없이 append한다(PART4 R-04)

→ x축이 뒤로 가는 지그재그 선이 나올 수 있다. 대시보드·PNG는 정렬한다(app.py:301, gen:51).

### V-R11 ⚠️ 중 — 500건 롤링이 "전체 통계"의 조용한 상한이다

`position_history.py:23` `MAX_HISTORY = 500`, L92–93이 경고 없이 자른다(PART4 A38).

관측 계층의 **"전체" 표시 전부**가 이 파일 기반이다: 텔레그램 `/report`→전체, `/yearly`, `chart_pnl`; 대시보드 `total_pnl`·`total_trades`·`win_rate`·`/api/equity?days=0`; PNG 리포트 전체.

→ 501번째 거래부터 **"전체 손익"이 실제 전체가 아니게 되며, 화면에는 그 사실이 나타나지 않는다.** 부분익절이 활성화되면 거래 1건이 레코드 2~4건이 되므로 소진 속도가 2~4배가 된다.

### V-R12 ⚠️ 중 — `trading_stats`의 기간통계 6종이 데드코드이고, 같은 기능이 다른 규칙으로 재구현돼 있다

§1.10 참조. `get_overall_stats`/`get_weekly|monthly|yearly_stats`/`get_all_period_stats`/`print_overall_stats`/`print_all_stats`/`_get_period_stats` — 호출부 0건 (약 180줄).

살아있는 것은 `print_daily_summary`(stdout)뿐이고, 이것이 쓰는 승 정의는 `pnl >= 0`(L256)이라 **stdout의 승률과 텔레그램/대시보드의 승률이 또 다르다.**

→ 같은 저장소 안에 **"장부 기반 통계(죽음)"와 "히스토리 기반 통계(살아있음)"** 두 계통이 공존하며, 죽은 쪽이 살아있는 쪽과 다른 규칙을 가진 채 남아 있다. 되살리는 순간 세 번째 승률이 화면에 나타난다.

### V-R13 ⚠️ 중 — 무한 증가하는 로그 4종

| 파일 | 상한 |
|---|---|
| `logs/stdout_YYYYMMDD.log` (compose `tee`) | 없음, 일자별 파일 무한 생성 |
| `archive/logs/errors/YYYYMM/error_*.log` | 없음 |
| `archive/logs/live_monitor.log` | 없음 (append) |
| `archive/db/ai_shadow_log.jsonl` | 없음 (append) |

`TradingLogger` 3종만 30일 상한이 있다. NAS 디스크가 차면 **`atomic_write_json`이 실패**하고, `short_position_state._save_raw`는 직접 쓰기 fallback으로 넘어가며(PART4 §1.4 비대칭 표), `trading_stats._save_data`는 예외를 삼킨다(trading_stats.py:119). → 관측 부채가 기록 손실로 전이되는 경로.

### V-R14 ⚠️ 중 — 대시보드가 인증 없이 잔고·거래내역 전체를 노출한다

`uvicorn app:app --host 0.0.0.0 --port 8080` (dashboard/Dockerfile), `--network host`(DASHBOARD-V1-R01.md:79). 인증 미들웨어·토큰 검사 코드 0건.

노출 항목: 총자산·현금·보유 종목/수량/평단, 전체 거래내역, 가드레일 상태. `DASHBOARD-V1-R01.md:84`가 Tailscale 접속(`http://100.81.3.49:8080`)을 전제하나, **코드 차원의 접근 제어는 없다.**

### V-R15 ⚠️ 하 — 명령봇의 자원이 매매 프로세스와 섞여 있다

- `pyupbit.get_current_price`를 데몬 스레드에서 호출(L446, 포지션 수만큼 반복). 메인 루프도 같은 API를 쓴다(main.py:1152, 1170, 1265 등). **레이트리밋 예산을 나눠 쓰지만 봇 쪽엔 스로틀이 없다.**
- LIVE 모드에서 `pyupbit.Upbit(access_key, secret_key)`를 **새로 만들어** 잔고를 조회한다(L394) — `Trader`와 별개의 인증 클라이언트.
- matplotlib 렌더링(수 초)이 GIL을 잡는다. `/chart_daily`는 전체 히스토리를 순회한다(L793–801).
- `/dashboard`는 subprocess를 60초 타임아웃으로 띄운다(L510–514) — 별 프로세스라 CPU/메모리를 추가로 쓴다.

**매매를 깨뜨리지는 않지만, 사용자가 명령을 누르는 순간 매매 사이클의 API 예산과 CPU가 줄어든다.** PART1 O-R01의 "`--loop` 없이 뜨면 명령봇이 없다"와 결합하면, **명령봇 유무에 따라 매매 프로세스의 부하 특성이 달라진다.**

---

## 8. 전체 암묵적 가정 통합 목록 (V01–V43)

가장 넓게 공유되는 순.

| 가정 | 공유하는 모듈 | 이미 깨졌나 |
|---|---|---|
| **`position_history.json`이 관측의 단일 진실이다** (V01, V02, V11, V16, V17) | telegram bot, dashboard, generate_dashboard, live_monitor, analyze_entry_freshness | ⚠️ 해석 규약이 없어 **4벌로 갈라짐** (§4.1) — 실측 확인 |
| **레코드 1개 = 거래 1건** (V02, V03, V17) | 관측 4소비자 전부 | ✅ PART4 A37과 동일. 부분익절 활성 시 즉시 악화 |
| **모든 레코드는 코인(업비트)이다** (V01) | 소비자 4곳 중 3곳 | 잠복 (KIS 미병합) — `market` 필드는 이미 정의됨 |
| **`datetime.now()`가 KST다** (V04, V20, V30, V31, V39) | 기록 4모듈 + telegram bot + dashboard + logger | ⚠️ 근거 없음. `TZ` 설정 0건 |
| **포지션은 트랙당 1개, 단일 슬롯 파일이 진실** (V05) | telegram bot | PART4 A01/A31과 동일 |
| **포지션의 진실은 멀티 state 파일** (V15) | dashboard | ✅ **이미 깨져 있다** (파일 미존재) |
| **state 파일은 읽는 순간 일관되다** (V06, V21) | telegram bot, dashboard | 비원자적 쓰기 6종 존재 (PART4 R-12) |
| **파싱 실패 = 데이터 없음** (V06) | telegram bot (4곳 전부 `except: return None/[]`) | 대시보드는 반대로 error 표면화 — **두 철학 공존** |
| **`trading_stats.json`의 `ending_balance`가 현금이다** (V07, V18, V19) | telegram bot, main 데일리리포트 | ✅ dashboard가 명시적으로 폐기 (app.py:14) |
| **알림 실패는 무시해도 된다** (V36, V41) | 호출부 11곳 | 감지 수단 없음 |
| **관측 실패는 조용해도 된다** (V26, V29, V41) | index.html, alert_dedup | 대시보드 다운·명령봇 백오프 감시 0건 |
| **로그 파일에 있는 것이 분석 대상 전부다** (V33, V35) | logger 소비자 | ✅ 2026-07-17에 실증 (판단 근거 부재) |
| **`ARCHIVE_DIR`/`DATA_DIR`가 같은 곳을 가리킨다** (V22) | dashboard, generate_dashboard(하드코딩) | 두 규약이 서로를 모른다 |
| **500건이면 충분하다** (V11) | 관측 4소비자 전부 | PART4 A38 |
| **관측 코드는 매매를 건드리지 않는다** | 전부 | 예외 2건: `TradingLogger.__init__`(V34), `send_trade_alert` 포매팅 |

---

## 9. 검증

```
$ git rev-parse --short HEAD
b13ec93

$ git status --short
?? docs/audit/PART5-OBSERVABILITY.md        (이 문서)
?? scripts/backtest_long_robustness.py      (다른 에이전트 작업분)
?? scripts/backtest_trend_optimize.py       (다른 에이전트 작업분)
```

- 소스 코드 수정 **0건**. 이 감사가 만든 파일은 `docs/audit/PART5-OBSERVABILITY.md` 1개뿐이다.
- `scripts/` 디렉토리는 읽기만 했다 (`Read`·`grep`·`sed -n`).
- 모든 호출·참조는 `grep -rn --include="*.py"` 실측이며 라인 번호는 커밋 `b13ec93` 기준이다.
- §0·§4.1·§4.2의 승률/건수 수치는 로컬 `archive/db/position_history.json`(29건)에 각 소비자의 필터 코드를 그대로 적용해 계산한 실측값이다.
- 파일 존재 여부(`archive/state/`, `archive/logs/`, `logs/`)는 `ls -la` 실측이다.
- `market: "kis"` 기록자는 `git grep '"market"' kis/adapter-skeleton` → `main_kis.py:312` 1건으로 확인했다 (main 브랜치엔 없음).

---

## 10. 5파트 감사 종합 — 관측 파트의 위치

| 파트 | 성격 | 뿌리 |
|---|---|---|
| [1] 오케스트레이션 | 전역 결합 | 프로세스 수명을 전제한 전역 변수 + 런처 2종 |
| [2] 판단 | (미감사) | — |
| [3] 실행 | 상대적 건강 | 단일 관문·무상태 |
| [4] 기록 | **3회 재발** | 기록 책임이 4모듈에 분산 |
| **[5] 관측** | **읽기 규약 부재** | **[4]가 만든 스키마 없는 레코드를, 5개 프로세스가 각자 다른 규칙으로 해석** |

[4]는 "누가 쓰는가"가 분산된 문제였고, **[5]는 "무엇으로 읽는가"가 명문화되지 않은 문제다.** 두 문제는 같은 파일(`position_history.json`)에서 만난다 — 쓰는 쪽 4벌 × 읽는 쪽 4벌.

2026-07-12의 "승률 분모 불일치" 수정이 재발한 것도, 2026-07-17의 "판단 근거가 로그에 없음"이 미해소인 것도, 2026-08-17의 "`market` 필터 누락"이 미수정인 것도 **전부 이 뿌리 하나에서 나온 세 가지 증상이다.**

---

## 감독 검증 (2026-09-05, Fable 직접 실측)

| 위험 | 감사 지적 | 실측 | 판정 |
|---|---|---|---|
| **V-R01** 대시보드가 읽는 positions 파일 부재 | "`{long,short}_positions.json`이 존재하지 않음 → 포지션 항상 0, 현금 과대" | **파일 2개 모두 존재**(`archive/state/`), 내용은 `positions: []` (실제로 보유 0건이라 빈 것). 대시보드 표시(보유 0건)는 **정확** | ❌ **오탐** — 감사 시점에 파일 경로/존재 확인이 잘못됨. 단 "파일이 없어도 조용히 0으로 표시된다"는 **구조적 취약성 자체는 유효**(파일 유실 시 무증상 오표시) |
| V-R02 market 필터 부재 3곳 | KIS 병합 시 발현 | 미검증(잠복 위험, KIS 기록자는 별도 브랜치) | 유효 — R02 대상 |
| V-R03 청산완료·승 정의 4벌 | 로컬 29건에서 승률 100.0% vs 96.6% 갈림 | 미재현(로컬 표본 기준 보고) | 유효 — 계산식 분산은 코드로 확인됨 |

**교훈**: 감사 결과도 실측으로 교차검증해야 함. V-R01은 "파일이 없다"는 전제가 틀렸으나, 그 전제가 맞았다면 지적한 증상(무증상 오표시)은 그대로 발생하는 구조임 — 위험의 성격은 "현재 발생 중"이 아니라 "발생해도 모른다"로 재분류.
