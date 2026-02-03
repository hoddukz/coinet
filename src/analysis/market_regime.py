# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/analysis/market_regime.py
"""
Phase 4 Market Regime Trigger

"이제 공격해도 된다"를 감으로 판단하지 않게 만드는 장치

사용법:
    from src.analysis.market_regime import check_market_regime

    allowed, metrics = check_market_regime(trades)
    if allowed:
        # Phase 4 공격 로직 활성화
"""

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Tuple, Optional

# 타임존
KST = timezone(timedelta(hours=9))

# 기본 설정 (환경변수로 오버라이드 가능)
DEFAULT_MIN_TRADES = 30  # 최소 분석 거래 수
DEFAULT_LIMIT_TP_THRESHOLD = 0.15  # LIMIT_TP 비율 >= 15%
DEFAULT_TIMEOUT_MFE_THRESHOLD = 0.015  # TIMEOUT 평균 MFE >= 1.5%
DEFAULT_SL_RATIO_MAX = 0.25  # SL 비율 <= 25%
DEFAULT_BE_RATIO_MAX = 0.30  # BE 비율 <= 30% (보수적)


@dataclass
class MarketRegime:
    """시장 레짐 상태"""
    allowed: bool  # 공격 허가 여부
    reason: str  # 판단 사유

    # 핵심 지표
    total_trades: int
    limit_tp_ratio: float  # LIMIT_TP / TOTAL
    timeout_avg_mfe: float  # avg(mfe_pct where exit=TIMEOUT)
    be_ratio: float  # BE / TOTAL
    sl_ratio: float  # SL / TOTAL

    # 세부 카운트
    limit_tp_count: int
    timeout_count: int
    be_count: int
    sl_count: int
    other_count: int

    # 메타
    analyzed_at: str

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "total_trades": self.total_trades,
            "metrics": {
                "limit_tp_ratio": round(self.limit_tp_ratio, 4),
                "timeout_avg_mfe": round(self.timeout_avg_mfe, 4),
                "be_ratio": round(self.be_ratio, 4),
                "sl_ratio": round(self.sl_ratio, 4),
            },
            "counts": {
                "limit_tp": self.limit_tp_count,
                "timeout": self.timeout_count,
                "be": self.be_count,
                "sl": self.sl_count,
                "other": self.other_count,
            },
            "analyzed_at": self.analyzed_at,
        }

    def summary(self) -> str:
        """한 줄 요약"""
        status = "ATTACK_ALLOWED" if self.allowed else "DEFENSE_MODE"
        return (
            f"[REGIME] {status} | "
            f"TP:{self.limit_tp_ratio*100:.1f}% "
            f"SL:{self.sl_ratio*100:.1f}% "
            f"BE:{self.be_ratio*100:.1f}% "
            f"TO_MFE:{self.timeout_avg_mfe*100:.2f}% "
            f"(n={self.total_trades})"
        )


def _get_config() -> dict:
    """환경변수에서 설정 로드"""
    return {
        "min_trades": int(os.getenv("REGIME_MIN_TRADES", DEFAULT_MIN_TRADES)),
        "limit_tp_threshold": float(os.getenv("REGIME_LIMIT_TP_THRESHOLD", DEFAULT_LIMIT_TP_THRESHOLD)),
        "timeout_mfe_threshold": float(os.getenv("REGIME_TIMEOUT_MFE_THRESHOLD", DEFAULT_TIMEOUT_MFE_THRESHOLD)),
        "sl_ratio_max": float(os.getenv("REGIME_SL_RATIO_MAX", DEFAULT_SL_RATIO_MAX)),
        "be_ratio_max": float(os.getenv("REGIME_BE_RATIO_MAX", DEFAULT_BE_RATIO_MAX)),
    }


def check_market_regime(
    trades: List[dict],
    min_trades: Optional[int] = None,
    limit_tp_threshold: Optional[float] = None,
    timeout_mfe_threshold: Optional[float] = None,
    sl_ratio_max: Optional[float] = None,
) -> MarketRegime:
    """
    시장 레짐 판단

    Args:
        trades: 거래 히스토리 리스트 (position_history.json의 records)
        min_trades: 최소 거래 수 (기본 30)
        limit_tp_threshold: LIMIT_TP 비율 임계값 (기본 0.15)
        timeout_mfe_threshold: TIMEOUT 평균 MFE 임계값 (기본 0.015)
        sl_ratio_max: SL 비율 상한 (기본 0.25)

    Returns:
        MarketRegime: 레짐 판단 결과
    """
    config = _get_config()
    min_trades = min_trades or config["min_trades"]
    limit_tp_threshold = limit_tp_threshold or config["limit_tp_threshold"]
    timeout_mfe_threshold = timeout_mfe_threshold or config["timeout_mfe_threshold"]
    sl_ratio_max = sl_ratio_max or config["sl_ratio_max"]
    be_ratio_max = config["be_ratio_max"]

    now = datetime.now(KST).isoformat()
    n = len(trades)

    # 데이터 부족
    if n < min_trades:
        return MarketRegime(
            allowed=False,
            reason=f"INSUFFICIENT_DATA: {n}/{min_trades}",
            total_trades=n,
            limit_tp_ratio=0,
            timeout_avg_mfe=0,
            be_ratio=0,
            sl_ratio=0,
            limit_tp_count=0,
            timeout_count=0,
            be_count=0,
            sl_count=0,
            other_count=0,
            analyzed_at=now,
        )

    # 청산 사유별 카운트
    limit_tp_count = 0
    timeout_count = 0
    be_count = 0
    sl_count = 0
    other_count = 0
    timeout_mfe_list = []

    for t in trades:
        exit_reason = t.get("exit_reason", "").lower()
        mfe = t.get("mfe_pct") or 0

        # 청산 사유 분류 (다양한 표기 대응)
        if exit_reason in ("limit_tp", "take_profit", "tp", "limit_take_profit"):
            limit_tp_count += 1
        elif exit_reason in ("timeout", "max_hold", "expired"):
            timeout_count += 1
            timeout_mfe_list.append(mfe)
        elif exit_reason in ("be", "breakeven", "본절"):
            be_count += 1
        elif exit_reason in ("sl", "stop_loss", "손절"):
            sl_count += 1
        else:
            other_count += 1

    # 비율 계산
    limit_tp_ratio = limit_tp_count / n if n > 0 else 0
    be_ratio = be_count / n if n > 0 else 0
    sl_ratio = sl_count / n if n > 0 else 0
    timeout_avg_mfe = sum(timeout_mfe_list) / len(timeout_mfe_list) if timeout_mfe_list else 0

    # 공격 허가 조건 판단
    reasons = []
    allowed = True

    if limit_tp_ratio < limit_tp_threshold:
        allowed = False
        reasons.append(f"TP_LOW({limit_tp_ratio*100:.1f}%<{limit_tp_threshold*100:.0f}%)")

    if timeout_mfe_list and timeout_avg_mfe < timeout_mfe_threshold:
        allowed = False
        reasons.append(f"TO_MFE_LOW({timeout_avg_mfe*100:.2f}%<{timeout_mfe_threshold*100:.1f}%)")

    if sl_ratio > sl_ratio_max:
        allowed = False
        reasons.append(f"SL_HIGH({sl_ratio*100:.1f}%>{sl_ratio_max*100:.0f}%)")

    if be_ratio > be_ratio_max:
        allowed = False
        reasons.append(f"BE_HIGH({be_ratio*100:.1f}%>{be_ratio_max*100:.0f}%)")

    reason = "ALL_CLEAR" if allowed else " | ".join(reasons)

    return MarketRegime(
        allowed=allowed,
        reason=reason,
        total_trades=n,
        limit_tp_ratio=limit_tp_ratio,
        timeout_avg_mfe=timeout_avg_mfe,
        be_ratio=be_ratio,
        sl_ratio=sl_ratio,
        limit_tp_count=limit_tp_count,
        timeout_count=timeout_count,
        be_count=be_count,
        sl_count=sl_count,
        other_count=other_count,
        analyzed_at=now,
    )


def load_trades_from_history(history_file: str, track: str = "SHORT", limit: int = 50) -> List[dict]:
    """
    position_history.json에서 최근 N개 거래 로드

    Args:
        history_file: 히스토리 파일 경로
        track: 트랙 필터 (SHORT/LONG/ALL)
        limit: 최근 N개 (기본 50)

    Returns:
        거래 리스트 (최근 것부터)
    """
    try:
        if not os.path.exists(history_file):
            return []

        with open(history_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        records = data.get("records", [])

        # P1-623: 청산된 거래만 필터 (BUY 이벤트/미청산 레코드 제외)
        records = [r for r in records if r.get("exit_reason") and r.get("exit_time")]

        # 트랙 필터
        if track.upper() != "ALL":
            records = [r for r in records if r.get("track", "").upper() == track.upper()]

        # 최근 N개
        return records[-limit:]

    except Exception as e:
        print(f"[REGIME] history load failed: {e}")
        return []


# CLI 실행용
if __name__ == "__main__":
    import sys

    # 기본 경로
    PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ARCHIVE_DIR = os.getenv("ARCHIVE_DIR", "archive")
    HISTORY_FILE = os.path.join(PROJECT_ROOT, ARCHIVE_DIR, "db", "position_history.json")

    print(f"[REGIME] Loading from: {HISTORY_FILE}")

    trades = load_trades_from_history(HISTORY_FILE, track="SHORT", limit=50)
    regime = check_market_regime(trades)

    print(regime.summary())
    print()
    print(json.dumps(regime.to_dict(), indent=2, ensure_ascii=False))
