# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/src/utils/telegram_bot.py

"""
텔레그램 알림 모듈
- 매매 알림
- 데일리 리포트
- 에러 알림

P1-531: HTML 파싱 오류 방지를 위해 plain text 모드 사용
"""

import os
import requests
from datetime import datetime
from typing import Optional


# P1-531: 텔레그램 메시지 최대 길이
TELEGRAM_MAX_LENGTH = 4096


class TelegramNotifier:
    """
    텔레그램 알림 발송

    환경변수:
        TELEGRAM_BOT_TOKEN: 봇 API 토큰
        TELEGRAM_CHAT_ID: 받을 사람의 Chat ID (쉼표로 여러 명 가능)
    """

    def __init__(self, bot_token: str = None, chat_ids: str = None):
        # P1-560: TEST_NO_TELEGRAM 플래그 체크
        self.test_disabled = os.getenv("TEST_NO_TELEGRAM", "").lower() in ("1", "true", "yes")
        if self.test_disabled:
            print("[Telegram] disabled by TEST_NO_TELEGRAM")
            self.enabled = False
            self.bot_token = None
            self.chat_ids = []
            return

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

    def _truncate_message(self, message: str) -> str:
        """
        P1-531: 메시지 길이 제한 (4096자)
        초과 시 안전하게 절단하고 (truncated) 표시
        """
        if len(message) <= TELEGRAM_MAX_LENGTH:
            return message

        truncated_suffix = "\n\n... (truncated)"
        max_content_length = TELEGRAM_MAX_LENGTH - len(truncated_suffix)
        return message[:max_content_length] + truncated_suffix

    def send_message(self, message: str, parse_mode: str = None) -> bool:
        """
        메시지 전송 (모든 등록된 사용자에게)

        P1-531: parse_mode 기본값을 None(plain text)으로 변경
        - HTML 파싱 오류 원천 제거
        - 어떤 문자가 포함되어도 전송 실패하지 않음

        Args:
            message: 전송할 메시지
            parse_mode: None(기본), HTML, Markdown (권장: None)

        Returns:
            성공 여부 (하나라도 성공하면 True)
        """
        if not self.enabled:
            print(f"[Telegram 비활성화] {message[:50]}...")
            return False

        # P1-531: 길이 제한 적용
        message = self._truncate_message(message)

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        success_count = 0

        for chat_id in self.chat_ids:
            payload = {
                "chat_id": chat_id,
                "text": message,
            }
            # P1-531: parse_mode가 명시적으로 지정된 경우에만 추가
            if parse_mode:
                payload["parse_mode"] = parse_mode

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

        # P1-531: HTML 태그 제거, 대괄호로 강조
        message = f"""
{emoji} [{action_text} 알림]

[종목] {symbol}
[가격] {price:,.0f}원"""

        if quantity:
            message += f"\n[수량] {quantity:.8f}"

        if amount:
            message += f"\n[금액] {amount:,.0f}원"

        if reason:
            message += f"\n[이유] {reason}"

        if pnl is not None:
            pnl_emoji = "📈" if pnl >= 0 else "📉"
            message += f"\n\n{pnl_emoji} [손익] {pnl:+,.0f}원 ({pnl_pct:+.2f}%)"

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

        # P1-531: HTML 태그 제거, 대괄호로 강조
        message = f"""
📊 [일일 리포트]
━━━━━━━━━━━━━━━━━━

💰 [자산 현황]
총 자산: {total_value:,.0f}원
{pnl_emoji} 일일 손익: {daily_pnl:+,.0f}원 ({daily_pnl_pct:+.2f}%)

📈 [거래 현황]
오늘 거래: {trade_count}회
승/패: {wins}/{losses}"""

        if mdd is not None:
            message += f"\n\n🛡️ [리스크]\nMDD: {mdd:.2f}%"

        if holdings:
            message += "\n\n📦 [보유 현황]"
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
        # P1-531: HTML 태그 제거, 대괄호로 강조
        message = f"""
🚨 [에러 발생]

{error_message}"""

        if context:
            message += f"\n\n[상황] {context}"

        message += f"\n\n⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        message += "\n\n즉시 확인이 필요합니다!"

        return self.send_message(message)

    def send_startup_message(self, mode: str, symbol: str) -> bool:
        """봇 시작 알림"""
        # P1-531: HTML 태그 제거, 대괄호로 강조
        message = f"""
🤖 [coinet 봇 시작]

모드: {mode}
종목: {symbol}
시간: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

자동매매가 시작되었습니다.
"""
        return self.send_message(message)

    def send_shutdown_message(self, reason: str = "정상 종료") -> bool:
        """봇 종료 알림"""
        # P1-531: HTML 태그 제거, 대괄호로 강조
        message = f"""
👋 [coinet 봇 종료]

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
