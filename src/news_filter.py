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
import json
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
        import warnings
        warnings.warn("_analyze_simple() is for manual testing only. In production, AI analysis should be used.", RuntimeWarning, stacklevel=2)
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
        AI 배치 분석 — 뉴스 제목 리스트를 한 번에 전달하여 맥락 기반 악재 판정.
        AI 실패 시 fail-open (차단하지 않고 통과).
        """
        try:
            # 프롬프트 구성
            titles = "\n".join(f"{i+1}. {item.title}" for i, item in enumerate(news_items))
            prompt = (
                "아래 암호화폐 관련 뉴스 제목들을 분석해줘.\n"
                "실질적으로 암호화폐 시장에 단기 하방 충격을 줄 수 있는 악재인 항목의 번호만 JSON으로 답해.\n"
                "- 부정적 단어가 포함돼도 맥락상 이미 해소됐거나 시장과 무관하면 제외\n"
                "- 제목만으로 판단이 불명확하면 차단하지 말 것\n"
                "- 일반 사회/철학/AI 윤리 기사는 악재가 아님\n"
                "- 반드시 JSON만 답할 것: {\"block\": [번호, ...]}\n"
                "- 없으면 {\"block\": []} 으로 답할 것\n\n"
                f"{titles}"
            )

            # AI 호출 — provider의 멀티키/쿨타임 인프라 활용
            response_text = self._call_ai_provider(prompt)
            if response_text is None:
                return self._fail_open_result(news_items, "AI 호출 실패")
            print(f"[NewsFilter] AI 응답: {response_text}")

            # JSON 파싱
            json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
            if not json_match:
                print("[NewsFilter][WARN] AI 응답에서 JSON 파싱 실패 — 통과 처리")
                return self._fail_open_result(news_items, "AI 응답 JSON 파싱 실패")

            result = json.loads(json_match.group())
            block_indices = result.get("block", [])

            if not block_indices:
                print(f"[NewsFilter] AI 판정: 악재 없음 ({len(news_items)}개 분석)")
                return NewsFilterResult(
                    should_block=False,
                    impact=NewsImpact.NEUTRAL,
                    reason=f"AI 분석: {len(news_items)}개 뉴스 중 악재 없음",
                    news_items=news_items[:3],
                )

            # 차단 대상 뉴스 추출 (1-indexed → 0-indexed)
            blocked_news = []
            for idx in block_indices:
                if isinstance(idx, int) and 1 <= idx <= len(news_items):
                    blocked_news.append(news_items[idx - 1])

            if not blocked_news:
                print("[NewsFilter] AI가 반환한 인덱스가 범위 밖 — 통과 처리")
                return NewsFilterResult(
                    should_block=False,
                    impact=NewsImpact.NEUTRAL,
                    reason="AI 분석: 유효한 악재 항목 없음",
                    news_items=news_items[:3],
                )

            blocked_titles = [n.title for n in blocked_news]
            print(f"[NewsFilter] AI 판정: 악재 {len(blocked_news)}건 — {blocked_titles}")
            return NewsFilterResult(
                should_block=True,
                impact=NewsImpact.NEGATIVE,
                reason=f"AI 분석: 악재 {len(blocked_news)}건 감지 - 매수 차단",
                news_items=blocked_news[:5],
            )

        except Exception as e:
            print(f"[NewsFilter][WARN] AI 분석 실패: {e} — 통과 처리 (fail-open)")
            return self._fail_open_result(news_items, f"AI 분석 실패: {e}")

    def _call_ai_provider(self, prompt: str) -> Optional[str]:
        """provider의 멀티키/쿨타임 인프라를 활용한 AI 호출. 실패 시 None 반환."""
        provider = self.ai_provider
        provider_name = getattr(provider, 'name', '').lower()

        if not hasattr(provider, '_get_next_key') or not hasattr(provider, '_get_client'):
            print(f"[NewsFilter][WARN] provider '{provider_name}'에 _get_next_key/_get_client 없음")
            return None

        api_key = provider._get_next_key()
        if api_key is None:
            print("[NewsFilter][WARN] 모든 API 키 쿨타임")
            return None

        client = provider._get_client(api_key)

        if provider_name == 'gemini':
            response = client.models.generate_content(
                model=getattr(provider, 'model', 'gemini-2.0-flash'),
                contents=prompt,
                config={"temperature": 0.1, "max_output_tokens": 256},
            )
            return response.text.strip()
        else:
            # Groq / OpenAI 호환 (chat.completions)
            response = client.chat.completions.create(
                model=getattr(provider, 'model', 'llama-3.3-70b-versatile'),
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=256,
            )
            return response.choices[0].message.content.strip()

    def _fail_open_result(self, news_items: List[NewsItem], reason: str) -> NewsFilterResult:
        """AI 실패 시 fail-open: 차단하지 않고 통과"""
        return NewsFilterResult(
            should_block=False,
            impact=NewsImpact.NONE,
            reason=f"뉴스 필터 비활성 처리 ({reason})",
            news_items=news_items[:3] if news_items else [],
        )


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
