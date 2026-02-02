# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/reset_guardrail_for_live.py
"""
Phase 3B LIVE: 가드레일 상태 리셋 스크립트

용도: DRY_RUN → LIVE 전환 시 가드레일 카운터 초기화
주의: LIVE 첫날에만 사용, 이후에는 자동 리셋에 맡길 것

사용법:
    python scripts/reset_guardrail_for_live.py
"""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from src.state import short_guardrail_state


def main():
    print("=" * 50)
    print("Phase 3B LIVE: 가드레일 상태 리셋")
    print("=" * 50)

    # 현재 상태 출력
    status = short_guardrail_state.get_status()
    print("\n[현재 상태]")
    print(f"  daily_pnl: {status['daily_pnl']:,.0f}원")
    print(f"  weekly_pnl: {status['weekly_pnl']:,.0f}원")
    print(f"  daily_trades: {status['daily_trades']}")
    print(f"  consecutive_sl: {status['consecutive_sl']}")
    print(f"  sl_cooldown_until: {status['sl_cooldown_until']}")

    # 확인
    confirm = input("\n가드레일 상태를 초기화하시겠습니까? (yes/no): ")
    if confirm.lower() != "yes":
        print("취소됨")
        return

    # 파일 삭제
    if os.path.exists(short_guardrail_state.GUARDRAIL_FILE):
        os.remove(short_guardrail_state.GUARDRAIL_FILE)
        print("\n✅ 가드레일 상태 초기화 완료")
    else:
        print("\n⚠️ 가드레일 상태 파일 없음 (이미 초기 상태)")

    # 새 상태 확인
    new_status = short_guardrail_state.get_status()
    print("\n[초기화 후 상태]")
    print(f"  daily_trades: {new_status['daily_trades']}")
    print(f"  consecutive_sl: {new_status['consecutive_sl']}")
    print(f"  sl_cooldown_until: {new_status['sl_cooldown_until']}")


if __name__ == "__main__":
    main()
