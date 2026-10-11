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

    ⚠️ 이 docstring에 원래 적혀 있던 *"take_profit_2가 5개월간 0건 — TP2가 발동한
    적이 없다"* 는 **틀렸다 (2026-10-11 정정)**. TP2는 08-20에 발동했고
    `position_history`에만 안 남았던 것이다. 집계 결함이었다.
    → C5가 찾은 것은 "안 도는 코드"만이 아니라 **"집계가 거짓말하는 경로"** 였다.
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

    def test_테스트_레코드를_운영집계에서_제외한다(self, tmp_path):
        """🔴 로컬 `archive/db/position_history.json`은 149건 중 148건이
        테스트 합성이었다 (테스트가 운영 경로에 직접 쓴다). `take_profit` 46건으로
        보였지만 실거래는 1건뿐이다. 합성을 운영 실적으로 세면 '실행됨'을 오판한다.
        """
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            # 합성 ①: exit_reason이 테스트 마커
            {"exit_reason": "test", "entry_time": "2026-01-01T00:00:00",
             "exit_time": "2026-01-09T00:00:00"},
            # 합성 ②: entry_reason이 테스트 마커
            {"exit_reason": "stop_loss", "entry_reason": "test_buy",
             "entry_time": "2026-01-01T00:00:00", "exit_time": "2026-01-09T00:00:00"},
            # 합성 ③: 보유 1초 미만 — 운영은 분 단위 사이클이다
            {"exit_reason": "take_profit", "entry_reason": "진입",
             "entry_time": "2026-01-01T00:00:00.100000",
             "exit_time": "2026-01-01T00:00:00.300000"},
            # 실거래: 8일 보유
            {"exit_reason": "take_profit", "entry_reason": "rule",
             "entry_time": "2026-01-01T00:00:00", "exit_time": "2026-01-09T00:00:00"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p))
        assert r["observed"].get("take_profit") == 1, \
            f"합성 레코드가 섞여 들어왔다: {r['observed']}"
        assert "stop_loss" in r["never"], "entry_reason=test를 운영으로 셌다"
        f = r["meta"]["files"][0]
        assert f["total"] == 4 and f["counted"] == 1, f
        assert f["excluded_by"] == {"exit_reason=test": 1, "entry_reason=test": 1,
                                    "hold<1s": 1}, f["excluded_by"]

    def test_집계에_쓴_출처를_반드시_보고한다(self, tmp_path):
        """🔴 이전엔 파일이 **없을 때만** 에러를 냈다. 낡은/로컬 파일을 찾으면
        조용히 권위 있는 집계처럼 보고했다 — 실제로 리포에서 재현되지 않는
        '9종 0건'이 STATUS.md에 그대로 실렸다. 경로·건수·기간을 항상 밝힌다.
        """
        import json
        h = tmp_path / "h.json"
        t = tmp_path / "t.json"
        h.write_text(json.dumps({"records": [
            {"exit_reason": "take_profit", "entry_reason": "rule",
             "entry_time": "2026-03-01T00:00:00", "exit_time": "2026-03-09T00:00:00"},
            {"exit_reason": "stop_loss", "entry_reason": "rule",
             "entry_time": "2026-07-01T00:00:00", "exit_time": "2026-07-20T00:00:00"},
        ]}), encoding="utf-8")
        t.write_text(json.dumps({"all_trades": []}), encoding="utf-8")
        r = c5_never_executed(str(h), str(t))
        f = r["meta"]["files"][0]
        assert f["path"].endswith("h.json"), f["path"]
        assert f["range"] == ["2026-03-09", "2026-07-20"], f["range"]
        assert f["counted"] == 2, f

    def test_전부_합성이면_판단하지_말라고_경고한다(self, tmp_path):
        """운영 레코드가 0건이면 '0건 목록'은 아무 의미가 없다. 조용히 넘기면
        '18종 중 17종 0건' 같은 숫자가 판단 근거로 쓰인다."""
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            {"exit_reason": "test"}, {"exit_reason": "test"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p))
        assert r["observed"] == {}, r["observed"]
        assert any("0건" in w for w in r["meta"]["warnings"]), r["meta"]["warnings"]

    def test_장부파일이_없으면_경고한다(self, tmp_path):
        """all_trades를 못 읽으면 다시 '기록 누락 = 실행 안 됨' 오판으로 돌아간다.
        한쪽만 보고 있다는 사실을 반드시 알려야 한다."""
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            {"exit_reason": "take_profit", "entry_reason": "rule",
             "entry_time": "2026-03-01T00:00:00", "exit_time": "2026-03-09T00:00:00"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p), str(tmp_path / "없음.json"))
        assert any("파일 없음" in w for w in r["meta"]["warnings"]), r["meta"]["warnings"]

    def test_제외_내역의_합이_제외_건수와_맞는다(self, tmp_path):
        """🔴 첫 구현의 결함 (2026-10-11). 청산 사유가 없는 레코드(=진입 BUY 기록)를
        `excluded_by`에 세지 않고 조용히 버렸다. NAS 데이터에서 '제외 85건'인데
        내역 합이 17건으로 나와 숫자가 안 맞았다 — 74건이 진입 기록이었다.
        집계가 버린 것은 **전부** 이름을 붙여 보고해야 한다.
        """
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            # 진입 기록 — 청산 사유가 없다
            {"action": "BUY", "entry_time": "2026-02-01T00:00:00", "exit_time": "",
             "exit_reason": ""},
            {"action": "BUY", "entry_time": "2026-02-02T00:00:00"},
            # 테스트 합성
            {"exit_reason": "test"},
            # 실거래
            {"exit_reason": "stop_loss", "entry_reason": "rule",
             "entry_time": "2026-02-01T00:00:00", "exit_time": "2026-02-09T00:00:00"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p))
        f = r["meta"]["files"][0]
        assert sum(f["excluded_by"].values()) == f["excluded"], \
            f"제외 내역 합({sum(f['excluded_by'].values())}) != 제외({f['excluded']}): {f}"
        assert f["excluded_by"].get("청산사유 없음(진입기록)") == 2, f["excluded_by"]
        assert f["counted"] == 1 and f["total"] == 4, f

    def test_기간은_집계에_쓴_레코드만_반영한다(self, tmp_path):
        """제외된 레코드의 시각이 기간에 섞이면 '언제 데이터인지'가 거짓이 된다."""
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            # 제외될 합성 — 2026-09월. 기간에 섞여선 안 된다
            {"exit_reason": "test", "exit_time": "2026-09-30T00:00:00"},
            # 실거래 — 2026-02월
            {"exit_reason": "stop_loss", "entry_reason": "rule",
             "entry_time": "2026-02-01T00:00:00", "exit_time": "2026-02-09T00:00:00"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p))
        assert r["meta"]["files"][0]["range"] == ["2026-02-09", "2026-02-09"], \
            r["meta"]["files"][0]["range"]

    def test_낡은_데이터를_경고한다(self, tmp_path):
        """🔴 NAS 리포 옆 `archive/db/position_history.json`은 **2026-03-04에
        멈춘 잔재**였다. 7개월간 아무도 몰랐다 — 집계는 멀쩡한 숫자를 냈기 때문이다.
        같은 도구가 데이터에 따라 0건을 8/12/18종으로 보고했다.
        """
        import json
        p = tmp_path / "h.json"
        p.write_text(json.dumps({"records": [
            {"exit_reason": "stop_loss", "entry_reason": "rule",
             "entry_time": "2026-03-01T00:00:00", "exit_time": "2026-03-04T00:00:00"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(p), str(tmp_path / "없음.json"))
        assert any("낡았다" in w for w in r["meta"]["warnings"]), r["meta"]["warnings"]

    def test_장부를_히스토리와_같은_디렉터리에서_찾는다(self, tmp_path):
        """서로 다른 세대의 파일을 짝지으면 `sources`의 '한쪽에만 있다'가
        전부 거짓이 된다 — 기록 누락 탐지가 통째로 망가진다."""
        import json
        d = tmp_path / "gen2"
        d.mkdir()
        (d / "position_history.json").write_text(json.dumps({"records": [
            {"exit_reason": "take_profit_3", "entry_reason": "rule",
             "entry_time": "2026-09-01T00:00:00", "exit_time": "2026-09-09T00:00:00"},
        ]}), encoding="utf-8")
        (d / "trading_stats.json").write_text(json.dumps({"all_trades": [
            {"exit_reason": "take_profit_2", "entry_reason": "rule",
             "entry_time": "2026-09-01T00:00:00", "exit_time": "2026-09-05T00:00:00"},
        ]}), encoding="utf-8")
        r = c5_never_executed(str(d / "position_history.json"))
        assert r["observed"].get("take_profit_2") == 1, \
            f"같은 디렉터리의 장부를 못 찾았다: {r['observed']}"
        assert r["sources"]["take_profit_2"] == ["all_trades"], r["sources"]

    def test_env이_없으면_C1을_0건으로_읽지_않게_경고한다(self):
        """🔴 2026-10-11에 실제로 헷갈렸다. 워크트리(.env 없음)에서 돌리니 C1이
        "0건"으로 나왔는데 직전 기록은 21건이었다. 문제가 사라진 게 아니라
        **대조할 목록이 비어 있었다.** C5가 앓던 '조용한 0건'과 같은 병이다.
        """
        from audit_config_wiring import env_file_missing, ENV_PATH
        import os

        assert env_file_missing() == (not os.path.exists(ENV_PATH)), \
            "`.env` 부재 판정이 실제 파일 상태와 다르다"
        src = open("scripts/audit_config_wiring.py", encoding="utf-8").read()
        assert "검사 불가" in src, "C1이 '0건'과 '확인 안 함'을 구분해 출력해야 한다"
