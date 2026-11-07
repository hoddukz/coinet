# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/records/store.py
r"""
기록 저장소 — `archive/log/{거래소}/{종류}/{연}/{월}.jsonl`

## 설계 (2026-11-07, 사용자 결정)

```
archive/log/
  coin/ ops/2026/11.jsonl      돈 관련을 제외한 모든 것
        trades/2026/11.jsonl   돈의 흐름
  kis/  ops/2026/11.jsonl      같은 모듈을 exchange 인자만 바꿔 재사용
        trades/2026/11.jsonl
```

**분류는 둘뿐이다.** `trades`(돈) / `ops`(그 외). 층을 더 만들지 않는다 —
*"4개 층도 제대로 작동하지 않는데 층수만 늘리는 게 의미 없다"*(사용자).

## 왜 월별 파일인가

기존 저장소는 둘 다 과거를 버린다:
- `position_history.json`  `MAX_HISTORY=500` 롤링 (2026-11-07 현재 398건)
- `archive/logs/*.log`     30일 로테이션
- `print()` → docker logs   **컨테이너 재생성 시 소멸** (`.env` 변경마다 재생성한다)

월별 파일은 버리지 않는다. 조회 범위도 좁히기 쉽다.

## 왜 JSONL 인가

append 가 한 줄 단위라 파손되어도 **그 줄만** 잃는다. 장부 손상을 겪은
프로젝트에서 이 성질이 중요하다. 집계는 `read_events()` 나 `jq` 로 한다.

## trades 스키마의 출처

죽어 있던 `coinet.db / trade_logs` 테이블 설계를 재사용한다 — 만들어만 놓고
`insert_trade()` 호출부가 0곳이라 한 번도 쓰이지 않았다. 그 스키마의 핵심은
**JSON 장부에 없는 것**들이다:

| 필드 | 기존 장부에 있나 |
|---|---|
| `side` (BUY/SELL) | ❌ 청산만 기록한다. 매수는 금액만 남는다 |
| `fee` | 매도만 |
| `balance_after` | ❌ |
| `dry_run` | ❌ |

## dry_run 필드

사용자 설계: *"드라이런 스위치 작동 시 라이브모드에서 작동하되,
**드라이런이라는 상태 표시하에** 모든 것을 기록"*. 모드는 **지우는 것이 아니라
기록하는 것**이다. 같은 파일에 쌓이고 필드로 구분한다.

## 계약

- **append-only.** 기존 줄을 고치지 않는다. 정정은 새 줄로 한다
- **쓰기 실패가 거래를 막지 않는다.** 모든 진입점이 예외를 삼키고 False 를 돌려준다
  (북극성: 기록·청산 경로를 막지 않는다)
- 아직 **아무도 읽지 않는다 (섀도 모드).** 기존 장부와 대조해 검증한 뒤 승격한다
"""

import io
import json
import os
from datetime import datetime, timezone, timedelta
from typing import Iterator, Optional

from src.paths.paths import ARCHIVE_DIR

KST = timezone(timedelta(hours=9))

LOG_ROOT = os.path.join(ARCHIVE_DIR, "log")

OPS = "ops"
TRADES = "trades"
_KINDS = (OPS, TRADES)

# 거래소 식별자. 경로의 첫 축이라 KIS 확장 시 이 값만 바꾸면 된다.
COIN = "coin"
KIS = "kis"


def _now() -> datetime:
    return datetime.now(KST)


def resolve_path(exchange: str, kind: str, when: Optional[datetime] = None) -> str:
    """`archive/log/{exchange}/{kind}/{YYYY}/{MM}.jsonl`

    Raises:
        ValueError: kind 가 ops/trades 가 아닐 때. 분류를 늘리려면
            여기서 막히도록 일부러 좁게 뒀다.
    """
    if kind not in _KINDS:
        raise ValueError(f"kind 는 {_KINDS} 중 하나여야 한다 (받은 값: {kind!r})")
    if not exchange or "/" in exchange or "\\" in exchange:
        raise ValueError(f"exchange 가 올바르지 않다: {exchange!r}")
    t = when or _now()
    return os.path.join(LOG_ROOT, exchange, kind, f"{t.year:04d}", f"{t.month:02d}.jsonl")


def _append(path: str, record: dict) -> bool:
    """JSONL 한 줄 추가. 실패해도 예외를 밖으로 내보내지 않는다."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, default=str)
        with io.open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return True
    except Exception as e:
        # 기록 실패가 거래를 막지 않는다. 다만 조용히 넘기지도 않는다.
        print(f"[RECORDS][ERROR] 기록 실패 path={path} error={e}")
        return False


def write_trade(
    *,
    exchange: str,
    side: str,
    symbol: str,
    price: float,
    quantity: float,
    dry_run: bool,
    track: str = "",
    amount: Optional[float] = None,
    fee: Optional[float] = None,
    reason: str = "",
    pnl: Optional[float] = None,
    balance_after: Optional[float] = None,
    entry_price: Optional[float] = None,
    extra: Optional[dict] = None,
    when: Optional[datetime] = None,
) -> bool:
    """체결 1건을 `trades/` 에 남긴다. **매수·매도 양쪽 모두.**

    Args:
        side: "BUY" | "SELL"
        pnl: SELL 에만 있다. BUY 는 None
        balance_after: 체결 직후 잔고. 없으면 None (추정하지 않는다)
    """
    side = str(side).upper()
    if side not in ("BUY", "SELL"):
        print(f"[RECORDS][ERROR] side 는 BUY/SELL 이어야 한다: {side!r}")
        return False

    t = when or _now()
    rec = {
        "ts": t.isoformat(),
        "exchange": exchange,
        "side": side,
        "symbol": symbol,
        "track": track,
        "price": price,
        "quantity": quantity,
        "amount": amount if amount is not None else (price or 0) * (quantity or 0),
        "fee": fee,
        "reason": reason,
        "pnl": pnl,
        "entry_price": entry_price,
        "balance_after": balance_after,
        "dry_run": bool(dry_run),
    }
    if extra:
        rec.update(extra)
    return _append(resolve_path(exchange, TRADES, t), rec)


def write_ops(
    *,
    exchange: str,
    kind: str,
    severity: str,
    source: str,
    message: str,
    detail: Optional[dict] = None,
    dry_run: Optional[bool] = None,
    when: Optional[datetime] = None,
) -> bool:
    """돈이 아닌 사건을 `ops/` 에 남긴다.

    Args:
        kind: 사건 종류. 2026-11-07 실측된 것만 쓴다 —
            INVARIANT_VIOLATION / INVARIANT_CHECK_FAILED / LEDGER_MISMATCH /
            SCHEMA_MISSING / DUPLICATE_RECORD / API_FAILURE /
            ORDER_WRITE_FAILURE / HALT
            (상상해서 늘리지 않는다. 실제로 난 것만 추가한다)
        severity: MINOR | MAJOR | CRITICAL
    """
    t = when or _now()
    rec = {
        "ts": t.isoformat(),
        "exchange": exchange,
        "kind": kind,
        "severity": severity,
        "source": source,
        "message": message,
        "detail": detail or {},
    }
    if dry_run is not None:
        rec["dry_run"] = bool(dry_run)
    return _append(resolve_path(exchange, OPS, t), rec)


def read_events(
    exchange: str, kind: str, when: Optional[datetime] = None
) -> Iterator[dict]:
    """한 달치를 읽는다. 깨진 줄은 **건너뛰되 알린다** (조용히 삼키지 않는다)."""
    path = resolve_path(exchange, kind, when)
    if not os.path.exists(path):
        return
    with io.open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as e:
                print(f"[RECORDS][WARN] 손상된 줄 건너뜀 {path}:{i} error={e}")
