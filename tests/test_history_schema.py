# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_history_schema.py
"""
HISTORY-SCHEMA-R01 — 기록 스키마 계약 테스트 (2026-11-07)

## 이 테스트가 막으려는 것
기록 지점이 4곳이고 각자 손으로 dict를 조립한다. 스키마 정의·검증·테스트가
없어서 **필드를 빼먹어도 아무것도 알려주지 않았다** → 같은 뿌리로 4회 재발
(2026-07-04 / 07-17 / 08-23 / 11-07).

실제 사고: SHORT에 분석 필드 5개를 추가할 때 LONG에는 안 넣었고, 5개월간
아무도 몰랐다. 그 결과 LONG 20건 전부에 `mfe_pct`·`highest_price`가 없어
S3 전진 검증의 핵심("꼬리가 자라는가")을 측정할 수 없었다.

## 왜 정적 분석(AST)인가
"실행해서 확인"하려면 4계통의 상태 파일·체결·시각을 전부 주입해야 한다.
반면 이 테스트가 잡아야 할 회귀는 **"한 곳에만 필드를 추가하고 나머지를 빼먹는 것"**
이다. 그건 소스의 dict 리터럴을 보면 바로 드러난다. 런타임 동작은
`test_invariants.py`·`test_golden_master.py`가 따로 검증한다.

**중요**: `WRITE_SITES`는 이 프로젝트가 아는 기록 지점의 전부다. 새 지점을
추가하면 `test_write_site_count_unchanged`가 실패한다 — **일부러 그렇게 만들었다.**
실패하면 새 지점을 여기 등록하고, 계약을 지키는지 확인하라는 뜻이다.
"""

import ast
import io
import os

import pytest

from src.state.position_history import (
    ANALYSIS_FIELDS,
    NO_EXIT_DATA_REASONS,
    REQUIRED_FIELDS,
    validate_history_record,
)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 기록 지점 전부 (2026-11-07 전수조사)
WRITE_SITES = (
    "src/state/short_position_state.py",
    "src/state/multi_positions.py",
    "src/state/long_position_state.py",
    "src/order_executor.py",
)

CONTRACT = tuple(REQUIRED_FIELDS) + tuple(ANALYSIS_FIELDS)


def _calls_builder(path: str) -> bool:
    """파일이 `build_history_record(...)` 를 호출하는지."""
    src = io.open(os.path.join(REPO, path), encoding="utf-8").read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
            if name == "build_history_record":
                return True
    return False


def _hand_built_dicts(path: str):
    """`history_record = {...}` 리터럴을 손으로 만드는 곳. 있으면 계약 위반."""
    src = io.open(os.path.join(REPO, path), encoding="utf-8").read()
    out = []
    for node in ast.walk(ast.parse(src)):
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "history_record" for t in node.targets)
            and isinstance(node.value, ast.Dict)
        ):
            out.append(node.lineno)
    return out


@pytest.mark.parametrize("path", WRITE_SITES)
def test_write_site_uses_builder(path):
    """기록 지점 4곳이 모두 단일 조립 함수를 쓴다."""
    assert _calls_builder(path), (
        f"{path}: build_history_record() 를 쓰지 않는다.\n"
        f"→ 기록 dict를 손으로 조립하면 필드가 갈라진다. 4회 재발한 패턴이다."
    )


def test_nobody_hand_builds_history_record():
    """src/ 어디에서도 history_record dict를 손으로 만들지 않는다.

    이것이 이 작업의 핵심 불변식이다. 조립 지점이 하나면 필드가 갈라질 수 없다.
    """
    offenders = {}
    for root, _dirs, files in os.walk(os.path.join(REPO, "src")):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(root, fn), REPO)
            lines = _hand_built_dicts(rel)
            if lines:
                offenders[rel] = lines
    assert not offenders, (
        f"history_record 를 손으로 조립하는 곳이 있다: {offenders}\n"
        f"→ src/state/position_history.py 의 build_history_record() 를 쓰라."
    )


def test_builder_output_satisfies_contract_with_minimal_args():
    """최소 인자만 넘겨도 계약을 충족한다 — 호출부가 필드를 빼먹을 수 없다."""
    from src.state.position_history import build_history_record

    rec = build_history_record(
        track="LONG",
        symbol="KRW-BTC",
        entry_price=100,
        exit_price=110,
        quantity=1,
        entry_time="2026-11-07T00:00:00",
        exit_reason="take_profit_1",
        pnl=10,
    )
    assert validate_history_record(rec) == []
    # pnl_pct 를 안 넘기면 계산된다
    assert rec["pnl_pct"] == 10.0
    # highest_price 를 안 넘기면 entry_price 로 떨어지고 MFE는 0
    assert rec["highest_price"] == 100
    assert rec["mfe_pct"] == 0.0
    assert rec["exit_time"]


def test_builder_computes_mfe_from_highest_price():
    from src.state.position_history import build_history_record

    rec = build_history_record(
        track="LONG", symbol="KRW-BTC", entry_price=100, exit_price=110,
        quantity=1, entry_time="t", exit_reason="take_profit_3", pnl=10,
        highest_price=125,
    )
    assert rec["mfe_pct"] == 25.0


def test_builder_extracts_meta():
    from src.state.position_history import build_history_record

    rec = build_history_record(
        track="SHORT", symbol="KRW-ETH", entry_price=100, exit_price=90,
        quantity=1, entry_time="t", exit_reason="stop_loss", pnl=-10,
        meta={"rsi": 71.5, "rsi_slope": -0.3, "expected_gain_pct": 0.03},
    )
    assert rec["entry_rsi"] == 71.5
    assert rec["entry_rsi_slope"] == -0.3
    assert rec["target_tp_pct"] == 0.03


def test_builder_warns_on_unknown_extras_but_keeps_them(capsys):
    from src.state.position_history import build_history_record

    rec = build_history_record(
        track="LONG", symbol="KRW-BTC", entry_price=100, exit_price=110,
        quantity=1, entry_time="t", exit_reason="x", pnl=10,
        extras={"allocation_pct": 1.0, "typo_field": 7},
    )
    out = capsys.readouterr().out
    assert "미등록 extras" in out
    assert rec["typo_field"] == 7, "경고는 하되 버리지 않는다"


def test_contract_is_not_empty():
    """계약이 비어 있으면 위 테스트가 전부 공허해진다 — 그 상태를 막는다."""
    assert len(REQUIRED_FIELDS) >= 10
    assert "highest_price" in ANALYSIS_FIELDS
    assert "mfe_pct" in ANALYSIS_FIELDS


def test_validate_detects_missing():
    rec = {"track": "LONG", "symbol": "KRW-BTC"}
    missing = validate_history_record(rec)
    assert "pnl" in missing
    assert "mfe_pct" in missing
    assert "highest_price" in missing


def test_validate_passes_complete_record():
    rec = {f: 1 for f in CONTRACT}
    rec["exit_reason"] = "take_profit_1"
    assert validate_history_record(rec) == []


def test_validate_exempts_no_exit_data_reasons():
    """reconcile로 지워진 레코드는 청산가·손익·고점이 없는 것이 정상이다."""
    reason = next(iter(NO_EXIT_DATA_REASONS))
    rec = {
        "track": "LONG",
        "symbol": "KRW-BTC",
        "entry_price": 100,
        "quantity": 1,
        "entry_time": "t",
        "exit_time": "t",
        "exit_reason": reason,
        "entry_reason": "",
    }
    assert validate_history_record(rec) == []


def test_validate_rejects_non_dict():
    assert validate_history_record(None) == ["<record_is_not_dict>"]
    assert validate_history_record([1, 2]) == ["<record_is_not_dict>"]


def test_append_never_blocks_on_schema_violation(tmp_path, monkeypatch):
    """계약 위반이어도 기록은 계속한다.

    기록을 막으면 장부가 더 나빠진다 (북극성: 기록·청산 경로를 막지 않는다).
    """
    import src.state.position_history as ph

    target = tmp_path / "position_history.json"
    monkeypatch.setattr(ph, "HISTORY_FILE", str(target))

    bad = {"track": "LONG", "symbol": "KRW-BTC"}  # 대부분 누락
    assert ph.append_history(bad) is True, "스키마 위반으로 기록을 거부했다 — 계약 위반"

    recs = ph.load_history(limit=0)
    assert len(recs) == 1
    assert recs[0]["symbol"] == "KRW-BTC"


# ── error.log 연결 (2026-11-07) ────────────────────────────────
# 불변식 위반·스키마 누락이 print로만 나가 trading.log(일 3만 자)에 묻혀 있었다.
# error.log 자체는 정상이었다 — 중대 사건이 그쪽으로 가지 않았던 것이다.

def test_log_critical_writes_to_error_log(tmp_path):
    """예외가 아닌 중대 사건이 error.log에 남는다."""
    from src.utils.logger import TradingLogger

    lg = TradingLogger(log_dir=str(tmp_path))
    lg.log_critical("불변식 검사", "MAJOR 위반", "A: -196,940원 불일치")

    err = (tmp_path / "error.log").read_text(encoding="utf-8")
    assert "불변식 검사" in err
    assert "MAJOR 위반" in err
    assert "-196,940원" in err

    # trading.log 에는 섞이지 않는다
    trading = tmp_path / "trading.log"
    if trading.exists():
        assert "MAJOR 위반" not in trading.read_text(encoding="utf-8")


def test_schema_violation_reaches_error_log(tmp_path, monkeypatch):
    """append_history 의 스키마 경고가 error.log 까지 간다 (경로 전체).

    이 테스트가 없으면, `try/except: pass` 가 로깅 실패를 삼켜도 알 수 없다.
    """
    import src.state.position_history as ph
    from src.utils.logger import TradingLogger

    monkeypatch.setattr(ph, "HISTORY_FILE", str(tmp_path / "ph.json"))
    captured = TradingLogger(log_dir=str(tmp_path))
    monkeypatch.setattr("src.utils.logger.get_logger", lambda: captured)

    ph.append_history({"track": "LONG", "symbol": "KRW-ETH", "exit_reason": "stop_loss"})

    err = (tmp_path / "error.log").read_text(encoding="utf-8")
    assert "기록 스키마" in err
    assert "missing=" in err


def test_logger_failure_does_not_block_recording(tmp_path, monkeypatch):
    """로깅이 터져도 기록은 계속한다 (북극성: 기록 경로를 막지 않는다)."""
    import src.state.position_history as ph

    monkeypatch.setattr(ph, "HISTORY_FILE", str(tmp_path / "ph.json"))

    def boom():
        raise RuntimeError("로거 고장")

    monkeypatch.setattr("src.utils.logger.get_logger", boom)

    assert ph.append_history({"track": "LONG", "symbol": "X", "exit_reason": "y"}) is True
    assert len(ph.load_history(limit=0)) == 1
