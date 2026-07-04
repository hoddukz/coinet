<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/DASHBOARD-V1-R01.md -->

# DASHBOARD-V1-R01: 웹 대시보드 v1 (읽기 전용)

**작성일:** 2026-07-04
**목적:** 텔레그램 텍스트 알림을 보완하는 웹 대시보드. NAS Docker 별도 컨테이너, Tailscale 내부 접근.

## 제약 (절대 준수)

- **봇 코드 수정 금지** — `dashboard/` 디렉토리 안에서만 작업
- **읽기 전용** — archive 데이터는 `:ro` 마운트, 쓰기 절대 없음
- **경량** — NAS RAM 2GB (가용 ~700MB). 의존성 fastapi + uvicorn만. 컨테이너 목표 < 100MB
- 파일마다 태그 주석 (`# Tag: core` + `# Path:`)

## 파일 구성

```
dashboard/
├── app.py            # FastAPI 서버 (Tag: core)
├── static/index.html # 단일 페이지 (Chart.js CDN, 모바일 대응)
├── requirements.txt  # fastapi, uvicorn
└── Dockerfile        # python:3.11-slim 기반
```

## 데이터 소스 (컨테이너 내 `/data`로 마운트, 읽기 전용)

| 파일 | 용도 |
|---|---|
| `/data/db/position_history.json` | 거래 히스토리 (`{"records": [...]}` 구조) |
| `/data/db/trading_stats.json` | 일별 통계 |
| `/data/state/short_positions.json`, `long_positions.json` | 현재 포지션 |
| `/data/state/short_guardrail_state.json` | 가드레일 상태 |

### ⚠️ 히스토리 오염 데이터 처리 (필수)
2026-07-04 이전 레코드는 거래 1건당 2개씩 기록된 버그 있음 (A2+A3에서 수정됨).
- `exit_reason`이 `closed_`로 시작하는 레코드는 **pnl=0 유령 레코드 → 제외**
- 나머지 레코드(실제 pnl 포함)만 집계에 사용

## API 엔드포인트

| 경로 | 반환 |
|---|---|
| `GET /` | index.html |
| `GET /api/summary` | 오늘/7일/전체 pnl 합계·승률·거래수, 가드레일 상태 |
| `GET /api/history?days=30` | 기간 내 거래 목록 (시각·심볼·pnl·pnl_pct·exit_reason·mfe) |
| `GET /api/equity?days=30` | 누적 손익 곡선용 시계열 (거래별 누적 pnl) |
| `GET /api/positions` | 현재 보유 포지션 (심볼·진입가·수량·진입시각·상태) |

- JSON 파일은 요청 시마다 읽음 (파일 작아서 캐시 불필요, 항상 최신)
- 파일 없음/파싱 실패 시 빈 데이터 + 에러 필드 반환 (500 금지)

## 화면 구성 (index.html, 위→아래)

1. **요약 카드 4개**: 오늘 PnL / 7일 PnL / 전체 PnL / 승률(승-무-패)
2. **누적 손익 곡선** (Chart.js line, 기간 선택 7/30/전체)
3. **현재 포지션** 테이블 (없으면 "포지션 없음")
4. **가드레일 상태**: daily_pnl, consecutive_sl, 쿨다운 여부
5. **청산 사유 분포** (Chart.js doughnut) + **최근 거래 30건** 테이블 (손실 행 빨강/수익 초록)

- 60초 자동 새로고침 (JS setInterval, fetch만 갱신)
- 모바일 우선 (Tailscale로 폰 접근이 주 사용처), 다크 배경
- Chart.js는 CDN 사용 (브라우저가 로드하므로 NAS DNS 문제 무관)

## Dockerfile / 실행

```dockerfile
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
```

NAS 실행 (배포 시):
```bash
/usr/local/bin/docker run -d --name coinet-dashboard --network host --memory 150m \
  -v /volume2/data1/my_project/coinet-phase3/archive:/data:ro \
  coinet-dashboard
```
- `--network host`이므로 포트는 8080 고정 (다른 서비스와 충돌 확인 필요)
- 접속: `http://100.81.3.49:8080` (Tailscale)

## 검증 기준

- [ ] 로컬에서 uvicorn 기동 + 실제 NAS JSON 복사본으로 5개 엔드포인트 정상 응답
- [ ] `closed_*` 유령 레코드가 집계에서 제외되는지 (전체 거래 수가 텔레그램 통계와 일치)
- [ ] 봇 archive 디렉토리에 쓰기 없음 (`:ro` 마운트로 강제)
- [ ] NAS 배포 후 Tailscale로 폰 접속 확인
- [ ] 대시보드 컨테이너 RAM < 100MB (`docker stats`)

## 브랜치

`feature/dashboard` (main에서 분기) — 봇 코드 무변경이므로 Phase A와 독립적으로 main merge 가능

---

# v1.1 추가 (2026-07-04, 사용자 요청): 계좌 현황

## 신규 API: `GET /api/account`

**현금 잔고:**
- `/data/db/trading_stats.json` → `daily_stats` → 날짜키 정렬 최신 항목의 `ending_balance`

**보유 종목 평가:**
- short/long positions 파일의 보유 종목에 대해 Upbit 공개 시세 조회:
  `https://api.upbit.com/v1/ticker?markets=KRW-A,KRW-B` (1회 배치 호출, 인증 불필요)
- **표준 라이브러리 `urllib.request`만 사용** (신규 의존성 금지), timeout 3초
- 시세 조회 실패 시 current_price=null + 평가 필드 null (500 금지, 나머지 데이터는 정상 반환)
- 보유 종목 없으면 Upbit 호출 자체를 생략

**응답 필드:**
```json
{
  "error": null,
  "cash": 223115,
  "holdings_value": 68000,
  "total_asset": 291115,
  "holdings": [
    {"track":"SHORT","symbol":"KRW-XLM","quantity":..,"entry_price":..,
     "invested":..,"current_price":..,"eval_value":..,"pnl":..,"pnl_pct":..,"status":"OPEN"}
  ],
  "balance_date": "2026-07-04"
}
```
- invested = entry_price × quantity, eval_value = current_price × quantity
- pnl = eval_value - invested, pnl_pct = pnl / invested × 100

## UI 변경 (index.html)

- 최상단에 **"계좌 현황"** 섹션 추가: 카드 3개 (총자산 / 현금 / 코인 평가액)
- 기존 "현재 포지션" 테이블을 보유 종목 평가 테이블로 **확장**: 종목·수량·매수가·현재가·평가금액·평가손익(±%, 색상)·상태
- 자동 새로고침(60초)에 /api/account 포함

## v1.1 검증 기준

- [ ] 포지션 없을 때: cash=총자산, holdings 빈 배열, Upbit 미호출
- [ ] 포지션 있을 때: 평가손익 계산 정확 (수기 검증 1건)
- [ ] Upbit 응답 실패 모킹 시 500 없이 graceful 처리
