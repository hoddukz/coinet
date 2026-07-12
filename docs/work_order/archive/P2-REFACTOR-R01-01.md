# [P2-REFACTOR-R01-01] coinet 전면 리팩토링: 포지션 SSOT + 구조 정리

**작업번호:** P2-REFACTOR  
**리비전:** R01-01  
**우선순위:** HIGH  
**대상:** coinet (Python / Upbit Bot / DRY_RUN + Live)  
**예상 소요:** 6~8주 (Phase별 독립 배포 가능)  
**이전 리비전:** R01-00 (포지션 SSOT 기본 계획)  
**변경 사항:** 환경변수 중앙화(Phase 1에 통합), 스레드 Lock(Phase 1에 통합), pending_orders 연결(Phase 2에 추가), 싱글톤 리셋(Phase 5에 추가)

---

## 1. 목적

지속적인 "한 방에 안 되는" 버그의 근본 원인 세 가지를 동시에 제거한다.

1. **포지션 생명주기 다중 진입점** — close_position 경로가 6개, 어느 경로냐에 따라 잔고 복원 여부가 달라짐
2. **환경변수 분산** — `os.getenv`가 28개 파일 138곳에 흩어져 있어, 설정 변경 시 누락 발생
3. **스레드 안전성 부재** — PriceWatcher/TelegramBot이 Lock 없이 공유 상태에 접근

포지션 열기/닫기는 **단 하나의 경로(PositionService)**를 통해서만 일어나도록 만들어,
신규 기능 추가 시 동기화 누락 버그가 구조적으로 발생하지 않게 한다.

---

## 2. 문제 정의

### 2-1. 포지션 닫기 경로가 최소 6개

```
매도 실행
├── order_executor.execute_sell()       ← 정상 경로 (모든 레이어 갱신)
├── main.py::_recover_closing_state()   ← recovery 경로 (record_trade 누락 → 잔고 증발 버그)
├── long_position_state.reconcile()     ← reconcile 경로
├── short_track.py 내부 직접 호출       ← 전략 레이어가 직접 상태 조작
├── price_watcher.py (스레드)           ← 별도 스레드에서 비동기 청산
└── (향후 추가될 경로들...)
```

**결과:** 경로마다 갱신하는 레이어가 달라 `trading_stats.ending_balance` 복원이 보장되지 않음.
이번에 발견된 DRY_RUN 37,000원 증발이 대표적 사례.

### 2-2. 포지션 관련 클래스 7개 중복

| 클래스 | 파일 | 역할 |
|---|---|---|
| `Position` | `position_manager.py` | 레거시 |
| `PositionManager` | `position_manager.py` | 레거시 |
| `ShortPosition` | `strategies/short_track.py` | SHORT 전용 메모리 객체 |
| `Position` | `state/multi_positions.py` | 멀티 포지션 |
| `MultiPositionManager` | `state/multi_positions.py` | 멀티 포지션 관리자 |
| `long_position_state` (모듈) | `state/long_position_state.py` | LONG 단일 JSON |
| `short_position_state` (모듈) | `state/short_position_state.py` | SHORT 단일 JSON |

### 2-3. 환경변수가 28개 파일에 흩어짐

```python
# config.py가 있지만 실제로는 각 파일이 직접 읽음
float(os.getenv("INITIAL_BALANCE", os.getenv("DRY_RUN_BALANCE", 500000)))  # trader.py
os.getenv("INITIAL_BALANCE", 500000)   # trading_stats.py
os.getenv("INITIAL_BALANCE", 500000)   # main.py:1610
```

기본값 불일치, 어느 파일에 무슨 설정이 있는지 추적 불가.

### 2-4. 스레드 안전성 부재

`PriceWatcher`(별도 스레드)와 `TelegramCommandBot`(별도 스레드)이 Lock 없이
`short_position_state`, `trading_stats`, `short_engine`에 동시 접근.
포지션 급변 시점에 메인 루프와 PriceWatcher가 동시에 `close_position()` 호출 시 이중 청산 가능.

### 2-5. pending_orders 미연결

`src/orders/pending_orders.py`가 구현돼 있으나 `main.py`, `cycle/` 어디서도 실제로 사용하지 않음.
지정가 주문 만료/체결 추적이 동작하지 않는 상태.

---

## 3. 핵심 원칙

> **포지션의 생성, 업데이트, 청산은 반드시 `PositionService` 한 곳을 통해서만 일어난다.**  
> **설정값은 반드시 `AppConfig` 한 곳에서만 읽는다.**  
> **공유 상태 접근은 반드시 `PositionService` 내부 Lock을 통한다.**  
> 전략 레이어는 "판단"만 한다. "실행"과 "상태 저장"은 하지 않는다.

---

## 4. 적용 범위

### 포함
- `PositionService` 신규 설계 및 구현 (스레드 Lock 포함)
- `AppConfig` 신규 설계 — 환경변수 단일 진입점
- recovery 경로를 `PositionService`를 통해 흐르도록 수정
- DRY_RUN을 first-class citizen으로 통합 (별도 분기 제거)
- 레거시 포지션 클래스 단계적 제거
- `pending_orders` → `cycle/short_cycle.py` 연결
- 테스트용 싱글톤 리셋 메커니즘 추가

### 제외
- AI 프롬프트/전략 로직 변경
- 백테스터-실전략 연동 (별도 작업)
- 텔레그램 봇 명령어/메시지 포맷 변경
- 매매 알고리즘(SL/TP/트레일링 비율) 변경
- news_filter AI 연결 (별도 작업)

---

## 5. Phase별 계획

---

### Phase 0 — 긴급 버그 수정 (즉시, ~1일)

**목표:** DRY_RUN recovery에서 잔고가 복원되지 않는 버그 핫픽스

**수정 1: `trading_stats` 초기화 순서 변경 (main.py)**
```python
# 현재 (버그)
_recover_closing_state(dry_run)   # 1483번째 줄
...
trading_stats = TradingStats()    # 1496번째 줄 — recovery 이후 초기화

# 수정 후
trading_stats = TradingStats()    # 먼저 초기화
_recover_closing_state(dry_run, trading_stats)  # 인자로 전달
```

**수정 2: `_recover_closing_state` — DRY_RUN 분기 + record_trade 추가**
```python
def _recover_closing_state(dry_run: bool, trading_stats: TradingStats):
    if short_position_state.is_closing():
        data = short_position_state.load_position()
        symbol = data.get("symbol", "")

        if dry_run:
            # DRY_RUN: get_holdings()는 항상 {} → 신뢰 불가
            # state 파일의 quantity를 기준으로 판단
            actual_qty = data.get("quantity", 0)
        else:
            trader = Trader(dry_run=False)
            actual_qty = trader.get_holdings().get(symbol, 0)

        if actual_qty <= 0:
            # 매도 성공으로 간주 → 잔고 복원 후 CLOSED 처리
            entry_price = data.get("entry_price", 0)
            quantity = data.get("quantity", 0)
            if entry_price > 0 and quantity > 0:
                current_price = pyupbit.get_current_price(symbol) or entry_price
                trading_stats.record_trade(
                    symbol, entry_price, current_price, quantity, "RECOVERY_CLOSE"
                )
            short_position_state.close_position(
                reason=f"recovered_closing_{data.get('exit_reason', 'unknown')}",
            )
        else:
            short_position_state.rollback_closing()

    # LONG도 동일하게 적용
    ...
```

**완료 조건:**
- [ ] DRY_RUN에서 CLOSING 상태로 재시작 후 `trading_stats.ending_balance` 복원 확인
- [ ] LONG recovery도 동일하게 적용
- [ ] 로그에 `[RECOVERY_CLOSE]` 기록 확인

---

### Phase 1 — PositionService + AppConfig + Lock (~1.5주)

**목표:** 세 가지 핵심 구조 문제를 한 번에 해결

#### 1-A. AppConfig 신설 (`src/config/app_config.py`)

환경변수를 단 한 곳에서만 읽는다. 나머지 모든 모듈은 `AppConfig`에서 가져온다.

```python
class AppConfig:
    """환경변수 단일 진입점. 모든 설정은 여기서만 읽는다."""

    def __init__(self):
        # 잔고/거래
        self.initial_balance   = float(os.getenv("INITIAL_BALANCE", 500000))
        self.dry_run_balance   = float(os.getenv("DRY_RUN_BALANCE", self.initial_balance))
        self.long_order_krw    = float(os.getenv("LONG_ORDER_KRW", 10000))
        self.short_order_krw   = float(os.getenv("SHORT_ORDER_KRW", 10000))
        self.long_track_ratio  = float(os.getenv("LONG_TRACK_RATIO", 0.30))
        self.short_track_ratio = float(os.getenv("SHORT_TRACK_RATIO", 0.40))
        self.reserve_ratio     = float(os.getenv("RESERVE_RATIO", 0.30))

        # 손절/익절
        self.short_sl_pct      = float(os.getenv("SHORT_SL_PCT", 0.015))
        self.short_tp_pct      = float(os.getenv("SHORT_TP_PCT", 0.02))

        # 운영
        self.dry_run           = os.getenv("DRY_RUN", "true").lower() in ("true", "1", "yes")
        self.trading_symbol    = os.getenv("TRADING_SYMBOL", "KRW-BTC")
        self.ai_provider       = os.getenv("AI_PROVIDER", "gemini")

        # 스레드 안전 검증
        self._validate()

    def _validate(self):
        if not self.dry_run:
            assert os.getenv("UPBIT_ACCESS_KEY"), "실거래 모드: UPBIT_ACCESS_KEY 필수"
            assert os.getenv("UPBIT_SECRET_KEY"), "실거래 모드: UPBIT_SECRET_KEY 필수"

# 앱 전역 싱글톤 (테스트에서는 reset 가능)
_config: Optional[AppConfig] = None

def get_config() -> AppConfig:
    global _config
    if _config is None:
        _config = AppConfig()
    return _config

def reset_config():
    """테스트 전용 — 환경변수 변경 후 재로드"""
    global _config
    _config = None
```

#### 1-B. PositionService 신설 (`src/services/position_service.py`)

```python
import threading

class PositionService:
    """
    포지션 생명주기의 단일 진입점 (SSOT)

    - open / close / recover 모든 경로가 여기를 통함
    - 내부 Lock으로 PriceWatcher/TelegramBot 동시 접근 안전 보장
    - DRY_RUN / LIVE 동일한 코드 경로 (분기 없음)
    """

    def __init__(self, trading_stats: TradingStats, config: AppConfig):
        self.trading_stats = trading_stats
        self.config = config
        self._lock = threading.Lock()   # 스레드 안전성

    def open_position(
        self, track: str, symbol: str,
        entry_price: float, quantity: float,
        amount_krw: float, reason: str
    ) -> Position:
        """
        포지션 열기 — 단일 진입점
        Lock 획득 후:
          1. 중복 포지션 체크
          2. multi_positions.add_position()
          3. track_position_state.save_position() (long/short)
          4. trading_stats.record_buy()
        """
        with self._lock:
            ...

    def close_position(
        self, track: str, symbol: str,
        exit_price: float, quantity: float, reason: str
    ) -> ClosedPosition:
        """
        포지션 닫기 — 단일 진입점
        Lock 획득 후:
          1. trading_stats.record_trade()   ← 항상 보장
          2. track_position_state.close_position()
          3. multi_positions.close_position()
          4. position_history 기록
        정상/recovery/reconcile 모든 경로가 여기를 통함
        """
        with self._lock:
            ...

    def recover_closing(self):
        """
        재시작 시 CLOSING 상태 복구
        DRY_RUN: state 파일 qty 신뢰
        LIVE: 거래소 실잔고 확인
        """
        with self._lock:
            ...

    def get_holdings(self) -> dict:
        """
        DRY_RUN: state 파일 기반 가상 포지션 반환
        LIVE: trader.get_holdings() 위임
        → Trader.get_holdings()의 if dry_run: return {} 제거 가능
        """
        if self.config.dry_run:
            return self._get_virtual_holdings()
        return self._trader.get_holdings()
```

**완료 조건:**
- [ ] `PositionService.open_position()` 호출 시 multi_positions + state + trading_stats 동시 갱신
- [ ] `PositionService.close_position()` 호출 시 `record_trade()` 항상 호출
- [ ] 동시 호출 테스트: 두 스레드가 동일 심볼에 close_position 동시 호출 시 1회만 처리
- [ ] `AppConfig`로 교체 후 `os.getenv` 직접 호출 0개 (src/ 기준)
- [ ] `order_executor.py`에서 `PositionService` 사용으로 교체 완료

---

### Phase 2 — 레거시 레이어 제거 + pending_orders 연결 (~1주)

**목표:** 중복 포지션 클래스 폐기 + 지정가 주문 추적 연결

#### 2-A. 레거시 제거 순서

```
Step 1: PositionService 내부로 흡수
  - position_manager.py::PositionManager → PositionService 내부 구현으로
  - short_track.py::ShortPosition → PositionService의 Position으로 대체

Step 2: 외부 직접 호출 → PositionService로 교체
  - order_executor.py 내 직접 호출 약 15개
  - cycle/long_cycle.py, cycle/short_cycle.py
  - main.py 내 직접 호출

Step 3: 레거시 deprecated 처리
  - position_manager.py → 파일 상단에 "DEPRECATED: PositionService 사용" 경고 추가
  - 외부 참조가 0이 되면 삭제
```

#### 2-B. pending_orders 연결 (`cycle/short_cycle.py`)

```python
# SHORT 지정가 익절 주문 제출 시 pending_orders에 등록
from src.orders.pending_orders import get_pending_order_manager

pending_mgr = get_pending_order_manager()
pending_mgr.add_order(
    uuid=limit_order_uuid,
    symbol=symbol,
    side="SELL",
    price=tp_price,
    quantity=quantity,
    expire_minutes=int(os.getenv("LIMIT_ORDER_EXPIRE_MIN", 60)),
    fallback="market",  # 만료 시 시장가 청산
)

# 사이클마다 만료 주문 체크 (short_cycle 진입부)
expired = pending_mgr.get_expired_orders()
for order in expired:
    position_service.close_position(
        track="SHORT", symbol=order.symbol,
        exit_price=pyupbit.get_current_price(order.symbol),
        quantity=order.quantity, reason="limit_order_expired"
    )
    pending_mgr.remove_order(order.uuid)
```

**완료 조건:**
- [ ] `position_manager.py` 외부 참조 0개 (`PositionService` 내부 제외)
- [ ] 포지션 관련 클래스 7개 → 3개 이하 (Position, PositionService, PositionHistory)
- [ ] `short_track.py`에서 `short_position_state.save_position()` 직접 호출 제거
- [ ] SHORT 지정가 주문 제출 시 `pending_orders.json`에 기록 확인
- [ ] 만료된 지정가 주문이 다음 사이클에서 시장가로 청산되는지 확인

---

### Phase 3 — DRY_RUN First-Class 통합 (~3~4일)

**목표:** `if dry_run: return {}` 패턴 전면 제거

**현재 문제:**
```python
# trader.py — DRY_RUN 분기가 API 레이어에 있어 포지션 추적 불가
def get_holdings(self):
    if self.dry_run:
        return {}   # ← recovery 버그의 원인

def get_position(self):
    if self.dry_run:
        return 0    # ← 포지션 수량 항상 0
```

**수정 방향:**
```python
# trader.py — API 레이어는 항상 실제 동작
# DRY_RUN에서 Trader는 아예 생성하지 않거나, 호출 자체를 차단
def get_holdings(self):
    # DRY_RUN 분기 제거 — PositionService.get_holdings()가 책임짐
    balances = self.upbit.get_balances()
    ...

# position_service.py — DRY_RUN 분기를 여기서만 처리
def get_holdings(self) -> dict:
    if self.config.dry_run:
        return self._get_virtual_holdings()  # state 파일 기반
    return self._trader.get_holdings()       # 실 API
```

**완료 조건:**
- [ ] `trader.py`의 `if dry_run: return {}`, `if dry_run: return 0` 분기 전면 제거
- [ ] DRY_RUN에서 `position_service.get_holdings()` 결과가 실제 보유 포지션과 일치
- [ ] recovery 로직이 DRY_RUN/LIVE 분기 없이 동일 경로로 동작

---

### Phase 4 — main.py God Object 해소 (~1주)

**목표:** `main.py` 1,819줄 → 400줄 이하

**이동 대상:**

| 현재 위치 | 이동 후 |
|---|---|
| `_recover_closing_state()` | `PositionService.recover_closing()` (Phase 1에서 완료) |
| `get_4h_candle_key()` | `src/utils/candle_utils.py` |
| `load/save_entry_state()` | `src/state/entry_state.py` |
| `can_enter_trade()` | `src/services/entry_guard.py` |
| `check_position_sync()` | `PositionService.verify_sync()` |
| `select_trading_symbol()` | `src/services/symbol_selector.py` |
| `run_trading_cycle()` 334줄 | 각 cycle 모듈로 완전 위임 (이미 진행 중) |
| pyupbit 패치 코드 | `src/utils/pyupbit_patch.py` |
| 전역 변수 `_trading_halted` 등 | `src/state/runtime_state.py` |

**완료 조건:**
- [ ] `main.py` 400줄 이하 (초기화 + 메인 루프 + 시그널 핸들러만)
- [ ] `run_trading_cycle()` 50줄 이하
- [ ] `main.py`에 비즈니스 로직 함수 0개

---

### Phase 5 — 테스트 커버리지 확충 (~1주)

**목표:** 핵심 경로 테스트 + 싱글톤 리셋으로 테스트 격리 보장

#### 5-A. 싱글톤 리셋 메커니즘 추가

테스트 간 상태 오염 방지. 현재 싱글톤들(`get_short_engine`, `get_sandbox`, `NewsBlockTracker` 등)에 리셋 함수 추가.

```python
# 각 싱글톤 모듈에 추가
def reset_for_testing():
    """테스트 전용 — 싱글톤 인스턴스 초기화"""
    global _instance
    _instance = None

# conftest.py
@pytest.fixture(autouse=True)
def reset_singletons():
    yield
    reset_config()
    short_position_state.reset_for_testing()
    get_short_engine.cache_clear()  # 또는 reset 함수
```

#### 5-B. 우선 작성 테스트

```
tests/
├── test_position_service.py      # 신규
│   ├── test_open_close_balance_restored()
│   ├── test_concurrent_close_no_double_trigger()
│   └── test_dry_run_holdings_match_state()
│
├── test_recovery.py               # 신규
│   ├── test_recovery_dry_run_balance_restored()
│   ├── test_recovery_live_qty_check()
│   └── test_recovery_long_closing()
│
├── test_config.py                 # 신규
│   ├── test_env_var_defaults()
│   └── test_validation_fails_live_without_keys()
│
└── (기존 test_p1_605, 608, 610 유지)
```

```bash
# 검증 명령
pytest tests/ -v --tb=short
pytest tests/test_position_service.py -v
pytest tests/test_recovery.py -v
```

**완료 조건:**
- [ ] 싱글톤 리셋 함수 전체 적용, 테스트 간 상태 오염 없음
- [ ] 포지션 생명주기 (open → close → balance 복원) 테스트 커버
- [ ] recovery 시나리오 (정상 CLOSED / CLOSING + DRY_RUN / CLOSING + LIVE) 각각 테스트
- [ ] 동시 접근(스레드) 시나리오 테스트
- [ ] 전체 `pytest tests/` 통과

---

## 6. 의존 관계

```
Phase 0 (핫픽스)
  └─ 즉시 독립 적용 가능
       ↓
Phase 1 (PositionService + AppConfig + Lock)
  └─ Phase 0 이후 시작
       ↓
Phase 2 (레거시 제거 + pending_orders) ─┐
Phase 3 (DRY_RUN 통합)                  ├─ Phase 1 완료 후 병렬 가능
       ↓                                ┘
Phase 4 (main.py 해소)
  └─ Phase 2, 3 완료 후
       ↓
Phase 5 (테스트)
  └─ Phase 4 완료 후 (단, 각 Phase 완료 직후 해당 테스트 선작성 권장)
```

---

## 7. 완료 조건 (전체)

- [ ] `close_position`이 호출되는 모든 경로에서 `trading_stats.record_trade()` 보장
- [ ] DRY_RUN 재시작 후 잔고 증발 없음 (Phase 0 버그 재현 불가)
- [ ] 포지션 관련 클래스 7개 → 3개 이하
- [ ] `os.getenv` 직접 호출이 `src/config/app_config.py` 외에 0개
- [ ] 두 스레드 동시 close_position 시 이중 청산 없음
- [ ] SHORT 지정가 주문 만료 시 자동 시장가 청산 동작
- [ ] `main.py` 400줄 이하
- [ ] `pytest tests/` 전체 통과

---

## 8. 금지 사항 (범위 확장 방지)

- AI 전략 로직(SL/TP/트레일링 비율, 진입 조건) 변경 금지
- 텔레그램 메시지 포맷/명령어 변경 금지
- 업비트 API 호출 방식 변경 금지
- 백테스터-실전략 연동 작업 포함 금지 (별도 작업 발행)
- news_filter AI 연결 작업 포함 금지 (별도 작업 발행)
- 각 Phase 미완료 상태에서 다음 Phase 시작 금지
- Phase 2 레거시 제거 시 테스트 없이 삭제 금지

---

## 9. 리스크 및 대응

| 리스크 | 대응 |
|---|---|
| Phase 2 레거시 교체 중 누락 참조로 런타임 오류 | `_legacy` prefix + `DeprecationWarning` 로그로 점진 교체 |
| DRY_RUN 동작 변경 후 기존 테스트 환경 불일치 | Phase 3 전 DRY_RUN 동작 기준 별도 문서화 |
| main.py 분리 중 초기화 순서 꼬임 | Phase 4는 마지막에, Phase 1~3 완료 후 진행 |
| Lock 도입으로 데드락 발생 | Lock 범위를 최소화 (open/close 각 메서드 단위), 타임아웃 설정 |
| pending_orders 연결 후 기존 지정가 로직과 충돌 | 기존 SHORT 지정가 체결 확인 로직과 중복 여부 사전 검토 |

---

## 10. 참고: 현재 버그 위치 (Phase 0 핫픽스 대상)

```
main.py:1483  _recover_closing_state(dry_run)
                    ↓
main.py:207   trader.get_holdings()  → DRY_RUN이면 {} 반환 (항상)
main.py:208   actual_qty = 0         → 무조건 "매도 성공"으로 판단
main.py:212   short_position_state.close_position()  ← 호출
              # ❌ trading_stats.record_trade() 미호출 → ending_balance 복원 안됨

main.py:1496  trading_stats = TradingStats()  ← recovery 이후에 초기화 (순서 버그)
```

---

## 11. R01-00 → R01-01 변경 내역

| 항목 | R01-00 | R01-01 |
|---|---|---|
| 환경변수 중앙화 | 미포함 | Phase 1에 AppConfig로 통합 |
| 스레드 Lock | 미포함 | Phase 1 PositionService에 통합 |
| pending_orders 연결 | 미포함 | Phase 2에 추가 |
| 싱글톤 리셋 | 미포함 | Phase 5에 추가 |
| 예상 소요 | 4~6주 | 6~8주 |
| main.py 목표 줄수 | 500줄 | 400줄 |
