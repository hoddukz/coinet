#!/usr/bin/env python3
# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/make_holdout_split.py
"""
데이터를 **개발 / 검증 / 봉인**으로 가른다. 전략을 만들기 **전에** 돌려야 한다.

왜 필요한가 (2026-10-11~25에 실제로 겪은 일)
  MA × 손절 20개 조합을 전체 기간에 돌렸더니 4개가 "단순보유 우위"로 보였다.
  기간을 둘로 쪼개니 2개가 뒤집혔다. 그중 최고였던 `MA200+SL10%`(+516%)는
  **DCA를 켜자 −17.2%로 붕괴**했다. 20번 던져서 좋아 보이는 걸 고른 것이었다.

  → 같은 데이터로 여러 번 뽑으면 **실력이 아니라 우연**을 고른다.
  → 그래서 일부를 떼어 **아무것도 결정하기 전까지 열지 않는다.**

규칙 (이것을 지키지 않으면 봉인은 의미가 없다)
  1. **봉인은 전략이 1~2개로 좁혀진 뒤 단 1회** 연다. 5개를 다 넣으면 또 다중 시도다
  2. **열어서 나쁘면 "없다"로 끝낸다.** 보고 나서 고치면 그 순간 봉인이 소멸한다
  3. 봉인은 **쓰면 없어지는 자원**이다. 다음 라운드는 새 데이터가 있어야 한다

나누는 기준 — **종목**으로 가른다 (기간이 아니라)
  기간으로 가르면 시장 국면이 달라서 "전략이 나쁜 것"과 "그 시기가 나쁜 것"을
  구분할 수 없다. 종목으로 가르면 같은 기간·같은 국면에서 비교된다.

  DEV   이미 분석에 써버린 종목 (오염됨) — 여기서 전략을 만든다
  VAL   미열람 종목의 절반 — 5개를 1~2개로 거른다. 2~3회까지
  HOLD  미열람 종목의 절반 — **봉인**

사용:
  venv/bin/python scripts/make_holdout_split.py              # 분할 생성
  venv/bin/python scripts/make_holdout_split.py --show       # 현황만 출력
"""

import argparse
import glob
import hashlib
import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 워크트리에서 돌릴 때는 데이터가 메인 체크아웃에 있다 → --root 로 지정한다
DATA_ROOT = ROOT

# 🔴 2026-10-11~25 분석에 이미 사용한 종목 — 봉인에 쓸 수 없다 (내가 봤다)
SEEN_COIN = {"BTC", "ETH", "SOL", "XRP", "ADA", "LINK",
             "DOGE", "AVAX", "TRX", "BCH", "ETC", "XLM"}


def _bucket(sym: str, salt: str) -> str:
    """종목명 해시로 VAL/HOLD를 가른다 — 난수 시드보다 재현이 확실하다."""
    h = hashlib.sha256((salt + sym).encode()).hexdigest()
    return "val" if int(h[:8], 16) % 2 == 0 else "hold"


def build():
    stock_all = sorted(os.path.basename(f)[:-4]
                       for f in glob.glob(os.path.join(DATA_ROOT, "archive/stock/daily/*.pkl")))
    coin_all = sorted(os.path.basename(f).replace("_daily.pkl", "")
                      for f in glob.glob(os.path.join(DATA_ROOT, "archive/ohlcv/daily/*.pkl")))
    seen_stock = {os.path.basename(f).split("_")[0] for f in
                  glob.glob(os.path.join(DATA_ROOT, "data/backtest_cache_survivorship_free/*.pkl"))}

    split = {"created": date.today().isoformat(), "version": 1,
             "rule": "종목 기준 분할. DEV=이미 본 것, VAL/HOLD=미열람 절반씩 (sha256 해시)",
             "stock": {"dev": [], "val": [], "hold": []},
             "coin": {"dev": [], "val": [], "hold": []}}

    for s in stock_all:
        if s in seen_stock:
            split["stock"]["dev"].append(s)
        else:
            split["stock"][_bucket(s, "stock-v1-")].append(s)
    for c in coin_all:
        if c in SEEN_COIN:
            split["coin"]["dev"].append(c)
        else:
            split["coin"][_bucket(c, "coin-v1-")].append(c)

    # DEV에는 상폐 포함 89종목 캐시도 함께 쓴다 (편향 없는 소표본)
    split["stock"]["dev_extra_dir"] = "data/backtest_cache_survivorship_free"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(split, f, ensure_ascii=False, indent=1)
    return split


def show(split):
    print("=" * 72)
    print(f"데이터 분할 v{split['version']}  (생성 {split['created']})")
    print("=" * 72)
    for kind in ("stock", "coin"):
        d, v, h = (len(split[kind]["dev"]), len(split[kind]["val"]), len(split[kind]["hold"]))
        print(f"  {kind:6s}  DEV {d:5d}   VAL {v:5d}   🔒HOLD {h:5d}   (합 {d + v + h})")
    print()
    print("  DEV  주식은 `data/backtest_cache_survivorship_free` 89종목(상폐 포함)도 함께 쓴다")
    print("       — 신규 수집분은 생존편향이 있어 **절대 성능**은 이쪽으로만 판정한다")
    print()
    print("  🔒 HOLD 를 여는 조건")
    print("     · 후보 전략이 1~2개로 좁혀졌을 때")
    print("     · 단 1회. 결과가 나쁘면 '없다'로 끝낸다")
    print("     · 열어본 뒤 고치면 봉인이 소멸한다 (그때부터 DEV와 같다)")
    print("=" * 72)


def main():
    ap = argparse.ArgumentParser(description="개발/검증/봉인 분할")
    ap.add_argument("--show", action="store_true", help="기존 분할 현황만 출력")
    ap.add_argument("--root", default=ROOT, help="데이터 루트 (워크트리에서 돌릴 때 지정)")
    a = ap.parse_args()
    global DATA_ROOT, OUT
    DATA_ROOT = os.path.abspath(a.root)
    OUT = os.path.join(DATA_ROOT, "archive", "splits", "split_v1.json")
    if a.show:
        if not os.path.exists(OUT):
            print(f"❌ 분할이 없다: {os.path.relpath(OUT, DATA_ROOT)}")
            return 1
        split = json.load(open(OUT, encoding="utf-8"))
    else:
        if os.path.exists(OUT):
            print(f"⚠️ 이미 존재한다: {os.path.relpath(OUT, DATA_ROOT)}")
            print("   덮어쓰면 봉인이 바뀐다 — 이전 봉인으로 판정한 결과가 무효가 된다.")
            print("   정말 다시 만들려면 파일을 직접 지운 뒤 실행할 것.")
            return 1
        split = build()
        print(f"✅ 생성: {os.path.relpath(OUT, DATA_ROOT)}")
    show(split)
    return 0


if __name__ == "__main__":
    sys.exit(main())
