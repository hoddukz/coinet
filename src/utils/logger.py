# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/src/utils/logger.py

"""
로그 관리 모듈
- 파일 로그 저장
- 일별 로테이션
- 거래 결정/실행 로그
- P1-611: KST 타임존 지원
"""

import os
import logging
import time
from datetime import datetime, timezone, timedelta
from logging.handlers import TimedRotatingFileHandler
from typing import Optional

from src.paths import LOGS_DIR

# KST 타임존 (UTC+9)
KST = timezone(timedelta(hours=9))


class KSTFormatter(logging.Formatter):
    """P1-611: KST 타임존으로 로그 시간 포맷"""

    def formatTime(self, record, datefmt=None):
        # record.created는 Unix timestamp (UTC)
        ct = datetime.fromtimestamp(record.created, tz=KST)
        if datefmt:
            s = ct.strftime(datefmt)
        else:
            s = ct.strftime("%Y-%m-%d %H:%M:%S")
        return s


class TradingLogger:
    """
    거래 로그 관리

    로그 파일:
    - logs/trading_YYYY-MM-DD.log: 거래 로그
    - logs/error_YYYY-MM-DD.log: 에러 로그
    """

    def __init__(self, log_dir: str = None):
        self.log_dir = log_dir or LOGS_DIR
        os.makedirs(self.log_dir, exist_ok=True)

        # 거래 로거
        self.trading_logger = self._setup_logger(
            name="trading",
            filename="trading.log",
            level=logging.INFO,
        )

        # 에러 로거
        self.error_logger = self._setup_logger(
            name="error",
            filename="error.log",
            level=logging.ERROR,
        )

        # 디버그 로거
        self.debug_logger = self._setup_logger(
            name="debug",
            filename="debug.log",
            level=logging.DEBUG,
        )

    def _setup_logger(
        self,
        name: str,
        filename: str,
        level: int,
    ) -> logging.Logger:
        """로거 설정"""
        logger = logging.getLogger(name)
        logger.setLevel(level)

        # 기존 핸들러 제거
        logger.handlers = []

        # 파일 핸들러 (일별 로테이션)
        file_path = os.path.join(self.log_dir, filename)
        handler = TimedRotatingFileHandler(
            file_path,
            when="midnight",
            interval=1,
            backupCount=30,  # 30일 보관
            encoding="utf-8",
        )

        # 포맷 설정 (P1-611: KST 타임존 사용)
        formatter = KSTFormatter(
            "%(asctime)s | %(levelname)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

        return logger

    def log_cycle_start(self, symbol: str, mode: str):
        """사이클 시작 로그"""
        self.trading_logger.info(f"{'='*50}")
        self.trading_logger.info(f"사이클 시작 | 종목: {symbol} | 모드: {mode}")

    def log_market_data(
        self,
        symbol: str,
        price: float,
        rsi: float,
        trend: str,
        price_change_24h: float,
    ):
        """시장 데이터 로그"""
        self.trading_logger.info(
            f"시장 데이터 | {symbol} | "
            f"가격: {price:,.0f} | RSI: {rsi:.1f} | "
            f"추세: {trend} | 24h 변화: {price_change_24h*100:+.2f}%"
        )

    def log_ai_decision(
        self,
        ai_name: str,
        action: str,
        confidence: float,
        reason: str,
    ):
        """AI 판단 로그"""
        reason_str = str(reason)[:100] if reason else ""
        self.trading_logger.info(
            f"AI 판단 | {ai_name} | "
            f"액션: {action} | 확신도: {confidence:.0%} | "
            f"이유: {reason_str}"
        )

    def log_news_filter(
        self,
        should_block: bool,
        reason: str,
        news_count: int,
    ):
        """뉴스 필터 로그"""
        status = "차단" if should_block else "통과"
        self.trading_logger.info(
            f"뉴스 필터 | {status} | "
            f"뉴스 {news_count}건 | {reason}"
        )

    def log_trade_execution(
        self,
        action: str,
        symbol: str,
        price: float,
        quantity: float,
        amount: float,
        success: bool,
        message: str = "",
    ):
        """거래 실행 로그"""
        status = "성공" if success else "실패"
        self.trading_logger.info(
            f"거래 {status} | {action} | {symbol} | "
            f"가격: {price:,.0f} | 수량: {quantity:.8f} | "
            f"금액: {amount:,.0f} | {message}"
        )

    def log_balance(
        self,
        balance: float,
        holdings: dict,
    ):
        """잔고 로그"""
        holdings_str = ", ".join(
            f"{k}: {v:.8f}" for k, v in holdings.items() if v > 0
        ) or "없음"
        self.trading_logger.info(
            f"잔고 현황 | 원화: {balance:,.0f} | 보유: {holdings_str}"
        )

    def log_cycle_end(self, result: str = "완료"):
        """사이클 종료 로그"""
        self.trading_logger.info(f"사이클 종료 | {result}")
        self.trading_logger.info(f"{'='*50}")

    def log_error(self, context: str, error: Exception):
        """에러 로그 (실제 예외/장애용)"""
        import sys
        self.error_logger.error(f"{context} | {type(error).__name__}: {error}")
        # P1-514: 예외 컨텍스트가 있을 때만 traceback 출력 (NoneType: None 방지)
        exc_info = sys.exc_info()
        if exc_info[0] is not None:
            self.debug_logger.exception(f"{context} | 상세 정보")
        else:
            self.debug_logger.error(f"{context} | {type(error).__name__}: {error}")

    def log_critical(
        self,
        context: str,
        message: str,
        details: str = "",
        *,
        kind: str = "",
        severity: str = "MAJOR",
        exchange: str = "coin",
    ):
        """예외가 아닌 **중대 사건**을 `error.log`에 남긴다.

        ## 왜 필요한가 (2026-11-07)
        불변식 위반·장부 불일치·기록 스키마 누락은 **예외가 아니라 탐지된 조건**이다.
        `log_error()`는 `Exception` 객체를 요구해서 쓸 수 없었고, 그래서 이런 사건이
        전부 `print`로만 나가 `trading.log`(일 3만 자)에 섞여 있었다. 실측:

        ```
        [INVARIANT]           main.py:602,617,619      print
        [🔴 INCONSISTENT]      order_executor.py:225    print
        [POSITION_HISTORY][SCHEMA]                      print
        ```

        `error.log` 자체는 정상 작동한다 (10/19 Upbit 타임아웃 4건이 제대로 기록됨).
        **문제는 중대 사건이 그쪽으로 가지 않았다는 것이다.**

        `main.py:386,458`처럼 `Exception(reason)`으로 가짜 예외를 만들어 우회한
        곳이 있다 — 그런 편법을 없애는 것도 이 메서드의 목적이다.

        Args:
            context: 어디서 났는지 (예: "불변식 검사", "장부 대조")
            message: 무슨 일인지
            details: 추가 정보 (선택)
        """
        detail_str = f" | {details}" if details else ""
        self.error_logger.error(f"{context} | {message}{detail_str}")

        # 2026-11-07: ops/ 에도 남긴다 (archive/log/coin/ops/YYYY/MM.jsonl)
        #
        # error.log 와 역할이 다르다 — 중복이 아니다:
        #   error.log  사람이 읽는다. 30일 로테이션. 최근 것이 바로 보인다
        #   ops/       기계가 센다. 월별 영구. kind 별 집계·추이 조회가 된다
        # 연결점을 여기 하나로 둬서, 이 함수를 쓰는 모든 곳이 자동으로 따라온다.
        try:
            from src.records import write_ops
            write_ops(
                exchange=exchange,
                kind=kind or _infer_ops_kind(context),
                severity=severity,
                source=context,
                message=message,
                detail={"details": details} if details else None,
            )
        except Exception as _e:
            # 기록 실패가 거래를 막지 않는다
            print(f"[LOGGER][WARN] ops 기록 실패 (error.log 는 정상): {_e}")

    def log_policy_block(self, context: str, reason: str, details: str = ""):
        """정책 차단 로그 (INFO 레벨 - EntryGuard, INSUFFICIENT_KRW 등)"""
        detail_str = f" | {details}" if details else ""
        self.trading_logger.info(f"{context} | 차단: {reason}{detail_str}")

    def log_debug(self, message: str):
        """디버그 로그"""
        self.debug_logger.debug(message)

    def log_regime_change(
        self,
        old_regime: str,
        new_regime: str,
        volatility: float,
        config_summary: str = "",
    ):
        """
        Dynamic Regime: 레짐 변경 로그

        Args:
            old_regime: 이전 레짐
            new_regime: 새 레짐
            volatility: 현재 변동성 (%)
            config_summary: 적용된 설정 요약
        """
        self.trading_logger.info(
            f"[MARKET_CHANGE] Mode switched: {old_regime} → {new_regime} | "
            f"Volatility: {volatility:.2f}% | {config_summary}"
        )

    def log_entry_check(
        self,
        track: str,
        regime: str,
        rsi_limit: float,
        min_confidence: float,
        phase3c_enabled: bool,
    ):
        """
        Dynamic Regime: 진입 체크 로그

        Args:
            track: SHORT/LONG
            regime: 현재 레짐
            rsi_limit: RSI 임계값
            min_confidence: 최소 확신도
            phase3c_enabled: Phase3C 필터 활성화 여부
        """
        self.trading_logger.info(
            f"[{track}_ENTRY] Checking... | Mode: {regime} | "
            f"RSI Limit: {rsi_limit} | Min Conf: {min_confidence}% | "
            f"Phase3C: {'ON' if phase3c_enabled else 'OFF'}"
        )


def _infer_ops_kind(context: str) -> str:
    """`kind` 를 안 넘겼을 때 context 로 추론한다.

    ⚠️ 추론은 **보조**다. 새 호출부는 `kind=` 를 명시하는 것이 맞다.
    여기 목록은 2026-11-07에 **실제로 발생한 사건**만 담는다 — 상상해서 늘리지 않는다.
    """
    c = context or ""
    if "불변식" in c:
        return "INVARIANT_CHECK_FAILED" if "실패" in c else "INVARIANT_VIOLATION"
    if "장부" in c:
        return "LEDGER_MISMATCH"
    if "스키마" in c:
        return "SCHEMA_MISSING"
    if "정합성" in c:
        return "HALT"
    return "UNCLASSIFIED"


# 싱글톤 인스턴스
_logger_instance: Optional[TradingLogger] = None


def get_logger() -> TradingLogger:
    """로거 인스턴스 반환"""
    global _logger_instance
    if _logger_instance is None:
        _logger_instance = TradingLogger()
    return _logger_instance


# 테스트
if __name__ == "__main__":
    logger = get_logger()

    logger.log_cycle_start("KRW-BTC", "DRY RUN")
    logger.log_market_data("KRW-BTC", 50000000, 45.5, "UPTREND", 0.02)
    logger.log_ai_decision("Gemini", "BUY", 0.85, "상승 추세 감지됨")
    logger.log_news_filter(False, "관련 뉴스 없음", 0)
    logger.log_trade_execution(
        "BUY", "KRW-BTC", 50000000, 0.001, 50000, True
    )
    logger.log_balance(450000, {"KRW-BTC": 0.001})
    logger.log_cycle_end()

    print("로그 저장 완료! logs/ 디렉토리 확인")
