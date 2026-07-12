# Tag: testfile
# Path: /Users/hodduk/Documents/git/coinet/tests/adapters/test_kis_adapter.py
"""
KIS 어댑터 응답 파싱 단위 테스트 (fixture 기반) - API 키 불필요

KIS 공식 문서의 응답 예시를 본떠 만든 fixture JSON으로 _parse_* 순수 함수를 검증한다.
실제 필드명은 7/6 키 발급 후 실 응답으로 재검증 필요 (TODO 표시된 부분 참고).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.adapters.kis.kis_adapter import (
    KISAdapter,
    KISOrderError,
    _parse_balance_response,
    _parse_ohlcv_response,
    _parse_order_response,
    _parse_order_status_response,
    _parse_price_response,
    _split_account_no,
)


# ──────────────────────────────────────────────
# fixtures (KIS 공식 문서 응답 예시를 단순화한 것)
# ──────────────────────────────────────────────

FIXTURE_PRICE_RESPONSE = {
    "rt_cd": "0",
    "msg_cd": "MCA00000",
    "msg1": "정상처리 되었습니다.",
    "output": {
        "iscd_stat_cls_code": "55",
        "stck_prpr": "78500",
        "prdy_vrss": "1200",
        "prdy_vrss_sign": "2",
        "rprs_mrkt_kor_name": "KOSPI",
    },
}

FIXTURE_BALANCE_RESPONSE = {
    "rt_cd": "0",
    "msg1": "정상처리 되었습니다.",
    "output1": [
        {
            "pdno": "005930",
            "prdt_name": "삼성전자",
            "hldg_qty": "10",
            "pchs_avg_pric": "75000",
            "evlu_amt": "785000",
        },
        {
            # 보유수량 0인 종목은 holdings에서 제외되어야 함
            "pdno": "000660",
            "prdt_name": "SK하이닉스",
            "hldg_qty": "0",
            "pchs_avg_pric": "0",
            "evlu_amt": "0",
        },
    ],
    "output2": [
        {
            "dnca_tot_amt": "1500000",
            "tot_evlu_amt": "2285000",
        }
    ],
}

FIXTURE_ORDER_SUCCESS_RESPONSE = {
    "rt_cd": "0",
    "msg_cd": "APBK0013",
    "msg1": "주문 전송 완료 되었습니다.",
    "output": {
        "KRX_FWDG_ORD_ORGNO": "06010",
        "ODNO": "0000012345",
        "ORD_TMD": "121212",
    },
}

FIXTURE_ORDER_REJECTED_RESPONSE = {
    "rt_cd": "1",
    "msg_cd": "APBK0918",
    "msg1": "매매 불가능한 상품입니다.",
    "output": {},
}

# 일봉(국내주식기간별시세) 응답 - output2는 실제 KIS 응답처럼 최신순(내림차순)으로 배치
# (파싱 함수가 정렬 순서에 의존하지 않고 날짜 오름차순으로 재정렬하는지 검증)
FIXTURE_OHLCV_RESPONSE = {
    "rt_cd": "0",
    "msg1": "정상처리 되었습니다.",
    "output2": [
        {
            "stck_bsop_date": "20260703",
            "stck_oprc": "78000",
            "stck_hgpr": "79000",
            "stck_lwpr": "77500",
            "stck_clpr": "78500",
            "acml_vol": "1200000",
        },
        {
            "stck_bsop_date": "20260702",
            "stck_oprc": "77000",
            "stck_hgpr": "78200",
            "stck_lwpr": "76800",
            "stck_clpr": "78000",
            "acml_vol": "1100000",
        },
        {
            "stck_bsop_date": "20260701",
            "stck_oprc": "76500",
            "stck_hgpr": "77200",
            "stck_lwpr": "76000",
            "stck_clpr": "77000",
            "acml_vol": "900000",
        },
    ],
}

FIXTURE_ORDER_STATUS_RESPONSE = {
    "rt_cd": "0",
    "msg1": "정상처리 되었습니다.",
    "output1": [
        {
            "odno": "0000012345",
            "ord_qty": "10",
            "tot_ccld_qty": "10",
            "tot_ccld_amt": "785000",
        }
    ],
}


# ──────────────────────────────────────────────
# _parse_price_response
# ──────────────────────────────────────────────


def test_parse_price_response_success():
    price = _parse_price_response(FIXTURE_PRICE_RESPONSE)
    assert price == 78500.0


def test_parse_price_response_missing_field_raises():
    try:
        _parse_price_response({"output": {}})
        assert False, "should have raised"
    except KISOrderError:
        pass


# ──────────────────────────────────────────────
# _parse_balance_response
# ──────────────────────────────────────────────


def test_parse_balance_response():
    balance = _parse_balance_response(FIXTURE_BALANCE_RESPONSE)
    assert balance["cash"] == 1500000.0
    assert balance["total_evaluation"] == 2285000.0
    assert balance["holdings"] == {"005930": 10.0}  # 0주 보유 종목은 제외


def test_parse_balance_response_empty():
    balance = _parse_balance_response({"output1": [], "output2": []})
    assert balance == {"cash": 0.0, "total_evaluation": 0.0, "holdings": {}}


# ──────────────────────────────────────────────
# _parse_order_response
# ──────────────────────────────────────────────


def test_parse_order_response_success():
    result = _parse_order_response(
        FIXTURE_ORDER_SUCCESS_RESPONSE, "BUY", "005930", price=78500.0, quantity=10
    )
    assert result.success is True
    assert result.order_id == "0000012345"
    assert result.status == "ACCEPTED"
    assert result.amount == 785000.0
    assert result.fee > 0


def test_parse_order_response_rejected():
    result = _parse_order_response(
        FIXTURE_ORDER_REJECTED_RESPONSE, "BUY", "005930", price=78500.0, quantity=10
    )
    assert result.success is False
    assert result.status == "REJECTED"
    assert result.quantity == 0.0
    assert result.amount == 0.0
    assert result.fee == 0.0
    assert "매매 불가능" in result.message


def test_parse_order_response_buy_vs_sell_fee_asymmetry():
    buy_result = _parse_order_response(
        FIXTURE_ORDER_SUCCESS_RESPONSE, "BUY", "005930", price=78500.0, quantity=10
    )
    sell_result = _parse_order_response(
        FIXTURE_ORDER_SUCCESS_RESPONSE, "SELL", "005930", price=78500.0, quantity=10
    )
    assert sell_result.fee > buy_result.fee


# ──────────────────────────────────────────────
# _parse_order_status_response
# ──────────────────────────────────────────────


def test_parse_order_status_found():
    status = _parse_order_status_response(FIXTURE_ORDER_STATUS_RESPONSE, "0000012345")
    assert status["status"] == "FILLED"
    assert status["filled_qty"] == 10.0
    assert status["filled_amount"] == 785000.0


def test_parse_order_status_not_found():
    status = _parse_order_status_response(FIXTURE_ORDER_STATUS_RESPONSE, "9999999999")
    assert status["status"] == "NOT_FOUND"


# ──────────────────────────────────────────────
# _split_account_no
# ──────────────────────────────────────────────


def test_split_account_no_with_dash():
    cano, acnt_prdt_cd = _split_account_no("12345678-01")
    assert cano == "12345678"
    assert acnt_prdt_cd == "01"


def test_split_account_no_without_dash():
    cano, acnt_prdt_cd = _split_account_no("1234567801")
    assert cano == "12345678"
    assert acnt_prdt_cd == "01"


def test_split_account_no_missing_raises():
    from src.adapters.kis import auth as kis_auth

    try:
        _split_account_no(None)
        assert False, "should have raised"
    except kis_auth.KISAuthError:
        pass


# ──────────────────────────────────────────────
# 0주 주문 거부 (API 호출 없이, 키 불필요)
# ──────────────────────────────────────────────


def test_buy_market_rejects_zero_quantity(monkeypatch):
    monkeypatch.setenv("KIS_MODE", "paper")
    adapter = KISAdapter(mode="paper")
    # 실제 API를 호출하지 않도록 현재가 조회만 오버라이드 (키 없이 테스트 가능해야 함)
    adapter.get_current_price = lambda symbol: 100_000.0

    result = adapter.buy_market("005930", amount_krw=50_000)  # 가격보다 적은 금액 -> 0주

    assert result.success is False
    assert result.status == "REJECTED"
    assert result.quantity == 0.0
    assert "0주" in result.message


def test_sell_market_rejects_zero_quantity(monkeypatch):
    monkeypatch.setenv("KIS_MODE", "paper")
    adapter = KISAdapter(mode="paper")
    adapter.get_current_price = lambda symbol: 100_000.0

    result = adapter.sell_market("005930", quantity=0)

    assert result.success is False
    assert result.status == "REJECTED"
    assert result.quantity == 0.0


def test_kis_adapter_init_does_not_require_api_keys(monkeypatch):
    """어댑터 생성 자체는 키 없이 가능해야 한다 (첫 API 호출 시점에만 에러)"""
    monkeypatch.delenv("KIS_PAPER_APP_KEY", raising=False)
    monkeypatch.delenv("KIS_PAPER_APP_SECRET", raising=False)
    adapter = KISAdapter(mode="paper")
    assert adapter.mode == "paper"
    assert adapter.base_url.endswith(":29443")


def test_kis_adapter_get_current_price_without_keys_raises(monkeypatch):
    """키 없이 실제 API를 호출하면(오버라이드 안 한 경우) 명확한 에러가 나야 한다"""
    from src.adapters.kis import auth as kis_auth

    monkeypatch.delenv("KIS_PAPER_APP_KEY", raising=False)
    monkeypatch.delenv("KIS_PAPER_APP_SECRET", raising=False)
    adapter = KISAdapter(mode="paper")

    try:
        adapter.get_current_price("005930")
        assert False, "should have raised due to missing API keys"
    except kis_auth.KISAuthError:
        pass


# ──────────────────────────────────────────────
# _parse_ohlcv_response / get_ohlcv (일봉 조회, W1-3)
# ──────────────────────────────────────────────


def test_parse_ohlcv_response_returns_sorted_ascending():
    df = _parse_ohlcv_response(FIXTURE_OHLCV_RESPONSE)
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert len(df) == 3
    # 응답은 최신순(내림차순)이었으나 오름차순(과거 -> 최신)으로 재정렬되어야 함
    assert list(df.index.strftime("%Y%m%d")) == ["20260701", "20260702", "20260703"]
    assert df.iloc[-1]["close"] == 78500.0
    assert df.iloc[0]["close"] == 77000.0


def test_parse_ohlcv_response_empty_output2():
    df = _parse_ohlcv_response({"rt_cd": "0", "output2": []})
    assert df.empty
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


def test_parse_ohlcv_response_rejected_raises():
    try:
        _parse_ohlcv_response({"rt_cd": "1", "msg1": "조회 실패"})
        assert False, "should have raised"
    except KISOrderError:
        pass


def test_get_ohlcv_uses_request_and_trims_to_count(monkeypatch):
    """get_ohlcv는 _request 응답을 파싱해 DataFrame으로 반환하고 count로 자른다 (키 불필요)"""
    monkeypatch.setenv("KIS_MODE", "paper")
    adapter = KISAdapter(mode="paper")
    adapter._request = lambda *args, **kwargs: FIXTURE_OHLCV_RESPONSE

    df = adapter.get_ohlcv("005930", count=2)

    assert len(df) == 2
    # count=2로 잘랐으므로 가장 오래된 20260701은 제외되고 최신 2개만 남아야 함
    assert list(df.index.strftime("%Y%m%d")) == ["20260702", "20260703"]
