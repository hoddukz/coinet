# Tag: core (손익 계산 단일 진입점 — X-08 수정)
# Path: /Users/hodduk/Documents/git/coinet/src/trading/pnl.py

r"""
거래 손익(pnl) 계산 — **단일 진입점**

## 왜 이 모듈이 필요한가
2026-10-03 기계 대조에서 pnl 계산이 **6가지 수식**으로 흩어져 있는 것이 드러났다:

| 위치 | 수식 | 수수료 |
|---|---|---|
| `trading_stats.py:249` | `(exit-entry)*qty - sell_fee` | **매도만** ❌ |
| `order_executor.py:327` | `(exit-entry)*qty - (entry+exit)*qty*rate` | 양방향 ✅ |
| `order_executor.py:332` | `(exit-entry)*qty` | **없음** ❌ |
| `order_executor.py:500` | `(exit-entry)*qty` | **없음** ❌ |
| `order_executor.py:519` | `(exit-entry)*qty` | **없음** ❌ |
| `multi_positions`/`long_state`/`short_state` | `(exit-entry)*qty - (entry+exit)*qty*rate` | 양방향 ✅ |

같은 거래의 손익이 **파일마다 달랐다.** 실측(KRW-ONDO):
```
position_history  pnl = -4.00     (양방향 반영)
all_trades        pnl = +50.39    (매도만 반영)  ← 같은 거래다
```
→ 장부가 **매수 수수료만큼 수익을 과대계상**했다. 거래당 약 0.05%씩 누적.

## 어느 쪽이 맞는가 — 현금 흐름으로 확정
```
시작      500,000
매수      -100,000   (코인 99,950 + 수수료 50)
+5% 매도  +104,895   (104,947.5 - 수수료 52.47)
─────────────────
실제 손익   +4,895

양방향:  4,997.5 - 50 - 52.47 = +4,895.03  ✅
매도만:  4,997.5 - 52.47      = +4,945     ❌ (50원 과대)
```
**매수·매도 수수료를 모두 차감하는 것이 정확하다.**

## 이 모듈의 계약
- pnl을 계산하는 곳은 **여기 하나뿐이다.** 다른 파일은 호출만 한다
- 장부(`trading_stats`)와 히스토리(`position_history`)가 **같은 값**을 쓴다
  → 한쪽만 반영되거나 두 값이 어긋나는 일이 구조적으로 불가능해진다
- 실제 수수료(`sell_fee`)가 있으면 그것을 쓰고, 없으면 `FEE_RATE`로 추정한다
"""

import os
from typing import Optional

DEFAULT_FEE_RATE = 0.0005


def _fee_rate(override: Optional[float] = None) -> float:
    if override is not None:
        return override
    try:
        return float(os.getenv("FEE_RATE", str(DEFAULT_FEE_RATE)))
    except ValueError:
        return DEFAULT_FEE_RATE


def compute_fees(
    entry_price: float,
    exit_price: float,
    quantity: float,
    buy_fee: Optional[float] = None,
    sell_fee: Optional[float] = None,
    fee_rate: Optional[float] = None,
) -> float:
    """왕복 수수료 합계.

    실제 체결 수수료가 주어지면 그것을 쓰고, 없으면 `fee_rate`로 추정한다.
    매수 수수료는 보통 체결 시점에만 알 수 있고 포지션 상태에 보관되지 않아
    추정에 의존한다 — 그 한계를 숨기지 않고 여기에 적는다.
    """
    if entry_price <= 0 or exit_price <= 0 or quantity <= 0:
        return 0.0
    rate = _fee_rate(fee_rate)
    bf = buy_fee if buy_fee is not None else entry_price * quantity * rate
    sf = sell_fee if sell_fee is not None else exit_price * quantity * rate
    return bf + sf


def compute_pnl(
    entry_price: float,
    exit_price: float,
    quantity: float,
    buy_fee: Optional[float] = None,
    sell_fee: Optional[float] = None,
    fee_rate: Optional[float] = None,
) -> float:
    """거래 손익(원). **왕복 수수료를 차감한다.**

    유효하지 않은 입력(가격·수량 ≤ 0)이면 0을 돌려준다 —
    예외를 던지면 청산 경로가 끊겨 포지션이 갇힐 수 있다(북극성 1순위).
    """
    if entry_price <= 0 or exit_price <= 0 or quantity <= 0:
        return 0.0
    gross = (exit_price - entry_price) * quantity
    return gross - compute_fees(
        entry_price, exit_price, quantity, buy_fee, sell_fee, fee_rate
    )


def compute_pnl_pct(
    entry_price: float,
    exit_price: float,
    quantity: float,
    buy_fee: Optional[float] = None,
    sell_fee: Optional[float] = None,
    fee_rate: Optional[float] = None,
) -> float:
    """손익률 (비율. 0.05 = +5%). 분모는 **매수 원가**(entry × qty)."""
    cost = entry_price * quantity
    if cost <= 0:
        return 0.0
    return compute_pnl(
        entry_price, exit_price, quantity, buy_fee, sell_fee, fee_rate
    ) / cost
