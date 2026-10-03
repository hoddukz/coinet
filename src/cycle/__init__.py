# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/cycle/__init__.py

"""
Cycle 모듈 - run_trading_cycle()에서 LONG/SHORT/GENERAL 트랙을 분리

P2-REFACTOR Phase 3: main.py의 run_trading_cycle()을 사이클 모듈로 분리

CycleContext: 모든 트랙에서 공유하는 사이클 컨텍스트
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any


@dataclass
class CycleContext:
    """사이클 공유 컨텍스트 - 모든 트랙에서 사용"""

    # 기본 정보
    symbol: str
    dry_run: bool
    balance: float
    holdings: dict
    holdings_detail: dict
    position: float  # 현재 심볼 보유 수량
    total_krw: float

    # 의존 객체
    trader: Any  # Trader
    ai: Any  # AIProvider
    trading_stats: Any  # TradingStats
    position_manager: Any  # PositionManager
    notifier: Any  # TelegramNotifier (Optional)
    logger: Any  # Logger
    analyzer: Any  # MarketAnalyzer (main symbol)

    # 사이클 추적
    cycle_summary: dict = field(default_factory=dict)

    # SHORT 후보 (선택)
    short_candidates: list = field(default_factory=list)

    # SHORT engine (main.py 싱글톤 전달)
    short_engine: Any = None  # ShortEngine

    # CLEANUP-R02 Phase 2: 정합성 불변식 위반 시 **신규 진입만** 차단한다.
    # 🔴 청산·손절은 절대 막지 않는다 — 출구를 막으면 손실 포지션이 갇혀
    #    계좌가 녹는다(북극성 1순위 위반).
    entry_blocked: bool = False
    entry_block_reason: str = ""

    # Inter-track data (SHORT → GENERAL)
    market_context: Any = None  # MarketContext (SHORT에서 설정)
    decision: Any = None  # TradingDecision (SHORT AI에서 설정)
    indicators: dict = field(default_factory=dict)
    ai_failed: bool = False

    # GENERAL track helpers (main.py에서 전달)
    entry_guard_fn: Any = None  # can_enter_trade callable
    entry_record_fn: Any = None  # record_entry_attempt callable


class CycleResult:
    """사이클 실행 결과"""
    CONTINUE = "CONTINUE"   # 다음 트랙으로 진행
    RETURN = "RETURN"       # 사이클 종료 (return)


@dataclass
class TrackResult:
    """트랙 실행 결과"""
    action: str = CycleResult.CONTINUE  # CONTINUE or RETURN
    reason: str = ""


def print_cycle_summary(cycle_summary: dict):
    """사이클 요약 1줄 출력"""
    print(f"[CYCLE_SUMMARY] symbol={cycle_summary.get('symbol','')} selected_by={cycle_summary.get('selected_by','')} entry={cycle_summary.get('entry','')} pos={cycle_summary.get('pos','')} exit={cycle_summary.get('exit','')} reason={cycle_summary.get('reason','')}")
