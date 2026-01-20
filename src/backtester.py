# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/src/backtester.py

"""
백테스트 엔진 (Backtester)
- 과거 데이터로 전략 검증
- 수수료/슬리피지 반영
- MDD, 승률, 손익비 계산
- 손절/익절 자동 실행

사용법:
    python -m src.backtester --symbol KRW-BTC --days 90
    python -m src.backtester --symbol KRW-ADA --days 60
"""

import pandas as pd
import numpy as np
import pyupbit
from datetime import datetime
try:
    from .database import Database
    from .strategy import Strategy
    from .risk_manager import RiskManager
except ImportError:
    from database import Database
    from strategy import Strategy
    from risk_manager import RiskManager


class Backtester:
    def __init__(
        self,
        symbol='KRW-BTC',
        initial_balance=500000,
        ma_period=20,
        ma_slope_threshold=0.001,
        stop_loss_pct=0.02,
        take_profit_pct=0.05
    ):
        """
        Args:
            symbol: 거래 종목
            initial_balance: 초기 자산
            ma_period: MA 기간
            ma_slope_threshold: MA 기울기 임계값
            stop_loss_pct: 손절 비율
            take_profit_pct: 익절 비율
        """
        self.symbol = symbol
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.position = 0  # 보유 코인 수량
        self.entry_price = 0  # 진입가

        # 모듈 초기화
        self.db = Database()
        self.strategy = Strategy(ma_period=ma_period, ma_slope_threshold=ma_slope_threshold)
        self.risk_manager = RiskManager(
            initial_balance=initial_balance,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct
        )

        # 거래 기록
        self.trades = []
        self.equity_curve = []

    def fetch_from_pyupbit(self, days: int = 90, start_date: str = None, end_date: str = None) -> pd.DataFrame:
        """
        pyupbit에서 직접 데이터 수집 (DB 없이)

        Args:
            days: 최근 N일 (start_date 없을 때 사용)
            start_date: 시작일 (YYYY-MM-DD)
            end_date: 종료일 (YYYY-MM-DD)
        """
        from datetime import datetime, timedelta

        # 특정 기간 지정 시
        if start_date and end_date:
            print(f"[Backtester] pyupbit에서 {self.symbol} 데이터 수집 중...")
            print(f"            기간: {start_date} ~ {end_date}")

            end_dt = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
            start_dt = datetime.strptime(start_date, '%Y-%m-%d')
            total_days = (end_dt - start_dt).days
            count = total_days * 6  # 4시간봉 기준
        else:
            print(f"[Backtester] pyupbit에서 {self.symbol} {days}일 데이터 수집 중...")
            count = days * 6
            end_dt = None

        all_data = []

        # 최대 200개씩 가져오기
        if end_dt:
            df = pyupbit.get_ohlcv(self.symbol, interval="minute240", count=min(count, 200), to=end_dt)
        else:
            df = pyupbit.get_ohlcv(self.symbol, interval="minute240", count=min(count, 200))

        if df is not None and not df.empty:
            all_data.append(df)

        # 200개 이상 필요하면 추가 수집
        while len(pd.concat(all_data) if all_data else pd.DataFrame()) < count:
            if not all_data:
                break
            oldest = all_data[0].index[0]
            more = pyupbit.get_ohlcv(self.symbol, interval="minute240", count=200, to=oldest)
            if more is None or more.empty:
                break
            all_data.insert(0, more)

        if not all_data:
            return pd.DataFrame()

        df = pd.concat(all_data)
        df = df[~df.index.duplicated(keep='last')]
        df = df.sort_index()

        # 특정 기간 필터링
        if start_date:
            start_dt = datetime.strptime(start_date, '%Y-%m-%d')
            df = df[df.index >= start_dt]
        if end_date:
            end_dt = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
            df = df[df.index < end_dt]

        # 컬럼 정리
        df = df.reset_index()
        df = df.rename(columns={'index': 'timestamp'})
        df['timestamp'] = df['timestamp'].dt.strftime('%Y-%m-%d %H:%M:%S')
        df.columns = df.columns.str.lower()

        print(f"[Backtester] {len(df)}개 데이터 수집 완료 ({df['timestamp'].iloc[0][:10]} ~ {df['timestamp'].iloc[-1][:10]})")
        return df

    def run(self, start_date=None, end_date=None, days: int = None):
        """
        백테스트 실행

        Args:
            start_date: 시작일 (YYYY-MM-DD)
            end_date: 종료일 (YYYY-MM-DD)
            days: 최근 N일 데이터 사용 (pyupbit 직접 수집)
        """
        print(f"\n{'=' * 60}")
        print(f"🚀 백테스트 시작")
        print(f"{'=' * 60}")
        print(f"종목: {self.symbol}")
        print(f"초기 자산: {self.initial_balance:,}원")
        print(f"기간: {start_date or '전체'} ~ {end_date or '전체'}")
        print(f"{'=' * 60}\n")

        # 데이터 로드 (DB 먼저, 없으면 pyupbit)
        df = self.db.get_ohlcv(self.symbol, start_date=start_date, end_date=end_date)

        if df.empty:
            print(f"[Backtester] DB 데이터 없음, pyupbit에서 직접 수집")
            df = self.fetch_from_pyupbit(days=days or 90, start_date=start_date, end_date=end_date)

        if df.empty:
            print("❌ 데이터가 없습니다.")
            return None

        print(f"✅ {len(df)}개 봉 데이터 로드 완료\n")

        # 지표 계산
        df = self.strategy.calculate_indicators(df)

        # 시뮬레이션 시작
        print(f"{'─' * 60}")
        print(f"📊 시뮬레이션 진행 중...")
        print(f"{'─' * 60}\n")

        for i in range(len(df)):
            current_data = df.iloc[:i+1].copy()

            # 데이터가 충분하지 않으면 스킵
            if len(current_data) < self.strategy.ma_period + 1:
                continue

            timestamp = df.iloc[i]['timestamp']
            price = df.iloc[i]['close']

            # 현재 총 자산 (잔고 + 포지션 가치)
            total_value = self.balance + (self.position * price)

            # 자산 기록 (Equity Curve)
            self.equity_curve.append({
                'timestamp': timestamp,
                'balance': self.balance,
                'position_value': self.position * price,
                'total_value': total_value
            })

            # 일일 손실 체크
            stopped, daily_loss = self.risk_manager.check_daily_loss(total_value)

            if stopped:
                # 기존 포지션이 있으면 즉시 청산 (버그 수정)
                if self.position > 0 and not self.risk_manager.is_stopped:
                    print(f"🚨 {timestamp} - 일일 손실 한도 {daily_loss*100:.2f}% 도달! 포지션 강제 청산")
                    self._execute_sell(price, timestamp, reason='DAILY_LIMIT')
                elif not self.risk_manager.is_stopped:
                    print(f"🚨 {timestamp} - 일일 손실 한도 {daily_loss*100:.2f}% 도달! 거래 정지")
                continue

            # 포지션이 있을 때 - 손절/익절/트레일링 체크
            if self.position > 0:
                current_pnl = (price - self.entry_price) / self.entry_price

                # 1순위: 손절 조건 (-2%)
                if current_pnl <= -self.risk_manager.stop_loss_pct:
                    self._execute_sell(price, timestamp, reason='STOP_LOSS')
                    continue

                # 2순위: 트레일링 스탑 (수익 +2% 이상일 때만 활성화)
                trailing_triggered, highest_pnl = self.risk_manager.check_trailing_stop(current_pnl)
                if trailing_triggered:
                    self._execute_sell(price, timestamp, reason='TRAILING_STOP')
                    continue

                # 3순위: 익절 조건 (+5%)
                if current_pnl >= self.risk_manager.take_profit_pct:
                    self._execute_sell(price, timestamp, reason='TAKE_PROFIT')
                    continue

            # 전략 신호 확인
            signal, indicators = self.strategy.check_signal(current_data)

            # 매수 신호 & 포지션 없을 때
            if signal == "BUY" and self.position == 0:
                self._execute_buy(price, timestamp, indicators)

            # 매도 신호 & 포지션 있을 때
            # 수익 구간(+2% 이상)에서는 추세 역전 무시 (트레일링 스탑이 담당)
            elif signal == "SELL" and self.position > 0:
                current_pnl = (price - self.entry_price) / self.entry_price
                if current_pnl < self.risk_manager.trailing_start_pct:
                    # 수익 구간 아니면 추세 역전 신호로 청산
                    self._execute_sell(price, timestamp, reason='SIGNAL')

        # 마지막에 포지션이 남아있으면 청산
        if self.position > 0:
            final_price = df.iloc[-1]['close']
            final_timestamp = df.iloc[-1]['timestamp']
            self._execute_sell(final_price, final_timestamp, reason='FINAL_EXIT')

        # 결과 출력
        self._print_results()

    def _execute_buy(self, price, timestamp, indicators):
        """매수 실행"""
        # 거래 계획 생성
        plan = self.risk_manager.get_trade_plan(self.balance, price, side='BUY')

        if plan is None:
            return

        # 슬리피지 적용된 실제 진입가
        actual_price = plan['entry_price']
        position_size = plan['position_size']
        fee = plan['fee']
        quantity = plan['quantity']

        # 잔고 차감
        self.balance -= position_size

        # 포지션 기록
        self.position = quantity
        self.entry_price = actual_price

        # 거래 로그 저장
        self.trades.append({
            'timestamp': timestamp,
            'side': 'BUY',
            'price': actual_price,
            'quantity': quantity,
            'position_size': position_size,
            'fee': fee,
            'balance_after': self.balance,
            'reason': 'SIGNAL',
            'indicators': indicators
        })

        print(f"🟢 매수 | {timestamp} | 가격: {actual_price:,}원 | 수량: {quantity:.8f} | 잔고: {self.balance:,}원")

    def _execute_sell(self, price, timestamp, reason='SIGNAL'):
        """매도 실행"""
        # 슬리피지 적용
        actual_price = self.risk_manager.apply_slippage(price, side='SELL')

        # 매도 금액 계산
        sell_amount = self.position * actual_price
        fee = self.risk_manager.calculate_fee(sell_amount)

        # 잔고 증가
        self.balance += (sell_amount - fee)

        # 손익 계산
        pnl = (actual_price - self.entry_price) / self.entry_price

        # 거래 로그 저장
        self.trades.append({
            'timestamp': timestamp,
            'side': 'SELL',
            'price': actual_price,
            'quantity': self.position,
            'sell_amount': sell_amount,
            'fee': fee,
            'balance_after': self.balance,
            'pnl': pnl,
            'reason': reason
        })

        print(f"🔴 매도 ({reason}) | {timestamp} | 가격: {actual_price:,}원 | 손익: {pnl*100:+.2f}% | 잔고: {self.balance:,}원")

        # 포지션 청산
        self.position = 0
        self.entry_price = 0

        # 트레일링 스탑 리셋
        self.risk_manager.reset_trailing_stop()

    def _print_results(self):
        """백테스트 결과 출력"""
        print(f"\n{'=' * 60}")
        print(f"📊 백테스트 결과")
        print(f"{'=' * 60}\n")

        # 기본 지표
        final_balance = self.balance
        total_return = ((final_balance - self.initial_balance) / self.initial_balance) * 100

        print(f"{'─' * 60}")
        print(f"💰 수익 현황")
        print(f"{'─' * 60}")
        print(f"초기 자산: {self.initial_balance:,}원")
        print(f"최종 자산: {final_balance:,.0f}원")
        print(f"순손익: {final_balance - self.initial_balance:+,.0f}원")
        print(f"수익률: {total_return:+.2f}%")
        print(f"")

        # MDD 계산
        mdd = self._calculate_mdd()
        print(f"{'─' * 60}")
        print(f"📉 리스크 지표")
        print(f"{'─' * 60}")
        print(f"MDD (최대 낙폭): {mdd:.2f}%")
        print(f"")

        # 거래 통계
        if len(self.trades) >= 2:
            buy_trades = [t for t in self.trades if t['side'] == 'BUY']
            sell_trades = [t for t in self.trades if t['side'] == 'SELL']

            total_trades = min(len(buy_trades), len(sell_trades))
            wins = sum(1 for t in sell_trades if t.get('pnl', 0) > 0)
            losses = sum(1 for t in sell_trades if t.get('pnl', 0) < 0)

            win_rate = (wins / total_trades * 100) if total_trades > 0 else 0

            # 평균 수익/손실
            avg_win = np.mean([t['pnl'] for t in sell_trades if t.get('pnl', 0) > 0]) if wins > 0 else 0
            avg_loss = np.mean([t['pnl'] for t in sell_trades if t.get('pnl', 0) < 0]) if losses > 0 else 0

            profit_factor = abs(avg_win / avg_loss) if avg_loss != 0 else 0

            print(f"{'─' * 60}")
            print(f"📈 거래 통계")
            print(f"{'─' * 60}")
            print(f"총 거래 횟수: {total_trades}회")
            print(f"승: {wins}회 | 패: {losses}회")
            print(f"승률: {win_rate:.1f}%")
            print(f"평균 수익: {avg_win*100:+.2f}%")
            print(f"평균 손실: {avg_loss*100:+.2f}%")
            print(f"손익비: 1:{profit_factor:.2f}")
            print(f"")

            # 손절/익절 분석
            stop_loss_count = sum(1 for t in sell_trades if t['reason'] == 'STOP_LOSS')
            take_profit_count = sum(1 for t in sell_trades if t['reason'] == 'TAKE_PROFIT')
            signal_exit_count = sum(1 for t in sell_trades if t['reason'] == 'SIGNAL')

            print(f"{'─' * 60}")
            print(f"🎯 청산 사유 분석")
            print(f"{'─' * 60}")
            print(f"손절: {stop_loss_count}회 ({stop_loss_count/total_trades*100:.1f}%)")
            print(f"익절: {take_profit_count}회 ({take_profit_count/total_trades*100:.1f}%)")
            print(f"신호 청산: {signal_exit_count}회 ({signal_exit_count/total_trades*100:.1f}%)")

        print(f"\n{'=' * 60}\n")

        # 거래 상세 (최근 10개만)
        if self.trades:
            print(f"📋 최근 거래 내역 (최근 10개)")
            print(f"{'─' * 60}")

            recent_trades = self.trades[-20:]  # BUY/SELL 쌍으로 10개

            for trade in recent_trades:
                side_emoji = "🟢" if trade['side'] == 'BUY' else "🔴"
                pnl_str = f"{trade['pnl']*100:+.2f}%" if 'pnl' in trade else ""
                reason_str = f"({trade['reason']})" if trade['reason'] != 'SIGNAL' else ""

                print(f"{side_emoji} {trade['timestamp']} | {trade['side']:4} | {trade['price']:>12,}원 | {pnl_str:>7} {reason_str}")

            print(f"{'─' * 60}\n")

        # 합격/탈락 판정
        result = self.check_pass_fail()
        print(f"\n{'=' * 60}")
        print(f"🎯 합격/탈락 판정")
        print(f"{'=' * 60}")
        print(f"  MDD: {result['mdd']:.1f}% (한도: 30%)")
        print(f"  승률: {result['win_rate']:.1f}% (기준: 30%)")
        print(f"  총 거래: {result['total_trades']}회")
        print(f"  총 수익률: {result['total_return']:+.2f}%")
        print(f"{'─' * 60}")
        if result['passed']:
            print(f"  결과: ✅ 통과 - 드라이런/실거래 진행 가능")
        else:
            print(f"  결과: ❌ 탈락 - {result['reason']}")
        print(f"{'=' * 60}\n")

        return result

    def _calculate_mdd(self):
        """MDD (Maximum Drawdown) 계산"""
        if not self.equity_curve:
            return 0

        equity_values = [e['total_value'] for e in self.equity_curve]

        peak = equity_values[0]
        max_dd = 0

        for value in equity_values:
            if value > peak:
                peak = value

            dd = (peak - value) / peak * 100
            max_dd = max(max_dd, dd)

        return max_dd

    def check_pass_fail(self, max_mdd: float = 30.0, min_win_rate: float = 30.0) -> dict:
        """
        합격/탈락 판정

        탈락 기준:
        - MDD > 30% → 탈락
        - 승률 < 30% → 탈락
        - 거래 없음 → 탈락

        Returns:
            {
                'passed': bool,
                'reason': str,
                'mdd': float,
                'win_rate': float,
                'total_trades': int,
                'total_return': float,
            }
        """
        mdd = self._calculate_mdd()

        # 거래 통계
        sell_trades = [t for t in self.trades if t['side'] == 'SELL']
        total_trades = len(sell_trades)

        if total_trades == 0:
            return {
                'passed': False,
                'reason': '거래 없음 - 신호 발생 안 함',
                'mdd': mdd,
                'win_rate': 0,
                'total_trades': 0,
                'total_return': 0,
            }

        wins = sum(1 for t in sell_trades if t.get('pnl', 0) > 0)
        win_rate = (wins / total_trades) * 100

        total_return = ((self.balance - self.initial_balance) / self.initial_balance) * 100

        # 탈락 체크
        if mdd > max_mdd:
            return {
                'passed': False,
                'reason': f'MDD {mdd:.1f}% > {max_mdd:.0f}% (한도 초과)',
                'mdd': mdd,
                'win_rate': win_rate,
                'total_trades': total_trades,
                'total_return': total_return,
            }

        if win_rate < min_win_rate:
            return {
                'passed': False,
                'reason': f'승률 {win_rate:.1f}% < {min_win_rate:.0f}% (기준 미달)',
                'mdd': mdd,
                'win_rate': win_rate,
                'total_trades': total_trades,
                'total_return': total_return,
            }

        return {
            'passed': True,
            'reason': '통과',
            'mdd': mdd,
            'win_rate': win_rate,
            'total_trades': total_trades,
            'total_return': total_return,
        }

    def export_results(self, filename='backtest_result.csv'):
        """결과를 CSV로 저장"""
        if self.trades:
            df = pd.DataFrame(self.trades)
            df.to_csv(filename, index=False, encoding='utf-8-sig')
            print(f"✅ 거래 내역 저장: {filename}")

        if self.equity_curve:
            df_equity = pd.DataFrame(self.equity_curve)
            df_equity.to_csv('equity_curve.csv', index=False, encoding='utf-8-sig')
            print(f"✅ 자산 곡선 저장: equity_curve.csv")


# 실행 예시
if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='coinet 백테스터')
    parser.add_argument('--symbol', type=str, default='KRW-BTC', help='거래 종목')
    parser.add_argument('--balance', type=int, default=500000, help='초기 자산 (원)')
    parser.add_argument('--days', type=int, default=90, help='테스트 기간 (일) - pyupbit 직접 수집')
    parser.add_argument('--start', type=str, help='시작일 (YYYY-MM-DD) - DB 사용시')
    parser.add_argument('--end', type=str, help='종료일 (YYYY-MM-DD) - DB 사용시')
    parser.add_argument('--ma-period', type=int, default=20, help='MA 기간')
    parser.add_argument('--export', action='store_true', help='결과 CSV 저장')

    args = parser.parse_args()

    # 백테스터 초기화
    backtester = Backtester(
        symbol=args.symbol,
        initial_balance=args.balance,
        ma_period=args.ma_period
    )

    # 백테스트 실행
    result = backtester.run(start_date=args.start, end_date=args.end, days=args.days)

    # 결과 저장
    if args.export:
        backtester.export_results()

    # 최종 결과
    if result:
        if result['passed']:
            print("✅ 백테스트 통과! 드라이런 진행 가능")
        else:
            print(f"❌ 백테스트 탈락: {result['reason']}")
    else:
        print("❌ 백테스트 실패 (데이터 없음)")
