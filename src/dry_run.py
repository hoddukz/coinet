# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/src/dry_run.py

"""
드라이런 통합 테스트
- 모든 모듈 연결 테스트
- 실제 주문 없이 시뮬레이션
- 최근 데이터로 전체 플로우 확인
"""

import pandas as pd
import pyupbit
from datetime import datetime, timedelta

from strategy import Strategy
from risk_manager import RiskManager
from budget_manager import BudgetManager
from config import STRATEGY_PARAMS, RISK_PARAMS, SHORT_TRACK_SYMBOLS


class DryRunBot:
    """드라이런 봇 - 전체 시스템 통합 테스트"""

    def __init__(self, initial_balance=500000):
        self.initial_balance = initial_balance

        # 모듈 초기화
        self.strategy = Strategy(
            ma_period=STRATEGY_PARAMS['ma_period'],
            ma_slope_threshold=STRATEGY_PARAMS['ma_slope_threshold'],
        )
        self.risk_manager = RiskManager(
            initial_balance=initial_balance,
            stop_loss_pct=RISK_PARAMS['stop_loss_pct'],
            take_profit_pct=RISK_PARAMS['take_profit_pct'],
            slippage=RISK_PARAMS['slippage'],
        )
        self.budget_manager = BudgetManager(
            dry_run=True,
            initial_balance=initial_balance,
        )

        # 포지션 추적 (심볼별)
        self.positions = {}  # {symbol: {'quantity': x, 'entry_price': y}}

        # 거래 기록
        self.trades = []
        self.logs = []

    def log(self, message):
        """로그 기록"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] {message}"
        self.logs.append(log_entry)
        print(log_entry)

    def fetch_data(self, symbol, count=100):
        """최근 데이터 수집"""
        df = pyupbit.get_ohlcv(symbol, interval="minute240", count=count)
        if df is None or df.empty:
            return pd.DataFrame()

        df = df.reset_index()
        df = df.rename(columns={'index': 'timestamp'})
        df.columns = df.columns.str.lower()
        return df

    def check_exit_conditions(self, symbol, current_price):
        """청산 조건 체크 (손절/익절/트레일링)"""
        if symbol not in self.positions:
            return None, None

        pos = self.positions[symbol]
        entry_price = pos['entry_price']
        current_pnl = (current_price - entry_price) / entry_price

        # 1순위: 손절
        if current_pnl <= -RISK_PARAMS['stop_loss_pct']:
            return 'STOP_LOSS', current_pnl

        # 2순위: 트레일링 스탑
        trailing_triggered, _ = self.risk_manager.check_trailing_stop(current_pnl)
        if trailing_triggered:
            return 'TRAILING_STOP', current_pnl

        # 3순위: 익절
        if current_pnl >= RISK_PARAMS['take_profit_pct']:
            return 'TAKE_PROFIT', current_pnl

        return None, current_pnl

    def execute_buy(self, symbol, price, reason='SIGNAL'):
        """매수 실행 (드라이런)"""
        # 예산 확인
        available = self.budget_manager.get_available_budget(symbol)
        if available < 5000:
            self.log(f"  ❌ {symbol} 매수 불가 - 예산 부족 ({available:,.0f}원)")
            return False

        # 슬리피지 적용
        actual_price = price * (1 + RISK_PARAMS['slippage'])

        # 수수료 계산
        fee = available * RISK_PARAMS['fee_rate']
        buy_amount = available - fee
        quantity = buy_amount / actual_price

        # 포지션 기록
        self.positions[symbol] = {
            'quantity': quantity,
            'entry_price': actual_price,
            'entry_time': datetime.now(),
        }

        # 예산 기록
        self.budget_manager.record_buy(symbol, available)

        # 트레일링 리셋
        self.risk_manager.reset_trailing_stop()

        # 거래 기록
        self.trades.append({
            'timestamp': datetime.now(),
            'symbol': symbol,
            'side': 'BUY',
            'price': actual_price,
            'quantity': quantity,
            'amount': available,
            'reason': reason,
        })

        self.log(f"  🟢 [DRY RUN] {symbol} 매수")
        self.log(f"     가격: {actual_price:,.0f}원")
        self.log(f"     수량: {quantity:.8f}")
        self.log(f"     투입: {available:,.0f}원")

        return True

    def execute_sell(self, symbol, price, reason='SIGNAL'):
        """매도 실행 (드라이런)"""
        if symbol not in self.positions:
            return False

        pos = self.positions[symbol]

        # 슬리피지 적용
        actual_price = price * (1 - RISK_PARAMS['slippage'])

        # 매도 금액
        sell_amount = pos['quantity'] * actual_price
        fee = sell_amount * RISK_PARAMS['fee_rate']
        net_amount = sell_amount - fee

        # 손익 계산
        pnl = (actual_price - pos['entry_price']) / pos['entry_price']

        # 예산 기록 (회수)
        invested = self.budget_manager.invested.get(symbol, 0)
        self.budget_manager.record_sell(symbol, invested)

        # 포지션 청산
        del self.positions[symbol]

        # 트레일링 리셋
        self.risk_manager.reset_trailing_stop()

        # 거래 기록
        self.trades.append({
            'timestamp': datetime.now(),
            'symbol': symbol,
            'side': 'SELL',
            'price': actual_price,
            'quantity': pos['quantity'],
            'amount': net_amount,
            'pnl': pnl,
            'reason': reason,
        })

        self.log(f"  🔴 [DRY RUN] {symbol} 매도 ({reason})")
        self.log(f"     가격: {actual_price:,.0f}원")
        self.log(f"     손익: {pnl*100:+.2f}%")

        return True

    def run_single_check(self, symbol):
        """단일 심볼 체크 (1회)"""
        self.log(f"\n{'='*50}")
        self.log(f"📊 {symbol} 체크")
        self.log(f"{'='*50}")

        # 데이터 수집
        df = self.fetch_data(symbol, count=100)
        if df.empty:
            self.log(f"  ❌ 데이터 수집 실패")
            return

        # 지표 계산
        df = self.strategy.calculate_indicators(df)
        current_price = df.iloc[-1]['close']
        current_rsi = df.iloc[-1]['RSI']

        self.log(f"  현재가: {current_price:,.0f}원")
        self.log(f"  RSI: {current_rsi:.1f}")

        # 포지션 있으면 청산 조건 체크
        if symbol in self.positions:
            exit_reason, current_pnl = self.check_exit_conditions(symbol, current_price)

            self.log(f"  포지션 보유 중 (손익: {current_pnl*100:+.2f}%)")

            if exit_reason:
                self.execute_sell(symbol, current_price, exit_reason)
                return

            # 추세 역전 체크 (수익 구간 아닐 때만)
            signal, indicators = self.strategy.check_signal(df)
            if signal == "SELL" and current_pnl < RISK_PARAMS['trailing_start_pct']:
                self.execute_sell(symbol, current_price, 'SIGNAL')
                return

            self.log(f"  → 홀딩 유지")

        # 포지션 없으면 진입 신호 체크
        else:
            signal, indicators = self.strategy.check_signal(df)
            self.log(f"  신호: {signal}")

            if signal == "BUY":
                # 예산 확인
                can_buy, reason = self.budget_manager.can_buy(symbol, 5000)
                if can_buy:
                    self.execute_buy(symbol, current_price, 'SIGNAL')
                else:
                    self.log(f"  → 매수 불가: {reason}")
            else:
                self.log(f"  → 대기")

    def run_full_test(self):
        """전체 심볼 테스트"""
        self.log("\n" + "=" * 60)
        self.log("🚀 드라이런 통합 테스트 시작")
        self.log("=" * 60)

        # 초기 상태 출력
        self.budget_manager.print_status()

        # 각 심볼 체크
        for symbol in SHORT_TRACK_SYMBOLS.keys():
            if SHORT_TRACK_SYMBOLS[symbol]['enabled']:
                self.run_single_check(symbol)

        # 최종 상태
        self.print_summary()

    def print_summary(self):
        """결과 요약"""
        self.log("\n" + "=" * 60)
        self.log("📋 드라이런 결과 요약")
        self.log("=" * 60)

        self.log(f"\n총 거래: {len(self.trades)}건")

        if self.trades:
            buys = [t for t in self.trades if t['side'] == 'BUY']
            sells = [t for t in self.trades if t['side'] == 'SELL']

            self.log(f"  매수: {len(buys)}건")
            self.log(f"  매도: {len(sells)}건")

            if sells:
                total_pnl = sum(t.get('pnl', 0) for t in sells)
                self.log(f"  총 손익: {total_pnl*100:+.2f}%")

        self.log(f"\n현재 포지션:")
        if self.positions:
            for symbol, pos in self.positions.items():
                self.log(f"  {symbol}: {pos['quantity']:.8f} @ {pos['entry_price']:,.0f}원")
        else:
            self.log(f"  없음")

        self.log(f"\n예산 상태:")
        self.budget_manager.print_status()


def main():
    print("=" * 60)
    print("🧪 Coinet 드라이런 통합 테스트")
    print("=" * 60)
    print(f"시작 시간: {datetime.now()}")
    print(f"초기 자산: 500,000원")
    print(f"전략: RSI < 35 진입")
    print(f"배분: 숏 40% (BTC 60% + ETH 40%)")
    print("=" * 60)

    bot = DryRunBot(initial_balance=500000)
    bot.run_full_test()

    print("\n" + "=" * 60)
    print("✅ 드라이런 테스트 완료")
    print("=" * 60)


if __name__ == '__main__':
    main()
