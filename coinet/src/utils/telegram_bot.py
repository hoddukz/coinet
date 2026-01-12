# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/src/utils/telegram_bot.py

"""
텔레그램 알림 모듈
- 매매 알림
- 데일리 리포트
- 에러 알림
"""

import os
import requests
from datetime import datetime
from typing import Optional


class TelegramNotifier:
    """
    텔레그램 알림 발송

    환경변수:
        TELEGRAM_BOT_TOKEN: 봇 API 토큰
        TELEGRAM_CHAT_ID: 받을 사람의 Chat ID (쉼표로 여러 명 가능)
    """

    def __init__(self, bot_token: str = None, chat_ids: str = None):
        self.bot_token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN")
        chat_ids_str = chat_ids or os.getenv("TELEGRAM_CHAT_ID", "")

        # 쉼표로 구분된 여러 Chat ID 지원
        self.chat_ids = [
            cid.strip() for cid in chat_ids_str.split(",")
            if cid.strip()
        ]

        self.enabled = bool(self.bot_token and self.chat_ids)

        if not self.enabled:
            print("[Telegram] 설정되지 않음 (알림 비활성화)")
        else:
            print(f"[Telegram] {len(self.chat_ids)}명에게 알림 전송")

    def send_message(self, message: str, parse_mode: str = "HTML") -> bool:
        """
        메시지 전송 (모든 등록된 사용자에게)

        Args:
            message: 전송할 메시지 (HTML 형식 지원)
            parse_mode: HTML 또는 Markdown

        Returns:
            성공 여부 (하나라도 성공하면 True)
        """
        if not self.enabled:
            print(f"[Telegram 비활성화] {message[:50]}...")
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        success_count = 0

        for chat_id in self.chat_ids:
            payload = {
                "chat_id": chat_id,
                "text": message,
                "parse_mode": parse_mode,
            }

            try:
                response = requests.post(url, json=payload, timeout=10)
                if response.status_code == 200:
                    success_count += 1
                else:
                    print(f"[Telegram] {chat_id} 전송 실패: {response.text}")
            except Exception as e:
                print(f"[Telegram] {chat_id} 오류: {e}")

        return success_count > 0

    def send_trade_alert(
        self,
        action: str,
        symbol: str,
        price: float,
        quantity: float = None,
        amount: float = None,
        reason: str = "",
        pnl: float = None,
        pnl_pct: float = None,
    ) -> bool:
        """
        매매 알림 전송

        Args:
            action: BUY, SELL, HOLD
            symbol: 종목 (예: KRW-BTC)
            price: 체결 가격
            quantity: 수량
            amount: 금액
            reason: 매매 이유
            pnl: 손익 금액 (SELL 시)
            pnl_pct: 손익률 (SELL 시)
        """
        if action == "BUY":
            emoji = "🟢"
            action_text = "매수"
        elif action == "SELL":
            emoji = "🔴"
            action_text = "매도"
        else:
            emoji = "⏸️"
            action_text = "관망"

        message = f"""
{emoji} <b>{action_text} 알림</b>

<b>종목:</b> {symbol}
<b>가격:</b> {price:,.0f}원"""

        if quantity:
            message += f"\n<b>수량:</b> {quantity:.8f}"

        if amount:
            message += f"\n<b>금액:</b> {amount:,.0f}원"

        if reason:
            message += f"\n<b>이유:</b> {reason}"

        if pnl is not None:
            pnl_emoji = "📈" if pnl >= 0 else "📉"
            message += f"\n\n{pnl_emoji} <b>손익:</b> {pnl:+,.0f}원 ({pnl_pct:+.2f}%)"

        message += f"\n\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        return self.send_message(message)

    def send_daily_report(
        self,
        total_value: float,
        daily_pnl: float,
        daily_pnl_pct: float,
        trade_count: int,
        wins: int,
        losses: int,
        mdd: float = None,
        holdings: dict = None,
    ) -> bool:
        """
        데일리 리포트 전송

        Args:
            total_value: 총 자산
            daily_pnl: 일일 손익
            daily_pnl_pct: 일일 손익률
            trade_count: 오늘 거래 횟수
            wins: 승
            losses: 패
            mdd: 최대 낙폭
            holdings: 보유 현황
        """
        pnl_emoji = "📈" if daily_pnl >= 0 else "📉"

        message = f"""
📊 <b>일일 리포트</b>
━━━━━━━━━━━━━━━━━━

💰 <b>자산 현황</b>
총 자산: {total_value:,.0f}원
{pnl_emoji} 일일 손익: {daily_pnl:+,.0f}원 ({daily_pnl_pct:+.2f}%)

📈 <b>거래 현황</b>
오늘 거래: {trade_count}회
승/패: {wins}/{losses}"""

        if mdd is not None:
            message += f"\n\n🛡️ <b>리스크</b>\nMDD: {mdd:.2f}%"

        if holdings:
            message += "\n\n📦 <b>보유 현황</b>"
            for symbol, qty in holdings.items():
                message += f"\n{symbol}: {qty:.8f}"

        message += f"\n\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M')}"

        return self.send_message(message)

    def send_error_alert(self, error_message: str, context: str = None) -> bool:
        """
        에러 알림 전송

        Args:
            error_message: 에러 메시지
            context: 에러 발생 상황
        """
        message = f"""
🚨 <b>에러 발생</b>

{error_message}"""

        if context:
            message += f"\n\n<b>상황:</b> {context}"

        message += f"\n\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        message += "\n\n즉시 확인이 필요합니다!"

        return self.send_message(message)

    def send_startup_message(self, mode: str, symbol: str) -> bool:
        """봇 시작 알림"""
        message = f"""
🤖 <b>coinet 봇 시작</b>

모드: {mode}
종목: {symbol}
시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

자동매매가 시작되었습니다.
"""
        return self.send_message(message)

    def send_shutdown_message(self, reason: str = "정상 종료") -> bool:
        """봇 종료 알림"""
        message = f"""
👋 <b>coinet 봇 종료</b>

이유: {reason}
시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        return self.send_message(message)

    def test_connection(self) -> bool:
        """연결 테스트"""
        return self.send_message("✅ 텔레그램 연결 테스트 성공!")


if __name__ == "__main__":
    # 테스트
    from dotenv import load_dotenv
    load_dotenv()

    notifier = TelegramNotifier()

    if notifier.enabled:
        # 연결 테스트
        notifier.test_connection()

        # 매수 알림 테스트
        notifier.send_trade_alert(
            action="BUY",
            symbol="KRW-BTC",
            price=50000000,
            quantity=0.001,
            amount=50000,
            reason="AI 분석: 상승 추세 감지",
        )
    else:
        print("텔레그램 설정이 필요합니다.")
        print("TELEGRAM_BOT_TOKEN과 TELEGRAM_CHAT_ID를 .env에 추가하세요.")
