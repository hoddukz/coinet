# Coinet 코드 감사 기반 수정 작업명세서

**작성일**: 2026-03-01
**작성자**: 외부 코드 감사 (claude.ai)
**대상 레포**: https://github.com/hoddukz/coinet
**현재 상태**: DRY RUN 테스트 중 (13일, 22건 거래, 승률 59.1%, PnL +6,749원)

---

## 작업 개요

외부 코드 감사에서 발견된 이슈를 우선순위별로 수정한다.
P0(즉시), P1(이번 주), P2(다음 주) 순서로 진행.

각 작업은 독립적으로 커밋 가능하도록 구성되어 있다.
작업 완료 후 반드시 기존 테스트(`tests/`) 통과 확인할 것.

---

## P0-A: SHORT 포지션 감시 루프 (수익 직결)

### 문제

현재 `INTERVAL_SEC=1800` (30분)마다 1회 사이클을 돌리는 구조.
SHORT 단타에서 30분 사이에 피크를 놓치고 있음.

- 매수 후 +2.5% 도달 → 30분 동안 감시 없음 → 다음 사이클에 -0.5%로 확인 → 수익 대부분 날림
- 트레일링 설정이 아무리 좋아도 30분 간격이면 발동 타이밍을 놓침
- 13일간 +1.35% 수익률의 근본 원인으로 추정

### 요구사항

**SHORT 포지션 보유 중일 때만** 빠른 가격 감시 루프를 돌리는 구조 추가.

### 구현 방안: 가격 감시 스레드

`src/price_watcher.py` 신규 파일 생성:

```python
"""
SHORT 포지션 보유 중 빠른 가격 감시 스레드
- 포지션 없으면 sleep
- 포지션 있으면 10초 간격으로 현재가 조회 → check_exit 실행
- 청산 조건 충족 시 즉시 매도 실행
"""

import threading
import time
import pyupbit
from datetime import datetime


class PriceWatcher:
    """SHORT 포지션 실시간 가격 감시"""

    def __init__(self, short_engine, order_executor, trader, notifier=None):
        self.short_engine = short_engine
        self.order_executor = order_executor
        self.trader = trader
        self.notifier = notifier
        self._running = False
        self._thread = None
        self.poll_interval = int(os.getenv("SHORT_WATCH_INTERVAL_SEC", "10"))

    def start(self):
        """감시 스레드 시작"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._watch_loop, daemon=True)
        self._thread.start()
        print(f"[PriceWatcher] started (interval={self.poll_interval}s)")

    def stop(self):
        """감시 스레드 중지"""
        self._running = False
        if self._thread:
            self._thread.join(timeout=30)
        print("[PriceWatcher] stopped")

    def _watch_loop(self):
        """메인 감시 루프"""
        while self._running:
            try:
                if not self.short_engine.has_position():
                    time.sleep(5)  # 포지션 없으면 5초 대기
                    continue

                pos = self.short_engine.get_position()
                if not pos or not pos.is_valid:
                    time.sleep(5)
                    continue

                # 현재가 조회
                current_price = pyupbit.get_current_price(pos.symbol)
                if not current_price:
                    time.sleep(self.poll_interval)
                    continue

                # 청산 조건 체크 (AI 없이 규칙 기반만)
                should_exit, reason, detail = self.short_engine.check_exit(
                    current_price=current_price,
                    ai_decision="HOLD",  # 감시 루프에서는 AI 안 씀
                )

                if should_exit:
                    print(f"[PriceWatcher] EXIT triggered! reason={reason} detail={detail}")
                    self._execute_exit(pos, reason, detail)

                time.sleep(self.poll_interval)

            except Exception as e:
                print(f"[PriceWatcher] error: {e}")
                time.sleep(self.poll_interval)

    def _execute_exit(self, pos, reason, detail):
        """즉시 매도 실행"""
        try:
            result = self.order_executor.execute_sell(
                track="SHORT",
                symbol=pos.symbol,
                quantity=pos.quantity,
                exit_reason=str(reason.value) if hasattr(reason, 'value') else str(reason),
                short_engine=self.short_engine,
                short_exit_reason=reason,
            )
            if result.success:
                print(f"[PriceWatcher] SELL OK pnl={result.pnl:+,.0f} ({result.pnl_pct:+.2f}%)")
            else:
                print(f"[PriceWatcher] SELL FAILED: {result.message}")
        except Exception as e:
            print(f"[PriceWatcher] sell error: {e}")
```

### main.py 연동

```python
# main() 함수 내, short_engine 초기화 직후:
from src.price_watcher import PriceWatcher

price_watcher = PriceWatcher(
    short_engine=get_short_engine(),
    order_executor=order_executor,  # OrderExecutor 인스턴스
    trader=trader,
    notifier=notifier,
)
price_watcher.start()

# 종료 시:
price_watcher.stop()
```

### 환경변수 추가

```env
# .env.example에 추가
SHORT_WATCH_INTERVAL_SEC=10
```

### 주의사항

- `check_exit`은 이미 thread-safe하지 않으므로, 메인 사이클과 동시에 `check_exit`을 호출하지 않도록 해야 한다
- 방법: 메인 사이클의 SHORT 청산 체크 부분에서 `price_watcher.has_position()` 확인 → 감시 스레드가 이미 청산했으면 스킵
- 매도 실행(`execute_sell`)은 `_check_dup_guard`로 중복 방지가 되어있으므로 양쪽에서 동시 호출해도 한 쪽만 실행됨
- DRY RUN에서도 동작해야 함 (`pyupbit.get_current_price`는 API 키 없이도 호출 가능)

### 테스트

- 포지션 없을 때: 스레드가 5초 간격으로 sleep만 하는지 확인
- 포지션 있을 때: 10초 간격으로 가격 조회하는지 로그 확인
- 청산 트리거: `SHORT_TEST_FORCE_EXIT=1`로 감시 스레드에서 매도 실행되는지 확인
- 중복 방지: 메인 사이클과 동시 매도 시도 시 한 쪽만 실행되는지 확인

---

## P0-B: short_position_state atomic write 적용

### 문제

`src/state/long_position_state.py`는 `atomic_write_json` 사용하지만,
`src/state/short_position_state.py`는 직접 `open() → json.dump()` 사용.
쓰기 도중 크래시 시 파일 corrupt → 포지션 정보 손실 → 매도 못 함.

### 수정 대상

`src/state/short_position_state.py` — `_save_raw()` 함수

### 현재 코드 (60~70행)

```python
def _save_raw(data: dict) -> bool:
    try:
        _ensure_data_dir()
        data["last_update_at"] = datetime.now().isoformat()
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[SHORT_STATE] _save_raw failed error={e}")
        return False
```

### 수정 코드

```python
def _save_raw(data: dict) -> bool:
    try:
        _ensure_data_dir()
        data["last_update_at"] = datetime.now().isoformat()
        from src.utils.state_utils import atomic_write_json
        if not atomic_write_json(STATE_FILE, data):
            raise Exception("atomic_write_json failed")
        return True
    except Exception as e:
        print(f"[SHORT_STATE] _save_raw failed error={e}")
        # fallback: 직접 쓰기 시도
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            print(f"[SHORT_STATE] _save_raw fallback OK")
            return True
        except Exception as e2:
            print(f"[SHORT_STATE] _save_raw fallback also failed error={e2}")
            return False
```

### 추가 수정

같은 파일 내 마이그레이션 후 저장 부분도 동일하게 변경 (약 104행):

```python
# 기존:
with open(STATE_FILE, "w", encoding="utf-8") as wf:
    json.dump(data, wf, indent=2, ensure_ascii=False)

# 변경:
from src.utils.state_utils import atomic_write_json
atomic_write_json(STATE_FILE, data)
```

### 테스트

- `test_p1_608_state_lifecycle.py` 기존 테스트 통과 확인
- SHORT 포지션 open → load → close 사이클 정상 동작 확인

---

## P0-C: _check_recent_fills 타임존 버그 수정

### 문제

`src/trader.py` 323행:
```python
order_time = datetime.fromisoformat(
    created_at.replace("Z", "+00:00").replace("+09:00", "")
)
```

업비트 API는 KST(`+09:00`)로 시간 반환. `+09:00`을 제거하면 naive datetime이 되고,
`datetime.now()` (로컬 시간)과 비교할 때 타임존 오차 발생.
결과적으로 60초 필터가 무효화되어 **다른 주문의 체결을 잘못 복구**할 수 있음.

### 수정 대상

`src/trader.py` — `_check_recent_fills()` 메서드 (283~349행)

### 수정 코드

```python
def _check_recent_fills(
    self,
    symbol: str,
    side: str,
    since_seconds: float = 60.0,
) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    if self.dry_run or not self.upbit:
        return (None, None, None)

    try:
        orders = self.upbit.get_order(symbol, state="done")
        if not orders:
            return (None, None, None)

        now = datetime.now()
        cutoff = now - timedelta(seconds=since_seconds)
        target_side = "bid" if side == "BUY" else "ask"

        for order in orders[:10]:
            order_side = order.get("side", "")
            if order_side != target_side:
                continue

            created_at = order.get("created_at", "")
            if created_at:
                try:
                    # 업비트 API는 KST(+09:00) 또는 UTC(Z) 반환
                    # naive datetime으로 통일하여 비교
                    order_time = datetime.fromisoformat(created_at)
                    # timezone-aware → naive 변환 (로컬 시간 기준)
                    if order_time.tzinfo is not None:
                        import os
                        # 컨테이너가 KST이면 그대로, UTC이면 +9시간
                        order_time = order_time.replace(tzinfo=None)
                        # KST 보정: created_at이 +09:00이면 이미 KST이므로 그대로
                        # created_at이 Z(UTC)이면 +9시간 필요
                        if "+09:00" not in created_at and "Z" in created_at:
                            order_time = order_time + timedelta(hours=9)
                    if order_time < cutoff:
                        continue
                except Exception as parse_err:
                    print(f"[TRADE_CONFIRM][WARN] time parse failed: {created_at} err={parse_err}")
                    pass

            # 체결된 주문 발견
            filled_qty = float(order.get("executed_volume", 0))
            if filled_qty > 0:
                trades = order.get("trades", [])
                if trades:
                    total_funds = sum(float(t.get("funds", 0)) for t in trades)
                    avg_price = total_funds / filled_qty if filled_qty > 0 else 0
                else:
                    exec_funds = float(order.get("executed_funds", 0))
                    avg_price = exec_funds / filled_qty if exec_funds > 0 and filled_qty > 0 else 0

                if avg_price > 0:
                    uuid = order.get("uuid", "")
                    print(f"[TRADE_CONFIRM] recovered from recent fills: uuid={uuid} price={avg_price:,.0f} qty={filled_qty:.8f}")
                    return (avg_price, filled_qty, uuid)

        return (None, None, None)

    except Exception as e:
        print(f"[TRADE_CONFIRM][WARN] recent fills check failed: {e}")
        return (None, None, None)
```

### 추가 안전장치

복구된 체결이 **현재 봇이 낸 주문인지** 확인하는 로직 추가.
`_record_order_time`에서 기록한 시간과 체결 시간이 `since_seconds` 이내인지 이중 체크:

```python
# _check_recent_fills 내부, 체결 발견 후:
if avg_price > 0:
    uuid = order.get("uuid", "")
    # 이중 체크: 우리 봇이 주문한 시간 범위 내인지
    key = f"{side}:{symbol}"
    if key in self._last_order_time:
        our_order_time = self._last_order_time[key]
        if (now - our_order_time).total_seconds() > since_seconds * 2:
            print(f"[TRADE_CONFIRM][WARN] recovered fill too old for our order, skipping")
            continue
    print(f"[TRADE_CONFIRM] recovered: uuid={uuid} price={avg_price:,.0f} qty={filled_qty:.8f}")
    return (avg_price, filled_qty, uuid)
```

### 테스트

- DRY RUN에서는 이 함수가 호출되지 않으므로 (`if self.dry_run: return`) 기존 테스트에 영향 없음
- LIVE 전환 전 수동 검증: `trader.get_order(symbol, state="done")` 결과의 `created_at` 형식 확인

---

## P1-A: bare except → except Exception 일괄 변경

### 문제

23곳에서 bare `except:` 사용.
`KeyboardInterrupt`, `SystemExit`까지 삼켜서 봇 종료가 안 될 수 있음.

### 대상 파일 및 행 번호

```
main.py:330
src/cycle/long_cycle.py:363
src/cycle/long_cycle.py:403
src/state/long_position_state.py:288
src/state/long_position_state.py:368
src/state/long_position_state.py:535
src/state/long_position_state.py:548
src/state/short_position_state.py:263
src/state/short_position_state.py:366
src/state/long_rsi_state.py:205
src/strategies/long_track.py:757
src/telegram_command_bot.py:36
src/telegram_command_bot.py:82
src/telegram_command_bot.py:93
src/telegram_command_bot.py:111
src/telegram_command_bot.py:218
src/telegram_command_bot.py:411
src/telegram_command_bot.py:651
src/telegram_command_bot.py:702
src/trader.py:326
```

### 수정 규칙

1. `except:` → `except Exception:` 으로 변경
2. `except: pass` → `except Exception: pass` (동작 변경 없음, 안전성만 개선)
3. 특별히 `except:` 뒤에 로깅이 있는 경우 그대로 유지하되 `Exception` 추가

### 실행 방법 (일괄)

```bash
# 프로젝트 루트에서 실행
find . -name "*.py" -not -path "./.git/*" -exec \
  sed -i 's/except:$/except Exception:/g' {} +
```

**주의**: sed 후 반드시 diff로 확인. `except:` 뒤에 주석이 있는 경우 수동 확인 필요.

### 테스트

- 기존 테스트 전부 통과 확인
- `Ctrl+C`로 봇 종료 정상 동작 확인

---

## P1-B: SHORT 파라미터 튜닝

### 문제

standard 프로파일 기본값이 SHORT 단타에 비해 너무 느슨함:
- TP 5% (알트코인 단타에서 5%까지 안 감)
- Trail 시작 2% → Phase 1.2에서 1%로 조기 활성화는 있지만 아직 부족
- 최대 보유 4시간 (단타치고 너무 김)

### 수정 대상

`.env` 파일 — 섹션 8번 SHORT 청산 조건 주석 해제 + 값 변경

### 수정 내용

```env
# =========================================================
# 8. SHORT 청산 조건 (프로파일 override)
# =========================================================
# standard 프로파일 기본값 대신 아래 값 적용

# 손절 1.5% / 익절 3%
SHORT_SL_PCT=0.015
SHORT_TP_PCT=0.03

# 트레일링: 1.2%에서 시작, 고점 대비 0.8% 하락 시 청산
SHORT_TRAIL_ON_PCT=0.012
SHORT_TRAIL_OFF_PCT=0.008

# 최대 보유 2시간
SHORT_MAX_HOLD_MINUTES=120
```

### 추가: trail_early_pct 조정

Phase 1.2의 `trail_early_pct`가 1.0%인데, `trail_on_pct`를 1.2%로 낮추면
`min(trail_early_pct, trail_on_pct)` = `min(0.01, 0.012)` = 0.01 (1.0%)이 실제 트레일링 시작점.

이대로 두면 **1.0%에서 트레일링 시작, 고점 대비 0.8% 하락 시 청산**.
최소 0.2% 수익 확보. 괜찮은 설정.

만약 더 빠르게 잡고 싶으면:
```env
SHORT_TRAIL_EARLY_PCT=0.008  # 0.8%에서 조기 트레일링
```

### .env.example도 동일하게 업데이트

example 파일의 섹션 8도 같은 값으로 업데이트하여 기본 권장값으로 반영.

### 테스트

- DRY RUN으로 3~5일 관찰
- 트레일링 발동 빈도 로그 확인: `grep "trailing.*activated" logs/`
- 청산 사유 분포 확인: `grep "SHORT_EXIT.*decision=EXIT" logs/`

---

## P1-C: SHORT_SCAN_MAX_VOLATILITY_PCT 조정

### 문제

현재 `SHORT_SCAN_MAX_VOLATILITY_PCT=30`으로 설정.
30%면 사실상 변동성 필터 없는 것과 같음.
급등락 코인에 진입할 위험.

### 수정 내용

```env
# .env
SHORT_SCAN_MAX_VOLATILITY_PCT=10
```

### 근거

- 업비트 알트코인 평균 일일 변동성: 3~8%
- 10% 이상: 극단적 변동성 (펌프앤덤프 위험)
- 10%로 설정하면 정상적인 변동성 코인만 스캔 대상에 포함

---

## P2-A: docker-compose volume 최소화

### 문제

현재 `.:/app`으로 전체 프로젝트 마운트 → `.env` (API 키 포함) 노출.

### 수정 대상

`docker-compose.yml`

### 수정 내용

```yaml
version: '3.8'
services:
  bot:
    image: coinet_bot
    build: .
    container_name: coinet
    network_mode: host
    env_file: .env
    volumes:
      - ./data:/app/data
      - ./logs:/app/logs
    command: >
      bash -lc "mkdir -p /app/logs &&
      while true; do
        python main.py --symbol KRW-BTC 2>&1 | tee -a /app/logs/stdout_$$(date +%Y%m%d).log;
        sleep $${INTERVAL_SEC};
      done"
    logging:
      driver: json-file
      options:
        max-size: "100m"
        max-file: "5"
```

### 주의

이 변경 후에는 코드 수정 시 `docker build`를 다시 해야 함 (이미지 안에 코드가 들어가므로).
개발 중에는 기존 `.:/app` 마운트를 사용하고, 운영 배포 시에만 최소 마운트 적용하는 것도 방법.

---

## P2-B: budget_manager.py 정리

### 문제

`src/budget_manager.py`가 현재 코드에서 사용되지 않음 (dead code).
- `from config import ...` (잘못된 import — `src.config`이어야 함)
- BTC/ETH만 허용하는 로직이 멀티심볼 스캐너와 충돌
- main.py, cycle 모듈 어디에서도 import 없음

### 수정

```bash
# 삭제 또는 deprecated 디렉토리로 이동
mv src/budget_manager.py scripts/deprecated/budget_manager.py
```

향후 재설계할 때 참고용으로 보관.

---

## P2-C: INITIAL_BALANCE vs DRY_RUN_BALANCE 중복 환경변수 정리

### 문제

`.env`에 두 변수가 모두 500000으로 설정되어 있음:
```
INITIAL_BALANCE=500000
DRY_RUN_BALANCE=500000
```

### 수정

코드에서 실제로 어떤 변수를 사용하는지 확인 후 하나로 통일:

```bash
grep -rn "INITIAL_BALANCE\|DRY_RUN_BALANCE" src/ main.py
```

사용되지 않는 쪽을 `.env`에서 제거하고 `.env.example`에 주석으로 설명 추가.

---

## 작업 순서 요약

```
1. [P0-B] short_position_state atomic write (5분)
2. [P0-C] _check_recent_fills 타임존 수정 (15분)
3. [P1-A] bare except 일괄 변경 (15분)
4. [P1-B] SHORT 파라미터 .env 수정 (5분)
5. [P1-C] SHORT_SCAN_MAX_VOLATILITY_PCT .env 수정 (1분)
6. [P0-A] PriceWatcher 구현 (1~2시간)
7. [P2-A] docker-compose volume (5분)
8. [P2-B] budget_manager.py 정리 (1분)
9. [P2-C] 중복 환경변수 정리 (5분)
```

P0-A(PriceWatcher)는 설계/구현 규모가 크므로 P0-B, P0-C, P1 작업 먼저 완료 후 진행.
각 작업마다 별도 커밋. 커밋 메시지 형식: `[AUDIT-{번호}] {설명}`

예시:
```
[AUDIT-P0B] short_position_state atomic write 적용
[AUDIT-P0C] _check_recent_fills 타임존 버그 수정
[AUDIT-P1A] bare except → except Exception 일괄 변경
[AUDIT-P1B] SHORT 청산 파라미터 튜닝
[AUDIT-P1C] SHORT_SCAN_MAX_VOLATILITY 30 → 10
[AUDIT-P0A] PriceWatcher 포지션 감시 스레드 구현
```

---

## 수정 후 검증 체크리스트

- [ ] `python -m pytest tests/` 전체 통과
- [ ] DRY RUN 시작 → 1사이클 정상 완료 확인
- [ ] SHORT 포지션 open → PriceWatcher 로그 확인 (`[PriceWatcher]` 10초 간격)
- [ ] SHORT 포지션 close → 트레일링/손절 정상 동작 확인
- [ ] LONG 포지션 보유 중 기존 동작에 영향 없음 확인
- [ ] `docker build` 성공 확인
- [ ] 텔레그램 알림 정상 수신 확인
