# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/position_history.py
"""
P1-608: 포지션 히스토리 관리

CLOSED된 포지션 레코드를 누적 저장하여 매매 이력을 추적한다.
최근 500건 롤링 정책으로 파일 크기를 제한한다.

파일: archive/db/position_history.json

## 스키마 계약 (2026-11-07 추가 — HISTORY-SCHEMA-R01)

### 왜 필요한가
기록 지점이 **4곳**이고 각자 손으로 dict를 조립했다. 스키마 정의도, 검증도,
테스트도 없었다. `append_history()`는 받은 dict를 그대로 append했다.
→ 필드를 빼먹어도 **아무것도 알려주지 않았다.** 같은 뿌리로 4회 재발했다
   (2026-07-04 / 07-17 / 08-23 / 11-07).

실측된 분산 (2026-11-07):

| 기록 지점 | 필드 수 | 공통 외 추가 |
|---|---|---|
| `short_position_state.py:315` | 16 | mfe_pct·highest_price·entry_rsi·entry_rsi_slope·target_tp_pct |
| `multi_positions.py:358` (LONG 운영) | 13 | allocation_pct·used_reserve |
| `long_position_state.py:310` | 11 | 없음 |
| `order_executor.py:487` (부분청산) | 12 | partial |

**결과**: LONG 20건 전부에 `mfe_pct`·`highest_price`가 없어, S3 전진 검증의
핵심("꼬리가 자라는가")을 측정할 수 없었다. `highest_price`는 런타임에는
존재했다(`multi_positions.py:46,73,372` 트레일링용) — **기록만 누락.**

### 계약
- `REQUIRED_FIELDS`: 4곳 전부가 반드시 넣는다
- `ANALYSIS_FIELDS`: 꼬리·성과 분석에 필요. **트랙 무관하게** 넣는다
- 검증은 **경고만 한다. 절대 거부하지 않는다** — 기록이 끊기면 장부가 더 나빠진다
  (북극성: 청산·기록 경로를 막지 않는다)
- `NO_EXIT_DATA_REASONS`: 체결 없이 정리된 레코드는 청산가·손익이 없는 것이 정상

### 한계 (해결 안 됨)
- 여전히 4곳이 각자 dict를 조립한다. **누락을 조용히 넘기지 않게** 만든 것뿐이다.
  책임 단일화(Phase 3, 2,081줄)는 미실행 — `docs/STATUS.md` "⛔ Phase 3" 참조
- `MAX_HISTORY=500` 롤링이라 과거 기록은 **영구 탈락**한다 (2026-11-07 현재 398건)
"""

import json
import os
from datetime import datetime
from typing import List, Optional

from src.paths import get_db_path

# 히스토리 파일 경로 (archive/db/position_history.json)
HISTORY_FILE = get_db_path("position_history.json")

# 롤링 상한
# ⚠️ 상한을 넘으면 오래된 레코드가 영구 탈락한다. 장부 용도로는 한계다 (백로그)
MAX_HISTORY = 500

# ── 스키마 계약 ────────────────────────────────────────────────
# 기록 지점 4곳이 공통으로 넣는 필드. 하나라도 빠지면 경고한다.
REQUIRED_FIELDS = (
    "track",
    "symbol",
    "entry_price",
    "exit_price",
    "quantity",
    "entry_time",
    "exit_time",
    "exit_reason",
    "pnl",
    "pnl_pct",
    "entry_reason",
)

# 성과·꼬리 분석에 필요한 필드. 트랙에 무관하게 넣는다.
# SHORT에만 있고 LONG에 없어서 5개월간 LONG의 꼬리를 못 쟀다 (2026-11-07 발견).
ANALYSIS_FIELDS = (
    "highest_price",
    "mfe_pct",
)

# 트랙·경로별로 있을 수 있는 필드. 없어도 경고하지 않는다.
KNOWN_OPTIONAL_FIELDS = (
    "entry_rsi",
    "target_tp_pct",
    "entry_ai_confidence",
    "entry_volatility_pct",
    "allocation_pct",
    "used_reserve",
    "partial",
)

# 체결 없이 정리된 레코드 — 청산가·손익·고점이 없는 것이 정상이다.
# 예: reconcile로 포지션이 지워진 경우 (실제 매도가 아니다)
NO_EXIT_DATA_REASONS = frozenset({
    "reconcile_cleared",
})

# 위 사유일 때 요구하지 않는 필드
_EXIT_DEPENDENT_FIELDS = frozenset({
    "exit_price", "pnl", "pnl_pct", "highest_price", "mfe_pct",
})


# 유령 레코드 접두사 — 실제 체결이 아닌 "정리·동기화" 기록
#
# ⚠️ `src/monitoring/invariants.py:GHOST_PREFIXES`와 **같은 값을 유지해야 한다.**
#    감시기(invariants)는 의도적으로 src 의존성이 없다(파일을 직접 읽는다). 감시기가
#    감시 대상을 import하면 그 독립성이 깨지므로, 값을 복제하고 **테스트로 고정**한다
#    (`tests/test_history_schema.py::test_ghost_prefixes_stay_in_sync`).
GHOST_EXIT_PREFIXES = ("closed_", "reconcile_")


def has_final_close_record(symbol: Optional[str], entry_time: Optional[str]) -> bool:
    """이 포지션의 **최종 청산** 기록이 이미 히스토리에 있는가.

    ## 왜 필요한가 (2026-11-07)
    멀티 계통(`multi_positions.reconcile_all`)이 단일 계통과 동기화되지 않아,
    **이미 정상 청산된 포지션을 "거래소에서 사라졌다"고 보고 또 기록**했다.
    실측: KRW-ETH 2026-09-17T09:16:34 한 포지션에 레코드 3개
      partial     take_profit_1  +2278  (정상)
      long_single ai_signal      +4646  (정상)
      multi       reconcile_cleared +0  ← 이미 청산된 것을 또

    ## 왜 "최종" 청산만 세는가
    `(symbol, entry_time)` 일치만으로 건너뛰면 **부분청산 기록이 진짜 유실을 가린다**:
    TP1 부분청산이 기록된 뒤 남은 수량이 외부에서 매도되면, 그것은 기록해야 할
    실제 사건인데 "이미 기록됐다"고 판단해 놓친다. 그래서:
      - `partial=True` 레코드는 **최종 청산으로 세지 않는다**
      - 과거 유령 레코드도 세지 않는다 (유령이 유령을 승인하는 것을 막는다)

    Returns:
        True면 이미 최종 청산이 기록돼 있다 → reconcile은 **기록을 건너뛴다**
        (포지션 정리 자체는 계속한다. 정리를 막으면 상태가 꼬인다)
    """
    if not symbol or not entry_time:
        return False

    key = str(entry_time)[:19]
    try:
        records = load_history(limit=0)
    except Exception as e:
        # 조회 실패 시 False — 기록하는 쪽으로 기운다.
        # 중복 1건이 누락 1건보다 복구하기 쉽다 (중복은 지울 수 있고, 누락은 못 만든다)
        print(f"[POSITION_HISTORY] has_final_close_record 조회 실패 error={e} → False")
        return False

    for r in records:
        if not isinstance(r, dict):
            continue
        if r.get("symbol") != symbol:
            continue
        if str(r.get("entry_time") or "")[:19] != key:
            continue
        if r.get("partial"):
            continue
        if str(r.get("exit_reason") or "").startswith(GHOST_EXIT_PREFIXES):
            continue
        return True
    return False


def build_history_record(
    *,
    track: str,
    symbol: Optional[str],
    entry_price: float,
    exit_price: float,
    quantity: float,
    entry_time: str,
    exit_reason: str,
    pnl: float,
    pnl_pct: Optional[float] = None,
    entry_reason: str = "",
    highest_price: Optional[float] = None,
    meta: Optional[dict] = None,
    extras: Optional[dict] = None,
) -> dict:
    """히스토리 레코드를 조립한다 — **기록 dict를 만드는 곳은 여기 하나뿐이다.**

    ## 왜 이 함수가 있는가 (2026-11-07)
    기록 지점 4곳이 각자 손으로 dict를 조립했다(합계 71줄). 그래서 SHORT에
    분석 필드 5개를 추가할 때 LONG에는 안 들어갔고, 5개월간 아무도 몰랐다.
    `pnl.py`가 **손익 계산**을 1곳으로 모은 것과 같은 이유로, 이 함수가
    **기록 조립**을 1곳으로 모은다.

    호출부는 값만 넘긴다. 아래는 이 함수가 책임진다:
      - `exit_time` 생성 (4곳에 복사돼 있던 `datetime.now().isoformat()`)
      - `pnl_pct` 계산 (넘기지 않으면 `pnl / (entry×qty) × 100`)
      - `mfe_pct` 계산 (`highest_price` 기준)
      - `meta` → `entry_rsi` · `target_tp_pct` · `entry_ai_confidence` · `entry_volatility_pct`
      - 반올림 자리수 통일 (pnl 0자리 / 비율 4자리)

    Args:
        extras: 경로별 추가 필드 (`allocation_pct`·`used_reserve`·`partial`).
            `KNOWN_OPTIONAL_FIELDS` 밖의 키는 경고하되 **버리지 않는다.**
        meta: 진입 시 메타데이터. 없으면 해당 필드는 None으로 남는다.

    Returns:
        계약(`REQUIRED_FIELDS` + `ANALYSIS_FIELDS`)을 **항상** 충족하는 dict.
    """
    _entry = entry_price or 0
    _qty = quantity or 0

    if pnl_pct is None:
        pnl_pct = (pnl / (_entry * _qty) * 100) if (_entry > 0 and _qty > 0) else 0

    _high = highest_price or _entry
    _mfe = ((_high - _entry) / _entry * 100) if _entry > 0 else 0

    _meta = meta or {}

    record = {
        "track": track,
        "symbol": symbol,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "quantity": quantity,
        "entry_time": entry_time or "",
        "exit_time": datetime.now().isoformat(),
        "exit_reason": exit_reason,
        # 2026-11-07: 반올림하지 않는다.
        # all_trades 는 원값을 저장하는데 여기서만 round(pnl,0) 하면 건당 ±0.5원이
        # 어긋나고, 226건이면 최대 ±113원 잡음이 된다 — 불변식 C가 합계를 대조하므로
        # 작은 실제 괴리가 그 잡음에 묻힌다. 표시용 반올림은 출력 시점에 한다.
        "pnl": pnl,
        "pnl_pct": round(pnl_pct, 4),
        "entry_reason": entry_reason or "",
        # ANALYSIS_FIELDS — 트랙 무관하게 항상 넣는다
        "highest_price": _high,
        "mfe_pct": round(_mfe, 4),
        # 진입 메타 (없으면 None)
        # 2026-11-07: meta 와 기록 필드를 맞췄다.
        #   entry_rsi_slope 제거 — short_cycle 이 None 을 하드코딩했고(378건 전부 빈 값)
        #     읽는 곳도 0곳이었다. 필요해지면 여기 한 줄 + 수집부만 고치면 된다
        #   ai_confidence·volatility_pct 추가 — entry_meta 가 모으는데 여기서
        #     안 꺼내 **수집해놓고 버리고 있었다**
        "entry_rsi": _meta.get("rsi"),
        "target_tp_pct": _meta.get("expected_gain_pct"),
        "entry_ai_confidence": _meta.get("ai_confidence"),
        "entry_volatility_pct": _meta.get("volatility_pct"),
    }

    if extras:
        _unknown = [k for k in extras if k not in KNOWN_OPTIONAL_FIELDS]
        if _unknown:
            print(
                f"[POSITION_HISTORY][SCHEMA] 미등록 extras 키 {_unknown} "
                f"track={track} symbol={symbol} — 기록은 하되 "
                f"KNOWN_OPTIONAL_FIELDS에 등록하라"
            )
        record.update(extras)

    return record


def validate_history_record(record: dict) -> List[str]:
    """레코드가 스키마 계약을 지키는지 검사한다.

    Returns:
        빠진 필드 이름 리스트. 계약을 지켰으면 빈 리스트.

    **이 함수는 판정만 한다.** 거부·예외는 호출부(`append_history`)가 하지 않는다 —
    기록을 막으면 장부가 더 나빠지기 때문이다.
    """
    if not isinstance(record, dict):
        return ["<record_is_not_dict>"]

    exempt = (
        _EXIT_DEPENDENT_FIELDS
        if str(record.get("exit_reason") or "") in NO_EXIT_DATA_REASONS
        else frozenset()
    )

    missing = [
        f for f in REQUIRED_FIELDS + ANALYSIS_FIELDS
        if f not in record and f not in exempt
    ]
    return missing


def _ensure_data_dir():
    """db 디렉토리 존재 확인 (paths.py에서 자동 생성)"""
    pass  # get_db_path()에서 디렉토리 생성됨


def load_history(limit: int = MAX_HISTORY) -> List[dict]:
    """
    히스토리 로드 (최근 N건)

    Args:
        limit: 최대 로드 건수

    Returns:
        list: 히스토리 레코드 리스트 (최신이 마지막)
    """
    try:
        if not os.path.exists(HISTORY_FILE):
            return []

        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        records = data.get("records", [])
        if limit > 0 and len(records) > limit:
            records = records[-limit:]
        return records

    except json.JSONDecodeError as e:
        print(f"[POSITION_HISTORY] load failed reason=corrupt_json error={e}")
        return []
    except Exception as e:
        print(f"[POSITION_HISTORY] load failed reason=exception error={e}")
        return []


def append_history(record: dict) -> bool:
    """
    CLOSED 레코드를 히스토리에 추가

    Args:
        record: 히스토리 레코드.
            필수: `REQUIRED_FIELDS` (11개) + `ANALYSIS_FIELDS` (2개)
            선택: `KNOWN_OPTIONAL_FIELDS`
            정본 목록은 이 모듈 상단 상수다 — **docstring에 다시 적지 않는다.**
            (이전 docstring이 9필드만 적어놔 실제 13~16필드와 어긋나 있었다)

    Returns:
        bool: 성공 여부

    스키마 위반 시 **경고만 남기고 기록은 계속한다.** 거부하지 않는 이유는
    기록이 끊기면 장부가 더 나빠지기 때문이다 (북극성: 기록·청산 경로를 막지 않는다).
    """
    try:
        _ensure_data_dir()

        # 스키마 계약 검사 — 경고만, 거부하지 않는다
        _missing = validate_history_record(record)
        if _missing:
            _schema_msg = (
                f"track={record.get('track')} symbol={record.get('symbol')} "
                f"reason={record.get('exit_reason')} missing={','.join(_missing)}"
            )
            print(f"[POSITION_HISTORY][SCHEMA] 필드 누락 {_schema_msg} — 기록은 계속한다")
            # 2026-11-07: error.log 연결. print만 하면 trading.log에 묻힌다
            try:
                from src.utils.logger import get_logger
                get_logger().log_critical("기록 스키마", "필드 누락", _schema_msg)
            except Exception:
                pass  # 로깅 실패가 기록을 막지 않는다

        # 기존 히스토리 로드
        records = load_history(limit=0)  # 전체 로드

        # 레코드 추가
        records.append(record)

        # 롤링: MAX_HISTORY 초과 시 오래된 것 탈락
        if len(records) > MAX_HISTORY:
            records = records[-MAX_HISTORY:]

        # 저장
        data = {
            "version": 1,
            "count": len(records),
            "last_update": datetime.now().isoformat(),
            "records": records,
        }

        # 원자적 쓰기 시도
        try:
            from src.utils.state_utils import atomic_write_json
            if not atomic_write_json(HISTORY_FILE, data):
                raise Exception("atomic_write_json failed")
        except ImportError:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        print(f"[POSITION_HISTORY] append track={record.get('track')} symbol={record.get('symbol')} reason={record.get('exit_reason')} total={len(records)}")
        return True

    except Exception as e:
        print(f"[POSITION_HISTORY] append failed error={e}")
        return False


def get_history_count() -> int:
    """현재 히스토리 건수 반환"""
    records = load_history(limit=0)
    return len(records)
