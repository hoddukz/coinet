# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/position_manager.py

"""
포지션 관리자
- 진입가 추적
- 손절/추적손절 관리
- 포지션 상태 저장/복원

P0-104: 트레일링 스탑의 단일 책임 모듈
- 설정값은 config.RISK_PARAMS에서 참조 (SSOT)
- 트레일링 활성화/청산 판단은 이 모듈에서만 수행

P1-584: SHORT 엔진 SSOT 정리
- SHORT_ENGINE_ENABLED=true일 때 SHORT 심볼은 이 모듈에서 관리하지 않음
- SHORT 포지션은 short_position_state.py에서만 관리 (SSOT)
"""

import os
import json
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Optional, Dict
from enum import Enum

from src.config import RISK_PARAMS
from src.paths import get_state_path


def _is_short_engine_enabled() -> bool:
    """P1-584: SHORT 엔진 활성화 여부 확인"""
    return os.getenv("SHORT_ENGINE_ENABLED", "").lower() in ("true", "1", "yes")


class ExitReason(Enum):
    """청산 이유"""
    STOP_LOSS = "stop_loss"           # 기본 손절
    TRAILING_STOP = "trailing_stop"   # 추적 손절
    TAKE_PROFIT = "take_profit"       # P1-535: LONG 익절
    AI_SIGNAL = "ai_signal"           # AI 매도 신호
    MANUAL = "manual"                 # 수동


@dataclass
class Position:
    """포지션 정보"""
    symbol: str
    entry_price: float          # 진입가
    quantity: float             # 수량
    entry_time: str             # 진입 시간
    highest_price: float        # 진입 후 최고가
    trailing_activated: bool    # 추적손절 활성화 여부
    position_type: str = "SHORT"  # P1-535-R01: 포지션 타입 (LONG/SHORT)

    @property
    def is_long(self) -> bool:
        """LONG 포지션 여부"""
        return self.position_type == "LONG"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Position":
        # P1-535-R01: position_type 없는 기존 데이터 호환
        if "position_type" not in data:
            data["position_type"] = "SHORT"
        return cls(**data)


class PositionManager:
    """
    포지션 관리자 (P0-104: 트레일링 스탑 단일 책임)

    손절 로직:
    1. 기본 손절: 진입가 대비 -stop_loss_pct% → 즉시 청산
    2. 추적 손절: +trailing_activation_pct% 이상 수익 후, 고점 대비 -trailing_stop_pct% → 청산

    설정값은 config.RISK_PARAMS에서 참조 (SSOT)
    """

    def __init__(
        self,
        stop_loss_pct: float = None,
        trailing_activation_pct: float = None,
        trailing_stop_pct: float = None,
        data_file: str = None,
    ):
        # P0-104: config.RISK_PARAMS를 SSOT로 사용 (인자 미지정 시)
        self.stop_loss_pct = stop_loss_pct if stop_loss_pct is not None else RISK_PARAMS['stop_loss_pct']
        self.trailing_activation_pct = trailing_activation_pct if trailing_activation_pct is not None else RISK_PARAMS['trailing_activation_pct']
        self.trailing_stop_pct = trailing_stop_pct if trailing_stop_pct is not None else RISK_PARAMS['trailing_stop_pct']
        self.data_file = data_file or get_state_path("positions.json")

        # 포지션 로드
        self.positions: Dict[str, Position] = {}
        self._load_positions()

        # P0-104: 초기화 시 설정값 출력
        print(f"[PositionManager] 손절 설정: -{self.stop_loss_pct*100:.1f}%")
        print(f"[PositionManager] 트레일링 활성화: +{self.trailing_activation_pct*100:.1f}%")
        print(f"[PositionManager] 트레일링 청산: -{self.trailing_stop_pct*100:.1f}% (고점 대비)")

    def _load_positions(self):
        """저장된 포지션 로드"""
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, 'r') as f:
                    data = json.load(f)
                    for symbol, pos_data in data.items():
                        self.positions[symbol] = Position.from_dict(pos_data)
                print(f"[PositionManager] {len(self.positions)}개 포지션 로드됨")
            except Exception as e:
                print(f"[PositionManager] 포지션 로드 실패: {e}")

    def _save_positions(self):
        """포지션 저장"""
        try:
            os.makedirs(os.path.dirname(self.data_file), exist_ok=True)
            data = {symbol: pos.to_dict() for symbol, pos in self.positions.items()}
            with open(self.data_file, 'w') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[PositionManager] 포지션 저장 실패: {e}")

    def open_position(self, symbol: str, entry_price: float, quantity: float, position_type: str = "SHORT"):
        """
        포지션 오픈

        P1-584 R2: SHORT 엔진 활성 시 SHORT 타입은 차단

        Args:
            symbol: 심볼
            entry_price: 진입가
            quantity: 수량
            position_type: 포지션 타입 ("LONG" 또는 "SHORT", 기본 "SHORT")
        """
        # P1-584 R2: SHORT 엔진 활성 시 SHORT 포지션 차단
        if position_type == "SHORT" and _is_short_engine_enabled():
            print(f"[PositionManager][BLOCKED] open_position blocked for SHORT symbol={symbol} (SHORT_ENGINE_ENABLED=true, use short_engine instead)")
            return

        self.positions[symbol] = Position(
            symbol=symbol,
            entry_price=entry_price,
            quantity=quantity,
            entry_time=datetime.now().isoformat(),
            highest_price=entry_price,
            trailing_activated=False,
            position_type=position_type,
        )
        self._save_positions()
        print(f"[PositionManager] 포지션 오픈: {symbol} @ {entry_price:,.0f}원 ({position_type})")

    def close_position(self, symbol: str, reason: ExitReason = ExitReason.MANUAL):
        """
        포지션 종료

        P1-584 R2: SHORT 엔진 활성 시 SHORT 타입은 차단
        """
        if symbol in self.positions:
            pos = self.positions[symbol]
            # P1-584 R2: SHORT 엔진 활성 시 SHORT 포지션 차단
            if pos.position_type == "SHORT" and _is_short_engine_enabled():
                print(f"[PositionManager][BLOCKED] close_position blocked for SHORT symbol={symbol} (SHORT_ENGINE_ENABLED=true, use short_engine instead)")
                return None
            del self.positions[symbol]
            self._save_positions()
            print(f"[PositionManager] 포지션 종료: {symbol} (이유: {reason.value})")
            return pos
        return None

    def get_position(self, symbol: str) -> Optional[Position]:
        """포지션 조회"""
        return self.positions.get(symbol)

    def has_position(self, symbol: str) -> bool:
        """포지션 보유 여부"""
        return symbol in self.positions

    def has_any_position(self) -> bool:
        """아무 포지션이라도 보유 중인지"""
        return len(self.positions) > 0

    def get_active_positions(self) -> list:
        """보유 중인 모든 포지션의 심볼 리스트"""
        return list(self.positions.keys())

    def update_price(self, symbol: str, current_price: float) -> Optional[ExitReason]:
        """
        가격 업데이트 및 손절 체크

        P1-584 R2: SHORT 엔진 활성 시 SHORT 타입은 차단

        Returns:
            ExitReason if should exit, None otherwise
        """
        if symbol not in self.positions:
            return None

        pos = self.positions[symbol]

        # P1-584 R2: SHORT 엔진 활성 시 SHORT 포지션 차단
        if pos.position_type == "SHORT" and _is_short_engine_enabled():
            print(f"[PositionManager][BLOCKED] update_price blocked for SHORT symbol={symbol} (SHORT_ENGINE_ENABLED=true, use short_engine instead)")
            return None

        entry_price = pos.entry_price

        # 현재 수익률
        pnl_pct = (current_price - entry_price) / entry_price

        # 1. 기본 손절 체크 (-2%)
        if pnl_pct <= -self.stop_loss_pct:
            print(f"[PositionManager] 기본 손절 발동! {pnl_pct*100:+.2f}%")
            return ExitReason.STOP_LOSS

        # 2. 최고가 업데이트
        if current_price > pos.highest_price:
            pos.highest_price = current_price
            self._save_positions()

        # 3. 추적손절 활성화 체크 (P0-104: 강화된 로그)
        if not pos.trailing_activated and pnl_pct >= self.trailing_activation_pct:
            pos.trailing_activated = True
            self._save_positions()
            print(f"[PositionManager] 추적손절 활성화!")
            print(f"  symbol: {symbol}")
            print(f"  entry_price: {entry_price:,.0f}")
            print(f"  current_price: {current_price:,.0f}")
            print(f"  수익률: {pnl_pct*100:+.2f}% (활성화 기준: +{self.trailing_activation_pct*100:.1f}%)")
            print(f"  timestamp: {datetime.now().isoformat()}")

        # 4. 추적손절 체크 (P0-104: 강화된 로그)
        if pos.trailing_activated:
            drop_from_high = (pos.highest_price - current_price) / pos.highest_price
            if drop_from_high >= self.trailing_stop_pct:
                final_pnl = (current_price - entry_price) / entry_price
                print(f"[PositionManager] 추적손절 발동!")
                print(f"  symbol: {symbol}")
                print(f"  highest_price: {pos.highest_price:,.0f}")
                print(f"  current_price: {current_price:,.0f}")
                print(f"  drop_from_high: -{drop_from_high*100:.2f}% (청산 기준: -{self.trailing_stop_pct*100:.1f}%)")
                print(f"  최종 수익률: {final_pnl*100:+.2f}%")
                print(f"  reason: TRAILING_STOP")
                print(f"  timestamp: {datetime.now().isoformat()}")
                return ExitReason.TRAILING_STOP

        return None

    def get_position_status(self, symbol: str, current_price: float) -> dict:
        """포지션 상태 조회"""
        if symbol not in self.positions:
            return {"has_position": False}

        pos = self.positions[symbol]
        entry_price = pos.entry_price
        pnl_pct = (current_price - entry_price) / entry_price
        pnl_amount = (current_price - entry_price) * pos.quantity

        # 손절선 계산
        stop_loss_price = entry_price * (1 - self.stop_loss_pct)

        # 추적손절선 계산 (활성화된 경우)
        trailing_stop_price = None
        if pos.trailing_activated:
            trailing_stop_price = pos.highest_price * (1 - self.trailing_stop_pct)

        return {
            "has_position": True,
            "symbol": symbol,
            "entry_price": entry_price,
            "current_price": current_price,
            "quantity": pos.quantity,
            "highest_price": pos.highest_price,
            "pnl_pct": pnl_pct,
            "pnl_amount": pnl_amount,
            "stop_loss_price": stop_loss_price,
            "trailing_activated": pos.trailing_activated,
            "trailing_stop_price": trailing_stop_price,
        }

    def print_status(self, symbol: str, current_price: float):
        """포지션 상태 출력"""
        status = self.get_position_status(symbol, current_price)

        if not status["has_position"]:
            print(f"[{symbol}] 포지션 없음")
            return

        print(f"\n{'='*50}")
        print(f"📊 포지션 상태: {symbol}")
        print(f"{'='*50}")
        print(f"  진입가: {status['entry_price']:,.0f}원")
        print(f"  현재가: {status['current_price']:,.0f}원")
        print(f"  수익률: {status['pnl_pct']*100:+.2f}%")
        print(f"  수익금: {status['pnl_amount']:+,.0f}원")
        print(f"  최고가: {status['highest_price']:,.0f}원")
        print(f"  손절선: {status['stop_loss_price']:,.0f}원 (-{self.stop_loss_pct*100:.0f}%)")

        if status['trailing_activated']:
            print(f"  추적손절: {status['trailing_stop_price']:,.0f}원 (활성화됨)")
        else:
            activation_price = status['entry_price'] * (1 + self.trailing_activation_pct)
            print(f"  추적손절: 비활성화 ({activation_price:,.0f}원 도달 시 활성화)")
        print(f"{'='*50}\n")


# 테스트
if __name__ == "__main__":
    pm = PositionManager(data_file="data/test_positions.json")

    # 포지션 오픈
    pm.open_position("KRW-BTC", entry_price=100_000_000, quantity=0.005)

    # 시나리오 1: 상승 후 추적손절
    print("\n=== 시나리오: 상승 후 추적손절 ===")
    prices = [100_000_000, 103_000_000, 106_000_000, 108_000_000, 105_000_000, 104_000_000]

    for price in prices:
        print(f"\n현재가: {price:,}원")
        result = pm.update_price("KRW-BTC", price)
        pm.print_status("KRW-BTC", price)

        if result:
            print(f">>> 청산! 이유: {result.value}")
            pm.close_position("KRW-BTC", result)
            break

    # 시나리오 2: 손절
    print("\n=== 시나리오: 기본 손절 ===")
    pm.open_position("KRW-BTC", entry_price=100_000_000, quantity=0.005)

    prices = [100_000_000, 99_000_000, 97_500_000]

    for price in prices:
        print(f"\n현재가: {price:,}원")
        result = pm.update_price("KRW-BTC", price)
        pm.print_status("KRW-BTC", price)

        if result:
            print(f">>> 청산! 이유: {result.value}")
            pm.close_position("KRW-BTC", result)
            break
