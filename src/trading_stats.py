# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/trading_stats.py

"""
거래 통계 및 리스크 관리
- 일일 손실 한도
- 승률/손익비 추적
- 성과 기록
- P1-575: SHORT 운영 지표 추적
"""

import os
import json
from datetime import datetime, date, timedelta
from dataclasses import dataclass, asdict, field
from typing import List, Optional

from src.paths import get_db_path
from src.trading.pnl import compute_pnl, compute_pnl_pct  # X-08: 손익 계산 단일 진입점


@dataclass
class ShortStats:
    """P1-575: SHORT 엔진 일일 통계"""
    date: str = ""
    entry_count: int = 0
    exit_count: int = 0
    wins: int = 0
    losses: int = 0
    total_pnl: float = 0
    total_holding_minutes: float = 0  # 평균 홀딩 시간 계산용
    reconcile_clear_count: int = 0  # 정합성 clear 횟수
    sell_retry_count: int = 0  # SELL 재시도 횟수


@dataclass
class TradeRecord:
    """개별 거래 기록"""
    timestamp: str
    symbol: str
    action: str  # BUY, SELL
    entry_price: float
    exit_price: float = 0
    quantity: float = 0
    pnl: float = 0  # 손익 금액
    pnl_pct: float = 0  # 손익률
    exit_reason: str = ""  # ai_signal, stop_loss, trailing_stop


@dataclass
class DailyStats:
    """일일 통계"""
    date: str
    starting_balance: float
    ending_balance: float = 0
    total_pnl: float = 0
    total_pnl_pct: float = 0
    trade_count: int = 0
    wins: int = 0
    losses: int = 0
    trades: List[dict] = field(default_factory=list)


class TradingStats:
    """
    거래 통계 관리자

    기능:
    1. 일일 손실 한도 체크 (-3%)
    2. 거래 기록 저장
    3. 승률/손익비 계산
    """

    def __init__(
        self,
        daily_loss_limit: float = 0.03,  # 일일 손실 한도 3%
        data_file: str = None,
        initial_balance: float = None,
    ):
        self.daily_loss_limit = daily_loss_limit
        self.data_file = data_file or get_db_path("trading_stats.json")
        self.initial_balance = initial_balance or float(os.getenv("INITIAL_BALANCE", 500000))

        # 데이터 로드
        self.daily_stats: dict = {}  # date_str -> DailyStats
        self.all_trades: List[TradeRecord] = []
        # P1-575: SHORT 일일 통계
        self.short_daily_stats: dict = {}  # date_str -> ShortStats
        # CLEANUP-R02 A2/R-08: 미청산 매수원금 추적. **날짜 독립**이어야 한다.
        # 과거에는 daily_stats[날짜] 안에 있어서 자정을 넘기면 소실됐고,
        # record_trade가 fallback으로 원금을 재계산해 돈을 만들었다(+100,050원 재현).
        # 값 0은 **톰스톤** = "이미 정산됨, 더 복원하지 말 것".
        self.open_buy_costs: dict = {}  # symbol -> 미청산 원금(수수료 포함)
        self._load_data()

    def _load_data(self):
        """저장된 데이터 로드"""
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, 'r') as f:
                    data = json.load(f)

                    # 일일 통계 로드
                    for date_str, stats in data.get("daily_stats", {}).items():
                        self.daily_stats[date_str] = stats

                    # 전체 거래 로드
                    self.all_trades = [
                        TradeRecord(**t) for t in data.get("all_trades", [])
                    ]

                    # CLEANUP-R02 A2/R-08: open_buy_costs 로드 + 구버전 마이그레이션
                    #
                    # 🔴 주의: 과거 날짜의 잔재를 **값 그대로 살리면 안 된다.**
                    # 구버전은 open_buy_costs가 daily_stats[날짜] 안에 있어 자정을 넘기면
                    # 소실됐고, 그 날짜 dict에 화석처럼 남았다. 실측 결과 과거분 13건
                    # 약 902,864원이 남아 있었는데 전부 **이미 청산된** 포지션이다.
                    # 값을 살리면 다음 매도 때 재복원되어 없는 돈이 생긴다.
                    #   → 과거 날짜분은 **톰스톤(0)** 으로 가져온다 ("정산됨, 복원 금지")
                    #   → 오늘 날짜분만 값을 유지한다 (실제 미청산일 수 있음)
                    self.open_buy_costs = dict(data.get("open_buy_costs", {}))
                    _today = self._get_today()
                    _kept, _tombstoned = 0, 0
                    for _date, _ds in self.daily_stats.items():
                        _legacy = _ds.pop("open_buy_costs", None)
                        if not _legacy:
                            continue
                        for _sym, _amt in _legacy.items():
                            if _amt <= 0:
                                continue
                            if _date == _today:
                                self.open_buy_costs[_sym] = \
                                    max(0, self.open_buy_costs.get(_sym, 0)) + _amt
                                _kept += 1
                            else:
                                self.open_buy_costs.setdefault(_sym, 0.0)
                                _tombstoned += 1
                    if _kept or _tombstoned:
                        print(f"[TradingStats] open_buy_costs 마이그레이션 — "
                              f"당일분 {_kept}건 보존 / 과거분 {_tombstoned}건 톰스톤 처리")

                print(f"[TradingStats] {len(self.all_trades)}개 거래 기록 로드됨")
            except Exception as e:
                print(f"[TradingStats] 데이터 로드 실패: {e}")

    def _save_data(self):
        """데이터 저장"""
        try:
            os.makedirs(os.path.dirname(self.data_file), exist_ok=True)
            data = {
                "daily_stats": self.daily_stats,
                "all_trades": [asdict(t) for t in self.all_trades],
                # CLEANUP-R02 A2/R-08: 날짜 독립 추적
                "open_buy_costs": self.open_buy_costs,
            }
            with open(self.data_file, 'w') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[TradingStats] 데이터 저장 실패: {e}")

    def _get_today(self) -> str:
        """오늘 날짜 문자열"""
        return date.today().isoformat()

    def _get_previous_ending_balance(self) -> float:
        """전일 ending_balance 조회 (없으면 initial_balance 사용)"""
        if not self.daily_stats:
            return self.initial_balance

        today = self._get_today()
        prev_dates = sorted(
            [d for d in self.daily_stats.keys() if d < today],
            reverse=True
        )
        if prev_dates:
            prev = self.daily_stats[prev_dates[0]]
            eb = prev.get("ending_balance", 0)
            if eb > 0:
                return eb

        return self.initial_balance

    def _get_today_stats(self) -> dict:
        """오늘 통계 가져오기 (없으면 생성)"""
        today = self._get_today()

        if today not in self.daily_stats:
            starting = self._get_previous_ending_balance()
            self.daily_stats[today] = {
                "date": today,
                "starting_balance": starting,
                "ending_balance": starting,
                "total_pnl": 0,
                "total_pnl_pct": 0,
                "trade_count": 0,
                "wins": 0,
                "losses": 0,
                "trades": [],
                "trading_halted": False,
            }
            self._save_data()

        return self.daily_stats[today]

    def is_trading_allowed(self) -> tuple:
        """
        거래 허용 여부 체크

        Returns:
            (allowed: bool, reason: str)
        """
        stats = self._get_today_stats()

        # 이미 거래 중단 상태면
        if stats.get("trading_halted", False):
            return False, f"일일 손실 한도 초과로 거래 중단됨 (손실: {stats['total_pnl_pct']*100:.2f}%)"

        # 손실 한도 체크
        if stats["total_pnl_pct"] <= -self.daily_loss_limit:
            stats["trading_halted"] = True
            self._save_data()
            return False, f"일일 손실 한도 도달 ({stats['total_pnl_pct']*100:.2f}% <= -{self.daily_loss_limit*100:.0f}%)"

        return True, "거래 가능"

    def record_trade(
        self,
        symbol: str,
        entry_price: float,
        exit_price: float,
        quantity: float,
        exit_reason: str,
        sell_fee: float = 0,
        partial: bool = False,
        pnl: float = None,  # X-08: 호출부에서 1회 계산한 값. None이면 여기서 계산(하위호환)
    ):
        """
        거래 기록

        Args:
            symbol: 종목
            entry_price: 진입가
            exit_price: 청산가
            quantity: 수량
            exit_reason: 청산 이유
            sell_fee: 매도 수수료 (기본값 0, 하위호환)
            partial: fix/partial-tp-and-rule-gate: 부분 청산 여부.
                     True면 판매 수량 비례분만 open_buy_costs에서 복원하고
                     나머지 원금은 남겨둔다 (장부 과대 복원 방지).
        """
        # X-08 (2026-10-05): 손익은 **호출부에서 1회 계산해 넘긴다.**
        #
        # 왜: 같은 거래의 pnl을 장부·히스토리·state가 각자 계산하면 입력이 조금만
        #     달라도(특히 LIVE의 실제 수수료 vs 추정) 값이 어긋난다.
        #     계산 지점을 줄이는 것이 "여러 번 반영/누락"을 막는 근본 방법이다.
        # 하위호환: pnl이 없으면 여기서 계산한다. 단 실제 매도 수수료를 쓴다.
        if pnl is None:
            pnl = compute_pnl(entry_price, exit_price, quantity, sell_fee=sell_fee)
        cost = entry_price * quantity
        pnl_pct = (pnl / cost) if cost > 0 else 0

        # 거래 기록 생성
        trade = TradeRecord(
            timestamp=datetime.now().isoformat(),
            symbol=symbol,
            action="SELL",
            entry_price=entry_price,
            exit_price=exit_price,
            quantity=quantity,
            pnl=pnl,
            pnl_pct=pnl_pct,
            exit_reason=exit_reason,
        )

        self.all_trades.append(trade)

        # 오늘 통계 업데이트
        stats = self._get_today_stats()
        stats["trade_count"] += 1
        stats["total_pnl"] += pnl
        stats["total_pnl_pct"] = stats["total_pnl"] / stats["starting_balance"]
        # 매수 시 차감했던 원금(수수료 포함) 복원 + PnL 반영
        #
        # CLEANUP-R02 A2 (2026-10-03): 추적된 금액만 복원한다.
        # 과거에는 키가 없으면 `open_costs.pop(symbol, restore)`로 **원금을 재계산**해
        # 복원했다. reconcile이 이미 복원한 뒤라면 같은 돈을 두 번 복원하게 되어
        # 장부에 돈이 생겼다(실측 21일간 +22,287원 / 재현 +100,050원).
        #
        # 이제 open_buy_costs는 날짜 독립이고, 값 0은 "이미 정산됨"(톰스톤)이다.
        # 키가 아예 없는 경우만 레거시 포지션으로 보고 재계산을 허용한다.
        open_costs = self.open_buy_costs
        fee_rate = float(os.getenv("FEE_RATE", "0.0005"))
        restore = entry_price * quantity * (1 + fee_rate)  # 이번에 판 수량만큼의 원금(수수료 포함)

        tracked = open_costs.get(symbol)  # None=미추적(레거시) / 0=정산됨 / >0=추적중

        if partial:
            # 부분 청산: 판 수량 비례분만 복원하고 나머지는 남겨둔다
            if tracked is None:
                restored = restore  # 레거시 폴백
                print(f"[TradingStats][WARN] open_buy_costs 미추적 partial: {symbol} "
                      f"재계산 {restored:,.0f}원 복원 (마이그레이션 이전 포지션)")
            elif tracked <= 0:
                restored = 0.0      # 톰스톤 — 이미 정산됨
                print(f"[TradingStats] {symbol} 이미 정산됨(톰스톤) → 원금 복원 생략")
            else:
                restored = min(restore, tracked)
                remaining = tracked - restored
                open_costs[symbol] = remaining if remaining > 1e-6 else 0.0
            stats["ending_balance"] += restored + pnl
        else:
            if tracked is None:
                buy_cost = restore  # 레거시 폴백
                print(f"[TradingStats][WARN] open_buy_costs 미추적: {symbol} "
                      f"재계산 {buy_cost:,.0f}원 복원 (마이그레이션 이전 포지션)")
            else:
                buy_cost = max(0.0, tracked)   # 톰스톤(0)이면 0
                if tracked <= 0:
                    print(f"[TradingStats] {symbol} 이미 정산됨(톰스톤) → 원금 복원 생략")
            open_costs[symbol] = 0.0  # 전량 청산 → 톰스톤
            stats["ending_balance"] += buy_cost + pnl

        stats["trades"].append(asdict(trade))

        if pnl >= 0:
            stats["wins"] += 1
        else:
            stats["losses"] += 1

        self._save_data()

        # 2026-11-07: trades/ 기록 (섀도 모드 — 아직 아무도 읽지 않는다)
        # 여기 하나에 달면 호출부 3곳이 전부 따라온다. 장부 갱신 **뒤**에 달아
        # balance_after 가 정확하다.
        try:
            from src.records import write_trade
            write_trade(
                exchange="coin",
                side="SELL",
                symbol=symbol,
                price=exit_price,
                quantity=quantity,
                entry_price=entry_price,
                fee=sell_fee,
                reason=exit_reason,
                pnl=pnl,
                balance_after=stats.get("ending_balance"),
                dry_run=self._is_dry_run(),
                extra={"partial": bool(partial), "pnl_pct": pnl_pct},
            )
        except Exception as _e:
            print(f"[TradingStats][WARN] trades 기록 실패 (장부는 정상): {_e}")

        print(f"[TradingStats] 거래 기록: {symbol} {pnl:+,.0f}원 ({pnl_pct*100:+.2f}%)")
        print(f"[TradingStats] 오늘 누적: {stats['total_pnl']:+,.0f}원 ({stats['total_pnl_pct']*100:+.2f}%)")

    def restore_open_cost(self, symbol: str, fallback_amount: float = 0) -> float:
        """fix/ledger-reconcile: reconcile 경로(매도 없이 포지션만 제거)에서
        누락되는 open_buy_costs 복원.

        record_trade()(정상 매도)와 달리 reconcile clear는 매도 체결이 없으므로
        open_buy_costs에 남아있는 매수 원금이 영영 ending_balance에 복원되지
        않는 버그를 막기 위한 메서드.

        Args:
            symbol: 복원 대상 종목
            fallback_amount: open_buy_costs에 기록이 없을 때 사용할 복원액
                              (0이면 아무것도 하지 않음)

        Returns:
            float: 실제로 복원된 금액 (복원 없으면 0)
        """
        stats = self._get_today_stats()
        open_costs = self.open_buy_costs
        tracked = open_costs.get(symbol)  # None=미추적 / 0=이미 정산 / >0=추적중

        # CLEANUP-R02 A2: 이미 정산된(톰스톤) 심볼을 다시 복원하지 않는다.
        if tracked is not None and tracked <= 0:
            print(f"[TradingStats] reconcile 복원 생략: {symbol} 이미 정산됨(톰스톤)")
            return 0

        restore_amount = tracked if tracked else fallback_amount
        if restore_amount <= 0:
            return 0

        # 🔴 키를 지우지 않고 **톰스톤(0)** 을 남긴다.
        #    지우면 이후 record_trade가 "미추적"으로 보고 원금을 재계산해 이중 복원된다.
        open_costs[symbol] = 0.0
        stats["ending_balance"] += restore_amount
        self._save_data()
        print(f"[TradingStats] reconcile 복원: {symbol} +{restore_amount:,.0f}원 (톰스톤 기록)")
        return restore_amount

    @staticmethod
    def _is_dry_run() -> bool:
        """모드는 **지우는 것이 아니라 기록하는 것**이다 (단일 경로 원칙).

        장부는 모드에 따라 동작을 바꾸지 않는다 — 기록에 표시만 한다.
        """
        return os.getenv("DRY_RUN", "true").strip().lower() in ("true", "1", "yes")

    def record_buy(self, symbol: str, amount: float):
        """매수 기록 - 잔고에서 매수 금액 차감

        open_buy_costs는 symbol 키 기반 누적.
        DCA 매수 시 누적은 정상 (전량 매도 시 전체 복원).
        크로스 트랙 동일 심볼 매수는 LONG_SYMBOLS 가드로 방지됨.
        """
        stats = self._get_today_stats()
        stats["ending_balance"] -= amount
        # 미청산 매수 원금 추적 (매도 시 복원용) — CLEANUP-R02: 날짜 독립
        existing = self.open_buy_costs.get(symbol, 0)
        if existing > 0:
            print(f"[TradingStats][WARN] open_buy_costs 누적: {symbol} 기존={existing:,.0f} +{amount:,.0f} (DCA 정상 또는 크로스트랙 주의)")
        self.open_buy_costs[symbol] = max(0, existing) + amount  # 톰스톤(0) 위에 새로 쌓기
        self._save_data()
        print(f"[TradingStats] 매수 기록: {symbol} -{amount:,.0f}원 (잔고: {stats['ending_balance']:,.0f}원)")

    # ========================================
    # P1-575: SHORT 운영 지표 기록
    # ========================================
    def _get_short_today_stats(self) -> dict:
        """오늘의 SHORT 통계 가져오기 (없으면 생성)"""
        today = self._get_today()
        if today not in self.short_daily_stats:
            self.short_daily_stats[today] = {
                "date": today,
                "entry_count": 0,
                "exit_count": 0,
                "wins": 0,
                "losses": 0,
                "total_pnl": 0,
                "total_holding_minutes": 0,
                "reconcile_clear_count": 0,
                "sell_retry_count": 0,
            }
        return self.short_daily_stats[today]

    def record_short_entry(self):
        """SHORT 진입 기록"""
        stats = self._get_short_today_stats()
        stats["entry_count"] += 1
        self._save_data()

    def record_short_exit(self, pnl: float, holding_minutes: float):
        """SHORT 청산 기록"""
        stats = self._get_short_today_stats()
        stats["exit_count"] += 1
        stats["total_pnl"] += pnl
        stats["total_holding_minutes"] += holding_minutes
        if pnl >= 0:
            stats["wins"] += 1
        else:
            stats["losses"] += 1
        self._save_data()

    def record_short_reconcile_clear(self):
        """SHORT 정합성 clear 기록"""
        stats = self._get_short_today_stats()
        stats["reconcile_clear_count"] += 1
        self._save_data()

    def record_short_sell_retry(self):
        """SHORT SELL 재시도 기록"""
        stats = self._get_short_today_stats()
        stats["sell_retry_count"] += 1
        self._save_data()

    def get_short_daily_summary(self) -> dict:
        """SHORT 일일 요약"""
        stats = self._get_short_today_stats()
        avg_holding = 0
        if stats["exit_count"] > 0:
            avg_holding = stats["total_holding_minutes"] / stats["exit_count"]
        return {
            "date": stats["date"],
            "entry_count": stats["entry_count"],
            "exit_count": stats["exit_count"],
            "wins": stats["wins"],
            "losses": stats["losses"],
            "total_pnl": stats["total_pnl"],
            "avg_holding_minutes": avg_holding,
            "reconcile_clear_count": stats["reconcile_clear_count"],
            "sell_retry_count": stats["sell_retry_count"],
        }

    def get_daily_summary(self) -> dict:
        """오늘 요약"""
        stats = self._get_today_stats()

        win_rate = 0
        if stats["trade_count"] > 0:
            win_rate = stats["wins"] / stats["trade_count"]

        return {
            "date": stats["date"],
            "total_pnl": stats["total_pnl"],
            "total_pnl_pct": stats["total_pnl_pct"],
            "trade_count": stats["trade_count"],
            "wins": stats["wins"],
            "losses": stats["losses"],
            "win_rate": win_rate,
            "trading_halted": stats.get("trading_halted", False),
        }

    def get_overall_stats(self) -> dict:
        """전체 기간 통계"""
        if not self.all_trades:
            return {
                "total_trades": 0,
                "total_pnl": 0,
                "win_rate": 0,
                "avg_win": 0,
                "avg_loss": 0,
                "profit_factor": 0,
            }

        wins = [t for t in self.all_trades if t.pnl >= 0]
        losses = [t for t in self.all_trades if t.pnl < 0]

        total_pnl = sum(t.pnl for t in self.all_trades)
        win_rate = len(wins) / len(self.all_trades) if self.all_trades else 0

        avg_win = sum(t.pnl for t in wins) / len(wins) if wins else 0
        avg_loss = sum(t.pnl for t in losses) / len(losses) if losses else 0

        # Profit Factor = 총 수익 / 총 손실
        total_wins = sum(t.pnl for t in wins)
        total_losses = abs(sum(t.pnl for t in losses))
        profit_factor = total_wins / total_losses if total_losses > 0 else float('inf')

        return {
            "total_trades": len(self.all_trades),
            "total_pnl": total_pnl,
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": win_rate,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "profit_factor": profit_factor,
        }

    def print_daily_summary(self):
        """오늘 요약 출력 (P1-575: SHORT 섹션 포함)"""
        summary = self.get_daily_summary()
        short_summary = self.get_short_daily_summary()

        print(f"\n{'='*50}")
        print(f"📊 오늘의 거래 요약 ({summary['date']})")
        print(f"{'='*50}")
        print(f"  총 손익: {summary['total_pnl']:+,.0f}원 ({summary['total_pnl_pct']*100:+.2f}%)")
        print(f"  거래 횟수: {summary['trade_count']}회")
        print(f"  승/패: {summary['wins']}/{summary['losses']}")
        print(f"  승률: {summary['win_rate']*100:.1f}%")

        if summary['trading_halted']:
            print(f"  ⚠️ 거래 중단됨 (일일 손실 한도 초과)")

        # P1-575: SHORT 섹션
        print(f"\n[SHORT 엔진]")
        print(f"  진입/청산: {short_summary['entry_count']}/{short_summary['exit_count']}")
        print(f"  승/패: {short_summary['wins']}/{short_summary['losses']}")
        print(f"  누적 PnL: {short_summary['total_pnl']:+,.0f}원")
        if short_summary['exit_count'] > 0:
            print(f"  평균 홀딩: {short_summary['avg_holding_minutes']:.0f}분")
        # 운영 지표
        if short_summary['reconcile_clear_count'] > 0 or short_summary['sell_retry_count'] > 0:
            print(f"  [운영] 정합성clear={short_summary['reconcile_clear_count']} 재시도={short_summary['sell_retry_count']}")

        # 손실 한도까지 남은 금액
        remaining = (self.daily_loss_limit + summary['total_pnl_pct']) * 100
        print(f"  손실 한도까지: {remaining:.2f}%")
        print(f"{'='*50}\n")

    def print_overall_stats(self):
        """전체 통계 출력"""
        stats = self.get_overall_stats()

        print(f"\n{'='*50}")
        print(f"📈 전체 거래 통계")
        print(f"{'='*50}")
        print(f"  총 거래: {stats['total_trades']}회")
        print(f"  총 손익: {stats['total_pnl']:+,.0f}원")
        print(f"  승/패: {stats['wins']}/{stats['losses']}")
        print(f"  승률: {stats['win_rate']*100:.1f}%")
        print(f"  평균 수익: {stats['avg_win']:+,.0f}원")
        print(f"  평균 손실: {stats['avg_loss']:+,.0f}원")
        print(f"  Profit Factor: {stats['profit_factor']:.2f}")
        print(f"{'='*50}\n")

    def _get_period_stats(self, start_date: date, end_date: date) -> dict:
        """특정 기간 통계 계산"""
        # 해당 기간의 거래 필터링
        trades_in_period = [
            t for t in self.all_trades
            if start_date <= datetime.fromisoformat(t.timestamp).date() <= end_date
        ]

        if not trades_in_period:
            return {
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "total_trades": 0,
                "total_pnl": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0,
                "avg_win": 0,
                "avg_loss": 0,
                "profit_factor": 0,
            }

        wins = [t for t in trades_in_period if t.pnl >= 0]
        losses = [t for t in trades_in_period if t.pnl < 0]

        total_pnl = sum(t.pnl for t in trades_in_period)
        win_rate = len(wins) / len(trades_in_period)

        avg_win = sum(t.pnl for t in wins) / len(wins) if wins else 0
        avg_loss = sum(t.pnl for t in losses) / len(losses) if losses else 0

        total_wins = sum(t.pnl for t in wins)
        total_losses = abs(sum(t.pnl for t in losses))
        profit_factor = total_wins / total_losses if total_losses > 0 else float('inf')

        return {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "total_trades": len(trades_in_period),
            "total_pnl": total_pnl,
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": win_rate,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "profit_factor": profit_factor,
        }

    def get_weekly_stats(self) -> dict:
        """이번 주 통계 (월요일~오늘)"""
        today = date.today()
        monday = today - timedelta(days=today.weekday())
        return self._get_period_stats(monday, today)

    def get_monthly_stats(self) -> dict:
        """이번 달 통계"""
        today = date.today()
        first_day = today.replace(day=1)
        return self._get_period_stats(first_day, today)

    def get_yearly_stats(self) -> dict:
        """올해 통계"""
        today = date.today()
        first_day = today.replace(month=1, day=1)
        return self._get_period_stats(first_day, today)

    def get_all_period_stats(self) -> dict:
        """일/주/월/년 전체 통계"""
        return {
            "daily": self.get_daily_summary(),
            "weekly": self.get_weekly_stats(),
            "monthly": self.get_monthly_stats(),
            "yearly": self.get_yearly_stats(),
            "overall": self.get_overall_stats(),
        }

    def print_all_stats(self):
        """전체 기간별 통계 출력"""
        print(f"\n{'='*60}")
        print("📊 기간별 거래 통계")
        print(f"{'='*60}")

        # 일간
        daily = self.get_daily_summary()
        print(f"\n📅 오늘 ({daily['date']})")
        print(f"   거래: {daily['trade_count']}회 | 손익: {daily['total_pnl']:+,.0f}원 ({daily['total_pnl_pct']*100:+.2f}%)")
        print(f"   승률: {daily['win_rate']*100:.1f}% ({daily['wins']}/{daily['losses']})")

        # 주간
        weekly = self.get_weekly_stats()
        print(f"\n📅 이번 주 ({weekly['start_date']} ~ {weekly['end_date']})")
        print(f"   거래: {weekly['total_trades']}회 | 손익: {weekly['total_pnl']:+,.0f}원")
        print(f"   승률: {weekly['win_rate']*100:.1f}% ({weekly['wins']}/{weekly['losses']})")

        # 월간
        monthly = self.get_monthly_stats()
        print(f"\n📅 이번 달 ({monthly['start_date']} ~ {monthly['end_date']})")
        print(f"   거래: {monthly['total_trades']}회 | 손익: {monthly['total_pnl']:+,.0f}원")
        print(f"   승률: {monthly['win_rate']*100:.1f}% ({monthly['wins']}/{monthly['losses']})")

        # 연간
        yearly = self.get_yearly_stats()
        print(f"\n📅 올해 ({yearly['start_date']} ~ {yearly['end_date']})")
        print(f"   거래: {yearly['total_trades']}회 | 손익: {yearly['total_pnl']:+,.0f}원")
        print(f"   승률: {yearly['win_rate']*100:.1f}% ({yearly['wins']}/{yearly['losses']})")

        # 전체
        overall = self.get_overall_stats()
        print(f"\n📅 전체")
        print(f"   거래: {overall['total_trades']}회 | 손익: {overall['total_pnl']:+,.0f}원")
        print(f"   승률: {overall['win_rate']*100:.1f}% | PF: {overall['profit_factor']:.2f}")

        print(f"\n{'='*60}\n")


# 테스트
if __name__ == "__main__":
    stats = TradingStats(data_file="data/test_stats.json")

    # 거래 기록 테스트
    print("=== 거래 기록 테스트 ===")
    stats.record_trade("KRW-BTC", 100000000, 103000000, 0.005, "trailing_stop")  # +3%
    stats.record_trade("KRW-BTC", 100000000, 98000000, 0.005, "stop_loss")       # -2%

    stats.print_daily_summary()
    stats.print_overall_stats()

    # 거래 허용 체크
    allowed, reason = stats.is_trading_allowed()
    print(f"거래 허용: {allowed}, 이유: {reason}")
