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
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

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

        return {"errors": errors or None, "count": len(result), "positions": result}
    except Exception as e:
        return {"errors": {"general": str(e)}, "count": 0, "positions": []}
