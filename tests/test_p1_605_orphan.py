# Tag: testfile (삭제 가능 - P1-605 검증 후 제거 가능)
# Path: /Users/hodduk/Documents/git/coinet/tests/test_p1_605_orphan.py
"""
P1-605: SHORT 미관리 포지션(Orphan) 자동 감지 테스트
- main.py import 체인이 무겁기 때문에 orphan 감지 로직만 추출하여 단독 검증
"""
import os


def detect_orphan(holdings: dict, long_symbols_env: str, managed_symbol: str = None) -> tuple:
    """
    select_trading_symbol() 내부의 P1-605 orphan 감지 로직을 그대로 복제.
    반환: (orphan_symbol, found) or (None, False)
    """
    if not holdings:
        return None, False

    long_symbols = {s.strip() for s in long_symbols_env.split(",") if s.strip()}

    managed_symbols = set()
    if managed_symbol:
        managed_symbols.add(managed_symbol)

    for symbol, qty in holdings.items():
        if symbol in long_symbols:
            continue
        if symbol in managed_symbols:
            continue
        if qty <= 0:
            continue
        return symbol, True

    return None, False


# ──────────────────────────────────────────────
# Test cases
# ──────────────────────────────────────────────

def test_orphan_detected():
    """잔고에 ETH가 있지만 SHORT state에 없고 LONG도 아님 → orphan"""
    symbol, found = detect_orphan(
        holdings={"KRW-ETH": 0.00312},
        long_symbols_env="KRW-BTC",
        managed_symbol=None,
    )
    assert found, "orphan이 감지되어야 함"
    assert symbol == "KRW-ETH", f"Expected KRW-ETH, got {symbol}"
    print("  PASS")


def test_long_symbol_not_orphan():
    """LONG 심볼(KRW-BTC)은 orphan 아님"""
    symbol, found = detect_orphan(
        holdings={"KRW-BTC": 0.001},
        long_symbols_env="KRW-BTC",
        managed_symbol=None,
    )
    assert not found, "LONG 심볼은 orphan이 아니어야 함"
    print("  PASS")


def test_managed_symbol_not_orphan():
    """SHORT state에서 관리 중인 심볼은 orphan 아님"""
    symbol, found = detect_orphan(
        holdings={"KRW-ETH": 0.005},
        long_symbols_env="KRW-BTC",
        managed_symbol="KRW-ETH",
    )
    assert not found, "관리 중인 심볼은 orphan이 아니어야 함"
    print("  PASS")


def test_empty_holdings():
    """보유 잔고 없음 → orphan 없음"""
    symbol, found = detect_orphan(
        holdings={},
        long_symbols_env="KRW-BTC",
        managed_symbol=None,
    )
    assert not found, "빈 holdings에서 orphan 없어야 함"
    print("  PASS")


def test_zero_qty_not_orphan():
    """qty=0 인 잔고는 orphan 아님"""
    symbol, found = detect_orphan(
        holdings={"KRW-ETH": 0.0},
        long_symbols_env="KRW-BTC",
        managed_symbol=None,
    )
    assert not found, "qty=0은 orphan이 아니어야 함"
    print("  PASS")


def test_multiple_orphans_first_selected():
    """orphan이 여러 개면 첫 번째 선택 (dict 순서, Python 3.7+)"""
    symbol, found = detect_orphan(
        holdings={"KRW-ETH": 0.003, "KRW-XRP": 100.0},
        long_symbols_env="KRW-BTC",
        managed_symbol=None,
    )
    assert found, "orphan이 감지되어야 함"
    assert symbol == "KRW-ETH", f"Expected first orphan KRW-ETH, got {symbol}"
    print("  PASS")


def test_multi_long_symbols():
    """LONG_SYMBOLS가 여러 개일 때 모두 제외"""
    symbol, found = detect_orphan(
        holdings={"KRW-BTC": 0.001, "KRW-ETH": 0.5},
        long_symbols_env="KRW-BTC,KRW-ETH",
        managed_symbol=None,
    )
    assert not found, "LONG 심볼 2개 모두 제외되어야 함"
    print("  PASS")


def test_mixed_long_managed_orphan():
    """LONG 1개 + 관리중 1개 + orphan 1개 → orphan만 감지"""
    symbol, found = detect_orphan(
        holdings={"KRW-BTC": 0.001, "KRW-ETH": 0.005, "KRW-XRP": 50.0},
        long_symbols_env="KRW-BTC",
        managed_symbol="KRW-ETH",
    )
    assert found, "orphan(XRP)이 감지되어야 함"
    assert symbol == "KRW-XRP", f"Expected KRW-XRP, got {symbol}"
    print("  PASS")


if __name__ == "__main__":
    tests = [
        ("1. orphan 감지 (ETH 미관리)", test_orphan_detected),
        ("2. LONG 심볼 제외", test_long_symbol_not_orphan),
        ("3. SHORT 관리 중 심볼 제외", test_managed_symbol_not_orphan),
        ("4. 빈 holdings", test_empty_holdings),
        ("5. qty=0 제외", test_zero_qty_not_orphan),
        ("6. 다중 orphan → 첫 번째 선택", test_multiple_orphans_first_selected),
        ("7. 다중 LONG 심볼 제외", test_multi_long_symbols),
        ("8. 혼합 (LONG+관리+orphan)", test_mixed_long_managed_orphan),
    ]

    print("=" * 50)
    print("P1-605 Orphan Detection Test")
    print("=" * 50)

    passed = 0
    failed = 0
    for name, fn in tests:
        try:
            print(f"\n[TEST] {name}")
            fn()
            passed += 1
        except AssertionError as e:
            print(f"  FAIL: {e}")
            failed += 1
        except Exception as e:
            print(f"  ERROR: {type(e).__name__}: {e}")
            failed += 1

    print(f"\n{'=' * 50}")
    print(f"Result: {passed}/{len(tests)} passed, {failed} failed")
    print("=" * 50)
