# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/coinet/src/error_reporter.py
"""
P1-507: 에러 발생 즉시 Error Report 저장

Exception 발생 시 즉시 파일로 저장하여 장애 순간의 컨텍스트를 보존한다.
저장 실패 시에도 원래 예외 흐름을 방해하지 않는다.

주의:
- 민감정보(API KEY, TOKEN 등)는 절대 기록하지 않음
- 화이트리스트 필드만 기록: mode, symbol, balance, holdings, price, decision_context, budget_context
"""

import os
import sys
import threading
import traceback
from datetime import datetime
from typing import Optional, Dict, Any

from src.config.paths import LOGS_DIR


# 환경변수로 오버라이드 가능 (기본: archive/logs/errors)
ERROR_REPORT_DIR = os.getenv("ERROR_REPORT_DIR", os.path.join(LOGS_DIR, "errors"))

# 컨텍스트 화이트리스트 (민감정보 방지)
SAFE_CONTEXT_KEYS = {
    "mode", "symbol", "name", "balance", "holdings", "current_price",
    "last_action", "decision_context", "budget_context", "thread_name",
}

# 동일 사이클 중복 저장 방지 플래그
_saved_this_cycle = False


def reset_cycle_flag():
    """사이클 시작 시 플래그 리셋 (main에서 호출)"""
    global _saved_this_cycle
    _saved_this_cycle = False


def save_error_report(
    exc_type: type,
    exc_value: BaseException,
    exc_tb,
    context: Optional[Dict[str, Any]] = None,
    force: bool = False,
) -> Optional[str]:
    """
    에러 리포트를 파일로 저장

    Args:
        exc_type: 예외 타입
        exc_value: 예외 인스턴스
        exc_tb: Traceback 객체
        context: 추가 컨텍스트 정보 (mode, symbol, decision 등)
        force: True면 중복 저장 방지 무시

    Returns:
        저장된 파일 경로 (실패 시 None)
    """
    global _saved_this_cycle

    # 중복 저장 방지 (같은 사이클에서 1회만)
    if _saved_this_cycle and not force:
        return None

    try:
        # 타임스탬프 및 경로 생성
        now = datetime.now()
        ts = now.strftime("%Y%m%d_%H%M%S")
        yyyymm = now.strftime("%Y%m")

        # 컨텍스트에서 NAME/SYMBOL 추출 (화이트리스트 필터링)
        name = os.getenv("NAME", "coinet")
        symbol = os.getenv("TRADING_SYMBOL", "KRW-BTC")
        if context:
            # 민감정보 방지: 화이트리스트만 사용
            context = {k: v for k, v in context.items() if k in SAFE_CONTEXT_KEYS}
            name = context.get("name", name)
            symbol = context.get("symbol", symbol)

        # 심볼 파일명 안전 처리 (KRW-BTC → KRW_BTC)
        symbol_safe = symbol.replace("-", "_")

        # 디렉토리 생성
        report_dir = os.path.join(ERROR_REPORT_DIR, yyyymm)
        os.makedirs(report_dir, exist_ok=True)

        # 파일명
        filename = f"error_{name}_{symbol_safe}_{ts}.log"
        filepath = os.path.join(report_dir, filename)

        # 리포트 내용 생성
        report_lines = []

        # 헤더
        report_lines.append("=" * 60)
        report_lines.append(f"🚨 ERROR REPORT")
        report_lines.append(f"  time: {now.strftime('%Y-%m-%d %H:%M:%S %z')}")
        report_lines.append(f"  container: {name}")
        report_lines.append(f"  symbol: {symbol}")

        if context:
            mode = context.get("mode", "UNKNOWN")
            report_lines.append(f"  mode: {mode}")
        report_lines.append("=" * 60)
        report_lines.append("")

        # 예외 정보
        report_lines.append("[1] Exception Info")
        report_lines.append("-" * 60)
        report_lines.append(f"  type: {exc_type.__name__}")
        report_lines.append(f"  message: {exc_value}")
        report_lines.append("")

        # Traceback 전문
        report_lines.append("[2] Traceback")
        report_lines.append("-" * 60)
        tb_lines = traceback.format_exception(exc_type, exc_value, exc_tb)
        report_lines.extend(line.rstrip() for line in tb_lines)
        report_lines.append("")

        # 컨텍스트 정보
        if context:
            report_lines.append("[3] Context")
            report_lines.append("-" * 60)

            # DecisionContext
            if "decision_context" in context:
                report_lines.append("[DecisionContext]")
                dc = context["decision_context"]
                for k, v in dc.items():
                    report_lines.append(f"  {k}={v}")
                report_lines.append("")

            # BudgetContext
            if "budget_context" in context:
                report_lines.append("[BudgetContext]")
                bc = context["budget_context"]
                for k, v in bc.items():
                    report_lines.append(f"  {k}={v}")
                report_lines.append("")

            # 기타 컨텍스트
            for key in ["last_action", "balance", "holdings", "current_price"]:
                if key in context:
                    report_lines.append(f"  {key}: {context[key]}")

        report_lines.append("")
        report_lines.append("=" * 60)
        report_lines.append("END OF ERROR REPORT")
        report_lines.append("=" * 60)

        # 파일 저장
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(report_lines))

        _saved_this_cycle = True
        print(f"[ErrorReport] saved: {filepath}")
        return filepath

    except Exception as save_err:
        # 저장 실패 시 stderr로 출력 (원래 예외 흐름 방해 안함)
        print(f"[ErrorReport] save failed: {save_err}", file=sys.stderr)
        return None


def install_excepthook(context_provider=None):
    """
    sys.excepthook + threading.excepthook 등록 (uncaught exception 자동 저장)

    Args:
        context_provider: 컨텍스트 정보를 반환하는 callable (선택)
    """
    original_excepthook = sys.excepthook

    def error_report_hook(exc_type, exc_value, exc_tb):
        # 컨텍스트 수집
        context = None
        if context_provider:
            try:
                context = context_provider()
            except Exception:
                pass

        # 에러 리포트 저장
        save_error_report(exc_type, exc_value, exc_tb, context=context, force=True)

        # 원래 excepthook 호출 (기본 출력)
        original_excepthook(exc_type, exc_value, exc_tb)

    sys.excepthook = error_report_hook
    print("[ErrorReport] sys.excepthook installed")

    # Python 3.8+: threading.excepthook 등록 (스레드 예외 캡처)
    if hasattr(threading, "excepthook"):
        original_threading_hook = threading.excepthook

        def thread_error_hook(args):
            # args: ExceptHookArgs(exc_type, exc_value, exc_traceback, thread)
            context = None
            if context_provider:
                try:
                    context = context_provider()
                except Exception:
                    pass

            # 스레드 정보 추가
            if context is None:
                context = {}
            context["thread_name"] = args.thread.name if args.thread else "Unknown"

            # 에러 리포트 저장
            save_error_report(args.exc_type, args.exc_value, args.exc_traceback, context=context, force=True)

            # 원래 hook 호출
            original_threading_hook(args)

        threading.excepthook = thread_error_hook
        print("[ErrorReport] threading.excepthook installed")
