# Tag: testfile (CLEANUP-R02 Phase 0 — 불변식 회귀 테스트)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_invariants.py

r"""
CLEANUP-R02 Phase 0 — 불변식 A/B/C 테스트

설계: docs/work_order/CLEANUP-R02-MASTER.md §6-2

가장 중요한 것은 **"감시 자체가 작동하는가"**다.
불변식이 통과만 하고 위반을 못 잡으면 있으나 마나다.
따라서 각 불변식마다 "정상 → 통과" + "위반 → 검출" 쌍으로 검증한다.

과거 실제 사고를 재현한다:
  - 2026-04~05 reconcile 복원 누락 (-223,467원)  → A
  - 2026-07~ reconcile 후 이중 복원 (+26,453원)  → A
  - 2026-09-12 현재 LONG 계통 불일치             → B
  - 2026-08-23 부분익절 기록 누락 (수익 43%)     → C

실행: venv/bin/python -m pytest tests/test_invariants.py -v
"""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.monitoring.invariants import (  # noqa: E402
    Severity,
    check_cash_conservation,
    check_position_consistency,
    check_record_consistency,
    check_all,
    entry_allowed,
)

INITIAL = 500_000


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def _stats(ending, open_costs=None, trades=None):
    return {
        "daily_stats": {
            "2026-09-12": {
                "starting_balance": INITIAL,
                "ending_balance": ending,
                "open_buy_costs": open_costs or {},
                "trades": [],
            }
        },
        "all_trades": trades or [],
    }


def _trade(pnl, symbol="KRW-BTC"):
    return {"timestamp": "2026-09-12T00:00:00", "symbol": symbol,
            "action": "SELL", "pnl": pnl, "quantity": 0.001,
            "entry_price": 100_000_000, "exit_price": 100_000_000}


# ══════════════════════════════════════════════════════════════
# A. 현금 보존
# ══════════════════════════════════════════════════════════════
class TestCashConservation:
    def _run(self, tmp, ending, open_costs=None, trades=None):
        p = os.path.join(tmp, "trading_stats.json")
        _write(p, _stats(ending, open_costs, trades))
        return check_cash_conservation(p, INITIAL)

    def test_초기상태_통과(self, tmp_path):
        r = self._run(str(tmp_path), INITIAL)
        assert r.severity == Severity.OK

    def test_매수후_현금과_원금추적이_상쇄되어_통과(self, tmp_path):
        # 매수 30,000원: 현금 -30,000 / open_buy_costs +30,000 → 좌변 불변
        r = self._run(str(tmp_path), INITIAL - 30_000, {"KRW-BTC": 30_000})
        assert r.severity == Severity.OK

    def test_전량매도후_통과(self, tmp_path):
        # 30,000 매수 → +1,500 수익 내고 전량 매도
        r = self._run(str(tmp_path), INITIAL + 1_500, {}, [_trade(1_500)])
        assert r.severity == Severity.OK

    def test_복원누락_검출(self, tmp_path):
        """2026-04~05 재현: reconcile이 매수원금을 복원하지 않고 포지션만 제거."""
        r = self._run(str(tmp_path), INITIAL - 223_467, {})  # 원금이 증발
        assert r.severity == Severity.MAJOR
        assert r.detail["gap"] < 0
        assert "복원 누락" in r.message

    def test_이중복원_검출(self, tmp_path):
        """2026-07~ 재현: reconcile이 복원한 뒤 실제 매도가 또 복원."""
        r = self._run(str(tmp_path), INITIAL + 26_453, {})  # 없던 돈이 생김
        assert r.severity == Severity.MAJOR
        assert r.detail["gap"] > 0
        assert "이중 복원" in r.message

    def test_허용오차_내는_통과(self, tmp_path):
        r = self._run(str(tmp_path), INITIAL + 0.4)
        assert r.severity == Severity.OK

    def test_장부파일_없으면_MINOR(self, tmp_path):
        r = check_cash_conservation(str(tmp_path / "없음.json"), INITIAL)
        assert r.severity == Severity.MINOR


# ══════════════════════════════════════════════════════════════
# B. 포지션 수량 일치
# ══════════════════════════════════════════════════════════════
class TestPositionConsistency:
    def _run(self, tmp, single=None, multi=None):
        # 4개 파일을 모두 준비한다. 하나라도 없으면 "검증 불가"(MINOR)가 되는데,
        # 그건 별도 테스트(TestUnreadableIsNotEmpty)에서 다룬다.
        _write(os.path.join(tmp, "long_position_state.json"),
               single if single is not None else {"positions": []})
        _write(os.path.join(tmp, "long_positions.json"),
               multi if multi is not None else {"positions": []})
        _write(os.path.join(tmp, "short_position_state.json"), {"positions": []})
        _write(os.path.join(tmp, "short_positions.json"), {"positions": []})
        return check_position_consistency(tmp)

    def test_양쪽_비었으면_통과(self, tmp_path):
        r = self._run(str(tmp_path), {"positions": []}, {"positions": []})
        assert r.severity == Severity.OK

    def test_양쪽_같으면_통과(self, tmp_path):
        pos = {"symbol": "KRW-BTC", "quantity": 0.001, "status": "OPEN",
               "entry_price": 100_000_000}
        r = self._run(str(tmp_path), pos, {"positions": [pos]})
        assert r.severity == Severity.OK

    def test_계통불일치_검출(self, tmp_path):
        """2026-09-12 실제 상태 재현: 단일은 OPEN, 멀티는 빈 배열."""
        r = self._run(
            str(tmp_path),
            {"symbol": "KRW-BTC", "quantity": 0.00070762, "status": "OPEN",
             "entry_price": 105_133_848},
            {"positions": []},
        )
        assert r.severity == Severity.MAJOR
        assert "KRW-BTC" in r.message

    def test_수량차이_검출(self, tmp_path):
        r = self._run(
            str(tmp_path),
            {"symbol": "KRW-BTC", "quantity": 0.001, "status": "OPEN",
             "entry_price": 100_000_000},
            {"positions": [{"symbol": "KRW-BTC", "quantity": 0.0007,
                            "status": "OPEN", "entry_price": 100_000_000}]},
        )
        assert r.severity == Severity.MAJOR

    def test_CLOSED는_비교대상아님(self, tmp_path):
        r = self._run(
            str(tmp_path),
            {"symbol": "KRW-BTC", "quantity": 0.001, "status": "CLOSED",
             "entry_price": 100_000_000},
            {"positions": []},
        )
        assert r.severity == Severity.OK

    def test_CLOSING도_열린것으로_본다(self, tmp_path):
        """매도 진행 중인 포지션도 양쪽에 있어야 한다 (X-01 관련)."""
        r = self._run(
            str(tmp_path),
            {"symbol": "KRW-BTC", "quantity": 0.001, "status": "CLOSING",
             "entry_price": 100_000_000},
            {"positions": []},
        )
        assert r.severity == Severity.MAJOR


# ══════════════════════════════════════════════════════════════
# C. 기록 대조
# ══════════════════════════════════════════════════════════════
class TestRecordConsistency:
    def _run(self, tmp, trades, records):
        sp = os.path.join(tmp, "trading_stats.json")
        hp = os.path.join(tmp, "position_history.json")
        _write(sp, _stats(INITIAL, {}, trades))
        _write(hp, {"records": records})
        return check_record_consistency(sp, hp)

    def _rec(self, pnl, reason="take_profit", track="LONG"):
        return {"track": track, "symbol": "KRW-BTC", "pnl": pnl,
                "exit_reason": reason, "quantity": 0.001,
                "entry_price": 100_000_000, "exit_price": 101_000_000}

    def test_일치하면_통과(self, tmp_path):
        r = self._run(str(tmp_path), [_trade(1_000)], [self._rec(1_000)])
        assert r.severity == Severity.OK

    def test_유령레코드는_제외(self, tmp_path):
        """reconcile_/closed_ 접두사는 실거래가 아니므로 대조에서 뺀다."""
        r = self._run(
            str(tmp_path), [_trade(1_000)],
            [self._rec(1_000), self._rec(0, "reconcile_cleared"),
             self._rec(0, "closed_stop_loss")],
        )
        assert r.severity == Severity.OK

    def test_부분익절_기록누락_검출(self, tmp_path):
        """2026-08-23 재현: TP1/TP2가 history에 안 남아 손익 43%가 누락."""
        trades = [_trade(1_082), _trade(1_113), _trade(2_890)]  # 장부엔 3건
        records = [self._rec(2_890)]                            # history엔 1건
        r = self._run(str(tmp_path), trades, records)
        assert r.severity == Severity.MAJOR
        assert r.detail["gap_count"] == 2
        assert abs(r.detail["gap_pnl"] - 2_195) < 1

    def test_건수만_다르면_MINOR(self, tmp_path, monkeypatch):
        """손익은 같고 건수만 다른 경우. 기준선 영향을 배제하고 본다."""
        monkeypatch.setenv("INVARIANT_C_BASELINE_COUNT", "1")
        monkeypatch.setenv("INVARIANT_C_BASELINE_PNL", "0")
        trades = [_trade(1_000), _trade(0)]
        records = [self._rec(1_000)]
        r = self._run(str(tmp_path), trades, records)
        assert r.severity == Severity.MINOR


# ══════════════════════════════════════════════════════════════
# 통합 — 진입 차단 정책
# ══════════════════════════════════════════════════════════════
class TestEntryPolicy:
    def test_정상이면_진입허용(self, tmp_path):
        d = str(tmp_path)
        _write(os.path.join(d, "trading_stats.json"), _stats(INITIAL))
        _write(os.path.join(d, "position_history.json"), {"records": []})
        _write(os.path.join(d, "long_positions.json"), {"positions": []})
        results = check_all(d, d, INITIAL)
        assert entry_allowed(results) is True

    def test_MAJOR면_진입차단(self, tmp_path):
        d = str(tmp_path)
        _write(os.path.join(d, "trading_stats.json"), _stats(INITIAL - 100_000))
        _write(os.path.join(d, "position_history.json"), {"records": []})
        results = check_all(d, d, INITIAL)
        assert entry_allowed(results) is False

    def test_MINOR만으로는_차단하지_않는다(self, tmp_path, monkeypatch):
        """파일 부재 같은 경미한 문제로 거래를 멈추면 안 된다."""
        monkeypatch.setenv("INVARIANT_C_BASELINE_COUNT", "1")
        monkeypatch.setenv("INVARIANT_C_BASELINE_PNL", "0")
        d = str(tmp_path)
        _write(os.path.join(d, "trading_stats.json"), _stats(INITIAL, {}, [_trade(0)]))
        _write(os.path.join(d, "position_history.json"), {"records": []})
        results = check_all(d, d, INITIAL)
        assert all(r.severity != Severity.MAJOR for r in results)
        assert entry_allowed(results) is True


# ══════════════════════════════════════════════════════════════
# 자기 검토에서 발견한 결함 (2026-09-12)
# "읽지 못함"을 "비어 있음"으로 처리하면 감시가 조용히 통과한다.
# 감사 V-R01이 지적한 구조적 취약성과 동일하다.
# ══════════════════════════════════════════════════════════════
class TestUnreadableIsNotEmpty:
    def test_B_빈파일을_통과로_보고하지_않는다(self, tmp_path):
        """0바이트 파일 = 실제 NAS short_position_state.json의 상태."""
        d = str(tmp_path)
        _write(os.path.join(d, "long_position_state.json"), {"positions": []})
        _write(os.path.join(d, "long_positions.json"), {"positions": []})
        open(os.path.join(d, "short_position_state.json"), "w").close()  # 0바이트
        _write(os.path.join(d, "short_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.MINOR, "빈 파일을 OK로 보고하면 감시가 무의미하다"
        assert "빈 파일" in r.message

    def test_B_파일없음도_검증불가로_보고(self, tmp_path):
        r = check_position_consistency(str(tmp_path))
        assert r.severity == Severity.MINOR
        assert "파일 없음" in r.message

    def test_B_파손된JSON도_검증불가로_보고(self, tmp_path):
        d = str(tmp_path)
        with open(os.path.join(d, "long_position_state.json"), "w") as f:
            f.write("{깨진 json")
        r = check_position_consistency(d)
        assert r.severity == Severity.MINOR
        assert "JSON 파손" in r.message

    # ── 2026-11-07: 단일 계통 파일 부재는 정상이다 ────────────────
    # 단일 계통(long/short_position_state.json)은 청산 시 os.remove 한다
    # (long_position_state.py:319). 포지션이 없는 평상시에 파일이 없는 것이
    # 정상인데, 그것을 "검증 불가"로 보고해 **매 사이클 MINOR 경고**가 났다.
    # 상시 경고는 읽지 않게 되므로 감시가 무력해진다.
    #
    # ⚠️ 면제는 "부재"에만 적용한다. 빈 파일·파손은 그대로 보고한다.

    def test_B_단일계통_파일부재는_정상(self, tmp_path):
        """평상시(포지션 없음)에 경고가 나지 않는다."""
        d = str(tmp_path)
        # 단일 계통 파일은 없다 (청산 후 정상 상태)
        _write(os.path.join(d, "long_positions.json"), {"positions": []})
        _write(os.path.join(d, "short_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.OK, (
            f"평상시에 경고가 난다 — 상시 경고는 읽지 않게 된다: {r.message}"
        )

    def test_B_단일없고_멀티에_포지션이면_MAJOR(self, tmp_path):
        """면제가 과하지 않다 — 단일 계통 유실은 여전히 잡힌다."""
        d = str(tmp_path)
        _write(os.path.join(d, "long_positions.json"),
               {"positions": [{"symbol": "KRW-BTC", "quantity": 0.001,
                               "status": "OPEN"}]})
        _write(os.path.join(d, "short_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.MAJOR, (
            "멀티에 포지션이 있는데 단일이 없다 = 유실. 이걸 놓치면 면제가 과한 것이다"
        )
        assert "KRW-BTC" in r.message

    def test_B_단일계통_빈파일은_여전히_검증불가(self, tmp_path):
        """부재만 면제한다. 0바이트는 삭제가 아니라 파손이다."""
        d = str(tmp_path)
        open(os.path.join(d, "long_position_state.json"), "w").close()  # 0바이트
        _write(os.path.join(d, "long_positions.json"), {"positions": []})
        _write(os.path.join(d, "short_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.MINOR
        assert "빈 파일" in r.message

    def test_B_단일계통_파손JSON은_여전히_검증불가(self, tmp_path):
        d = str(tmp_path)
        with open(os.path.join(d, "long_position_state.json"), "w") as f:
            f.write("{깨진")
        _write(os.path.join(d, "long_positions.json"), {"positions": []})
        _write(os.path.join(d, "short_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.MINOR
        assert "JSON 파손" in r.message

    def test_B_멀티계통_파일부재는_여전히_검증불가(self, tmp_path):
        """멀티는 positions:[] 로 남는다 → 부재 = 유실이다. 면제하지 않는다."""
        d = str(tmp_path)
        _write(os.path.join(d, "long_position_state.json"), {"positions": []})
        # long_positions.json 없음
        _write(os.path.join(d, "short_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.MINOR
        assert "multi" in r.message

    def test_B_불일치가_있으면_MAJOR가_우선한다(self, tmp_path):
        """검증 불가가 섞여 있어도 확인된 불일치는 MAJOR로 보고해야 한다."""
        d = str(tmp_path)
        _write(os.path.join(d, "long_position_state.json"),
               {"symbol": "KRW-BTC", "quantity": 0.001, "status": "OPEN"})
        _write(os.path.join(d, "long_positions.json"), {"positions": []})
        r = check_position_consistency(d)
        assert r.severity == Severity.MAJOR
        assert "검증 불가" in r.message  # 함께 보고돼야 한다

    def test_A_빈장부를_통과로_보고하지_않는다(self, tmp_path):
        p = str(tmp_path / "trading_stats.json")
        open(p, "w").close()
        r = check_cash_conservation(p, INITIAL)
        assert r.severity == Severity.MINOR
        assert "검증 불가" in r.message

    def test_C_한쪽만_읽혀도_검증불가(self, tmp_path):
        d = str(tmp_path)
        _write(os.path.join(d, "trading_stats.json"), _stats(INITIAL))
        r = check_record_consistency(
            os.path.join(d, "trading_stats.json"),
            os.path.join(d, "position_history.json"),  # 없음
        )
        assert r.severity == Severity.MINOR
        assert "position_history" in r.message

    def test_MINOR는_진입을_막지_않는다(self, tmp_path):
        """파일 하나 유실로 거래가 멈추면 안 된다. 보고만 한다."""
        d = str(tmp_path)
        _write(os.path.join(d, "trading_stats.json"), _stats(INITIAL))
        _write(os.path.join(d, "position_history.json"), {"records": []})
        results = check_all(d, d, INITIAL)
        assert any(r.severity == Severity.MINOR for r in results)
        assert entry_allowed(results) is True


# ══════════════════════════════════════════════════════════════
# C 기준선 — 알려진 X-08 괴리는 재보고하지 않고, 더 벌어질 때만 잡는다
# ══════════════════════════════════════════════════════════════
class TestRecordBaseline:
    """2026-10-03: 두 파일이 서로 다른 수수료 기준으로 pnl을 계산한다(X-08).

    221/223건에서 매도금액의 0.050%(=FEE_RATE)만큼 차이. 데이터 정정으로는
    없앨 수 없고 코드를 고쳐야 멈춘다. 그래서 C는 "이미 아는 괴리"를 매번
    MAJOR로 울리지 않고 **기준선을 넘는 증가**를 잡는다.
    항상 켜져 있는 경고는 결국 무시되기 때문이다.
    """

    def _run(self, tmp, trades, records, monkeypatch, base_cnt=2, base_pnl=4250):
        monkeypatch.setenv("INVARIANT_C_BASELINE_COUNT", str(base_cnt))
        monkeypatch.setenv("INVARIANT_C_BASELINE_PNL", str(base_pnl))
        sp = os.path.join(tmp, "trading_stats.json")
        hp = os.path.join(tmp, "position_history.json")
        _write(sp, _stats(INITIAL, {}, trades))
        _write(hp, {"records": records})
        return check_record_consistency(sp, hp)

    def _rec(self, pnl):
        return {"track": "LONG", "symbol": "KRW-BTC", "pnl": pnl,
                "exit_reason": "take_profit", "quantity": 0.001,
                "entry_price": 100_000_000, "exit_price": 101_000_000}

    def test_기준선과_같으면_MINOR(self, tmp_path, monkeypatch):
        """알려진 괴리는 경고까지. 진입을 막지 않는다."""
        trades = [_trade(1_000), _trade(2_000), _trade(4_250)]
        records = [self._rec(1_000)]
        r = self._run(str(tmp_path), trades, records, monkeypatch,
                      base_cnt=2, base_pnl=6_250)
        assert r.severity == Severity.MINOR
        # 2026-11-07: 문구 변경. 원인(X-08·반올림)이 수정돼 "알려진 괴리"가 아니라
        # "과거 데이터 잔재"가 정확하다. 판정(MINOR)은 그대로다.
        assert "과거 잔재" in r.message
        assert r.detail["drift_count"] == 0

    def test_기준선을_넘으면_MAJOR(self, tmp_path, monkeypatch):
        """🔴 괴리가 더 벌어지면 새 사고다 — 반드시 잡아야 한다."""
        trades = [_trade(1_000), _trade(2_000), _trade(4_250), _trade(50_000)]
        records = [self._rec(1_000)]
        r = self._run(str(tmp_path), trades, records, monkeypatch,
                      base_cnt=2, base_pnl=6_250)
        assert r.severity == Severity.MAJOR
        assert "기준선을 벗어났다" in r.message
        assert r.detail["drift_count"] == 1

    def test_완전일치면_기준선과_무관하게_OK(self, tmp_path, monkeypatch):
        r = self._run(str(tmp_path), [_trade(1_000)], [self._rec(1_000)], monkeypatch)
        assert r.severity == Severity.OK

    def test_기준선_MINOR는_진입을_막지_않는다(self, tmp_path, monkeypatch):
        d = str(tmp_path)
        monkeypatch.setenv("INVARIANT_C_BASELINE_COUNT", "2")
        monkeypatch.setenv("INVARIANT_C_BASELINE_PNL", "6250")
        _write(os.path.join(d, "trading_stats.json"),
               _stats(INITIAL + 7_250, {}, [_trade(1_000), _trade(2_000), _trade(4_250)]))
        _write(os.path.join(d, "position_history.json"), {"records": [self._rec(1_000)]})
        for f in ("long_position_state.json", "long_positions.json",
                  "short_position_state.json", "short_positions.json"):
            _write(os.path.join(d, f), {"positions": []})
        results = check_all(d, d, INITIAL)
        assert entry_allowed(results) is True
