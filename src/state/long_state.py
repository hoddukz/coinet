# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/state/long_state.py

"""
LONG Track 상태 관리 (P1-526)

역할:
- LONG 트랙의 마지막 매수 시각/가격/사유 저장
- 쿨다운 체크 (심볼별)
- 상태 파일 로드/저장

상태 파일: data/long_state.json
"""

import os
import json
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

from src.config.paths import get_state_path


class LongStateManager:
    """LONG 트랙 상태 관리"""

    DEFAULT_STATE_FILE = get_state_path("long_state.json")

    def __init__(self, state_file: str = None):
        """
        Args:
            state_file: 상태 파일 경로 (기본: data/long_state.json)
        """
        self.state_file = state_file or self.DEFAULT_STATE_FILE
        self._state: Dict[str, Any] = {}
        self._load()

    def _load(self):
        """상태 파일 로드"""
        if not os.path.exists(self.state_file):
            self._state = self._default_state()
            return

        try:
            with open(self.state_file, 'r', encoding='utf-8') as f:
                self._state = json.load(f)
        except Exception as e:
            print(f"[LONG_STATE] 상태 파일 로드 실패: {e}")
            self._state = self._default_state()

    def _default_state(self) -> Dict[str, Any]:
        """기본 상태 구조"""
        return {
            "version": 1,
            "symbols": {},
        }

    def _save(self):
        """상태 파일 저장"""
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            with open(self.state_file, 'w', encoding='utf-8') as f:
                json.dump(self._state, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[LONG_STATE] 상태 파일 저장 실패: {e}")

    def get_symbol_state(self, symbol: str) -> Dict[str, Any]:
        """심볼별 상태 조회"""
        if "symbols" not in self._state:
            self._state["symbols"] = {}

        if symbol not in self._state["symbols"]:
            self._state["symbols"][symbol] = {
                "last_buy_ts": None,
                "last_buy_price": None,
                "last_buy_reason": None,
                "buy_count": 0,
            }

        return self._state["symbols"][symbol]

    def can_buy(self, symbol: str, cooldown_hours: int = 24) -> tuple:
        """
        매수 가능 여부 (쿨다운 체크)

        Args:
            symbol: 심볼
            cooldown_hours: 쿨다운 시간 (기본 24시간)

        Returns:
            tuple: (can_buy: bool, reason: str, remaining_hours: float)
        """
        state = self.get_symbol_state(symbol)
        last_buy_ts = state.get("last_buy_ts")

        if not last_buy_ts:
            return True, "첫 매수", 0.0

        try:
            last_buy = datetime.fromisoformat(last_buy_ts)
            now = datetime.now()
            elapsed = now - last_buy
            cooldown = timedelta(hours=cooldown_hours)

            if elapsed >= cooldown:
                return True, "쿨다운 종료", 0.0
            else:
                remaining = cooldown - elapsed
                remaining_hours = remaining.total_seconds() / 3600
                return False, f"쿨다운 중 ({remaining_hours:.1f}h 남음)", remaining_hours
        except Exception as e:
            print(f"[LONG_STATE] 쿨다운 계산 실패: {e}")
            return True, "쿨다운 계산 실패 (매수 허용)", 0.0

    def record_buy(
        self,
        symbol: str,
        price: float,
        reason: str,
        amount_krw: float = None,
    ):
        """
        매수 기록

        Args:
            symbol: 심볼
            price: 매수 가격
            reason: 매수 사유
            amount_krw: 매수 금액 (KRW)
        """
        if "symbols" not in self._state:
            self._state["symbols"] = {}

        now = datetime.now()
        current_state = self.get_symbol_state(symbol)
        buy_count = current_state.get("buy_count", 0) + 1

        self._state["symbols"][symbol] = {
            "last_buy_ts": now.isoformat(),
            "last_buy_price": price,
            "last_buy_reason": reason,
            "last_buy_amount_krw": amount_krw,
            "buy_count": buy_count,
        }

        self._save()
        print(f"[LONG_STATE] 매수 기록: {symbol}")
        print(f"  가격: {price:,.0f}")
        print(f"  사유: {reason}")
        print(f"  누적 횟수: {buy_count}")

    def get_buy_count(self, symbol: str) -> int:
        """심볼별 누적 매수 횟수"""
        state = self.get_symbol_state(symbol)
        return state.get("buy_count", 0)

    def record_sell(
        self,
        symbol: str,
        price: float,
        reason: str,
        pnl: float = None,
        pnl_pct: float = None,
    ):
        """
        P1-535: 매도(청산) 기록

        Args:
            symbol: 심볼
            price: 매도 가격
            reason: 매도 사유
            pnl: 손익 금액 (KRW)
            pnl_pct: 손익률
        """
        now = datetime.now()
        current_state = self.get_symbol_state(symbol)

        # 청산 기록 저장
        self._state["symbols"][symbol] = {
            "last_buy_ts": None,  # 초기화
            "last_buy_price": None,
            "last_buy_reason": None,
            "last_buy_amount_krw": None,
            "buy_count": 0,  # 리셋
            # 청산 기록
            "last_sell_ts": now.isoformat(),
            "last_sell_price": price,
            "last_sell_reason": reason,
            "last_sell_pnl": pnl,
            "last_sell_pnl_pct": pnl_pct,
        }

        self._save()
        print(f"[LONG_STATE] 청산 기록: {symbol}")
        print(f"  가격: {price:,.0f}")
        print(f"  사유: {reason}")
        if pnl is not None:
            print(f"  손익: {pnl:+,.0f}원 ({pnl_pct:+.2f}%)")

    def get_last_buy_info(self, symbol: str) -> Optional[Dict[str, Any]]:
        """마지막 매수 정보 조회"""
        state = self.get_symbol_state(symbol)
        if not state.get("last_buy_ts"):
            return None

        return {
            "timestamp": state.get("last_buy_ts"),
            "price": state.get("last_buy_price"),
            "reason": state.get("last_buy_reason"),
            "amount_krw": state.get("last_buy_amount_krw"),
        }

    def reset_symbol(self, symbol: str):
        """심볼 상태 초기화 (테스트용)"""
        if "symbols" in self._state and symbol in self._state["symbols"]:
            del self._state["symbols"][symbol]
            self._save()
            print(f"[LONG_STATE] 심볼 상태 초기화: {symbol}")

    def get_all_states(self) -> Dict[str, Any]:
        """전체 상태 조회 (디버그용)"""
        return self._state.copy()

    def has_position(self, symbol: str) -> bool:
        """
        P1-528: 해당 심볼에 LONG 포지션 보유 여부

        내부적으로 last_buy_ts가 존재하면 "LONG 보유 중"으로 간주.
        실제 거래소 잔고는 check_position_sync에서 별도 확인.

        Args:
            symbol: 거래 심볼 (예: KRW-BTC)

        Returns:
            bool: LONG 포지션 기록 존재 여부
        """
        state = self.get_symbol_state(symbol)
        return state.get("last_buy_ts") is not None


# 싱글톤 인스턴스
_long_state_manager: Optional[LongStateManager] = None


def get_long_state_manager() -> LongStateManager:
    """LongStateManager 싱글톤 반환"""
    global _long_state_manager
    if _long_state_manager is None:
        _long_state_manager = LongStateManager()
    return _long_state_manager
