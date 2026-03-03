<!-- Tag: docs -->
<!-- Path: docs/work_order/P3-LONG-DCA-TP.md -->

# P3-LONG-DCA-TP: LONG 분할매수(DCA) + 분할익절(Scaled TP) 설계문서

> **상태**: 설계 단계 (코드 변경 없음)
> **작성일**: 2026-03-03
> **대상 파일**: `src/strategies/long_track.py`
> **목적**: 년 단위 보유 전략에서 평단가를 낮추고, 수익 구간별 분할 청산으로 리스크 관리

---

## 1. 현재 DCA 파라미터 분석

### 1.1 기존 구현 (long_track.py:162-169)

```python
LONG_DCA_ENABLED = false          # 비활성 상태
LONG_DCA_TRANCHES = 3             # 3분할
LONG_DCA_RATIO_1 = 0.4            # 1차: 40%
LONG_DCA_RATIO_2 = 0.3            # 2차: 30%
LONG_DCA_RATIO_3 = 0.3            # 3차: 30%
LONG_DCA_DROP_PCT_2 = 0.02        # 2차 트리거: -2%
LONG_DCA_DROP_PCT_3 = 0.04        # 3차 트리거: -4%
```

### 1.2 기존 구현의 문제점

| 항목 | 현재 | 문제 |
|------|------|------|
| 트리거 간격 | -2% / -4% | BTC 일일 변동성(~3-5%) 대비 너무 좁음. 하루 만에 3트랜치 모두 소진 가능 |
| 비율 구조 | 40/30/30 | 초기 비중이 높아 평단 개선 효과 제한적 |
| 트랜치 수 | 3개 고정 | 년 단위 보유에는 부족 (큰 하락장에서 추가 매수 불가) |
| 재사용 | 1회성 | 트랜치 소진 후 추가 하락에 대응 불가 |
| 평단 재계산 | 미구현 | DCA 매수 후 평단가 업데이트 로직 없음 (evaluate_exit의 entry_price 불변) |

### 1.3 개선 방향

**년 단위 보유에 적합한 DCA 파라미터:**

```
트리거 간격을 넓혀서 진정한 하락 구간에서만 추가 매수
→ -5% / -10% / -15% / -20% (4트랜치)
```

---

## 2. DCA 개선안

### 2.1 새 파라미터

```env
# DCA 기본
LONG_DCA_ENABLED=true
LONG_DCA_TRANCHES=4

# 트랜치별 비율 (LONG_ORDER_KRW 기준)
LONG_DCA_RATIO_1=0.25             # 최초 진입: 25%
LONG_DCA_RATIO_2=0.25             # 2차: 25%
LONG_DCA_RATIO_3=0.25             # 3차: 25%
LONG_DCA_RATIO_4=0.25             # 4차: 25%

# 트리거 (진입가 대비 하락률)
LONG_DCA_DROP_PCT_2=0.05          # -5%
LONG_DCA_DROP_PCT_3=0.10          # -10%
LONG_DCA_DROP_PCT_4=0.20          # -20%
```

### 2.2 시나리오 예시

BTC 진입가 100,000,000원, LONG_ORDER_KRW=4,000,000원:

| 트랜치 | 트리거 가격 | 매수금액 | 매수량(BTC) | 누적 투자 | 누적 수량 | 평단가 |
|--------|------------|---------|------------|----------|----------|--------|
| 1차 | 100,000,000 (진입) | 1,000,000 | 0.01000 | 1,000,000 | 0.01000 | 100,000,000 |
| 2차 | 95,000,000 (-5%) | 1,000,000 | 0.01053 | 2,000,000 | 0.02053 | 97,419,873 |
| 3차 | 90,000,000 (-10%) | 1,000,000 | 0.01111 | 3,000,000 | 0.03164 | 94,816,688 |
| 4차 | 80,000,000 (-20%) | 1,000,000 | 0.01250 | 4,000,000 | 0.04414 | 90,618,940 |

> 20% 하락 시 평단가 ~90.6M (진입가 대비 -9.4% 개선)

### 2.3 코드 변경 포인트

1. **`__init__`**: `dca_ratio_4`, `dca_drop_pct_4` 환경변수 추가
2. **`evaluate_dca()`**: `drop_thresholds` dict에 4번째 트랜치 추가
3. **`get_dca_tranche_amount()`**: ratios 리스트에 4번째 비율 추가

---

## 3. Scaled TP (분할익절) 설계

### 3.1 개념

현재 TP는 전량 매도 (LONG_TP_PCT=0.20 도달 시 100% 청산).
분할익절은 수익 구간별로 일부만 매도하여 수익 실현 + 추가 상승 여력 확보.

### 3.2 파라미터

```env
# Scaled TP 활성화
LONG_SCALED_TP_ENABLED=false

# 구간별 설정 (수익률 → 매도 비율)
LONG_TP_LEVEL_1=0.10              # +10% 도달 시
LONG_TP_SELL_1=0.30               # 보유량의 30% 매도

LONG_TP_LEVEL_2=0.15              # +15% 도달 시
LONG_TP_SELL_2=0.30               # 보유량의 30% 매도

LONG_TP_LEVEL_3=0.20              # +20% 도달 시
LONG_TP_SELL_3=0.40               # 잔여 전량 매도 (= 원래 수량의 40%)
```

### 3.3 시나리오 예시

BTC 진입가 100,000,000원, 보유량 0.04 BTC:

| 구간 | 트리거 가격 | 매도 비율 | 매도량 | 잔여량 | 실현 수익(원) |
|------|------------|----------|--------|--------|-------------|
| 1차 | 110,000,000 (+10%) | 30% | 0.012 | 0.028 | +120,000 |
| 2차 | 115,000,000 (+15%) | 30% | 0.012 | 0.016 | +180,000 |
| 3차 | 120,000,000 (+20%) | 잔여 전량 | 0.016 | 0 | +320,000 |

> **참고**: 마지막 구간(3차)은 `LONG_TP_SELL_3` 값과 무관하게 잔여 수량 전부 매도.
> 코드: `if level_num == len(self.tp_levels): sell_qty = quantity`
>
> 총 실현 수익: ~620,000원 (전량 +20% 매도 시 800,000원 대비 77.5%)
> 단, 3차 전에 하락 반전 시 1~2차 수익 확보 완료

### 3.4 상태 관리

분할익절 진행 상황을 `long_position_state`에 저장:

```json
{
  "symbol": "KRW-BTC",
  "entry_price": 100000000,
  "quantity": 0.028,
  "scaled_tp": {
    "levels_hit": [1],
    "original_quantity": 0.04,
    "total_sold_quantity": 0.012,
    "total_realized_pnl": 120000
  }
}
```

### 3.5 evaluate_exit() 수정 방향

현재 우선순위: `FORCE_EXIT > SL > MaxHold > Trail > SIGNAL(AI) > TP`

변경 후: `FORCE_EXIT > SL > MaxHold > Trail > SIGNAL(AI) > **Scaled_TP** > TP`

```python
# evaluate_exit() 내 6번 TP 직전에 삽입

# 5.5. Scaled TP (분할익절)
if self.scaled_tp_enabled:
    tp_result = self._evaluate_scaled_tp(
        symbol, current_price, profit_pct, quantity, state
    )
    if tp_result:
        return tp_result

# 6. TP (전량 익절) - Scaled TP 비활성 시 또는 마지막 구간
```

### 3.6 신규 메서드: `_evaluate_scaled_tp()`

```python
def _evaluate_scaled_tp(self, symbol, current_price, profit_pct, quantity, state):
    """분할익절 평가"""
    scaled_tp = state.get("scaled_tp", {})
    levels_hit = scaled_tp.get("levels_hit", [])

    for level_num, (tp_pct, sell_ratio) in enumerate(self.tp_levels, 1):
        if level_num in levels_hit:
            continue  # 이미 체결된 구간
        if profit_pct >= tp_pct:
            sell_qty = quantity * sell_ratio
            # 마지막 구간이면 잔여 전량
            if level_num == len(self.tp_levels):
                sell_qty = quantity

            return LongExitDecision(
                action=LongExitAction.SELL,
                reason=LongExitReason.TP,
                reason_str=f"scaled_tp_level_{level_num} ({profit_pct*100:.2f}% >= {tp_pct*100:.1f}%)",
                symbol=symbol,
                quantity=sell_qty,  # 전량이 아닌 분할 수량
                entry_price=state.get("entry_price", 0),
                current_price=current_price,
                profit_pct=profit_pct,
            )
        break  # 순서대로 체크, 미도달 시 중단

    return None
```

---

## 4. 평단 재계산 로직

### 4.1 현재 문제

DCA로 추가 매수 시 `entry_price`가 업데이트되지 않음.
→ 수익률 계산, TP/SL 트리거가 원래 진입가 기준으로 작동 (부정확)

### 4.2 가중평균 공식

```
새 평단가 = (기존_투자금 + 추가_매수금) / (기존_수량 + 추가_수량)
```

```python
# DCA 매수 체결 후 호출
def recalculate_avg_price(state, buy_price, buy_quantity):
    old_qty = state["quantity"]
    old_invested = state["entry_price"] * old_qty
    new_invested = buy_price * buy_quantity
    new_qty = old_qty + buy_quantity

    new_avg = (old_invested + new_invested) / new_qty

    state["entry_price"] = new_avg
    state["quantity"] = new_qty
    # dca.tranche_filled += 1
```

### 4.3 구현 위치

`src/order_executor.py`의 LONG BUY 체결 처리 부분에서:
1. DCA 매수인지 확인 (`LongDecision.reason`에 "DCA tranche" 포함)
2. 기존 포지션 로드
3. 평단 재계산
4. 포지션 상태 업데이트

---

## 5. 환경변수 추가 목록

### 5.1 DCA 추가분

| 변수명 | 기본값 | 설명 |
|--------|-------|------|
| `LONG_DCA_RATIO_4` | `0.25` | 4차 트랜치 비율 |
| `LONG_DCA_DROP_PCT_4` | `0.20` | 4차 트리거 하락률 |

### 5.2 Scaled TP 신규

| 변수명 | 기본값 | 설명 |
|--------|-------|------|
| `LONG_SCALED_TP_ENABLED` | `false` | 분할익절 활성화 |
| `LONG_TP_LEVEL_1` | `0.10` | 1차 익절 수익률 |
| `LONG_TP_SELL_1` | `0.30` | 1차 매도 비율 |
| `LONG_TP_LEVEL_2` | `0.15` | 2차 익절 수익률 |
| `LONG_TP_SELL_2` | `0.30` | 2차 매도 비율 |
| `LONG_TP_LEVEL_3` | `0.20` | 3차 익절 수익률 |
| `LONG_TP_SELL_3` | `0.40` | 3차 매도 비율 (마지막 구간: 코드에서 잔여 전량 매도로 처리, 값은 무시됨) |

### 5.3 .env 예시

```env
# ===== LONG DCA (분할매수) =====
LONG_DCA_ENABLED=true
LONG_DCA_TRANCHES=4
LONG_DCA_RATIO_1=0.25
LONG_DCA_RATIO_2=0.25
LONG_DCA_RATIO_3=0.25
LONG_DCA_RATIO_4=0.25
LONG_DCA_DROP_PCT_2=0.05
LONG_DCA_DROP_PCT_3=0.10
LONG_DCA_DROP_PCT_4=0.20

# ===== LONG Scaled TP (분할익절) =====
LONG_SCALED_TP_ENABLED=true
LONG_TP_LEVEL_1=0.10
LONG_TP_SELL_1=0.30
LONG_TP_LEVEL_2=0.15
LONG_TP_SELL_2=0.30
LONG_TP_LEVEL_3=0.20
LONG_TP_SELL_3=0.40
```

---

## 6. 구현 체크리스트 (코드 작업 시)

- [ ] `long_track.py __init__`: RATIO_4, DROP_PCT_4, Scaled TP 환경변수 파싱
- [ ] `long_track.py evaluate_dca()`: 4트랜치 지원
- [ ] `long_track.py _evaluate_scaled_tp()`: 신규 메서드
- [ ] `long_track.py evaluate_exit()`: Scaled TP 우선순위 삽입
- [ ] `long_position_state.py`: `scaled_tp` 필드 추가, `record_scaled_tp_hit()` 메서드
- [ ] `order_executor.py`: DCA 매수 체결 후 평단 재계산
- [ ] `position_history.json`: 분할 매도 레코드 기록 방식 결정
- [ ] `.env.example`: 신규 환경변수 추가
- [ ] 단위 테스트: DCA 4트랜치, Scaled TP 3구간, 평단 재계산
