# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/cycle/symbol_selector.py
"""
SHORT 스캐너 기반 거래 심볼 선택

main.py에서 분리됨 (Task 2-C-2).
"""

import os
from typing import Dict, Tuple

from src.short_symbol_scanner import ShortSymbolScanner, ScanResult
from src.position_manager import PositionManager
from src.strategies.short_track import ShortEngine
from src.state import short_scan_state

# 배치 AI용: 스캐너 후보 심볼 임시 저장
_last_scan_top_candidates: list = []


def select_trading_symbol(
    scanner: ShortSymbolScanner,
    fallback_symbol: str = "KRW-BTC",
    position_manager: PositionManager = None,
    short_engine: ShortEngine = None,
    holdings: Dict[str, float] = None,
) -> Tuple[str, str, int]:
    """
    P1-540-R01 + P1-541 + P1-545 + P1-546 + P1-563 + P1-605: SHORT 스캐너 결과에서 트레이딩 심볼 선택 + Stickiness

    Args:
        scanner: ShortSymbolScanner 인스턴스
        fallback_symbol: 스캐너 비활성화 또는 결과 없을 때 사용할 기본 심볼
        position_manager: 포지션 매니저 (포지션 보유 시 심볼 교체 차단용)
        short_engine: SHORT 엔진 (P1-563: 포지션 보유 시 심볼 락)
        holdings: 현재 보유 잔고 dict (P1-605: orphan 감지용)

    Returns:
        tuple: (selected_symbol, source, candidates_count)
        - selected_symbol: 선택된 심볼
        - source: "scanner" | "priority" | "fallback" | "sticky_hold" | "position_lock" | "orphan_priority"
        - candidates_count: 후보 심볼 수
    """
    global _last_scan_top_candidates

    # P1-605: 미관리 포지션(orphan) 우선 선택
    if holdings and short_engine and short_engine.enabled:
        # LONG 심볼 제외
        long_symbols_str = os.getenv("LONG_SYMBOLS", "KRW-BTC")
        long_symbols = {s.strip() for s in long_symbols_str.split(",") if s.strip()}

        # SHORT state에서 관리 중인 심볼 확인
        managed_symbols = set()
        pos = short_engine.get_position()
        if pos and pos.symbol:
            managed_symbols.add(pos.symbol)

        # orphan 감지: 잔고 있으나 LONG도 SHORT state도 아닌 심볼
        for symbol, qty in holdings.items():
            if symbol in long_symbols:
                continue
            if symbol in managed_symbols:
                continue
            # dust 필터: MIN_POSITION_VALUE(5000원) 이하 무시 - 현재가 조회 생략, qty만 확인
            # (실제 가치는 run_trading_cycle에서 평가하므로 여기선 존재 여부만 체크)
            if qty <= 0:
                continue
            print(f"[SHORT_SCAN] decision=ORPHAN_PRIORITY symbol={symbol} reason=unmanaged_holding qty={qty:.8f}")
            return symbol, "orphan_priority", 0

    # P1-563 + P1-573: SHORT 엔진 스위치 차단 (최우선)
    if short_engine and short_engine.enabled:
        should_block, block_reason = short_engine.should_block_switch()
        if should_block:
            pos = short_engine.get_position()
            locked_symbol = pos.symbol if pos else fallback_symbol
            print(f"[SHORT_SCAN] decision=LOCK symbol={locked_symbol} reason={block_reason}")
            print(f"[SHORT_SCAN] selected={locked_symbol} source=position_lock candidates=0")
            _print_scan_summary(locked_symbol, "position_lock", block_reason, True, 0)
            return locked_symbol, "position_lock", 0
    # 스캐너 비활성화 시 fallback (로그 없음)
    if not scanner.enabled:
        return fallback_symbol, "fallback", 0

    # P1-545: Stickiness 환경변수 파싱
    sticky_minutes = short_scan_state.parse_sticky_minutes()
    switch_min_improvement = short_scan_state.parse_switch_min_improvement_pct()
    block_switch_when_position = short_scan_state.parse_block_switch_when_position()

    # P1-541: 설정 로그 출력
    print(f"[SHORT_SCAN] enabled=true top_n={scanner.top_n} lookback_h={scanner.lookback_hours}")

    # priority/exclude 로그 (길이 제한)
    priority_str = ",".join(scanner.priority_symbols) if scanner.priority_symbols else "(none)"
    exclude_str = ",".join(scanner.exclude_symbols[:5])
    if len(scanner.exclude_symbols) > 5:
        exclude_str += f"...(+{len(scanner.exclude_symbols)-5})"
    print(f"[SHORT_SCAN] priority={priority_str} exclude={exclude_str}")

    # 스캔 실행 (메타정보 포함)
    result: ScanResult = scanner.scan_with_meta()
    # 배치 AI용: 상위 3개 후보 저장
    _last_scan_top_candidates = [s.symbol for s in (result.scores[:3] if result.scores else [])]

    # 제외 건수 로그
    if result.excluded_count > 0:
        print(f"[SHORT_SCAN] excluded_count={result.excluded_count}")

    # P1-541 + P1-543: Top K 로그 (환경변수로 조절, 기본 5)
    log_topk = int(os.getenv("SHORT_SCAN_LOG_TOPK", "5"))
    if log_topk > 0:
        scores_count = len(result.scores) if result.scores else 0
        if scores_count == 0:
            print(f"[SHORT_SCAN] top{log_topk}: (no candidates after filter)")
        elif scores_count < log_topk:
            print(f"[SHORT_SCAN] top{log_topk}: (only {scores_count} candidates)")
            for i, score in enumerate(result.scores):
                prefix = "*" if score.is_priority else " "
                vol_b = score.volume_krw_24h / 1e9
                print(f"  {prefix}{i+1}) {score.symbol} score={score.total_score:.1f} vol={vol_b:.1f}B chg={score.volatility_24h:.2f}%")
        else:
            print(f"[SHORT_SCAN] top{log_topk}:")
            for i, score in enumerate(result.scores[:log_topk]):
                prefix = "*" if score.is_priority else " "
                vol_b = score.volume_krw_24h / 1e9
                print(f"  {prefix}{i+1}) {score.symbol} score={score.total_score:.1f} vol={vol_b:.1f}B chg={score.volatility_24h:.2f}%")

        # P1-543: selected가 topK에 없으면 WARN
        topk_symbols = [s.symbol for s in (result.scores[:log_topk] if result.scores else [])]
        if result.selected_symbol and result.selected_symbol not in topk_symbols:
            print(f"[SHORT_SCAN][WARN] selected not in top{log_topk} list: selected={result.selected_symbol}")

    # ========================================
    # P1-545: Stickiness 로직
    # ========================================
    current_state = short_scan_state.get_selected_info()
    scanner_symbol = result.selected_symbol  # 스캐너가 새로 선택한 심볼
    scanner_score = 0.0

    # 스캐너 선택 심볼의 점수 찾기
    for s in result.scores:
        if s.symbol == scanner_symbol:
            scanner_score = s.total_score
            break

    # fallback 케이스 - state가 있으면 기존 유지
    if result.source == "fallback":
        if current_state and current_state.symbol:
            # P1-547: decision 로그
            print(f"[SHORT_SCAN] decision=HOLD symbol={current_state.symbol} reason=no_candidates fallback")
            print(f"[SHORT_SCAN] selected={current_state.symbol} source=sticky_hold candidates=0")
            _print_scan_summary(current_state.symbol, "sticky_hold", "no_candidates", True, 0)  # P1-550
            return current_state.symbol, "sticky_hold", 0  # P1-546: source 정합성
        else:
            # P1-547: decision 로그
            print(f"[SHORT_SCAN] decision=HOLD symbol={result.selected_symbol} reason=no_candidates fallback (first)")
            print(f"[SHORT_SCAN] selected={result.selected_symbol} source=fallback candidates=0")
            # 첫 선택 시 state 저장
            short_scan_state.set_selected_symbol(
                symbol=result.selected_symbol,
                source="fallback",
                score=0.0,
                candidates=0,
            )
            _print_scan_summary(result.selected_symbol, "fallback", "no_candidates", False, 0)  # P1-550
            return result.selected_symbol, "fallback", 0

    # 유효한 심볼 목록
    valid_symbols = result.symbols if result.symbols else []

    # state가 없으면 첫 선택 (무조건 스캐너 결과 사용)
    if not current_state or not current_state.symbol:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=SWITCH from=(none) to={scanner_symbol} reason=first_selection")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "first_selection", False, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)

    # 기존 선택 심볼
    current_symbol = current_state.symbol
    current_score = current_state.score

    # P1-616: 포지션 없으면 항상 최고점수 선택 (sticky 무시)
    has_short_position = short_engine and short_engine.get_position() is not None
    if not has_short_position:
        # 저품질 체크 또는 더 나은 심볼이 있으면 전환
        if scanner_symbol != current_symbol:
            short_scan_state.set_selected_symbol(
                symbol=scanner_symbol,
                source=result.source,
                score=scanner_score,
                candidates=len(valid_symbols),
            )
            print(f"[SHORT_SCAN] decision=SWITCH from={current_symbol} to={scanner_symbol} reason=no_position_best_pick")
            _print_final_selection(result, scanner_symbol)
            _print_scan_summary(scanner_symbol, result.source, "no_position_best_pick", False, len(valid_symbols))
            return scanner_symbol, result.source, len(valid_symbols)
        else:
            # 같은 심볼이면 TTL 갱신
            short_scan_state.set_selected_symbol(
                symbol=scanner_symbol,
                source=result.source,
                score=scanner_score,
                candidates=len(valid_symbols),
            )
            print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=no_position_same_best")
            _print_final_selection(result, scanner_symbol)
            _print_scan_summary(scanner_symbol, result.source, "no_position_same_best", False, len(valid_symbols))
            return scanner_symbol, result.source, len(valid_symbols)

    # 조건 1: 포지션 보유 시 교체 차단
    if block_switch_when_position and position_manager:
        if position_manager.has_position(current_symbol):
            # P1-547: decision 로그
            print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=position_open block_switch_when_position=true")
            _print_final_selection_hold(current_symbol, "sticky_hold", len(valid_symbols))
            _print_scan_summary(current_symbol, "sticky_hold", "position_open", True, len(valid_symbols))  # P1-550
            return current_symbol, "sticky_hold", len(valid_symbols)  # P1-546: source 정합성

    # 조건 2: 기존 심볼이 유효성 상실 (후보 탈락)
    if current_symbol not in valid_symbols:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=SWITCH from={current_symbol} to={scanner_symbol} reason=invalid_candidate")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "invalid_candidate", False, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)

    # 조건 3: TTL 내인지 확인
    ttl_remaining = short_scan_state.get_ttl_remaining_minutes(sticky_minutes)
    if ttl_remaining is not None and ttl_remaining > 0:
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=sticky_active ttl={ttl_remaining:.0f}m")
        _print_final_selection_hold(current_symbol, "sticky_hold", len(valid_symbols))
        _print_scan_summary(current_symbol, "sticky_hold", "sticky_active", True, len(valid_symbols))  # P1-550
        return current_symbol, "sticky_hold", len(valid_symbols)  # P1-546: source 정합성

    # 조건 4: TTL 만료 후 - 새 심볼이 충분히 우수한지 확인
    # 동일 심볼이면 TTL 갱신
    if scanner_symbol == current_symbol:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=same_symbol ttl_renewed")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "same_symbol", True, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)

    # 새 심볼 점수 개선폭 확인
    threshold = current_score * (1 + switch_min_improvement)
    # P1-547: improvement_pct 계산
    improvement_pct = ((scanner_score - current_score) / current_score * 100) if current_score > 0 else 0
    improvement_pct_str = f"+{improvement_pct:.2f}" if improvement_pct >= 0 else f"{improvement_pct:.2f}"

    if scanner_score >= threshold:
        short_scan_state.set_selected_symbol(
            symbol=scanner_symbol,
            source=result.source,
            score=scanner_score,
            candidates=len(valid_symbols),
        )
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=SWITCH from={current_symbol} to={scanner_symbol} reason=improved score {improvement_pct_str}% (>{switch_min_improvement*100:.0f}%) sticky_expired")
        _print_final_selection(result, scanner_symbol)
        _print_scan_summary(scanner_symbol, result.source, "improved", False, len(valid_symbols))  # P1-550
        return scanner_symbol, result.source, len(valid_symbols)
    else:
        # 개선폭 부족 - 기존 유지 (TTL 갱신하지 않음)
        # P1-547: decision 로그
        print(f"[SHORT_SCAN] decision=HOLD symbol={current_symbol} reason=no_improvement score {improvement_pct_str}% (<{switch_min_improvement*100:.0f}%)")
        _print_final_selection_hold(current_symbol, "sticky_hold", len(valid_symbols))
        _print_scan_summary(current_symbol, "sticky_hold", "no_improvement", True, len(valid_symbols))  # P1-550
        return current_symbol, "sticky_hold", len(valid_symbols)  # P1-546: source 정합성


def _print_final_selection(result: ScanResult, symbol: str):
    """P1-541: 최종 선택 로그 출력 (스캐너 결과 기반)"""
    if result.source == "priority":
        print(f"[SHORT_SCAN] selected={symbol} source=priority priority_rank={result.priority_rank} candidates={len(result.symbols)}")
    else:
        print(f"[SHORT_SCAN] selected={symbol} source=scanner candidates={len(result.symbols)}")


def _print_scan_summary(selected: str, source: str, reason: str, sticky: bool, candidates: int):
    """P1-550: SHORT 스캐너 결과 요약 로그 (한 줄)"""
    sticky_str = "true" if sticky else "false"
    print(f"[SHORT_SCAN_SUMMARY] selected={selected} source={source} reason={reason} sticky={sticky_str} candidates={candidates}")


def _print_final_selection_hold(symbol: str, source: str, candidates: int):
    """P1-545: 최종 선택 로그 출력 (sticky_hold 케이스)"""
    print(f"[SHORT_SCAN] selected={symbol} source={source} candidates={candidates}")
