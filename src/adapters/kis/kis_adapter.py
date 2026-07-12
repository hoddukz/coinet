# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/adapters/kis/kis_adapter.py
"""
KIS(한국투자증권) REST API 어댑터 - ExchangeAdapter 구현

- 시세 조회, 잔고 조회, 시장가 매수/매도, 주문 체결 조회
- 모든 API 응답 파싱은 별도 순수 함수(_parse_*)로 분리 -> API 키 없이 fixture로 테스트 가능
- 주문 거부(수량 0주, 장마감, KIS 거부 응답 rt_cd != "0" 등)는 예외가 아니라
  success=False 인 AdapterOrderResult로 반환한다.

# TODO(7/6 키 발급 후 실제 확인) 목록:
#  1. TR_ID_MAP 의 모든 TR ID (특히 모의투자 V-prefix 여부, 매수/매도/잔고/체결조회)
#  2. 엔드포인트 경로 (특히 주문체결조회는 일별체결조회(inquire-daily-ccld)로 대체 구현했으나
#     실제로는 별도 주문번호 단건 조회 API가 있는지 확인 필요)
#  3. 주문 파라미터 ORD_DVSN 코드값("01"=시장가로 가정)
#  4. 잔고/주문 응답 JSON의 실제 필드명 (stck_prpr, dnca_tot_amt, pdno, hldg_qty, odno 등)
#  5. 계좌번호 분리 규칙(CANO 8자리 + ACNT_PRDT_CD 2자리)이 실제 계좌 형식과 일치하는지
"""

import math
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

import pandas as pd
import requests

from src.adapters.base import AdapterOrderResult, ExchangeAdapter
from src.adapters.kis import auth as kis_auth
from src.adapters.kis import market_hours
from src.adapters.kis.fees import calc_buy_fee, calc_sell_fee
from src.adapters.kis.throttle import RateLimiter

# TODO(7/6 키 발급 후 실제 확인): TR ID 전체 재검증
TR_ID_MAP = {
    "live": {
        "current_price": "FHKST01010100",  # 주식현재가 시세
        "daily_price": "FHKST03010100",  # 국내주식기간별시세(일/주/월/년) # TODO(7/6 키 확인)
        "balance": "TTTC8434R",  # 주식잔고조회
        "buy": "TTTC0802U",  # 주식 현금 매수 주문
        "sell": "TTTC0801U",  # 주식 현금 매도 주문
        "order_status": "TTTC8001R",  # 주식 일별 주문체결 조회
    },
    "paper": {
        # 모의투자 시세 조회 TR은 실전과 동일(V-prefix 없음)으로 알려져 있음 - 재확인 필요
        "current_price": "FHKST01010100",
        "daily_price": "FHKST03010100",  # TODO(7/6 키 확인): 모의투자도 동일 TR인지 재검증
        "balance": "VTTC8434R",
        "buy": "VTTC0802U",
        "sell": "VTTC0801U",
        "order_status": "VTTC8001R",
    },
}

PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-price"
# TODO(7/6 키 확인): 국내주식기간별시세(일봉) 엔드포인트 경로/파라미터명 재검증
DAILY_PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
BALANCE_PATH = "/uapi/domestic-stock/v1/trading/inquire-balance"
ORDER_CASH_PATH = "/uapi/domestic-stock/v1/trading/order-cash"
ORDER_STATUS_PATH = "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
HASHKEY_PATH = "/uapi/hashkey"

# TODO(7/6 키 발급 후 실제 확인): 시장가 주문구분 코드
ORDER_DVSN_MARKET = "01"


class KISOrderError(Exception):
    """예상치 못한 오류(네트워크/HTTP 등). 주문 거부는 예외가 아니라 실패 결과로 반환됨."""


# ──────────────────────────────────────────────
# 응답 파싱 (fixture 기반 단위 테스트용, API 키 불필요)
# ──────────────────────────────────────────────


def _parse_price_response(data: dict) -> float:
    """주식현재가 시세 응답 -> 현재가(float)"""
    output = data.get("output", {}) or {}
    price = output.get("stck_prpr")
    if price is None:
        raise KISOrderError(f"현재가 응답에 stck_prpr 없음: {data}")
    return float(price)


def _parse_ohlcv_response(data: dict) -> pd.DataFrame:
    """
    국내주식기간별시세(일봉) 응답 -> DataFrame(index=date, columns=[open, high, low, close, volume])

    # TODO(7/6 키 확인): 실제 응답 필드명(stck_bsop_date, stck_oprc/hgpr/lwpr/clpr, acml_vol)
    # 과 output2 정렬 순서(최신순/과거순)를 실제 응답으로 재검증할 것.
    # 여기서는 정렬 순서에 의존하지 않고 날짜 오름차순으로 직접 정렬한다.
    """
    rt_cd = data.get("rt_cd")
    if rt_cd is not None and rt_cd != "0":
        msg = data.get("msg1", "") or ""
        raise KISOrderError(f"일봉 조회 실패: {msg} (rt_cd={rt_cd})")

    rows = data.get("output2", []) or []
    records = []
    for item in rows:
        date_str = item.get("stck_bsop_date")
        if not date_str:
            continue
        try:
            records.append(
                {
                    "date": date_str,
                    "open": float(item.get("stck_oprc", 0) or 0),
                    "high": float(item.get("stck_hgpr", 0) or 0),
                    "low": float(item.get("stck_lwpr", 0) or 0),
                    "close": float(item.get("stck_clpr", 0) or 0),
                    "volume": float(item.get("acml_vol", 0) or 0),
                }
            )
        except (TypeError, ValueError):
            continue

    if not records:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    df = df.sort_values("date").set_index("date")
    return df[["open", "high", "low", "close", "volume"]]


def _parse_balance_response(data: dict) -> Dict[str, Any]:
    """주식잔고조회 응답 -> {"cash", "total_evaluation", "holdings": {symbol: qty}}"""
    output1 = data.get("output1", []) or []
    output2 = data.get("output2", []) or []

    holdings: Dict[str, float] = {}
    for item in output1:
        symbol = item.get("pdno")
        qty = float(item.get("hldg_qty", 0) or 0)
        if symbol and qty > 0:
            holdings[symbol] = qty

    summary = output2[0] if output2 else {}
    cash = float(summary.get("dnca_tot_amt", 0) or 0)
    total_eval = float(summary.get("tot_evlu_amt", 0) or 0)

    return {"cash": cash, "total_evaluation": total_eval, "holdings": holdings}


def _parse_order_response(
    data: dict, order_type: str, symbol: str, price: float, quantity: float
) -> AdapterOrderResult:
    """주식 현금 매수/매도 주문 응답 -> AdapterOrderResult (거부는 success=False)"""
    rt_cd = data.get("rt_cd")
    msg = data.get("msg1", "") or ""

    if rt_cd != "0":
        return AdapterOrderResult(
            success=False,
            order_type=order_type,
            symbol=symbol,
            price=price,
            quantity=0.0,
            amount=0.0,
            fee=0.0,
            message=msg or "주문 거부",
            timestamp=datetime.now(),
            order_id=None,
            status="REJECTED",
            raw_response=data,
        )

    output = data.get("output", {}) or {}
    order_id = output.get("ODNO")
    amount = price * quantity
    fee = calc_buy_fee(amount) if order_type == "BUY" else calc_sell_fee(amount)

    return AdapterOrderResult(
        success=True,
        order_type=order_type,
        symbol=symbol,
        price=price,
        quantity=quantity,
        amount=amount,
        fee=fee,
        message=msg or "주문 접수",
        timestamp=datetime.now(),
        order_id=order_id,
        status="ACCEPTED",
        raw_response=data,
    )


def _parse_order_status_response(data: dict, order_id: str) -> Dict[str, Any]:
    """일별 주문체결 조회 응답에서 order_id에 해당하는 체결 정보 추출"""
    rows = data.get("output1", []) or data.get("output", []) or []
    for item in rows:
        if item.get("odno") == order_id:
            return {
                "order_id": order_id,
                "filled_qty": float(item.get("tot_ccld_qty", 0) or 0),
                "filled_amount": float(item.get("tot_ccld_amt", 0) or 0),
                "order_qty": float(item.get("ord_qty", 0) or 0),
                "status": "FILLED" if float(item.get("tot_ccld_qty", 0) or 0) > 0 else "UNKNOWN",
                "raw": item,
            }
    return {"order_id": order_id, "status": "NOT_FOUND", "raw": None}


def _build_rejected(
    order_type: str, symbol: str, price: float, message: str
) -> AdapterOrderResult:
    return AdapterOrderResult(
        success=False,
        order_type=order_type,
        symbol=symbol,
        price=price,
        quantity=0.0,
        amount=0.0,
        fee=0.0,
        message=message,
        timestamp=datetime.now(),
        order_id=None,
        status="REJECTED",
        raw_response=None,
    )


def _split_account_no(account_no: Optional[str]) -> Tuple[str, str]:
    """'12345678-01' 또는 '1234567801' -> (CANO 8자리, ACNT_PRDT_CD 2자리)"""
    if not account_no:
        raise kis_auth.KISAuthError("KIS 계좌번호(KIS_ACCOUNT_NO/KIS_PAPER_ACCOUNT_NO)가 설정되지 않았습니다.")
    cleaned = account_no.replace("-", "").strip()
    if len(cleaned) < 10:
        raise kis_auth.KISAuthError(f"KIS 계좌번호 형식 오류: {account_no!r}")
    return cleaned[:8], cleaned[8:10]


# ──────────────────────────────────────────────
# 어댑터 구현
# ──────────────────────────────────────────────


class KISAdapter(ExchangeAdapter):
    """한국투자증권 국내주식 REST API 어댑터"""

    def __init__(self, mode: Optional[str] = None):
        self.mode = mode or kis_auth.get_mode()
        self.base_url = kis_auth.get_base_url(self.mode)
        self.tr_ids = TR_ID_MAP[self.mode]
        self.throttle = RateLimiter(mode=self.mode)

    # ---- internal helpers ----

    def _headers(self, tr_id: str, extra: Optional[dict] = None) -> dict:
        app_key, app_secret, _ = kis_auth.get_credentials(self.mode)
        token = kis_auth.get_access_token(self.mode)
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {token}",
            "appkey": app_key,
            "appsecret": app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        path: str,
        tr_id: str,
        params: Optional[dict] = None,
        json_body: Optional[dict] = None,
        extra_headers: Optional[dict] = None,
    ) -> dict:
        self.throttle.acquire()
        url = f"{self.base_url}{path}"
        headers = self._headers(tr_id, extra_headers)
        resp = requests.request(
            method, url, headers=headers, params=params, json=json_body, timeout=10
        )
        resp.raise_for_status()
        return resp.json()

    def _hashkey(self, body: dict) -> str:
        """주문 API에 필요한 hashkey 발급 (appkey/appsecret만 필요, 토큰 불필요)"""
        app_key, app_secret, _ = kis_auth.get_credentials(self.mode)
        headers = {
            "content-type": "application/json; charset=utf-8",
            "appkey": app_key,
            "appsecret": app_secret,
        }
        resp = requests.post(f"{self.base_url}{HASHKEY_PATH}", headers=headers, json=body, timeout=10)
        resp.raise_for_status()
        return resp.json().get("HASH", "")

    # ---- ExchangeAdapter ----

    def get_current_price(self, symbol: str) -> float:
        data = self._request(
            "GET",
            PRICE_PATH,
            self.tr_ids["current_price"],
            params={"fid_cond_mrkt_div_code": "J", "fid_input_iscd": symbol},
        )
        return _parse_price_response(data)

    def get_ohlcv(self, symbol: str, count: int = 100) -> pd.DataFrame:
        """
        일봉 OHLCV 조회 (최근 count개, 날짜 오름차순 index)

        ExchangeAdapter 인터페이스에는 없는 KIS(주식) 전용 부가 메서드.
        LONG 전략(RSI/BB/MA)이 pyupbit의 ohlcv_cache 대신 이 메서드로 데이터를 받는다.

        # TODO(7/6 키 발급 후 실제 확인): 국내주식기간별시세(FHKST03010100) 1회 호출
        # 최대 반환 건수(통상 100건 내외)와, count가 이를 초과할 때 페이지네이션
        # 필요 여부를 실제 응답으로 재검증할 것.
        """
        end = datetime.now()
        # 주말/공휴일을 감안해 필요한 영업일 수보다 넉넉하게 조회 기간을 잡는다
        start = end - timedelta(days=max(int(count * 1.6), 30) + 10)

        data = self._request(
            "GET",
            DAILY_PRICE_PATH,
            self.tr_ids["daily_price"],
            params={
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": symbol,
                "fid_input_date_1": start.strftime("%Y%m%d"),
                "fid_input_date_2": end.strftime("%Y%m%d"),
                "fid_period_div_code": "D",
                "fid_org_adj_prc": "0",
            },
        )
        df = _parse_ohlcv_response(data)
        if len(df) > count:
            df = df.iloc[-count:]
        return df

    def get_balance(self) -> Dict[str, Any]:
        _, _, account_no = kis_auth.get_credentials(self.mode)
        cano, acnt_prdt_cd = _split_account_no(account_no)
        data = self._request(
            "GET",
            BALANCE_PATH,
            self.tr_ids["balance"],
            params={
                "CANO": cano,
                "ACNT_PRDT_CD": acnt_prdt_cd,
                "AFHR_FLPR_YN": "N",
                "OFL_YN": "",
                "INQR_DVSN": "02",
                "UNPR_DVSN": "01",
                "FUND_STTL_ICLD_YN": "N",
                "FNCG_AMT_AUTO_RDPT_YN": "N",
                "PRCS_DVSN": "01",
                "CTX_AREA_FK100": "",
                "CTX_AREA_NK100": "",
            },
        )
        return _parse_balance_response(data)

    def buy_market(self, symbol: str, amount_krw: float) -> AdapterOrderResult:
        price = self.get_current_price(symbol)
        if price <= 0:
            return _build_rejected("BUY", symbol, price, "현재가 조회 실패(0 이하) - 주문 거부")

        quantity = math.floor(amount_krw / price)
        if quantity <= 0:
            return _build_rejected("BUY", symbol, price, "매수 가능 수량 0주 - 주문 거부")

        if not self.is_market_open():
            return _build_rejected("BUY", symbol, price, "장 운영시간 아님 - 주문 거부")

        return self._submit_order("BUY", symbol, price, quantity)

    def sell_market(self, symbol: str, quantity: float) -> AdapterOrderResult:
        qty = int(quantity)
        # 매도 시에도 참고 가격/기록용으로 현재가를 조회한다.
        price = self.get_current_price(symbol)

        if qty <= 0:
            return _build_rejected("SELL", symbol, price, "매도 수량 0주 이하 - 주문 거부")

        if not self.is_market_open():
            return _build_rejected("SELL", symbol, price, "장 운영시간 아님 - 주문 거부")

        return self._submit_order("SELL", symbol, price, qty)

    def _submit_order(
        self, order_type: str, symbol: str, price: float, quantity: int
    ) -> AdapterOrderResult:
        _, _, account_no = kis_auth.get_credentials(self.mode)
        cano, acnt_prdt_cd = _split_account_no(account_no)

        payload = {
            "CANO": cano,
            "ACNT_PRDT_CD": acnt_prdt_cd,
            "PDNO": symbol,
            "ORD_DVSN": ORDER_DVSN_MARKET,
            "ORD_QTY": str(quantity),
            "ORD_UNPR": "0",
        }
        hashkey = self._hashkey(payload)
        tr_id = self.tr_ids["buy"] if order_type == "BUY" else self.tr_ids["sell"]

        data = self._request(
            "POST",
            ORDER_CASH_PATH,
            tr_id,
            json_body=payload,
            extra_headers={"hashkey": hashkey},
        )
        return _parse_order_response(data, order_type, symbol, price, quantity)

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        _, _, account_no = kis_auth.get_credentials(self.mode)
        cano, acnt_prdt_cd = _split_account_no(account_no)
        today = datetime.now().strftime("%Y%m%d")

        data = self._request(
            "GET",
            ORDER_STATUS_PATH,
            self.tr_ids["order_status"],
            params={
                "CANO": cano,
                "ACNT_PRDT_CD": acnt_prdt_cd,
                "INQR_STRT_DT": today,
                "INQR_END_DT": today,
                "SLL_BUY_DVSN_CD": "00",
                "INQR_DVSN": "00",
                "PDNO": "",
                "CCLD_DVSN": "00",
                "ORD_GNO_BRNO": "",
                "ODNO": order_id,
                "INQR_DVSN_3": "00",
                "INQR_DVSN_1": "",
                "CTX_AREA_FK100": "",
                "CTX_AREA_NK100": "",
            },
        )
        return _parse_order_status_response(data, order_id)

    def is_market_open(self) -> bool:
        return market_hours.is_market_open()
