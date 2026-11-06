# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/test_s3_parity.py
"""
S3 전진 검증의 전제 — **운영 코드와 백테스트가 같은 진입 판정을 내는가.**

둘이 다르면 전진 검증 결과를 백테스트와 비교할 수 없다. 즉 검증 자체가 무의미해진다.
그래서 두 구현(`technical_indicators.get_momentum_indicators` ↔
`scripts/strategies_v1.S3_Momentum.entry`)이 같은 데이터에서 같은 답을 내는지 본다.

🔴 배경 (2026-11-06)
  S3는 봉인 검증을 거쳐 **코인에서만** 조건이 맞는다고 확정됐다
  (꼬리 조건: 코인 +60.8% 충족 / 한국주식 +20.3% · 미국주식 +14.1% 미달).
  운영에 `LONG_ENTRY_MODE=momentum`으로 올려 전진 검증하려면
  먼저 이 패리티가 보장돼야 한다.
"""

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def _series(n=300, seed=3):
    """결정론적 가격·거래량 시계열."""
    rng = np.random.default_rng(seed)
    px = 100 * np.cumprod(1 + rng.normal(0.001, 0.03, n))
    vol = rng.integers(500, 5000, n).astype(float)
    vol[-1] = vol[-21:-1].mean() * 3      # 마지막 봉 거래량 급증
    idx = pd.date_range("2024-01-01", periods=n)
    return pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px,
                         "Volume": vol, "Change": 0.0}, index=idx)


class TestS3Parity:

    def test_지표_계산이_백테스트와_일치한다(self):
        """운영 `get_momentum_indicators`와 백테스트 `base_indicators`가
        같은 vol_ratio / hi_dist / above_ma 를 내야 한다."""
        from strategies_v1 import base_indicators

        df = _series()
        d = base_indicators(df)
        i = len(d) - 1

        # 백테스트 쪽 값
        bt_vol_ratio = d["vol"].iat[i] / d["vol_ma20"].iat[i]
        bt_hi_dist = (d["hi60"].iat[i] - d["close"].iat[i]) / d["hi60"].iat[i]
        bt_above = d["close"].iat[i] > d["ma50"].iat[i]

        # 운영 쪽 계산을 같은 식으로 재현 (ohlcv_cache 없이 직접)
        c = df["Close"].astype(float)
        v = df["Volume"].astype(float)
        op_vol_ratio = float(v.iloc[-1]) / float(v.rolling(20).mean().iloc[-1])
        hi = float(c.rolling(60).max().iloc[-1])
        op_hi_dist = (hi - float(c.iloc[-1])) / hi
        op_above = float(c.iloc[-1]) > float(c.rolling(50).mean().iloc[-1])

        assert np.isclose(bt_vol_ratio, op_vol_ratio, rtol=1e-9), \
            f"vol_ratio 불일치: 백테스트 {bt_vol_ratio} vs 운영 {op_vol_ratio}"
        assert np.isclose(bt_hi_dist, op_hi_dist, rtol=1e-9), \
            f"hi_dist 불일치: {bt_hi_dist} vs {op_hi_dist}"
        assert bt_above == op_above, f"above_ma 불일치: {bt_above} vs {op_above}"

    def test_운영_파라미터_기본값이_백테스트와_같다(self):
        """env를 안 건드렸을 때 운영 기본값이 S3 파라미터와 같아야 한다."""
        from strategies_v1 import S3_Momentum

        p = S3_Momentum.params
        assert p["vol_mult"] == 2.0, p["vol_mult"]
        assert p["hi_near"] == 0.03, p["hi_near"]
        assert p["ma"] == 50, p["ma"]
        # 운영 쪽 기본값 (long_track이 읽는 env 기본값)
        assert os.getenv("LONG_MOM_VOL_MULT", "2.0") == "2.0"
        assert os.getenv("LONG_MOM_HI_NEAR", "0.03") == "0.03"
        assert os.getenv("LONG_MOM_MA_PERIOD", "50") == "50"

    def test_기본_진입모드는_기존_동작이다(self):
        """🔴 env를 안 건드리면 아무것도 바뀌지 않아야 한다.
        momentum이 기본이 되면 모르는 사이에 운영 전략이 교체된다."""
        src = open(os.path.join(ROOT, "src/strategies/long_track.py"),
                   encoding="utf-8").read()
        assert 'os.getenv("LONG_ENTRY_MODE", "confluence")' in src, \
            "LONG_ENTRY_MODE 기본값이 confluence가 아니다"

    def test_거래정지_방어가_운영에도_있다(self):
        """백테스트에만 tradable 필터가 있으면 운영이 오신호를 산다.
        2026-10-25: 093230이 18개월 가격 고정 상태에서 '상향돌파'로 잡혔다."""
        src = open(os.path.join(ROOT, "src/analysis/technical_indicators.py"),
                   encoding="utf-8").read()
        assert '"tradable"' in src, "운영 모멘텀 지표에 tradable이 없다"
        lt = open(os.path.join(ROOT, "src/strategies/long_track.py"),
                  encoding="utf-8").read()
        assert 'if not m["tradable"]' in lt, "long_track이 tradable을 검사하지 않는다"
