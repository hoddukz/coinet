# Tag: config
# Path: /Users/hodduk/Documents/git/coinet/src/config.py

import os

"""
Coinet 트레이딩 설정
- 2024년 백테스트 결과 기반 최적화된 설정
- 포트폴리오: 숏 40% / 롱 30% / 예비 30%
- 숏 트랙 내: BTC 60% + ETH 40%
"""

# ============================================================
# 포트폴리오 배분 (전체 자산 기준)
# ============================================================
PORTFOLIO_ALLOCATION = {
    'short': 0.4,    # 숏(스윙) 전략: 40%
    'long': 0.3,     # 롱(홀딩) 전략: 30% (추후 구현)
    'reserve': 0.3,  # 예비금(현금): 30%
}

# ============================================================
# 숏 트랙 코인 배분 (숏 40% 내에서의 비중)
# ============================================================
SHORT_TRACK_SYMBOLS = {
    'KRW-BTC': {
        'name': '비트코인',
        'allocation': 0.6,  # 숏 트랙의 60%
        'enabled': True,
    },
    'KRW-ETH': {
        'name': '이더리움',
        'allocation': 0.4,  # 숏 트랙의 40%
        'enabled': False,  # P1-107: BTC 단일 운용 (72시간 검증 기간)
    },
}

# 거래 제외 코인 (백테스트 탈락)
EXCLUDED_SYMBOLS = ['KRW-SOL', 'KRW-XRP', 'KRW-ADA']

# 하위 호환성을 위한 alias
TRADING_SYMBOLS = SHORT_TRACK_SYMBOLS


# ============================================================
# 전략 파라미터 (2024 백테스트 최적값)
# ============================================================
STRATEGY_PARAMS = {
    # 진입 조건
    'rsi_buy_threshold': 35,      # RSI < 35에서 매수 (56% 승률)
    'rsi_sell_threshold': 70,     # RSI > 70에서 매도
    'volume_ratio_min': 0.8,      # 거래량 비율 최소값
    'ma_period': 20,              # 이동평균 기간
    'ma_slope_threshold': 0.001,  # MA 기울기 임계값

    # 급락 필터
    'crash_filter_lookback': 6,   # 최근 N봉 확인
    'crash_filter_threshold': -0.05,  # -5% 이상 급락 시 진입 금지
}


# ============================================================
# 소액 실전 테스트 설정 (P1-107)
# ============================================================
# [DEPRECATED - P1-539]
# 최소주문금액은 이 구조를 사용하지 않음.
# → MIN_BUY_ORDER_KRW / MIN_SELL_ORDER_KRW 환경변수 사용 (P1-538)
# max_buy_ratio, max_buy_krw는 여전히 매수 상한 제어에 사용됨.
LIVE_TEST_PARAMS = {
    # 최대 진입 비율 (가용 잔고 대비)
    'max_buy_ratio': 0.2,  # 가용 잔고의 20%

    # 1회 매수 절대 상한 (소액 테스트용 안전장치)
    'max_buy_krw': 30000,  # 절대 상한 30,000원

    # 테스트 모드 여부 (True면 상한 적용, False면 무제한)
    'enabled': True,
}


# ============================================================
# 리스크 관리 파라미터
# ============================================================
RISK_PARAMS = {
    # 포지션 관리
    'max_position_ratio': 0.5,    # 최대 포지션 비율 (50%)
    'max_loss_per_trade': 0.01,   # 1회 최대 손실 (1%)

    # 손절/익절
    'stop_loss_pct': 0.02,        # 손절 -2%
    'take_profit_pct': 0.05,      # 익절 +5%

    # 트레일링 스탑 (P0-104: SSOT - 모든 모듈이 이 값을 참조)
    # - trailing_activation_pct: 수익률이 이 값 이상이면 트레일링 활성화
    # - trailing_stop_pct: 활성화 후 고점 대비 이 비율 하락 시 청산
    'trailing_activation_pct': 0.02,  # +2% 수익 시 트레일링 활성화
    'trailing_stop_pct': 0.02,        # 고점 대비 -2% 하락 시 청산

    # 일일 한도
    'daily_loss_limit': 0.03,     # 일일 손실 한도 -3%

    # 비용
    'fee_rate': 0.0005,           # 수수료 0.05%
    'slippage': 0.001,            # 슬리피지 0.1% (BTC/ETH 현실적 수준)
}


# ============================================================
# 백테스트 결과 요약 (참고용)
# ============================================================
BACKTEST_RESULTS = {
    'period': '2024-01-01 ~ 2024-12-31',
    'btc': {
        'trades': 16,
        'win_rate': 56.2,
        'return': 13.28,
        'mdd': 6.36,
    },
    'eth': {
        'trades': 23,
        'win_rate': 52.2,
        'return': 21.32,
        'mdd': 7.7,
    },
}


def get_enabled_symbols():
    """활성화된 거래 대상 코인 목록 반환"""
    return [symbol for symbol, config in TRADING_SYMBOLS.items() if config['enabled']]


def get_allocation(symbol):
    """특정 코인의 배분 비율 반환"""
    if symbol in TRADING_SYMBOLS:
        return TRADING_SYMBOLS[symbol]['allocation']
    return 0


def get_actual_allocation(total_balance):
    """실제 투입 금액 계산"""
    short_budget = total_balance * PORTFOLIO_ALLOCATION['short']
    return {
        'KRW-BTC': short_budget * SHORT_TRACK_SYMBOLS['KRW-BTC']['allocation'],
        'KRW-ETH': short_budget * SHORT_TRACK_SYMBOLS['KRW-ETH']['allocation'],
        'reserve': total_balance * PORTFOLIO_ALLOCATION['reserve'],
        'long': total_balance * PORTFOLIO_ALLOCATION['long'],
    }


def print_config(total_balance=500000):
    """현재 설정 출력"""
    print("=" * 60)
    print("📊 Coinet 트레이딩 설정")
    print("=" * 60)

    print("\n💼 포트폴리오 배분:")
    print(f"  숏(스윙): {PORTFOLIO_ALLOCATION['short']*100:.0f}%")
    print(f"  롱(홀딩): {PORTFOLIO_ALLOCATION['long']*100:.0f}% (추후)")
    print(f"  예비금:   {PORTFOLIO_ALLOCATION['reserve']*100:.0f}%")

    print("\n💰 숏 트랙 코인 배분:")
    for symbol, config in SHORT_TRACK_SYMBOLS.items():
        status = "✅" if config['enabled'] else "❌"
        print(f"  {status} {symbol} ({config['name']}): {config['allocation']*100:.0f}%")

    print(f"\n🚫 제외 코인: {', '.join(EXCLUDED_SYMBOLS)}")

    # 실제 금액 계산
    alloc = get_actual_allocation(total_balance)
    print(f"\n💵 {total_balance:,}원 기준 실제 배분:")
    print(f"  BTC: {alloc['KRW-BTC']:,.0f}원")
    print(f"  ETH: {alloc['KRW-ETH']:,.0f}원")
    print(f"  예비금: {alloc['reserve']:,.0f}원")
    print(f"  롱(추후): {alloc['long']:,.0f}원")

    print("\n📈 전략 파라미터:")
    print(f"  RSI 매수: < {STRATEGY_PARAMS['rsi_buy_threshold']}")
    print(f"  RSI 매도: > {STRATEGY_PARAMS['rsi_sell_threshold']}")

    print("\n⚠️ 리스크 관리:")
    print(f"  손절: -{RISK_PARAMS['stop_loss_pct']*100:.0f}%")
    print(f"  익절: +{RISK_PARAMS['take_profit_pct']*100:.0f}%")
    print(f"  슬리피지: {RISK_PARAMS['slippage']*100:.1f}%")

    print("\n📊 백테스트 결과:")
    print(f"  BTC: {BACKTEST_RESULTS['btc']['return']:+.2f}% (승률 {BACKTEST_RESULTS['btc']['win_rate']}%)")
    print(f"  ETH: {BACKTEST_RESULTS['eth']['return']:+.2f}% (승률 {BACKTEST_RESULTS['eth']['win_rate']}%)")

    print("=" * 60)


# ============================================================
# P1-538: 최소주문금액 환경변수 파서
# ============================================================
_MIN_ORDER_DEFAULT = 5000  # 업비트 최소주문금액

# 경고 중복 방지용 플래그
_min_order_warned = {'buy': False, 'sell': False}


def get_min_buy_order_krw() -> int:
    """
    MIN_BUY_ORDER_KRW 환경변수 파싱 (기본값 5000)
    - 비정상 값(<=0, 파싱 실패) 시 기본값 폴백 + WARN 1회
    """
    global _min_order_warned
    raw = os.getenv("MIN_BUY_ORDER_KRW", str(_MIN_ORDER_DEFAULT))
    try:
        value = int(raw)
        if value <= 0:
            if not _min_order_warned['buy']:
                print(f"[WARN] MIN_BUY_ORDER_KRW 값 비정상 ({value}) → {_MIN_ORDER_DEFAULT} 사용")
                _min_order_warned['buy'] = True
            return _MIN_ORDER_DEFAULT
        return value
    except ValueError:
        if not _min_order_warned['buy']:
            print(f"[WARN] MIN_BUY_ORDER_KRW 파싱 실패 ('{raw}') → {_MIN_ORDER_DEFAULT} 사용")
            _min_order_warned['buy'] = True
        return _MIN_ORDER_DEFAULT


def get_min_sell_order_krw() -> int:
    """
    MIN_SELL_ORDER_KRW 환경변수 파싱 (기본값 5000)
    - 비정상 값(<=0, 파싱 실패) 시 기본값 폴백 + WARN 1회
    """
    global _min_order_warned
    raw = os.getenv("MIN_SELL_ORDER_KRW", str(_MIN_ORDER_DEFAULT))
    try:
        value = int(raw)
        if value <= 0:
            if not _min_order_warned['sell']:
                print(f"[WARN] MIN_SELL_ORDER_KRW 값 비정상 ({value}) → {_MIN_ORDER_DEFAULT} 사용")
                _min_order_warned['sell'] = True
            return _MIN_ORDER_DEFAULT
        return value
    except ValueError:
        if not _min_order_warned['sell']:
            print(f"[WARN] MIN_SELL_ORDER_KRW 파싱 실패 ('{raw}') → {_MIN_ORDER_DEFAULT} 사용")
            _min_order_warned['sell'] = True
        return _MIN_ORDER_DEFAULT


# ============================================================
# P1-610: 멀티 포지션 설정
# ============================================================

_multi_position_warned = {'long': False, 'short': False, 'reserve': False}


def get_long_max_positions() -> int:
    """
    LONG_MAX_POSITIONS 환경변수 파싱 (기본값 1)
    """
    global _multi_position_warned
    raw = os.getenv("LONG_MAX_POSITIONS", "1")
    try:
        value = int(raw)
        if value <= 0:
            if not _multi_position_warned['long']:
                print(f"[WARN] LONG_MAX_POSITIONS 값 비정상 ({value}) → 1 사용")
                _multi_position_warned['long'] = True
            return 1
        return value
    except ValueError:
        if not _multi_position_warned['long']:
            print(f"[WARN] LONG_MAX_POSITIONS 파싱 실패 ('{raw}') → 1 사용")
            _multi_position_warned['long'] = True
        return 1


def get_short_max_positions() -> int:
    """
    SHORT_MAX_POSITIONS 환경변수 파싱 (기본값 1)
    """
    global _multi_position_warned
    raw = os.getenv("SHORT_MAX_POSITIONS", "1")
    try:
        value = int(raw)
        if value <= 0:
            if not _multi_position_warned['short']:
                print(f"[WARN] SHORT_MAX_POSITIONS 값 비정상 ({value}) → 1 사용")
                _multi_position_warned['short'] = True
            return 1
        return value
    except ValueError:
        if not _multi_position_warned['short']:
            print(f"[WARN] SHORT_MAX_POSITIONS 파싱 실패 ('{raw}') → 1 사용")
            _multi_position_warned['short'] = True
        return 1


def get_reserve_ratio() -> float:
    """
    RESERVE_RATIO 환경변수 파싱 (기본값 0.30)
    """
    raw = os.getenv("RESERVE_RATIO", "0.30")
    try:
        value = float(raw)
        if value < 0 or value > 1:
            print(f"[WARN] RESERVE_RATIO 범위 초과 ({value}) → 0.30 사용")
            return 0.30
        return value
    except ValueError:
        print(f"[WARN] RESERVE_RATIO 파싱 실패 ('{raw}') → 0.30 사용")
        return 0.30


def get_reserve_max_use_per_track() -> float:
    """
    RESERVE_MAX_USE_PER_TRACK 환경변수 파싱 (기본값 0.15)
    트랙당 예비자금 최대 사용 비율
    """
    raw = os.getenv("RESERVE_MAX_USE_PER_TRACK", "0.15")
    try:
        value = float(raw)
        if value < 0 or value > 0.5:
            print(f"[WARN] RESERVE_MAX_USE_PER_TRACK 범위 초과 ({value}) → 0.15 사용")
            return 0.15
        return value
    except ValueError:
        print(f"[WARN] RESERVE_MAX_USE_PER_TRACK 파싱 실패 ('{raw}') → 0.15 사용")
        return 0.15


def get_reserve_min_confidence() -> float:
    """
    RESERVE_USE_MIN_CONFIDENCE 환경변수 파싱 (기본값 0.8)
    예비자금 사용에 필요한 최소 확신도
    """
    raw = os.getenv("RESERVE_USE_MIN_CONFIDENCE", "0.8")
    try:
        value = float(raw)
        if value < 0 or value > 1:
            print(f"[WARN] RESERVE_USE_MIN_CONFIDENCE 범위 초과 ({value}) → 0.8 사용")
            return 0.8
        return value
    except ValueError:
        print(f"[WARN] RESERVE_USE_MIN_CONFIDENCE 파싱 실패 ('{raw}') → 0.8 사용")
        return 0.8


def print_multi_position_config():
    """멀티 포지션 설정 출력"""
    print("\n📊 멀티 포지션 설정 (P1-610):")
    print(f"  LONG 최대 포지션:  {get_long_max_positions()}개")
    print(f"  SHORT 최대 포지션: {get_short_max_positions()}개")
    print(f"  예비자금 비율:     {get_reserve_ratio()*100:.0f}%")
    print(f"  트랙당 예비자금:   최대 {get_reserve_max_use_per_track()*100:.0f}%")
    print(f"  예비자금 최소 확신도: {get_reserve_min_confidence()*100:.0f}%")


if __name__ == '__main__':
    print_config()
    print_multi_position_config()
