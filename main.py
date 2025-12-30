#!/usr/bin/env python3
"""
coinet 자동매매 봇

실행 방법:
    python main.py                    # 1회 실행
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
from datetime import datetime, timedelta

from dotenv import load_dotenv

# 경로 설정
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.ai import get_ai_provider, TradingDecision
from src.ai.base_provider import Action
from src.market_analyzer import MarketAnalyzer
from src.trader import Trader
from src.database import Database
from src.utils.telegram_bot import TelegramNotifier
from src.utils.logger import get_logger
from src.position_manager import PositionManager, ExitReason
from src.trading_stats import TradingStats
from src.coin_scanner import CoinScanner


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
):
    """
    매매 사이클 1회 실행

    1. 일일 손실 한도 체크
    2. 손절 체크 (포지션 있을 경우)
    3. 시장 데이터 수집
    4. AI 분석 요청
    5. 매매 결정 실행
    """

    # 로거 초기화
    logger = get_logger()
    mode = "DRY RUN" if dry_run else "LIVE"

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

    # 일일 손실 한도 체크
    trading_allowed, halt_reason = trading_stats.is_trading_allowed()
    if not trading_allowed:
        print(f"🚫 거래 중단: {halt_reason}")
        trading_stats.print_daily_summary()

        if notifier and "손실 한도" in halt_reason:
            notifier.send_message(
                f"🚫 <b>거래 중단</b>\n\n"
                f"{halt_reason}\n\n"
                f"내일까지 거래가 중단됩니다."
            )

        logger.log_cycle_end("거래 중단 - 일일 손실 한도")
        return

    # 2. 현재 상태 확인
    balance = trader.get_balance()
    holdings = trader.get_holdings()
    position = trader.get_position(symbol)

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

    # 3. 시장 데이터 수집 및 분석
    print("📊 시장 데이터 분석 중...")
    try:
        context = analyzer.get_market_context(
            balance=balance,
            holdings=holdings,
            include_news=False,  # 뉴스는 나중에 추가
        )
    except Exception as e:
        print(f"❌ 시장 데이터 수집 실패: {e}")
        logger.log_error("시장 데이터 수집", e)
        return

    # 지표 요약
    indicators = context.indicators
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

    # 4. AI 분석 요청
    print(f"🧠 {ai.name} 분석 요청 중...")
    try:
        decision: TradingDecision = ai.analyze(context)
    except Exception as e:
        print(f"❌ AI 분석 실패: {e}")
        logger.log_error("AI 분석", e)
        return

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
    print(f"  이유: {decision.reason}")
    if decision.analysis and isinstance(decision.analysis, str):
        print(f"\n  [상세 분석]\n  {decision.analysis[:500]}...")
    print("-" * 60 + "\n")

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
            if notifier:
                notifier.send_message(
                    f"📰 <b>뉴스 필터 발동</b>\n\n"
                    f"AI 매수 신호가 발생했으나 뉴스 필터에 의해 차단되었습니다.\n"
                    f"이유: {news_result.reason}"
                )
            return

        # 매수 금액 결정
        amount = decision.amount
        if not amount:
            # 기본: 잔고의 50%
            amount = balance * 0.5

        # 최소 금액 체크
        if amount < 10000:
            print(f"⏸️ 매수 금액 부족: {amount:,.0f}원 < 10,000원")
            return

        print(f"🟢 매수 실행: {amount:,.0f}원")
        result = trader.execute_buy(symbol, amount)

        if result.success:
            print(f"✅ 매수 완료: {result.quantity:.8f} @ {result.price:,.0f}원")

            # 포지션 기록 (손절 추적용)
            position_manager.open_position(symbol, result.price, result.quantity)
            position_manager.print_status(symbol, result.price)

            logger.log_trade_execution("BUY", symbol, result.price, result.quantity, amount, True)
            # 텔레그램 알림
            if notifier:
                notifier.send_trade_alert(
                    action="BUY",
                    symbol=symbol,
                    price=result.price,
                    quantity=result.quantity,
                    amount=amount,
                    reason=decision.reason,
                )
        else:
            print(f"❌ 매수 실패: {result.message}")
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
        print("⏸️ 관망 (HOLD) - 거래 없음")

    logger.log_cycle_end()
    print("\n✅ 사이클 완료")

    # 오늘 거래 요약 출력
    trading_stats.print_daily_summary()


def main():
    """메인 함수"""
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

    args = parser.parse_args()

    # Dry Run 설정
    if args.live:
        dry_run = False
        print("\n⚠️  경고: 실거래 모드로 실행됩니다!")
        print("⚠️  실제 돈이 거래됩니다. 계속하시겠습니까? (y/N)")
        confirm = input().strip().lower()
        if confirm != 'y':
            print("취소됨.")
            return
    elif args.dry_run:
        dry_run = True
    else:
        # 환경변수에서 읽기 (기본: True)
        dry_run_env = os.getenv("DRY_RUN", "true").lower()
        dry_run = dry_run_env in ("true", "1", "yes")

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

    # 데일리 리포트 발송 여부 추적
    last_daily_report_date = None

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
                notifier.send_message(
                    f"🔍 <b>코인 스캔 완료</b>\n\n"
                    f"BUY 신호: {', '.join(c.name for c in buy_candidates[:3])}\n"
                    f"선택: <b>{best.name}</b> (점수: {best.total_score:.1f})"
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
        """자정에 데일리 리포트 자동 발송"""
        nonlocal last_daily_report_date
        now = datetime.now()

        # 00:00 ~ 00:30 사이에만 체크
        if now.hour == 0 and now.minute < 30:
            today = now.date()

            # 오늘 이미 발송했으면 스킵
            if last_daily_report_date == today:
                return

            # 어제 통계 가져오기
            yesterday = (now - timedelta(days=1)).date().isoformat()
            if yesterday in trading_stats.daily_stats:
                stats = trading_stats.daily_stats[yesterday]

                # 텔레그램 발송
                notifier.send_daily_report(
                    total_value=stats.get("ending_balance", 500000),
                    daily_pnl=stats.get("total_pnl", 0),
                    daily_pnl_pct=stats.get("total_pnl_pct", 0) * 100,
                    trade_count=stats.get("trade_count", 0),
                    wins=stats.get("wins", 0),
                    losses=stats.get("losses", 0),
                )
                print(f"📊 데일리 리포트 발송 완료 ({yesterday})")

            last_daily_report_date = today

    if args.loop:
        # 반복 실행 모드
        print(f"🔄 반복 실행 모드 ({args.interval}분 간격)")
        if args.multi:
            print(f"🔍 멀티 코인 모드: 상위 {args.scan_count}개 스캔, 최소 점수 {args.min_score}")
        print("중지하려면 Ctrl+C를 누르세요.\n")

        # 시작 알림
        mode = "DRY RUN" if dry_run else "실거래"
        symbol_info = f"{args.symbol} (멀티 코인 모드)" if args.multi else args.symbol
        notifier.send_startup_message(mode, symbol_info)

        while True:
            try:
                # 데일리 리포트 자동 발송 체크
                send_daily_report_if_needed()

                # 멀티 코인 모드: 스캔 후 최적 코인 선택
                if args.multi and coin_scanner:
                    trading_symbol = scan_and_select_coin()
                else:
                    trading_symbol = args.symbol

                run_trading_cycle(
                    symbol=trading_symbol,
                    ai_provider_name=args.ai,
                    dry_run=dry_run,
                    notifier=notifier,
                    position_manager=position_manager,
                    trading_stats=trading_stats,
                )
                print(f"⏰ 다음 실행: {args.interval}분 후")
                time.sleep(args.interval * 60)
            except KeyboardInterrupt:
                print("\n\n👋 종료됩니다.")
                notifier.send_shutdown_message("사용자 중지 (Ctrl+C)")
                break
            except Exception as e:
                print(f"\n❌ 오류 발생: {e}")
                notifier.send_error_alert(str(e), "메인 루프")
                print(f"⏰ {args.interval}분 후 재시도...")
                time.sleep(args.interval * 60)
    else:
        # 1회 실행
        # 멀티 코인 모드: 스캔 후 최적 코인 선택
        if args.multi and coin_scanner:
            trading_symbol = scan_and_select_coin()
        else:
            trading_symbol = args.symbol

        run_trading_cycle(
            symbol=trading_symbol,
            ai_provider_name=args.ai,
            dry_run=dry_run,
            notifier=notifier,
            position_manager=position_manager,
            trading_stats=trading_stats,
        )


if __name__ == "__main__":
    main()
