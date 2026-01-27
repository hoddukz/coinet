# Tag: temp (즉시 삭제 가능 - 일일 손실 한도 오기록 수정 후 제거)
# Path: /Users/hodduk/Documents/git/coinet/scripts/fix_daily_stats.py
import json

with open("data/trading_stats.json") as f:
    data = json.load(f)

today = "2026-01-27"
s = data.get("daily_stats", {}).get(today)
if not s:
    print("오늘자 stats 없음")
else:
    print("=== 수정 전 ===")
    print("total_pnl:", s.get("total_pnl"))
    print("total_pnl_pct:", s.get("total_pnl_pct"))
    print("trading_halted:", s.get("trading_halted"))
    print("trades:", json.dumps(s.get("trades", []), indent=2, ensure_ascii=False))

    # 잘못된 ETH 거래 제거
    original_count = len(s.get("trades", []))
    s["trades"] = [t for t in s.get("trades", []) if t.get("symbol") != "KRW-ETH"]
    removed = original_count - len(s["trades"])

    # PnL 재계산
    total_pnl = sum(t.get("pnl", 0) for t in s["trades"])
    total_pnl_pct = sum(t.get("pnl_pct", 0) for t in s["trades"])
    s["total_pnl"] = total_pnl
    s["total_pnl_pct"] = total_pnl_pct
    s["trade_count"] = len(s["trades"])
    s["wins"] = sum(1 for t in s["trades"] if t.get("pnl", 0) > 0)
    s["losses"] = sum(1 for t in s["trades"] if t.get("pnl", 0) < 0)
    s["trading_halted"] = False

    with open("data/trading_stats.json", "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print("\n=== 수정 후 ===")
    print(f"제거된 ETH 거래: {removed}건")
    print("total_pnl:", s["total_pnl"])
    print("total_pnl_pct:", s["total_pnl_pct"])
    print("trading_halted:", s["trading_halted"])
