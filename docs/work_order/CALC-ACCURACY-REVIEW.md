<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/CALC-ACCURACY-REVIEW.md -->

# 계산 정확성 검토 플랜

## 배경
- 수수료 버그 발견 (2026-05-23): `short/long_position_state.py` pnl 계산에 수수료 미반영
- DRY_RUN 잔고는 수수료 차감 정상, position_history pnl만 빠져있었음
- 코드리뷰로는 잘 안 잡히는 "시스템 간 일관성" 문제 → 별도 계산 정확성 검토 필요

## 수정 완료
- [x] `short_position_state.py` — pnl에 매수+매도 수수료 차감 (`FEE_RATE` env 사용)
- [x] `long_position_state.py` — 동일 수정

## 검토 항목 (중요도 + 오류 가능성 순)

| # | 항목 | 위치 | 핵심 확인 포인트 |
|---|------|------|----------------|
| 1 | **pnl_pct 수수료 미반영** | `short/long_position_state.py` | pnl은 수정됐으나 pnl_pct는 여전히 `(exit-entry)/entry*100` — 수수료 미포함 |
| 2 | **DRY_RUN 잔고 vs pnl 기록 일관성** | `trader.py` ↔ `short/long_position_state.py` | 잔고 차감 로직과 pnl 기록 로직이 같은 수수료율/같은 시점 기준인지 |
| 3 | **trading_stats.json 집계** | `trading_stats.py` | pnl 합산이 position_history 기준인지, 별도 계산인지 |
| 4 | **telegram 통계 승률/PnL** | `telegram_command_bot.py` | pnl=0 무승부 처리, 승률 계산 분모 |
| 5 | **DRY_RUN 매수 잔고 차감** | `trader.py` | 매수 수수료 차감 정확성 |
| 6 | **포지션 수량 계산** | `trader.py`, `order_executor.py` | 수수료 공제 후 실수령 수량 정확성 |

## 진행 상황

### 1번 — pnl_pct 수수료 미반영 ✅ 수정 완료 (2026-05-23)
수정 공식: `pnl_pct = pnl / (entry_price * quantity) * 100` (이미 계산된 pnl에서 유도)

수정 완료 파일:
- [x] `src/state/short_position_state.py` — pnl_pct를 pnl 이후 유도 공식으로 변경
- [x] `src/state/long_position_state.py` — 동일
- [x] `src/state/multi_positions.py` — fee_rate/fees 추가 + pnl/pnl_pct 모두 수정
- [x] `src/order_executor.py` — fee_rate/fees 추가 + pnl/pnl_pct 수정 + os import 추가
- [x] `src/trading_stats.py` — pnl_pct를 pnl 기반 유도 공식으로 변경

### 2번 — DRY_RUN 잔고 vs pnl 일관성 ✅ 수정 완료 (2026-05-23)
- 잔고 vs pnl 오차: fee_rate² 수준 (0.0000025%) → 치명적 버그 없음
- [x] `trader.py:89` — `self.fee_rate = float(os.getenv("FEE_RATE", "0.0005"))` 로 통일

### 3번 — trading_stats.json 집계 부분 수정 완료 (2026-05-23)
- [x] `trading_stats.py:209` — pnl_pct 수수료 미반영 → pnl 기반 유도 공식으로 수정 (1번에서 함께 처리)
- [x] `trading_stats.py:232` — `open_buy_costs` fallback `entry_price * quantity * (1 + fee_rate)` 로 수정
- [ ] `short_daily_stats` 재시작 시 소실 — 파일 저장 안 됨 (중간, 별도 작업 필요)
- [ ] 자정 이후 미청산 포지션 이월 처리 불완전 (중간, 별도 작업 필요)
- [ ] `is_trading_allowed()` 한도 체크 `<=` 사용 (낮음, 별도 작업 필요)

### 4번 — 텔레그램 통계 승률/PnL ✅ 수정 완료 (2026-05-23)
- [x] `telegram_command_bot.py:877` — `wins / (wins + losses)` → `stats['win_rate'] * 100` 으로 단일 소스 통일
- [x] `multi_positions.py:330` — pnl 수수료 미차감 (1번에서 함께 처리)

### 5번 — DRY_RUN 매수 잔고 차감 ✅ 수정 완료 (2026-05-23)
- [x] 음수 잔고 가드 추가 — `_dry_run_balance < amount` 시 `success=False` 반환
- [x] SLIPPAGE 환경변수 반영 — `buy_price = current_price * (1 + SLIPPAGE)` (기본 0.0, 미설정 시 동일 동작)
- [x] `INITIAL_BALANCE` 파싱 `try/except` 추가 — 실패 시 500,000원 기본값으로 기동

### 6번 — 포지션 수량 계산 ✅ 수정 완료 (2026-05-23)
- [x] `trader.py` DRY_RUN 수량 계산 `(amount - fee) / price` → `amount / price` 로 변경
  - 잔고 차감(`amount` 전액)과 수량 계산 기준 일치
  - SLIPPAGE 반영된 `buy_price` 사용으로 LIVE 체결 환경 근사
