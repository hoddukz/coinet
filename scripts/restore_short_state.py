# Tag: temp (즉시 삭제 가능 - SHORT state 복구 후 제거)
# Path: /Users/hodduk/Documents/git/coinet/scripts/restore_short_state.py
import json

state = {
    "version": 2,
    "symbol": "KRW-BTC",
    "entry_price": 129409000.0,
    "entry_time": "2026-01-27T06:29:47.772928",
    "quantity": 7.727e-05,
    "highest_price": 0.0,
    "trailing_active": False
}

with open("data/short_position_state.json", "w") as f:
    json.dump(state, f, indent=2)

print("restored:", json.dumps(state, indent=2))
