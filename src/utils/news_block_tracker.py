# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/utils/news_block_tracker.py

"""
P1-509: 뉴스 필터 차단 계측 모듈

- BUY 신호가 뉴스 필터로 차단될 때 이벤트 기록
- daily_report용 통계 집계 제공
- 민감정보 기록 금지 (API 키, 토큰, 뉴스 전문 등)
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict

from src.config.paths import DB_DIR


@dataclass
class NewsBlockEvent:
    """뉴스 필터 차단 이벤트"""
    timestamp: str
    symbol: str
    intended_action: str  # BUY
    blocked_by: str  # NEWS_FILTER
    effective_buy_krw: float
    min_order_krw: float
    can_buy: bool  # 최소 주문 충족 여부
    news_count_total: int
    news_count_negative: int
    decision_confidence: float
    trend: str
    rsi: float
    ma_alignment: str
    block_reason: str  # 차단 사유 요약


class NewsBlockTracker:
    """
    뉴스 필터 차단 이벤트 추적기

    저장 위치: archive/db/news_blocked_events.json
    """

    def __init__(self, data_dir: str = None):
        self.data_dir = data_dir or DB_DIR
        self.events_file = os.path.join(self.data_dir, "news_blocked_events.json")
        os.makedirs(self.data_dir, exist_ok=True)

    def record_block(
        self,
        symbol: str,
        effective_buy_krw: float,
        min_order_krw: float,
        news_count_total: int,
        news_count_negative: int,
        decision_confidence: float,
        trend: str,
        rsi: float,
        ma_alignment: str,
        block_reason: str,
    ) -> None:
        """
        뉴스 차단 이벤트 기록

        민감정보 기록 금지: API 키, 토큰, 뉴스 전문 등
        """
        event = NewsBlockEvent(
            timestamp=datetime.now().isoformat(),
            symbol=symbol,
            intended_action="BUY",
            blocked_by="NEWS_FILTER",
            effective_buy_krw=effective_buy_krw,
            min_order_krw=min_order_krw,
            can_buy=effective_buy_krw >= min_order_krw,
            news_count_total=news_count_total,
            news_count_negative=news_count_negative,
            decision_confidence=decision_confidence,
            trend=trend,
            rsi=rsi,
            ma_alignment=ma_alignment,
            block_reason=block_reason[:200] if block_reason else "",  # 길이 제한
        )

        # 로그 출력 (요약 1줄)
        print(f"[NewsFilter][BLOCK] BUY blocked | krw={effective_buy_krw:,.0f} | neg_news={news_count_negative}/{news_count_total} | confidence={decision_confidence*100:.0f}%")

        # 파일에 추가
        self._append_event(event)

    def _append_event(self, event: NewsBlockEvent) -> None:
        """이벤트를 파일에 추가"""
        events = self._load_events()
        events.append(asdict(event))

        # 최근 30일 데이터만 유지 (파일 크기 관리)
        cutoff = (datetime.now() - timedelta(days=30)).isoformat()
        events = [e for e in events if e.get("timestamp", "") >= cutoff]

        self._save_events(events)

    def _load_events(self) -> List[Dict]:
        """저장된 이벤트 로드"""
        if not os.path.exists(self.events_file):
            return []

        try:
            with open(self.events_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return []

    def _save_events(self, events: List[Dict]) -> None:
        """이벤트 저장"""
        try:
            with open(self.events_file, "w", encoding="utf-8") as f:
                json.dump(events, f, ensure_ascii=False, indent=2)
        except IOError as e:
            print(f"[NewsBlockTracker] 저장 실패: {e}")

    def get_stats(self, hours: int = 24) -> Dict[str, Any]:
        """
        지정 기간 통계 반환

        Returns:
            {
                "period_hours": 24,
                "total_buy_signals": N,  # 뉴스 차단된 BUY 신호 수
                "blocked_by_news": M,
                "block_ratio": M / N (0~1),
                "total_blocked_krw": float,
                "avg_blocked_krw": float,
                "min_blocked_krw": float,
                "max_blocked_krw": float,
                "events": [...]  # 상세 이벤트 목록
            }
        """
        cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
        all_events = self._load_events()

        # 기간 내 이벤트 필터링
        events = [e for e in all_events if e.get("timestamp", "") >= cutoff]

        if not events:
            return {
                "period_hours": hours,
                "total_buy_signals": 0,
                "blocked_by_news": 0,
                "block_ratio": 0.0,
                "total_blocked_krw": 0.0,
                "avg_blocked_krw": 0.0,
                "min_blocked_krw": 0.0,
                "max_blocked_krw": 0.0,
                "events": [],
            }

        blocked_krw_list = [e.get("effective_buy_krw", 0) for e in events]
        total_blocked = sum(blocked_krw_list)

        return {
            "period_hours": hours,
            "total_buy_signals": len(events),  # 현재는 차단된 것만 기록
            "blocked_by_news": len(events),
            "block_ratio": 1.0,  # 100% (차단된 것만 기록하므로)
            "total_blocked_krw": total_blocked,
            "avg_blocked_krw": total_blocked / len(events) if events else 0,
            "min_blocked_krw": min(blocked_krw_list) if blocked_krw_list else 0,
            "max_blocked_krw": max(blocked_krw_list) if blocked_krw_list else 0,
            "events": events,
        }

    def print_stats(self, hours: int = 24) -> str:
        """
        통계를 문자열로 반환 (daily_report용)
        """
        stats = self.get_stats(hours)

        lines = [
            "[News Filter – BUY Block Summary]",
            "-" * 60,
            f"- period: last {stats['period_hours']}h",
            f"- blocked_by_news: {stats['blocked_by_news']}",
            f"- total_blocked_krw: ₩{stats['total_blocked_krw']:,.0f}",
            f"- avg_blocked_krw: ₩{stats['avg_blocked_krw']:,.0f}",
            f"- min/max_blocked_krw: ₩{stats['min_blocked_krw']:,.0f} / ₩{stats['max_blocked_krw']:,.0f}",
        ]

        return "\n".join(lines)


# 싱글톤 인스턴스
_tracker_instance: Optional[NewsBlockTracker] = None


def get_news_block_tracker(data_dir: str = "data") -> NewsBlockTracker:
    """뉴스 차단 추적기 인스턴스 반환"""
    global _tracker_instance
    if _tracker_instance is None:
        _tracker_instance = NewsBlockTracker(data_dir)
    return _tracker_instance


# CLI 테스트용
if __name__ == "__main__":
    tracker = get_news_block_tracker()

    # 테스트 이벤트 기록
    tracker.record_block(
        symbol="KRW-BTC",
        effective_buy_krw=5986,
        min_order_krw=5000,
        news_count_total=8,
        news_count_negative=2,
        decision_confidence=0.75,
        trend="UPTREND",
        rsi=45.2,
        ma_alignment="BULLISH",
        block_reason="악재 뉴스 2건 감지 - 매수 차단",
    )

    # 통계 출력
    print("\n" + tracker.print_stats(24))
