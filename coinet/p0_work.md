P0 패치 1: 체결가/체결수량을 “주문 후 조회”로 확정하기 (trader.py)
문제 요약

execute_buy/sell()이 pyupbit.get_current_price()를 체결가로 반환하고 있음

실제 체결 평균가/체결수량과 다르면 포지션 기록/손절선이 틀어짐

최소 변경 설계

시장가 주문 성공 시 uuid 확보

get_order(uuid)로 체결 완료 여부 + 평균 체결가 + 체결 수량을 읽는다

못 읽으면 “불완전 체결 상태”로 보고 success=False로 처리하거나, 안전하게 HOLD로 빠지게 한다

(권장) 공통 헬퍼 추가
# trader.py
def _fetch_fill(self, uuid: str, max_wait_s: float = 2.0, poll_s: float = 0.2):
    """주문 uuid로 평균 체결가/체결수량을 확보. 못 얻으면 None."""
    deadline = time.time() + max_wait_s
    last_info = None
    while time.time() < deadline:
        info = self.upbit.get_order(uuid)
        last_info = info
        # 아래 필드는 환경에 따라 다름: 반드시 실제 응답을 print/log로 확인해서 맞춰야 함
        state = info.get("state")  # 'done' 등
        if state in ("done", "cancel"):
            break
        time.sleep(poll_s)

    # 체결가/수량 필드명은 구현체마다 다르므로 fallback을 둬야 함
    # 예: info['trades'] 리스트가 있으면 그걸로 VWAP 계산 가능
    return last_info

execute_buy() 수정 방향

Dry run은 “시뮬 체결가”로 처리(아래 P0 패치 4와 연동)

Live는 uuid로 체결정보 조회 후 TradeResult.price/quantity를 실제 체결 기반으로 반환

def execute_buy(self, symbol: str, amount: float) -> TradeResult:
    # ... 생략 ...

    if self.dry_run:
        # Dry run도 fill처럼 취급(뒤에서 개선)
        return TradeResult(success=True, price=current_price, quantity=quantity, ...)

    try:
        order = self.upbit.buy_market_order(symbol, amount)
        if not (order and 'uuid' in order):
            return TradeResult(success=False, message="주문 uuid 없음")

        info = self._fetch_fill(order['uuid'])
        if not info:
            return TradeResult(success=False, message="체결 조회 실패")

        # TODO: 여기서 실제 필드를 반드시 맞춰야 함
        # 1) info에 평균가/체결수량이 있으면 사용
        # 2) 없으면 trades로 계산
        actual_price = ...   # 평균 체결가
        actual_qty   = ...   # 체결 수량

        return TradeResult(success=True, price=actual_price, quantity=actual_qty, uuid=order['uuid'], ...)
    except Exception as e:
        return TradeResult(success=False, message=str(e), ...)

execute_sell()도 동일하게

특히 sell_all일 때, 체결 수량을 실제 체결 기준으로 받고, result.quantity를 그 값으로 신뢰하도록

핵심: “체결 데이터 확보 실패 = 거래 결과 신뢰 불가 = 포지션 기록 금지”
생존 철학이면 이게 맞다.

P0 패치 2: 포지션 단일 진실원장(SSOT) 만들기 — “실제 잔고 ↔ JSON” 동기화 (main.py + PositionManager)
문제 요약

main에서 position = trader.get_position()은 거래소, position_manager.has_position()은 JSON

둘이 어긋나면:

내부는 포지션 있는데 실제 잔고 없음 → 매도 시도 실패/오동작

실제 잔고 있는데 내부 없음 → 손절/트레일링 미작동

최소 변경 설계 (중요)

매 사이클 시작 시 sync 수행

불일치 발견 시 정책은 둘 중 하나:

A안(가장 안전): 불일치면 거래 중지 + 알림 + 내부 상태 정리

자동 정정은 “내가 뭘 놓쳤는지”를 숨길 수 있음

실전 운영에서 사고를 키움

B안(편의): 거래소 잔고가 진실, 내부 JSON을 덮어씀

빠르게 복구되지만, 원인 파악이 늦어질 수 있음

너 철학이면 A안 추천.

sync 함수 예시
def sync_position(symbol: str, trader, position_manager, notifier):
    exch_qty = trader.get_position(symbol)  # 거래소 실제 수량 (dry_run이면 별도 처리)
    has_internal = position_manager.has_position(symbol)

    # 1) 거래소 0인데 내부는 있음
    if exch_qty <= 0 and has_internal:
        msg = f"[P0] 포지션 불일치: 내부 기록 있음({symbol}) but 거래소 잔고 0"
        notifier.send(msg)
        # 안전: 내부 기록 제거(또는 halted)
        position_manager.close_position(symbol, reason=ExitReason.DESYNC)
        return False  # trading cycle stop 권장

    # 2) 거래소는 있는데 내부는 없음
    if exch_qty > 0 and not has_internal:
        msg = f"[P0] 포지션 불일치: 거래소 잔고 있음({symbol} qty={exch_qty}) but 내부 기록 없음"
        notifier.send(msg)
        # 안전: 여기서 자동으로 open_position 하지 말고, 멈추는 게 안전
        return False

    return True

main.py에 적용 위치

run_trading_cycle() 진입 직후, 일일손실체크 다음에 넣어라.

trading_allowed, halt_reason = trading_stats.is_trading_allowed()
if not trading_allowed:
    return

if not sync_position(symbol, trader, position_manager, notifier):
    return  # 또는 trading_stats.halt("DESYNC")

P0 패치 3: “포지션 보유 중 BUY 금지” + “동일 4H 캔들 재진입 금지” (main.py + PositionManager)
문제 요약

현재 BUY 실행 전에 position_manager.has_position(symbol) 체크가 없다

결과: 내부 포지션이 있어도 AI가 BUY하면 또 매수 시도 가능

최소 변경
3-1) BUY 직전에 포지션 가드 (무조건)
if decision.action == Action.BUY:
    # 내부 포지션 기준으로 차단 (거래소와의 정합성은 sync에서 이미 보장)
    if position_manager.has_position(symbol):
        notifier.send(f"⏸️ {symbol}: 포지션 보유 중 BUY 차단")
        return

3-2) 동일 4H 캔들 재진입 차단 (candle gating)

Position에 last_entry_candle 필드를 추가하고, open_position 시 저장.

Position dataclass 확장:

last_entry_candle: str  # 예: 4H 봉 시작시각 ISO


open_position에 추가:

current_4h = analyzer.get_current_4h_candle_key()  # 구현 필요
last_entry_candle=current_4h


BUY 직전 체크:

current_4h = analyzer.get_current_4h_candle_key()
if position_manager.get_last_entry_candle(symbol) == current_4h:
    notifier.send(f"⏸️ {symbol}: 동일 4H 캔들 재진입 차단")
    return


candle key는 “현재 시간 → 4시간 단위로 내림(floor)”해서 만들면 된다.

P0 패치 4: Dry Run의 포지션 추적을 “실거래와 동일 흐름”으로 맞추기 (trader.py)
문제 요약

get_position()이 dry_run이면 0 반환 → 손절/SELL 분기들이 실제와 달라짐

지금 구조에서 dry run은 “모의 체결”이 아니라 “항상 무포지션”처럼 행동할 수 있음

최소 변경

trader에 _dry_positions: Dict[str, float]를 두고

buy/sell 시 업데이트

get_position에서 반환

class Trader:
    def __init__(...):
        self._dry_positions = {}  # symbol -> qty

def execute_buy(...):
    if self.dry_run:
        self._dry_positions[symbol] = self._dry_positions.get(symbol, 0) + quantity
        return TradeResult(success=True, price=current_price, quantity=quantity, ...)

def execute_sell(...):
    if self.dry_run:
        # sell_all이면 전량
        if sell_all or quantity is None:
            quantity = self._dry_positions.get(symbol, 0)
        if quantity <= 0:
            return TradeResult(success=False, ...)
        self._dry_positions[symbol] = max(0, self._dry_positions.get(symbol, 0) - quantity)
        return TradeResult(success=True, price=current_price, quantity=quantity, ...)

def get_position(self, symbol: str) -> float:
    if self.dry_run:
        return self._dry_positions.get(symbol, 0)
    ...


이러면 dry run에서라도 “포지션 있음/없음” 분기가 실거래와 같아진다.

P0 패치 5: 트레일링 설정 충돌 정리 (PositionManager vs RiskManager)

지금은 position_manager가 실사용, risk_manager 트레일링은 미사용.

최소 변경(권장)

“트레일링은 PositionManager가 담당”으로 확정

문서/설정은 실제 동작에 맞춘다 (현재 5%/3%).

혹은 config.py 하나로 통일하고 PositionManager가 config를 읽는다.

중요 포인트:

“문서에는 2/2인데 실제는 5/3”은 운영 착각을 만든다 → 반드시 정리해야 함.

P0 패치 6: AI 실패 시 return 금지, HOLD로 폴백 (main.py)

현재 구조상 손절 체크는 AI 전에 수행하지만, BUY/SELL/익절 판단 흐름이 끊길 수 있다.

최소 변경
try:
    decision = ai.analyze(context)
except Exception as e:
    logger.log_error("AI 분석", e)
    decision = TradingDecision(action=Action.HOLD, confidence=0, reason="AI 분석 실패")
    # return 하지 말고 계속 진행(단, BUY/SELL 안 함)

네 코드 기준 “오늘 바로 적용” 체크리스트

execute_buy/sell이 uuid 체결 조회 후 평균가/체결수량으로 TradeResult 생성

main 루프 시작에 sync_position() 추가 (불일치면 STOP)

BUY 전에 position_manager.has_position() 강제 차단

dry run 포지션 추적 추가 (get_position()이 0 고정 금지)

트레일링 파라미터 단일화(문서/코드/설정 일치)

AI 실패 시 HOLD 폴백

다음 단계

원하면 내가 위 설계를 실제 파일별 “패치 형태(diff 수준)”로 바로 내려줄 수 있다.
그걸 하려면 2가지만 더 필요하다:

analyzer.get_current_price()와 “4H 캔들 키를 만드는 함수”가 어디 있는지(혹은 analyzer에 뭐가 있는지)

TradeResult dataclass 정의(필드: price/quantity/uuid 등)

이 두 조각만 붙이면, main.py/trader.py/position_manager.py를 진짜 커밋 가능한 패치로 정리해준다._