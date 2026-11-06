# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_label_integrity.py
"""
라벨이 설정값과 어긋나지 않는지 검사한다.

🔴 배경 (2026-10-11)
LONG 진입 로그가 `"200MA↑"`, `"[200MA] 200일 MA 하회"`를 찍고 변수명도 `ma_200`이었다.
그런데 실제 기간은 **50일**이었다 — `LONG_MA_PERIOD`가 .env·컨테이너 모두 미설정이라
코드 기본값 50이 쓰였다. **7개월간 로그가 거짓을 말했다.**

같은 뿌리의 라벨 오류가 하루에 네 건 나왔다:
    "200MA"            → 실제 50일
    "SL 기본 15%"       → 실제 5% (.env가 덮음)
    "ARCHIVE_DIR 분리"  → 실제 공유
    "A는 rule"          → 리포 .env는 ai

공통점: **라벨을 손으로 적었다.** 설정이 바뀌어도 라벨은 안 바뀐다.

→ 규칙: **라벨은 값에서 만든다.** `f"MA{period}"`처럼 설정을 끼워 넣으면
  어긋날 수 없다. 이 테스트가 그 규칙을 지킨다.
"""

import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _code_lines(src):
    """주석을 뺀 코드 줄만 돌려준다 (주석에 적힌 과거 사례는 검사 대상이 아니다)."""
    out = []
    for ln in src.split("\n"):
        s = ln.strip()
        if s.startswith("#"):
            continue
        out.append(ln)
    return out


class TestMaLabelIntegrity:

    def test_LONG_로그에_MA기간을_손으로_적지_않는다(self):
        """`"200MA="` 처럼 숫자가 박힌 라벨이 코드에 있으면 설정과 어긋난다."""
        code = "\n".join(_code_lines(_read("src/strategies/long_track.py")))
        bad = re.findall(r'"[^"]*?(?<![{\w])\d{2,4}\s?(?:MA|ma)[^"]*?"', code)
        bad += re.findall(r'"[^"]*?\d{2,4}일\s?MA[^"]*?"', code)
        assert not bad, (
            f"MA 기간을 라벨에 손으로 적었다: {bad}\n"
            'f"MA{period}" 처럼 설정값에서 만들 것 '
            "(2026-10-11: 로그는 200MA인데 실제는 50일이었다)"
        )

    def test_지표가_MA기간을_함께_돌려준다(self):
        """호출자가 라벨을 값에서 만들 수 있어야 한다 → `period`를 함께 준다."""
        src = _read("src/analysis/technical_indicators.py")
        assert '"period": ma_period' in src, (
            "get_long_entry_indicators의 ma_trend에 period가 없다 — "
            "호출자가 기간을 추측하게 되면 라벨이 또 어긋난다"
        )

    def test_LONG이_지표의_period를_라벨에_쓴다(self):
        """`self.ma_period`만 믿지 않고 **지표가 돌려준 period**를 쓴다.
        둘이 어긋나는 경우(데이터 부족으로 다른 기간이 쓰인 경우)를 잡기 위해."""
        src = _read("src/strategies/long_track.py")
        assert 'ma_trend_data.get("period"' in src, (
            "지표가 돌려준 period를 라벨에 쓰지 않는다"
        )

    def test_옛_키_이름이_남아있지_않다(self):
        """`ma_200` 키가 남아 있으면 '200일'이라는 거짓 정보가 계속 돈다."""
        for rel in ("src/strategies/long_track.py",
                    "src/analysis/technical_indicators.py"):
            code = "\n".join(_code_lines(_read(rel)))
            assert "ma_200" not in code, f"{rel}에 ma_200이 남아 있다"
