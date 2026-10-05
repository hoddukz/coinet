# Tag: testfile (CLEANUP-R02 — 설정·코드 배선 회귀 방지)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_config_wiring.py

r"""
설정·코드 배선 기계 대조 — 회귀 방지

## 배경
사람이 읽는 감사 4파트(위험 46건 발견)를 했는데도 2026-10-03에 세 종류가 또 터졌다:
  - `LONG_TRAIL_*`가 읽히기만 하고 안 쓰임     (설정은 있는데 코드가 없음)
  - `reconcile_all`의 DRY_RUN 가드 비대칭      (두 경로가 다름)
  - pnl을 여섯 가지 수식으로 계산               (같은 값인데 규칙이 다름)

**셋 다 한 파일을 깊게 읽어선 안 보인다. 나란히 놓고 대조해야 보인다.**
사람 감사는 깊이가 있었고 넓이가 없었다. 이 테스트가 넓이를 담당한다.

## 기준선 방식
현재 알려진 결함 수를 기준선으로 두고 **늘어나는 것만** 실패시킨다.
전부 0으로 요구하면 테스트가 항상 빨간불이 되고, 항상 빨간 신호는 무시된다.
결함을 고치면 기준선을 내리고 사유를 남긴다.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))

from audit_config_wiring import (  # noqa: E402
    c1_unreferenced, c2_read_but_unused, c3_dry_run_asymmetry,
    c4_formula_divergence, c5_never_executed,
)

# ── 기준선 (2026-10-03 측정) ──────────────────────────────────
# 내릴 때는 반드시 커밋 메시지에 "무엇을 고쳐서 내렸는지" 남길 것.
BASE_C1 = 21   # 미참조 설정 (DCA_*/LIMIT_ORDER_*/OPS_WD_*/VOLATILITY_*/SHORT_AI_TP_* 등)
BASE_C2 = 2    # LONG_TRAIL_ON_PCT, LONG_TRAIL_OFF_PCT
BASE_C3 = 0    # A1 수정으로 해소됨 — 늘어나면 즉시 실패
BASE_C4 = 1    # ✅ 2026-10-05 X-08 수정 — 6종 → 1종 (src/trading/pnl.py 단일 진입점)


class TestNoNewDeadConfig:
    def test_C1_미참조_설정이_늘지_않았다(self):
        found = c1_unreferenced()
        assert len(found) <= BASE_C1, (
            f"코드에서 참조되지 않는 설정이 늘었다 ({len(found)} > {BASE_C1}).\n"
            f"새 설정을 .env에 넣고 코드에 배선하지 않았는지 확인하라.\n{found}"
        )

    def test_C2_읽고_안쓰는_설정이_늘지_않았다(self):
        """🔴 LONG_TRAIL 유형 — 설정이 있어 '작동한다'고 오해하게 만든다."""
        found = c2_read_but_unused()
        assert len(found) <= BASE_C2, (
            f"getenv로 읽고 쓰지 않는 설정이 늘었다 ({len(found)} > {BASE_C2}).\n{found}"
        )

    def test_C2가_실제로_LONG_TRAIL을_잡는다(self):
        """탐지기 자체의 검증 — 알려진 결함을 못 잡으면 검사가 무의미하다.

        2026-10-03: 간접 참조(지역변수 경유) 때문에 처음엔 못 잡았다.
        탐지기는 반드시 실제 사례로 시험해야 한다.
        """
        envs = {d["env"] for d in c2_read_but_unused()}
        assert "LONG_TRAIL_ON_PCT" in envs, "검사가 알려진 죽은 배선을 놓친다"
        assert "LONG_TRAIL_OFF_PCT" in envs


class TestNoNewAsymmetry:
    def test_C3_DRY_RUN_비대칭이_없다(self):
        """A1 재발 방지 — long/short이 같은 함수에 dry_run을 다르게 넘기면 실패."""
        found = c3_dry_run_asymmetry()
        assert len(found) <= BASE_C3, (
            f"LONG/SHORT의 DRY_RUN 처리가 어긋났다 — A1 유형 재발.\n{found}"
        )


class TestNoNewFormulaVariant:
    def test_C4_pnl_수식_변종이_늘지_않았다(self):
        """X-08 — 같은 값을 다른 수식으로 계산하면 화면마다 숫자가 달라진다."""
        v = c4_formula_divergence()
        assert len(v) <= BASE_C4, (
            f"pnl 계산 수식 변종이 늘었다 ({len(v)} > {BASE_C4}).\n"
            f"pnl은 한 곳에서만 계산해야 한다.\n{list(v)}"
        )

    def test_C4_수수료_미반영_수식이_사라졌다(self):
        """✅ 2026-10-05: 수수료를 빼지 않던 3곳(order_executor 332/500/519)을 제거했다.

        이전에는 `(exit-entry)*qty` 형태로 수수료를 아예 무시하는 수식이 3종 있었다.
        전부 compute_pnl()로 교체했다. 다시 생기면 실패한다.
        """
        v = c4_formula_divergence()
        raw = [e for e in v if "compute_pnl" not in e]
        assert not raw, f"pnl을 직접 계산하는 수식이 다시 생겼다: {raw}"

    def test_C4_단일_진입점을_모두_쓴다(self):
        v = c4_formula_divergence()
        assert len(v) == 1 and "compute_pnl" in next(iter(v)), \
            f"pnl 계산이 한 곳으로 모이지 않았다: {list(v)}"


# ══════════════════════════════════════════════════════════════
# C5 — 실행 흔적 0건 ("있지만 안 도는 코드")
# ══════════════════════════════════════════════════════════════
class TestNeverExecuted:
    """C1~C4는 코드·설정만 본다. C5는 **실행 흔적**을 본다.

    2026-10-05에 터진 세 문제(LONG_TRAIL / TP3 tp_stage>=2 / X-02 HALT)는
    문법적으로 멀쩡하지만 실행되지 않는 코드였다. 읽어서는 안 보인다.

    실측(NAS, 2026-10-05): 정의된 청산 사유 18종 중 **9종이 0건**.
    특히 `take_profit_2`가 5개월간 0건 — LONG 보호의 절반(breakeven_stop, TP3)이
    TP2 도달을 전제하는데 TP2가 발동한 적이 없다. 집계가 1초에 찾았다.
    """

    def test_청산사유_카탈로그를_수집한다(self):
        r = c5_never_executed()
        assert r["catalog"] >= 15, f"enum 수집이 너무 적다: {r['catalog']}종"

    def test_0건_판정은_버그판정이_아니다(self):
        """🔴 '0건'은 '검증 안 됨'이다. 발생 조건이 아직 안 온 것과
        도달 불가를 집계만으로 구분할 수 없으므로 판정하지 않고 보고만 한다."""
        src = open("scripts/audit_config_wiring.py", encoding="utf-8").read()
        assert "검증 안 됨" in src, "0건의 의미를 코드에 명시해야 한다"

    def test_유령_접두사를_제외한다(self, tmp_path):
        """closed_ / reconcile_ / recovered_closing_ 접두사를 벗겨서 집계한다."""
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            {"exit_reason": "closed_stop_loss"},
            {"exit_reason": "reconcile_cleared"},
            {"exit_reason": "stop_loss"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p))
        assert r["observed"].get("stop_loss") == 2, \
            f"접두사를 벗기지 못했다: {r['observed']}"

    def test_꼬리설명을_제외한다(self, tmp_path):
        """'take_profit (10.45% >= +10.0%)' 형태를 take_profit으로 집계한다."""
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            {"exit_reason": "take_profit (10.45% >= +10.0%)"},
            {"exit_reason": "take_profit"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p))
        assert r["observed"].get("take_profit") == 2

    def test_이력파일이_없으면_에러를_보고한다(self, tmp_path):
        r = c5_never_executed(str(tmp_path / "없음.json"))
        assert "error" in r, "파일 부재를 조용히 넘기면 '전부 0건'으로 오판한다"

    def test_기록_누락을_실행안됨으로_오판하지_않는다(self, tmp_path):
        """🔴 C5의 실제 결함이었다 (2026-10-05).

        처음엔 position_history만 봐서 `take_profit_2`를 0건으로 보고했고,
        "5개월간 TP2 미도달"이라 결론냈다. 그런데 all_trades에는 2026-08-20에
        발동 기록이 있었다 — 부분익절 히스토리 누락 버그(8/23 수정) 때문에
        history에만 안 남았던 것이다.
        → 두 기록을 모두 봐야 한다.
        """
        import json
        h = tmp_path / "h.json"
        t = tmp_path / "t.json"
        h.write_text(json.dumps({"records": [{"exit_reason": "take_profit_3"}]}),
                     encoding="utf-8")
        t.write_text(json.dumps({"all_trades": [
            {"exit_reason": "take_profit_1"},
            {"exit_reason": "take_profit_2"},   # history엔 없다
            {"exit_reason": "take_profit_3"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(h), str(t))
        assert "take_profit_2" not in r["never"], \
            "all_trades에 있는데 '실행 안 됨'으로 오판했다"

    def test_한쪽에만_기록된_것을_드러낸다(self, tmp_path):
        """sources 필드가 기록 누락을 직접 가리킨다 — 불변식 C를 사유별로 분해한 것."""
        import json
        h = tmp_path / "h.json"
        t = tmp_path / "t.json"
        h.write_text(json.dumps({"records": [{"exit_reason": "stop_loss"}]}),
                     encoding="utf-8")
        t.write_text(json.dumps({"all_trades": [
            {"exit_reason": "stop_loss"},
            {"exit_reason": "take_profit_2"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(h), str(t))
        assert r["sources"]["take_profit_2"] == ["all_trades"], \
            "한쪽에만 있는 것을 구분하지 못한다"
        assert sorted(r["sources"]["stop_loss"]) == ["all_trades", "history"]
