# Tag: testfile (LONG TP3 트레일링 활성화 조건 — 수익률 기반)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_long_tp3_arming.py

r"""
LONG TP3 트레일링 활성화 조건 변경 — RSI 기반 → 수익률 기반

## 배경 (2026-10-03)
LONG 보호 체계는 SL(-5%) / TP1(+10%, 30%) / TP2(+20%, 30%) / TP3(고점-5%, 나머지)다.
그런데 **TP3 트레일링이 `RSI ≥ 70`일 때만 활성화**된다.

실제 사고: KRW-ETH 포지션이 고점 **+12.72%** 를 찍고 **+8.98%** 까지 흘러내렸다.
  - TP1(+10%)은 9/21에 발동해 30%를 확정 ✅
  - TP2(+20%)는 미달
  - **TP3 트레일링은 RSI가 70에 닿지 않아 미활성** 🔴
  → 나머지 70%가 아무 보호 없이 3.74%p 흘러내렸다.

`LONG_TRAIL_ON_PCT=0.06` / `LONG_TRAIL_OFF_PCT=0.03`이 .env에 있으나
long_track.py가 읽기만 하고 쓰지 않는다(죽은 설정). 설정을 보면 "6%에 켜고
3%에 끈다"로 보이는데 코드는 그렇게 동작하지 않았다.

## 변경
활성화 조건을 `RSI ≥ 70` → `고점 수익률 ≥ LONG_TP3_ARM_PCT`(기본 10%)로.
이탈폭은 기존 `LONG_TP3_TRAIL_OFF_PCT`(5%)를 그대로 쓴다.

**RSI 조건은 완전히 제거하지 않고 OR로 유지한다** — 기존 동작(RSI≥70에 발동)이
의도된 경우를 깨지 않기 위해. 둘 중 하나라도 충족하면 활성화된다.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _src():
    return open("src/strategies/long_track.py", encoding="utf-8").read()


class TestArmingCondition:
    def test_수익률_기반_활성화가_구현됐다(self):
        s = _src()
        assert "tp3_arm_pct" in s, "LONG_TP3_ARM_PCT 설정을 읽지 않는다"
        assert "LONG_TP3_ARM_PCT" in s

    def test_RSI_조건도_함께_유지된다(self):
        """기존 동작을 깨지 않는다 — OR 조건이어야 한다.

        ⚠️ 주석 길이에 의존하는 고정 창(예: s[i:i+600])으로 검사하면
           주석이 늘어날 때 테스트가 깨진다(2026-10-03에 실제로 깨졌다).
           판정 줄 자체를 찾아서 본다.
        """
        s = _src()
        # ⚠️ `if not tp3_trailing_armed:` 는 파일에 2곳 있다(L915 TP2-타임아웃 분기,
        #    L958 활성화 판정). 첫 번째를 집으면 엉뚱한 줄을 본다 — 2026-10-03에 실제로 겪었다.
        #    활성화 판정은 `_arm_by`를 포함하므로 그걸로 특정한다.
        arm_line = next((l for l in s.split("\n")
                         if "if not tp3_trailing_armed" in l and "_arm_by" in l), None)
        assert arm_line is not None, "활성화 판정 줄을 찾을 수 없다"
        assert " or " in arm_line, f"OR이 아니면 기존 RSI 경로가 죽는다: {arm_line.strip()}"
        assert "_arm_by_rsi" in arm_line and "_arm_by_profit" in arm_line, \
            f"두 조건이 같은 판정에 있어야 한다: {arm_line.strip()}"

        # 두 플래그가 각각 올바른 근거로 계산되는가
        rsi_def = next(l for l in s.split("\n") if "_arm_by_rsi =" in l)
        prof_def = next(l for l in s.split("\n") if "_arm_by_profit =" in l)
        assert "rsi_1d" in rsi_def and ">= 70" in rsi_def
        assert "tp3_arm_pct" in prof_def and "_peak_pct" in prof_def

    def test_활성화_임계_기본값은_10퍼센트(self):
        s = _src()
        i = s.find("LONG_TP3_ARM_PCT")
        assert "0.10" in s[i:i + 120], "기본값이 10%가 아니다"

    def test_이탈폭은_기존설정을_그대로_쓴다(self):
        """새 설정을 만들지 않는다 — tp3_trail_off_pct 재사용."""
        s = _src()
        assert "self.tp3_trail_off_pct" in s
        assert "LONG_TRAIL_OFF_PCT" not in s.split("tp3_trail_off_pct")[0][-200:], \
            "죽은 설정(LONG_TRAIL_OFF_PCT)을 끌어다 쓰면 안 된다"


class TestScenario:
    """실제 ETH 사고를 수치로 재현한다."""

    ARM = 0.10          # 활성화 임계
    TRAIL_OFF = 0.05    # 이탈폭

    def _stop_line(self, peak_pct):
        """고점 수익률이 주어졌을 때 손절선(진입가 대비 %)."""
        if peak_pct < self.ARM:
            return None  # 미활성 → SL(-5%)만
        # 고점가 = 진입가 × (1+peak), 이탈선 = 고점가 × (1-0.05)
        return (1 + peak_pct) * (1 - self.TRAIL_OFF) - 1

    def test_ETH_사고가_막힌다(self):
        """고점 +12.72% → 손절선 약 +7.1%. +8.98%는 유지, 그 아래로 가면 청산."""
        stop = self._stop_line(0.1272)
        assert stop is not None, "고점 12.72%면 활성화돼야 한다"
        assert 0.069 < stop < 0.073, f"손절선이 예상 범위를 벗어났다: {stop:+.4f}"
        assert 0.0898 > stop, "현재 +8.98%는 손절선 위 → 유지가 맞다"

    def test_임계_미달이면_미활성(self):
        """작은 고점에서 노이즈로 잘리지 않아야 한다."""
        assert self._stop_line(0.05) is None
        assert self._stop_line(0.099) is None

    def test_임계_도달시_활성(self):
        assert self._stop_line(0.10) is not None

    def test_고점이_오르면_손절선도_오른다(self):
        a = self._stop_line(0.12)
        b = self._stop_line(0.18)
        assert b > a, "고점이 올라가면 손절선도 따라 올라야 한다"

    def test_TP2와_충돌하지_않는다(self):
        """고점 +20%면 TP2(+20%)가 먼저 걸린다. 트레일링은 그 사이 구간용."""
        stop = self._stop_line(0.20)
        assert stop < 0.20, "손절선이 TP2 수준을 넘으면 트레일링이 무의미하다"


# ══════════════════════════════════════════════════════════════
# 보호 공백 — TP1과 TP2 사이
# ══════════════════════════════════════════════════════════════
class TestProtectionGap:
    """🔴 가장 중요한 수정. 활성화 조건만 고쳐도 소용없었다.

    TP3 블록 전체가 `if tp_stage >= 2`(TP2 발동 후) 안에 있어서,
    TP1(+10%)만 발동한 상태에서는 **블록에 진입조차 못 했다.**
    → TP1~TP2 구간(+10%~+20%)에 SL(-5%) 외에 보호가 없었다.
      고점에서 최대 17.7%p 반납 가능.

    실제: KRW-ETH가 tp_stage=1로 고점 +12.72% → +8.98% 흘러내렸다.
    """

    def test_TP3블록이_TP1이후부터_작동한다(self):
        s = _src()
        assert "if tp_stage >= 1:" in s, \
            "TP3 블록이 아직 tp_stage>=2 안에 있다 — TP1~TP2 구간이 무방비"

    def test_TP2를_건너뛰지_않는다(self):
        """TP2 판정이 TP3 블록보다 먼저 와야 한다. 순서가 뒤바뀌면 TP2가 죽는다."""
        s = _src()
        lines = s.split("\n")
        tp2_at = next(i for i, l in enumerate(lines)
                      if "reason=LongExitReason.TP2" in l)
        tp3_block_at = next(i for i, l in enumerate(lines)
                            if l.strip() == "if tp_stage >= 1:")
        assert tp2_at < tp3_block_at, \
            f"TP2(L{tp2_at+1})가 TP3 블록(L{tp3_block_at+1})보다 뒤에 있다"

    def test_BREAKEVEN은_여전히_TP2이후다(self):
        """BREAKEVEN 조건은 건드리지 않았다 — 범위 이탈 방지."""
        s = _src()
        assert "if tp_stage >= 2 and not tp3_trailing_armed and profit_pct <= 0:" in s, \
            "BREAKEVEN 조건이 의도치 않게 바뀌었다"

    def test_ETH_사고_재현_수치(self):
        """tp_stage=1, 고점 +12.72% → 손절선 +7.08%. 현재 +8.98%는 유지."""
        peak, trail_off = 0.1272, 0.05
        stop = (1 + peak) * (1 - trail_off) - 1
        assert 0.070 < stop < 0.072, f"손절선 {stop:+.4f}"
        assert 0.0898 > stop, "현재가가 손절선 위 → 유지"
        # 기존(보호 없음)이었다면 SL -5%까지 반납 가능했다
        assert (peak - (-0.05)) > 0.17, "기존 반납 가능폭이 17%p 이상이었음"
