# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/news_filter.py

"""
뉴스 필터 모듈
- 암호화폐 뉴스 수집 (RSS)
- 뉴스 영향도 분석 (악재 감지)
- 매수 차단 여부 결정

필터 로직 (v2 - 악재만 차단):
- 악재 뉴스 → 매수 차단 (하락 위험)
- 호재 뉴스 → 통과 (진입 허용)
- 중립 뉴스 → 통과 (진입 허용)
- 뉴스 없음 → 통과 (기술적 분석대로 진입)
"""

import os
import re
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import List, Optional
from dataclasses import dataclass
from enum import Enum


class NewsImpact(Enum):
    """뉴스 영향도"""
    POSITIVE = "positive"   # 호재
    NEGATIVE = "negative"   # 악재
    NEUTRAL = "neutral"     # 중립/무관
    NONE = "none"           # 뉴스 없음


@dataclass
class NewsItem:
    """뉴스 항목"""
    title: str
    link: str
    published: datetime
    source: str
    summary: str = ""


@dataclass
class NewsFilterResult:
    """뉴스 필터 결과"""
    should_block: bool          # 매수 차단 여부
    impact: NewsImpact          # 영향도
    reason: str                 # 차단 이유
    news_items: List[NewsItem]  # 관련 뉴스 목록
    analyzed_at: datetime = None

    def __post_init__(self):
        if self.analyzed_at is None:
            self.analyzed_at = datetime.now()


class NewsCollector:
    """
    암호화폐 뉴스 수집기
    RSS 피드에서 최근 뉴스를 가져옴
    """

    # 암호화폐 뉴스 RSS 피드 목록
    RSS_FEEDS = [
        # 한국 뉴스
        {
            "name": "코인데스크 코리아",
            "url": "https://www.coindeskkorea.com/feed/",
            "lang": "ko",
        },
        {
            "name": "블록미디어",
            "url": "https://www.blockmedia.co.kr/feed/",
            "lang": "ko",
        },
        # 글로벌 뉴스
        {
            "name": "CoinDesk",
            "url": "https://www.coindesk.com/arc/outboundfeeds/rss/",
            "lang": "en",
        },
    ]

    def __init__(self, timeout: int = 10):
        self.timeout = timeout

    def fetch_news(
        self,
        hours: int = 24,
        keywords: List[str] = None
    ) -> List[NewsItem]:
        """
        최근 뉴스 수집

        Args:
            hours: 최근 몇 시간 이내 뉴스
            keywords: 필터링할 키워드 (예: ["비트코인", "BTC"])

        Returns:
            뉴스 항목 리스트
        """
        if keywords is None:
            keywords = ["비트코인", "bitcoin", "btc", "이더리움", "ethereum", "eth", "암호화폐", "crypto"]

        cutoff_time = datetime.now() - timedelta(hours=hours)
        all_news = []

        for feed in self.RSS_FEEDS:
            try:
                news_items = self._parse_rss(feed, cutoff_time, keywords)
                all_news.extend(news_items)
            except Exception as e:
                print(f"[NewsCollector] {feed['name']} 수집 실패: {e}")

        # 최신순 정렬
        all_news.sort(key=lambda x: x.published, reverse=True)
        return all_news

    def _parse_rss(
        self,
        feed: dict,
        cutoff_time: datetime,
        keywords: List[str]
    ) -> List[NewsItem]:
        """RSS 피드 파싱"""
        try:
            response = requests.get(
                feed["url"],
                timeout=self.timeout,
                headers={"User-Agent": "coinet-bot/1.0"}
            )
            response.raise_for_status()
        except requests.RequestException as e:
            raise Exception(f"HTTP 요청 실패: {e}")

        news_items = []

        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as e:
            raise Exception(f"XML 파싱 실패: {e}")

        # RSS 2.0 형식
        for item in root.findall(".//item"):
            title = item.findtext("title", "")
            link = item.findtext("link", "")
            pub_date_str = item.findtext("pubDate", "")
            description = item.findtext("description", "")

            # 날짜 파싱
            published = self._parse_date(pub_date_str)
            if published is None or published < cutoff_time:
                continue

            # 키워드 필터링
            text = f"{title} {description}".lower()
            if not any(kw.lower() in text for kw in keywords):
                continue

            # HTML 태그 제거
            summary = re.sub(r'<[^>]+>', '', description)[:200]

            news_items.append(NewsItem(
                title=title.strip(),
                link=link.strip(),
                published=published,
                source=feed["name"],
                summary=summary.strip(),
            ))

        return news_items

    def _parse_date(self, date_str: str) -> Optional[datetime]:
        """다양한 날짜 형식 파싱"""
        formats = [
            "%a, %d %b %Y %H:%M:%S %z",      # RFC 822
            "%a, %d %b %Y %H:%M:%S %Z",      # RFC 822 (timezone name)
            "%Y-%m-%dT%H:%M:%S%z",           # ISO 8601
            "%Y-%m-%d %H:%M:%S",             # Simple
        ]

        for fmt in formats:
            try:
                dt = datetime.strptime(date_str, fmt)
                # timezone aware를 naive로 변환
                if dt.tzinfo is not None:
                    dt = dt.replace(tzinfo=None)
                return dt
            except ValueError:
                continue

        return None


class NewsFilter:
    """
    뉴스 기반 매수 필터

    전략 (v2 - 악재만 차단):
    - 악재 뉴스 → 매수 차단
    - 호재/중립 뉴스 → 통과
    - 뉴스 없음 → 통과
    """

    def __init__(self, ai_provider=None):
        """
        Args:
            ai_provider: AI 분석용 provider (선택사항)
        """
        self.collector = NewsCollector()
        self.ai_provider = ai_provider

    def check(
        self,
        symbol: str = "KRW-BTC",
        hours: int = 6,
        use_ai: bool = True
    ) -> NewsFilterResult:
        """
        뉴스 필터 체크

        Args:
            symbol: 거래 종목
            hours: 최근 몇 시간 뉴스 확인
            use_ai: AI 분석 사용 여부

        Returns:
            NewsFilterResult
        """
        # 종목에서 코인 이름 추출
        coin = symbol.split("-")[-1] if "-" in symbol else symbol
        coin_keywords = self._get_keywords(coin)

        # 뉴스 수집
        print(f"[NewsFilter] 최근 {hours}시간 뉴스 확인 중...")
        news_items = self.collector.fetch_news(
            hours=hours,
            keywords=coin_keywords
        )

        if not news_items:
            print(f"[NewsFilter] 관련 뉴스 없음 - 진입 허용")
            return NewsFilterResult(
                should_block=False,
                impact=NewsImpact.NONE,
                reason="최근 관련 뉴스 없음",
                news_items=[],
            )

        print(f"[NewsFilter] {len(news_items)}개 뉴스 발견")

        # AI 분석 또는 단순 규칙 적용
        if use_ai and self.ai_provider:
            return self._analyze_with_ai(news_items)
        else:
            return self._analyze_simple(news_items)

    def _get_keywords(self, coin: str) -> List[str]:
        """코인별 키워드 생성"""
        keywords_map = {
            "BTC": ["비트코인", "bitcoin", "btc", "비코"],
            "ETH": ["이더리움", "ethereum", "eth", "이더"],
            "XRP": ["리플", "ripple", "xrp"],
            "SOL": ["솔라나", "solana", "sol"],
            "DOGE": ["도지코인", "dogecoin", "doge"],
        }
        base_keywords = keywords_map.get(coin.upper(), [coin.lower()])
        # 공통 키워드 추가
        base_keywords.extend(["암호화폐", "가상자산", "crypto"])
        return base_keywords

    def _analyze_simple(self, news_items: List[NewsItem]) -> NewsFilterResult:
        """
        단순 규칙 기반 분석 (v2 - 악재만 차단)
        - 악재 뉴스 → 차단
        - 호재/중립 뉴스 → 통과
        """
        # 제목에서 간단히 감정 분석
        positive_words = ["상승", "급등", "호재", "돌파", "신고가", "rally", "surge", "bull", "승인", "채택"]
        negative_words = [
            "하락", "급락", "악재", "폭락", "규제", "해킹", "crash", "bear", "ban",
            "제재", "금지", "소송", "파산", "사기", "피해", "경고", "위험", "우려",
            "붕괴", "sell-off", "plunge", "hack", "fraud", "lawsuit", "bankrupt"
        ]

        positive_count = 0
        negative_count = 0
        negative_news = []

        for news in news_items:
            text = f"{news.title} {news.summary}".lower()
            if any(word in text for word in negative_words):
                negative_count += 1
                negative_news.append(news)
            elif any(word in text for word in positive_words):
                positive_count += 1

        # 영향도 결정 - 악재만 차단
        if negative_count > 0:
            impact = NewsImpact.NEGATIVE
            reason = f"악재 뉴스 {negative_count}건 감지 - 매수 차단"
            return NewsFilterResult(
                should_block=True,
                impact=impact,
                reason=reason,
                news_items=negative_news[:5],  # 악재 뉴스만
            )
        elif positive_count > 0:
            impact = NewsImpact.POSITIVE
            reason = f"호재 뉴스 {positive_count}건 감지 - 진입 허용"
            return NewsFilterResult(
                should_block=False,
                impact=impact,
                reason=reason,
                news_items=news_items[:3],
            )
        else:
            impact = NewsImpact.NEUTRAL
            reason = f"중립 뉴스 {len(news_items)}건 - 진입 허용"
            return NewsFilterResult(
                should_block=False,
                impact=impact,
                reason=reason,
                news_items=news_items[:3],
            )

    def _analyze_with_ai(self, news_items: List[NewsItem]) -> NewsFilterResult:
        """
        AI 기반 뉴스 분석

        TODO: AI provider로 뉴스 분석 요청
        현재는 단순 분석으로 대체
        """
        # AI 분석 프롬프트를 만들어 분석할 수 있지만,
        # 일단은 단순 분석으로 대체
        print("[NewsFilter] AI 분석 (단순 규칙 적용)")
        return self._analyze_simple(news_items)


# 테스트 코드
if __name__ == "__main__":
    print("=" * 50)
    print("뉴스 필터 테스트")
    print("=" * 50)

    # 뉴스 수집 테스트
    collector = NewsCollector()
    news = collector.fetch_news(hours=24)

    print(f"\n수집된 뉴스: {len(news)}개\n")
    for item in news[:5]:
        print(f"[{item.source}] {item.title}")
        print(f"  시간: {item.published}")
        print(f"  링크: {item.link}")
        print()

    # 필터 테스트
    print("=" * 50)
    print("필터 테스트")
    print("=" * 50)

    filter = NewsFilter()
    result = filter.check(symbol="KRW-BTC", hours=12)

    print(f"\n결과:")
    print(f"  매수 차단: {result.should_block}")
    print(f"  영향도: {result.impact.value}")
    print(f"  이유: {result.reason}")
