<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/TUNING-SHORT-T0-SYMBOL-COOLDOWN.md -->

# TUNING-SHORT-T0: 심볼별 재진입 쿨다운

## 목적
손절/타임아웃된 심볼에 대해 청산 이유별 쿨다운 적용 → 같은 종목 반복 재진입 방지.
부수 효과: 쿨다운 중인 심볼 AI 배치 분석 제외 → Groq API 호출 절감.

## 배경
- Phase 3 관찰: DOGE timeout → 2.5h → DOGE 재진입 / ONDO trailing_stop → 2.5h → ONDO stop_loss
- 기존 `SHORT_ENTRY_COOLDOWN_MIN=60` 은 전역(global) 하나 — 심볼 구분 없이 60분 대기 후 동일 종목 재진입 가능
- 손절된 종목은 방향이 틀린 것 → 더 긴 차단 필요
- 타임아웃은 방향성 없음 → 중간 차단
- 트레일링 청산은 수익 실현 → 짧은 차단 (재설정 여지 있음)

## 브랜치
```
git checkout -b tuning/short-t0-symbol-cooldown tuning/short-t1-bull-filter
```
(T1 위에서 분기 — T1이 현재 배포 기준)

## 환경변수 추가
```
SHORT_COOLDOWN_SL_MIN=240      # 손절 후 심볼별 재진입 차단 (4시간)
SHORT_COOLDOWN_TIMEOUT_MIN=120  # 타임아웃 후 심볼별 재진입 차단 (2시간)
SHORT_COOLDOWN_TRAIL_MIN=60     # 트레일링 청산 후 심볼별 재진입 차단 (1시간)
```
※ 기존 `SHORT_ENTRY_COOLDOWN_MIN` (전역 글로벌) 은 유지 — 심볼별 쿨다운과 AND 조건

## 구현 범위

### 1. `src/strategies/short_track.py`

**`__init__`에 추가 (line ~124 이후):**
```python
self.cooldown_sl_min = self._parse_int("SHORT_COOLDOWN_SL_MIN", 240)
self.cooldown_timeout_min = self._parse_int("SHORT_COOLDOWN_TIMEOUT_MIN", 120)
self.cooldown_trail_min = self._parse_int("SHORT_COOLDOWN_TRAIL_MIN", 60)
self._symbol_exit_time: dict = {}    # {symbol: datetime}
self._symbol_exit_reason: dict = {}  # {symbol: ExitReason}
```

**`close_position()`에 추가:**
```python
self._symbol_exit_time[closed.symbol] = datetime.now()
self._symbol_exit_reason[closed.symbol] = reason
```

**`should_enter()`의 global cooldown 체크 이후에 추가:**
```python
# 심볼별 쿨다운 체크
if symbol in self._symbol_exit_time:
    exit_reason = self._symbol_exit_reason.get(symbol)
    cooldown = self._get_symbol_cooldown(exit_reason)
    elapsed = (datetime.now() - self._symbol_exit_time[symbol]).total_seconds() / 60
    if elapsed < cooldown:
        remaining = cooldown - elapsed
        print(f"[SHORT_ENTRY][GUARD] symbol_cooldown active: symbol={symbol} reason={exit_reason.value} elapsed={elapsed:.0f}m < {cooldown:.0f}m")
        return False, 0, f"guard_reject: symbol_cooldown remaining={remaining:.0f}m"
```

**`_get_symbol_cooldown()` 헬퍼 추가:**
```python
def _get_symbol_cooldown(self, reason: ExitReason) -> int:
    if reason == ExitReason.STOP_LOSS:
        return self.cooldown_sl_min
    elif reason == ExitReason.TIMEOUT:
        return self.cooldown_timeout_min
    elif reason in (ExitReason.TRAILING_STOP, ExitReason.TAKE_PROFIT, ExitReason.BREAKEVEN):
        return self.cooldown_trail_min
    return self.cooldown_timeout_min  # 기본값
```

### 2. `main.py` — AI 배치 심볼 필터링 (line ~713)

```python
# 쿨다운 중인 심볼 AI 배치 제외
_se = get_short_engine()
_batch_short_symbols = [
    s for s in (short_candidates[:2] if short_candidates else [symbol])
    if not _se.is_symbol_in_cooldown(s)
] or [symbol]
```

**`ShortEngine`에 `is_symbol_in_cooldown()` 추가:**
```python
def is_symbol_in_cooldown(self, symbol: str) -> bool:
    if symbol not in self._symbol_exit_time:
        return False
    cooldown = self._get_symbol_cooldown(self._symbol_exit_reason.get(symbol))
    elapsed = (datetime.now() - self._symbol_exit_time[symbol]).total_seconds() / 60
    return elapsed < cooldown
```

### 3. `coinet.env.master`
- `SHORT_COOLDOWN_SL_MIN=240`
- `SHORT_COOLDOWN_TIMEOUT_MIN=120`
- `SHORT_COOLDOWN_TRAIL_MIN=60`

## 검증 기준
- `grep "symbol_cooldown" logs` → 심볼별 차단 로그 출력
- 손절 후 동일 종목 4시간 내 재진입 없음 확인
- `grep "AI_BATCH" logs` → 쿨다운 심볼 배치 제외 확인
- 에러 0건 (3~5일 DRY_RUN)

## 완료 조건
- [ ] 심볼별 쿨다운 차단 로그 출력
- [ ] 손절/타임아웃 후 동일 종목 즉시 재진입 없음
- [ ] AI 배치에서 쿨다운 심볼 제외 확인
- [ ] 3~5일 DRY_RUN 에러 0건
- [ ] main merge 안 함 (T2 브랜치가 이 위에서 분기)
