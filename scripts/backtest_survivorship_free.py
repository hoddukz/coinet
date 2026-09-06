# Tag: util (삭제 가능 - 1회성 리서치 스크립트, 결론은 보고서/워크로그에 기록 후 재실행용으로만 보관)
# Path: /Users/hodduk/Documents/git/coinet/scripts/backtest_survivorship_free.py

r"""
Point-in-Time(생존편향 제거) 유니버스 재검증 — 로컬 CSV 전용, 네트워크 호출 0건.

배경(docs/work_order/LONG-STRATEGY-DECISION.md): 지금까지 모든 백테스트가 "오늘
(실행 시점) 기준 시총 상위 N종목"을 과거에 그대로 적용해왔다. 망하거나 상장폐지된
기업은 애초에 후보 명단에 없어 B&H·적립식 계열의 수익률이 과대평가됐을 가능성이
크다 — 외부 AI 2곳 모두 "절대 수익률 12~16%는 통계적 착시"로 판정(위 문서 참조).
이 스크립트는 그 지적을 검증한다.

이 버전(2026-09-06)은 이전 시도(FinanceDataReader 네트워크 호출판)가 다운로드
대기로 멈춰 폐기된 뒤, **로컬에 이미 수집된 CSV만 읽어** 완전히 새로 작성했다.
FinanceDataReader/네트워크 호출은 이 파일 어디에도 없다(아래 [재사용] 절의
backtest_long_strategies 등은 import는 하되, 그 안의 네트워크 함수
select_universe()/load_symbol()/fdr.DataReader()는 절대 호출하지 않는다 — 순수
계산 함수만 골라 쓴다).

데이터 위치: --data-dir 인자(기본값 아래 DEFAULT_DATA_DIR).
  - {DATA_DIR}/_universe.csv : Symbol(6자리), Name, Market, Marcap, DelistingDate,
    Reason, ListingDate. 943 현재상장 + 155 상폐 = 1098종목(전부 KOSPI).
  - {DATA_DIR}/{Symbol}.csv  : 일봉. index_col=0 parse_dates=True,
    컬럼 Open,High,Low,Close,Volume,Change.

─────────────────────────────────────────────────────────────
재사용 (기존 스크립트에서 그대로 import, 순수 계산 함수만 — 네트워크 함수는 호출
안 함. 다른 소스 파일은 이 스크립트 실행 중 한 줄도 수정하지 않는다)
─────────────────────────────────────────────────────────────
  scripts/backtest_long_strategies.py (bls):
    - bls.bkl.compute_indicators()  : RSI(14)/BB(20,2std)/MA100/MA60 (순수, close
      Series만 받음).
    - bls.SL_PCT/TP_PCT/SELL_RSI/POSITION_KRW/BUY_FEE_RATE/SELL_FEE_RATE/TAX_RATE
      : 수수료·전략 상수. bls.PULLBACK_BB_PCT/PULLBACK_RSI_THRESH/PULLBACK_MA_PERIOD
      : 눌림목 임계값.
    - bls.summarize_equity() / bls.fmt() : 집계·서식.
    - 유니버스 선정(select_universe)과 종목 로드(load_symbol)는 내부에서
      fdr.DataReader/StockListing을 호출하므로 **사용 금지** — 이 스크립트는
      로컬 CSV로 그 두 함수를 대체한다(아래 [신규구현] load_universe_csv/
      load_symbol_csv).
  scripts/backtest_long_crisis.py (blc):
    - blc.build_portfolio_equity() : 여러 심볼(또는 여러 "멤버십 구간 체인")
      자본곡선을 날짜 기준 outer-join 합산(순수 함수, dict[str,(dates,equity)]만
      받음).
  scripts/backtest_trend_optimize.py (bto):
    - bto.rolling_window_cagrs() / bto.summarize_cagr_distribution() : 시작시점
      무작위화(3년 보유, 20거래일 간격) — 순수 함수, (dates_ts, equity) 배열만 받음.
    - bto.STEP_TRADING_DAYS
  scripts/backtest_blend_dca.py (bdc):
    - bdc.build_blend_curve() : 두 자본곡선을 목표비중대로 섞는 순수 함수(혼합
      50:50에 사용). 하락가중적립 시뮬레이터(run_dca_dip_weighted)는 재사용하지
      않고 아래 [신규구현]에서 거래량/유동성 게이팅을 추가해 새로 작성했다(이유는
      [신규구현] 절 참조).

이 세 모듈(bls/blc/bto/bdc)을 import하는 것 자체는 네트워크를 타지 않는다(단순
`import FinanceDataReader as fdr` 문은 패키지 로드일 뿐 API 호출이 아님) —
문제가 되는 것은 그 안의 특정 "함수 호출"이고, 이 스크립트는 그 함수들을 절대
호출하지 않는다.

─────────────────────────────────────────────────────────────
신규구현 (이 스크립트에서 새로 작성 — 로컬 데이터 대응 + 필수 구현 조건 반영)
─────────────────────────────────────────────────────────────
[데이터 로드]
  - load_universe_csv() : _universe.csv 로드, Symbol 6자리 zero-pad, 날짜 파싱.
  - load_symbol_csv()   : {Symbol}.csv 로드(로컬 파일, 네트워크 없음).
  - is_preferred_name() : 우선주 판별 정규식. bls.PREFERRED_NAME_PATTERN
    (r".*[0-9]?우(\(B\))?B?$")은 "CJ4우(전환)"처럼 괄호 안이 한글(전환)인 경우를
    놓쳐(원 패턴은 "(B)"만 리터럴 매치) 이 로컬 데이터셋에서 실측 검증 후
    r".*\d*우(\(.*\))?[A-Za-z]?$" 로 일반화했다(괄호 안 임의 문자열 허용, 끝
    글자도 B 외 알파벳 1개까지 허용 — 예: "…3우C"). 검증: 로컬 1098종목 전수
    검사 결과 111종목 매치, "우"가 이름에 들어가지만 접미사가 아닌 17종목
    (우리금융지주/한국항공우주/대우건설 등)은 전부 오매치 없이 제외됨을 확인.
  - build_pool()        : 전처리(우선주 제외) 후 Source(CURRENT/DELISTED) +
    파산성/합병 분류(classify_delisting_reason) 부여.
  - classify_delisting_reason() : Reason 키워드 매칭(스펙 명시 방식). "해산 사유
    발생"만 예외 처리 — 아래 [분류 방법] 참조.
  - prepare_symbol_arrays() : bls.bkl.compute_indicators 재사용 + MA200/
    running_high(look-ahead 방지 shift(1).cummax())/turnover(종가×거래량)/
    turnover_ma20(20거래일 이동평균, 매수시점 유동성 필터용)를 추가 계산.
  - build_reference_calendar() : 별도 KOSPI 지수 파일이 로컬에 없어(수집 범위
    밖), 가장 이력이 긴 종목(005930, 2014-06~현재 3000봉)의 실제 거래일
    시퀀스를 시장 캘린더 대용으로 사용(KOSPI 전종목이 개장일을 공유하므로
    대형주 캘린더로 대체 가능 — 개별 종목의 거래정지와 시장 전체 휴장은 별개).

[국면(regime) 미사용] bls.run_pullback()/run_trend() 소스를 대조한 결과, regime
  인자는 거래 기록의 메타데이터(entry_regime)로만 저장되고 진입/청산 판단
  로직에는 전혀 쓰이지 않는다(entry_signal/exit_reason 함수 어디에도 regime
  파라미터가 없음). 이 스크립트는 국면별 성적을 출력하지 않으므로, KOSPI 지수
  데이터 없이 regime 배열 전부를 "unknown"으로 채운 더미로 대체해도 결과에
  영향이 없다(로직 영향 0 — 소스 대조로 확인, 네트워크 호출 회피가 유일한 목적).

[필수 구현 조건 매핑]
  1) 상장기간 준수 : 각 종목 배열은 로컬 CSV의 실제 첫 거래일부터 시작(상장 전
     데이터가 애초에 없음) + delisting_date 이후는 eligible_at()이 배제.
     ListingDate가 있는 경우도 실측 결과 CSV 시작일이 상장일과 사실상 동일하거나
     그 이후(FDR 3000봉 상한으로 오래된 종목은 이력이 짧게 잘림)라 이중 체크
     불필요 — 가격배열의 실제 범위가 곧 상장기간의 상한선.
  2) Volume>0 체결 조건 : 아래 [거래량+유동성 게이팅] 절 참조 — 신규 시뮬레이터
     run_bnh_v/run_pullback_v/run_trend_v/run_dca_v/run_dip_weighted_v 전부에
     반영.
  3) 시점별 유동성 필터 : LIQUIDITY_FLOOR_KRW(기본 5억원) — 직전 20거래일 평균
     거래대금이 이 값 미만이면 그날은 "매수 불가"(매도는 거래량>0이면 허용,
     유동성 필터는 매수에만 적용 — 스펙 문구 "매수 시점 기준" 그대로).
  4) 상폐 사유별 분기 : classify_delisting_reason() + build_membership_segments()
     의 조기종료 로직(DELIST_BANKRUPT_NODATA/DELIST_BANKRUPT_PRICED/
     DELIST_MERGER).
  5) 시작일 2015-01-01 : --start 기본값.

[거래량+유동성 게이팅 — 신규 시뮬레이터의 핵심 설계]
  entry_ok[i]  = (volume[i] > 0) AND (turnover_ma20[i] >= LIQUIDITY_FLOOR_KRW)
  exit_ok[i]   = (volume[i] > 0)   (청산엔 유동성 하한 미적용 — 스펙이 매수시점
                 기준만 명시했고, "거래정지만 아니면 팔 수는 있어야 정상"이라는
                 상식과도 부합)
  - PULLBACK/TREND의 SL/TP/RSI/MA200이탈 같은 "레벨 조건"(그날의 가격이 특정
    기준을 넘었는가)은 매일 새로 평가되므로 exit_ok가 false인 날은 그냥 "그날은
    청산 안 함, 포지션 유지"로 자연히 다음 날 재평가된다(별도 pending 상태 불필요
    — 조건이 계속 참이면 다음 유동성 있는 날 청산됨).
  - TREND의 MA200 상향/하향 "돌파"는 전일 대비 오늘의 엣지 조건(pc<=pm and c>m)
    이라 게이팅으로 그날을 건너뛰면 신호 자체가 사라진다 — pending_entry/
    pending_exit 플래그로 "돌파는 이미 발생, entry_ok/exit_ok만 기다리는 중"
    상태를 보존하고, 그사이 가격이 다시 반대로 넘어가면(즉 돌파가 무효화되면)
    대기를 취소한다(run_trend_v 내부 주석 참조).
  - DCA/DIP_WEIGHTED(월별 정액/하락가중 매수)는 "이번 달 아직 매수 안 함" 상태를
    유지한 채 entry_ok인 날까지 하루씩 대기하다가 그 날 매수한다. 그 달 전체에
    entry_ok인 날이 하나도 없으면 그 달 매수는 통째로 건너뛰고(마지막으로 매수한
    달 갱신 안 함) 다음 달에도 계속 "아직 못 산 상태"로 대기 — 다음에 entry_ok인
    날이 오면 그날 매수하고 그 시점의 (year,month)를 "매수 완료 달"로 기록한다.
  - B&H(run_bnh_v)의 최초 진입도 entry_ok인 첫날까지 대기(그 전까지는 현금
    보유, equity는 POSITION_KRW 그대로).
  - 이 게이팅은 "포지션 보유 중 신호"에만 적용한다. 리밸런싱 랭킹이탈/합병상폐로
    인한 "강제 청산"(finalize_segment_equity, 스펙 항목4가 이미 규칙을 명시)은
    거래량과 무관하게 그 구간 마지막 종가로 처리한다 — 강제청산은 "신호 오판"이
    아니라 관리종목 지정 등 행정적 이벤트라 항목2의 "손절이 체결된 것처럼
    보이는 착시" 문제와 별개이고, 항목4 규칙과 상충하지 않기 위한 명시적
    범위한정(문서화된 결정).

[분류 방법] 파산성 vs 정상종료 — Reason 키워드 매칭(로컬 데이터에 실측 존재하는
  15개 Reason 문자열 전수 대조로 아래 키워드셋 확정, main() 출력 [분류] 절에서
  전체 분류표 출력):
  BANKRUPT_KEYWORDS = 감사(의견거절/부적정/한정 전부 포함) / 자본전액잠식 / 부도 /
    파산 / 시가총액 미달 / 매출액 미달 / 기업의 계속성(계속기업 존속 의문) /
    미제출(공시서류 미제출) / 주식분포(주식분포요건 미충족)
  MERGER_KEYWORDS  = 합병 / 완전자회사화 / 신청에 의한 상장폐지 / 존속기간 만료
  예외 "해산 사유 발생"(42건, 두 키워드셋 모두 불포함): 이 사유 하나로 삼성물산·
    SK·우리금융 같은 명백한 지주사 전환/합병과, 법정관리행 한진해운이 섞여 있어
    문자열만으로 구분 불가(실측 확인). 로컬 데이터엔 상폐 상세 사유서(구
    ArrantEnforceDate 같은 정리매매 여부 필드)가 없어, 대신 "역사적 최고종가 대비
    마지막 종가 비율"로 구분한다: ratio = last_close / hist_max_close.
    실측(42건 전수 계산): 한진해운만 ratio=0.09%(사실상 전손)로 압도적으로
    낮고, 그다음으로 낮은 건도 6.8%(한국ANKOR유전, 정상적 유가 하락 반영)라 두
    값 사이에 큰 간격이 있음 — DISSOLUTION_BANKRUPT_RATIO=2%를 경계로 쓰면
    한진해운 1건만 정확히 파산성으로 분리되고 나머지 41건(전부 지주사 전환/
    합병류)은 정상종료로 분류됨(오분류 0건, 42건 전수 육안 대조 완료).
  주의: 이 2% 경계는 "이 로컬 데이터셋 42건"에서 검증된 것이며, 재수집 등으로
  표본이 달라지면 재검증 필요(일반 법칙이 아님을 명시).

[대안 기준] 시가총액 대신 거래대금(종가×거래량) 이동평균 사용 — 과거 시점의
  시가총액(주가×상장주식수) 재구성에 필요한 과거 상장주식수 이력이 로컬 데이터에
  없음(Marcap 컬럼은 상폐종목 전부 NaN, 현재상장 종목도 "오늘" 시점 값 하나뿐).
  멤버십(유니버스 B) 선정엔 60거래일 이동평균, 매수시점 유동성 필터엔 20거래일
  이동평균을 쓴다(스펙이 두 용도를 구분해 명시 — [필수 구현 조건] 3번 vs
  [유니버스 구성] 절).

[유니버스 A 구성 — 이번 스펙 변경사항] 이 작업 지시서는 유니버스A도 "오늘 기준
  거래대금 상위 100"으로 명시(이전 문서 LONG-STRATEGY-DECISION.md의 "시총 상위"와
  다름 — A/B를 같은 랭킹 지표로 비교해야 그 차이가 순전히 "생존편향 유무"에서만
  오도록 통제하기 위함으로 판단, 스펙 원문 그대로 구현). "오늘"은 로컬 데이터의
  각 종목 자체 마지막 거래일 기준(전종목 공통 달력 재동기화는 하지 않음 — 종목별
  최신 파일 시점 차이는 최대 1거래일 이내로 무시 가능).

[한계] 후보풀이 이 로컬 스냅샷(1098종목: 현재상장 943 + 상폐 155, 우선주 제외 후
  약 943+ish)에 한정된다 — 이 스냅샷 수집 시점 이후 추가로 상폐된 종목이나,
  수집 시점 이전에 상폐됐지만 이 스냅샷에 없는 종목은 반영 불가. 다만 네트워크
  버전의 "오늘 시총 상위 M ∪ 상폐 후보"보다는 후보풀이 훨씬 넓다(현재상장 전종목
  포함, "오늘 순위 밖으로 밀린 과거 상위권 종목"도 포함) — 이 점은 이전 버전 대비
  개선.

CLI:
  python scripts/backtest_survivorship_free.py
      [--data-dir ...] [--start 2015-01-01] [--membership-top-n 100]
      [--liquidity-floor-krw 500000000] [--dca-monthly 100000]
      [--holding-years 3] [--slippage-bps 0,10,20] [--min-bars-a 500]
      [--symbols 005930,000660,...] [--spot-check-symbol 000800]

읽기 전용: 로컬 CSV 파일 쓰기 없음. 표준출력(결과)/표준에러(진행상황)만 사용.
"""

import argparse
import contextlib
import io
import os
import re
import sys
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, SCRIPTS_DIR)

# bls import 시 backtest_kis_long(bkl) 임포트의 부수효과로 표준출력에 한 줄이
# 섞여 들어온다(프로덕션 코드 src/filters/trend_filter.py, 수정 금지) — bls 자체
# docstring에 문서화된 현상. 이 스크립트도 표준출력을 결과표 전용으로 쓰므로 동일하게
# 무해하게 흡수한다. 이 import 문 자체는 네트워크를 타지 않는다(패키지 로드일 뿐).
with contextlib.redirect_stdout(io.StringIO()):
    import backtest_long_strategies as bls  # noqa: E402  (재사용: 지표계산/상수/집계, 순수함수만 호출)
import backtest_long_crisis as blc  # noqa: E402  (재사용: 포트폴리오 합산, 순수함수)
import backtest_trend_optimize as bto  # noqa: E402  (재사용: 시작시점무작위화, 순수함수)
import backtest_blend_dca as bdc  # noqa: E402  (재사용: 혼합블렌드, 순수함수)

fmt = bls.fmt

# ──────────────────────────────────────────────
# 상수
# ──────────────────────────────────────────────

DEFAULT_DATA_DIR = (
    "/private/tmp/claude-501/-Users-hodduk-Documents-git-coinet/"
    "ecfe4310-d164-491b-bb97-dd64925e3daf/scratchpad/kospi_csv/csv"
)
UNIVERSE_FILE = "_universe.csv"
REFERENCE_CALENDAR_SYMBOL = "005930"  # 시장 개장일 캘린더 대용(가장 긴 이력, [신규구현] 참조)

MEMBER_RANK_WINDOW = 60      # 유니버스B 멤버십 랭킹(거래대금 상위 선정)용 이동평균 창
LIQUIDITY_WINDOW = 20        # 매수시점 유동성 필터용 이동평균 창(스펙 항목3)
LIQUIDITY_FLOOR_KRW_DEFAULT = 500_000_000.0  # 5억원(스펙 예시값 채택, main()에서 근거 재출력)
BANKRUPT_NODATA_GAP_DAYS = 30
DISSOLUTION_BANKRUPT_RATIO = 0.02  # [분류 방법] "해산 사유 발생" 예외 처리 경계값(실측 검증됨)

SPAC_NAME_PATTERN = re.compile(r"스팩|기업인수목적|SPAC", re.IGNORECASE)
# [신규구현] is_preferred_name 참조 — bls.PREFERRED_NAME_PATTERN을 로컬 데이터로 일반화
PREFERRED_NAME_PATTERN = re.compile(r".*\d*우(\(.*\))?[A-Za-z]?$")

BANKRUPT_KEYWORDS = [
    "감사", "자본전액잠식", "부도", "파산", "시가총액 미달", "매출액 미달",
    "기업의 계속성", "미제출", "주식분포",
]
MERGER_KEYWORDS = ["합병", "완전자회사화", "신청에 의한 상장폐지", "존속기간 만료"]

STRATEGY_ORDER = ["BH", "PULLBACK", "TREND", "DCA", "DIP_WEIGHTED", "MIXED5050"]
STRATEGY_LABELS = {
    "BH": "B&H(벤치마크)",
    "PULLBACK": "눌림목(현행)",
    "TREND": "추세추종(MA200)",
    "DCA": "정액적립(매월)",
    "DIP_WEIGHTED": "하락가중적립(최대3배)",
    "MIXED5050": "혼합50:50(B&H+추세추종, 연1회 리밸런싱)",
}
BASE_STRATEGY_ORDER = ["BH", "PULLBACK", "TREND", "DCA", "DIP_WEIGHTED"]  # 종목별 슬롯으로 직접 실행하는 5개


# ──────────────────────────────────────────────
# 슬리피지(수수료 가산) — 이 모듈 자체 상수를 실행 중에만 임시 인상(원본 파일 미변경)
# ──────────────────────────────────────────────

FEES = {"buy": bls.BUY_FEE_RATE, "sell": bls.SELL_FEE_RATE, "tax": bls.TAX_RATE}


@contextlib.contextmanager
def patched_fees(extra_bps: float):
    extra = extra_bps / 10000.0
    orig = dict(FEES)
    try:
        FEES["buy"] = orig["buy"] + extra
        FEES["sell"] = orig["sell"] + extra
        yield
    finally:
        FEES.update(orig)


# ──────────────────────────────────────────────
# 분류: 파산성 vs 정상종료
# ──────────────────────────────────────────────


def classify_delisting_reason(reason: str, ratio_last_to_histmax: Optional[float]) -> str:
    reason = reason or ""
    if any(k in reason for k in BANKRUPT_KEYWORDS):
        return "BANKRUPT"
    if any(k in reason for k in MERGER_KEYWORDS):
        return "MERGER"
    if "해산" in reason:
        if ratio_last_to_histmax is not None and ratio_last_to_histmax < DISSOLUTION_BANKRUPT_RATIO:
            return "BANKRUPT"
        return "MERGER"
    return "MERGER"  # 로컬 데이터 15종 Reason 전수 검증 결과 이 분기로 빠지는 사례 없음(안전 기본값)


def is_preferred_name(name: str) -> bool:
    return bool(PREFERRED_NAME_PATTERN.match(str(name)))


# ──────────────────────────────────────────────
# 로컬 데이터 로드
# ──────────────────────────────────────────────


def load_universe_csv(data_dir: str) -> pd.DataFrame:
    path = os.path.join(data_dir, UNIVERSE_FILE)
    df = pd.read_csv(path, dtype={"Symbol": str})
    df["Symbol"] = df["Symbol"].str.zfill(6)
    df["DelistingDate"] = pd.to_datetime(df["DelistingDate"], errors="coerce")
    df["ListingDate"] = pd.to_datetime(df["ListingDate"], errors="coerce")
    return df


def load_symbol_csv(data_dir: str, symbol: str) -> Optional[pd.DataFrame]:
    path = os.path.join(data_dir, f"{symbol}.csv")
    if not os.path.exists(path):
        return None
    try:
        df = pd.read_csv(path, index_col=0, parse_dates=True)
    except Exception:
        return None
    if df is None or df.empty or "Close" not in df.columns:
        return None
    return df


def compute_last_close_ratio(data_dir: str, symbol: str) -> Optional[float]:
    df = load_symbol_csv(data_dir, symbol)
    if df is None or df["Close"].isna().all():
        return None
    close = df["Close"].astype(float)
    hist_max = close.max()
    if hist_max is None or hist_max <= 0:
        return None
    return float(close.iloc[-1]) / float(hist_max)


def build_pool(universe: pd.DataFrame, data_dir: str, override_symbols: Optional[List[str]]) -> pd.DataFrame:
    if override_symbols:
        return pd.DataFrame({
            "Symbol": override_symbols, "Name": override_symbols, "Source": "CURRENT",
            "DelistingDate": pd.NaT, "DelistClass": None, "Reason": None, "ListingDate": pd.NaT,
        })
    df = universe.copy()
    is_pref = df["Name"].astype(str).apply(is_preferred_name)
    is_spac = df["Name"].astype(str).str.contains(SPAC_NAME_PATTERN, na=False)
    df = df[~is_pref & ~is_spac].reset_index(drop=True)
    df["Source"] = np.where(df["DelistingDate"].isna(), "CURRENT", "DELISTED")

    delist_classes = []
    for _, r in df.iterrows():
        if r["Source"] != "DELISTED":
            delist_classes.append(None)
            continue
        reason = r["Reason"] if isinstance(r["Reason"], str) else ""
        ratio = compute_last_close_ratio(data_dir, r["Symbol"]) if "해산" in reason else None
        delist_classes.append(classify_delisting_reason(reason, ratio))
    df["DelistClass"] = delist_classes
    return df


# ──────────────────────────────────────────────
# 지표 준비
# ──────────────────────────────────────────────


def prepare_symbol_arrays(df: pd.DataFrame, row: pd.Series) -> Dict:
    close_s = df["Close"].astype(float).ffill()
    vol_s = df["Volume"].astype(float).fillna(0.0) if "Volume" in df.columns else pd.Series(0.0, index=df.index)
    ind = bls.bkl.compute_indicators(close_s)
    ma200 = close_s.rolling(window=200).mean()
    running_high = close_s.shift(1).cummax()  # look-ahead 방지: "오늘"은 고점 계산에서 제외
    turnover = close_s * vol_s
    turnover_ma20 = turnover.rolling(window=LIQUIDITY_WINDOW, min_periods=LIQUIDITY_WINDOW).mean()
    regime_dummy = np.full(len(close_s), "unknown", dtype=object)  # [국면 미사용] 참조

    return {
        "dates": close_s.index.to_numpy(),
        "dates_ts": close_s.index,
        "close": close_s.to_numpy(),
        "volume": vol_s.to_numpy(),
        "rsi": ind["rsi"].to_numpy(),
        "bb_lower": ind["bb_lower"].to_numpy(),
        "ma100": ind["ma100"].to_numpy(),
        "ma200": ma200.to_numpy(),
        "running_high": running_high.to_numpy(),
        "turnover": turnover.to_numpy(),
        "turnover_ma20": turnover_ma20.to_numpy(),
        "regime": regime_dummy,
        "delisting_date": row["DelistingDate"] if pd.notna(row["DelistingDate"]) else pd.NaT,
        "delist_class": row["DelistClass"],
        "source": row["Source"],
        "name": row["Name"],
    }


def build_reference_calendar(data_dir: str, pool: pd.DataFrame) -> pd.DatetimeIndex:
    sym = REFERENCE_CALENDAR_SYMBOL if REFERENCE_CALENDAR_SYMBOL in set(pool["Symbol"]) else pool["Symbol"].iloc[0]
    df = load_symbol_csv(data_dir, sym)
    if df is None:
        raise RuntimeError(f"기준 캘린더 종목 {sym} 로드 실패 — --data-dir 확인 필요")
    return df.index


# ──────────────────────────────────────────────
# 리밸런싱 캘린더 + 거래대금 랭킹(유니버스B 멤버십 선정용, 60거래일)
# ──────────────────────────────────────────────


def build_rebalance_dates(calendar: pd.DatetimeIndex, start_date: pd.Timestamp) -> List[pd.Timestamp]:
    dates = [start_date]
    start_year = start_date.year if start_date.month == 1 else start_date.year + 1
    last_year = calendar[-1].year
    for y in range(start_year, last_year + 1):
        jan1 = pd.Timestamp(year=y, month=1, day=1)
        after = calendar[calendar >= jan1]
        if len(after) == 0:
            continue
        d = after[0]
        if d > dates[-1]:
            dates.append(d)
    return dates


def eligible_at(d: Dict, r_date: pd.Timestamp) -> Tuple[bool, Optional[int]]:
    dts = d["dates_ts"]
    idx = int(dts.searchsorted(r_date, side="right")) - 1
    if idx < 0:
        return False, None
    ddate = d["delisting_date"]
    if pd.notna(ddate) and ddate <= r_date:
        return False, None
    return True, idx


def compute_turnover_score(d: Dict, asof_idx: int, window: int = MEMBER_RANK_WINDOW) -> Optional[float]:
    lo = asof_idx - window + 1
    if lo < 0:
        return None
    seg = d["turnover"][lo:asof_idx + 1]
    if np.any(np.isnan(seg)) or np.all(seg == 0):
        return None
    return float(np.mean(seg))


# ──────────────────────────────────────────────
# 멤버십 구간(segment) 구축 — 유니버스B(Point-in-Time)
# ──────────────────────────────────────────────


def close_segment(finished: Dict[str, List[Dict]], sym: str, seg_open: Dict, end_idx: int, dts: pd.DatetimeIndex,
                   exit_type: str, extra: Optional[Dict] = None) -> None:
    rec = {
        "start_idx": seg_open["start_idx"], "end_idx": end_idx,
        "start_date": seg_open["start_date"], "end_date": dts[end_idx],
        "exit_type": exit_type,
    }
    if extra:
        rec.update(extra)
    finished.setdefault(sym, []).append(rec)


def build_membership_segments(
    symbol_arrays: Dict[str, Dict], rebalance_dates: List[pd.Timestamp], membership_top_n: int
) -> Tuple[Dict[str, List[Dict]], Dict[pd.Timestamp, List[str]]]:
    open_segments: Dict[str, Dict] = {}
    finished: Dict[str, List[Dict]] = {}
    membership_by_date: Dict[pd.Timestamp, List[str]] = {}
    prev_members = set()
    prev_r_date = None

    for r_date in rebalance_dates:
        if prev_r_date is not None:
            for sym in list(open_segments.keys()):
                d = symbol_arrays[sym]
                ddate = d["delisting_date"]
                if pd.notna(ddate) and prev_r_date < ddate <= r_date:
                    dts = d["dates_ts"]
                    idx = int(dts.searchsorted(ddate, side="right")) - 1
                    idx = max(idx, open_segments[sym]["start_idx"])
                    gap_days = (ddate - dts[idx]).days
                    if d["delist_class"] == "BANKRUPT":
                        etype = "DELIST_BANKRUPT_NODATA" if gap_days > BANKRUPT_NODATA_GAP_DAYS else "DELIST_BANKRUPT_PRICED"
                    else:
                        etype = "DELIST_MERGER"
                    close_segment(finished, sym, open_segments.pop(sym), idx, dts, etype,
                                  {"delisting_date": ddate, "reason_class": d["delist_class"]})
                    prev_members.discard(sym)

        scores: Dict[str, Tuple[float, int]] = {}
        for sym, d in symbol_arrays.items():
            ok, idx = eligible_at(d, r_date)
            if not ok:
                continue
            score = compute_turnover_score(d, idx)
            if score is None:
                continue
            scores[sym] = (score, idx)
        ranked = sorted(scores.items(), key=lambda kv: kv[1][0], reverse=True)
        members_k = [sym for sym, _ in ranked[:membership_top_n]]
        members_k_set = set(members_k)
        membership_by_date[r_date] = members_k

        for sym in members_k_set - prev_members:
            _, idx = scores[sym]
            open_segments[sym] = {"start_idx": idx, "start_date": symbol_arrays[sym]["dates_ts"][idx]}

        for sym in prev_members - members_k_set:
            if sym in open_segments:
                d = symbol_arrays[sym]
                dts = d["dates_ts"]
                idx = int(dts.searchsorted(r_date, side="right")) - 1
                idx = max(idx, open_segments[sym]["start_idx"])
                close_segment(finished, sym, open_segments.pop(sym), idx, dts, "RANK_DROP")

        prev_members = members_k_set
        prev_r_date = r_date

    for sym, seg in open_segments.items():
        d = symbol_arrays[sym]
        end_idx = len(d["dates_ts"]) - 1
        close_segment(finished, sym, seg, end_idx, d["dates_ts"], "STILL_MEMBER")

    return finished, membership_by_date


def full_history_segment(d: Dict, start_date: pd.Timestamp) -> List[Dict]:
    """유니버스A(리밸런싱 없음)용 — 종목당 [start_date, 데이터끝]을 단일 구간으로 취급."""
    dts = d["dates_ts"]
    n = len(dts)
    start_idx = int(dts.searchsorted(start_date, side="left"))
    if start_idx >= n:
        return []
    return [{"start_idx": start_idx, "end_idx": n - 1, "start_date": dts[start_idx],
              "end_date": dts[n - 1], "exit_type": "STILL_MEMBER"}]


# ──────────────────────────────────────────────
# 신규 전략 시뮬레이터 — 거래량>0 + 유동성 하한 게이팅 포함
# ──────────────────────────────────────────────


def _entry_ok(volume: np.ndarray, turnover_ma20: np.ndarray, i: int, floor_krw: float) -> bool:
    if volume[i] <= 0:
        return False
    t = turnover_ma20[i]
    if np.isnan(t):
        return False
    return t >= floor_krw


def _exit_ok(volume: np.ndarray, i: int) -> bool:
    return volume[i] > 0


def run_bnh_v(dates, close, volume, turnover_ma20, floor_krw) -> np.ndarray:
    n = len(close)
    equity = np.empty(n)
    entry_idx = None
    for i in range(n):
        if entry_idx is None:
            if _entry_ok(volume, turnover_ma20, i, floor_krw):
                entry_idx = i
        equity[i] = bls.POSITION_KRW if entry_idx is None else (
            bls.POSITION_KRW / (close[entry_idx] * (1 + FEES["buy"]))
        ) * close[i]
    return equity


def _pullback_entry_signal(r, bl, m, c) -> bool:
    if np.isnan(r):
        return False
    rsi_ok = r < bls.PULLBACK_RSI_THRESH
    near_bb = (not np.isnan(bl)) and bl > 0 and abs(c - bl) / bl <= bls.PULLBACK_BB_PCT
    above_ma = (not np.isnan(m)) and c > m
    return rsi_ok and near_bb and above_ma


def _pullback_exit_reason(profit_pct, r) -> Optional[str]:
    if profit_pct <= -bls.SL_PCT:
        return "SL"
    if profit_pct >= bls.TP_PCT:
        return "TP"
    if (not np.isnan(r)) and r > bls.SELL_RSI:
        return "RSI"
    return None


def run_pullback_v(dates, close, rsi, bb_lower, ma100, volume, turnover_ma20, floor_krw) -> np.ndarray:
    n = len(close)
    equity = np.empty(n)
    cash = bls.POSITION_KRW
    position = None
    for i in range(n):
        c = close[i]
        r = rsi[i]
        if position is None:
            equity[i] = cash
            if _pullback_entry_signal(r, bb_lower[i], ma100[i], c) and _entry_ok(volume, turnover_ma20, i, floor_krw):
                shares = cash / (c * (1 + FEES["buy"]))
                position = {"entry_price": c, "shares": shares, "capital": cash}
                equity[i] = shares * c
                cash = 0.0
        else:
            profit_pct = (c - position["entry_price"]) / position["entry_price"]
            reason = _pullback_exit_reason(profit_pct, r)
            if reason and _exit_ok(volume, i):
                proceeds = position["shares"] * c * (1 - FEES["sell"] - FEES["tax"])
                cash = proceeds
                equity[i] = cash
                position = None
            else:
                equity[i] = position["shares"] * c
    return equity


def run_trend_v(dates, close, ma200, volume, turnover_ma20, floor_krw) -> np.ndarray:
    n = len(close)
    equity = np.empty(n)
    cash = bls.POSITION_KRW
    position = None
    pending_entry = False
    pending_exit = False
    equity[0] = cash

    for i in range(1, n):
        c = close[i]
        pc = close[i - 1]
        m = ma200[i]
        pm = ma200[i - 1]
        warm = np.isnan(m) or np.isnan(pm)

        if position is None:
            equity[i] = cash
            if not warm:
                crossed_up = pc <= pm and c > m
                if crossed_up:
                    pending_entry = True
                elif pending_entry and c <= m:
                    pending_entry = False  # 대기 중 다시 이탈 -> 돌파 무효화
                if pending_entry and _entry_ok(volume, turnover_ma20, i, floor_krw):
                    shares = cash / (c * (1 + FEES["buy"]))
                    position = {"entry_price": c, "shares": shares, "capital": cash}
                    equity[i] = shares * c
                    cash = 0.0
                    pending_entry = False
        else:
            equity[i] = position["shares"] * c
            if not warm:
                crossed_down = pc >= pm and c < m
                if crossed_down:
                    pending_exit = True
                elif pending_exit and c >= m:
                    pending_exit = False  # 대기 중 다시 회복 -> 이탈 무효화
                if pending_exit and _exit_ok(volume, i):
                    proceeds = position["shares"] * c * (1 - FEES["sell"] - FEES["tax"])
                    cash = proceeds
                    equity[i] = cash
                    position = None
                    pending_exit = False
    return equity


def run_dca_v(dates, close, volume, turnover_ma20, floor_krw, monthly_krw: float) -> np.ndarray:
    n = len(close)
    equity = np.empty(n)
    dates_ts = pd.DatetimeIndex(dates)
    shares_total = 0.0
    total_invested = 0.0
    bought_month = None  # 마지막으로 "실제 매수 완료"한 (year, month)

    for i in range(n):
        ym = (dates_ts[i].year, dates_ts[i].month)
        if ym != bought_month and _entry_ok(volume, turnover_ma20, i, floor_krw):
            c = close[i]
            shares = monthly_krw / (c * (1 + FEES["buy"]))
            shares_total += shares
            total_invested += monthly_krw
            bought_month = ym
        market_value = shares_total * close[i]
        equity[i] = bls.POSITION_KRW * (market_value / total_invested) if total_invested > 0 else bls.POSITION_KRW
    return equity


def run_dip_weighted_v(dates, close, running_high, volume, turnover_ma20, floor_krw, monthly_krw: float) -> np.ndarray:
    """하락가중적립(최대 3배) — bdc.run_dca_dip_weighted의 배수 공식(min(3.0, 1+drop*10))을
    그대로 채택하되, 매수 시점에 거래량>0 + 유동성 하한 게이팅을 추가."""
    n = len(close)
    equity = np.empty(n)
    dates_ts = pd.DatetimeIndex(dates)
    shares_total = 0.0
    total_invested = 0.0
    bought_month = None

    for i in range(n):
        ym = (dates_ts[i].year, dates_ts[i].month)
        if ym != bought_month and _entry_ok(volume, turnover_ma20, i, floor_krw):
            c = close[i]
            rh = running_high[i]
            drop = max(0.0, (rh - c) / rh) if (not np.isnan(rh) and rh > 0) else 0.0
            multiplier = min(3.0, 1.0 + drop * 10.0)
            amt = monthly_krw * multiplier
            shares = amt / (c * (1 + FEES["buy"]))
            shares_total += shares
            total_invested += amt
            bought_month = ym
        market_value = shares_total * close[i]
        equity[i] = bls.POSITION_KRW * (market_value / total_invested) if total_invested > 0 else bls.POSITION_KRW
    return equity


# ──────────────────────────────────────────────
# 구간 슬라이싱 + 전략 실행 + 이어붙이기
# ──────────────────────────────────────────────

ARRAY_KEYS = ["dates", "close", "volume", "rsi", "bb_lower", "ma100", "ma200", "running_high", "turnover_ma20"]


def slice_arrays(d: Dict, start_idx: int, end_idx: int) -> Dict:
    return {k: d[k][start_idx:end_idx + 1] for k in ARRAY_KEYS}


def run_strategy_on_slice(strat: str, s: Dict, dca_monthly: float, floor_krw: float) -> np.ndarray:
    dates, close, volume, turnover_ma20 = s["dates"], s["close"], s["volume"], s["turnover_ma20"]
    if strat == "BH":
        return run_bnh_v(dates, close, volume, turnover_ma20, floor_krw)
    if strat == "PULLBACK":
        return run_pullback_v(dates, close, s["rsi"], s["bb_lower"], s["ma100"], volume, turnover_ma20, floor_krw)
    if strat == "TREND":
        return run_trend_v(dates, close, s["ma200"], volume, turnover_ma20, floor_krw)
    if strat == "DCA":
        return run_dca_v(dates, close, volume, turnover_ma20, floor_krw, dca_monthly)
    if strat == "DIP_WEIGHTED":
        return run_dip_weighted_v(dates, close, s["running_high"], volume, turnover_ma20, floor_krw, dca_monthly)
    raise ValueError(f"unknown strategy: {strat}")


def is_holding_at_segment_end(equity: np.ndarray, close: np.ndarray, eps: float = 1e-6) -> bool:
    if len(equity) < 2:
        return True
    if close[-2] == 0:
        return True
    ret_eq = equity[-1] / equity[-2] - 1.0
    ret_px = close[-1] / close[-2] - 1.0
    return abs(ret_eq - ret_px) < eps


def finalize_segment_equity(equity: np.ndarray, close: np.ndarray, exit_type: str) -> np.ndarray:
    """구간 끝 강제청산 — 스펙 항목4 규칙 그대로. 거래량과 무관하게 그 구간
    마지막 종가로 처리한다(모듈 docstring [거래량+유동성 게이팅] 절의 범위한정 참조)."""
    equity = equity.copy()
    if exit_type == "STILL_MEMBER":
        return equity
    if exit_type == "DELIST_BANKRUPT_NODATA":
        equity[-1] = 0.0
        return equity
    if is_holding_at_segment_end(equity, close):
        equity[-1] = equity[-1] * (1.0 - FEES["sell"] - FEES["tax"])
    return equity


def build_symbol_chained_curve(
    strat: str, d: Dict, segments: List[Dict], dca_monthly: float, floor_krw: float
) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    all_dates, all_equity = [], []
    for seg in segments:
        s = slice_arrays(d, seg["start_idx"], seg["end_idx"])
        equity = run_strategy_on_slice(strat, s, dca_monthly, floor_krw)
        equity = finalize_segment_equity(np.asarray(equity, dtype=float), s["close"], seg["exit_type"])
        all_dates.append(s["dates"])
        all_equity.append(equity)
    if not all_dates:
        return None, None
    return np.concatenate(all_dates), np.concatenate(all_equity)


def build_mixed_5050(bh_dates, bh_equity, trend_dates, trend_equity, rebalance: bool = True) -> Tuple[pd.DatetimeIndex, np.ndarray]:
    s_bh = pd.Series(np.asarray(bh_equity, dtype=float), index=pd.DatetimeIndex(bh_dates))
    s_tr = pd.Series(np.asarray(trend_equity, dtype=float), index=pd.DatetimeIndex(trend_dates))
    joined = pd.concat([s_bh, s_tr], axis=1, join="inner")
    joined.columns = ["BH", "TREND"]
    n = len(joined)
    bh_arr, tr_arr = joined["BH"].to_numpy(), joined["TREND"].to_numpy()
    ret_bh = np.zeros(n)
    ret_tr = np.zeros(n)
    ret_bh[1:] = bh_arr[1:] / bh_arr[:-1] - 1.0
    ret_tr[1:] = tr_arr[1:] / tr_arr[:-1] - 1.0
    eq = bdc.build_blend_curve(joined.index, ret_bh, ret_tr, 0.5, 0.5, rebalance)
    return joined.index, eq


# ──────────────────────────────────────────────
# 포트폴리오/분포 집계
# ──────────────────────────────────────────────


def build_portfolio_curves_for_universe(
    symbol_arrays: Dict[str, Dict],
    segments_by_symbol: Dict[str, List[Dict]],
    dca_monthly: float,
    floor_krw: float,
) -> Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]]:
    portfolio_curves: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]] = {}
    per_symbol_curves: Dict[str, Dict[str, Tuple[np.ndarray, np.ndarray]]] = {s: {} for s in BASE_STRATEGY_ORDER}

    for sym, segs in segments_by_symbol.items():
        if not segs:
            continue
        d = symbol_arrays[sym]
        for strat in BASE_STRATEGY_ORDER:
            dts, eq = build_symbol_chained_curve(strat, d, segs, dca_monthly, floor_krw)
            if dts is not None:
                per_symbol_curves[strat][sym] = (dts, eq)

    for strat in BASE_STRATEGY_ORDER:
        p_dates, p_equity = blc.build_portfolio_equity(per_symbol_curves[strat])
        portfolio_curves[strat] = (p_dates, p_equity)

    mixed_dates, mixed_equity = build_mixed_5050(
        *portfolio_curves["BH"], *portfolio_curves["TREND"], rebalance=True
    )
    portfolio_curves["MIXED5050"] = (mixed_dates, mixed_equity)
    return portfolio_curves


def evaluate_portfolio_curves(
    portfolio_curves: Dict[str, Tuple[pd.DatetimeIndex, np.ndarray]], holding_years: int, step: int
) -> Dict[str, Dict]:
    bh_dts, bh_eq = portfolio_curves["BH"]
    bh_windows = {(s, e): c for s, e, c in bto.rolling_window_cagrs(bh_dts, bh_eq, holding_years, step)}
    out = {}
    for strat in STRATEGY_ORDER:
        dts, eq = portfolio_curves[strat]
        sm = bls.summarize_equity(dts, eq)
        windows = bto.rolling_window_cagrs(dts, eq, holding_years, step)
        cagrs = [c for _, _, c in windows]
        dist = bto.summarize_cagr_distribution(cagrs)
        if strat == "BH":
            dist["beat_bh_pct"] = None
        else:
            beats, cnt = 0, 0
            for s, e, c in windows:
                bh_c = bh_windows.get((s, e))
                if bh_c is None:
                    continue
                cnt += 1
                if c > bh_c:
                    beats += 1
            dist["beat_bh_pct"] = (beats / cnt * 100) if cnt else None
        dist["port_mdd_pct"] = sm["mdd_pct"]
        dist["port_cagr_pct"] = sm["cagr_pct"]
        dist["n_windows"] = len(cagrs)
        out[strat] = dist
    return out


def print_result_table(title: str, results: Dict[str, Dict]) -> None:
    print("-" * 130)
    print(title)
    print("-" * 130)
    header = (f"{'전략':<40} {'CAGR중앙값%':>11} {'하위10%':>9} {'손실확률%':>9} "
              f"{'B&H상회율%':>10} {'포트MDD%':>9} {'포트전체CAGR%':>12} {'윈도우수':>7}")
    print(header)
    print("-" * len(header))
    for strat in STRATEGY_ORDER:
        d = results[strat]
        print(
            f"{STRATEGY_LABELS[strat]:<40} {fmt(d['median']):>11} {fmt(d['p10']):>9} {fmt(d['loss_prob']):>9} "
            f"{fmt(d['beat_bh_pct']):>10} {fmt(d['port_mdd_pct']):>9} {fmt(d['port_cagr_pct']):>12} {d['n_windows']:>7}"
        )
    print()


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(description="Point-in-Time(생존편향 제거) 유니버스 LONG 전략 재검증 — 로컬 CSV 전용")
    parser.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--membership-top-n", type=int, default=100)
    parser.add_argument("--liquidity-floor-krw", type=float, default=LIQUIDITY_FLOOR_KRW_DEFAULT)
    parser.add_argument("--min-bars-a", type=int, default=500, help="유니버스A(오늘 기준 방식) 최소 보유 데이터 길이(거래일)")
    parser.add_argument("--dca-monthly", type=float, default=100_000.0)
    parser.add_argument("--holding-years", type=int, default=3)
    parser.add_argument("--slippage-bps", default="0,10,20")
    parser.add_argument("--symbols", default=None, help="쉼표구분 코드로 후보풀 대체(디버깅용, 상폐후보 제외됨)")
    parser.add_argument("--spot-check-symbol", default="000800", help="상폐종목 손계산 대조용(기본: 경남기업)")
    args = parser.parse_args()

    slippage_list = [float(x) for x in args.slippage_bps.split(",") if x.strip() != ""]
    override_symbols = [s.strip() for s in args.symbols.split(",")] if args.symbols else None

    t0 = time.time()
    print(f"[INFO] 시작: data_dir={args.data_dir}, start={args.start}, "
          f"membership_top_n={args.membership_top_n}, liquidity_floor={args.liquidity_floor_krw:,.0f}원", file=sys.stderr)
    print("[INFO] 네트워크 호출 없음 — 로컬 CSV만 읽음", file=sys.stderr)

    # ---- 유니버스/후보풀 ----
    universe = load_universe_csv(args.data_dir)
    pool = build_pool(universe, args.data_dir, override_symbols)
    n_current = int((pool["Source"] == "CURRENT").sum())
    n_delisted = int((pool["Source"] == "DELISTED").sum())
    n_bankrupt = int(((pool["Source"] == "DELISTED") & (pool["DelistClass"] == "BANKRUPT")).sum())
    n_merger = int(((pool["Source"] == "DELISTED") & (pool["DelistClass"] == "MERGER")).sum())
    print(f"[INFO] 후보풀(우선주/SPAC 제외 후): 현재상장 {n_current}종목 + 상폐 {n_delisted}종목"
          f"(파산성 {n_bankrupt} / 정상종료 {n_merger}) = 총 {len(pool)}종목", file=sys.stderr)

    # ---- 가격 데이터 로드(로컬 파일) ----
    symbol_arrays: Dict[str, Dict] = {}
    skipped = []
    for i, (_, row) in enumerate(pool.iterrows()):
        code = row["Symbol"]
        df = load_symbol_csv(args.data_dir, code)
        if df is None or df.empty:
            skipped.append(code)
            continue
        symbol_arrays[code] = prepare_symbol_arrays(df, row)
        if (i + 1) % 200 == 0:
            print(f"[INFO] {i + 1}/{len(pool)} 종목 로드 진행... (경과 {time.time()-t0:.0f}초)", file=sys.stderr)
    print(f"[INFO] 로드 완료: {len(symbol_arrays)}/{len(pool)}종목 사용 (파일없음/빈파일 {len(skipped)})", file=sys.stderr)

    print("=" * 130)
    print("Point-in-Time(생존편향 제거) 유니버스 LONG 전략 재검증 — 로컬 CSV 전용(네트워크 호출 0건)")
    print("=" * 130)
    print(f"기간: {args.start} ~ 각 종목 로컬데이터 마지막일  |  후보풀: 현재상장 {n_current} + 상폐 {n_delisted}"
          f"(파산성 {n_bankrupt}/정상종료 {n_merger}) = {len(pool)}종목  |  로드성공 {len(symbol_arrays)}종목")
    print(f"멤버십 상한(N): {args.membership_top_n}  |  랭킹기준: 직전 {MEMBER_RANK_WINDOW}거래일 평균 거래대금(종가x거래량)")
    print(f"매수시점 유동성 필터: 직전 {LIQUIDITY_WINDOW}거래일 평균 거래대금 >= {args.liquidity_floor_krw:,.0f}원 (미달 시 매수 불가, 매도는 거래량>0이면 허용)")
    print()

    # ──────────────────────────────────────────
    # [분류] 샘플 10건 + 전체 분류 카운트
    # ──────────────────────────────────────────
    print("-" * 130)
    print("[분류] 상폐 종목 파산성/정상종료 분류 — 샘플 10건")
    print("-" * 130)
    delisted_rows = pool[pool["Source"] == "DELISTED"].reset_index(drop=True)
    sample = delisted_rows.sample(n=min(10, len(delisted_rows)), random_state=42) if len(delisted_rows) else delisted_rows
    for _, r in sample.iterrows():
        print(f"  {r['Symbol']} {r['Name']:<14} [{r['DelistClass']:<8}] {r['DelistingDate'].date()}  사유: {r['Reason']}")
    print(f"  전체: 파산성 {n_bankrupt}건 / 정상종료 {n_merger}건 (Reason별 세부 카운트)")
    for reason, cnt in delisted_rows["Reason"].value_counts().items():
        cls = delisted_rows.loc[delisted_rows["Reason"] == reason, "DelistClass"].iloc[0]
        print(f"    [{cls:<8}] {reason} : {cnt}건")
    print()

    # ──────────────────────────────────────────
    # 리밸런싱 캘린더 + 멤버십 구간(유니버스B)
    # ──────────────────────────────────────────
    calendar = build_reference_calendar(args.data_dir, pool)
    start_ts = pd.Timestamp(args.start)
    if calendar[0] > start_ts:
        start_ts = calendar[0]
    rebalance_dates = build_rebalance_dates(calendar, start_ts)
    print(f"[INFO] 리밸런싱 시점 {len(rebalance_dates)}개: "
          f"{', '.join(d.strftime('%Y-%m-%d') for d in rebalance_dates)}", file=sys.stderr)

    segments_by_symbol, membership_by_date = build_membership_segments(
        symbol_arrays, rebalance_dates, args.membership_top_n
    )
    n_symbols_ever_member = sum(1 for s in segments_by_symbol.values() if s)
    n_total_segments = sum(len(s) for s in segments_by_symbol.values())
    print(f"[INFO] 멤버십 구축 완료: {n_symbols_ever_member}종목이 한 번 이상 멤버, 총 {n_total_segments}개 구간", file=sys.stderr)

    # ──────────────────────────────────────────
    # [검증] 상폐 종목 스팟체크 (기본 000800 경남기업)
    # ──────────────────────────────────────────
    print("-" * 130)
    print(f"[검증] 상폐 종목 스팟체크: {args.spot_check_symbol}")
    print("-" * 130)
    check_sym = args.spot_check_symbol
    if check_sym in symbol_arrays:
        d = symbol_arrays[check_sym]
        print(f"  종목명: {d.get('name')}  분류: {d.get('delist_class')}  상폐일: {d.get('delisting_date')}")
        segs = segments_by_symbol.get(check_sym, [])
        if segs:
            for seg in segs:
                entry_px = d["close"][seg["start_idx"]]
                exit_px = d["close"][seg["end_idx"]]
                print(f"    편입: {seg['start_date'].date()} 종가 {entry_px:,.0f}원  ->  "
                      f"청산: {seg['end_date'].date()} 종가 {exit_px:,.0f}원  (exit_type={seg['exit_type']})")
        else:
            print(f"  이 종목은 거래대금 상위 {args.membership_top_n}종목에 한 번도 들지 못해 멤버십 구간이 없음.")
            for r_date in rebalance_dates:
                ok, idx = eligible_at(d, r_date)
                if not ok:
                    continue
                score = compute_turnover_score(d, idx)
                print(f"    {r_date.date()} 기준 60일평균거래대금 점수: {fmt(score, nd=0) if score else 'N/A'}")
    else:
        print(f"  {check_sym}: 후보풀에 없거나 데이터 로드 실패.")
    print()

    # ──────────────────────────────────────────
    # 유니버스A (오늘 기준 거래대금 상위 membership_top_n, 리밸런싱 없음, 생존편향 재현)
    # ──────────────────────────────────────────
    print("[INFO] 유니버스A(오늘 기준 거래대금 상위) 시뮬레이션 시작...", file=sys.stderr)
    current_syms = [s for s, d in symbol_arrays.items() if d["source"] == "CURRENT"]
    a_scores = []
    for sym in current_syms:
        d = symbol_arrays[sym]
        last_idx = len(d["dates_ts"]) - 1
        score = compute_turnover_score(d, last_idx)
        if score is None or len(d["dates_ts"]) < args.min_bars_a:
            continue
        a_scores.append((sym, score))
    a_scores.sort(key=lambda kv: kv[1], reverse=True)
    codes_a = [sym for sym, _ in a_scores[:args.membership_top_n]]

    segments_a: Dict[str, List[Dict]] = {}
    for code in codes_a:
        d = symbol_arrays[code]
        segments_a[code] = full_history_segment(d, pd.Timestamp(args.start))
    print(f"[INFO] 유니버스A: {len(codes_a)}종목 (오늘 기준 직전 {MEMBER_RANK_WINDOW}거래일 평균거래대금 상위, "
          f"min_bars_a={args.min_bars_a} 이상, 현재상장 후보 {len(current_syms)}종목 중 선정)", file=sys.stderr)

    portfolio_a = build_portfolio_curves_for_universe(symbol_arrays, segments_a, args.dca_monthly, args.liquidity_floor_krw)
    results_a = evaluate_portfolio_curves(portfolio_a, args.holding_years, bto.STEP_TRADING_DAYS)

    print("=" * 130)
    print(f"[출력1] 유니버스A(오늘 기준 거래대금 상위 {args.membership_top_n}, 생존편향 有) — "
          f"시작시점 무작위화({args.holding_years}년 보유) + 포트폴리오 MDD")
    print(f"        사용 종목수: {len(codes_a)}")
    print_result_table("[출력1] 유니버스A 결과", results_a)

    # ──────────────────────────────────────────
    # 유니버스B (Point-in-Time, 상폐 포함) — 슬리피지 0/10/20bp
    # ──────────────────────────────────────────
    results_b_by_bps: Dict[float, Dict[str, Dict]] = {}
    for bps in slippage_list:
        print(f"[INFO] 유니버스B(Point-in-Time) 시뮬레이션 시작 (슬리피지 {bps}bp)...", file=sys.stderr)
        with patched_fees(bps):
            portfolio_b = build_portfolio_curves_for_universe(
                symbol_arrays, segments_by_symbol, args.dca_monthly, args.liquidity_floor_krw
            )
            results_b = evaluate_portfolio_curves(portfolio_b, args.holding_years, bto.STEP_TRADING_DAYS)
        results_b_by_bps[bps] = results_b
        print(f"[INFO] 유니버스B 슬리피지 {bps}bp 완료. (경과 {time.time()-t0:.0f}초)", file=sys.stderr)

    baseline_bps = slippage_list[0]
    print("=" * 130)
    print(f"[출력2] 유니버스B(Point-in-Time, 상폐 포함, 생존편향 제거) — 슬리피지 {baseline_bps}bp 기준 "
          f"— 시작시점 무작위화({args.holding_years}년 보유) + 포트폴리오 MDD")
    print(f"        멤버십을 한 번이라도 획득한 종목: {n_symbols_ever_member}종목 (총 {n_total_segments}개 구간)")
    print_result_table("[출력2] 유니버스B 결과", results_b_by_bps[baseline_bps])

    # ──────────────────────────────────────────
    # [출력3] A vs B 순위 비교
    # ──────────────────────────────────────────
    print("-" * 130)
    print("[출력3] 유니버스A vs B — CAGR중앙값 기준 순위 비교")
    print("-" * 130)
    rank_a = sorted(STRATEGY_ORDER, key=lambda s: (results_a[s]["median"] is None, -(results_a[s]["median"] or -999)))
    rank_b = sorted(STRATEGY_ORDER, key=lambda s: (results_b_by_bps[baseline_bps][s]["median"] is None,
                                                     -(results_b_by_bps[baseline_bps][s]["median"] or -999)))
    print(f"  {'순위':<4} {'유니버스A(오늘 기준)':<40} {'유니버스B(Point-in-Time)':<40}")
    for i in range(len(STRATEGY_ORDER)):
        print(f"  {i+1:<4} {STRATEGY_LABELS[rank_a[i]]:<40} {STRATEGY_LABELS[rank_b[i]]:<40}")
    rank_changed = rank_a != rank_b
    print(f"  판정: 전체 순위가 {'뒤집힘' if rank_changed else '유지됨'} (동일 여부만 사실 기술, 원인 해석은 별도)")
    print()

    # ──────────────────────────────────────────
    # [출력4] 상폐 종목 편입/손실 기여
    # ──────────────────────────────────────────
    print("-" * 130)
    print("[출력4] 상폐 종목이 유니버스B에 실제로 편입된 현황 및 손실 기여(BH 전략, 슬리피지 0bp 기준)")
    print("-" * 130)
    delisted_in_b = {sym: segs for sym, segs in segments_by_symbol.items()
                      if segs and symbol_arrays[sym]["source"] == "DELISTED"}
    n_delisted_segs = sum(len(s) for s in delisted_in_b.values())
    n_delisted_bankrupt_segs = sum(
        1 for segs in delisted_in_b.values() for seg in segs
        if seg["exit_type"] in ("DELIST_BANKRUPT_NODATA", "DELIST_BANKRUPT_PRICED")
    )
    n_delisted_merger_segs = sum(
        1 for segs in delisted_in_b.values() for seg in segs if seg["exit_type"] == "DELIST_MERGER"
    )
    n_delisted_rankdrop_segs = sum(
        1 for segs in delisted_in_b.values() for seg in segs if seg["exit_type"] == "RANK_DROP"
    )
    print(f"  편입된 상폐 종목 수: {len(delisted_in_b)}종목, 총 {n_delisted_segs}개 구간")
    print(f"    - 상폐(파산성)로 종료: {n_delisted_bankrupt_segs}개 구간")
    print(f"    - 상폐(정상종료)로 종료: {n_delisted_merger_segs}개 구간")
    print(f"    - 상폐 전에 랭킹 이탈로 먼저 종료: {n_delisted_rankdrop_segs}개 구간")

    with patched_fees(0.0):
        total_contribution = 0.0
        contribution_rows = []
        for sym, segs in delisted_in_b.items():
            d = symbol_arrays[sym]
            for seg in segs:
                s = slice_arrays(d, seg["start_idx"], seg["end_idx"])
                eq = run_strategy_on_slice("BH", s, args.dca_monthly, args.liquidity_floor_krw)
                eq = finalize_segment_equity(np.asarray(eq, dtype=float), s["close"], seg["exit_type"])
                pnl = float(eq[-1]) - bls.POSITION_KRW
                total_contribution += pnl
                contribution_rows.append((sym, d.get("name"), seg["exit_type"], seg["start_date"], seg["end_date"], pnl))
    print(f"  BH전략 기준, 상폐 종목이 편입된 모든 구간(정상종료 포함)의 손익 합계: {total_contribution:,.0f}원 "
          f"({len(contribution_rows)}개 구간, 슬롯당 초기자본 {bls.POSITION_KRW:,.0f}원)")
    worst5 = sorted(contribution_rows, key=lambda r: r[5])[:5]
    print("  손실 기여 최대 5건(BH 기준):")
    for sym, name, etype, sdt, edt, pnl in worst5:
        print(f"    {sym} {name:<14} [{etype:<24}] {sdt.date()}~{edt.date()}  손익 {pnl:,.0f}원")
    print()

    # ──────────────────────────────────────────
    # [출력5] 슬리피지 민감도
    # ──────────────────────────────────────────
    print("-" * 130)
    print(f"[출력5] 슬리피지 민감도 (유니버스B, {slippage_list}bp) — CAGR중앙값 기준")
    print("-" * 130)
    header = f"  {'전략':<40}" + "".join(f"{f'{bps}bp':>12}" for bps in slippage_list)
    print(header)
    for strat in STRATEGY_ORDER:
        row = f"  {STRATEGY_LABELS[strat]:<40}"
        for bps in slippage_list:
            row += f"{fmt(results_b_by_bps[bps][strat]['median']):>12}"
        print(row)
    print()
    print("  순위 변화(0bp 기준 순위 vs 최대 슬리피지 기준 순위):")
    rank_0 = sorted(STRATEGY_ORDER, key=lambda s: (results_b_by_bps[slippage_list[0]][s]["median"] is None,
                                                     -(results_b_by_bps[slippage_list[0]][s]["median"] or -999)))
    rank_max = sorted(STRATEGY_ORDER, key=lambda s: (results_b_by_bps[slippage_list[-1]][s]["median"] is None,
                                                       -(results_b_by_bps[slippage_list[-1]][s]["median"] or -999)))
    for i in range(len(STRATEGY_ORDER)):
        marker = "  <- 순위변경" if rank_0[i] != rank_max[i] else ""
        print(f"    {i+1}위  {slippage_list[0]}bp: {STRATEGY_LABELS[rank_0[i]]:<40} | "
              f"{slippage_list[-1]}bp: {STRATEGY_LABELS[rank_max[i]]:<40}{marker}")
    print()

    elapsed = time.time() - t0
    print(f"[INFO] 전체 완료. 총 소요시간 {elapsed:.0f}초", file=sys.stderr)
    print("=" * 130)


if __name__ == "__main__":
    main()
