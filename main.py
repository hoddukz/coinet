# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/main.py

#!/usr/bin/env python3
"""
coinet 자동매매 봇

실행 방법:
    python main.py                    # 1회 실행
    python main.py --once             # 1회 실행 (명시적, P1-552)
    python main.py --loop             # 30분마다 반복 실행
    python main.py --symbol KRW-ETH   # 다른 종목

환경변수:
    AI_PROVIDER: gemini 또는 openai (기본: gemini)
    GEMINI_API_KEY: Gemini API 키
    OPENAI_API_KEY: OpenAI API 키
    UPBIT_ACCESS_KEY: 업비트 Access Key
    UPBIT_SECRET_KEY: 업비트 Secret Key
    DRY_RUN: true/false (기본: true)
    TRADING_SYMBOL: 거래 종목 (기본: KRW-BTC)
"""

import os
import sys
import argparse
import time
import json
import re
from datetime import datetime, timedelta
from typing import Tuple, Optional, Dict

from dotenv import load_dotenv

# 경로 설정
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pyupbit

from src.ai import get_ai_provider, TradingDecision, validate_decision, create_fallback_decision
from src.ai.base_provider import Action
from src.market_analyzer import MarketAnalyzer
from src.trader import Trader
from src.database import Database
from src.config import LIVE_TEST_PARAMS, RISK_PARAMS, get_min_buy_order_krw, get_min_sell_order_krw
from src.paths import get_state_path
from src.utils.telegram_bot import TelegramNotifier
from src.utils.logger import get_logger
from src.position_manager import PositionManager, ExitReason
from src.trading_stats import TradingStats
from src.coin_scanner import CoinScanner
from src.error_reporter import save_error_report, install_excepthook, reset_cycle_flag
from src.utils.news_block_tracker import get_news_block_tracker  # P1-509
from src.strategies.long_track import get_long_strategy, LongAction, LongExitAction, LongExitReason  # P1-526, P1-596
from src.state.long_state import get_long_state_manager  # P1-528
from src.state import long_position_state  # P1-595
from src.state import short_position_state  # P1-608
from src.utils.sandbox import get_sandbox  # P1-536
from src.short_symbol_scanner import get_short_symbol_scanner, ShortSymbolScanner, ScanResult  # P1-540
from src.state import short_scan_state  # P1-545
from src.strategies.short_track import ShortEngine, ExitReason as ShortExitReason  # P1-553
from src.utils.alert_dedup import send_deduped_alert, send_recovery_alert  # P1-599
# P1-610: 멀티 포지션 시스템
from src.strategies.multi_position_helper import (
    get_multi_position_context,
    can_open_new_position,
    calculate_buy_amount_from_decision,
    record_position_opened,
    print_multi_position_status,
    close_position as close_multi_position,  # P1-614: 멀티 포지션 청산
    get_position_by_symbol,  # P1-614: 심볼로 포지션 조회
)
from src.config import get_long_max_positions, get_short_max_positions
from src.state.multi_positions import get_short_manager, get_long_manager  # P1-619: 멀티포지션 reconcile
from src.state import ai_throttle_state  # P1-623: AI 호출 스로틀 + 패닉콜

# 배치 AI: 스캐너 후보 심볼 임시 저장
_last_scan_top_candidates: list = []

# P1-507: 에러 리포트용 글로벌 컨텍스트
_error_context = {
    "mode": "UNKNOWN",
    "symbol": "",
    "name": os.getenv("NAME", "coinet"),
    "balance": 0,
    "holdings": {},
    "current_price": 0,
    "last_action": None,
    "decision_context": {},
    "budget_context": {},
}


# =============================================================================
# P1-623: entry_meta 헬퍼 함수 (데이터 품질 보장)
# =============================================================================
def _pick_rsi(indicators: dict) -> float:
    """
    indicators에서 RSI 값 추출 (키 불일치 대응)
    """
    if not indicators:
        return None
    for k in ("RSI", "rsi", "rsi_14", "RSI_14", "RSI14"):
        v = indicators.get(k)
        if v is not None:
            try:
                return float(v)
            except (ValueError, TypeError):
                continue
    return None


def _norm_expected_gain(x) -> float:
    """
    expected_gain_pct 정규화 (0.0 ~ 0.2 범위로)
    - None → None
    - 문자열 → float 변환
    - > 1.0 → 퍼센트로 간주하여 /100
    - 범위 외 → None
    """
    if x is None:
        return None
    try:
        v = float(x)
    except (ValueError, TypeError):
        return None
    # 2.5 같은 퍼센트 값이면 0.025로 변환
    if v > 1.0:
        v = v / 100.0
    # 범위 체크 (0 < v <= 0.2)
    if v <= 0 or v > 0.2:
        return None
    return round(v, 4)


def get_error_context():
    """excepthook에서 사용할 컨텍스트 반환"""
    return _error_context.copy()


# P0-102: 정합성 검사 실패 시 거래 중지 상태
_trading_halted = False
_halt_reason = ""

# 최소 유효 포지션 기준 (5000원 이상)
MIN_POSITION_VALUE = 5000

# P0-103: 진입 상태 파일 경로
ENTRY_STATE_FILE = get_state_path("entry_state.json")

# 4시간봉 기준 (초)
CANDLE_4H_SECONDS = 4 * 60 * 60

# P1-553: SHORT 자동매매 엔진 싱글톤
_short_engine: Optional[ShortEngine] = None


def get_short_engine() -> ShortEngine:
    """SHORT 자동매매 엔진 싱글톤"""
    global _short_engine
    if _short_engine is None:
        _short_engine = ShortEngine()
    return _short_engine


def _recover_closing_state(dry_run: bool = True):
    """
    P1-608: 봇 시작 시 CLOSING 상태 복구

    컨테이너 다운 등으로 CLOSING 상태에서 멈춘 경우:
    - 거래소 잔고 확인 → 잔고 0이면 CLOSED 처리
    - 잔고 있으면 OPEN 복구 (매도 실패로 간주)
    """
    # SHORT CLOSING 복구
    if short_position_state.is_closing():
        print("[P1-608] SHORT CLOSING 상태 감지 — 복구 시작")
        try:
            from src.trader import Trader
            trader = Trader(dry_run=dry_run)
            data = short_position_state.load_position()
            if data:
                symbol = data.get("symbol", "")
                holdings = trader.get_holdings()
                actual_qty = holdings.get(symbol, 0)
                if actual_qty <= 0:
                    # 잔고 없음 → 매도 성공으로 간주 → CLOSED
                    print(f"[P1-608] SHORT {symbol} 잔고=0 → CLOSED 처리")
                    short_position_state.close_position(
                        reason=f"recovered_closing_{data.get('exit_reason', 'unknown')}",
                    )
                else:
                    # 잔고 있음 → 매도 실패로 간주 → OPEN 복구
                    print(f"[P1-608] SHORT {symbol} 잔고={actual_qty:.8f} → OPEN 복구")
                    short_position_state.rollback_closing()
        except Exception as e:
            print(f"[P1-608][WARN] SHORT CLOSING 복구 실패: {e}")
            short_position_state.rollback_closing()

    # LONG CLOSING 복구
    if long_position_state.is_closing():
        print("[P1-608] LONG CLOSING 상태 감지 — 복구 시작")
        try:
            from src.trader import Trader
            trader = Trader(dry_run=dry_run)
            data = long_position_state.load_position()
            if data:
                symbol = data.get("symbol", "")
                holdings = trader.get_holdings()
                actual_qty = holdings.get(symbol, 0)
                if actual_qty <= 0:
                    print(f"[P1-608] LONG {symbol} 잔고=0 → CLOSED 처리")
                    long_position_state.close_position(
                        reason=f"recovered_closing_{data.get('exit_reason', 'unknown')}",
                    )
                else:
                    print(f"[P1-608] LONG {symbol} 잔고={actual_qty:.8f} → OPEN 복구")
                    long_position_state.rollback_closing()
        except Exception as e:
            print(f"[P1-608][WARN] LONG CLOSING 복구 실패: {e}")
            long_position_state.rollback_closing()


def get_4h_candle_key(timestamp: datetime = None) -> str:
    """
    현재 4시간봉의 시작 시각을 candle_key로 반환 (P0-103)

    4시간봉은 00:00, 04:00, 08:00, 12:00, 16:00, 20:00 에 시작
    KST 기준으로 계산

    Args:
        timestamp: 기준 시각 (None이면 현재 시각)

    Returns:
        str: 4시간봉 시작 시각 (ISO format, 예: "2025-01-09T12:00:00")
    """
    if timestamp is None:
        timestamp = datetime.now()

    # 4시간 단위로 내림
    hour = timestamp.hour
    candle_start_hour = (hour // 4) * 4

    candle_start = timestamp.replace(
        hour=candle_start_hour,
        minute=0,
        second=0,
        microsecond=0
    )

    return candle_start.isoformat()


def get_4h_candle_end(candle_key: str) -> datetime:
    """
    4시간봉 종료 시각 계산 (P0-103-R01-01)

    Args:
        candle_key: 4시간봉 시작 시각 (ISO format)

    Returns:
        datetime: 4시간봉 종료 시각 (시작 + 4시간)
    """
    candle_start = datetime.fromisoformat(candle_key)
    return candle_start + timedelta(hours=4)


def load_entry_state(auto_cleanup: bool = True) -> Dict:
    """
    진입 상태 파일 로드 (P0-103-R01-01)

    Args:
        auto_cleanup: True면 만료된 항목 자동 삭제

    Returns:
        dict: 심볼별 진입 상태
        예: {"KRW-BTC": {"candle_key": "...", "created_at": "...", "expires_at": "...", "version": 2}}
    """
    if not os.path.exists(ENTRY_STATE_FILE):
        return {}

    try:
        with open(ENTRY_STATE_FILE, 'r') as f:
            state = json.load(f)
    except Exception as e:
        print(f"[EntryGuard] 상태 파일 로드 실패: {e}")
        return {}

    if not auto_cleanup:
        return state

    # P0-103-R01-01: 만료된 항목 자동 삭제
    now = datetime.now()
    expired_symbols = []
    cleaned_state = {}

    for symbol, data in state.items():
        expires_at_str = data.get("expires_at")

        # 구버전 데이터 호환성: expires_at 없으면 즉시 만료 처리
        if not expires_at_str:
            # 구버전: last_entry_candle_key로 expires_at 계산 시도
            old_candle_key = data.get("last_entry_candle_key")
            if old_candle_key:
                try:
                    expires_at = get_4h_candle_end(old_candle_key)
                    expires_at_str = expires_at.isoformat()
                except:
                    expires_at_str = None

            if not expires_at_str:
                print(f"[EntryGuard] 구버전 데이터 만료 처리: {symbol}")
                expired_symbols.append(symbol)
                continue

        # 만료 체크
        try:
            expires_at = datetime.fromisoformat(expires_at_str)
            if now >= expires_at:
                print(f"[EntryGuard] ENTRY_STATE expired -> cleared: {symbol}")
                print(f"  만료 시각: {expires_at_str}")
                print(f"  현재 시각: {now.isoformat()}")
                expired_symbols.append(symbol)
            else:
                # 구버전 데이터 업그레이드 (version 필드가 없으면 v1)
                if data.get("version") is None:
                    old_candle_key = data.get("last_entry_candle_key", "")
                    old_time = data.get("last_entry_time", now.isoformat())
                    upgraded_data = {
                        "candle_key": old_candle_key,
                        "created_at": old_time,
                        "expires_at": expires_at_str,
                        "reason": "SAME_CANDLE",
                        "version": 2,
                    }
                    cleaned_state[symbol] = upgraded_data
                    print(f"[EntryGuard] 구버전 데이터 업그레이드: {symbol}")
                else:
                    cleaned_state[symbol] = data
        except Exception as e:
            print(f"[EntryGuard] 만료 시각 파싱 실패: {symbol}, {e}")
            expired_symbols.append(symbol)

    # 만료/업그레이드된 항목이 있으면 파일 업데이트
    if expired_symbols or state != cleaned_state:
        save_entry_state(cleaned_state)

    return cleaned_state


def save_entry_state(state: Dict):
    """
    진입 상태 파일 저장 (P0-103)

    Args:
        state: 저장할 상태 딕셔너리
    """
    try:
        os.makedirs(os.path.dirname(ENTRY_STATE_FILE), exist_ok=True)
        with open(ENTRY_STATE_FILE, 'w') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[EntryGuard] 상태 파일 저장 실패: {e}")


def can_enter_trade(
    symbol: str,
    position_manager: PositionManager,
) -> Tuple[bool, str, Optional[str]]:
    """
    진입 가능 여부 판단 (P0-103-R01-01)

    두 가지 조건을 확인:
    1. 해당 심볼 포지션이 없어야 함
    2. 동일 4시간봉에서 이미 진입 시도하지 않았어야 함

    Args:
        symbol: 거래 심볼 (예: KRW-BTC)
        position_manager: PositionManager 인스턴스

    Returns:
        tuple: (can_enter: bool, reason: str, candle_key: str)
        - can_enter: True면 진입 가능
        - reason: 차단 사유 (ALREADY_IN_POSITION, SAME_CANDLE, 또는 빈 문자열)
        - candle_key: 현재 4시간봉 키
    """
    timestamp = datetime.now()
    candle_key = get_4h_candle_key(timestamp)

    # 1. 포지션 존재 여부 확인
    if position_manager.has_position(symbol):
        reason = "ALREADY_IN_POSITION"
        print(f"[EntryGuard] 진입 차단: {symbol}")
        print(f"  사유: {reason}")
        print(f"  candle_key: {candle_key}")
        print(f"  timestamp: {timestamp.isoformat()}")
        return False, reason, candle_key

    # 2. 동일 4시간봉 재진입 확인 (만료된 항목은 자동 삭제됨)
    entry_state = load_entry_state()
    if symbol in entry_state:
        data = entry_state[symbol]
        # 신버전: candle_key, 구버전 호환: last_entry_candle_key
        stored_candle_key = data.get("candle_key") or data.get("last_entry_candle_key", "")

        if stored_candle_key == candle_key:
            reason = "SAME_CANDLE"
            expires_at = data.get("expires_at", "N/A")
            created_at = data.get("created_at") or data.get("last_entry_time", "N/A")

            print(f"[EntryGuard] 진입 차단: {symbol}")
            print(f"  사유: {reason}")
            print(f"  candle_key: {candle_key}")
            print(f"  진입 시각: {created_at}")
            print(f"  해제 예정: {expires_at}")
            print(f"  현재 시각: {timestamp.isoformat()}")
            return False, reason, candle_key

    # 진입 가능
    return True, "", candle_key


def record_entry_attempt(symbol: str, candle_key: str, success: bool = True):
    """
    진입 시도 기록 (P0-103-R01-01)

    Args:
        symbol: 거래 심볼
        candle_key: 4시간봉 키
        success: 진입 성공 여부 (True면 기록, False면 재시도 허용을 위해 기록 안함)
    """
    if not success:
        # 진입 실패 시 재시도 허용 (candle_key 기록 안함)
        print(f"[EntryGuard] 진입 실패 - 재시도 허용: {symbol}")
        return

    timestamp = datetime.now()
    expires_at = get_4h_candle_end(candle_key)

    # auto_cleanup=False로 로드 (기록 직전이므로 클린업 불필요)
    entry_state = load_entry_state(auto_cleanup=False)

    entry_state[symbol] = {
        "candle_key": candle_key,
        "created_at": timestamp.isoformat(),
        "expires_at": expires_at.isoformat(),
        "reason": "SAME_CANDLE",
        "version": 2,
    }

    save_entry_state(entry_state)
    print(f"[EntryGuard] 진입 기록: {symbol}")
    print(f"  candle_key: {candle_key}")
    print(f"  해제 예정: {expires_at.isoformat()}")


def check_position_sync(
    symbol: str,
    trader: Trader,
    position_manager: PositionManager,
    notifier: TelegramNotifier = None,
    dry_run: bool = False,
    cycle_source: str = "",
) -> tuple:
    """
    포지션/잔고 정합성 검사 (P0-102, P1-528-R01, P1-605)

    매 사이클 시작 시 내부 포지션 기록과 거래소 실제 잔고를 비교하여
    불일치 발생 시 거래를 중지합니다.

    내부 포지션 판단 기준:
        - SHORT 포지션 존재 (PositionManager) → internal_position = True

    LONG 상태 처리 (P1-528-R01):
        - LONG 상태는 internal_position 승격에 사용하지 않음
        - 오직 "미추적 포지션" 케이스에서만 SYNC ERROR 억제에 사용
        - 즉, SHORT 없음 + 거래소 잔고 있음 + LONG 상태 있음 → SYNC OK

    P1-605 Orphan 처리:
        - cycle_source == "orphan_priority"이면 케이스 2(미추적 포지션) HALT 억제
        - reconcile에서 ADOPTED 처리 후 TP/SL 평가로 진행되도록 통과

    SYNC ERROR 발생 조건:
        - internal_position == False (SHORT 없음)
        - AND exchange_position == True (거래소 잔고 있음)
        - AND LONG 상태도 없음
        - AND cycle_source != "orphan_priority" (P1-605)
        → 이 경우에만 자동 매매 중지(HALT)

    Args:
        symbol: 거래 심볼 (예: KRW-BTC)
        trader: Trader 인스턴스
        position_manager: PositionManager 인스턴스
        notifier: TelegramNotifier 인스턴스 (선택)
        dry_run: Dry Run 모드 여부
        cycle_source: 심볼 선택 소스 (P1-605: "orphan_priority" 시 미추적 HALT 억제)

    Returns:
        tuple: (is_synced: bool, reason: str)
        - is_synced: 정합성 확인 여부 (True=정상, False=불일치)
        - reason: 불일치 사유 (정상 시 빈 문자열)
    """
    global _trading_halted, _halt_reason

    timestamp = datetime.now().isoformat()
    logger = get_logger()

    # 내부 포지션 확인 (SHORT)
    has_internal_position = position_manager.has_position(symbol)
    internal_qty = 0.0
    if has_internal_position:
        pos = position_manager.get_position(symbol)
        internal_qty = pos.quantity if pos else 0.0

    # 거래소 실제 잔고 확인
    if dry_run:
        # Dry Run: 내부 포지션 기준으로 검사 (Trader.get_position은 0 반환)
        # Dry Run에서는 내부 기록만 있으므로 항상 정상으로 간주
        exchange_qty = internal_qty
        exchange_value = 0.0
        has_exchange_position = has_internal_position
        print(f"[SYNC] Dry Run 모드 - 정합성 검사 스킵 (내부 기록 기준)")
        return True, ""
    else:
        # Live: 실제 거래소 잔고 조회
        exchange_qty = trader.get_position(symbol)
        current_price = pyupbit.get_current_price(symbol) or 0
        exchange_value = exchange_qty * current_price
        has_exchange_position = exchange_value >= MIN_POSITION_VALUE

    # 케이스 1: 내부 포지션 있음 + 실제 잔고 없음 (유령 포지션)
    if has_internal_position and not has_exchange_position:
        reason = (
            f"유령 포지션 감지: 내부 기록에는 {symbol} 포지션이 있으나 "
            f"거래소 잔고가 없습니다 (실제: {exchange_qty:.8f}, 가치: {exchange_value:,.0f}원)"
        )

        print(f"\n{'='*60}")
        print(f"🚨 [SYNC ERROR] 포지션 정합성 불일치 감지!")
        print(f"{'='*60}")
        print(f"  케이스: 유령 포지션 (내부 기록 있음 + 거래소 잔고 없음)")
        print(f"  symbol: {symbol}")
        print(f"  internal_position: True (qty={internal_qty:.8f})")
        print(f"  exchange_quantity: {exchange_qty:.8f}")
        print(f"  exchange_value: {exchange_value:,.0f}원")
        print(f"  timestamp: {timestamp}")
        print(f"  조치: 자동 매매 중지")
        print(f"{'='*60}\n")

        # 거래 중지 상태 설정
        _trading_halted = True
        _halt_reason = reason

        # 로그 기록
        logger.log_error("포지션 정합성 검사", Exception(reason))

        # P1-599: 텔레그램 알림 (디듀프 적용)
        if notifier:
            send_deduped_alert(
                notifier,
                scope="SYNC",
                symbol=symbol,
                case="GHOST_STATE",
                message=(
                    f"포지션 정합성 불일치 감지!\n\n"
                    f"[케이스] 유령 포지션\n"
                    f"[심볼] {symbol}\n"
                    f"[내부 기록] {internal_qty:.8f}\n"
                    f"[거래소 잔고] {exchange_qty:.8f} ({exchange_value:,.0f}원)\n\n"
                    f"자동 매매가 중지되었습니다.\n"
                    f"수동 확인 후 positions.json을 정리하거나 봇을 재시작해주세요."
                ),
                context="SYNC ERROR - 유령 포지션",
            )

        return False, reason

    # 케이스 2: 내부 포지션 없음 + 실제 잔고 있음 (미추적 포지션)
    # P1-528-R01: LONG 상태가 있으면 "미추적 포지션" 억제 (SYNC OK)
    if not has_internal_position and has_exchange_position:
        # P1-611: LONG position_state 먼저 체크 (SHORT과 동일 패턴)
        long_pos_state = long_position_state.load_position()
        if long_pos_state and long_pos_state.get("symbol") == symbol and long_pos_state.get("status") in ("OPEN", "CLOSING"):
            print(f"[SYNC OK] LONG position_state 존재 - 거래소 잔고 인정 ({symbol})")
            return True, ""

        # 기존 long_state_manager 체크 (쿨다운 기록 기반 - fallback)
        long_state_manager = get_long_state_manager()
        if long_state_manager.has_position(symbol):
            print(f"[SYNC OK] LONG 상태 존재 - 거래소 잔고 인정 ({symbol})")
            return True, ""

        # P1-609: SHORT 상태가 있으면 "미추적 포지션" 억제 (SYNC OK)
        short_state = short_position_state.load_position()
        if short_state and short_state.get("symbol") == symbol and short_state.get("status") in ("OPEN", "CLOSING"):
            print(f"[SYNC OK] SHORT 상태 존재 - 거래소 잔고 인정 ({symbol})")
            return True, ""

        # P1-605: orphan_priority로 선택된 심볼은 HALT 대신 통과 → reconcile이 ADOPTED 처리
        if cycle_source == "orphan_priority":
            print(f"[SYNC] ORPHAN_BYPASS symbol={symbol} qty={exchange_qty:.8f} value={exchange_value:,.0f}원")
            print(f"[SYNC] orphan_priority 심볼 - HALT 억제, reconcile로 위임")
            return True, ""

        reason = (
            f"미추적 포지션 감지: 거래소에 {symbol} 잔고가 있으나 "
            f"내부 기록이 없습니다 (실제: {exchange_qty:.8f}, 가치: {exchange_value:,.0f}원)"
        )

        print(f"\n{'='*60}")
        print(f"🚨 [SYNC ERROR] 포지션 정합성 불일치 감지!")
        print(f"{'='*60}")
        print(f"  케이스: 미추적 포지션 (내부 기록 없음 + 거래소 잔고 있음)")
        print(f"  symbol: {symbol}")
        print(f"  internal_position: False")
        print(f"  exchange_quantity: {exchange_qty:.8f}")
        print(f"  exchange_value: {exchange_value:,.0f}원")
        print(f"  timestamp: {timestamp}")
        print(f"  조치: 자동 매매 중지")
        print(f"{'='*60}\n")

        # 거래 중지 상태 설정
        _trading_halted = True
        _halt_reason = reason

        # 로그 기록
        logger.log_error("포지션 정합성 검사", Exception(reason))

        # P1-599: 텔레그램 알림 (디듀프 적용)
        if notifier:
            send_deduped_alert(
                notifier,
                scope="SYNC",
                symbol=symbol,
                case="MISSING_STATE",
                message=(
                    f"포지션 정합성 불일치 감지!\n\n"
                    f"[케이스] 미추적 포지션\n"
                    f"[심볼] {symbol}\n"
                    f"[내부 기록] 없음\n"
                    f"[거래소 잔고] {exchange_qty:.8f} ({exchange_value:,.0f}원)\n\n"
                    f"자동 매매가 중지되었습니다.\n"
                    f"손절/트레일링 로직이 동작하지 않을 수 있습니다.\n"
                    f"수동으로 매도하거나 포지션을 등록해주세요."
                ),
                context="SYNC ERROR - 미추적 포지션",
            )

        return False, reason

    # 정상 상태
    if has_internal_position:
        print(f"[SYNC OK] {symbol} 포지션 정합성 확인 (내부: {internal_qty:.8f}, 거래소: {exchange_qty:.8f})")
    else:
        print(f"[SYNC OK] {symbol} 포지션 없음 확인")

    return True, ""


def select_trading_symbol(
    scanner: ShortSymbolScanner,
    fallback_symbol: str = "KRW-BTC",
    position_manager: PositionManager = None,
    short_engine: ShortEngine = None,
    holdings: Dict[str, float] = None,
) -> Tuple[str, str, int]:
    """
    P1-540-R01 + P1-541 + P1-545 + P1-546 + P1-563 + P1-605: SHORT 스캐너 결과에서 트레이딩 심볼 선택 + Stickiness

    Args:
        scanner: ShortSymbolScanner 인스턴스
        fallback_symbol: 스캐너 비활성화 또는 결과 없을 때 사용할 기본 심볼
        position_manager: 포지션 매니저 (포지션 보유 시 심볼 교체 차단용)
        short_engine: SHORT 엔진 (P1-563: 포지션 보유 시 심볼 락)
        holdings: 현재 보유 잔고 dict (P1-605: orphan 감지용)

    Returns:
        tuple: (selected_symbol, source, candidates_count)
        - selected_symbol: 선택된 심볼
        - source: "scanner" | "priority" | "fallback" | "sticky_hold" | "position_lock" | "orphan_priority"
        - candidates_count: 후보 심볼 수
    """
    # P1-605: 미관리 포지션(orphan) 우선 선택
    if holdings and short_engine and short_engine.enabled:
        # LONG 심볼 제외
        long_symbols_str = os.getenv("LONG_SYMBOLS", "KRW-BTC")
        long_symbols = {s.strip() for s in long_symbols_str.split(",") if s.strip()}

        # SHORT state에서 관리 중인 심볼 확인
        managed_symbols = set()
        pos = short_engine.get_position()
        if pos and pos.symbol:
            managed_symbols.add(pos.symbol)

        # orphan 감지: 잔고 있으나 LONG도 SHORT state도 아닌 심볼
        for symbol, qty in holdings.items():
            if symbol in long_symbols:
                continue
            if symbol in managed_symbols:
                continue
            # dust 필터: MIN_POSITION_VALUE(5000원) 이하 무시 - 현재가 조회 생략, qty만 확인
            # (실제 가치는 run_trading_cycle에서 평가하므로 여기선 존재 여부만 체크)
            if qty <= 0:
                continue
            print(f"[SHORT_SCAN] decision=ORPHAN_PRIORITY symbol={symbol} reason=unmanaged_holding qty={qty:.8f}")
            return symbol, "orphan_priority", 0

    # P1-563 + P1-573: SHORT 엔진 스위치 차단 (최우선)
    if short_engine and short_engine.enabled:
        should_block, block_reason = short_engine.should_block_switch()
        if should_block:
            pos = short_engine.get_position()
            locked_symbol = pos.symbol if pos else fallback_symbol
            print(f"[SHORT_SCAN] decision=LOCK symbol={locked_symbol} reason={block_reason}")
            print(f"[SHORT_SCAN] selected={locked_symbol} source=position_lock candidates=0")
            _print_scan_summary(locked_symbol, "position_lock", block_reason, True, 0)
            return locked_symbol, "position_lock", 0
    # 스캐너 비활성화 시 fallback (로그 없음)
    if not scanner.enabled:
        return fallback_symbol, "fallback", 0

    # P1-545: Stickiness 환경변수 파싱
    sticky_minutes = short_scan_state.parse_sticky_minutes()
    switch_min_improvement = short_scan_state.parse_switch_min_improvement_pct()
    block_switch_when_position = short_scan_state.parse_block_switch_when_position()

    # P1-541: 설정 로그 출력
    print(f"[SHORT_SCAN] enabled=true top_n={scanner.top_n} lookback_h={scanner.lookback_hours}")

    # priority/exclude 로그 (길이 제한)
    priority_str = ",".join(scanner.priority_symbols) if scanner.priority_symbols else "(none)"
    exclude_str = ",".join(scanner.exclude_symbols[:5])
    if len(scanner.exclude_symbols) > 5:
        exclude_str += f"...(+{len(scanner.exclude_symbols)-5})"
    print(f"[SHORT_SCAN] priority={priority_str} exclude={exclude_str}")

    # 스캔 실행 (메타정보 포함)
    global _last_scan_top_candidates
    result: ScanResult = scanner.scan_with_meta()
    # 배치 AI용: 상위 3개 후보 저장
    _last_scan_top_candidates = [s.symbol for s in (result.scores[:3] if result.scores else [])]

    # 제외 건수 로그
    if result.excluded_count > 0:
        print(f"[SHORT_SCAN] excluded_count={result.excluded_count}")

    # P1-541 + P1-543: Top K 로그 (환경변수로 조절, 기본 5)
    log_topk = int(os.getenv("SHORT_SCAN_LOG_TOPK", "5"))
    if log_topk > 0:
        scores_count = len(result.scores) if result.scores else 0
        if scores_count == 0:
            print(f"[SHORT_SCAN] top{log_topk}: (no candidates after filter)")
        elif scores_count < log_topk:
            print(f"[SHORT_SCAN] top{log_topk}: (only {scores_count} candidates)")
            for i, score in enumerate(result.scores):
                prefix = "*" if score.is_priority else " "
                vol_b = score.volume_krw_24h / 1e9
                print(f"  {prefix}{i+1}) {score.symbol} score={score.total_score:.1f} vol={vol_b:.1f}B chg={score.volatility_24h:.2f}%")
        else:
            print(f"[SHORT_SCAN] top{log_topk}:")
            for i, score in enumerate(result.scores[:log_topk]):
                prefix = "*" if score.is_priority else " "
                vol_b = score.volume_krw_24h / 1e9
                print(f"  {prefix}{i+1}) {score.symbol} score={score.total_score:.1f} vol={vol_b:.1f}B chg={score.volatility_24h:.2f}%")

        # P1-543: selected가 topK에 없으면 WARN
        topk_symbols = [s.symbol for s in (result.scores[:log_topk] if result.scores else [])]
        if result.selected_symbol and result.selected_symbol not in topk_symbols:
            print(f"[SHORT_SCAN][WARN] selected not in top{log_topk} list: selected={result.selected_symbol}")

    # ========================================
    # P1-545: Stickiness 로직
    # ========================================
    current_state = short_scan_state.get_selected_info()
    scanner_symbol = result.selected_symbol  # 스캐너가 새로 선택한 심볼
    scanner_score = 0.0

    # 스캐너 선택 심볼의 점수 찾기
    for s in result.scores:
        if s.symbol == scanner_symbol:
            scanner_score = s.total_score
            break

    # fallback 케이스 - state가 있으면 기존 유지
    if result.source == "fallback":
        if current_state and current_state.symbol:
            # P1-547: decision 로그
            print(f"[SHORT_SCAN] decision=HOLD symbol={current_state.symbol} reason=no_candidates fallback")
            print(f"[SHORT_SCAN] selected={current_state.symbol} source=sticky_hold candidates=0")
            _print_scan_summary(current_state.symbol, "sticky_hold", "no_candidates", True, 0)  # P1-550
            return current_state.symbol, "sticky_hold", 0  # P1-546: source 정합성
        else:
            # P1-547: decision 로그
            print(f"[SHORT_SCAN] decision=HOLD symbol={result.selected_symbol} reason=no_candidates fallback (first)")
            print(f"[SHORT_SCAN] selected={result.selected_symbol} source=fallback candidates=0")
            # 첫 선택 시 state 저장
            short_scan_state.set_selected_symbol(
                symbol=result.selected_symbol,
                source="fallback",
                score=0.0,
                candidates=0,
            )
            _print_scan_summary(result.selected_symbol, "fallback", "no_candidates", False, 0)  # P1-550
            return result.selected_symbol, "fallback", 0

    # 유효한 심볼 목록
    valid_symbols = result.symbols if result.symbols else []

    # state가 없으면 첫 선택 (무조건 스캐너 결과 사용)
    if not current_state or not current_state.symbol:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=SWITCH from=(none) to={scanner_symbol} reason=first_selection")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "first_selection", False, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)

    # 기존 선택 심볼
    current_symbol = current_state.symbol
    current_score = current_state.score

    # P1-616: 포지션 없으면 항상 최고점수 선택 (sticky 무시)
    has_short_position = short_engine and short_engine.get_position() is not None
    if not has_short_position:
        # 저품질 체크 또는 더 나은 심볼이 있으면 전환
        if scanner_symbol != current_symbol:
            short_scan_state.set_selected_symbol(
                symbol=scanner_symbol,
                source=result.source,
                score=scanner_score,
                candidates=len(valid_symbols),
            )
            print(f"[SHORT_SCAN] decision=SWITCH from={current_symbol} to={scanner_symbol} reason=no_position_best_pick")
            _print_final_selection(result, scanner_symbol)
            _print_scan_summary(scanner_symbol, result.source, "no_position_best_pick", False, len(valid_symbols))
            return scanner_symbol, result.source, len(valid_symbols)
        else:
            # 같은 심볼이면 TTL 갱신
            short_scan_state.set_selected_symbol(
                symbol=scanner_symbol,
                source=result.source,
                score=scanner_score,
                candidates=len(valid_symbols),
            )
            print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=no_position_same_best")
            _print_final_selection(result, scanner_symbol)
            _print_scan_summary(scanner_symbol, result.source, "no_position_same_best", False, len(valid_symbols))
            return scanner_symbol, result.source, len(valid_symbols)

    # 조건 1: 포지션 보유 시 교체 차단
    if block_switch_when_position and position_manager:
        if position_manager.has_position(current_symbol):
            # P1-547: decision 로그
            print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=position_open block_switch_when_position=true")
            _print_final_selection_hold(current_symbol, "sticky_hold", len(valid_symbols))
            _print_scan_summary(current_symbol, "sticky_hold", "position_open", True, len(valid_symbols))  # P1-550
            return current_symbol, "sticky_hold", len(valid_symbols)  # P1-546: source 정합성

    # 조건 2: 기존 심볼이 유효성 상실 (후보 탈락)
    if current_symbol not in valid_symbols:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=SWITCH from={current_symbol} to={scanner_symbol} reason=invalid_candidate")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "invalid_candidate", False, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)

    # 조건 3: TTL 내인지 확인
    ttl_remaining = short_scan_state.get_ttl_remaining_minutes(sticky_minutes)
    if ttl_remaining is not None and ttl_remaining > 0:
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=sticky_active ttl={ttl_remaining:.0f}m")
        _print_final_selection_hold(current_symbol, "sticky_hold", len(valid_symbols))
        _print_scan_summary(current_symbol, "sticky_hold", "sticky_active", True, len(valid_symbols))  # P1-550
        return current_symbol, "sticky_hold", len(valid_symbols)  # P1-546: source 정합성

    # 조건 4: TTL 만료 후 - 새 심볼이 충분히 우수한지 확인
    # 동일 심볼이면 TTL 갱신
    if scanner_symbol == current_symbol:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=same_symbol ttl_renewed")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "same_symbol", True, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)

    # 새 심볼 점수 개선폭 확인
    threshold = current_score * (1 + switch_min_improvement)
    # P1-547: improvement_pct 계산
    improvement_pct = ((scanner_score - current_score) / current_score * 100) if current_score > 0 else 0
    improvement_pct_str = f"+{improvement_pct:.2f}" if improvement_pct >= 0 else f"{improvement_pct:.2f}"

    if scanner_score >= threshold:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=SWITCH from={current_symbol} to={scanner_symbol} reason=improved score {improvement_pct_str}% (>{switch_min_improvement*100:.0f}%) sticky_expired")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "improved", False, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)
    else:
        # 개선폭 부족 - 기존 유지 (TTL 갱신하지 않음)
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=no_improvement score {improvement_pct_str}% (<{switch_min_improvement*100:.0f}%)")
        _print_final_selection_hold(current_symbol, "sticky_hold", len(valid_symbols))
        _print_scan_summary(current_symbol, "sticky_hold", "no_improvement", True, len(valid_symbols))  # P1-550
        return current_symbol, "sticky_hold", len(valid_symbols)  # P1-546: source 정합성


def _print_final_selection(result: ScanResult, symbol: str):
    """P1-541: 최종 선택 로그 출력 (스캐너 결과 기반)"""
    if result.source == "priority":
        print(f"[SHORT_SCAN] selected={symbol} source=priority priority_rank={result.priority_rank} candidates={len(result.symbols)}")
    else:
        print(f"[SHORT_SCAN] selected={symbol} source=scanner candidates={len(result.symbols)}")


def _print_scan_summary(selected: str, source: str, reason: str, sticky: bool, candidates: int):
    """P1-550: SHORT 스캐너 결과 요약 로그 (한 줄)"""
    sticky_str = "true" if sticky else "false"
    print(f"[SHORT_SCAN_SUMMARY] selected={selected} source={source} reason={reason} sticky={sticky_str} candidates={candidates}")


def _print_final_selection_hold(symbol: str, source: str, candidates: int):
    """P1-545: 최종 선택 로그 출력 (sticky_hold 케이스)"""
    print(f"[SHORT_SCAN] selected={symbol} source={source} candidates={candidates}")


def print_header(symbol: str, dry_run: bool, ai_provider: str):
    """헤더 출력"""
    print("\n" + "=" * 60)
    print("🤖 coinet 자동매매 봇")
    print("=" * 60)
    print(f"⏰ 시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"📊 종목: {symbol}")
    print(f"🧠 AI: {ai_provider}")
    print(f"🔧 모드: {'DRY RUN (시뮬레이션)' if dry_run else '⚠️ 실거래'}")
    print("=" * 60 + "\n")


def run_trading_cycle(
    symbol: str,
    ai_provider_name: str = None,
    dry_run: bool = True,
    notifier: TelegramNotifier = None,
    position_manager: PositionManager = None,
    trading_stats: TradingStats = None,
    cycle_source: str = "",
    short_candidates: list = None,
):
    """
    매매 사이클 1회 실행

    1. 일일 손실 한도 체크
    2. 손절 체크 (포지션 있을 경우)
    3. 시장 데이터 수집
    4. AI 분석 요청
    5. 매매 결정 실행

    Args:
        cycle_source: 심볼 선택 소스 (P1-605: orphan_priority 시 정합성 검사 HALT 억제)
    """
    global _error_context

    # P1-507: 사이클 시작 - 에러 리포트 중복 방지 플래그 리셋
    reset_cycle_flag()

    # Phase 1: OHLCV 캐시 사이클 초기화
    try:
        from src.filters import ohlcv_cache
        ohlcv_cache.set_cycle()
    except Exception as e:
        print(f"[OHLCV_CACHE] init_error={e}")

    # P1-568: 사이클 요약 추적 변수
    _cycle_summary = {
        "symbol": symbol,
        "selected_by": "cli",  # 기본값, SHORT_SCAN에서 업데이트됨
        "entry": "SKIP(init)",
        "pos": "NONE",
        "exit": "HOLD",
        "reason": "init",
    }

    def _print_cycle_summary():
        """P1-568: 사이클 종료 시 요약 1줄 출력"""
        print(f"[CYCLE_SUMMARY] symbol={_cycle_summary['symbol']} selected_by={_cycle_summary['selected_by']} entry={_cycle_summary['entry']} pos={_cycle_summary['pos']} exit={_cycle_summary['exit']} reason={_cycle_summary['reason']}")

    # 로거 초기화
    logger = get_logger()
    mode = "DRY RUN" if dry_run else "LIVE"

    # P1-507: 에러 컨텍스트 업데이트
    _error_context["mode"] = mode
    _error_context["symbol"] = symbol

    # 포지션 매니저 초기화
    if position_manager is None:
        position_manager = PositionManager()

    # 거래 통계 초기화
    if trading_stats is None:
        trading_stats = TradingStats()

    # 1. 컴포넌트 초기화
    try:
        ai = get_ai_provider(ai_provider_name)
    except Exception as e:
        print(f"❌ AI Provider 초기화 실패: {e}")
        print("💡 API 키를 확인해주세요.")
        logger.log_error("AI Provider 초기화", e)
        if notifier:
            notifier.send_error_alert(str(e), "AI Provider 초기화")
        return

    analyzer = MarketAnalyzer(symbol=symbol)
    trader = Trader(dry_run=dry_run)
    db = Database()

    print_header(symbol, dry_run, ai.name)
    logger.log_cycle_start(symbol, mode)

    # P0-102: 포지션 정합성 검사 (매 사이클 시작 시)
    global _trading_halted, _halt_reason

    # 이미 거래 중지 상태인 경우
    if _trading_halted:
        print(f"🚫 거래 중단 상태: {_halt_reason}")
        print("   수동 확인 후 봇을 재시작해주세요.")
        logger.log_cycle_end("거래 중단 - 정합성 불일치")
        return

    # 정합성 검사 실행
    is_synced, sync_error = check_position_sync(
        symbol=symbol,
        trader=trader,
        position_manager=position_manager,
        notifier=notifier,
        dry_run=dry_run,
        cycle_source=cycle_source,
    )

    if not is_synced:
        print(f"🚫 거래 중단: 포지션 정합성 불일치")
        print(f"   사유: {sync_error}")
        logger.log_cycle_end("거래 중단 - 정합성 불일치")
        return

    # 일일 손실 한도 체크
    trading_allowed, halt_reason = trading_stats.is_trading_allowed()
    if not trading_allowed:
        print(f"🚫 거래 중단: {halt_reason}")
        trading_stats.print_daily_summary()

        if notifier and "손실 한도" in halt_reason:
            notifier.send_message(
                f"🚫 [거래 중단]\n\n"
                f"{halt_reason}\n\n"
                f"내일까지 거래가 중단됩니다."
            )

        logger.log_cycle_end("거래 중단 - 일일 손실 한도")
        return

    # 2. 현재 상태 확인
    balance = trader.get_balance()
    holdings = trader.get_holdings()
    holdings_detail = trader.get_holdings_detail()  # P1-600: 평균매수가 포함 상세 정보
    position = trader.get_position(symbol)

    # P1-507: 에러 컨텍스트 업데이트
    _error_context["balance"] = balance
    _error_context["holdings"] = holdings

    print(f"💰 보유 원화: {balance:,.0f}원")
    if position > 0:
        current_price = analyzer.get_current_price()
        position_value = position * current_price
        print(f"📦 보유 {symbol}: {position:.8f} ({position_value:,.0f}원)")

        # 손절 체크 (포지션 있을 경우)
        if position_manager.has_position(symbol):
            position_manager.print_status(symbol, current_price)
            exit_reason = position_manager.update_price(symbol, current_price)

            if exit_reason:
                # 손절 발동!
                print(f"\n🚨 {'기본 손절' if exit_reason == ExitReason.STOP_LOSS else '추적 손절'} 발동!")
                print(f"🔴 긴급 매도 실행...")

                result = trader.execute_sell(symbol, sell_all=True)
                if result.success:
                    pos = position_manager.close_position(symbol, exit_reason)
                    pnl = (result.price - pos.entry_price) * result.quantity
                    pnl_pct = (result.price - pos.entry_price) / pos.entry_price * 100

                    print(f"✅ 매도 완료: {result.quantity:.8f} @ {result.price:,.0f}원")
                    print(f"💵 손익: {pnl:+,.0f}원 ({pnl_pct:+.2f}%)")

                    # 거래 기록 (일일 손실 추적)
                    trading_stats.record_trade(
                        symbol=symbol,
                        entry_price=pos.entry_price,
                        exit_price=result.price,
                        quantity=result.quantity,
                        exit_reason=exit_reason.value,
                    )

                    logger.log_trade_execution(
                        "SELL", symbol, result.price, result.quantity, result.amount, True,
                        f"{exit_reason.value}: {pnl_pct:+.2f}%"
                    )

                    if notifier:
                        notifier.send_trade_alert(
                            action="SELL",
                            symbol=symbol,
                            price=result.price,
                            quantity=result.quantity,
                            amount=result.amount,
                            reason=f"{'기본 손절' if exit_reason == ExitReason.STOP_LOSS else '추적 손절'} 발동",
                            pnl=pnl,
                            pnl_pct=pnl_pct,
                        )
                else:
                    print(f"❌ 매도 실패: {result.message}")
                    if notifier:
                        notifier.send_error_alert(result.message, "손절 매도 실패")

                print("\n✅ 손절 사이클 완료\n")
                logger.log_cycle_end("손절 완료")
                return  # 손절 후 이번 사이클 종료
    else:
        print(f"📦 보유 {symbol}: 없음")
    print()

    logger.log_balance(balance, holdings)

    # ========================================
    # 배치 AI 분석 (정기 스케줄 시 LONG + SHORT 전 심볼 일괄 분석)
    # 결과는 캐시에 저장 → 각 트랙에서 자동으로 캐시 사용
    # ========================================

    # 총 자산 계산 (배치 + LONG/SHORT 공용)
    _holdings_value = 0
    if holdings:
        for _sym, _qty in holdings.items():
            _sym_price = pyupbit.get_current_price(_sym) or 0
            _holdings_value += _qty * _sym_price

    if dry_run:
        # DRY RUN: trading_stats의 ending_balance 사용 (실제 누적 잔고)
        _stats_balance = trading_stats._get_today_stats().get("ending_balance", balance)
        total_krw = _stats_balance + _holdings_value
    else:
        total_krw = balance + _holdings_value

    # 전략 초기화 (배치 + LONG 공용)
    long_strategy = get_long_strategy(dry_run=dry_run)

    # 배치 대상 심볼 수집: LONG 심볼 + SHORT 스캐너 후보 (최대 3개)
    _batch_long_symbols = list(long_strategy.symbols) if long_strategy.is_enabled() else []
    _batch_short_symbols = list(short_candidates[:3]) if short_candidates else [symbol]
    _all_batch_symbols = [("LONG", s) for s in _batch_long_symbols] + [("SHORT", s) for s in _batch_short_symbols]

    # 정기 스케줄 체크 (사이클 레벨)
    is_scheduled, sched_reason = ai_throttle_state.should_run_scheduled_ai()

    print(f"\n[AI_BATCH] scheduled={sched_reason} symbols={[s for _, s in _all_batch_symbols]}")

    if is_scheduled:
        print(f"[AI_BATCH] 배치 분석 시작 (TIME_SCHEDULED): {len(_all_batch_symbols)}개 심볼")

        # MarketContext 생성
        _batch_contexts_list = []
        _batch_context_keys = []

        for _track, _sym in _all_batch_symbols:
            try:
                _ma = MarketAnalyzer(symbol=_sym)
                _ctx = _ma.get_market_context(balance=balance, holdings=holdings, include_news=False)
                if _ctx:
                    _ctx.strategy = _track
                    _multi_ctx = get_multi_position_context(_track, total_krw)
                    _ctx.available_budget = _multi_ctx["available_budget"]
                    _ctx.reserve_fund = _multi_ctx["reserve_fund"]
                    _ctx.max_reserve_use = _multi_ctx["max_reserve_use"]
                    _ctx.current_positions = _multi_ctx["current_positions"]
                    _ctx.max_positions = _multi_ctx["max_positions"]
                    _batch_contexts_list.append(_ctx)
                    _batch_context_keys.append((_track, _sym))
            except Exception as e:
                print(f"[AI_BATCH][WARN] {_track}/{_sym} 컨텍스트 생성 실패: {e}")

        # 배치 AI 호출
        if _batch_contexts_list:
            try:
                print(f"🧠 [AI_BATCH] {ai.name} 배치 분석 요청: {len(_batch_contexts_list)}개 심볼")
                _batch_decisions = ai.analyze_multiple(_batch_contexts_list)

                # 결과 검증 및 캐시 저장
                _batch_results = []
                for _ctx, _dec, (_track, _sym) in zip(_batch_contexts_list, _batch_decisions, _batch_context_keys):
                    _dec = validate_decision(_dec, balance=balance, min_order_amount=get_min_buy_order_krw())
                    _batch_results.append({
                        "track": _track,
                        "symbol": _sym,
                        "price": _ctx.current_price,
                        "decision": {
                            "action": _dec.action.value,
                            "confidence": _dec.confidence,
                            "reason": _dec.reason,
                            "allocation": _dec.allocation,
                            "use_reserve": _dec.use_reserve,
                            "reserve_allocation": _dec.reserve_allocation,
                            "expected_gain_pct": _dec.expected_gain_pct,
                            "symbol": _sym,
                        }
                    })
                    print(f"  [{_track}] {_sym}: {_dec.action.value} confidence={_dec.confidence:.0%}")

                # 에러 응답(confidence=0 + API 오류) 필터링 - 캐시에 저장하지 않음
                _valid_results = [
                    r for r in _batch_results
                    if not (r["decision"]["confidence"] == 0.0 and "오류" in r["decision"].get("reason", ""))
                ]
                _error_count = len(_batch_results) - len(_valid_results)
                if _error_count > 0:
                    print(f"[AI_BATCH] 에러 응답 {_error_count}개 캐시 제외")

                if _valid_results:
                    ai_throttle_state.record_batch_ai_call(_valid_results, reason="TIME_SCHEDULED")
                print(f"[AI_BATCH] 배치 분석 완료: {len(_valid_results)}/{len(_batch_results)}개 캐시됨")

            except Exception as e:
                print(f"[AI_BATCH][ERROR] 배치 분석 실패: {e}")
                import traceback
                traceback.print_exc()
        else:
            print(f"[AI_BATCH][WARN] 유효한 컨텍스트 없음 - 배치 스킵")
    else:
        print(f"[AI_BATCH] 배치 불필요 - 트랙별 개별 처리")

    # ========================================
    # P1-598: LONG 트랙 통합 (SHORT 전에 실행)
    # P1-598-R01: CLI dry_run 플래그 전달 (환경변수보다 우선)
    # ========================================

    if long_strategy.is_enabled():
        print("\n" + "=" * 50)
        print("[LONG_CONFIG] enabled=true")
        print("=" * 50)

        try:
            # P1-596: LIVE 가드 체크
            live_guard_ok, live_guard_reason = long_strategy.check_live_guard()
            if not live_guard_ok:
                print(f"[LONG_CONFIG][BLOCKED] {live_guard_reason}")
                print("[LONG_CONFIG] LONG 비활성화 → SHORT로 진행")
            else:
                # total_krw는 배치 AI 섹션에서 이미 계산됨

                # P1-620: LONG 심볼별 독립 체크 (SHORT 스캐너와 무관)
                print(f"[LONG_CONFIG] checking symbols: {long_strategy.symbols}")

                for long_symbol in long_strategy.symbols:
                    print(f"\n[LONG] ─────────── {long_symbol} ───────────")

                    # LONG 심볼 전용 MarketAnalyzer 생성
                    long_analyzer = MarketAnalyzer(symbol=long_symbol)

                    # P1-595: LONG state 로드 및 노출 계산
                    long_state = long_position_state.load_position()
                    long_exposure_krw = 0
                    if long_state and long_state.get("symbol") == long_symbol:
                        state_qty = long_state.get("quantity", 0)
                        state_price = long_state.get("entry_price", 0)
                        long_exposure_krw = state_qty * state_price

                    # P1-595 + P1-600: LONG Reconcile (state vs 실제 잔고)
                    actual_long_qty = holdings.get(long_symbol, 0) if holdings else 0
                    # P1-600: 실제 평균 매수가 사용 (없으면 현재가로 fallback)
                    actual_avg_price = 0
                    if holdings_detail and long_symbol in holdings_detail:
                        actual_avg_price = holdings_detail[long_symbol].get("avg_buy_price", 0)
                    if actual_avg_price == 0 and actual_long_qty > 0:
                        actual_avg_price = long_analyzer.get_current_price()

                    # P1-619: 잔고 0인 경우 최근 매도가 조회 (reconcile_cleared 시 pnl 계산용)
                    recent_sell_price = 0.0
                    if actual_long_qty == 0 and long_state and long_state.get("symbol") == long_symbol:
                        recent_sell_price = trader.get_recent_sell_price(long_symbol, lookback_hours=24) or 0.0

                    reconcile_result, reconcile_reason = long_position_state.reconcile_position(
                        actual_qty=actual_long_qty,
                        actual_symbol=long_symbol,
                        actual_avg_price=actual_avg_price,
                        dry_run=dry_run,
                        recent_sell_price=recent_sell_price,
                    )
                    # reconcile 후 state 재로드
                    if reconcile_result != long_position_state.ReconcileResult.KEEP:
                        long_state = long_position_state.load_position()
                        if long_state:
                            long_exposure_krw = long_state.get("quantity", 0) * long_state.get("entry_price", 0)
                        else:
                            long_exposure_krw = 0
                        # P1-600: ADOPTED 로그
                        if reconcile_result == long_position_state.ReconcileResult.ADOPTED:
                            print(f"[LONG_RECONCILE] 포지션 이어받기 완료 - 추가 매수 없이 청산 로직 편입")
                        # P1-602: LONG reconcile 에러 알림 (dedup 적용)
                        elif reconcile_result == long_position_state.ReconcileResult.CLEARED and notifier:
                            send_deduped_alert(
                                notifier,
                                scope="LONG",
                                symbol=long_symbol,
                                case="GHOST_STATE",
                                message=f"LONG 포지션 정합성 불일치\nstate=OPEN but actual=0\n자동 CLEARED 처리됨",
                                context=reconcile_reason
                            )
                        elif reconcile_result == long_position_state.ReconcileResult.FIXED and notifier:
                            send_deduped_alert(
                                notifier,
                                scope="LONG",
                                symbol=long_symbol,
                                case="QTY_DIFF",
                                message=f"LONG 포지션 수량 불일치\nreason={reconcile_reason}\n자동 FIXED 처리됨",
                                context="qty_mismatch"
                            )

                    # P1-619: LONG 멀티포지션 reconcile (심볼 루프 밖에서 1회만)
                    # Note: 멀티포지션은 전체를 한번에 처리하므로 첫 심볼에서만 실행
                    if long_symbol == long_strategy.symbols[0]:
                        long_multi_manager = get_long_manager()
                        if long_multi_manager.get_open_positions():
                            multi_results = long_multi_manager.reconcile_all(
                                holdings=holdings,
                                get_recent_sell_price_func=trader.get_recent_sell_price,
                            )
                            for pos_id, result in multi_results.items():
                                if result == "CLEARED":
                                    print(f"[LONG_MULTI_RECONCILE] CLEARED id={pos_id}")

                    # 상태 출력
                    long_strategy.print_status(long_symbol, total_krw, long_exposure_krw)

                    # ========================================
                    # P1-606: LONG 전용 AI 분석
                    # P1-623: AI 스로틀 + 패닉콜 게이트
                    # ========================================
                    long_ai_decision = "HOLD"
                    long_ai_confidence = 0.0
                    long_decision_ai = None  # P1-620: AI 결정 객체 초기화
                    current_price = long_analyzer.get_current_price()

                    # P1-623: RSI 추출 (스로틀 판단용 - context 생성 전이므로 별도 조회)
                    _long_pre_context = long_analyzer.get_market_context(
                        balance=balance,
                        holdings=holdings,
                        include_news=False,
                    )
                    _long_rsi = _pick_rsi(_long_pre_context.indicators) if _long_pre_context else None

                    # P1-623: AI 호출 여부 판단
                    run_long_ai, long_ai_reason = ai_throttle_state.should_run_ai(
                        "LONG", long_symbol, current_price, _long_rsi
                    )

                    if run_long_ai:
                        # P1-620: 심볼 루프 내에서 각 LONG 심볼별 AI 분석
                        try:
                            print(f"\n🧠 [LONG_AI] {ai.name} LONG 분석 요청 중... ({long_symbol}) [{long_ai_reason}]")
                            context_long = _long_pre_context
                            context_long.strategy = "LONG"

                            # P1-610: 멀티 포지션 컨텍스트 추가
                            multi_ctx = get_multi_position_context("LONG", total_krw)
                            context_long.available_budget = multi_ctx["available_budget"]
                            context_long.reserve_fund = multi_ctx["reserve_fund"]
                            context_long.max_reserve_use = multi_ctx["max_reserve_use"]
                            context_long.current_positions = multi_ctx["current_positions"]
                            context_long.max_positions = multi_ctx["max_positions"]

                            long_decision_ai: TradingDecision = ai.analyze(context_long)
                            long_decision_ai = validate_decision(long_decision_ai, balance=balance, min_order_amount=get_min_buy_order_krw())
                            long_ai_decision = long_decision_ai.action.value
                            long_ai_confidence = long_decision_ai.confidence * 100  # 0~1 → 0~100

                            # P1-610: AI allocation 로그
                            print(f"[LONG_AI] {long_ai_reason} → action={long_ai_decision} confidence={long_ai_confidence:.0f}% allocation={long_decision_ai.allocation:.0%}")
                            if long_decision_ai.use_reserve:
                                print(f"[LONG_AI] reserve: use={long_decision_ai.use_reserve} allocation={long_decision_ai.reserve_allocation:.0%}")
                            print(f"[LONG_AI] reason: {long_decision_ai.reason}")

                            # P1-623: AI 호출 결과 캐시 저장
                            ai_throttle_state.record_ai_call("LONG", long_symbol, current_price, {
                                "action": long_ai_decision,
                                "confidence": long_decision_ai.confidence,
                                "reason": long_decision_ai.reason,
                                "allocation": long_decision_ai.allocation,
                                "use_reserve": long_decision_ai.use_reserve,
                                "reserve_allocation": long_decision_ai.reserve_allocation,
                                "expected_gain_pct": long_decision_ai.expected_gain_pct,
                                "symbol": long_symbol,
                            }, reason=long_ai_reason)

                        except Exception as e:
                            print(f"[LONG_AI][WARN] AI 분석 실패 - HOLD 폴백: {e}")
                            long_ai_decision = "HOLD"
                            long_ai_confidence = 0.0
                            logger.log_error("LONG AI 분석", e)
                    else:
                        # P1-623: 캐시된 AI 판단 재사용
                        cached = ai_throttle_state.get_cached_decision("LONG", long_symbol)
                        if cached:
                            long_ai_decision = cached.get("action", "HOLD")
                            long_ai_confidence = cached.get("confidence", 0.0) * 100
                            # TradingDecision 복원
                            long_decision_ai = TradingDecision(
                                action=Action(cached.get("action", "HOLD")),
                                symbol=long_symbol,
                                confidence=cached.get("confidence", 0.0),
                                reason=f"[CACHED] {cached.get('reason', '')}",
                                allocation=cached.get("allocation", 1.0),
                                use_reserve=cached.get("use_reserve", False),
                                reserve_allocation=cached.get("reserve_allocation", 0.0),
                                expected_gain_pct=cached.get("expected_gain_pct"),
                            )
                            print(f"[LONG_AI_CACHE] ♻️ 캐시 사용 ({long_ai_reason}) → action={long_ai_decision} confidence={long_ai_confidence:.0f}%")
                        else:
                            print(f"[LONG_AI_CACHE] 캐시 없음 → HOLD ({long_ai_reason})")

                    # ========================================
                    # P1-598: LONG_EXIT 체크 (진입 전에 먼저 청산 판단)
                    # ========================================

                    if long_state and long_state.get("symbol") == long_symbol:
                        exit_decision = long_strategy.evaluate_exit(
                            long_symbol, current_price,
                            ai_decision=long_ai_decision,
                            ai_confidence=long_ai_confidence,
                        )

                        if exit_decision.action == LongExitAction.SELL:
                            exit_reason_str = exit_decision.reason.value if exit_decision.reason else "unknown"
                            print(f"\n[LONG_EXIT] decision=EXIT reason={exit_reason_str}")
                            print(f"[LONG_EXIT] {exit_decision.reason_str}")
                            print(f"[LONG_EXIT] profit_pct={exit_decision.profit_pct*100:+.2f}% hold_min={exit_decision.hold_minutes}")

                            # P1-608: CLOSING 상태 전환 (매도 주문 전)
                            long_position_state.set_closing(reason=exit_reason_str)

                            # 청산 실행 (DRY RUN: position_state에서 수량 조회)
                            _sell_qty = long_state.get("quantity", 0) if long_state else 0
                            if dry_run and _sell_qty > 0:
                                result = trader.execute_sell(long_symbol, quantity=_sell_qty)
                            else:
                                result = trader.execute_sell(long_symbol, sell_all=True)

                            if result.success:
                                pnl = (result.price - exit_decision.entry_price) * result.quantity
                                pnl_pct = exit_decision.profit_pct * 100

                                print(f"[LONG_TRADE] side=SELL symbol={long_symbol} qty={result.quantity:.8f} price={result.price:,.0f} pnl_pct={pnl_pct:+.2f}% pnl_krw={pnl:+,.0f}")

                                # P1-608: CLOSED + 히스토리 기록
                                long_position_state.close_position(
                                    reason=exit_reason_str,
                                    exit_price=result.price,
                                    exit_quantity=result.quantity,
                                )

                                # PositionManager에서도 제거
                                pos = position_manager.get_position(long_symbol)
                                if pos and pos.is_long:
                                    position_manager.close_position(long_symbol, ExitReason.TAKE_PROFIT)

                                # P1-614: 멀티 포지션 매니저에서도 포지션 정리
                                multi_pos = get_position_by_symbol("LONG", long_symbol)
                                if multi_pos:
                                    close_multi_position(
                                        track="LONG",
                                        position_id=multi_pos.id,
                                        exit_price=result.price,
                                        exit_quantity=result.quantity,
                                        reason=exit_reason_str,
                                    )
                                    print(f"[LONG_MULTI] closed id={multi_pos.id} symbol={long_symbol}")
                                else:
                                    print(f"[LONG_MULTI][WARN] position not found for {long_symbol}")

                                # 거래 기록 (잔고 반영)
                                trading_stats.record_trade(
                                    symbol=long_symbol,
                                    entry_price=exit_decision.entry_price,
                                    exit_price=result.price,
                                    quantity=result.quantity,
                                    exit_reason=exit_reason_str,
                                )

                                # long_state 청산 기록
                                long_strategy.state_manager.record_sell(
                                    symbol=long_symbol,
                                    price=result.price,
                                    reason=exit_decision.reason_str,
                                    pnl=pnl,
                                    pnl_pct=pnl_pct,
                                )

                                # 로그 기록
                                logger.log_trade_execution(
                                    "SELL", long_symbol, result.price, result.quantity, result.amount, True,
                                    f"[LONG_EXIT] {exit_reason_str}"
                                )

                                # 텔레그램 알림
                                if notifier:
                                    notifier.send_trade_alert(
                                        action="SELL",
                                        symbol=long_symbol,
                                        price=result.price,
                                        quantity=result.quantity,
                                        amount=result.amount,
                                        reason=f"[LONG] {exit_decision.reason_str}",
                                        pnl=pnl,
                                        pnl_pct=pnl_pct,
                                    )

                                print("\n[LONG_EXIT] 청산 완료 - 이번 사이클 종료")
                                logger.log_cycle_end(f"LONG EXIT ({exit_reason_str})")
                                return
                            else:
                                print(f"[LONG_EXIT][WARN] SELL failed: {result.message}, will retry next cycle")
                                # P1-608: CLOSING → OPEN 롤백 (매도 실패)
                                long_position_state.rollback_closing()
                        else:
                            print(f"[LONG_EXIT] decision=HOLD profit_pct={exit_decision.profit_pct*100:+.2f}%")

                    # ========================================
                    # P1-598: LONG_ENTRY 체크 (포지션 없을 때만)
                    # ========================================
                    # P1-610: 멀티 포지션 슬롯 체크
                    can_open_long, long_slot_reason = can_open_new_position("LONG", long_symbol)
                    if not can_open_long:
                        print(f"[LONG_MULTI] 진입 불가: {long_slot_reason}")

                    if (not long_state or long_state.get("symbol") != long_symbol) and can_open_long:
                        # FORCE_ENTER 또는 일반 평가
                        if long_strategy.test_force_enter:
                            print(f"\n[LONG_ENTRY] FORCE_ENTER triggered (test flag)")
                            long_decision_action = LongAction.BUY
                            long_decision_reason = "LONG_TEST_FORCE_ENTER=true"
                            long_decision_amount = long_strategy.order_krw
                            long_decision_rsi = 0
                        else:
                            long_decision = long_strategy.evaluate(
                                symbol=long_symbol,
                                total_krw=total_krw,
                                long_exposure_krw=long_exposure_krw,
                                dry_run=dry_run,
                                ai_decision=long_ai_decision,
                                ai_confidence=long_ai_confidence,
                            )
                            long_decision_action = long_decision.action
                            long_decision_reason = long_decision.reason
                            long_decision_amount = long_decision.amount_krw
                            long_decision_rsi = long_decision.rsi_1d

                        print(f"\n[LONG_ENTRY] decision={long_decision_action.value}")
                        print(f"[LONG_ENTRY] reason={long_decision_reason}")

                        if long_decision_action == LongAction.BUY:
                            print(f"\n[LONG_ENTRY] 🟢 매수 트리거 충족!")
                            if long_decision_rsi > 0:
                                print(f"[LONG_ENTRY] RSI(1D): {long_decision_rsi:.1f}")

                            # P1-610: AI allocation 기반 매수 금액 계산
                            try:
                                ai_alloc = long_decision_ai.allocation if long_decision_ai else 1.0
                                ai_use_reserve = long_decision_ai.use_reserve if long_decision_ai else False
                                ai_reserve_alloc = long_decision_ai.reserve_allocation if long_decision_ai else 0.0
                                ai_conf = long_decision_ai.confidence if long_decision_ai else 0.0
                            except:
                                ai_alloc, ai_use_reserve, ai_reserve_alloc, ai_conf = 1.0, False, 0.0, 0.0

                            long_alloc_result = calculate_buy_amount_from_decision(
                                track="LONG",
                                total_krw=total_krw,
                                allocation=ai_alloc,
                                use_reserve=ai_use_reserve,
                                reserve_allocation=ai_reserve_alloc,
                                ai_confidence=ai_conf,
                                min_order_krw=get_min_buy_order_krw(),
                            )

                            if long_alloc_result.can_buy:
                                long_final_amount = long_alloc_result.total_amount
                                print(f"[LONG_ALLOC] AI 배분={ai_alloc:.0%} base={long_alloc_result.base_amount:,.0f} reserve={long_alloc_result.reserve_amount:,.0f} total={long_final_amount:,.0f}")
                            else:
                                # AI allocation 불가 시 allocation=1.0으로 재시도 (트랙 비율 예산 사용)
                                retry_result = calculate_buy_amount_from_decision(
                                    track="LONG",
                                    total_krw=total_krw,
                                    allocation=1.0,
                                    use_reserve=False,
                                    reserve_allocation=0.0,
                                    ai_confidence=ai_conf,
                                    min_order_krw=get_min_buy_order_krw(),
                                )
                                if retry_result.can_buy:
                                    long_final_amount = retry_result.total_amount
                                    print(f"[LONG_ALLOC] ratio fallback={long_final_amount:,.0f}")
                                else:
                                    long_final_amount = long_decision_amount
                                    print(f"[LONG_ALLOC] ORDER_KRW fallback={long_final_amount:,.0f}")

                            print(f"[LONG_ENTRY] 주문 금액: {long_final_amount:,.0f}원")

                            # LONG 매수 실행
                            result = trader.execute_buy(long_symbol, long_final_amount)

                            if result.success:
                                print(f"[LONG_TRADE] side=BUY symbol={long_symbol} qty={result.quantity:.8f} price={result.price:,.0f} krw={long_final_amount:,.0f}")

                                # 잔고 차감 기록
                                trading_stats.record_buy(long_symbol, result.amount)

                                # P1-595: long_position_state 저장 (P1-622: entry_time 통일)
                                long_position_state.save_position(
                                    symbol=long_symbol,
                                    entry_price=result.price,
                                    entry_time=datetime.now(),
                                    quantity=result.quantity,
                                    entry_reason=long_decision_reason,
                                    meta={"uuid_buy": result.uuid or "", "source": "LONG_ENGINE"},
                                )

                                # 상태 기록 (long_state.json - cooldown용)
                                long_strategy.record_buy(
                                    symbol=long_symbol,
                                    price=result.price,
                                    reason=long_decision_reason,
                                )

                                # PositionManager 등록
                                try:
                                    position_manager.open_position(
                                        symbol=long_symbol,
                                        entry_price=result.price,
                                        quantity=result.quantity,
                                        position_type="LONG",
                                    )
                                except Exception as e:
                                    print(f"[LONG_ENTRY][WARN] PositionManager register failed: {e}")

                                # P1-610: 멀티 포지션 매니저에도 기록
                                try:
                                    alloc_pct = long_decision_ai.allocation if long_decision_ai else 1.0
                                    use_rsv = long_decision_ai.use_reserve if long_decision_ai else False
                                    rsv_pct = long_decision_ai.reserve_allocation if long_decision_ai else 0.0
                                except:
                                    alloc_pct, use_rsv, rsv_pct = 1.0, False, 0.0
                                record_position_opened(
                                    track="LONG",
                                    symbol=long_symbol,
                                    entry_price=result.price,
                                    quantity=result.quantity,
                                    entry_reason=long_decision_reason,
                                    allocation_pct=alloc_pct,
                                    used_reserve=use_rsv,
                                    reserve_pct=rsv_pct,
                                )

                                # 매수 히스토리 기록 (ops_console 표시용)
                                from src.state.position_history import record_entry
                                record_entry(
                                    track="LONG",
                                    symbol=long_symbol,
                                    entry_price=result.price,
                                    quantity=result.quantity,
                                    entry_reason=long_decision_reason,
                                )

                                # 로그 기록
                                logger.log_trade_execution(
                                    "BUY", long_symbol, result.price, result.quantity,
                                    result.amount, True,
                                    f"[LONG_ENTRY] {long_decision_reason}"
                                )

                                # 텔레그램 알림
                                if notifier:
                                    notifier.send_trade_alert(
                                        action="BUY",
                                        symbol=long_symbol,
                                        price=result.price,
                                        quantity=result.quantity,
                                        amount=result.amount,
                                        reason=f"[LONG] {long_decision_reason}",
                                    )

                                print("\n[LONG_ENTRY] ✅ LONG 매수 완료 - 이번 사이클 종료")
                                logger.log_cycle_end("LONG ENTRY 완료")
                                return
                            else:
                                print(f"[LONG_ENTRY] ❌ 매수 실패: {result.message}")
                                logger.log_trade_execution(
                                    "BUY", long_symbol, 0, 0, long_decision_amount, False,
                                    f"[LONG_ENTRY] {result.message}"
                                )
                        elif long_decision_action == LongAction.HOLD:
                            print(f"[LONG_ENTRY] ⏸️ HOLD - 다음 심볼 체크")
                        else:
                            print(f"[LONG_ENTRY] ⏭️ SKIP - 다음 심볼 체크")
                    else:
                        if long_state and long_state.get("symbol") == long_symbol:
                            print(f"[LONG_ENTRY] SKIP - 이미 포지션 보유 중 (symbol={long_symbol})")
                        # P1-620: 다른 심볼 체크를 위해 continue (루프 계속)

                # P1-620: for 루프 종료 (모든 LONG 심볼 체크 완료)

        except Exception as e:
            print(f"[LONG_CONFIG] ❌ 평가 실패: {e}")
            logger.log_error("LONG 트랙 평가", e)
            import traceback
            traceback.print_exc()

        print("=" * 50 + "\n")
    else:
        print("[LONG_CONFIG] enabled=false")

    # ========================================
    # SHORT 트랙 (기존 로직)
    # ========================================

    # 3. 시장 데이터 수집 및 분석
    print("📊 시장 데이터 분석 중...")
    try:
        context = analyzer.get_market_context(
            balance=balance,
            holdings=holdings,
            include_news=False,  # 뉴스는 나중에 추가
        )

        # P1-610: 멀티 포지션 컨텍스트 추가 (SHORT)
        # total_krw는 배치 AI 섹션에서 이미 계산됨
        short_total_krw = total_krw

        multi_ctx_short = get_multi_position_context("SHORT", short_total_krw)
        context.available_budget = multi_ctx_short["available_budget"]
        context.reserve_fund = multi_ctx_short["reserve_fund"]
        context.max_reserve_use = multi_ctx_short["max_reserve_use"]
        context.current_positions = multi_ctx_short["current_positions"]
        context.max_positions = multi_ctx_short["max_positions"]

    except Exception as e:
        print(f"❌ 시장 데이터 수집 실패: {e}")
        logger.log_error("시장 데이터 수집", e)
        return

    # 지표 요약
    indicators = context.indicators
    _error_context["current_price"] = context.current_price  # P1-507
    print(f"  현재가: {context.current_price:,.0f}원")
    print(f"  RSI: {indicators.get('RSI', 'N/A'):.1f}")
    print(f"  추세: {indicators.get('trend', 'N/A')}")
    print(f"  24시간 변화: {indicators.get('price_change_24h', 0)*100:+.2f}%")
    print()

    logger.log_market_data(
        symbol,
        context.current_price,
        indicators.get('RSI', 50),
        indicators.get('trend', 'N/A'),
        indicators.get('price_change_24h', 0),
    )

    # ========================================
    # P1-553: SHORT 엔진 청산 체크
    # ========================================
    short_engine = get_short_engine()
    # P1-577 + P1-579: LIVE 가드 (테스트 플래그 있으면 즉시 종료)
    guard_result = short_engine.apply_live_guard(is_live=not dry_run)
    if guard_result == "EXIT_TEST_FLAGS":
        import sys
        sys.exit(1)
    short_engine.print_status_oneline()  # P1-559 + P1-579: 1줄 상태 출력

    # Phase 4: 레짐 업데이트 (DEFENSE/ATTACK 모드 결정)
    short_engine.update_regime()

    # P1-566 + P1-600 + P1-619: 포지션 정합성 체크
    if short_engine.enabled:
        holdings = trader.get_holdings()
        holdings_detail = trader.get_holdings_detail()  # P1-600: 평균매수가 포함

        # P1-619: state 파일에서 직접 심볼 조회 (short_engine 로드 전에도 동작)
        recent_sell_price_short = 0.0
        short_state = short_position_state.load_position()
        short_state_symbol = short_state.get("symbol") if short_state else None
        if short_state_symbol and holdings.get(short_state_symbol, 0) == 0:
            recent_sell_price_short = trader.get_recent_sell_price(short_state_symbol, lookback_hours=24) or 0.0
            print(f"[P1-619] short recent_sell_price lookup: symbol={short_state_symbol} price={recent_sell_price_short}")

        reconcile_result = short_engine.reconcile_position(
            holdings, dry_run=dry_run, notifier=notifier, holdings_detail=holdings_detail,
            recent_sell_price=recent_sell_price_short
        )
        # P1-575: 정합성 clear 기록
        if reconcile_result == "CLEARED":
            trading_stats.record_short_reconcile_clear()
        # P1-600: ADOPTED 기록
        if reconcile_result == "ADOPTED":
            print(f"[SHORT_RECONCILE] 포지션 이어받기 완료 - 추가 매수 없이 청산 로직 편입")

        # P1-619: SHORT 멀티포지션 reconcile
        short_multi_manager = get_short_manager()
        if short_multi_manager.get_open_positions():
            multi_results = short_multi_manager.reconcile_all(
                holdings=holdings,
                get_recent_sell_price_func=trader.get_recent_sell_price,
            )
            for pos_id, result in multi_results.items():
                if result == "CLEARED":
                    trading_stats.record_short_reconcile_clear()
                    print(f"[SHORT_MULTI_RECONCILE] CLEARED id={pos_id}")

    # P1-568: 포지션 상태 업데이트
    if short_engine.has_position():
        _cycle_summary["pos"] = "OPEN"

    if short_engine.enabled:
        short_engine.print_status()

        # 포지션 보유 중이면 청산 조건 체크
        if short_engine.has_position():
            # P1-622: 지정가 익절 체결 확인 (최우선)
            limit_tp_info = short_engine.get_limit_tp_info()
            if limit_tp_info["has_order"]:
                limit_filled, limit_fill_price = short_engine.check_limit_order_fill(trader)
                if limit_filled:
                    # 지정가 익절 체결 완료 → 포지션 청산 처리
                    pos = short_engine.get_position()
                    if pos:
                        pnl = (limit_fill_price - pos.entry_price) * pos.quantity
                        pnl_pct = (limit_fill_price - pos.entry_price) / pos.entry_price * 100
                        print(f"\n[SHORT_LIMIT_TP] 지정가 익절 체결!")
                        print(f"✅ 청산 완료: {pos.quantity:.8f} @ {limit_fill_price:,.0f}원")
                        print(f"💵 손익: {pnl:+,.0f}원 ({pnl_pct:+.2f}%)")
                        print(f"[SHORT_TRADE] side=LIMIT_SELL symbol={pos.symbol} qty={pos.quantity:.8f} price={limit_fill_price:,.0f} pnl_pct={pnl_pct:+.2f}% pnl_krw={pnl:+,.0f}")

                        # 포지션 청산 처리
                        short_engine.close_position(ShortExitReason.TAKE_PROFIT, trader=trader)

                        # 멀티 포지션 매니저 정리
                        multi_pos = get_position_by_symbol("SHORT", pos.symbol)
                        if multi_pos:
                            close_multi_position(
                                track="SHORT",
                                position_id=multi_pos.id,
                                exit_price=limit_fill_price,
                                exit_quantity=pos.quantity,
                                reason="limit_take_profit",
                            )
                            print(f"[SHORT_MULTI] closed id={multi_pos.id} symbol={pos.symbol}")

                        # 거래 기록
                        trading_stats.record_trade(
                            symbol=pos.symbol,
                            entry_price=pos.entry_price,
                            exit_price=limit_fill_price,
                            quantity=pos.quantity,
                            exit_reason="limit_take_profit",
                        )

                        # SHORT 청산 기록
                        holding_minutes = (datetime.now() - pos.entry_time).total_seconds() / 60
                        trading_stats.record_short_exit(pnl, holding_minutes)

                        if notifier:
                            notifier.send_trade_alert(
                                action="SELL",
                                symbol=pos.symbol,
                                price=limit_fill_price,
                                quantity=pos.quantity,
                                amount=limit_fill_price * pos.quantity,
                                reason="[SHORT_ENGINE] limit_take_profit",
                                pnl=pnl,
                                pnl_pct=pnl_pct,
                            )

                        _cycle_summary["exit"] = "LIMIT_TP"
                        _cycle_summary["reason"] = "limit_take_profit"
                        _cycle_summary["pos"] = "CLOSED"
                        _print_cycle_summary()
                        return  # 지정가 익절 체결 완료, 사이클 종료

            # P1-605: 크로스 심볼 가드 - state 심볼과 사이클 심볼이 다르면 EXIT 스킵
            pos_for_guard = short_engine.get_position()
            if pos_for_guard and pos_for_guard.symbol != symbol:
                print(f"[SHORT_EXIT] CROSS_SYMBOL_GUARD state={pos_for_guard.symbol} cycle={symbol} → EXIT 스킵")
                should_exit = False
                exit_reason = ShortExitReason.NONE
                exit_msg = f"cross_symbol_guard state={pos_for_guard.symbol} cycle={symbol}"
            else:
                should_exit, exit_reason, exit_msg = short_engine.check_exit(
                    current_price=context.current_price,
                    ai_decision="HOLD",  # AI 분석 전이므로 HOLD
                )

            if should_exit:
                print(f"\n[SHORT_ENGINE] 청산 신호: {exit_reason.value}")
                print(f"  상세: {exit_msg}")

                # 청산 실행
                pos = short_engine.get_position()
                # P1-576: DRY_RUN 테스트 시 실제 잔고가 0이어도 엔진 포지션이 있으면 SELL 실행
                sell_qty = position if position > 0 else (pos.quantity if pos else 0)
                if pos and sell_qty > 0:
                    print(f"🔴 SHORT 엔진 청산 실행: {sell_qty:.8f}")

                    # P1-622: 지정가 익절 주문이 있으면 취소 (시장가 청산 전)
                    limit_tp_info = short_engine.get_limit_tp_info()
                    if limit_tp_info["has_order"]:
                        print(f"[SHORT_LIMIT_TP] 시장가 청산 전 지정가 취소")
                        short_engine.cancel_limit_order(trader)

                    # P1-608: CLOSING 상태 전환 (매도 주문 전)
                    short_position_state.set_closing(reason=exit_reason.value)

                    # P1-576: 실제 잔고 없으면 엔진 포지션 수량으로 SELL 실행
                    if position > 0:
                        result = trader.execute_sell(symbol, sell_all=True)
                    else:
                        result = trader.execute_sell(symbol, quantity=sell_qty)

                    if result.success:
                        # 손익 계산
                        pnl = (result.price - pos.entry_price) * result.quantity
                        pnl_pct = (result.price - pos.entry_price) / pos.entry_price * 100
                        print(f"✅ 청산 완료: {result.quantity:.8f} @ {result.price:,.0f}원")
                        print(f"💵 손익: {pnl:+,.0f}원 ({pnl_pct:+.2f}%)")
                        # P1-567: 표준 거래 로그
                        fee = getattr(result, 'fee', 0) or 0
                        print(f"[SHORT_TRADE] side=SELL symbol={symbol} qty={result.quantity:.8f} price={result.price:,.0f} pnl_pct={pnl_pct:+.2f}% pnl_krw={pnl:+,.0f} fee={fee:.0f}")

                        # Phase 4: TIMEOUT 분류 및 정책 적용 (BAD_ENTRY → 쿨다운)
                        if exit_reason == ShortExitReason.TIMEOUT:
                            mfe_pct = (pos.highest_price - pos.entry_price) / pos.entry_price if pos.entry_price > 0 else 0
                            short_engine.record_timeout_exit(symbol, mfe_pct, target_tp_pct=short_engine.tp_pct)

                        # 엔진 포지션 정리 (P1-584: SHORT SSOT는 short_engine만)
                        short_engine.close_position(exit_reason, trader=trader)

                        # P1-614: 멀티 포지션 매니저에서도 포지션 정리
                        multi_pos = get_position_by_symbol("SHORT", symbol)
                        if multi_pos:
                            close_multi_position(
                                track="SHORT",
                                position_id=multi_pos.id,
                                exit_price=result.price,
                                exit_quantity=result.quantity,
                                reason=exit_reason.value,
                            )
                            print(f"[SHORT_MULTI] closed id={multi_pos.id} symbol={symbol}")
                        else:
                            print(f"[SHORT_MULTI][WARN] position not found for {symbol}")

                        # 거래 기록
                        trading_stats.record_trade(
                            symbol=symbol,
                            entry_price=pos.entry_price,
                            exit_price=result.price,
                            quantity=result.quantity,
                            exit_reason=exit_reason.value,
                        )

                        # P1-575: SHORT 청산 기록
                        holding_minutes = (datetime.now() - pos.entry_time).total_seconds() / 60
                        trading_stats.record_short_exit(pnl, holding_minutes)

                        logger.log_trade_execution("SELL", symbol, result.price, result.quantity, result.amount, True)

                        if notifier:
                            notifier.send_trade_alert(
                                action="SELL",
                                symbol=symbol,
                                price=result.price,
                                quantity=result.quantity,
                                amount=result.amount,
                                reason=f"[SHORT_ENGINE] {exit_reason.value}: {exit_msg}",
                                pnl=pnl,
                                pnl_pct=pnl_pct,
                            )
                        # P1-572: SELL 성공 시 재시도 상태 초기화
                        short_engine.mark_sell_success()
                        # P1-568: 사이클 요약
                        _cycle_summary["exit"] = "EXIT"
                        _cycle_summary["reason"] = exit_reason.value
                        _cycle_summary["pos"] = "CLOSED"
                        _print_cycle_summary()
                        return  # 청산 완료, 사이클 종료
                    else:
                        # P1-567: 실패 로그
                        print(f"[SHORT_TRADE][ERR] side=SELL code=FAIL msg={result.message}")
                        # P1-608: CLOSING → OPEN 롤백 (매도 실패)
                        short_position_state.rollback_closing()
                        # P1-572: SELL 재시도 정책
                        retry_status = short_engine.mark_sell_failed()
                        retry_info = short_engine.get_sell_retry_info()
                        # P1-575: SELL 재시도 기록
                        trading_stats.record_short_sell_retry()
                        if retry_status == "SAFE_HOLD":
                            print(f"[SHORT_SELL_RETRY] SAFE_HOLD activated - manual intervention required")
                            _cycle_summary["exit"] = "SAFE_HOLD"
                            _cycle_summary["reason"] = "sell_retry_exhausted"
                            if notifier:
                                # P1-602: dedup 적용 (SAFE_HOLD 반복 알림 방지)
                                send_deduped_alert(
                                    notifier,
                                    scope="SHORT",
                                    symbol=symbol,
                                    case="SAFE_HOLD",
                                    message=f"SHORT SELL 재시도 초과\nsymbol={symbol}\nretry={retry_info['retry_count']}/{retry_info['max_retries']}\n수동 확인 필요",
                                    context="SHORT_SELL_SAFE_HOLD"
                                )
                        else:
                            print(f"[SHORT_SELL_RETRY] will retry next cycle (backoff={retry_info['backoff_sec']}s)")
                            _cycle_summary["exit"] = "RETRY_PENDING"
                            _cycle_summary["reason"] = f"sell_fail_retry_{retry_info['retry_count']}"
                            if notifier:
                                # P1-602: dedup 적용 (재시도 알림 폭주 방지)
                                send_deduped_alert(
                                    notifier,
                                    scope="SHORT",
                                    symbol=symbol,
                                    case="SELL_RETRY",
                                    message=result.message,
                                    context="SHORT 엔진 청산 실패 (재시도 예정)"
                                )

    # 4. AI 분석 요청 (P0-106: 실패 시 HOLD 폴백)
    # P1-623: AI 스로틀 + 패닉콜 게이트
    _short_rsi = _pick_rsi(indicators) if indicators else None
    _short_price = context.current_price

    run_short_ai, short_ai_reason = ai_throttle_state.should_run_ai(
        "SHORT", symbol, _short_price, _short_rsi
    )

    ai_failed = False

    if run_short_ai:
        print(f"🧠 {ai.name} 분석 요청 중... [{short_ai_reason}]")
        try:
            decision: TradingDecision = ai.analyze(context)
            # P0-106: 응답 스키마 검증 (confidence/amount 클램프)
            decision = validate_decision(decision, balance=balance, min_order_amount=get_min_buy_order_krw())

            # P1-623: AI 호출 결과 캐시 저장
            ai_throttle_state.record_ai_call("SHORT", symbol, _short_price, {
                "action": decision.action.value,
                "confidence": decision.confidence,
                "reason": decision.reason,
                "allocation": decision.allocation,
                "use_reserve": decision.use_reserve,
                "reserve_allocation": decision.reserve_allocation,
                "expected_gain_pct": decision.expected_gain_pct,
                "symbol": symbol,
            }, reason=short_ai_reason)

        except Exception as e:
            # P0-106: AI 실패 시 HOLD로 폴백 (return 금지)
            error_type = type(e).__name__
            decision = create_fallback_decision(
                symbol=symbol,
                error_type=error_type,
                error_msg=str(e),
                provider=ai.name,
            )
            logger.log_error("AI 분석", e)
            ai_failed = True

            # P1-602: AI 실패 알림 (dedup 적용)
            if notifier:
                send_deduped_alert(
                    notifier,
                    scope="SYNC",
                    symbol=symbol,
                    case="AI_FAIL",
                    message=f"AI 분석 실패 ({error_type})",
                    context=f"{symbol} - HOLD로 처리됨"
                )
    else:
        # P1-623: 캐시된 AI 판단 재사용
        cached = ai_throttle_state.get_cached_decision("SHORT", symbol)
        if cached:
            decision = TradingDecision(
                action=Action(cached.get("action", "HOLD")),
                symbol=symbol,
                confidence=cached.get("confidence", 0.0),
                reason=f"[CACHED] {cached.get('reason', '')}",
                allocation=cached.get("allocation", 1.0),
                use_reserve=cached.get("use_reserve", False),
                reserve_allocation=cached.get("reserve_allocation", 0.0),
                expected_gain_pct=cached.get("expected_gain_pct"),
            )
            print(f"[SHORT_AI_CACHE] ♻️ 캐시 사용 ({short_ai_reason}) → action={decision.action.value} confidence={decision.confidence:.0%}")
        else:
            decision = create_fallback_decision(
                symbol=symbol,
                error_type="NO_CACHE",
                error_msg="캐시 없음 - HOLD 폴백",
                provider=ai.name,
            )
            print(f"[SHORT_AI_CACHE] 캐시 없음 → HOLD ({short_ai_reason})")

    logger.log_ai_decision(
        ai.name,
        decision.action.value,
        decision.confidence,
        decision.reason,
    )

    # 5. AI 판단 결과 출력
    print("\n" + "-" * 60)
    print("📋 AI 판단 결과")
    print("-" * 60)
    print(f"  액션: {decision.action.value}")
    print(f"  확신도: {decision.confidence:.0%}")
    # P1-610: allocation 정보 출력
    print(f"  배분: {decision.allocation:.0%}")
    if decision.use_reserve:
        print(f"  예비자금: 사용 ({decision.reserve_allocation:.0%})")
    print(f"  이유: {decision.reason}")
    if decision.analysis and isinstance(decision.analysis, str):
        print(f"\n  [상세 분석]\n  {decision.analysis[:500]}...")
    print("-" * 60 + "\n")

    # P1-616: 품질 추적 (AI 확신도 기반)
    ai_confidence_pct = decision.confidence * 100 if decision.confidence else 0
    price_is_zero = context.current_price == 0 or context.current_price is None
    if price_is_zero or ai_confidence_pct < 30:
        short_scan_state.increment_low_quality()
        if price_is_zero:
            print(f"[SHORT_SCAN_QUALITY] low quality: price=0")
        else:
            print(f"[SHORT_SCAN_QUALITY] low quality: confidence={ai_confidence_pct:.0f}%")
    else:
        short_scan_state.reset_low_quality()

    # ========================================
    # P1-556: SHORT 엔진 독립 진입 체크
    # ========================================
    # P1-610: 멀티 포지션 슬롯 체크
    can_open_short, short_slot_reason = can_open_new_position("SHORT", symbol)
    if not can_open_short:
        print(f"[SHORT_MULTI] 진입 불가: {short_slot_reason}")

    # SHORT 엔진이 활성화되어 있고 포지션이 없으면 진입 판단
    if short_engine.enabled and not short_engine.has_position() and can_open_short:
        # MA alignment 계산
        ma5 = indicators.get('MA5')
        ma20 = indicators.get('MA20')
        ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"
        volatility_pct = abs(indicators.get('price_change_24h', 0)) * 100

        should_enter, engine_amount, entry_reason = short_engine.should_enter(
            symbol=symbol,
            current_price=context.current_price,
            available_krw=balance,
            ai_decision=decision.action.value,
            ai_confidence=decision.confidence * 100 if decision.confidence else 0,
            min_order_krw=get_min_buy_order_krw(),
            trend=indicators.get('trend', 'NEUTRAL'),
            ma_alignment=ma_alignment,
            rsi=indicators.get('RSI', 50),
            volatility_pct=volatility_pct,
            change_24h_pct=indicators.get('price_change_24h', 0) * 100,  # P1-565
            volume_24h_krw=indicators.get('volume_24h_krw', 0),  # P1-565
        )

        if should_enter:
            # P1-610: AI allocation 기반 매수 금액 계산
            alloc_result = calculate_buy_amount_from_decision(
                track="SHORT",
                total_krw=short_total_krw,
                allocation=decision.allocation,
                use_reserve=decision.use_reserve,
                reserve_allocation=decision.reserve_allocation,
                ai_confidence=decision.confidence,
                min_order_krw=get_min_buy_order_krw(),
            )

            if alloc_result.can_buy:
                final_amount = alloc_result.total_amount
                print(f"\n🟢 SHORT 진입 (AI 배분 {decision.allocation:.0%})")
                print(f"[SHORT_ALLOC] base={alloc_result.base_amount:,.0f} reserve={alloc_result.reserve_amount:,.0f} total={final_amount:,.0f}")
            else:
                # AI allocation 불가 시 allocation=1.0으로 재시도 (트랙 비율 예산 사용)
                retry_result = calculate_buy_amount_from_decision(
                    track="SHORT",
                    total_krw=short_total_krw,
                    allocation=1.0,
                    use_reserve=False,
                    reserve_allocation=0.0,
                    ai_confidence=decision.confidence,
                    min_order_krw=get_min_buy_order_krw(),
                )
                if retry_result.can_buy:
                    final_amount = retry_result.total_amount
                    print(f"[SHORT_ALLOC] ratio fallback={final_amount:,.0f}")
                else:
                    final_amount = engine_amount
                    print(f"[SHORT_ALLOC] ORDER_KRW fallback={final_amount:,.0f}")

            result = trader.execute_buy(symbol, final_amount)

            if result.success:
                print(f"✅ 매수 완료: {result.quantity:.8f} @ {result.price:,.0f}원")
                # 잔고 차감 기록
                trading_stats.record_buy(symbol, result.amount)
                # P1-567: 표준 거래 로그
                fee = getattr(result, 'fee', 0) or 0
                order_id = getattr(result, 'order_id', 'N/A') or 'N/A'
                print(f"[SHORT_TRADE] side=BUY symbol={symbol} qty={result.quantity:.8f} price={result.price:,.0f} krw={final_amount:,.0f} fee={fee:.0f} order_id={order_id}")

                # P1-584: SHORT 포지션 기록 (SSOT는 short_engine만)
                # position_manager는 SHORT 관리 안함
                # Phase 3B LIVE: 진입 메타데이터 (Phase 4 분석 재료)
                # P1-623: 헬퍼 함수로 값 정규화
                _rsi = _pick_rsi(indicators)
                _egp = _norm_expected_gain(decision.expected_gain_pct)
                entry_meta = {
                    "rsi": _rsi,
                    "rsi_slope": None,  # TODO: ohlcv_cache 연동 시 추가
                    "expected_gain_pct": _egp,
                    "ai_confidence": decision.confidence,
                    "volatility_pct": volatility_pct,
                }
                # P1-623: 디버그 로그 (원인 추적용)
                print(f"[SHORT][META_DEBUG] raw_rsi={indicators.get('RSI')} raw_egp={decision.expected_gain_pct}")
                print(f"[SHORT][META_DEBUG] norm_rsi={_rsi} norm_egp={_egp}")
                short_engine.open_position(symbol, result.price, result.quantity, entry_meta=entry_meta)

                # P1-622: 지정가 익절 주문 등록
                target_price = short_engine.calculate_target_price(
                    entry_price=result.price,
                    expected_gain_pct=decision.expected_gain_pct,
                )
                limit_uuid = short_engine.register_limit_take_profit(
                    trader=trader,
                    symbol=symbol,
                    quantity=result.quantity,
                    target_price=target_price,
                )
                if limit_uuid:
                    print(f"[SHORT_LIMIT_TP] 지정가 익절 등록 완료: target={target_price:,.0f}원")
                else:
                    print(f"[SHORT_LIMIT_TP][WARN] 지정가 익절 등록 실패 - 기존 로직으로 폴백")

                # P1-610: 멀티 포지션 매니저에도 기록
                record_position_opened(
                    track="SHORT",
                    symbol=symbol,
                    entry_price=result.price,
                    quantity=result.quantity,
                    entry_reason=entry_reason,
                    allocation_pct=decision.allocation,
                    used_reserve=decision.use_reserve,
                    reserve_pct=decision.reserve_allocation,
                )

                # 매수 히스토리 기록 (ops_console 표시용)
                from src.state.position_history import record_entry
                record_entry(
                    track="SHORT",
                    symbol=symbol,
                    entry_price=result.price,
                    quantity=result.quantity,
                    entry_reason=entry_reason,
                )

                # P1-575: SHORT 진입 기록
                trading_stats.record_short_entry()

                logger.log_trade_execution("BUY", symbol, result.price, result.quantity, result.amount, True)

                if notifier:
                    notifier.send_trade_alert(
                        action="BUY",
                        symbol=symbol,
                        price=result.price,
                        quantity=result.quantity,
                        amount=result.amount,
                        reason=f"[SHORT_ENGINE] {entry_reason}",
                    )
                # P1-568: 사이클 요약
                _cycle_summary["entry"] = "ENTER"
                _cycle_summary["pos"] = "OPEN"
                _cycle_summary["reason"] = "short_engine_entry"
                _print_cycle_summary()
                return  # SHORT 엔진 진입 완료, 사이클 종료
            else:
                # P1-567: 실패 로그
                print(f"[SHORT_TRADE][ERR] side=BUY code=FAIL msg={result.message}")
                # P1-568: 사이클 요약
                _cycle_summary["entry"] = "SKIP(buy_fail)"
                _cycle_summary["reason"] = "short_engine_buy_fail"
                if notifier:
                    notifier.send_error_alert(result.message, "SHORT 엔진 매수 실패")

    # 6. 뉴스 필터 체크 (매수 시에만)
    news_blocked = False
    if decision.action == Action.BUY:
        print("\n📰 뉴스 필터 확인 중...")
        try:
            news_result = analyzer.check_news_filter(hours=6)
            if news_result.should_block:
                print(f"⚠️ 뉴스 필터 발동: {news_result.reason}")
                if news_result.news_items:
                    print("  관련 뉴스:")
                    for item in news_result.news_items[:3]:
                        print(f"  - {item.title[:50]}...")
                news_blocked = True
                logger.log_news_filter(True, news_result.reason, len(news_result.news_items))
            else:
                print("✅ 뉴스 필터 통과 - 진입 가능")
                logger.log_news_filter(False, "통과", 0)
        except Exception as e:
            print(f"[뉴스 필터 오류: {e}] 필터 무시하고 진행")
            logger.log_error("뉴스 필터", e)

    # 7. 매매 실행
    if decision.action == Action.BUY:
        # 뉴스 필터로 차단된 경우
        if news_blocked:
            print("⏸️ 뉴스 필터에 의해 매수 차단됨")

            # P1-509: 뉴스 차단 이벤트 계측
            try:
                # effective_buy_krw 계산 (차단되지 않았다면 주문했을 금액)
                blocked_amount = decision.amount if decision.amount else balance * 0.5
                if LIVE_TEST_PARAMS.get('enabled', False):
                    max_buy_ratio = LIVE_TEST_PARAMS.get('max_buy_ratio', 0.2)
                    max_buy_krw = LIVE_TEST_PARAMS.get('max_buy_krw', 50000)
                    blocked_amount = min(blocked_amount, balance * max_buy_ratio, max_buy_krw)
                min_order_krw = get_min_buy_order_krw()

                # MA alignment 계산
                ma5 = indicators.get('MA5')
                ma20 = indicators.get('MA20')
                ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"

                # 뉴스 카운트
                news_count_total = len(news_result.news_items) if news_result.news_items else 0
                # news_result.reason에서 악재 건수 추출 (예: "악재 뉴스 2건 감지")
                neg_match = re.search(r'(\d+)건', news_result.reason)
                news_count_negative = int(neg_match.group(1)) if neg_match else news_count_total

                # 추적기에 기록
                tracker = get_news_block_tracker()
                tracker.record_block(
                    symbol=symbol,
                    effective_buy_krw=blocked_amount,
                    min_order_krw=min_order_krw,
                    news_count_total=news_count_total,
                    news_count_negative=news_count_negative,
                    decision_confidence=decision.confidence if decision.confidence else 0,
                    trend=indicators.get('trend', 'N/A'),
                    rsi=indicators.get('RSI', 0),
                    ma_alignment=ma_alignment,
                    block_reason=news_result.reason,
                )
            except Exception as e:
                print(f"[P1-509] 뉴스 차단 계측 실패 (무시): {e}")

            if notifier:
                notifier.send_message(
                    f"📰 [뉴스 필터 발동]\n\n"
                    f"AI 매수 신호가 발생했으나 뉴스 필터에 의해 차단되었습니다.\n"
                    f"이유: {news_result.reason}"
                )
            return

        # P0-103: 진입 가드 체크 (포지션 중복 + 동일 4시간봉 재진입 방지)
        can_enter, guard_reason, candle_key = can_enter_trade(symbol, position_manager)
        if not can_enter:
            print(f"⏸️ 진입 가드에 의해 매수 차단됨: {guard_reason}")
            # P1-514: 정책 차단은 ERROR가 아닌 INFO로 기록
            logger.log_policy_block("EntryGuard", guard_reason, f"candle_key={candle_key}")
            return

        # P1-553: SHORT 엔진 진입 체크
        # MA alignment 미리 계산 (SHORT 엔진 및 로그에서 사용)
        ma5 = indicators.get('MA5')
        ma20 = indicators.get('MA20')
        ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"
        volatility_pct = abs(indicators.get('price_change_24h', 0)) * 100

        engine_buy_amount = None
        if short_engine.enabled:
            should_buy, engine_buy_amount, entry_reason = short_engine.should_enter(
                symbol=symbol,
                current_price=context.current_price,
                available_krw=balance,
                ai_decision=decision.action.value,
                ai_confidence=decision.confidence * 100 if decision.confidence else 0,
                min_order_krw=get_min_buy_order_krw(),
                trend=indicators.get('trend', 'NEUTRAL'),
                ma_alignment=ma_alignment,
                rsi=indicators.get('RSI', 50),
                volatility_pct=volatility_pct,
                change_24h_pct=indicators.get('price_change_24h', 0) * 100,  # P1-565
                volume_24h_krw=indicators.get('volume_24h_krw', 0),  # P1-565
            )
            if not should_buy:
                print(f"⏸️ SHORT 엔진에 의해 매수 차단됨: {entry_reason}")
                logger.log_policy_block("ShortEngine", entry_reason, f"symbol={symbol}")
                return

        # P1-503: DecisionContext 로그 (BUY 진입 직전)
        # ma5, ma20, ma_alignment 이미 계산됨 (P1-553)
        # P1-507: 에러 컨텍스트 업데이트
        _error_context["decision_context"] = {
            "mode": "DRY" if dry_run else "LIVE",
            "trend": indicators.get('trend', 'N/A'),
            "ma_alignment": ma_alignment,
            "rsi": indicators.get('RSI', 0),
            "news_block": news_blocked,
            "entry_guard": "ALLOW",
        }
        _error_context["last_action"] = "BUY"
        print("\n" + "=" * 50)
        print("[DecisionContext]")
        print(f"  mode={'DRY' if dry_run else 'LIVE'}")
        print(f"  trend={indicators.get('trend', 'N/A')}")
        print(f"  ma_alignment={ma_alignment}")
        print(f"  rsi={indicators.get('RSI', 0):.1f}")
        print(f"  news_block={news_blocked}")
        print(f"  entry_guard=ALLOW")
        print("=" * 50)

        # 매수 금액 결정 (P1-107: 소액 테스트 상한 적용)
        # P1-553: SHORT 엔진이 금액을 지정한 경우 우선 사용
        if engine_buy_amount and engine_buy_amount > 0:
            amount = engine_buy_amount
            print(f"[SHORT_ENGINE] 매수 금액: {amount:,.0f}원 (SHORT_ORDER_KRW)")
        else:
            amount = decision.amount
            if not amount:
                # 기본: 잔고의 50%
                amount = balance * 0.5

        # P1-107: 소액 테스트 상한 클램프
        if LIVE_TEST_PARAMS.get('enabled', False):
            max_buy_ratio = LIVE_TEST_PARAMS.get('max_buy_ratio', 0.2)
            max_buy_krw = LIVE_TEST_PARAMS.get('max_buy_krw', 50000)
            min_order = get_min_buy_order_krw()

            # 가용 잔고의 20%와 절대 상한 중 작은 값 적용
            max_buy_by_ratio = balance * max_buy_ratio
            max_buy = min(max_buy_by_ratio, max_buy_krw)

            if amount > max_buy:
                print(f"[P1-107] 매수 금액 클램프: {amount:,.0f}원 → {max_buy:,.0f}원 (잔고 {max_buy_ratio*100:.0f}% 또는 절대상한)")
                amount = max_buy

            # 최소 금액 체크 (소액 테스트 기준)
            if amount < min_order:
                print(f"⏸️ 매수 금액 부족: {amount:,.0f}원 < {min_order:,.0f}원")
                return
        else:
            # 기존 로직: 최소 금액 체크
            max_buy_ratio = 0.5  # 기본값
            max_buy_krw = balance  # 제한 없음
            min_order = get_min_buy_order_krw()
            if amount < min_order:
                print(f"⏸️ 매수 금액 부족: {amount:,.0f}원 < {min_order:,.0f}원")
                return

        # P1-503: BudgetContext 로그
        effective_limit = "RATIO" if (total_krw * max_buy_ratio) < max_buy_krw else "ABSOLUTE"
        # P1-507: 에러 컨텍스트 업데이트
        _error_context["budget_context"] = {
            "total_krw": total_krw,
            "max_buy_ratio": max_buy_ratio,
            "max_buy_krw": max_buy_krw,
            "effective_buy_krw": amount,
            "limit_applied": effective_limit,
        }
        print("\n[BudgetContext]")
        print(f"  total_krw={total_krw:,.0f}")
        print(f"  max_buy_ratio={max_buy_ratio}")
        print(f"  max_buy_krw={max_buy_krw:,.0f}")
        print(f"  effective_buy_krw={amount:,.0f}")
        print(f"  limit_applied={effective_limit}")

        # P1-503: BUY_PREVIEW 로그
        current_price = context.current_price
        expected_qty = amount / current_price if current_price > 0 else 0
        stop_loss_pct = RISK_PARAMS.get('stop_loss_pct', 0.02)
        take_profit_pct = RISK_PARAMS.get('take_profit_pct', 0.05)
        print("\n[BUY_PREVIEW]")
        print(f"  price={current_price:,.0f}")
        print(f"  qty={expected_qty:.8f}")
        print(f"  krw={amount:,.0f}")
        print(f"  stop_loss=-{stop_loss_pct*100:.0f}%")
        print(f"  take_profit=+{take_profit_pct*100:.0f}%")
        print()

        print(f"🟢 매수 실행: {amount:,.0f}원")
        result = trader.execute_buy(symbol, amount)

        if result.success:
            print(f"✅ 매수 완료: {result.quantity:.8f} @ {result.price:,.0f}원")

            # 잔고 차감 기록
            trading_stats.record_buy(symbol, result.amount)

            # P0-103: 진입 성공 기록 (동일 4시간봉 재진입 방지)
            record_entry_attempt(symbol, candle_key, success=True)

            # 포지션 기록 (손절 추적용)
            position_manager.open_position(symbol, result.price, result.quantity)
            position_manager.print_status(symbol, result.price)

            # P1-553: SHORT 엔진 포지션 등록
            if short_engine.enabled:
                # Phase 3B LIVE: 진입 메타데이터 (Phase 4 분석 재료)
                # P1-623: 헬퍼 함수로 값 정규화
                _rsi = _pick_rsi(indicators)
                _egp = _norm_expected_gain(getattr(decision, 'expected_gain_pct', None))
                entry_meta = {
                    "rsi": _rsi,
                    "rsi_slope": None,  # TODO: ohlcv_cache 연동 시 추가
                    "expected_gain_pct": _egp,
                    "ai_confidence": decision.confidence if decision.confidence else None,
                    "volatility_pct": volatility_pct,
                }
                # P1-623: 디버그 로그 (원인 추적용)
                print(f"[SHORT][META_DEBUG] raw_rsi={indicators.get('RSI')} raw_egp={getattr(decision, 'expected_gain_pct', None)}")
                print(f"[SHORT][META_DEBUG] norm_rsi={_rsi} norm_egp={_egp}")
                short_engine.open_position(symbol, result.price, result.quantity, entry_meta=entry_meta)

            logger.log_trade_execution("BUY", symbol, result.price, result.quantity, result.amount, True)
            # 텔레그램 알림
            if notifier:
                notifier.send_trade_alert(
                    action="BUY",
                    symbol=symbol,
                    price=result.price,
                    quantity=result.quantity,
                    amount=result.amount,
                    reason=decision.reason,
                )
        else:
            print(f"❌ 매수 실패: {result.message}")
            # P0-103: 진입 실패 - 재시도 허용 (candle_key 기록 안함)
            record_entry_attempt(symbol, candle_key, success=False)
            logger.log_trade_execution("BUY", symbol, 0, 0, amount, False, result.message)
            if notifier:
                notifier.send_error_alert(result.message, "매수 실패")

    elif decision.action == Action.SELL:
        if position <= 0:
            print("⏸️ 매도할 포지션이 없습니다.")
            return

        print(f"🔴 매도 실행: {position:.8f}")
        result = trader.execute_sell(symbol, sell_all=True)

        if result.success:
            print(f"✅ 매도 완료: {result.quantity:.8f} @ {result.price:,.0f}원")

            # 손익 계산 (포지션 데이터 있을 경우)
            pnl = None
            pnl_pct = None

            # LONG 포지션 처리
            if position_manager.has_position(symbol):
                pos = position_manager.close_position(symbol, ExitReason.AI_SIGNAL)
                if pos:
                    pnl = (result.price - pos.entry_price) * result.quantity
                    pnl_pct = (result.price - pos.entry_price) / pos.entry_price * 100
                    print(f"💵 손익: {pnl:+,.0f}원 ({pnl_pct:+.2f}%)")

                    # 거래 기록 (일일 손실 추적)
                    trading_stats.record_trade(
                        symbol=symbol,
                        entry_price=pos.entry_price,
                        exit_price=result.price,
                        quantity=result.quantity,
                        exit_reason=ExitReason.AI_SIGNAL.value,
                    )

            # P1-622: LONG position_state도 닫기
            long_state = long_position_state.load_position()
            if long_state and long_state.get("status") == "OPEN" and long_state.get("symbol") == symbol:
                long_position_state.close_position(reason="ai_sell", exit_price=result.price)
                print(f"[LONG_STATE] AI 매도로 state 닫힘")
                # LONG 멀티포지션도 닫기
                long_mgr = get_long_manager()
                long_pos_data = long_mgr.get_position_by_symbol(symbol)
                if long_pos_data:
                    long_mgr.close_position(long_pos_data.get("id"), "ai_sell", result.price)
                    print(f"[LONG_MULTI] AI 매도로 포지션 닫힘 id={long_pos_data.get('id')}")

            # P1-622: SHORT 포지션 처리 추가 (AI SELL 시 state 닫기)
            short_state = short_position_state.load_position()
            if short_state and short_state.get("status") == "OPEN" and short_state.get("symbol") == symbol:
                entry_price = short_state.get("entry_price", 0)
                if entry_price > 0 and pnl is None:  # LONG에서 계산 안 됐으면
                    pnl = (result.price - entry_price) * result.quantity
                    pnl_pct = (result.price - entry_price) / entry_price * 100
                    print(f"💵 SHORT 손익: {pnl:+,.0f}원 ({pnl_pct:+.2f}%)")
                short_position_state.close_position(reason="ai_sell", exit_price=result.price)
                print(f"[SHORT_STATE] AI 매도로 state 닫힘")
                # SHORT 멀티포지션도 닫기
                short_mgr = get_short_manager()
                pos_data = short_mgr.get_position_by_symbol(symbol)
                if pos_data:
                    short_mgr.close_position(pos_data.get("id"), "ai_sell", result.price)
                    print(f"[SHORT_MULTI] AI 매도로 포지션 닫힘 id={pos_data.get('id')}")

            logger.log_trade_execution("SELL", symbol, result.price, result.quantity, result.amount, True)
            # 텔레그램 알림
            if notifier:
                notifier.send_trade_alert(
                    action="SELL",
                    symbol=symbol,
                    price=result.price,
                    quantity=result.quantity,
                    amount=result.amount,
                    reason=decision.reason,
                    pnl=pnl,
                    pnl_pct=pnl_pct,
                )
        else:
            print(f"❌ 매도 실패: {result.message}")
            logger.log_trade_execution("SELL", symbol, 0, 0, 0, False, result.message)
            if notifier:
                notifier.send_error_alert(result.message, "매도 실패")

    else:  # HOLD
        # P1-503: DecisionContext 로그 (HOLD)
        ma5 = indicators.get('MA5')
        ma20 = indicators.get('MA20')
        ma_alignment = "BULLISH" if (ma5 and ma20 and ma5 > ma20) else "BEARISH" if (ma5 and ma20 and ma5 < ma20) else "NEUTRAL"
        # P1-507: 에러 컨텍스트 업데이트
        _error_context["decision_context"] = {
            "mode": "DRY" if dry_run else "LIVE",
            "trend": indicators.get('trend', 'N/A'),
            "ma_alignment": ma_alignment,
            "rsi": indicators.get('RSI', 0),
            "ai_action": "HOLD",
        }
        _error_context["last_action"] = "HOLD"
        print("\n" + "=" * 50)
        print("[DecisionContext]")
        print(f"  mode={'DRY' if dry_run else 'LIVE'}")
        print(f"  trend={indicators.get('trend', 'N/A')}")
        print(f"  ma_alignment={ma_alignment}")
        print(f"  rsi={indicators.get('RSI', 0):.1f}")
        print(f"  ai_action=HOLD")
        print("=" * 50)

        # P1-503/P1-504: BudgetContext 로그 (참고용)
        max_buy_ratio = LIVE_TEST_PARAMS.get('max_buy_ratio', 0.5) if LIVE_TEST_PARAMS.get('enabled', False) else 0.5
        max_buy_krw = LIVE_TEST_PARAMS.get('max_buy_krw', total_krw) if LIVE_TEST_PARAMS.get('enabled', False) else total_krw
        min_order = get_min_buy_order_krw()
        effective_buy = min(total_krw * max_buy_ratio, max_buy_krw)
        limit_applied = "RATIO" if (total_krw * max_buy_ratio) < max_buy_krw else "ABSOLUTE"
        can_buy = effective_buy >= min_order

        print("\n[BudgetContext]")
        print(f"  total_krw={total_krw:,.0f}")
        print(f"  max_buy_ratio={max_buy_ratio}")
        print(f"  max_buy_krw={max_buy_krw:,.0f}")
        print(f"  effective_buy_krw={effective_buy:,.0f}")
        print(f"  min_order_krw={min_order:,.0f}")
        print(f"  limit_applied={limit_applied}")
        print(f"  can_buy={can_buy}")

        # P1-503/P1-504: HOLD_SUMMARY 로그
        hold_reasons = []
        trend = indicators.get('trend', 'N/A')
        if trend == 'DOWNTREND':
            hold_reasons.append("TREND_DOWN")
        if ma_alignment == 'BEARISH':
            hold_reasons.append("MA_BEARISH")
        rsi_val = indicators.get('RSI', 50)
        if rsi_val > 70:
            hold_reasons.append("RSI_OVERBOUGHT")
        elif rsi_val < 30:
            hold_reasons.append("RSI_OVERSOLD")
        if ai_failed:
            hold_reasons.append("AI_FALLBACK")
        # P1-504: 예산 부족 사유 추가
        if not can_buy:
            hold_reasons.append(f"INSUFFICIENT_KRW(<{min_order})")
        if not hold_reasons:
            hold_reasons.append("AI_DECISION")

        print("\n[HOLD_SUMMARY]")
        print(f"  reason={' + '.join(hold_reasons)}")
        print(f"  confidence={decision.confidence:.0%}")
        print()

        print("⏸️ 관망 (HOLD) - 거래 없음")
        # P1-568: HOLD 요약
        _cycle_summary["entry"] = "SKIP(hold)"
        _cycle_summary["reason"] = "ai_hold"

    # P1-568: 사이클 요약 출력 (정상 종료)
    _print_cycle_summary()

    logger.log_cycle_end()
    print("\n✅ 사이클 완료")

    # 오늘 거래 요약 출력
    trading_stats.print_daily_summary()


def main():
    """메인 함수"""
    # P1-507: uncaught exception 자동 저장용 excepthook 설치
    install_excepthook(context_provider=get_error_context)

    # 환경변수 로드
    load_dotenv()

    # 명령줄 인자 파싱
    parser = argparse.ArgumentParser(description="coinet 자동매매 봇")
    parser.add_argument(
        "--symbol",
        type=str,
        default=os.getenv("TRADING_SYMBOL", "KRW-BTC"),
        help="거래 종목 (기본: KRW-BTC)",
    )
    parser.add_argument(
        "--ai",
        type=str,
        default=os.getenv("AI_PROVIDER", "gemini"),
        help="AI Provider (gemini, openai)",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="30분마다 반복 실행",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=30,
        help="반복 실행 간격 (분, 기본: 30)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=None,
        help="Dry Run 모드 강제 활성화",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="실거래 모드 (주의!)",
    )
    parser.add_argument(
        "--multi",
        action="store_true",
        help="멀티 코인 모드 (자동으로 최적 코인 선택)",
    )
    parser.add_argument(
        "--scan-count",
        type=int,
        default=10,
        help="스캔할 코인 수 (기본: 10)",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=60.0,
        help="최소 진입 점수 (기본: 60)",
    )
    # P1-552: 단발 실행 옵션
    parser.add_argument(
        "--once",
        action="store_true",
        help="1회 사이클만 실행 후 종료 (테스트/점검용)",
    )

    args = parser.parse_args()

    # P1-589: OPS_LAUNCHED 가드 (LIVE 모드 직접 실행 차단)
    # ops_start.sh → run.sh 경로에서만 OPS_LAUNCHED=1 주입됨
    # docker exec / 수동 python 실행으로 LIVE 진입 불가
    if args.live and not os.getenv("OPS_LAUNCHED"):
        print("❌ LIVE execution blocked: not launched via ops_start.sh")
        print("   운영 시작: ./scripts/ops_start.sh")
        sys.exit(1)

    # P1-598: LONG LIVE 가드 (테스트 플래그 LIVE 차단)
    long_enabled = os.getenv("LONG_TRACK_ENABLED", "").lower() in ("true", "1", "yes")
    long_force_enter = os.getenv("LONG_TEST_FORCE_ENTER", "").lower() in ("true", "1", "yes")
    long_force_exit = os.getenv("LONG_TEST_FORCE_EXIT", "").lower() in ("true", "1", "yes")
    long_live_allow = os.getenv("LONG_LIVE_ALLOW", "").upper() == "YES"

    if args.live and long_enabled:
        # LIVE + LONG 조합 시 테스트 플래그 차단
        if long_force_enter or long_force_exit:
            print("❌ LIVE + LONG test flags blocked")
            print("   LONG_TEST_FORCE_ENTER/EXIT는 DRY_RUN에서만 허용")
            sys.exit(1)
        # LIVE + LONG 조합 시 LONG_LIVE_ALLOW 필요
        if not long_live_allow:
            print("❌ LIVE + LONG blocked: LONG_LIVE_ALLOW=YES 미설정")
            print("   .env에 LONG_LIVE_ALLOW=YES 추가 필요")
            sys.exit(1)
        print("[LONG_CONFIG] LIVE + LONG_LIVE_ALLOW=YES ✅")

    # P1-552: --loop와 --once 동시 사용 불가
    if args.loop and args.once:
        print("❌ 오류: --loop와 --once는 동시에 사용할 수 없습니다.")
        return

    # P1-107: 심볼 enabled 체크 (--symbol 우회 방지)
    from src.config import SHORT_TRACK_SYMBOLS
    if args.symbol in SHORT_TRACK_SYMBOLS:
        if not SHORT_TRACK_SYMBOLS[args.symbol].get('enabled', False):
            print(f"\n❌ 오류: {args.symbol}은 현재 비활성화 상태입니다.")
            print(f"   config.py에서 enabled=False로 설정되어 있습니다.")
            print(f"   활성화된 심볼: {[s for s, c in SHORT_TRACK_SYMBOLS.items() if c.get('enabled')]}")
            return

    # Dry Run 설정
    if args.live:
        dry_run = False
        print("\n⚠️  경고: 실거래 모드로 실행됩니다!")

        # P1-527: --live 플래그와 DRY_RUN 환경변수 정합성 체크
        dry_run_env = os.getenv("DRY_RUN", "").strip().lower()
        if dry_run_env in ("true", "1", "yes"):
            print("⚠️  [P1-527] 경고: --live 플래그가 설정되었으나 DRY_RUN 환경변수가 true입니다.")
            print("   → --live 플래그가 우선 적용되어 실거래로 동작합니다.")
            print("   → 의도한 동작이 아니라면 run.sh live를 사용하세요.")

        # P1-501: LIVE_CONFIRM 환경변수로 비대화형 승인 지원
        live_confirm = os.getenv("LIVE_CONFIRM", "").strip().lower()
        if live_confirm in ("y", "yes", "true", "1"):
            print("✅ LIVE_CONFIRM 환경변수로 실거래 확인 자동 승인")
        else:
            print("⚠️  실제 돈이 거래됩니다. 계속하시겠습니까? (y/N)")
            try:
                confirm = input().strip().lower()
                if confirm != 'y':
                    print("취소됨.")
                    return
            except EOFError:
                print("\n❌ 무인 환경에서는 LIVE_CONFIRM 환경변수가 필요합니다.")
                print("   .env 파일에 LIVE_CONFIRM=yes 를 추가하거나")
                print("   docker run -e LIVE_CONFIRM=yes 옵션을 사용하세요.")
                return
    elif args.dry_run:
        dry_run = True
    else:
        # 환경변수에서 읽기 (기본: True)
        dry_run_env = os.getenv("DRY_RUN", "true").lower()
        dry_run = dry_run_env in ("true", "1", "yes")

    # P1-527: 최종 모드 확정 로그
    print(f"\n[P1-527] 모드 확정: {'DRY RUN' if dry_run else 'LIVE'}")
    print(f"  args.live={args.live}, args.dry_run={args.dry_run}")
    print(f"  DRY_RUN env={os.getenv('DRY_RUN', '(not set)')}")

    # P1-536: 샌드박스 상태 출력
    sandbox = get_sandbox()
    if sandbox.enabled:
        print(f"\n[SANDBOX] ⚠️ BALANCE SANDBOX ENABLED")
        print(f"  symbol={sandbox.symbol}, qty={sandbox.qty}, price={sandbox.price:,.0f}")
        print(f"  실주문 차단됨 (테스트 모드)")

    # P1-539: 최소주문금액 설정 출력
    print(f"\n[MIN_ORDER] buy={get_min_buy_order_krw():,} sell={get_min_sell_order_krw():,}")

    # P1-608: 봇 시작 시 CLOSING 상태 복구
    _recover_closing_state(dry_run)

    # P1-540-R01 + P1-542: SHORT 멀티심볼 스캐너 초기화
    short_scanner = get_short_symbol_scanner()
    default_symbol = os.getenv("TRADING_SYMBOL", "KRW-BTC")

    # 텔레그램 알림 초기화
    notifier = TelegramNotifier()

    # 포지션 매니저 초기화
    position_manager = PositionManager()

    # 거래 통계 초기화 (일일 손실 한도, 성과 추적)
    trading_stats = TradingStats()

    # 멀티 코인 스캐너 초기화
    coin_scanner = None
    if args.multi:
        coin_scanner = CoinScanner(top_n=args.scan_count)
        print(f"🔍 멀티 코인 모드 활성화 (상위 {args.scan_count}개 스캔)")

    # 마지막 스캔 시간 (1시간마다 스캔)
    last_scan_time = None
    scan_interval = 3600  # 1시간
    current_best_symbol = args.symbol

    # 데일리 리포트 발송 여부 추적 (파일 기반: archive/state/daily_report_state.json)

    def scan_and_select_coin():
        """멀티 코인 스캔 후 최적 코인 선택"""
        nonlocal last_scan_time, current_best_symbol

        now = time.time()

        # 스캔 간격 체크 (1시간마다) - 첫 실행은 항상 스캔
        if last_scan_time and (now - last_scan_time) < scan_interval:
            # 현재 포지션이 없을 때만 이전 결과 사용
            if not position_manager.has_any_position():
                return current_best_symbol

        print("\n" + "=" * 60)
        print("🔍 멀티 코인 스캔 시작")
        print("=" * 60)

        # 스캔 실행
        results = coin_scanner.scan(verbose=True)
        last_scan_time = now

        if not results:
            print("⚠️ 스캔 결과 없음, 기본 종목 사용")
            return args.symbol

        # 결과 요약
        coin_scanner.print_summary()

        # BUY 신호 코인 우선
        buy_candidates = coin_scanner.get_buy_candidates(min_score=args.min_score)

        if buy_candidates:
            best = buy_candidates[0]
            print(f"🎯 BUY 후보 선택: {best.symbol}")
            print(f"   점수: {best.total_score:.1f}, RSI: {best.rsi:.1f}, 추세: {best.trend}")
            current_best_symbol = best.symbol

            if notifier:
                # P1-531: HTML 태그 제거
                notifier.send_message(
                    f"🔍 [코인 스캔 완료]\n\n"
                    f"BUY 신호: {', '.join(c.name for c in buy_candidates[:3])}\n"
                    f"선택: [{best.name}] (점수: {best.total_score:.1f})"
                )

            return best.symbol
        else:
            # BUY 신호 없으면 최고 점수 코인 (점수가 min_score 이상일 때만)
            best = coin_scanner.get_best_coin()
            if best and best.total_score >= args.min_score:
                print(f"📊 최고 점수 코인 선택: {best.symbol}")
                print(f"   점수: {best.total_score:.1f}, RSI: {best.rsi:.1f}, 추세: {best.trend}")
                current_best_symbol = best.symbol
                return best.symbol
            else:
                print(f"⏸️ 적합한 코인 없음 (최소 점수: {args.min_score})")
                # 기존 포지션이 있으면 그 코인 유지
                active_positions = position_manager.get_active_positions()
                if active_positions:
                    current_best_symbol = active_positions[0]
                    print(f"   기존 포지션 유지: {current_best_symbol}")
                    return current_best_symbol
                # 포지션 없으면 HOLD만 하도록 기본 심볼 반환
                return args.symbol

    def send_daily_report_if_needed():
        """오전/오후 데일리 리포트 자동 발송 (파일 기반 중복 방지, 하루 2회)"""
        from src.paths import get_state_path
        import json as _json

        now = datetime.now()
        report_state_file = get_state_path("daily_report_state.json")

        # 오전(00:00~00:30) 또는 오후(12:00~12:30)에 체크
        is_am_window = (now.hour == 0 and now.minute < 30)
        is_pm_window = (now.hour == 12 and now.minute < 30)

        if not (is_am_window or is_pm_window):
            return

        today = now.date().isoformat()
        period = "AM" if is_am_window else "PM"
        dedup_key = f"{today}_{period}"

        # 파일에서 마지막 발송 키 확인
        try:
            if os.path.exists(report_state_file):
                with open(report_state_file, "r") as f:
                    report_state = _json.load(f)
                sent_list = report_state.get("sent_reports", [])
                if dedup_key in sent_list:
                    return  # 이미 발송됨
        except Exception:
            pass

        # 잔고 조회 + 보유 현황
        _report_holdings = {}
        try:
            if dry_run:
                _today_stats = trading_stats._get_today_stats()
                _real_balance = _today_stats.get("ending_balance", float(os.getenv("INITIAL_BALANCE", 500000)))
                # DRY RUN: position_manager + short_engine에서 보유 현황 조회
                _holdings_val = 0
                for _p_sym in position_manager.get_active_positions():
                    _p = position_manager.positions[_p_sym]
                    _h_price = pyupbit.get_current_price(_p_sym) or 0
                    _h_val = _p.quantity * _h_price
                    _holdings_val += _h_val
                    _report_holdings[_p_sym] = _p.quantity
                _se = get_short_engine()
                _se_pos = _se.get_position()
                if _se_pos and _se_pos.symbol not in _report_holdings:
                    _h_price = pyupbit.get_current_price(_se_pos.symbol) or 0
                    _holdings_val += _se_pos.quantity * _h_price
                    _report_holdings[_se_pos.symbol] = _se_pos.quantity
                _real_total = _real_balance + _holdings_val
            else:
                _report_trader = Trader(dry_run=dry_run)
                _real_balance = _report_trader.get_balance("KRW")
                _real_holdings = _report_trader.get_holdings()
                _holdings_val = 0
                if _real_holdings:
                    for _h_sym, _h_qty in _real_holdings.items():
                        _h_price = pyupbit.get_current_price(_h_sym) or 0
                        _holdings_val += _h_qty * _h_price
                        _report_holdings[_h_sym] = _h_qty
                _real_total = _real_balance + _holdings_val
        except Exception as e:
            print(f"[DAILY_REPORT] 잔고 조회 실패, fallback 사용: {e}")
            _real_total = 0

        # 통계 가져오기: 오전은 전일, 오후는 당일
        if is_am_window:
            stat_date = (now - timedelta(days=1)).date().isoformat()
            report_label = f"전일 리포트 ({stat_date})"
        else:
            stat_date = today
            report_label = f"오후 리포트 ({stat_date})"
        stats = trading_stats.daily_stats.get(stat_date, {})

        # 텔레그램 발송
        notifier.send_daily_report(
            total_value=_real_total if _real_total > 0 else stats.get("ending_balance", 0),
            daily_pnl=stats.get("total_pnl", 0),
            daily_pnl_pct=stats.get("total_pnl_pct", 0) * 100,
            trade_count=stats.get("trade_count", 0),
            wins=stats.get("wins", 0),
            losses=stats.get("losses", 0),
            holdings=_report_holdings if _report_holdings else None,
        )
        print(f"📊 데일리 리포트 발송 완료 ({report_label}, 실잔고: {_real_total:,.0f}원)")

        # 발송 키 기록 (최근 10개만 유지)
        try:
            report_state = {}
            if os.path.exists(report_state_file):
                with open(report_state_file, "r") as f:
                    report_state = _json.load(f)
            sent_list = report_state.get("sent_reports", [])
            sent_list.append(dedup_key)
            sent_list = sent_list[-10:]  # 최근 10개만 유지
            report_state["sent_reports"] = sent_list
            with open(report_state_file, "w") as f:
                _json.dump(report_state, f)
        except Exception as e:
            print(f"[DAILY_REPORT] state save error: {e}")

    if args.loop:
        # 반복 실행 모드
        print(f"🔄 반복 실행 모드 ({args.interval}분 간격)")
        if args.multi:
            print(f"🔍 멀티 코인 모드: 상위 {args.scan_count}개 스캔, 최소 점수 {args.min_score}")
        print("중지하려면 Ctrl+C를 누르세요.\n")

        # 시작 알림
        mode = "DRY RUN" if dry_run else "실거래"
        symbol_info = f"{default_symbol} (멀티 코인 모드)" if args.multi else f"{default_symbol} (SHORT 스캐너: {'ON' if short_scanner.enabled else 'OFF'})"
        notifier.send_startup_message(mode, symbol_info)

        while True:
            try:
                # 데일리 리포트 자동 발송 체크
                send_daily_report_if_needed()

                # P1-542: 사이클 시작 시 심볼 결정 (1회)
                if args.multi and coin_scanner:
                    # 기존 멀티 코인 모드 (CoinScanner)
                    trading_symbol = scan_and_select_coin()
                    cycle_source = "multi"
                    cycle_candidates = 0
                else:
                    # P1-605: orphan 감지를 위해 사이클 전 holdings 조회
                    pre_holdings = Trader(dry_run=dry_run).get_holdings()
                    # P1-540/542/545/563/605: SHORT 스캐너 심볼 선택 (Stickiness + 포지션 락 + Orphan)
                    trading_symbol, cycle_source, cycle_candidates = select_trading_symbol(short_scanner, default_symbol, position_manager, get_short_engine(), pre_holdings)

                # P1-542: [CYCLE] 로그 출력
                print(f"\n[CYCLE] symbol={trading_symbol} source={cycle_source} candidates={cycle_candidates}")
                print(f"[CYCLE] pinned_symbol={trading_symbol} (cycle-fixed)")

                run_trading_cycle(
                    symbol=trading_symbol,
                    ai_provider_name=args.ai,
                    dry_run=dry_run,
                    notifier=notifier,
                    position_manager=position_manager,
                    trading_stats=trading_stats,
                    cycle_source=cycle_source,
                    short_candidates=_last_scan_top_candidates,
                )
                print(f"⏰ 다음 실행: {args.interval}분 후")
                time.sleep(args.interval * 60)
            except KeyboardInterrupt:
                print("\n\n👋 종료됩니다.")
                notifier.send_shutdown_message("사용자 중지 (Ctrl+C)")
                break
            except Exception as e:
                print(f"\n❌ 오류 발생: {e}")
                # P1-507: 에러 리포트 저장
                import sys
                save_error_report(type(e), e, sys.exc_info()[2], context=get_error_context())
                # P1-602: 메인 루프 에러 dedup (같은 에러 반복 방지)
                error_key = type(e).__name__
                send_deduped_alert(
                    notifier,
                    scope="SYNC",
                    symbol="MAIN",
                    case=f"LOOP_{error_key}",
                    message=str(e),
                    context="메인 루프"
                )
                print(f"⏰ {args.interval}분 후 재시도...")
                time.sleep(args.interval * 60)
    else:
        # 1회 실행
        # 데일리 리포트 자동 발송 체크
        send_daily_report_if_needed()
        # P1-542: 사이클 시작 시 심볼 결정 (1회)
        if args.multi and coin_scanner:
            # 기존 멀티 코인 모드 (CoinScanner)
            trading_symbol = scan_and_select_coin()
            cycle_source = "multi"
            cycle_candidates = 0
        else:
            # P1-605: orphan 감지를 위해 사이클 전 holdings 조회
            pre_holdings = Trader(dry_run=dry_run).get_holdings()
            # P1-540/542/545/563/605: SHORT 스캐너 심볼 선택 (Stickiness + 포지션 락 + Orphan)
            trading_symbol, cycle_source, cycle_candidates = select_trading_symbol(short_scanner, default_symbol, position_manager, get_short_engine(), pre_holdings)

        # P1-542: [CYCLE] 로그 출력
        print(f"\n[CYCLE] symbol={trading_symbol} source={cycle_source} candidates={cycle_candidates}")
        print(f"[CYCLE] pinned_symbol={trading_symbol} (cycle-fixed)")

        run_trading_cycle(
            symbol=trading_symbol,
            ai_provider_name=args.ai,
            dry_run=dry_run,
            notifier=notifier,
            position_manager=position_manager,
            trading_stats=trading_stats,
            cycle_source=cycle_source,
            short_candidates=_last_scan_top_candidates,
        )


if __name__ == "__main__":
    main()
