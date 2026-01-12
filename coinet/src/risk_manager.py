# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/risk_manager.py

"""
리스크 관리 모듈 (Risk Manager)
- 1회 손실 1% 제한
- 손절/익절 가격 계산
- 포지션 사이즈 계산
- 일일 손실 한도 체크

P0-104 주의:
- 트레일링 스탑 로직은 position_manager로 단일화됨 (SSOT)
- 이 모듈의 check_trailing_stop(), reset_trailing_stop()은 백테스트 호환용으로만 유지
- 실전(Live) 트레이딩에서는 position_manager.update_price()를 사용할 것
"""

import warnings


class RiskManager:
    def __init__(
        self,
        initial_balance=500000,
        max_loss_per_trade=0.01,
        stop_loss_pct=0.02,
        take_profit_pct=0.05,
        daily_loss_limit=0.03,
        fee_rate=0.0005,
        slippage=0.001  # 0.2% → 0.1% (BTC 현실적 수준)
    ):
        """
        Args:
            initial_balance: 초기 자산 (원)
            max_loss_per_trade: 1회 최대 손실 비율 (1% = 0.01)
            stop_loss_pct: 손절 비율 (2% = 0.02)
            take_profit_pct: 익절 비율 (5% = 0.05)
            daily_loss_limit: 일일 손실 한도 (3% = 0.03)
            fee_rate: 거래 수수료 (0.05% = 0.0005)
            slippage: 슬리피지 (0.2% = 0.002)
        """
        self.initial_balance = initial_balance
        self.max_loss_per_trade = max_loss_per_trade
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.daily_loss_limit = daily_loss_limit
        self.fee_rate = fee_rate
        self.slippage = slippage

        # 일일 손실 추적
        self.daily_start_balance = initial_balance
        self.is_stopped = False

        # P0-104: 트레일링 스탑 설정 (백테스트 호환용 - 실전에서는 position_manager 사용)
        # 주의: 실전 트레이딩에서는 이 값들이 사용되지 않음
        from src.config import RISK_PARAMS
        self.trailing_start_pct = RISK_PARAMS.get('trailing_activation_pct', 0.02)
        self.trailing_stop_pct = RISK_PARAMS.get('trailing_stop_pct', 0.02)
        self.highest_profit_pct = 0     # 최고 수익률 추적

    def calculate_position_size(self, current_balance, entry_price):
        """
        포지션 사이즈 계산 (1회 손실 1% 제한)

        Args:
            current_balance: 현재 잔고
            entry_price: 진입 가격

        Returns:
            매수 가능 금액 (원)
        """
        # 1회 최대 허용 손실액
        max_loss_amount = current_balance * self.max_loss_per_trade

        # 손절 시 손실 비율
        loss_pct = self.stop_loss_pct

        # 역계산: 손실액 / 손실비율 = 최대 투입 금액
        # 예: 5천원 / 0.02 = 25만원
        max_position_value = max_loss_amount / loss_pct

        # 전체 자산의 50% 초과 금지 (Reserve 보호)
        max_position_value = min(max_position_value, current_balance * 0.5)

        # 최소 주문 금액 체크 (업비트: 5천원)
        if max_position_value < 5000:
            return 0

        return max_position_value

    def calculate_stop_loss_price(self, entry_price, side='BUY'):
        """
        손절 가격 계산

        Args:
            entry_price: 진입 가격
            side: 매수(BUY) or 매도(SELL)

        Returns:
            손절 가격
        """
        if side == 'BUY':
            # 매수 포지션: 진입가 대비 -2%
            stop_price = entry_price * (1 - self.stop_loss_pct)
        else:
            # 매도 포지션: 진입가 대비 +2%
            stop_price = entry_price * (1 + self.stop_loss_pct)

        return round(stop_price, 0)

    def calculate_take_profit_price(self, entry_price, side='BUY'):
        """
        익절 가격 계산

        Args:
            entry_price: 진입 가격
            side: 매수(BUY) or 매도(SELL)

        Returns:
            익절 가격
        """
        if side == 'BUY':
            # 매수 포지션: 진입가 대비 +5%
            take_price = entry_price * (1 + self.take_profit_pct)
        else:
            # 매도 포지션: 진입가 대비 -5%
            take_price = entry_price * (1 - self.take_profit_pct)

        return round(take_price, 0)

    def apply_slippage(self, price, side='BUY'):
        """
        슬리피지 적용 (실제 체결 가격)

        Args:
            price: 주문 가격
            side: 매수(BUY) or 매도(SELL)

        Returns:
            슬리피지 적용된 가격
        """
        if side == 'BUY':
            # 매수: 조금 높은 가격에 체결
            actual_price = price * (1 + self.slippage)
        else:
            # 매도: 조금 낮은 가격에 체결
            actual_price = price * (1 - self.slippage)

        return round(actual_price, 0)

    def calculate_fee(self, amount):
        """
        거래 수수료 계산

        Args:
            amount: 거래 금액

        Returns:
            수수료
        """
        return amount * self.fee_rate

    def check_daily_loss(self, current_total_value):
        """
        일일 손실 한도 체크

        Args:
            current_total_value: 현재 총 자산 (잔고 + 포지션 가치)

        Returns:
            (정지 여부, 손실 비율)
        """
        daily_loss = (self.daily_start_balance - current_total_value) / self.daily_start_balance

        if daily_loss >= self.daily_loss_limit:
            self.is_stopped = True
            return True, daily_loss
        else:
            return False, daily_loss

    def reset_daily_limit(self, new_balance):
        """
        일일 손실 카운터 리셋 (다음 날 시작 시)

        Args:
            new_balance: 새로운 시작 잔고
        """
        self.daily_start_balance = new_balance
        self.is_stopped = False

    def check_trailing_stop(self, current_pnl):
        """
        트레일링 스탑 체크 (P0-104: 백테스트 호환용)

        주의: 실전(Live) 트레이딩에서는 position_manager.update_price()를 사용하세요.
        이 함수는 백테스트 호환성을 위해서만 유지됩니다.

        조건:
        1. 수익이 trailing_start_pct 넘으면 트레일링 시작
        2. 고점 대비 trailing_stop_pct 하락 시 청산

        Args:
            current_pnl: 현재 손익률 (0.02 = +2%)

        Returns:
            (트레일링 스탑 발동 여부, 최고 수익률)
        """
        # 수익이 트레일링 시작 기준을 넘으면
        if current_pnl >= self.trailing_start_pct:
            # 최고 수익률 갱신
            if current_pnl > self.highest_profit_pct:
                self.highest_profit_pct = current_pnl

            # 고점 대비 하락폭 체크
            drop_from_high = self.highest_profit_pct - current_pnl

            if drop_from_high >= self.trailing_stop_pct:
                return True, self.highest_profit_pct

        return False, self.highest_profit_pct

    def reset_trailing_stop(self):
        """
        트레일링 스탑 리셋 (P0-104: 백테스트 호환용)

        주의: 실전(Live) 트레이딩에서는 position_manager가 상태를 관리합니다.
        """
        self.highest_profit_pct = 0

    def get_trade_plan(self, current_balance, entry_price, side='BUY'):
        """
        거래 계획서 생성 (포지션 사이즈, 손절/익절 가격 등)

        Args:
            current_balance: 현재 잔고
            entry_price: 진입 가격
            side: 매수(BUY) or 매도(SELL)

        Returns:
            거래 계획 dict
        """
        # 슬리피지 적용된 실제 진입가
        actual_entry_price = self.apply_slippage(entry_price, side)

        # 포지션 사이즈 계산
        position_size = self.calculate_position_size(current_balance, actual_entry_price)

        if position_size == 0:
            return None

        # 수수료 계산
        fee = self.calculate_fee(position_size)

        # 실제 매수 수량 (코인 개수)
        quantity = (position_size - fee) / actual_entry_price

        # 손절/익절 가격
        stop_loss_price = self.calculate_stop_loss_price(actual_entry_price, side)
        take_profit_price = self.calculate_take_profit_price(actual_entry_price, side)

        # 예상 손익
        expected_loss = position_size * self.stop_loss_pct
        expected_profit = position_size * self.take_profit_pct

        trade_plan = {
            'side': side,
            'entry_price': actual_entry_price,
            'position_size': position_size,
            'quantity': quantity,
            'fee': fee,
            'stop_loss_price': stop_loss_price,
            'take_profit_price': take_profit_price,
            'expected_loss': expected_loss,
            'expected_profit': expected_profit,
            'risk_reward_ratio': expected_profit / expected_loss if expected_loss > 0 else 0
        }

        return trade_plan


# 테스트 코드
if __name__ == '__main__':
    print("🛡️ Risk Manager 테스트 시작\n")

    # 리스크 매니저 초기화 (50만원 시드)
    rm = RiskManager(
        initial_balance=500000,
        max_loss_per_trade=0.01,  # 1%
        stop_loss_pct=0.02,       # 2%
        take_profit_pct=0.05,     # 5%
        daily_loss_limit=0.03     # 3%
    )

    # 테스트 시나리오: BTC 100,000,000원에 매수
    current_balance = 500000
    btc_price = 100000000

    print(f"{'=' * 60}")
    print(f"📊 거래 계획 시뮬레이션")
    print(f"{'=' * 60}")
    print(f"현재 잔고: {current_balance:,}원")
    print(f"BTC 가격: {btc_price:,}원")
    print(f"")

    # 거래 계획 생성
    plan = rm.get_trade_plan(current_balance, btc_price, side='BUY')

    if plan:
        print(f"✅ 거래 계획 생성 완료\n")
        print(f"{'─' * 60}")
        print(f"📍 진입 정보")
        print(f"{'─' * 60}")
        print(f"진입가 (슬리피지 포함): {plan['entry_price']:,}원")
        print(f"투입 금액: {plan['position_size']:,}원")
        print(f"매수 수량: {plan['quantity']:.8f} BTC")
        print(f"수수료: {plan['fee']:,}원")
        print(f"")
        print(f"{'─' * 60}")
        print(f"🛡️ 리스크 관리")
        print(f"{'─' * 60}")
        print(f"손절 가격: {plan['stop_loss_price']:,}원 (-{rm.stop_loss_pct*100}%)")
        print(f"익절 가격: {plan['take_profit_price']:,}원 (+{rm.take_profit_pct*100}%)")
        print(f"예상 손실: {plan['expected_loss']:,}원")
        print(f"예상 수익: {plan['expected_profit']:,}원")
        print(f"손익비: 1:{plan['risk_reward_ratio']:.2f}")
        print(f"{'─' * 60}")
        print(f"")

        # 시나리오 1: 손절 당했을 때
        stop_loss_balance = current_balance - plan['expected_loss']
        print(f"❌ 시나리오 1: 손절 시")
        print(f"   잔고: {stop_loss_balance:,}원 (-{plan['expected_loss']:,}원)")
        print(f"   손실률: {plan['expected_loss']/current_balance*100:.2f}%")
        print(f"")

        # 시나리오 2: 익절 당했을 때
        take_profit_balance = current_balance + plan['expected_profit']
        print(f"✅ 시나리오 2: 익절 시")
        print(f"   잔고: {take_profit_balance:,}원 (+{plan['expected_profit']:,}원)")
        print(f"   수익률: {plan['expected_profit']/current_balance*100:.2f}%")
        print(f"")

        # 일일 손실 한도 테스트
        print(f"{'─' * 60}")
        print(f"⚠️ 일일 손실 한도 테스트")
        print(f"{'─' * 60}")

        # 3회 연속 손절 시뮬레이션
        test_balance = current_balance
        for i in range(1, 4):
            test_balance -= plan['expected_loss']
            stopped, loss_pct = rm.check_daily_loss(test_balance)

            print(f"{i}회 손절 후 - 잔고: {test_balance:,}원, 일일 손실: {loss_pct*100:.2f}%, 정지: {stopped}")

            if stopped:
                print(f"🚨 일일 손실 한도 {rm.daily_loss_limit*100}% 도달! 거래 정지")
                break

    else:
        print("❌ 거래 불가 (최소 금액 미달)")

    print(f"\n{'=' * 60}")
    print("✅ Risk Manager 테스트 완료!")
