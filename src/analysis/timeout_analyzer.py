# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/analysis/timeout_analyzer.py
"""
Phase 4 TIMEOUT 사후 평가기

"TIMEOUT이 진짜 실패였는지" 판별하는 Phase 4 핵심 근거

분류:
- MISS_BY_TIME: 시간만 부족 (MFE >= target * 0.8)
- PARTIAL_SUCCESS: 일부 성공 (MFE >= 1.5%)
- BAD_ENTRY: 진입 자체가 나빴음

사용법:
    from src.analysis.timeout_analyzer import analyze_timeouts

    analysis = analyze_timeouts(trades)
    print(analysis.summary())
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional

# 타임존
KST = timezone(timedelta(hours=9))

# 분류 기준 (환경변수로 오버라이드 가능)
DEFAULT_MISS_BY_TIME_RATIO = 0.8  # MFE >= target * 0.8 → 시간만 부족
DEFAULT_PARTIAL_MFE_THRESHOLD = 0.015  # MFE >= 1.5% → 부분 성공


@dataclass
class TimeoutCase:
    """개별 TIMEOUT 케이스"""
    exit_time: str
    symbol: str
    mfe_pct: float
    target_tp_pct: float
    category: str  # MISS_BY_TIME, PARTIAL_SUCCESS, BAD_ENTRY
    ratio: float  # mfe / target (0 if no target)
    entry_rsi: Optional[float] = None
    pnl: Optional[float] = None


@dataclass
class TimeoutAnalysis:
    """TIMEOUT 분석 결과"""
    total_timeouts: int

    # 분류별 카운트
    miss_by_time: int  # 시간만 부족했던 케이스
    partial_success: int  # 일부 성공
    bad_entry: int  # 진입 자체가 나빴음

    # 비율
    miss_ratio: float
    partial_ratio: float
    bad_ratio: float

    # 통계
    avg_mfe: float
    avg_target: float
    avg_ratio: float  # avg(mfe/target)

    # 상세 케이스
    cases: List[TimeoutCase] = field(default_factory=list)

    # 메타
    analyzed_at: str = ""

    def to_dict(self) -> dict:
        return {
            "total_timeouts": self.total_timeouts,
            "classification": {
                "miss_by_time": self.miss_by_time,
                "partial_success": self.partial_success,
                "bad_entry": self.bad_entry,
            },
            "ratios": {
                "miss_ratio": round(self.miss_ratio, 4),
                "partial_ratio": round(self.partial_ratio, 4),
                "bad_ratio": round(self.bad_ratio, 4),
            },
            "statistics": {
                "avg_mfe": round(self.avg_mfe, 4),
                "avg_target": round(self.avg_target, 4),
                "avg_ratio": round(self.avg_ratio, 4),
            },
            "analyzed_at": self.analyzed_at,
        }

    def summary(self) -> str:
        """한 줄 요약"""
        if self.total_timeouts == 0:
            return "[TIMEOUT_ANALYSIS] No timeouts to analyze"

        return (
            f"[TIMEOUT_ANALYSIS] n={self.total_timeouts} | "
            f"MISS:{self.miss_by_time}({self.miss_ratio*100:.0f}%) "
            f"PARTIAL:{self.partial_success}({self.partial_ratio*100:.0f}%) "
            f"BAD:{self.bad_entry}({self.bad_ratio*100:.0f}%) | "
            f"avgMFE:{self.avg_mfe*100:.2f}%"
        )

    def get_insights(self) -> List[str]:
        """Phase 4를 위한 인사이트"""
        insights = []

        if self.total_timeouts == 0:
            return ["데이터 부족: TIMEOUT 케이스 없음"]

        # 시간만 부족한 케이스가 많으면
        if self.miss_ratio >= 0.3:
            insights.append(
                f"💡 TIMEOUT의 {self.miss_ratio*100:.0f}%가 목표 근처까지 도달 → "
                f"TIMEOUT 연장 또는 부분 청산 고려"
            )

        # 부분 성공이 많으면
        if self.partial_ratio >= 0.4:
            insights.append(
                f"💡 {self.partial_ratio*100:.0f}%가 부분 성공 → "
                f"트레일링 스탑 조기 활성화 고려"
            )

        # 진입 자체가 나쁜 케이스가 많으면
        if self.bad_ratio >= 0.5:
            insights.append(
                f"⚠️ {self.bad_ratio*100:.0f}%가 진입 실패 → "
                f"진입 조건 강화 필요"
            )

        # 평균 MFE vs Target 비교
        if self.avg_target > 0 and self.avg_ratio >= 0.6:
            insights.append(
                f"📊 평균적으로 목표의 {self.avg_ratio*100:.0f}%까지 도달 → "
                f"목표가 약간 높을 수 있음"
            )

        if not insights:
            insights.append("✅ TIMEOUT 패턴 특이점 없음")

        return insights


def _get_config() -> dict:
    """환경변수에서 설정 로드"""
    return {
        "miss_by_time_ratio": float(os.getenv("TIMEOUT_MISS_RATIO", DEFAULT_MISS_BY_TIME_RATIO)),
        "partial_mfe_threshold": float(os.getenv("TIMEOUT_PARTIAL_MFE", DEFAULT_PARTIAL_MFE_THRESHOLD)),
    }


def _classify_timeout(
    mfe_pct: float,
    target_tp_pct: float,
    miss_ratio_threshold: float,
    partial_mfe_threshold: float,
) -> str:
    """TIMEOUT 케이스 분류"""
    # 타겟이 있고, MFE가 타겟의 80% 이상이면 → 시간만 부족
    if target_tp_pct and target_tp_pct > 0:
        if mfe_pct >= target_tp_pct * miss_ratio_threshold:
            return "MISS_BY_TIME"

    # MFE가 1.5% 이상이면 → 부분 성공
    if mfe_pct >= partial_mfe_threshold:
        return "PARTIAL_SUCCESS"

    # 그 외 → 진입이 나빴음
    return "BAD_ENTRY"


def analyze_timeouts(
    trades: List[dict],
    miss_ratio_threshold: Optional[float] = None,
    partial_mfe_threshold: Optional[float] = None,
    include_cases: bool = True,
) -> TimeoutAnalysis:
    """
    TIMEOUT 거래 분석

    Args:
        trades: 거래 히스토리 리스트
        miss_ratio_threshold: MISS_BY_TIME 판정 기준 (기본 0.8)
        partial_mfe_threshold: PARTIAL_SUCCESS 판정 MFE (기본 0.015)
        include_cases: 개별 케이스 포함 여부

    Returns:
        TimeoutAnalysis: 분석 결과
    """
    config = _get_config()
    miss_ratio_threshold = miss_ratio_threshold or config["miss_by_time_ratio"]
    partial_mfe_threshold = partial_mfe_threshold or config["partial_mfe_threshold"]

    now = datetime.now(KST).isoformat()

    # TIMEOUT 거래만 필터
    timeout_trades = [
        t for t in trades
        if t.get("exit_reason", "").lower() in ("timeout", "max_hold", "expired")
    ]

    n = len(timeout_trades)
    if n == 0:
        return TimeoutAnalysis(
            total_timeouts=0,
            miss_by_time=0,
            partial_success=0,
            bad_entry=0,
            miss_ratio=0,
            partial_ratio=0,
            bad_ratio=0,
            avg_mfe=0,
            avg_target=0,
            avg_ratio=0,
            cases=[],
            analyzed_at=now,
        )

    # 분류
    miss_count = 0
    partial_count = 0
    bad_count = 0
    mfe_list = []
    target_list = []
    ratio_list = []
    cases = []

    for t in timeout_trades:
        mfe = t.get("mfe_pct") or 0
        target = t.get("target_tp_pct") or 0
        ratio = mfe / target if target > 0 else 0

        category = _classify_timeout(mfe, target, miss_ratio_threshold, partial_mfe_threshold)

        if category == "MISS_BY_TIME":
            miss_count += 1
        elif category == "PARTIAL_SUCCESS":
            partial_count += 1
        else:
            bad_count += 1

        mfe_list.append(mfe)
        if target > 0:
            target_list.append(target)
            ratio_list.append(ratio)

        if include_cases:
            cases.append(TimeoutCase(
                exit_time=t.get("exit_time", ""),
                symbol=t.get("symbol", ""),
                mfe_pct=mfe,
                target_tp_pct=target,
                category=category,
                ratio=ratio,
                entry_rsi=t.get("entry_rsi"),
                pnl=t.get("pnl"),
            ))

    # 통계 계산
    avg_mfe = sum(mfe_list) / len(mfe_list) if mfe_list else 0
    avg_target = sum(target_list) / len(target_list) if target_list else 0
    avg_ratio = sum(ratio_list) / len(ratio_list) if ratio_list else 0

    return TimeoutAnalysis(
        total_timeouts=n,
        miss_by_time=miss_count,
        partial_success=partial_count,
        bad_entry=bad_count,
        miss_ratio=miss_count / n if n > 0 else 0,
        partial_ratio=partial_count / n if n > 0 else 0,
        bad_ratio=bad_count / n if n > 0 else 0,
        avg_mfe=avg_mfe,
        avg_target=avg_target,
        avg_ratio=avg_ratio,
        cases=cases,
        analyzed_at=now,
    )


def analyze_timeout_by_rsi(trades: List[dict]) -> Dict[str, dict]:
    """
    RSI 구간별 TIMEOUT 분석 (Phase 4 Feature Engineering)

    Args:
        trades: 거래 히스토리

    Returns:
        RSI 구간별 통계
    """
    # RSI 구간 정의
    buckets = {
        "oversold_30": {"range": (0, 30), "trades": [], "mfe_list": []},
        "low_30_40": {"range": (30, 40), "trades": [], "mfe_list": []},
        "mid_40_50": {"range": (40, 50), "trades": [], "mfe_list": []},
        "high_50_60": {"range": (50, 60), "trades": [], "mfe_list": []},
        "overbought_60": {"range": (60, 100), "trades": [], "mfe_list": []},
        "unknown": {"range": None, "trades": [], "mfe_list": []},
    }

    timeout_trades = [
        t for t in trades
        if t.get("exit_reason", "").lower() in ("timeout", "max_hold", "expired")
    ]

    for t in timeout_trades:
        rsi = t.get("entry_rsi")
        mfe = t.get("mfe_pct") or 0

        if rsi is None:
            buckets["unknown"]["trades"].append(t)
            buckets["unknown"]["mfe_list"].append(mfe)
            continue

        for key, bucket in buckets.items():
            if bucket["range"] is None:
                continue
            low, high = bucket["range"]
            if low <= rsi < high:
                bucket["trades"].append(t)
                bucket["mfe_list"].append(mfe)
                break

    # 결과 정리
    result = {}
    for key, bucket in buckets.items():
        n = len(bucket["trades"])
        avg_mfe = sum(bucket["mfe_list"]) / n if n > 0 else 0
        result[key] = {
            "count": n,
            "avg_mfe": round(avg_mfe, 4),
            "range": bucket["range"],
        }

    return result


# CLI 실행용
if __name__ == "__main__":
    import sys

    # 기본 경로
    PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ARCHIVE_DIR = os.getenv("ARCHIVE_DIR", "archive")
    HISTORY_FILE = os.path.join(PROJECT_ROOT, ARCHIVE_DIR, "db", "position_history.json")

    print(f"[TIMEOUT_ANALYZER] Loading from: {HISTORY_FILE}")

    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        trades = data.get("records", [])

        # P1-623: 청산된 거래만 필터 (BUY 이벤트/미청산 레코드 제외)
        trades = [t for t in trades if t.get("exit_reason") and t.get("exit_time")]

        # SHORT만 필터
        trades = [t for t in trades if t.get("track", "").upper() == "SHORT"]

        print(f"[TIMEOUT_ANALYZER] Total SHORT trades: {len(trades)}")

        analysis = analyze_timeouts(trades)
        print()
        print(analysis.summary())
        print()

        # 인사이트
        print("=== Insights ===")
        for insight in analysis.get_insights():
            print(insight)
        print()

        # RSI 구간별 분석
        print("=== RSI Bucket Analysis ===")
        rsi_analysis = analyze_timeout_by_rsi(trades)
        for bucket, stats in rsi_analysis.items():
            if stats["count"] > 0:
                print(f"  {bucket}: n={stats['count']}, avgMFE={stats['avg_mfe']*100:.2f}%")

        print()
        print(json.dumps(analysis.to_dict(), indent=2, ensure_ascii=False))

    except FileNotFoundError:
        print(f"[ERROR] File not found: {HISTORY_FILE}")
    except Exception as e:
        print(f"[ERROR] {e}")
