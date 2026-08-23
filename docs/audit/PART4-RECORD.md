<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/audit/PART4-RECORD.md -->

# [4] 기록 파트 현황 감사

- **감사일**: 2026-08-23
- **대상 커밋**: `f12f812` (main, working tree clean)
- **성격**: 읽기 전용 현황 기록. 개선안·리팩토링 방안은 의도적으로 쓰지 않는다.
- **대상**: `src/state/*.py` (11개) + `src/trading_stats.py`
- **표기 규칙**: 사실은 파일:라인 근거와 함께 기술. 코드로 확인되지 않은 것은 `추정:` 접두사를 붙인다.
- **배경 문서**: `docs/work_order/CLEANUP-R02-BACKLOG.md` (3회 재발 이력, 시스템 5파트 구분)

---

## 0. 요약

| 항목 | 수치 |
|---|---|
| 암묵적 가정 (전체) | **41개** |
| 상태 파일 중복 소유(2개 이상 모듈이 쓰기) | **2건** (`position_history.json` 4모듈, `short_guardrail_state.json` 실질 2경로) |
| 상태 파일 중복 소유(쓰기 1 / 읽기 다수, 직접 파싱) | **5건** |
| 고아 상태 파일 (쓰는 코드 없음) | **2건** |
| 새로 발견한 위험 지점 | **12건** (배경 문서 미기재분) |
| 데드 코드 / 미사용 함수 | **3건** |

배경 문서의 "히스토리 기록 4개 모듈"은 재확인되었고, 그 외에 **가드레일 기록(하방방어)이 청산 경로에 얹혀 있다**는 두 번째 분산 축을 이번에 확인했다.

---

## 1. 그룹 A — 핵심 모듈

### 1.1 `src/state/long_position_state.py` (776줄)

#### 책임
- LONG 포지션 **단일 슬롯**의 파일 영속화. `archive/state/long_position_state.json` 하나에 dict 1개.
- 라이프사이클: `save_position()` → `set_closing()` → `close_position()` / `rollback_closing()` (L227–348)
- 부가 상태: 트레일링 고점(L380), DCA 트랜치(L414–512), 분할익절 tp_history(L519–565), TP3 트레일링(L588–614), max_profit(L617–638)
- **청산 시 히스토리 기록**을 겸한다 (L280–308) — 이것이 3회 재발의 뿌리 중 하나.
- Reconcile 판정 + 실행 (L680–776), 그리고 `trading_stats.restore_open_cost()` 호출로 **장부까지 건드린다** (L729).

#### 하지 않는 것
- 거래소 조회를 하지 않는다(잔고는 인자로 받는다).
- 부분 청산 시 히스토리를 남기지 않는다 — `record_partial_tp()` (L519)는 수량만 깎고 히스토리를 안 쓴다. 그 기록은 `order_executor.py:408–430`이 대신한다.
- 락(lock)을 걸지 않는다.
- `close_position()`에서 `trading_stats`를 건드리지 않는다 (reconcile 경로만 예외).

#### 경계 — 호출부 전수 (`grep -rn --include="*.py"`)
| 호출부 | 라인 | 호출 내용 |
|---|---|---|
| `main.py` | 78, 248, 251, 276, 281, 284, 413 | import / `is_closing` / `load` / `close_position` / `rollback_closing` ×2 / `load` (sync 체크) |
| `src/order_executor.py` | 219–229, 308–309, 398, 410, 447–451, 504–506, 544–546 | `save_position` / `rollback_closing` / `load_position` / `close_position` ×3 |
| `src/strategies/long_track.py` | 38, 776, 822, 828, 832, 943, 944, 952, 1114, 1116 | `load_position` / `get_tp_stage` / `update_highest_price` / `update_max_profit` / `set_tp3_trailing_armed` / `update_tp3_highest` |
| `src/cycle/long_cycle.py` | 23, 97, 107, 122, 131–149, 300, 313, 361, 471 | `load_position` / `reconcile_position` / `record_partial_tp` / `set_closing` / `record_dca_fill` / `init_dca_info` |
| `src/telegram_command_bot.py` | 86–87 | 모듈을 **거치지 않고** `long_position_state.json`을 직접 open |
| `src/strategies/multi_position_helper.py` | 330 | 파일 경로만 얻어 마이그레이션 |

호출하는 곳: `src.paths`(L25), `src.utils.state_utils`(L57, L79 — 지연 import), `src.state.position_history`(L305), `trading_stats`(L729, 인자로 주입).

#### 상태 소유권
- **쓰기**: `archive/state/long_position_state.json` — 이 모듈 단독. 단 쓰기 경로가 4가지로 갈라져 있음:
  1. `atomic_write_json` (L210, `save_position`)
  2. `_save_raw` → `atomic_write_json` (L72–88)
  3. **`json.dump` 직접 쓰기** (L119–120, 마이그레이션) — 비원자적
  4. **`json.dump` 직접 쓰기** (L770–771, reconcile FIXED) — 비원자적
- **읽기**: 이 모듈 + `telegram_command_bot.py:87` (직접 파싱, 스키마 마이그레이션 미적용)

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| A01 | **LONG 포지션은 전 시스템에 동시 1개**뿐이다 (파일에 dict 1개) | 2번째 심볼 진입 시 `save_position()`이 기존 포지션을 통째로 덮어씀 → 앞 포지션 추적 불능 |
| A02 | **청산 = 포지션 종료** — 히스토리 기록이 `close_position()`에만 있다 | (실증됨, 8/23) 부분청산 시 히스토리 누락. 현재는 `order_executor`가 우회 기록해 봉합 |
| A03 | `entry_price`는 "매입 평단"이며 DCA 시 갱신된다(L504) | `exit_decision.entry_price`(long_track L810 `effective_price`)와 `state["entry_price"]`가 어긋나면 pnl 이중 기준 |
| A04 | `quantity`는 항상 "현재 남은 수량" | `record_dca_fill`은 `dca.history` 합으로 재계산(L491) → **부분매도로 깎인 수량을 되살린다** (§5 R-01) |
| A05 | `close_position()`이 파일을 지우면 그 심볼 거래는 끝났다 | tp_history/dca 정보가 파일과 함께 사라짐 — 재구성 불가 |
| A06 | 단일 프로세스·단일 스레드만 이 파일을 쓴다 | read-modify-write(L238/L331/L428/L534 등 `load_position()` 후 `_save_raw()`)가 겹치면 마지막 쓰기가 이김. LONG엔 현재 워처 스레드 없음 |
| A07 | reconcile의 `recent_sell_price`가 실제 청산가다 | 0이면 `pnl=0` 히스토리가 남는다(L287의 `if exit_price>0` 가드) — 7/4 유령 레코드와 같은 형태 |
| A08 | `FEE_RATE` env 값이 실제 체결 수수료와 같다 (L285) | pnl이 체계적으로 치우침. KIS 쪽은 "체결 기반 fee" 원칙이라 두 계통이 서로 다른 방식 |
| A09 | `clear_position()`은 `close_position()`과 동의어다 (L363–377) | 이름만 보고 "히스토리 없이 지운다"고 생각하는 호출부가 생기면 의도치 않은 히스토리 |
| A10 | `LONG_SYMBOLS` env가 LONG/SHORT 소유권 경계다 (L737) | env가 바뀌면 기존 포지션이 ADOPTED 대상에서 빠지거나 SHORT 포지션을 LONG이 가로챔 |
| A11 | reconcile ADOPTED 시 `entry_time = now()` (L749) | 실제 진입시각 소실 → MaxHold·홀딩시간 통계가 리셋 |
| A12 | reconcile FIXED는 **수량만** 맞추면 된다 (L768) | 평단이 어긋난 채로 유지 → 이후 pnl 전부 오염. tp_history/dca도 손대지 않음 |
| A13 | `has_position()`은 `quantity > 0`으로 판정(L648) | 전량 부분매도(잔량 0)로 파일이 남으면 "포지션 없음"이 되지만 파일은 존재 → `load_position()`은 여전히 dict 반환 (판정 불일치) |

---

### 1.2 `src/trading_stats.py` (617줄)

#### 책임
- 일일 손실 한도 판정 `is_trading_allowed()` (L167)
- 가상/실현 잔고 장부: `record_buy()`가 차감, `record_trade()`가 복원 (L188–314)
- 미청산 매수 원금 추적 `open_buy_costs` (L307–312)
- reconcile 전용 복원 `restore_open_cost()` (L266)
- SHORT 운영 지표 (L319–382)
- 기간별 통계 집계 (L488–562)

#### 하지 않는 것
- 히스토리(`position_history.json`)를 쓰지 않는다 — 완전히 별개 파일.
- 포지션 상태를 모른다. 심볼 문자열만 안다.
- 락을 걸지 않는다. `_save_data()`(L110)는 원자적 쓰기도 아니다(`open()` + `json.dump`) — state 모듈들이 쓰는 `atomic_write_json`과 **일관되지 않음**.

#### 경계 — 호출부 전수
| 호출부 | 라인 | 호출 |
|---|---|---|
| `src/order_executor.py` | 144, 185, 342, 481 | `record_buy` / `record_short_entry` / `record_trade` / `record_short_exit` |
| `main.py` | 227, 267 | `record_trade` (CLOSING 복구) |
| `main.py` | 565, 1020 | `TradingStats()` **인스턴스 2곳 생성** |
| `main.py` | 631, 703, 1146 | `_get_today_stats()` — 내부(`_`) 메서드 외부 호출 |
| `main.py` | 1185 | `daily_stats` dict 직접 접근 |
| `src/state/long_position_state.py` | 729 | `restore_open_cost` |
| `src/state/multi_positions.py` | 443 | `restore_open_cost` |
| `src/strategies/short_track.py` | 263 | `restore_open_cost` |
| `src/cycle/short_cycle.py` | 154, 168, 264 | `record_short_reconcile_clear` / `record_short_sell_retry` |
| `src/cycle/general_cycle.py` | 40 | `print_daily_summary` |
| `src/telegram_command_bot.py` | 373 | `trading_stats.json` **직접 파싱** |
| `dashboard/app.py` | 50, 331 | 직접 파싱 (읽기 전용, 별도 프로세스) |

#### 상태 소유권
- **쓰기**: `archive/db/trading_stats.json` — 이 클래스 단독. 단 **인스턴스가 2개 생길 수 있다**:
  - `main.py:1020` (루프 초기화, 이후 `run_trading_cycle(trading_stats=...)`로 전달 — L1281, L1343 확인)
  - `main.py:565` `if trading_stats is None: trading_stats = TradingStats()` — 인자 없이 `run_trading_cycle()`을 직접 부르는 경로가 생기면 **두 번째 인스턴스가 같은 파일을 last-write-wins로 덮어씀**
- **읽기**: 이 클래스 + `telegram_command_bot.py:373` + `dashboard/app.py` (다른 프로세스)

#### 확인된 사실 (버그성)
- **`short_daily_stats`는 저장도 로드도 되지 않는다.** `_save_data()`(L114–117)의 dict에 `short_daily_stats` 키가 없고, `_load_data()`(L96–104)도 읽지 않는다. `_get_short_today_stats()`(L319)는 매 프로세스 시작마다 0에서 시작한다. → `record_short_entry/exit/reconcile_clear/sell_retry`(L336–364)의 결과는 **프로세스 재시작 시 전량 소실**. `print_daily_summary()`의 `[SHORT 엔진]` 섹션(L457)은 "마지막 재시작 이후" 값이다.
- `record_trade()`는 `partial=False`일 때 `open_costs.pop(symbol, restore)`(L251)로 **전액 복원**한다. `partial=True`일 때만 비례 복원(L240–249). 이 분기가 8/23 수정분.
- `record_buy()`는 수수료 **미포함** `result.amount`를 넣고(order_executor L144, trader L552 `actual_amount = avg_price * filled_qty`), `record_trade(partial=True)`는 수수료 **포함** `restore = entry*qty*(1+fee_rate)`(L238)로 깎는다. 척도가 다르다. 전량 청산까지 가면 총액은 상쇄되지만, 부분청산과 전량청산 사이 구간의 `ending_balance`는 `entry*qty*fee_rate`만큼 과대다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| A14 | **`open_buy_costs`는 "오늘" 안에서만 유효하다** — `_get_today_stats()` 안에 들어있다(L307) | 자정을 넘긴 포지션은 다음 날 dict에 원금 기록이 없다 → `pop(symbol, restore)`의 **계산된 fallback**으로 복원됨. DCA/부분매도로 평단·수량이 바뀐 뒤라면 fallback과 실제 지출액이 어긋남 |
| A15 | 심볼당 미청산 원금은 하나로 합산해도 된다 (L312) | LONG/SHORT가 같은 심볼을 잡거나 DCA가 겹치면 어느 몫인지 구분 불가. 코드도 WARN만 찍는다(L311) |
| A16 | `record_trade()`는 항상 "매도"다 — `action="SELL"` 하드코딩(L219) | 매수는 `all_trades`에 안 남는다. 승률·PF는 매도 기준으로만 계산됨 |
| A17 | `pnl >= 0`이면 승리(L256) | pnl=0 유령 레코드가 승수를 부풀린다 (7/4 이력과 동종) |
| A18 | `starting_balance`는 하루 중 변하지 않는다 (L234의 분모) | 입출금이 있으면 `total_pnl_pct`가 왜곡되고 그 값으로 **거래 중단(L181)**이 결정됨 |
| A19 | 전일 `ending_balance`가 오늘 시작 자산이다 (L127–143) | 보유 포지션 평가액은 포함되지 않는다. 포지션 보유 중 자정을 넘으면 장부상 자산이 매입원가만큼 함몰 → `total_pnl_pct` 계산의 분모가 작아져 손실 한도가 **더 빨리** 걸린다 |
| A20 | 단일 프로세스·단일 스레드만 이 파일을 쓴다 | **PriceWatcher 데몬 스레드**(`price_watcher.py:39`)가 같은 `trading_stats` 인스턴스로 `record_trade()`를 부른다(order_executor L342). 메인 사이클과 동시 진입 시 `_save_data()`가 서로 덮어씀. 락 없음 |
| A21 | `_get_today_stats()`/`daily_stats`는 외부에서 읽어도 되는 내부 상태다 | `main.py:631,703,1146,1185`가 의존 — 구조 변경 시 조용히 깨짐 |
| A22 | `trading_stats.json`은 항상 신뢰 가능하다 | `dashboard/app.py:14–18`가 이미 **"드리프트가 누적되어 신뢰할 수 없음"**이라 명시하고 자체 계산으로 대체 중 |

---

### 1.3 `src/state/multi_positions.py` (520줄)

#### 책임
- 트랙별 N개 포지션 리스트를 `archive/state/{long|short}_positions.json`에 보관.
- `Position` dataclass (id=uuid8, L31–81), CRUD (L170–379), reconcile (L385–449), 단일→멀티 마이그레이션 (L455–496).
- `close_position()`에 **히스토리 기록**(L335–356)과 **장부 복원 호출**(L441–445)이 함께 들어있다.

#### 하지 않는 것
- 부분 청산 개념이 없다. `close_position()`은 `exit_quantity`를 받아도 **항상 포지션을 리스트에서 제거**한다(L359) — 수량을 깎는 경로가 없다.
- 수량/평단 갱신 API가 없다. `update_position()`(L366)은 `if key in p`로 기존 키만 덮어쓴다.
- 락을 걸지 않는다.

#### 경계 — 호출부 전수
| 호출부 | 라인 | 용도 |
|---|---|---|
| `src/strategies/multi_position_helper.py` | 29–31, 63–332 | 유일한 정식 래퍼. 12개 함수가 매니저를 감싼다 |
| `src/portfolio/multi_allocator.py` | 33–36, 76, 81 | 예산 배분 |
| `src/cycle/long_cycle.py` | 24, 161–170 | `reconcile_all` |
| `src/cycle/short_cycle.py` | 22, 159 | `reconcile_all` |
| `src/order_executor.py` | 494, 509–512, 524–527 | **래퍼를 우회**하고 매니저를 직접 사용 |
| `dashboard/app.py` | 55–56 | `{long,short}_positions.json` 직접 파싱 (다른 프로세스) |

#### 상태 소유권
- **쓰기**: `archive/state/long_positions.json`, `archive/state/short_positions.json` — 이 클래스 단독.
- **읽기**: 이 클래스 + `dashboard/app.py`.
- 참고: 두 파일 모두 현재 `archive/state/`에 **존재하지 않는다** (실측). 즉 이 계통은 지금 로컬에서 한 번도 기록된 적 없다. 그런데 dashboard의 `computed_cash`(app.py:331–336)는 이 파일들의 "보유 포지션 매입원가"에 의존한다.

#### 확인된 사실 (버그성)
- `order_executor.py:512` / `:527`:
  ```python
  long_mgr.close_position(long_pos_data.get("id"), "ai_sell", result.price, record_history=False)
  ```
  두 가지 문제가 겹쳐 있다.
  1. `get_position_by_symbol()`은 **`Position` dataclass를 반환**한다 (`multi_positions.py:190–195`). dataclass에는 `.get()`이 없다 → `AttributeError`. 이 호출은 `_cleanup_general_sell()` 안에 있고 `execute_sell()`(L357–358)에서 try로 감싸지 않으므로 **매도 체결 후 예외가 위로 전파된다.**
  2. 예외가 없다 해도 위치 인자가 어긋난다. 시그니처는 `(position_id, exit_price, exit_quantity, reason, record_history)`(L300–307)이므로 `exit_price="ai_sell"`, `exit_quantity=result.price`가 된다. → 배경 문서의 "order_executor.py:483,498 위치 인자 오매핑"이 현재 **512/527로 이동**해 있으며, dataclass/dict 혼동이 추가돼 있다.
  - 동일 패턴의 정상 경로는 `_close_multi_position()`(L557–577)이며 여기는 키워드 인자 + `multi_pos.id` 속성 접근으로 올바르다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| A23 | **트랙+심볼당 포지션 1개** — `add_position()`이 `has_position(symbol)`로 중복 거부(L231) | DCA 추가매수 시 `record_position_opened()`(order_executor L170)가 조용히 실패하고 **1차 트랜치 수량/평단이 그대로 굳는다**. 로그는 `add_position failed reason=duplicate` 한 줄뿐 |
| A24 | **청산 = 리스트에서 제거** (L359) | 부분 청산을 표현할 수 없다. LONG 부분익절 시 이 파일은 원래 수량을 계속 들고 있다 |
| A25 | `record_history=False`면 이 모듈은 기록자가 아니다 | 호출부가 기본값(`True`, L306)으로 부르는 순간 이중기록 부활. 현재 정식 호출부 3곳은 모두 `False`지만 `reconcile_all()` 내부 호출(L435–439)은 **`record_history` 인자를 안 넘겨 기본 True** → reconcile 경로만 히스토리를 남긴다 (의도된 것인지 코드상 불분명) |
| A26 | `id`는 uuid4 앞 8자로 충분히 유일하다 (L63) | 충돌 시 `get_position_by_id`가 잘못된 포지션 반환 |
| A27 | 싱글톤 매니저는 상태를 캐싱하지 않는다 (L503–520) | 실제로 매 호출마다 파일을 다시 읽으므로 안전. 단 **호출 1회당 파일 I/O 1회** — `get_position_by_symbol` 한 번에 전체 로드 |
| A28 | `reconcile_all`의 `tolerance_abs = state_qty * tolerance_pct`(L418) | `state_qty=0`이면 tolerance=0 → `actual_qty > 0` 조건이 항상 참 → KEEP. 잔량 0 포지션이 영구히 남음 |
| A29 | reconcile CLEARED의 `fallback_amount = entry_price * quantity`(L443) | 수수료 미포함. `record_buy`가 넣은 값과 미세하게 다름 |
| A30 | `migrate_from_single()`은 1회성이다 (L455) | 호출부가 없다 — **현재 데드 코드** (grep 결과 `multi_position_helper.py:329–333`이 파일 경로만 참조) |

---

### 1.4 `src/state/short_position_state.py` (428줄)

#### 책임
- LONG 쪽과 거의 대칭. `archive/state/short_position_state.json` 단일 슬롯.
- 추가로 `meta`에 진입 근거(rsi, rsi_slope, expected_gain_pct)를 담고 청산 시 히스토리에 MFE와 함께 옮긴다 (L282–307).
- **가드레일 기록을 겸한다** (L315–323).

#### 하지 않는 것
- DCA/부분익절 개념이 없다. `record_partial_tp` 대응물이 없다.
- reconcile을 하지 않는다 — SHORT reconcile은 `short_track.py:283–400`의 `ShortEngine.reconcile_position()`이 담당하고, 이 모듈은 `clear_position()`으로 호출당한다.

#### 경계 — 호출부 전수
| 호출부 | 라인 | 호출 |
|---|---|---|
| `main.py` | 79, 205, 208, 236, 242, 245, 425 | `is_closing` / `load` / `close_position` / `rollback_closing` ×2 |
| `src/price_watcher.py` | 17, 70, 101 | `is_closing` / `set_closing` — **별도 데몬 스레드** |
| `src/order_executor.py` | 311–312, 515–521, 549–551 | `rollback_closing` / `load` / `close_position` ×2 |
| `src/strategies/short_track.py` | 26, 207, 241, 308, 327, 362, 395, 977, 983, 1050, 1086 | `load` / `save` ×4 / `clear_position` ×3 |
| `src/cycle/short_cycle.py` | 21, 143, 238 | `load` / `set_closing` |
| `src/telegram_command_bot.py` | 75–76 | 파일 **직접 파싱** |

#### 상태 소유권
- **쓰기**: `archive/state/short_position_state.json` — 이 모듈 단독이나 **호출 주체는 2개 스레드**(메인 사이클, PriceWatcher).
- **간접 쓰기**: `close_position()`(L317–321)이 `archive/state/short_guardrail_state.json`에 쓴다.
- **읽기**: 이 모듈 + `telegram_command_bot.py:76`.

#### LONG과의 비대칭 (사실)
| 항목 | LONG | SHORT |
|---|---|---|
| `set_closing` 중복 거부 | 없음 (L243 무조건 덮어씀) | **있음** (L227–229 `already_closing` 거부) |
| 손상파일 백업 | 월별 백업 폴더 사용 (L54–69) | 같은 디렉토리에 `.corrupt.타임스탬프` (L52–57) |
| `_save_raw` 실패 시 | 실패 반환 (L86–88) | **직접 쓰기 fallback** (L71–79) |
| `update_highest_price` | `new_high > old_high`일 때만 (L386) | **무조건 덮어씀** (L405) |
| 가드레일 기록 | 없음 (in-memory, §2.4) | `close_position()`에 포함 (L315) |
| 청산 히스토리 필드 | 10개 | 14개 (mfe_pct, highest_price, entry_rsi, entry_rsi_slope, target_tp_pct 추가) |

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| A31 | SHORT 포지션은 동시 1개 | `ShortEngine._position`(in-memory)과 파일이 1:1 대응한다는 전제 위에 전체 SHORT가 서 있다 |
| A32 | **`set_closing()` 성공 = 매도 권한 선점** (`price_watcher.py:101`) | 파일 기반 CAS이며 락이 아니다. `load_position()`(L221) → `_save_raw()`(L233) 사이에 메인 사이클이 끼어들면 양쪽 다 성공할 수 있다 |
| A33 | `close_position()` 호출은 곧 "거래 1건 종료"다 | reconcile clear(`short_track.py:308,327`)와 복구(`main.py:236`)도 이 함수를 탄다 → **가드레일 카운터가 거래 아닌 이벤트로 증가/리셋된다** (§5 R-02) |
| A34 | 히스토리 `entry_time`은 컨테이너 시스템 시각이다 | `scripts/analyze_entry_freshness.py:34`가 이미 이 전제를 명시하고 보정 중 |
| A35 | `meta`는 진입 시 한 번 쓰고 안 바뀐다 | `short_track.py:977–983`의 `_save_position_state()`가 매번 기존 meta를 다시 읽어 보존한다 — 보존 로직이 없으면 트레일링 갱신 한 번에 진입 근거가 날아감 (P1-623 이력) |
| A36 | `is_closing()`이 False면 아무도 매도 중이 아니다 (L366) | 파일이 없거나 파싱 실패해도 False를 반환(L370, L375) → **fail-open** |

---

### 1.5 `src/state/position_history.py` (123줄)

#### 책임
- `archive/db/position_history.json`에 청산 레코드를 append. 최근 **500건 롤링**(L23, L92–93).
- 스키마 검증을 하지 않는다. `append_history(record: dict)`는 어떤 dict든 그대로 받는다.

#### 하지 않는 것
- 중복 검사 없음. 같은 거래를 두 번 넣어도 그대로 두 줄이 된다 (7/4 이중기록이 그대로 통과한 이유).
- pnl 계산 없음 — 계산은 4개 호출부가 각자 한다.
- 조회 필터 없음 (track/symbol/기간 필터는 소비자가 직접).

#### 경계 — `append_history()` 호출부 전수 (**4곳**)
| 호출부 | 라인 | 케이스 |
|---|---|---|
| `src/state/long_position_state.py` | 305–306 | LONG 전량 청산 + LONG reconcile CLEARED |
| `src/state/short_position_state.py` | 310–311 | SHORT 전량 청산 + SHORT reconcile + CLOSING 복구 |
| `src/state/multi_positions.py` | 353–354 | 멀티 포지션 청산 (정식 경로는 `record_history=False`, reconcile 경로만 True) |
| `src/order_executor.py` | 409, 430 | **LONG 부분 익절** (8/23 추가) |

읽는 곳: `telegram_command_bot.py:63`(직접 파싱), `dashboard/app.py:49`, `scripts/` 4개 (`analyze_entry_freshness`, `phase4_readiness`, `ops/live_monitor`, `report/generate_dashboard`).

#### 레코드 스키마 불일치 (사실)
4개 기록자가 만드는 dict의 키가 다르다.

| 키 | long_position_state | short_position_state | multi_positions | order_executor(partial) |
|---|---|---|---|---|
| track/symbol/entry_price/exit_price/quantity/entry_time/exit_time/exit_reason/pnl/pnl_pct/entry_reason | ✅ | ✅ | ✅ | ✅ |
| `mfe_pct`, `highest_price`, `entry_rsi`, `entry_rsi_slope`, `target_tp_pct` | ❌ | ✅ | ❌ | ❌ |
| `allocation_pct`, `used_reserve` | ❌ | ❌ | ✅ | ❌ |
| `partial` | ❌ | ❌ | ❌ | ✅ (항상 True) |

→ 소비자는 `.get()` 기본값에 의존해야 한다. `partial` 키의 **부재**가 "전량 청산"을 의미한다는 것은 어디에도 명시돼 있지 않다.

#### 암묵적 가정
| # | 가정 | 깨지면 |
|---|---|---|
| A37 | **레코드 1개 = 거래 1건** | 부분익절 레코드가 섞이면서 이미 깨졌다. `dashboard/app.py:8–11`은 `exit_reason.startswith("closed_")`로 7/4 유령 레코드를 걸러내는 하드코딩된 예외를 이미 갖고 있다 |
| A38 | 500건이면 충분하다 (L23) | 부분익절이 건수를 늘린다(TP1/TP2/TP3 = 3건). 초과분은 **조용히 소실**되며 경고가 없다. 장기 통계(`get_overall_stats`는 `trading_stats.json` 기반이라 무관하나, `telegram_command_bot`/dashboard 집계는 이 파일 기반) |
| A39 | append는 원자적이다 | `load_history(limit=0)` → append → 전체 재작성(L86–110). **read-modify-write 전체 파일**이므로 두 스레드가 겹치면 한쪽 레코드가 통째로 사라진다. PriceWatcher 경로가 여기 닿는다 (`short_position_state.close_position` 경유) |
| A40 | `exit_reason` 문자열이 분석 기준이다 | 값의 출처가 4계통(LongExitReason enum value / ShortExitReason enum value / 자유 문자열 `"reconcile_cleared"`,`"ai_sell"`,`"recovered_closing_*"`,`"watcher_*"`)이라 사전이 없다 |
| A41 | 파일이 없으면 히스토리가 없는 것이다 (L42–43) | 손상 시 `[]`를 반환하고 **백업하지 않는다** (L53–58). state 모듈들과 달리 `_backup_corrupt_file` 대응물이 없다 |

---

## 2. 그룹 B — 책임·소유권·가정 요약

### 2.1 `src/state/long_state.py` (249줄) vs `long_position_state.py` — 중복 여부

**결론: 중복이 아니다. 책임이 다르다.** 다만 이름과 로그 접두사가 겹쳐 혼동을 부른다.

| | `long_state.py` (`LongStateManager`) | `long_position_state.py` |
|---|---|---|
| 파일 | `archive/state/long_state.json` | `archive/state/long_position_state.json` |
| 저장 단위 | **심볼별 dict** (`{"symbols": {sym: {...}}}`) | **단일 포지션 dict** |
| 목적 | 쿨다운(마지막 매수 시각), 누적 매수 횟수, 마지막 청산 요약 | 현재 보유 포지션의 실물 상태 |
| 생명주기 | 청산 후에도 남는다 (`record_sell`이 `last_sell_*`를 채움, L178–190) | 청산 시 **파일 삭제** |
| 호출부 | `long_track.py:743` (`record_buy`), `order_executor.py:436,463` (`record_sell` via `long_strategy.state_manager`), `main.py:663` (`has_position`) | §1.1 표 |
| **로그 접두사** | `[LONG_STATE]` (L47, 64, 146, 193, 217) | `[LONG_STATE]` (전체) |

- **가정 B01**: `has_position()`은 `last_buy_ts is not None`으로 판정(L237). 즉 "쿨다운 기록이 있으면 포지션 보유"로 간주한다. `check_position_sync`의 fallback(`main.py:663–666`)이 이걸 쓴다 → 매도 후 `record_sell()`이 호출되지 않으면(예: HALT/GENERAL 경로는 `long_strategy`를 안 넘긴다, `order_executor.py:462`) `last_buy_ts`가 남아 **SYNC ERROR가 영구 억제**된다.
- **가정 B02**: `record_sell()`은 상태를 통째로 교체(L178)한다 → `buy_count` 리셋. 부분익절 시 `_cleanup_long_sell` partial 경로(L436)도 `record_sell()`을 호출하므로 **부분익절 한 번에 쿨다운·매수횟수가 리셋**된다.
- **가정 B03**: 인스턴스 생성 시 1회 로드 후 in-memory 유지(L35). 다른 프로세스가 파일을 바꿔도 모른다.
- 원자적 쓰기 미사용 (L61–62).

### 2.2 `src/state/ai_throttle_state.py` (480줄)
- **책임**: AI 호출 스로틀·배치 슬롯·판단 캐시. `archive/state/ai_throttle_state.json`. 키 = `{track}_{symbol}`, 배치 키 = `_BATCH_SCHEDULED`(L56).
- **소유권**: 단독 쓰기/읽기. 다른 모듈이 직접 파싱하지 않음.
- **호출부**: `main.py`(배치 섹션), `src/cycle/long_cycle.py:23,190,217,234`, `src/cycle/short_cycle.py:21`.
- **가정 B04**: 3일 지난 키는 버려도 된다 (`_cleanup_old_keys`, L90–114) → 장기 캐시 참조 불가.
- **가정 B05**: 캐시된 판단은 다음 스케줄까지 유효하다 → 시장이 급변해도 패닉 조건(가격 3%·RSI)에 안 걸리면 낡은 판단으로 진입/청산.
- **가정 B06**: 단일 프로세스. 배치 슬롯이 파일 기반이라 두 프로세스가 뜨면 배치가 2회 실행된다.
- **[4] 파트 성격 아님**: 거래 기록이 아니라 호출 제어 상태. 장부/히스토리와 무관.

### 2.3 `src/state/short_scan_state.py` (338줄)
- **책임**: SHORT 심볼 stickiness(선택 심볼 + 선택시각 + 저품질 카운트). `archive/state/short_scan_state.json`.
- **소유권**: 단독. `src/cycle/short_cycle.py:21`, 스캐너 계열이 사용.
- **가정 B07**: 선택 심볼은 항상 1개(`selected` 단일 필드, L39).
- **가정 B08**: 버전 불일치 = 상태 없음 (L63–65) → 스키마 올리면 stickiness가 조용히 초기화.
- **가정 B09**: `low_quality_count`는 같은 심볼이 유지될 때만 이어진다 (L159–163).
- 원자적 쓰기 미사용 (L105–106).

### 2.4 `src/state/short_guardrail_state.py` (244줄) — **하방방어 축**
- **책임**: SHORT 진입 차단(일/주 손실 한도, 연속 SL 쿨다운, 일일 거래 수). `archive/state/short_guardrail_state.json`.
- **쓰기 진입점은 단 하나**: `record_trade_result()` (L152) — 호출부는 `short_position_state.py:318` **한 곳뿐**. 즉 가드레일 갱신이 **"SHORT state 파일 삭제"라는 사건에 얹혀 있다**.
- **읽기**: `short_track.py:651` (`check_guardrails`), `dashboard/app.py:53`, `scripts/util/reset_guardrail_for_live.py`, `scripts/ops/live_monitor.py`.
- `check_guardrails(capital=...)`는 `short_track.py:651`에서 `INITIAL_BALANCE` env를 넘긴다. 실제 자산이 아니라 초기값 고정.
- 실패 시 **fail-closed**로 처리됨 (`short_track.py:656–659`) — 배경 문서의 "가드레일 fail-open" 항목은 이미 해소돼 있다.
- 원자적 쓰기 미사용 (L83–84).
- **가정 B10**: `record_trade_result()` 1회 = 거래 1회. → reconcile clear·CLOSING 복구·GENERAL/HALT 청산이 전부 카운트된다 (§5 R-02).
- **가정 B11**: `exit_reason != "stop_loss"` = 손절 아님 → **`consecutive_sl = 0`, `sl_cooldown_until = None`으로 리셋**(L196–199). `"reconcile_cleared"`, `"recovered_closing_*"`, `"ai_sell"`, `"watcher_*"` 전부 여기 해당.
- **가정 B12**: 일일 거래 수를 **청산 시점**에 센다(L182 주석이 명시). 자정을 넘겨 보유하면 진입일이 아닌 청산일에 카운트.
- **가정 B13**: 주 키가 `%Y-W%W`(L43) — 연말/연초 경계에서 주 구분이 어긋날 수 있다.

**LONG 가드레일은 파일이 없다.** `long_track.py:193–195`의 `self._guardrail_date / _guardrail_daily_loss / _guardrail_consecutive_sl`은 **in-memory 전용**이며 어떤 상태 파일에도 저장되지 않는다 (grep 확인: `long_track.py` 안에서만 등장). → 재시작 시 LONG 일일 손실 한도와 연속 SL 카운터가 0으로 리셋된다.

### 2.5 `src/state/entry_state_manager.py` (251줄)
- **책임**: 4시간봉당 심볼 재진입 1회 제한. `archive/state/entry_state.json`.
- **소유권**: 단독. `PositionManager`를 인자로 받아 결합돼 있다(L16, L188).
- **가정 B14**: `position_manager.has_position()`이 포지션 유무의 진실이다 — 하지만 SHORT는 `SHORT_ENGINE_ENABLED=true`일 때 PositionManager에서 빠진다(`position_manager.py:15–17`). LONG state/멀티 state도 보지 않는다.
- **가정 B15**: 로컬 시스템 시각이 KST 4시간봉 경계와 맞는다 (L39, 주석은 "KST 기준"이나 코드는 `datetime.now()` naive).
- **가정 B16**: 진입 실패 시 기록하지 않는다(L229–232) → 재시도 무제한.
- 원자적 쓰기 미사용 (L157–158).

### 2.6 `src/state/long_rsi_state.py` (232줄)
- **책임**: LONG RSI ARMED 2단계 트리거. `archive/state/long_rsi_armed.json`. 심볼별 dict.
- **소유권**: 단독.
- **가정 B17**: ARMED 상태는 진입 후 별도로 `clear_armed()`를 불러야 사라진다 (L183 주석이 명시) → 호출을 빠뜨리면 TTL(24h)까지 재진입이 계속 허용된다.
- **가정 B18**: `check_armed()`가 **조회 중에 상태를 변경**한다 (L161 TTL 만료 clear, L171 momentum_lost clear). 순수 조회 함수처럼 보이지만 부작용이 있다.
- 원자적 쓰기 미사용 (L59–60).

### 2.7 `src/state/kis_long_state.py`
- **main 브랜치에 없다.** `git ls-tree -r --name-only kis/adapter-skeleton`으로 `src/state/kis_long_state.py`, `src/strategies/kis_long_track.py`, `tests/adapters/test_kis_long_track.py`의 존재만 확인. 이번 감사 범위 밖.

---

## 3. 상태 파일 소유권 매트릭스

`archive/state/` = 상태, `archive/db/` = 장부·히스토리. **볼드**는 [4] 기록 파트 소속.

| 파일 | 쓰는 모듈 | 읽는 모듈 | 비고 |
|---|---|---|---|
| **`db/position_history.json`** | **`state/long_position_state.py:306`**, **`state/short_position_state.py:311`**, **`state/multi_positions.py:354`**, **`order_executor.py:430`** | `state/position_history.py`, `telegram_command_bot.py:63`(직접), `dashboard/app.py:49`(직접, 별 프로세스), `scripts/` 4개 | **쓰기 4모듈 — 유일한 다중 소유** |
| **`db/trading_stats.json`** | **`trading_stats.py:118`** (인스턴스 2개 생성 가능: `main.py:565`, `main.py:1020`) | 같은 클래스, `telegram_command_bot.py:373`(직접), `dashboard/app.py:50`(직접) | 클래스는 1개지만 **스레드 2개**(메인 + PriceWatcher)가 쓴다 |
| **`state/long_position_state.json`** | **`state/long_position_state.py`** (원자적 2경로 + 비원자적 2경로: L119, L770) | 같은 모듈, `telegram_command_bot.py:87`(직접), `multi_position_helper.py:330`(경로만) | |
| **`state/short_position_state.json`** | **`state/short_position_state.py`** — 호출 주체 2스레드 | 같은 모듈, `telegram_command_bot.py:76`(직접), `multi_position_helper.py:333`(경로만) | `price_watcher.py`가 별도 스레드에서 `set_closing()` |
| **`state/long_positions.json`** | **`state/multi_positions.py`** | 같은 모듈, `dashboard/app.py:56`(직접) | **파일 미존재** (실측) — dashboard `computed_cash`가 의존 |
| **`state/short_positions.json`** | **`state/multi_positions.py`** | 같은 모듈, `dashboard/app.py:55`(직접) | 상동 |
| `state/short_guardrail_state.json` | `state/short_guardrail_state.py:83` (**진입점은 `short_position_state.close_position()` 단 하나**) | 같은 모듈, `short_track.py:651`, `dashboard/app.py:53`, `scripts/util/reset_guardrail_for_live.py`(삭제도 함), `scripts/ops/live_monitor.py` | 비원자적 쓰기 |
| `state/positions.json` | `position_manager.py:93` | 같은 모듈, `order_executor.py`, `risk_manager.py`, `entry_state_manager.py`, `multi_allocator.py`, `cycle/*` | SHORT는 `SHORT_ENGINE_ENABLED=true`일 때 제외 |
| `state/long_state.json` | `state/long_state.py:61` | 같은 모듈 (`long_track.py`, `order_executor.py`, `main.py` 경유) | 비원자적. 로그 접두사가 `long_position_state`와 동일 |
| `state/ai_throttle_state.json` | `state/ai_throttle_state.py` | 같은 모듈 | |
| `state/short_scan_state.json` | `state/short_scan_state.py:105` | 같은 모듈 | 비원자적 |
| `state/long_rsi_armed.json` | `state/long_rsi_state.py:59` | 같은 모듈 | 비원자적. **파일 미존재** |
| `state/entry_state.json` | `state/entry_state_manager.py:157` | 같은 모듈 | 비원자적. **파일 미존재** |
| `state/alert_dedup_state.json` | `utils/alert_dedup.py:55` | 같은 모듈 | [5] 관측 |
| `state/daily_report_state.json` | `main.py:1118` | `main.py` | [1] 오케스트레이션 |
| `state/trend_filter_long_daily.json`<br>`state/trend_filter_short_1h.json` | `filters/trend_filter.py:98` (`Path("archive/state")` **하드코딩**, `get_state_path` 미사용) | 같은 모듈 | [2] 판단. `ARCHIVE_DIR` env를 무시한다 |
| `state/market_regime_state.json` | **없음** | **없음** | **고아** — repo 전체 grep에서 참조 0건 |
| `state/volatility_regime.json` | **없음** | **없음** | **고아** — 상동 |
| `state/kis_token.json` | KIS 어댑터 (main엔 미확인) | | |
| `db/coinet.db` | `database.py:24` | 같은 모듈 | |

**정리 — 같은 파일을 2개 이상 모듈이 쓰는 경우:**
1. `db/position_history.json` — **4개 모듈이 직접 쓴다.** (배경 문서 기재분, 재확인)
2. `state/short_guardrail_state.json` — 쓰기 함수는 1개지만 그 함수를 부르는 사건이 **정상 청산 / reconcile clear / CLOSING 복구 / GENERAL 청산 / HALT 청산** 5종이라 실질적으로 다중 소유. (**신규**)
3. `db/trading_stats.json` — 클래스는 1개지만 **메인 사이클 스레드 + PriceWatcher 데몬 스레드**가 락 없이 동시에 쓴다. (**신규**)
4. `state/short_position_state.json` — 모듈은 1개, **쓰기 스레드 2개**. (기존 인지, PriceWatcher 설계상 의도됨)
5. `state/long_position_state.json`, `short_position_state.json`, `trading_stats.json`, `position_history.json`, `{long,short}_positions.json` — **`telegram_command_bot.py`와 `dashboard/app.py`가 모듈을 우회해 직접 파싱**한다. 스키마 변경 시 조용히 깨지는 지점.

---

## 4. 중복 · 누락

### 4.1 같은 일을 여러 곳이 한다
| 일 | 하는 곳 |
|---|---|
| pnl 계산 (매수+매도 수수료 차감) | `long_position_state.py:285–288`, `short_position_state.py:277–280`, `multi_positions.py:330–333`, `order_executor.py:325–328` — **동일 수식 4벌 복붙** |
| 히스토리 레코드 조립 | 위 4곳 (§1.5 스키마 표) |
| reconcile 판정 | `long_position_state.reconcile_position()`(L680), `multi_positions.reconcile_all()`(L385), `short_track.ShortEngine.reconcile_position()`(L283) — **3벌, 로직 상이** |
| 매수원금 복원 | `trading_stats.record_trade()`(L240–252) + `restore_open_cost()`(L266) — 호출부 3곳(`long_position_state:729`, `multi_positions:443`, `short_track:263`)이 각자 fallback 금액을 계산 |
| 포지션 유무 판정 | `long_position_state.has_position()`(qty>0), `long_state.has_position()`(last_buy_ts), `position_manager.has_position()`, `multi_positions.has_position()`, `ShortEngine.has_position()`(in-memory) — **5벌, 기준 전부 다름** |
| CLOSING 복구 | `main.py:194–284` (LONG/SHORT 각각) — 모듈 안이 아니라 오케스트레이션에 있다 |
| 상태 파일 직접 파싱 | `telegram_command_bot.py` 4개 파일, `dashboard/app.py` 5개 파일 |

### 4.2 아무도 안 하는 일
| 누락 | 근거 |
|---|---|
| **SHORT 일일 통계 영속화** | `trading_stats._save_data()`(L114)에 `short_daily_stats` 없음 → 재시작 시 소실 |
| **LONG 가드레일 영속화** | `long_track.py:193–195` in-memory only |
| **멀티 포지션의 수량 갱신** | 부분익절·DCA 후 `{long,short}_positions.json`을 갱신하는 코드가 없다 |
| **히스토리 중복 검사** | `position_history.append_history()`에 없음 |
| **히스토리 손상 백업** | state 모듈엔 있으나 `position_history.py:53–58`엔 없다 |
| **500건 롤링 탈락 경고** | `position_history.py:92–93`이 조용히 자른다 |
| **`exit_reason` 값 사전** | 4계통이 각자 문자열 생성 |
| **`tp_history`의 청산 시 보존** | `close_position()`이 파일을 지우면서 함께 소멸 (히스토리 레코드에 옮겨 담지 않음) |
| **`record_partial_tp()`의 dca 정합** | 수량만 깎고 `dca.history`는 손대지 않음 (§5 R-01) |

### 4.3 데드 코드
- `multi_positions.migrate_from_single()` (L455–496) — 호출부 0건.
- `state_utils.check_state_health()` / `fix_file_permissions()` (L196–250) — 호출부 0건. 게다가 대상 목록에 `trading_stats.json`이 들어있는데 그 파일은 `archive/db/`에 있고 이 함수는 `archive/state/`를 본다(L37–39) → 항상 "없음" 판정.
- `order_executor.execute_sell()` L372의 `display_reason`은 계산만 하고 쓰이지 않는다 (L379가 별도 문자열 사용). 같은 줄의 `'ai_decision' in dir()`은 지역 스코프 검사라 항상 False.

---

## 5. 위험 지점 (배경 문서 미기재분 = 신규)

심각도 순. 배경 문서의 3종(DCA / KIS 분할익절 / multi_positions record_history)은 제외.

### R-01 ⚠️ 최상 — DCA와 부분익절이 같은 `quantity` 필드를 서로 다른 규칙으로 쓴다
`record_partial_tp()`(L556)는 `data["quantity"]`를 직접 깎지만 `dca.history`는 건드리지 않는다.
`record_dca_fill()`(L491–504)은 `total_qty = sum(h["quantity"] for h in history)`로 **history 전체 합을 다시 계산해 `data["quantity"]`에 대입**한다.
→ 부분익절 후 DCA 트랜치가 한 번 더 체결되면 **이미 판 수량이 되살아나고**, `entry_price`도 판 물량을 포함한 가중평균으로 재설정된다. 이후 모든 pnl·`restore`·`has_position` 판정이 오염된다.
배경 문서는 "DCA + partial 동시 활성 시 장부 불일치"를 예측했는데, 그 구체적 기전이 여기다. `DCA_ENABLED=true`가 되는 순간 발현.

### R-02 ⚠️ 최상 — reconcile / 복구 이벤트가 SHORT 가드레일을 리셋한다
`short_position_state.close_position()`(L317–321)이 무조건 `short_guardrail_state.record_trade_result(exit_reason=reason)`를 부른다.
`record_trade_result()`는 `exit_reason != "stop_loss"`면 **`consecutive_sl = 0`, `sl_cooldown_until = None`**으로 만든다(L196–199).
그런데 이 함수를 타는 `reason` 값에는 `"reconcile_cleared"`, `"reconcile_live_cleared"`(`short_track.py:308,327`), `"recovered_closing_*"`(`main.py:237`), `"ai_sell"`(`order_executor.py:521`), HALT의 exit_reason(`order_executor.py:551`)이 포함된다.
→ **연속 SL 2회로 24시간 쿨다운이 걸린 상태에서 유령 state 하나가 reconcile로 정리되면 쿨다운이 즉시 해제된다.** 북극성 A(하방방어) 직결. 동시에 `daily_trades`도 +1 되어 일일 거래 한도가 실제 거래보다 빨리 소진된다.

### R-03 ⚠️ 상 — `_cleanup_general_sell`이 매도 체결 후 예외를 던진다
`order_executor.py:510–512`, `:525–527`이 `Position` dataclass에 `.get("id")`를 호출한다 (`multi_positions.py:190` 반환형은 `Optional[Position]`).
이 코드는 `execute_sell()` L357–358에서 try로 감싸이지 않는다.
→ GENERAL 트랙 매도가 체결되고 `record_trade()`까지 끝난 뒤(L342) `AttributeError`가 위로 전파되어, 이후의 텔레그램 알림(L370)과 `SellResult` 반환이 통째로 스킵된다. 호출부는 매도 실패로 착각한다.
(같은 줄에 배경 문서의 위치 인자 오매핑도 있다 — 라인 번호가 483/498 → 512/527로 이동했다.)

### R-04 ⚠️ 상 — PriceWatcher 스레드와 메인 사이클이 `trading_stats.json` / `position_history.json`을 락 없이 공유한다
`main.py:1236–1244`가 **같은 `trading_stats` 인스턴스**로 별도 `OrderExecutor`를 만들어 PriceWatcher에 넘긴다. 워처가 매도하면 `record_trade()`(L342) → `_save_data()`(L110)까지 데몬 스레드에서 실행된다. `TradingStats`에 락이 없고 `_save_data()`는 원자적 쓰기도 아니다.
`append_history()`도 전체 파일 read-modify-write(L86–110)라 동일하다.
`set_closing()` 선점은 **매도 중복**을 막을 뿐 **파일 쓰기 경합**을 막지 못한다. 메인 사이클이 다른 심볼 거래를 기록하는 동안 워처가 SHORT를 청산하면 한쪽 레코드/장부가 유실될 수 있다.

### R-05 ⚠️ 상 — 부분익절이 멀티포지션·쿨다운 상태를 갱신하지 않는다
`_cleanup_long_sell()`의 partial 분기(`order_executor.py:401–443`)는 히스토리만 남기고 `return`한다. `_close_multi_position()`도, 수량 갱신도 없다.
→ ① `long_positions.json`은 원래 수량을 영구 보유 → `get_multi_position_context()`의 `current_exposure`(`multi_position_helper.py:74`)가 과대 → `available_budget` 과소 → 신규 진입이 막힌다. ② `dashboard/app.py`의 `computed_cash`가 매입원가를 과다 차감한다.
동시에 같은 분기가 `long_strategy.state_manager.record_sell()`(L436)은 호출하므로 **`long_state.json`의 `buy_count`와 쿨다운은 리셋된다** — 포지션이 살아있는데 "청산됨"으로 기록된다.

### R-06 ⚠️ 중상 — 부분익절이 LONG 연속 SL 카운터를 지운다
`long_cycle.py:305`가 partial 성공 후 `update_guardrail(profit_pct, is_sl=False)`를 부른다. `long_track.py:302–304`는 `is_sl=False`면 `_guardrail_consecutive_sl = 0`.
→ SL 2회 후 TP1 부분익절 한 번이면 카운터가 0으로 돌아간다. 게다가 LONG 가드레일은 파일에 없어 재시작으로도 리셋된다(§2.4).

### R-07 ⚠️ 중상 — `record_partial_tp()` 실패/중단 시 같은 TP가 반복 실행된다
`long_cycle.py:280–304`의 순서: `execute_sell()`(체결 + `record_trade` + 히스토리) → **그 다음** `record_partial_tp()`(수량 차감 + tp_history).
`record_partial_tp()`가 실패하거나(파일 오류) 그 사이 프로세스가 죽으면 `get_tp_stage()`가 여전히 이전 단계를 반환 → 다음 사이클에 **같은 TP가 다시 매도된다**. partial 경로는 `set_closing()`을 쓰지 않아(`order_executor.py:307` 주석) 크래시 흔적도 남지 않는다.

### R-08 ⚠️ 중 — `open_buy_costs`가 일자 경계에서 사라진다
`open_buy_costs`는 `_get_today_stats()`가 만드는 **당일 dict 안**에 있다(`trading_stats.py:307`). 날짜가 바뀌면 새 dict에 이 키가 없다(L151–162).
→ 자정을 넘긴 포지션의 매도는 `open_costs.pop(symbol, restore)`의 **계산된 fallback**으로 복원된다. DCA로 평단이 바뀌었거나 부분매도로 수량이 줄었다면 실제 지출액과 어긋난다. partial 분기(L243)는 `if symbol in open_costs`가 False라 **아무것도 차감하지 않으면서 `ending_balance`에는 더한다.**
`dashboard/app.py:14–18`이 관측한 "장부 드리프트"의 후보 중 하나. (추정: 드리프트의 유일한 원인이라는 근거는 없다.)

### R-09 ⚠️ 중 — `long_state.has_position()`이 SYNC ERROR를 영구 억제할 수 있다
`main.py:663–666`은 `long_state_manager.has_position(symbol)`(= `last_buy_ts is not None`)이면 SYNC OK로 통과시킨다.
`record_sell()`은 `long_strategy`가 넘어온 경로에서만 호출되는데, GENERAL(`order_executor.py:490`)·HALT(`:529`) 청산 경로는 `long_strategy`를 받지 않는다.
→ 그 경로로 청산되면 `last_buy_ts`가 남아 **이후 미추적 잔고가 생겨도 HALT가 걸리지 않는다.**

### R-10 ⚠️ 중 — reconcile FIXED가 평단·tp_history·dca를 손대지 않는다
`long_position_state.py:766–772`는 `state["quantity"]`만 실잔고로 맞추고 `json.dump`로 **비원자적** 저장한다. 부분익절/DCA로 파생된 `tp_history`·`dca.history`와의 정합은 검사하지 않는다.
→ 수량은 맞았는데 평단·트랜치 기록은 옛날 값 → 이후 pnl과 R-01이 동시에 작동한다.

### R-11 ⚠️ 중 — `[LONG_STATE]` 로그 접두사가 두 모듈에서 겹친다
`long_position_state.py`(전체)와 `long_state.py`(L47, 64, 146, 193, 217)가 같은 태그를 쓴다. 사후 로그 분석 시 "청산 기록"과 "포지션 상태"를 구분할 수 없다.
배경 문서가 기록한 7/17 사례(`[SHORT_EXIT]`가 print라 trading.log에 없어 분석이 약화됨)와 같은 계열의 관측 부채. 이 파트의 모든 상태 모듈은 `TradingLogger`가 아닌 `print()`를 쓴다.

### R-12 ⚠️ 하 — 원자적 쓰기 적용이 파일마다 다르다
`atomic_write_json` 사용: `long_position_state`(단 L119·L770 제외), `short_position_state`, `multi_positions`, `position_history`.
미사용(평문 `open()` + `json.dump`): `trading_stats`, `short_guardrail_state`, `long_state`, `short_scan_state`, `long_rsi_state`, `entry_state_manager`.
→ 미사용 그룹은 쓰기 도중 프로세스가 죽으면 파일이 깨진다. 그중 `trading_stats.json`(장부)과 `short_guardrail_state.json`(하방방어)이 가장 무겁고, 두 파일 모두 손상 시 백업 루틴도 없다.

**추정:** `filters/trend_filter.py:47`이 `Path("archive/state")`를 하드코딩해 `ARCHIVE_DIR` env를 무시하는 것도 같은 계열의 경로 부채로 보이나, [2] 판단 파트 소속이라 이번 감사에서 영향 범위를 확인하지 않았다.

---

## 6. 전체 암묵적 가정 통합 목록

가장 넓게 공유되는 순.

| 가정 | 공유하는 모듈 | 이미 깨졌나 |
|---|---|---|
| **청산 = 포지션 종료** (A02, A24, A33, A37, B10) | `long_position_state`, `short_position_state`, `multi_positions`, `position_history`, `short_guardrail_state` | ✅ 2026-08-23 부분익절에서 실증 |
| **트랙·심볼당 포지션 1개** (A01, A23, A31, B07) | `long_position_state`, `short_position_state`, `multi_positions`, `short_scan_state` | 아직 |
| **단일 프로세스·단일 스레드** (A06, A20, A39, B06) | 모든 [4] 모듈 | 부분적 — PriceWatcher가 이미 2번째 스레드 |
| **매수는 1회** (A04, A15, A23) | `long_position_state`(dca 예외), `trading_stats`, `multi_positions` | `DCA_ENABLED=false`로 봉인 중 |
| **`quantity`는 남은 수량 / `entry_price`는 평단이며 변한다** (A03, A04, A12) | `long_position_state`, `long_track`, `trading_stats` | R-01에서 충돌 |
| **레코드 1개 = 거래 1건** (A16, A17, A37) | `position_history`, `trading_stats`, dashboard, telegram bot | ✅ 7/4·8/23 두 번 |
| **파일 없음 = 상태 없음 (fail-open)** (A36, A41, B08) | `short_position_state.is_closing`, `position_history`, `short_scan_state` | 아직 |
| **하루 경계에서 상태를 새로 시작해도 된다** (A14, A18, A19, B12) | `trading_stats`, `short_guardrail_state` | R-08 |
| **재시작해도 상태가 유지된다** | ❌ `trading_stats.short_daily_stats`, ❌ LONG 가드레일 | ✅ 항상 소실 중 |
| **`FEE_RATE` env = 실제 수수료** (A08) | pnl 계산 4벌 | KIS는 체결 기반 fee로 다르게 설계됨 |
| **호출부는 이 모듈을 거쳐서만 파일을 본다** | 전부 | ✅ `telegram_command_bot` 4곳, `dashboard` 5곳이 직접 파싱 |

---

## 7. 검증

```
$ git rev-parse --short HEAD
f12f812
$ git status --short
?? docs/audit/
```
소스 수정 0건. 신규 파일은 이 문서 1개(`docs/audit/PART4-RECORD.md`)뿐.

호출 관계는 전부 `grep -rn --include="*.py"` 실측이며, 라인 번호는 커밋 `f12f812` 기준이다.

---

## 조치 이력 (감사 이후)

| 위험 | 조치 | 일자 |
|---|---|---|
| **R-02** 가드레일 오해제 | ✅ **수정·배포 완료** (`137c2da`) — `reconcile_*`은 가드레일 기록 스킵, `recovered_closing_<원인>`은 원래 사유로 환원. 검증 4케이스 통과. **전수조사 중 추가 발견**: 복구 경로 SL이 SL로 인식되지 않아 오히려 쿨다운을 해제하던 문제도 같이 해소 | 2026-08-23 |
| R-01 DCA+partial | 미조치 — `DCA_ENABLED=false`로 잠복. **DCA 활성화 전 필수 선결** | — |
| R-04 스레드 경합 | 미조치 — [3] 실행 파트 감사에서 추가 검증 예정 | — |
| R-03 GENERAL AttributeError | 미조치 — `track="GENERAL"` 호출처 grep 0건, 도달 불가 죽은 코드로 확인 | — |
| 그 외 R-05~R-12 | R02 리팩토링 대상 | — |
