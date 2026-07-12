# Phase 2-C 작업명세서

**작성일:** 2026-03-20
**기준 브랜치:** cleanup/short-b5-regime-switch (b5 merge 이후 main 기준)
**목적:** 큰 파일 정리 — trader.py 축소 + main.py 분리

---

## 작업 전 확인 사항 (Claude Code 사전 조사 필수)

### trader.py dead code 목록 (b5 기준 확인 완료)

| 메서드 / 클래스 | 줄 번호 | 현재 참조 여부 | 처리 |
|----------------|---------|--------------|------|
| `execute_limit_buy()` | L944 | `__main__` 테스트 코드에서만 참조 | 삭제 |
| `execute_limit_sell()` | L1109 | `__main__` 테스트 코드에서만 참조 | 삭제 |
| `cancel_order()` | L1249 | `__main__` 테스트 코드에서만 참조 | 삭제 |
| `get_order_status()` | L1277 | `__main__` 테스트 코드에서만 참조 | 삭제 |
| `get_open_orders()` | L1376 | 참조 0건 | 삭제 |
| `_log_trade()` | L1598 | trader.py 내부에서만 호출 | execute_buy/sell 정리 후 함께 삭제 |
| `get_trade_history()` | L1603 | 참조 0건 | 삭제 |
| `LimitOrderResult` 클래스 | L61 | execute_limit_buy/sell 반환값 → 삭제 시 함께 | 삭제 |
| `OrderStatusResult` 클래스 | L84 | get_order_status 반환값 → 삭제 시 함께 | 삭제 |
| `OrderState` 클래스 | L32 | OrderStatusResult 내부에서만 사용 | 삭제 |
| `__main__` 테스트 블록 | L1608~ | 수동 테스트용 | 삭제 |

**유지해야 하는 것:**
- `execute_buy()`, `execute_sell()` — 실제 매매에서 사용 중
- `get_balance()`, `get_position()`, `get_holdings()` — main.py, cycle에서 사용 중
- `get_holdings_detail()` — short_cycle.py L141에서 사용 중
- `get_recent_sell_price()` — short_cycle.py, long_cycle.py에서 사용 중
- `TradeStatus`, `TradeResult` 클래스 — execute_buy/sell 반환값으로 사용 중
- `_simulate_buy()`, `_simulate_sell()` — DRY_RUN 모드 핵심 로직

**작업 전 반드시 확인:**
```bash
# 각 메서드 삭제 전 호출부 전수 조사
grep -rn "execute_limit_buy\|execute_limit_sell\|cancel_order\|get_order_status\|get_open_orders\|get_trade_history\|LimitOrderResult\|OrderStatusResult\|OrderState" src/ main.py --include="*.py"
# → __main__ 블록과 trader.py 정의부 외에 0건이어야 삭제 가능
```

---

### strategy.py dead code 확인 완료

| 파일 | 상황 | 처리 |
|------|------|------|
| `src/strategy.py` | `backtester.py`에서만 참조했으나 backtester.py가 2-A-1에서 삭제됨 → 참조 0건 | **삭제** |

**작업 전 확인:**
```bash
grep -rn "from src.strategy\|from .strategy\|import Strategy" src/ main.py --include="*.py"
# → 결과 0건이어야 삭제 가능
```

---

### market_analyzer.py — 살아있음, 건드리지 않음

| 파일 | 참조 위치 | 처리 |
|------|----------|------|
| `src/market_analyzer.py` | `main.py` L64, L1093, L1245 / `long_cycle.py` L21 | **유지** |

---

### main.py 분리 대상 함수 목록

| 분리 대상 | 현재 위치 | 이동 위치 | 줄 수 |
|----------|----------|----------|------|
| `get_4h_candle_key()` `get_4h_candle_end()` `load_entry_state()` `save_entry_state()` `can_enter_trade()` `record_entry_attempt()` | main.py L282~514 | `src/state/entry_state_manager.py` | ~230줄 |
| `check_position_sync()` | main.py L515~717 | `src/state/position_sync.py` | ~200줄 |
| `select_trading_symbol()` 및 관련 헬퍼 3개 | main.py L718~1000 | `src/cycle/symbol_selector.py` | ~280줄 |
| `run_trading_cycle()` | main.py L1018~1350 | `src/cycle/trading_cycle.py` | ~330줄 |

**분리 후 main.py에 남는 것:**
- 전역 변수 / 초기화
- 헬퍼 함수 (`_pick_rsi`, `_norm_expected_gain`, `get_error_context`, `get_short_engine`, `_recover_closing_state`, `print_header`)
- `main()` 함수 (루프 + 초기화)
- 각 분리된 모듈 import

**목표 줄 수:** 800줄 이하

---

## Task 2-C-1: trader.py 정리

**브랜치:** `cleanup/trader-cleanup` (b5 merge 후 새 main 기준)
**예상 제거량:** ~700줄 (1,640줄 → 900줄 목표)

### 작업 순서

1. **사전 조사** — 위 표의 grep 명령어 전부 실행, 결과 확인
2. **삭제 작업** (순서 중요)
   - `__main__` 테스트 블록 먼저 삭제 (L1608~끝)
   - `get_trade_history()`, `_log_trade()` 삭제
   - `get_open_orders()` 삭제
   - `get_order_status()`, `cancel_order()` 삭제
   - `execute_limit_sell()` 삭제
   - `execute_limit_buy()` 삭제
   - `LimitOrderResult`, `OrderStatusResult`, `OrderState` 클래스 삭제
   - `execute_buy()` 내부 `self._log_trade(result)` 호출 제거
   - `execute_sell()` 내부 `self._log_trade(result)` 호출 제거
   - `self.trade_history = []` 초기화 제거 (`__init__` 내부)
3. **strategy.py 삭제** (참조 0건 확인 후)
4. **문법 검사**
5. **커밋 + 컨테이너 기동**

### 완료 조건
```bash
# dead code 전부 제거됐는지 확인
grep -rn "execute_limit\|LimitOrderResult\|OrderStatusResult\|OrderState\|get_trade_history\|get_open_orders" src/ main.py
# → 0건

# 줄 수 확인
wc -l src/trader.py
# → 900줄 이하 목표

# strategy.py 삭제 확인
ls src/strategy.py 2>&1
# → "No such file"
```

---

## Task 2-C-2: main.py 분리

**브랜치:** `cleanup/main-split` (2-C-1 merge 후 새 main 기준)
**예상 제거량:** main.py 1,855줄 → 800줄 이하

### 작업 순서 (반드시 아래 순서로)

**순서가 중요합니다.** 의존성 때문에 `run_trading_cycle()`은 반드시 마지막에 분리합니다.

#### Step 1: `src/state/entry_state_manager.py` 생성
이동 대상: main.py의 4H 캔들 관련 함수 6개
```
get_4h_candle_key()
get_4h_candle_end()
load_entry_state()
save_entry_state()
can_enter_trade()
record_entry_attempt()
```
- 새 파일 생성 후 함수 이동
- main.py에서 `from src.state.entry_state_manager import ...` 로 교체
- short_cycle.py에서 이미 `ctx.entry_guard_fn` / `ctx.entry_record_fn` 형태로 주입받으므로 직접 import 불필요

#### Step 2: `src/state/position_sync.py` 생성
이동 대상: `check_position_sync()` 함수
- 새 파일 생성 후 함수 이동
- main.py에서 import로 교체
- 의존하는 import 확인: PositionManager, Trader 등

#### Step 3: `src/cycle/symbol_selector.py` 생성
이동 대상: `select_trading_symbol()` 및 관련 헬퍼 3개
```
select_trading_symbol()
_print_final_selection()
_print_scan_summary()
_print_final_selection_hold()
```
- 새 파일 생성 후 함수 이동
- main.py에서 import로 교체

#### Step 4: `src/cycle/trading_cycle.py` 생성 (마지막)
이동 대상: `run_trading_cycle()`
- 가장 많은 의존성을 가진 함수
- 이동 후 main.py에서 import로 교체
- `_error_context`, `_last_scan_top_candidates` 글로벌 변수 처리 방식 확인 필요

### 각 Step 완료 후 확인
```bash
# 문법 검사
python3 -c "import ast; ast.parse(open('src/state/entry_state_manager.py').read()); print('OK')"
python3 -c "import ast; ast.parse(open('main.py').read()); print('OK')"
```

### 최종 완료 조건
```bash
# main.py 줄 수
wc -l main.py
# → 800줄 이하

# 새 파일 생성 확인
ls src/state/entry_state_manager.py src/state/position_sync.py
ls src/cycle/symbol_selector.py src/cycle/trading_cycle.py

# import 에러 없는지 확인 (컨테이너 기동으로)
docker logs coinet-cleanup-2c 2>&1 | grep "ImportError\|ModuleNotFoundError"
# → 0건
```

---

## 금지 사항

| 금지 항목 | 이유 |
|----------|------|
| `market_analyzer.py` 수정 | 로드맵에 없음, main.py + long_cycle.py에서 사용 중 |
| `strategy.py` 외 다른 파일 추가 삭제 | 명세 범위 이탈 |
| `run_trading_cycle()` 내부 로직 변경 | 이동만, 수정 금지 |
| 새 파일에 새 기능 추가 | 이동만, 추가 금지 |
| 분리하면서 인터페이스 변경 | 함수 시그니처 그대로 유지 |

---

## 참고: 파일별 역할 정의 (2-C 완료 후 기준)

| 파일 | 역할 |
|------|------|
| `main.py` | 메인 루프, 초기화, 환경변수 파싱 |
| `src/trader.py` | 업비트 API 래퍼 (시장가 매수/매도/잔고조회) |
| `src/market_analyzer.py` | 시장 데이터 수집 + AI 컨텍스트 생성 |
| `src/cycle/trading_cycle.py` | 매매 사이클 1회 실행 로직 |
| `src/cycle/symbol_selector.py` | 거래 심볼 선택 로직 |
| `src/cycle/short_cycle.py` | SHORT 트랙 사이클 실행 |
| `src/cycle/long_cycle.py` | LONG 트랙 사이클 실행 |
| `src/cycle/general_cycle.py` | 사이클 요약 출력 |
| `src/state/entry_state_manager.py` | 4H 캔들 가드 + 진입 상태 관리 |
| `src/state/position_sync.py` | 포지션 정합성 검사 |
| `src/strategies/short_track.py` | SHORT 전략 엔진 |
| `src/strategies/long_track.py` | LONG 전략 엔진 |
| `src/order_executor.py` | 매수/매도 통합 실행기 |
