# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/telegram_command_bot.py

"""
텔레그램 명령어 봇 (P1-622: position_history 기반 통계)
- /stats: 현재 보유 현황
- /report: 기간별 리포트 메뉴
- /chart: 차트 메뉴
- /dashboard: 대시보드 이미지 생성 및 전송
- /status: 봇 상태
- /help: 명령어 목록
"""

import os
import sys
import io
import json
import time
import threading
import subprocess
import requests
from datetime import datetime, timedelta, date
from dotenv import load_dotenv
from typing import List, Dict, Optional

# /app 디렉토리에서 실행 시 src 패키지 인식되도록
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import matplotlib
matplotlib.use('Agg')  # GUI 없이 사용
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

from src.paths import get_db_path, get_state_path

# Docker(Linux) 호환 폰트 설정 (영문 라벨 사용)
plt.rcParams['font.family'] = 'DejaVu Sans'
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
        self._running = False
        self._thread = None

        if not self.bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN이 설정되지 않았습니다.")

    # ========================================
    # 데이터 로드 함수
    # ========================================
    def _load_position_history(self) -> List[dict]:
        """position_history.json에서 히스토리 로드"""
        history_file = get_db_path("position_history.json")
        try:
            if not os.path.exists(history_file):
                return []
            with open(history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("records", [])
        except Exception as e:
            print(f"[CommandBot] 히스토리 로드 실패: {e}")
            return []

    def _load_short_position(self) -> Optional[dict]:
        """short_position_state.json 로드"""
        state_file = get_state_path("short_position_state.json")
        try:
            if not os.path.exists(state_file):
                return None
            with open(state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _load_long_position(self) -> Optional[dict]:
        """long_position_state.json 로드"""
        state_file = get_state_path("long_position_state.json")
        try:
            if not os.path.exists(state_file):
                return None
            with open(state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _get_closed_trades(self, records: List[dict]) -> List[dict]:
        """청산 완료된 거래만 필터 (exit_price > 0)"""
        return [r for r in records if r.get("exit_price", 0) > 0 and r.get("exit_time")]

    def _filter_by_date_range(self, trades: List[dict], start_date: date, end_date: date) -> List[dict]:
        """날짜 범위로 필터"""
        result = []
        for t in trades:
            exit_time = t.get("exit_time", "")
            if not exit_time:
                continue
            try:
                trade_date = datetime.fromisoformat(exit_time).date()
                if start_date <= trade_date <= end_date:
                    result.append(t)
            except Exception:
                pass
        return result

    def _calculate_stats(self, trades: List[dict]) -> dict:
        """거래 리스트에서 통계 계산"""
        if not trades:
            return {
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0,
                "total_pnl": 0,
                "avg_win": 0,
                "avg_loss": 0,
                "profit_factor": 0,  # no data → 0 (표시 시 "N/A" 등으로 처리 가능)
            }

        wins = [t for t in trades if t.get("pnl", 0) > 0]
        losses = [t for t in trades if t.get("pnl", 0) < 0]

        total_win = sum(t.get("pnl", 0) for t in wins)
        total_loss = abs(sum(t.get("pnl", 0) for t in losses))

        # profit_factor: 승 없으면 0.00, 패 없으면 INF
        if total_loss > 0:
            pf = total_win / total_loss
        elif total_win > 0:
            pf = float("inf")
        else:
            pf = 0

        return {
            "total_trades": len(trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": len(wins) / len(trades) if trades else 0,
            "total_pnl": sum(t.get("pnl", 0) for t in trades),
            "avg_win": total_win / len(wins) if wins else 0,
            "avg_loss": -total_loss / len(losses) if losses else 0,
            "profit_factor": pf,
        }

    # ========================================
    # 텔레그램 API
    # ========================================
    def get_updates(self) -> list:
        """새 메시지 가져오기"""
        url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
        params = {
            "offset": self.last_update_id + 1,
            "timeout": 30,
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

    def send_document(self, chat_id: str, file_path: str, caption: str = "") -> bool:
        """파일 전송"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendDocument"
        try:
            with open(file_path, "rb") as f:
                files = {"document": (os.path.basename(file_path), f, "text/html")}
                data = {"chat_id": chat_id, "caption": caption}
                response = requests.post(url, files=files, data=data, timeout=30)
                if response.status_code != 200:
                    print(f"[CommandBot] 파일 전송 실패: HTTP {response.status_code}")
                return response.status_code == 200
        except Exception as e:
            print(f"[CommandBot] 파일 전송 실패: {e}")
            return False

    def send_message_with_buttons(self, chat_id: str, text: str, buttons: list) -> bool:
        """인라인 키보드 버튼과 함께 메시지 전송"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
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
        except Exception:
            return False

    # ========================================
    # 명령어 핸들러
    # ========================================
    def handle_command(self, command: str, chat_id: str):
        """명령어 처리"""
        command = command.lower().strip().split("@")[0]  # /cmd@botname → /cmd

        if command == "/start" or command == "/help":
            self.cmd_help(chat_id)
        elif command == "/stats":
            self.cmd_stats(chat_id)
        elif command == "/report":
            self.cmd_report_menu(chat_id)
        elif command == "/chart":
            self.cmd_chart_menu(chat_id)
        elif command == "/dashboard":
            self.cmd_dashboard(chat_id)
        elif command == "/status":
            self.cmd_status(chat_id)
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

    # ========================================
    # 메뉴 명령어
    # ========================================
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
/dashboard - 대시보드 이미지 전송

<b>📈 차트</b>
/chart - 차트 (누적/일별/승률)

<b>🤖 상태</b>
/status - 봇 상태
/help - 이 도움말
"""
        self.send_message(chat_id, message)

    # ========================================
    # /stats - 현재 보유 현황
    # ========================================
    def _get_cash_balance(self) -> Optional[float]:
        """현금 잔고 조회 (DRY_RUN: trading_stats, LIVE: upbit API)"""
        dry_run = os.getenv("DRY_RUN", "true").lower() in ("true", "1", "yes")

        if dry_run:
            # trading_stats.json에서 ending_balance (드라이런 시뮬레이션 잔고)
            stats_file = get_db_path("trading_stats.json")
            try:
                if not os.path.exists(stats_file):
                    return None
                with open(stats_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                daily = data.get("daily_stats", {})
                if not daily:
                    return None
                latest_date = sorted(daily.keys())[-1]
                return float(daily[latest_date].get("ending_balance", 0))
            except Exception as e:
                print(f"[Stats] 드라이런 잔고 조회 실패: {e}")
                return None
        else:
            # LIVE: 업비트 실계좌 조회
            try:
                import pyupbit
                access_key = os.getenv("UPBIT_ACCESS_KEY")
                secret_key = os.getenv("UPBIT_SECRET_KEY")
                if access_key and secret_key:
                    upbit = pyupbit.Upbit(access_key, secret_key)
                    return float(upbit.get_balance("KRW"))
            except Exception as e:
                print(f"[Stats] KRW 잔고 조회 실패: {e}")
            return None

    def cmd_stats(self, chat_id: str):
        """현재 보유 현황 (SHORT/LONG 포지션) + 계좌 잔고"""
        import pyupbit

        krw_cash = self._get_cash_balance()

        short_pos = self._load_short_position()
        long_pos = self._load_long_position()

        positions = []

        # SHORT 포지션
        if short_pos and short_pos.get("symbol"):
            positions.append({
                "track": "SHORT",
                "symbol": short_pos.get("symbol"),
                "entry_price": short_pos.get("entry_price", 0),
                "quantity": short_pos.get("quantity", 0),
                "entry_time": short_pos.get("entry_time", ""),
            })

        # LONG 포지션
        if long_pos and long_pos.get("symbol"):
            positions.append({
                "track": "LONG",
                "symbol": long_pos.get("symbol"),
                "entry_price": long_pos.get("entry_price", 0),
                "quantity": long_pos.get("quantity", 0),
                "entry_time": long_pos.get("entry_time") or long_pos.get("opened_at", ""),
            })

        if not positions:
            message = "<b>📊 보유 현황</b>\n━━━━━━━━━━━━━━━━━━\n\n보유 중인 포지션이 없습니다.\n"
            if krw_cash is not None:
                message += f"\n💰 <b>현금 잔고</b>: {krw_cash:,.0f}원\n"
            message += f"\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            self.send_message(chat_id, message)
            return

        # 현재가 조회 및 손익 계산
        message = "<b>📊 보유 현황</b>\n━━━━━━━━━━━━━━━━━━\n\n"
        total_invested = 0
        total_value = 0

        for i, pos in enumerate(positions, 1):
            try:
                current_price = pyupbit.get_current_price(pos["symbol"])
                if current_price is None:
                    continue

                invested = pos["entry_price"] * pos["quantity"]
                current_value = current_price * pos["quantity"]
                pnl = current_value - invested
                pnl_pct = (current_price - pos["entry_price"]) / pos["entry_price"] * 100

                total_invested += invested
                total_value += current_value

                coin_name = pos["symbol"].replace("KRW-", "")
                track_emoji = "🔴" if pos["track"] == "SHORT" else "🔵"
                pnl_emoji = "📈" if pnl >= 0 else "📉"

                # 진입시간 파싱
                entry_str = ""
                if pos["entry_time"]:
                    try:
                        entry_dt = datetime.fromisoformat(pos["entry_time"])
                        entry_str = entry_dt.strftime("%m/%d %H:%M")
                    except Exception:
                        entry_str = pos["entry_time"][:16]

                message += f"""{i}. {track_emoji} <b>{pos['track']}</b> {coin_name}
   {pnl_emoji} {pnl_pct:+.2f}% ({pnl:+,.0f}원)
   평단: {pos['entry_price']:,.0f}원 → 현재: {current_price:,.0f}원
   수량: {pos['quantity']:.8f}
   진입: {entry_str}

"""
            except Exception as e:
                print(f"[Stats] {pos['symbol']} 조회 실패: {e}")

        # 총 평가 + 잔고
        message += "━━━━━━━━━━━━━━━━━━\n"
        if total_invested > 0:
            total_pnl = total_value - total_invested
            total_pnl_pct = total_pnl / total_invested * 100
            pnl_emoji = "📈" if total_pnl >= 0 else "📉"

            message += f"""💰 <b>총 투자금</b>: {total_invested:,.0f}원
💵 <b>총 평가금</b>: {total_value:,.0f}원
{pnl_emoji} <b>총 손익</b>: {total_pnl_pct:+.2f}% ({total_pnl:+,.0f}원)
"""

        if krw_cash is not None:
            message += f"\n🏦 <b>현금 잔고</b>: {krw_cash:,.0f}원\n"
            total_account = (krw_cash or 0) + total_value
            message += f"💎 <b>총 자산</b>: {total_account:,.0f}원"

        message += f"\n\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        self.send_message(chat_id, message)

    # ========================================
    # /dashboard - HTML 대시보드
    # ========================================
    def cmd_dashboard(self, chat_id: str):
        """대시보드 PNG 이미지 생성 및 전송"""
        self.send_message(chat_id, "Dashboard generating...")
        try:
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            script_path = os.path.join(project_root, "scripts", "report", "generate_dashboard.py")
            result = subprocess.run(
                [sys.executable, script_path],
                capture_output=True, text=True, timeout=60,
                cwd=project_root,
            )
            if result.returncode != 0:
                self.send_message(chat_id, f"Dashboard error:\n{result.stderr[:500]}")
                return

            # stdout에서 출력 파일 경로 읽기
            png_path = result.stdout.strip()
            if not png_path or not os.path.exists(png_path):
                self.send_message(chat_id, "Dashboard file not found.")
                return

            # PNG를 BytesIO로 읽어서 send_photo
            with open(png_path, "rb") as f:
                buf = io.BytesIO(f.read())

            date_str = os.path.basename(png_path).replace("dashboard_", "").replace(".png", "")
            if not self.send_photo(chat_id, buf, f"Trading Dashboard ({date_str})"):
                self.send_message(chat_id, "Dashboard image upload failed.")
        except subprocess.TimeoutExpired:
            self.send_message(chat_id, "Dashboard generation timed out.")
        except Exception as e:
            self.send_message(chat_id, f"Dashboard error: {e}")

    # ========================================
    # /status - 봇 상태
    # ========================================
    def cmd_status(self, chat_id: str):
        """봇 상태"""
        short_pos = self._load_short_position()
        long_pos = self._load_long_position()

        dry_run = os.getenv("DRY_RUN", "true").lower() == "true"
        short_enabled = os.getenv("SHORT_ENGINE_ENABLED", "false").lower() == "true"
        long_enabled = os.getenv("LONG_TRACK_ENABLED", "false").lower() == "true"

        # 포지션 정보
        short_text = "없음"
        if short_pos and short_pos.get("symbol"):
            short_text = f"{short_pos['symbol']} / {short_pos.get('quantity', 0):.8f}"

        long_text = "없음"
        if long_pos and long_pos.get("symbol"):
            long_text = f"{long_pos['symbol']} / {long_pos.get('quantity', 0):.8f}"

        message = f"""
<b>🤖 coinet 봇 상태</b>
━━━━━━━━━━━━━━━━━━

<b>모드:</b> {'🧪 DRY RUN' if dry_run else '🔴 LIVE'}
<b>SHORT 엔진:</b> {'✅ ON' if short_enabled else '❌ OFF'}
<b>LONG 엔진:</b> {'✅ ON' if long_enabled else '❌ OFF'}

<b>SHORT 포지션:</b> {short_text}
<b>LONG 포지션:</b> {long_text}

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    # ========================================
    # 기간별 통계
    # ========================================
    def cmd_daily(self, chat_id: str):
        """오늘 통계"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)
        today = date.today()
        today_trades = self._filter_by_date_range(trades, today, today)
        stats = self._calculate_stats(today_trades)

        pnl_emoji = "📈" if stats["total_pnl"] >= 0 else "📉"
        message = f"""
<b>📅 오늘의 거래 ({today.isoformat()})</b>
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {stats['total_pnl']:+,.0f}원

거래 횟수: {stats['total_trades']}회
승/패: {stats['wins']}/{stats['losses']}
승률: {stats['win_rate']*100:.1f}%

⏰ {datetime.now().strftime('%H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_weekly(self, chat_id: str):
        """이번 주 통계"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)

        today = date.today()
        start_of_week = today - timedelta(days=today.weekday())
        week_trades = self._filter_by_date_range(trades, start_of_week, today)
        stats = self._calculate_stats(week_trades)

        pnl_emoji = "📈" if stats["total_pnl"] >= 0 else "📉"
        message = f"""
<b>📅 이번 주 거래</b>
({start_of_week.isoformat()} ~ {today.isoformat()})
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {stats['total_pnl']:+,.0f}원

거래 횟수: {stats['total_trades']}회
승/패: {stats['wins']}/{stats['losses']}
승률: {stats['win_rate']*100:.1f}%
Profit Factor: {stats['profit_factor']:.2f}

평균 수익: {stats['avg_win']:+,.0f}원
평균 손실: {stats['avg_loss']:+,.0f}원

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_monthly(self, chat_id: str):
        """이번 달 통계"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)

        today = date.today()
        start_of_month = today.replace(day=1)
        month_trades = self._filter_by_date_range(trades, start_of_month, today)
        stats = self._calculate_stats(month_trades)

        pnl_emoji = "📈" if stats["total_pnl"] >= 0 else "📉"
        message = f"""
<b>📅 이번 달 거래</b>
({start_of_month.isoformat()} ~ {today.isoformat()})
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {stats['total_pnl']:+,.0f}원

거래 횟수: {stats['total_trades']}회
승/패: {stats['wins']}/{stats['losses']}
승률: {stats['win_rate']*100:.1f}%
Profit Factor: {stats['profit_factor']:.2f}

평균 수익: {stats['avg_win']:+,.0f}원
평균 손실: {stats['avg_loss']:+,.0f}원

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_yearly(self, chat_id: str):
        """올해 통계"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)

        today = date.today()
        start_of_year = today.replace(month=1, day=1)
        year_trades = self._filter_by_date_range(trades, start_of_year, today)
        stats = self._calculate_stats(year_trades)

        pnl_emoji = "📈" if stats["total_pnl"] >= 0 else "📉"
        message = f"""
<b>📅 올해 거래</b>
({start_of_year.isoformat()} ~ {today.isoformat()})
━━━━━━━━━━━━━━━━━━

{pnl_emoji} 손익: {stats['total_pnl']:+,.0f}원

거래 횟수: {stats['total_trades']}회
승/패: {stats['wins']}/{stats['losses']}
승률: {stats['win_rate']*100:.1f}%
Profit Factor: {stats['profit_factor']:.2f}

평균 수익: {stats['avg_win']:+,.0f}원
평균 손실: {stats['avg_loss']:+,.0f}원

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    def cmd_overall_stats(self, chat_id: str):
        """전체 통계"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)
        stats = self._calculate_stats(trades)

        # 기간별 간단 요약
        today = date.today()
        daily_stats = self._calculate_stats(self._filter_by_date_range(trades, today, today))
        weekly_stats = self._calculate_stats(self._filter_by_date_range(trades, today - timedelta(days=today.weekday()), today))
        monthly_stats = self._calculate_stats(self._filter_by_date_range(trades, today.replace(day=1), today))

        pnl_emoji = "📈" if stats["total_pnl"] >= 0 else "📉"
        message = f"""
<b>📊 기간별 거래 통계</b>
━━━━━━━━━━━━━━━━━━

<b>📅 오늘</b>
거래: {daily_stats['total_trades']}회 | 손익: {daily_stats['total_pnl']:+,.0f}원
승률: {daily_stats['win_rate']*100:.1f}%

<b>📅 이번 주</b>
거래: {weekly_stats['total_trades']}회 | 손익: {weekly_stats['total_pnl']:+,.0f}원
승률: {weekly_stats['win_rate']*100:.1f}%

<b>📅 이번 달</b>
거래: {monthly_stats['total_trades']}회 | 손익: {monthly_stats['total_pnl']:+,.0f}원
승률: {monthly_stats['win_rate']*100:.1f}%

<b>📅 전체</b>
거래: {stats['total_trades']}회 | 손익: {stats['total_pnl']:+,.0f}원
승률: {stats['win_rate']*100:.1f}% | PF: {stats['profit_factor']:.2f}

⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        self.send_message(chat_id, message)

    # ========================================
    # 차트
    # ========================================
    def cmd_chart_pnl(self, chat_id: str):
        """누적 수익률 차트"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)

        if len(trades) < 2:
            self.send_message(chat_id, "차트를 그리려면 최소 2건의 청산 거래가 필요합니다.")
            return

        # 데이터 준비
        dates = []
        cumulative_pnl = []
        running_total = 0

        for trade in trades:
            try:
                trade_date = datetime.fromisoformat(trade.get("exit_time", ""))
                dates.append(trade_date)
                running_total += trade.get("pnl", 0)
                cumulative_pnl.append(running_total)
            except Exception:
                continue

        if len(dates) < 2:
            self.send_message(chat_id, "유효한 거래 데이터가 부족합니다.")
            return

        # 차트 생성
        fig, ax = plt.subplots(figsize=(10, 6))

        ax.plot(dates, cumulative_pnl, 'b-', linewidth=2, marker='o', markersize=4)
        ax.axhline(y=0, color='gray', linestyle='--', alpha=0.5)

        ax.fill_between(dates, cumulative_pnl, 0,
                        where=[p >= 0 for p in cumulative_pnl],
                        color='green', alpha=0.3, label='Profit')
        ax.fill_between(dates, cumulative_pnl, 0,
                        where=[p < 0 for p in cumulative_pnl],
                        color='red', alpha=0.3, label='Loss')

        ax.set_title('Cumulative PnL', fontsize=14, fontweight='bold')
        ax.set_xlabel('Date')
        ax.set_ylabel('Cumulative PnL (KRW)')
        ax.legend()
        ax.grid(True, alpha=0.3)

        ax.xaxis.set_major_formatter(mdates.DateFormatter('%m/%d'))
        plt.xticks(rotation=45)
        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=100)
        plt.close()

        caption = f"Cumulative PnL: {running_total:+,.0f} KRW ({len(trades)} trades)"
        self.send_photo(chat_id, buf, caption)

    def cmd_chart_daily(self, chat_id: str):
        """일별 손익 막대그래프"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)

        # 일별 데이터 집계
        daily_pnl = {}
        for trade in trades:
            try:
                trade_date = datetime.fromisoformat(trade.get("exit_time", "")).date()
                date_str = trade_date.isoformat()
                if date_str not in daily_pnl:
                    daily_pnl[date_str] = 0
                daily_pnl[date_str] += trade.get("pnl", 0)
            except Exception:
                continue

        if len(daily_pnl) < 1:
            self.send_message(chat_id, "표시할 거래 데이터가 없습니다.")
            return

        # 정렬
        sorted_dates = sorted(daily_pnl.keys())
        dates = [datetime.fromisoformat(d) for d in sorted_dates]
        pnls = [daily_pnl[d] for d in sorted_dates]
        colors = ['green' if p >= 0 else 'red' for p in pnls]

        # 차트 생성
        fig, ax = plt.subplots(figsize=(10, 6))

        ax.bar(dates, pnls, color=colors, alpha=0.7, edgecolor='black')
        ax.axhline(y=0, color='gray', linestyle='-', linewidth=0.5)

        ax.set_title('Daily PnL', fontsize=14, fontweight='bold')
        ax.set_xlabel('Date')
        ax.set_ylabel('PnL (KRW)')
        ax.grid(True, alpha=0.3, axis='y')

        ax.xaxis.set_major_formatter(mdates.DateFormatter('%m/%d'))
        plt.xticks(rotation=45)
        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=100)
        plt.close()

        total = sum(pnls)
        caption = f"Daily PnL ({len(dates)} days) | Total: {total:+,.0f} KRW"
        self.send_photo(chat_id, buf, caption)

    def cmd_chart_pie(self, chat_id: str):
        """승/패 비율 파이차트"""
        records = self._load_position_history()
        trades = self._get_closed_trades(records)
        stats = self._calculate_stats(trades)

        wins = stats['wins']
        losses = stats['losses']

        if wins + losses == 0:
            self.send_message(chat_id, "표시할 거래 데이터가 없습니다.")
            return

        # 차트 생성
        fig, ax = plt.subplots(figsize=(8, 8))

        labels = ['Win', 'Loss']
        sizes = [wins, losses]
        colors = ['#2ecc71', '#e74c3c']
        explode = (0.05, 0.05)

        wedges, texts, autotexts = ax.pie(
            sizes, explode=explode, labels=labels, colors=colors,
            autopct='%1.1f%%', startangle=90,
            textprops={'fontsize': 14}
        )

        ax.set_title(f'Win/Loss Ratio ({wins + losses} trades)', fontsize=14, fontweight='bold')

        ax.legend(
            [f'Win: {wins}', f'Loss: {losses}'],
            loc='lower center',
            bbox_to_anchor=(0.5, -0.05)
        )

        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=100)
        plt.close()

        win_rate = wins / (wins + losses) * 100
        caption = f"Win Rate: {win_rate:.1f}% ({wins}W {losses}L)"
        self.send_photo(chat_id, buf, caption)

    # ========================================
    # 봇 실행 (데몬 스레드)
    # ========================================
    def _register_commands(self):
        """텔레그램 메뉴 버튼에 명령어 목록 등록 (setMyCommands)"""
        url = f"https://api.telegram.org/bot{self.bot_token}/setMyCommands"
        commands = [
            {"command": "stats", "description": "현재 보유 현황 + 잔고"},
            {"command": "report", "description": "기간별 리포트 (일/주/월/년)"},
            {"command": "dashboard", "description": "대시보드 이미지"},
            {"command": "chart", "description": "차트 (누적/일별/승률)"},
            {"command": "status", "description": "봇 상태"},
            {"command": "help", "description": "명령어 목록"},
        ]
        try:
            resp = requests.post(url, json={"commands": commands}, timeout=10)
            if resp.status_code == 200:
                print("[CommandBot] menu commands registered")
            else:
                print(f"[CommandBot] setMyCommands failed: HTTP {resp.status_code}")
        except Exception as e:
            print(f"[CommandBot] setMyCommands error: {e}")

    def start(self):
        """데몬 스레드로 시작 (main.py --loop 에서 호출)"""
        if self._running:
            return
        self._register_commands()
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        print(f"[CommandBot] started (daemon thread, {len(self.allowed_chat_ids)} users)")

    def stop(self):
        """스레드 중지 (daemon=True이므로 join 불필요, 프로세스 종료 시 자동 정리)"""
        self._running = False
        print("[CommandBot] stopped")

    def _poll_loop(self):
        """폴링 루프 (스레드 내부)"""
        _consecutive_errors = 0
        while self._running:
            try:
                updates = self.get_updates()
                _consecutive_errors = 0  # 성공 시 리셋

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

            except Exception as e:
                _consecutive_errors += 1
                backoff = min(5 * (2 ** (_consecutive_errors - 1)), 300)  # 5s → 10s → 20s → ... → max 5min
                print(f"[CommandBot] 오류 (#{_consecutive_errors}, retry {backoff}s): {e}")
                time.sleep(backoff)

    def run(self):
        """standalone 실행 (하위 호환)"""
        print("[CommandBot] 명령어 대기 중... (Ctrl+C로 종료)")
        self._running = True
        try:
            self._poll_loop()
        except KeyboardInterrupt:
            print("\n[CommandBot] 종료됨")
            self._running = False


if __name__ == "__main__":
    bot = TelegramCommandBot()
    bot.run()
