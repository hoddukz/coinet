# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/telegram_command_bot.py

"""
텔레그램 명령어 봇
- /stats: 전체 기간별 통계
- /daily: 오늘 통계
- /weekly: 이번 주 통계
- /monthly: 이번 달 통계
- /yearly: 올해 통계
- /status: 봇 상태
- /chart: 수익률 차트
- /help: 명령어 목록
"""

import os
import sys
import io
import time
import requests
from datetime import datetime, timedelta
from dotenv import load_dotenv

# /app 디렉토리에서 실행 시 src 패키지 인식되도록
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import matplotlib
matplotlib.use('Agg')  # GUI 없이 사용
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib import font_manager

from src.trading_stats import TradingStats
from src.position_manager import PositionManager

# 한글 폰트 설정 (macOS)
plt.rcParams['font.family'] = 'AppleGothic'
plt.rcParams['axes.unicode_minus'] = False


class TelegramCommandBot:
    """텔레그램 명령어 수신 및 처리"""

    def __init__(self):
        load_dotenv()
        self.bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
        self.allowed_chat_ids = [
            cid.strip() for cid in os.getenv("TELEGRAM_CHAT_ID", "").split(",")
            if cid.strip()
        ]
        self.last_update_id = 0

        # 통계 및 포지션 매니저
        self.stats = TradingStats()
        self.position_manager = PositionManager()

        if not self.bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN이 설정되지 않았습니다.")

        print(f"[CommandBot] 시작됨. 허용된 사용자: {len(self.allowed_chat_ids)}명")

    def get_updates(self) -> list:
        """새 메시지 가져오기"""
        url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
        params = {
            "offset": self.last_update_id + 1,
            "timeout": 30,  # Long polling
        }

        try:
            response = requests.get(url, params=params, timeout=35)
            if response.status_code == 200:
                data = response.json()
                if data.get("ok"):
                    return data.get("result", [])
        except Exception as e:
            print(f"[CommandBot] 업데이트 가져오기 실패: {e}")

        return []

    def send_message(self, chat_id: str, text: str) -> bool:
        """메시지 전송"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
        }

        try:
            response = requests.post(url, json=payload, timeout=10)
            return response.status_code == 200
        except Exception as e:
            print(f"[CommandBot] 메시지 전송 실패: {e}")
            return False

    def send_photo(self, chat_id: str, image_buffer: io.BytesIO, caption: str = "") -> bool:
        """이미지 전송"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendPhoto"

        image_buffer.seek(0)
        files = {"photo": ("chart.png", image_buffer, "image/png")}
        data = {"chat_id": chat_id, "caption": caption}

        try:
            response = requests.post(url, files=files, data=data, timeout=30)
            return response.status_code == 200
        except Exception as e:
            print(f"[CommandBot] 이미지 전송 실패: {e}")
            return False

    def send_message_with_buttons(self, chat_id: str, text: str, buttons: list) -> bool:
        """인라인 키보드 버튼과 함께 메시지 전송"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"

        # 버튼 레이아웃 구성
        keyboard = {"inline_keyboard": buttons}

        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": keyboard,
        }

        try:
            response = requests.post(url, json=payload, timeout=10)
            return response.status_code == 200
        except Exception as e:
            print(f"[CommandBot] 메시지+버튼 전송 실패: {e}")
            return False

    def answer_callback(self, callback_id: str, text: str = "") -> bool:
        """콜백 쿼리 응답"""
        url = f"https://api.telegram.org/bot{self.bot_token}/answerCallbackQuery"
        payload = {"callback_query_id": callback_id, "text": text}

        try:
            requests.post(url, json=payload, timeout=5)
            return True
        except:
            return False

    def handle_command(self, command: str, chat_id: str):
        """명령어 처리"""
        # 매번 최신 데이터 로드
        self.stats._load_data()
        command = command.lower().strip()

        if command == "/start" or command == "/help":
            self.cmd_help(chat_id)
        elif command == "/stats":
            self.cmd_stats(chat_id)
        elif command == "/report":
            self.cmd_report_menu(chat_id)
        elif command == "/chart":
            self.cmd_chart_menu(chat_id)
        elif command == "/status":
            self.cmd_status(chat_id)
        # 직접 명령어도 지원 (하위 호환)
        elif command == "/daily":
            self.cmd_daily(chat_id)
        elif command == "/weekly":
            self.cmd_weekly(chat_id)
        elif command == "/monthly":
            self.cmd_monthly(chat_id)
        elif command == "/yearly":
            self.cmd_yearly(chat_id)
        elif command == "/chart_pnl":
            self.cmd_chart_pnl(chat_id)
        elif command == "/chart_daily":
            self.cmd_chart_daily(chat_id)
        elif command == "/chart_pie":
            self.cmd_chart_pie(chat_id)
        else:
            self.send_message(chat_id, "알 수 없는 명령어입니다. /help를 입력하세요.")

    def handle_callback(self, callback_id: str, data: str, chat_id: str):
        """콜백 쿼리 처리 (버튼 클릭)"""
        self.answer_callback(callback_id)
        # 매번 최신 데이터 로드
        self.stats._load_data()

        if data == "report_daily":
            self.cmd_daily(chat_id)
        elif data == "report_weekly":
            self.cmd_weekly(chat_id)
        elif data == "report_monthly":
            self.cmd_monthly(chat_id)
        elif data == "report_yearly":
            self.cmd_yearly(chat_id)
        elif data == "report_overall":
            self.cmd_overall_stats(chat_id)
        elif data == "chart_pnl":
            self.cmd_chart_pnl(chat_id)
        elif data == "chart_daily":
            self.cmd_chart_daily(chat_id)
        elif data == "chart_pie":
            self.cmd_chart_pie(chat_id)

    def cmd_report_menu(self, chat_id: str):
        """리포트 메뉴 (버튼)"""
        buttons = [
            [
                {"text": "📅 일간", "callback_data": "report_daily"},
                {"text": "📅 주간", "callback_data": "report_weekly"},
            ],
            [
                {"text": "📅 월간", "callback_data": "report_monthly"},
                {"text": "📅 연간", "callback_data": "report_yearly"},
            ],
            [
                {"text": "📊 전체 통계", "callback_data": "report_overall"},
            ],
        ]
        self.send_message_with_buttons(
            chat_id,
            "<b>📊 리포트</b>\n\n조회할 기간을 선택하세요:",
            buttons
        )

    def cmd_chart_menu(self, chat_id: str):
        """차트 메뉴 (버튼)"""
        buttons = [
            [
                {"text": "📈 누적 손익", "callback_data": "chart_pnl"},
                {"text": "📊 일별 손익", "callback_data": "chart_daily"},
            ],
            [
                {"text": "🥧 승률 파이", "callback_data": "chart_pie"},
            ],
        ]
        self.send_message_with_buttons(
            chat_id,
            "<b>📈 차트</b>\n\n조회할 차트를 선택하세요:",
            buttons
        )

    def cmd_help(self, chat_id: str):
        """도움말"""
        message = """
<b>📋 coinet 봇 명령어</b>
━━━━━━━━━━━━━━━━━━

<b>💰 포트폴리오</b>
/stats - 현재 보유 현황

<b>📊 리포트</b>
/report - 기간별 리포트 (일/주/월/년/전체)

<b>📈 차트</b>
/chart - 차트 (누적/일별/승률)

<b>🤖 상태</b>
/status - 봇 상태
/help - 이 도움말
"""
        self.send_message(chat_id, message)

    def cmd_stats(self, chat_id: str):
        """보유 현황 (포트폴리오)"""
        import pyupbit

        # 현재 보유 포지션 가져오기
        positions = self.position_manager.positions
        initial_balance = float(os.getenv("INITIAL_BALANCE", 500000))

        if not positions:
            # 포지션 없을 때
            message = f"""
<b>📊 보유 현황</b>
━━━━━━━━━━━━━━━━━━

보유 중인 코인이 없습니다.

💰 <b>현금</b>: {initial_balance:,.0f}원 (100%)
📈 <b>총 평가금액</b>: {initial_balance:,.0f}원
📊 <b>총 수익률</b>: 0.00%

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
            self.send_message(chat_id, message)
            return

        # 포지션이 있을 때 - 현재가 조회 및 계산
        holdings = []
        total_value = 0
        total_invested = 0

        for symbol, pos in positions.items():
            try:
                # 현재가 조회
                current_price = pyupbit.get_current_price(symbol)
                if current_price is None:
                    continue

                # 계산
                current_value = current_price * pos.quantity
                invested = pos.entry_price * pos.quantity
                pnl = current_value - invested
                pnl_pct = (current_price - pos.entry_price) / pos.entry_price * 100

                total_value += current_value
                total_invested += invested

                # 코인 이름 추출 (KRW-BTC → BTC)
                coin_name = symbol.replace("KRW-", "")

                holdings.append({
                    "symbol": symbol,
                    "name": coin_name,
                    "quantity": pos.quantity,
                    "entry_price": pos.entry_price,
                    "current_price": current_price,
                    "current_value": current_value,
                    "pnl": pnl,
                    "pnl_pct": pnl_pct,
                })
            except Exception as e:
                print(f"[Stats] {symbol} 조회 실패: {e}")

        # 비중 계산을 위한 총액 (현금 + 코인)
        cash = initial_balance - total_invested  # 남은 현금 (간단히 계산)
        if cash < 0:
            cash = 0
        grand_total = total_value + cash

        # 메시지 구성
        message = f"""
<b>📊 보유 현황</b>
━━━━━━━━━━━━━━━━━━

"""
        # 각 코인 정보
        for i, h in enumerate(holdings, 1):
            weight = (h['current_value'] / grand_total * 100) if grand_total > 0 else 0
            pnl_emoji = "📈" if h['pnl'] >= 0 else "📉"

            message += f"""{i}. <b>{h['name']}</b>
   비중: {weight:.1f}% | {pnl_emoji} {h['pnl_pct']:+.2f}% ({h['pnl']:+,.0f}원)
   수량: {h['quantity']:.8f}
   평단: {h['entry_price']:,.0f}원 → 현재: {h['current_price']:,.0f}원

"""

        # 현금 비중
        cash_weight = (cash / grand_total * 100) if grand_total > 0 else 100
        message += f"""💵 <b>현금</b>: {cash:,.0f}원 ({cash_weight:.1f}%)
━━━━━━━━━━━━━━━━━━

💰 <b>총 평가금액</b>: {grand_total:,.0f}원
"""

        # 총 수익률
        total_pnl = total_value - total_invested
        total_pnl_pct = (total_pnl / total_invested * 100) if total_invested > 0 else 0
        pnl_emoji = "📈" if total_pnl >= 0 else "📉"
        message += f"""{pnl_emoji} <b>총 수익률</b>: {total_pnl_pct:+.2f}% ({total_pnl:+,.0f}원)

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_overall_stats(self, chat_id: str):
        """전체 기간별 통계"""
        daily = self.stats.get_daily_summary()
        weekly = self.stats.get_weekly_stats()
        monthly = self.stats.get_monthly_stats()
        yearly = self.stats.get_yearly_stats()
        overall = self.stats.get_overall_stats()

        message = f"""
<b>📊 기간별 거래 통계</b>
━━━━━━━━━━━━━━━━━━

<b>📅 오늘</b> ({daily['date']})
거래: {daily['trade_count']}회 | 손익: {daily['total_pnl']:+,.0f}원
승률: {daily['win_rate']*100:.1f}%

<b>📅 이번 주</b>
거래: {weekly['total_trades']}회 | 손익: {weekly['total_pnl']:+,.0f}원
승률: {weekly['win_rate']*100:.1f}%

<b>📅 이번 달</b>
거래: {monthly['total_trades']}회 | 손익: {monthly['total_pnl']:+,.0f}원
승률: {monthly['win_rate']*100:.1f}%

<b>📅 올해</b>
거래: {yearly['total_trades']}회 | 손익: {yearly['total_pnl']:+,.0f}원
승률: {yearly['win_rate']*100:.1f}%

<b>📅 전체</b>
거래: {overall['total_trades']}회 | 손익: {overall['total_pnl']:+,.0f}원
승률: {overall['win_rate']*100:.1f}% | PF: {overall['profit_factor']:.2f}

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_daily(self, chat_id: str):
        """오늘 통계"""
        daily = self.stats.get_daily_summary()
        pnl_emoji = "📈" if daily['total_pnl'] >= 0 else "📉"

        message = f"""
<b>📅 오늘의 거래 ({daily['date']})</b>
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {daily['total_pnl']:+,.0f}원 ({daily['total_pnl_pct']*100:+.2f}%)

거래 횟수: {daily['trade_count']}회
승/패: {daily['wins']}/{daily['losses']}
승률: {daily['win_rate']*100:.1f}%

거래 중단: {'예 (손실 한도 초과)' if daily['trading_halted'] else '아니오'}

⏰ {datetime.now().strftime('%H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_weekly(self, chat_id: str):
        """이번 주 통계"""
        weekly = self.stats.get_weekly_stats()
        pnl_emoji = "📈" if weekly['total_pnl'] >= 0 else "📉"

        message = f"""
<b>📅 이번 주 거래</b>
({weekly['start_date']} ~ {weekly['end_date']})
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {weekly['total_pnl']:+,.0f}원

거래 횟수: {weekly['total_trades']}회
승/패: {weekly['wins']}/{weekly['losses']}
승률: {weekly['win_rate']*100:.1f}%
Profit Factor: {weekly['profit_factor']:.2f}

평균 수익: {weekly['avg_win']:+,.0f}원
평균 손실: {weekly['avg_loss']:+,.0f}원

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_monthly(self, chat_id: str):
        """이번 달 통계"""
        monthly = self.stats.get_monthly_stats()
        pnl_emoji = "📈" if monthly['total_pnl'] >= 0 else "📉"

        message = f"""
<b>📅 이번 달 거래</b>
({monthly['start_date']} ~ {monthly['end_date']})
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {monthly['total_pnl']:+,.0f}원

거래 횟수: {monthly['total_trades']}회
승/패: {monthly['wins']}/{monthly['losses']}
승률: {monthly['win_rate']*100:.1f}%
Profit Factor: {monthly['profit_factor']:.2f}

평균 수익: {monthly['avg_win']:+,.0f}원
평균 손실: {monthly['avg_loss']:+,.0f}원

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_yearly(self, chat_id: str):
        """올해 통계"""
        yearly = self.stats.get_yearly_stats()
        pnl_emoji = "📈" if yearly['total_pnl'] >= 0 else "📉"

        message = f"""
<b>📅 올해 거래</b>
({yearly['start_date']} ~ {yearly['end_date']})
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {yearly['total_pnl']:+,.0f}원

거래 횟수: {yearly['total_trades']}회
승/패: {yearly['wins']}/{yearly['losses']}
승률: {yearly['win_rate']*100:.1f}%
Profit Factor: {yearly['profit_factor']:.2f}

평균 수익: {yearly['avg_win']:+,.0f}원
평균 손실: {yearly['avg_loss']:+,.0f}원

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_status(self, chat_id: str):
        """봇 상태"""
        # 포지션 확인
        symbol = os.getenv("TRADING_SYMBOL", "KRW-BTC")
        position = self.position_manager.get_position(symbol)

        # 거래 허용 여부
        trading_allowed, halt_reason = self.stats.is_trading_allowed()

        position_text = "없음"
        if position:
            position_text = f"""
진입가: {position.entry_price:,.0f}원
수량: {position.quantity:.8f}
진입 시간: {position.entry_time}
추적손절: {'활성화' if position.trailing_activated else '비활성화'}
"""

        message = f"""
<b>🤖 coinet 봇 상태</b>
━━━━━━━━━━━━━━━━━━

<b>종목:</b> {symbol}
<b>모드:</b> {'DRY RUN' if os.getenv('DRY_RUN', 'true').lower() == 'true' else '실거래'}

<b>거래 상태:</b> {'✅ 가능' if trading_allowed else '🚫 중단'}
{'' if trading_allowed else f'이유: {halt_reason}'}

<b>현재 포지션:</b>
{position_text}

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_chart_pnl(self, chat_id: str):
        """누적 수익률 차트"""
        trades = self.stats.all_trades

        if len(trades) < 2:
            self.send_message(chat_id, "차트를 그리려면 최소 2건의 거래가 필요합니다.")
            return

        # 데이터 준비
        dates = []
        cumulative_pnl = []
        running_total = 0

        for trade in trades:
            trade_date = datetime.fromisoformat(trade.timestamp)
            dates.append(trade_date)
            running_total += trade.pnl
            cumulative_pnl.append(running_total)

        # 차트 생성
        fig, ax = plt.subplots(figsize=(10, 6))

        # 누적 수익 곡선
        ax.plot(dates, cumulative_pnl, 'b-', linewidth=2, marker='o', markersize=4)
        ax.axhline(y=0, color='gray', linestyle='--', alpha=0.5)

        # 수익/손실 영역 색상
        ax.fill_between(dates, cumulative_pnl, 0,
                        where=[p >= 0 for p in cumulative_pnl],
                        color='green', alpha=0.3, label='수익')
        ax.fill_between(dates, cumulative_pnl, 0,
                        where=[p < 0 for p in cumulative_pnl],
                        color='red', alpha=0.3, label='손실')

        ax.set_title('누적 손익 추이', fontsize=14, fontweight='bold')
        ax.set_xlabel('날짜')
        ax.set_ylabel('누적 손익 (원)')
        ax.legend()
        ax.grid(True, alpha=0.3)

        # 날짜 형식
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%m/%d'))
        plt.xticks(rotation=45)
        plt.tight_layout()

        # 이미지로 저장
        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=100)
        plt.close()

        # 전송
        caption = f"📈 누적 손익: {running_total:+,.0f}원 ({len(trades)}건 거래)"
        self.send_photo(chat_id, buf, caption)

    def cmd_chart_daily(self, chat_id: str):
        """일별 손익 막대그래프"""
        # 일별 데이터 집계
        daily_pnl = {}
        for trade in self.stats.all_trades:
            trade_date = datetime.fromisoformat(trade.timestamp).date()
            date_str = trade_date.isoformat()
            if date_str not in daily_pnl:
                daily_pnl[date_str] = 0
            daily_pnl[date_str] += trade.pnl

        if len(daily_pnl) < 1:
            self.send_message(chat_id, "표시할 거래 데이터가 없습니다.")
            return

        # 정렬
        sorted_dates = sorted(daily_pnl.keys())
        dates = [datetime.fromisoformat(d) for d in sorted_dates]
        pnls = [daily_pnl[d] for d in sorted_dates]

        # 색상 (수익: 초록, 손실: 빨강)
        colors = ['green' if p >= 0 else 'red' for p in pnls]

        # 차트 생성
        fig, ax = plt.subplots(figsize=(10, 6))

        ax.bar(dates, pnls, color=colors, alpha=0.7, edgecolor='black')
        ax.axhline(y=0, color='gray', linestyle='-', linewidth=0.5)

        ax.set_title('일별 손익', fontsize=14, fontweight='bold')
        ax.set_xlabel('날짜')
        ax.set_ylabel('손익 (원)')
        ax.grid(True, alpha=0.3, axis='y')

        ax.xaxis.set_major_formatter(mdates.DateFormatter('%m/%d'))
        plt.xticks(rotation=45)
        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=100)
        plt.close()

        total = sum(pnls)
        caption = f"📊 일별 손익 ({len(dates)}일) | 합계: {total:+,.0f}원"
        self.send_photo(chat_id, buf, caption)

    def cmd_chart_pie(self, chat_id: str):
        """승/패 비율 파이차트"""
        overall = self.stats.get_overall_stats()
        wins = overall['wins']
        losses = overall['losses']

        if wins + losses == 0:
            self.send_message(chat_id, "표시할 거래 데이터가 없습니다.")
            return

        # 차트 생성
        fig, ax = plt.subplots(figsize=(8, 8))

        labels = ['승리', '패배']
        sizes = [wins, losses]
        colors = ['#2ecc71', '#e74c3c']
        explode = (0.05, 0.05)

        wedges, texts, autotexts = ax.pie(
            sizes, explode=explode, labels=labels, colors=colors,
            autopct='%1.1f%%', startangle=90,
            textprops={'fontsize': 14}
        )

        ax.set_title(f'승/패 비율 (총 {wins + losses}건)', fontsize=14, fontweight='bold')

        # 범례
        ax.legend(
            [f'승리: {wins}건', f'패배: {losses}건'],
            loc='lower center',
            bbox_to_anchor=(0.5, -0.05)
        )

        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=100)
        plt.close()

        win_rate = wins / (wins + losses) * 100
        caption = f"📊 승률: {win_rate:.1f}% ({wins}승 {losses}패)"
        self.send_photo(chat_id, buf, caption)

    def run(self):
        """봇 실행 (폴링)"""
        print("[CommandBot] 명령어 대기 중... (Ctrl+C로 종료)")

        while True:
            try:
                updates = self.get_updates()

                for update in updates:
                    self.last_update_id = update["update_id"]

                    # 콜백 쿼리 (버튼 클릭) 처리
                    callback_query = update.get("callback_query")
                    if callback_query:
                        callback_id = callback_query["id"]
                        data = callback_query.get("data", "")
                        chat_id = str(callback_query["message"]["chat"]["id"])

                        if chat_id in self.allowed_chat_ids:
                            print(f"[CommandBot] 버튼 클릭: {data} (from {chat_id})")
                            self.handle_callback(callback_id, data, chat_id)
                        continue

                    # 메시지 확인
                    message = update.get("message", {})
                    chat_id = str(message.get("chat", {}).get("id", ""))
                    text = message.get("text", "")

                    if not chat_id or not text:
                        continue

                    # 허용된 사용자인지 확인
                    if chat_id not in self.allowed_chat_ids:
                        print(f"[CommandBot] 허용되지 않은 사용자: {chat_id}")
                        self.send_message(chat_id, "권한이 없습니다.")
                        continue

                    # 명령어 처리
                    if text.startswith("/"):
                        print(f"[CommandBot] 명령어 수신: {text} (from {chat_id})")
                        self.handle_command(text.split()[0], chat_id)

                time.sleep(1)

            except KeyboardInterrupt:
                print("\n[CommandBot] 종료됨")
                break
            except Exception as e:
                print(f"[CommandBot] 오류: {e}")
                time.sleep(5)


if __name__ == "__main__":
    bot = TelegramCommandBot()
    bot.run()
