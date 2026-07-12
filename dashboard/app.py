# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/dashboard/app.py
"""
coinet 웹 대시보드 백엔드 (읽기 전용, DASHBOARD-V1-R01)

- 봇 코드와 완전히 분리된 별도 FastAPI 앱. archive 데이터는 절대 쓰지 않는다.
- DATA_DIR 환경변수(기본 "/data")로 데이터 루트를 지정한다.
- position_history.json 의 exit_reason 이 "closed_" 로 시작하는 레코드는
  2026-07-04 이전 버그로 인해 거래 1건당 2개씩 기록된 pnl=0 유령 레코드이므로
  모든 집계/목록에서 반드시 제외한다.
- 모든 엔드포인트는 파일 없음/파싱 실패 시에도 500 대신 빈 데이터 + error 필드를 반환한다.
- v1.1: /api/account 는 보유 종목 평가를 위해 Upbit 공개 시세 API를 stdlib urllib으로만
  조회한다 (신규 의존성 추가 금지). 조회 실패 시에도 500 없이 null 필드로 graceful 처리.
- v1.2: trading_stats.json 의 ending_balance(장부)에 봇 버그로 인한 드리프트가 누적되어
  있어 신뢰할 수 없음. /api/account 의 cash는 DASH_INITIAL_BALANCE + 실현손익 합계 -
  현재 보유 포지션 매입원가로 자체 계산(computed_cash)하고, 장부값은 ledger_balance /
  ledger_drift 필드로 병기해 드리프트를 감시한다.
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

UPBIT_TICKER_URL = "https://api.upbit.com/v1/ticker"
UPBIT_TIMEOUT_SEC = 3


def _parse_initial_balance() -> float:
    """DASH_INITIAL_BALANCE 환경변수를 float로 파싱한다. 실패 시 기본값 500000."""
    try:
        return float(os.getenv("DASH_INITIAL_BALANCE", "500000"))
    except (TypeError, ValueError):
        return 500000.0


DASH_INITIAL_BALANCE = _parse_initial_balance()

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))

POSITION_HISTORY_PATH = DATA_DIR / "db" / "position_history.json"
TRADING_STATS_PATH = DATA_DIR / "db" / "trading_stats.json"
SHORT_POSITIONS_PATH = DATA_DIR / "state" / "short_positions.json"
LONG_POSITIONS_PATH = DATA_DIR / "state" / "long_positions.json"
SHORT_GUARDRAIL_PATH = DATA_DIR / "state" / "short_guardrail_state.json"

KST = timezone(timedelta(hours=9))

app = FastAPI(title="coinet-dashboard")


# ============================================
# 공통 유틸
# ============================================

def _load_json(path: Path) -> tuple[Any, Optional[str]]:
    """JSON 파일을 안전하게 읽는다. 실패 시 (None, 에러메시지) 반환."""
    try:
        if not path.exists():
            return None, f"file_not_found: {path}"
        with path.open("r", encoding="utf-8") as f:
            return json.load(f), None
    except Exception as e:
        return None, f"parse_error: {path.name}: {e}"


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    """ISO 문자열을 naive KST datetime으로 변환한다."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            dt = dt.astimezone(KST).replace(tzinfo=None)
        return dt
    except Exception:
        return None


def _now_kst() -> datetime:
    return datetime.now(KST).replace(tzinfo=None)


def _load_all_positions() -> tuple[list, Optional[dict]]:
    """
    short_positions.json / long_positions.json 을 읽어 현재 보유 포지션 목록을 반환한다.
    반환: (positions, errors) — errors는 트랙별 로드 실패 메시지 dict (없으면 None)
    """
    result = []
    errors = {}

    for track, path in (("SHORT", SHORT_POSITIONS_PATH), ("LONG", LONG_POSITIONS_PATH)):
        data, err = _load_json(path)
        if err:
            errors[track] = err
            continue
        if not isinstance(data, dict):
            errors[track] = "invalid_position_data"
            continue
        positions = data.get("positions", [])
        for p in positions:
            if not isinstance(p, dict):
                continue
            result.append({
                "track": track,
                "symbol": p.get("symbol"),
                "status": p.get("status"),
                "entry_price": p.get("entry_price"),
                "quantity": p.get("quantity"),
                "entry_time": p.get("entry_time"),
                "entry_reason": p.get("entry_reason"),
                "allocation_pct": p.get("allocation_pct"),
                "highest_price": p.get("highest_price"),
            })

    return result, (errors or None)


def _fetch_upbit_prices(markets: list) -> tuple[dict, Optional[str]]:
    """
    Upbit 공개 시세 API를 1회 배치 조회한다 (stdlib urllib만 사용, 신규 의존성 금지).
    실패 시 ({}, 에러메시지) 반환 — 절대 예외를 상위로 전파하지 않는다.
    """
    if not markets:
        return {}, None
    try:
        query = urllib.parse.urlencode({"markets": ",".join(markets)})
        url = f"{UPBIT_TICKER_URL}?{query}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=UPBIT_TIMEOUT_SEC) as resp:
            body = resp.read().decode("utf-8")
        data = json.loads(body)
        prices = {}
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("market"):
                    prices[item["market"]] = item.get("trade_price")
        return prices, None
    except Exception as e:
        return {}, f"upbit_fetch_error: {e}"


def _load_trade_records() -> tuple[list, Optional[str]]:
    """
    position_history.json 을 읽어 유령 레코드(exit_reason startswith 'closed_')를
    제외한 실거래 레코드 목록을 반환한다.
    """
    data, err = _load_json(POSITION_HISTORY_PATH)
    if err:
        return [], err
    try:
        records = data.get("records", []) if isinstance(data, dict) else []
        clean = [
            r for r in records
            if isinstance(r, dict) and not str(r.get("exit_reason") or "").startswith("closed_")
        ]
        return clean, None
    except Exception as e:
        return [], f"records_error: {e}"


# ============================================
# 정적 페이지
# ============================================

@app.get("/")
def index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return JSONResponse({"error": "index.html not found"}, status_code=404)
    return FileResponse(index_path)


# ============================================
# API
# ============================================

@app.get("/api/summary")
def api_summary():
    try:
        records, err = _load_trade_records()
        now = _now_kst()
        today = now.date()
        week_ago = now - timedelta(days=7)

        def sum_pnl(recs):
            return round(sum(_safe_float(r.get("pnl")) for r in recs), 0)

        today_recs = []
        week_recs = []
        for r in records:
            dt = _parse_dt(r.get("exit_time"))
            if dt is None:
                continue
            if dt.date() == today:
                today_recs.append(r)
            if dt >= week_ago:
                week_recs.append(r)

        wins = sum(1 for r in records if _safe_float(r.get("pnl")) > 0)
        losses = sum(1 for r in records if _safe_float(r.get("pnl")) < 0)
        draws = sum(1 for r in records if _safe_float(r.get("pnl")) == 0)
        total = len(records)
        win_rate = round(wins / total * 100, 1) if total else 0.0

        guard_data, guard_err = _load_json(SHORT_GUARDRAIL_PATH)
        if guard_err or not isinstance(guard_data, dict):
            guardrail = {"error": guard_err or "invalid_guardrail_data"}
        else:
            cooldown_until = guard_data.get("sl_cooldown_until")
            cooldown_dt = _parse_dt(cooldown_until)
            guardrail = {
                "daily_pnl_today": (guard_data.get("daily_pnl") or {}).get(str(today), 0),
                "consecutive_sl": guard_data.get("consecutive_sl", 0),
                "sl_cooldown_until": cooldown_until,
                "cooldown_active": bool(cooldown_dt and cooldown_dt > now),
                "daily_trades_today": (guard_data.get("daily_trades") or {}).get(str(today), 0),
            }

        return {
            "error": err,
            "today_pnl": sum_pnl(today_recs),
            "today_trades": len(today_recs),
            "week_pnl": sum_pnl(week_recs),
            "week_trades": len(week_recs),
            "total_pnl": sum_pnl(records),
            "total_trades": total,
            "wins": wins,
            "draws": draws,
            "losses": losses,
            "win_rate": win_rate,
            "guardrail": guardrail,
        }
    except Exception as e:
        return {"error": f"summary_error: {e}", "today_pnl": 0, "week_pnl": 0, "total_pnl": 0,
                "total_trades": 0, "wins": 0, "draws": 0, "losses": 0, "win_rate": 0.0,
                "guardrail": {"error": str(e)}}


@app.get("/api/history")
def api_history(days: int = 30):
    try:
        records, err = _load_trade_records()
        now = _now_kst()
        cutoff = None if days <= 0 else now - timedelta(days=days)

        filtered = []
        for r in records:
            dt = _parse_dt(r.get("exit_time"))
            if cutoff is not None and (dt is None or dt < cutoff):
                continue
            filtered.append({
                "exit_time": r.get("exit_time"),
                "entry_time": r.get("entry_time"),
                "symbol": r.get("symbol"),
                "track": r.get("track"),
                "pnl": r.get("pnl"),
                "pnl_pct": r.get("pnl_pct"),
                "exit_reason": r.get("exit_reason"),
                "mfe_pct": r.get("mfe_pct"),
            })

        filtered.sort(key=lambda r: r.get("exit_time") or "", reverse=True)
        return {"error": err, "days": days, "count": len(filtered), "trades": filtered}
    except Exception as e:
        return {"error": f"history_error: {e}", "days": days, "count": 0, "trades": []}


@app.get("/api/equity")
def api_equity(days: int = 30):
    try:
        records, err = _load_trade_records()
        now = _now_kst()
        cutoff = None if days <= 0 else now - timedelta(days=days)

        dated = []
        for r in records:
            dt = _parse_dt(r.get("exit_time"))
            if dt is None:
                continue
            if cutoff is not None and dt < cutoff:
                continue
            dated.append((dt, r))
        dated.sort(key=lambda x: x[0])

        points = []
        cumulative = 0.0
        for _, r in dated:
            cumulative += _safe_float(r.get("pnl"))
            points.append({
                "time": r.get("exit_time"),
                "pnl": r.get("pnl"),
                "cumulative_pnl": round(cumulative, 0),
            })

        return {"error": err, "days": days, "count": len(points), "points": points}
    except Exception as e:
        return {"error": f"equity_error: {e}", "days": days, "count": 0, "points": []}


@app.get("/api/positions")
def api_positions():
    try:
        result, errors = _load_all_positions()
        return {"errors": errors, "count": len(result), "positions": result}
    except Exception as e:
        return {"errors": {"general": str(e)}, "count": 0, "positions": []}


@app.get("/api/account")
def api_account():
    """
    v1.1: 계좌 현황 (현금 + 보유 종목 평가)
    v1.2: trading_stats.json ending_balance(장부)는 봇 버그로 드리프트가 누적되어
          신뢰할 수 없으므로, cash는 자체 계산(computed_cash)으로 대체한다.
          장부값은 ledger_balance / ledger_drift 필드로 병기(드리프트 감시용).
    - computed_cash = DASH_INITIAL_BALANCE + 실현손익 합계(유령 레코드 제외) - 보유 포지션 매입원가 합계
    - 보유 종목 평가: Upbit 공개 시세(urllib) 1회 배치 조회, 실패 시 null 필드로 graceful 처리
    """
    try:
        error_parts = []

        # --- 장부 잔고 (드리프트 감시용, 최신 일별 통계 ending_balance) ---
        stats_data, stats_err = _load_json(TRADING_STATS_PATH)
        ledger_balance = 0.0
        balance_date = None
        if stats_err:
            error_parts.append(f"ledger: {stats_err}")
        elif isinstance(stats_data, dict):
            daily_stats = stats_data.get("daily_stats", {})
            if isinstance(daily_stats, dict) and daily_stats:
                balance_date = sorted(daily_stats.keys())[-1]
                latest_entry = daily_stats.get(balance_date) or {}
                ledger_balance = round(_safe_float(latest_entry.get("ending_balance")), 0)
            else:
                error_parts.append("ledger: no_daily_stats")
        else:
            error_parts.append("ledger: invalid_trading_stats_data")

        # --- 보유 종목 평가 ---
        positions, pos_errors = _load_all_positions()
        if pos_errors:
            error_parts.append(f"positions: {pos_errors}")

        open_positions = [p for p in positions if _safe_float(p.get("quantity")) > 0]
        symbols = sorted({p["symbol"] for p in open_positions if p.get("symbol")})

        price_map: dict = {}
        if symbols:
            price_map, price_err = _fetch_upbit_prices(symbols)
            if price_err:
                error_parts.append(f"price: {price_err}")

        holdings = []
        holdings_value = 0.0
        invested_total = 0.0
        for p in open_positions:
            symbol = p.get("symbol")
            entry_price = _safe_float(p.get("entry_price"))
            quantity = _safe_float(p.get("quantity"))
            invested = round(entry_price * quantity, 0)
            invested_total += invested

            current_price = price_map.get(symbol)
            if current_price is not None:
                current_price = _safe_float(current_price)
                eval_value = round(current_price * quantity, 0)
                pnl = round(eval_value - invested, 0)
                pnl_pct = round(pnl / invested * 100, 2) if invested else None
            else:
                current_price = None
                eval_value = None
                pnl = None
                pnl_pct = None

            holdings.append({
                "track": p.get("track"),
                "symbol": symbol,
                "quantity": quantity,
                "entry_price": entry_price,
                "invested": invested,
                "current_price": current_price,
                "eval_value": eval_value,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "status": p.get("status"),
            })

            # 시세 조회 실패 시에도 총자산이 크게 왜곡되지 않도록 매입가로 대체
            holdings_value += eval_value if eval_value is not None else invested

        holdings_value = round(holdings_value, 0)

        # --- v1.2: 자체 계산 현금 (장부 드리프트 무시) ---
        trade_records, trade_err = _load_trade_records()
        if trade_err:
            error_parts.append(f"pnl: {trade_err}")
        realized_pnl_total = round(sum(_safe_float(r.get("pnl")) for r in trade_records), 0)

        computed_cash = round(DASH_INITIAL_BALANCE + realized_pnl_total - invested_total, 0)
        ledger_drift = round(ledger_balance - computed_cash, 0)
        total_asset = round(computed_cash + holdings_value, 0)

        return {
            "error": "; ".join(error_parts) if error_parts else None,
            "cash": computed_cash,
            "ledger_balance": ledger_balance,
            "ledger_drift": ledger_drift,
            "holdings_value": holdings_value,
            "total_asset": total_asset,
            "holdings": holdings,
            "balance_date": balance_date,
        }
    except Exception as e:
        return {
            "error": f"account_error: {e}",
            "cash": 0,
            "ledger_balance": 0,
            "ledger_drift": 0,
            "holdings_value": 0,
            "total_asset": 0,
            "holdings": [],
            "balance_date": None,
        }
