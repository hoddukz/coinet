<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/api_reference.md -->

# coinet REST API 레퍼런스

Flask 기반 REST API 서버. 봇과 별도 프로세스로 실행되며, state 파일을 read-only로 접근한다.
봇 코드 변경 없이 외부에서 상태/통계 조회 가능.

---

## 실행 방법

```bash
# 단독 실행 (NAS)
API_PORT=8765 ARCHIVE_DIR=/data python3 api_server.py

# Docker (Phase별 테스트)
# docker-compose.all-phases.yml에 정의됨
# Phase1: 포트 8771 / Phase2: 8772 / ... / Phase5: 8775
```

### 환경변수

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `API_PORT` | `8765` | API 서버 포트 |
| `ARCHIVE_DIR` | `/data` | 봇 state/db 파일 경로 (named volume 마운트) |

---

## 구현 완료 엔드포인트

### GET /api/health

헬스체크.

```bash
curl http://localhost:8765/api/health
```

**응답:**
```json
{
  "status": "ok"
}
```

---

### GET /api/status

봇 상태 + 열린 포지션 + 오늘 거래 통계 종합 조회.

```bash
curl http://localhost:8765/api/status | python3 -m json.tool
```

**응답:**
```json
{
  "bot": {
    "status": "running",
    "uptime_seconds": 3600,
    "last_signal_seconds_ago": 420,
    "dry_run": true,
    "archive_dir": "/data"
  },
  "positions": [
    {
      "symbol": "KRW-BTC",
      "side": "SHORT",
      "size": 0.00052,
      "entry_price": 134500000,
      "current_price": 133800000,
      "entry_value": 69940,
      "current_value": 69576,
      "stop_loss_price": 138700000,
      "pnl_krw": 364,
      "pnl_pct": 0.52,
      "duration_seconds": 5400,
      "status": "OPEN"
    }
  ],
  "summary": {
    "open_positions": 1,
    "long_count": 0,
    "short_count": 1,
    "today_pnl_krw": 1230,
    "today_pnl_pct": 0.25,
    "today_trades": 4,
    "today_wins": 3,
    "today_losses": 1,
    "win_rate_pct": 75.0,
    "total_closed_trades": 21,
    "balance": 501230
  }
}
```

**필드 설명:**

| 경로 | 타입 | 설명 |
|------|------|------|
| `bot.status` | string | 봇 상태 (`running` / `stopped`) |
| `bot.uptime_seconds` | int | 봇 가동 시간 (초) |
| `bot.last_signal_seconds_ago` | int | 마지막 사이클 신호 이후 경과 시간 (초) |
| `bot.dry_run` | bool | DRY_RUN 모드 여부 |
| `positions[].symbol` | string | 종목 코드 (예: `KRW-BTC`) |
| `positions[].side` | string | 포지션 방향 (`LONG` / `SHORT`) |
| `positions[].size` | float | 보유 수량 |
| `positions[].entry_price` | float | 진입가 (KRW) |
| `positions[].current_price` | float | 현재가 (KRW) |
| `positions[].entry_value` | float | 진입 시 평가금 (KRW) |
| `positions[].current_value` | float | 현재 평가금 (KRW) |
| `positions[].pnl_krw` | float | 미실현 손익 (KRW) |
| `positions[].pnl_pct` | float | 미실현 손익률 (%) |
| `positions[].duration_seconds` | int | 포지션 보유 시간 (초) |
| `positions[].status` | string | 포지션 상태 (`OPEN` / `CLOSING`) |
| `summary.balance` | float | 현재 잔고 (KRW) |
| `summary.win_rate_pct` | float | 오늘 승률 (%) |

---

### GET /api/history

일별 PnL 히스토리 조회.

```bash
# 기본 7일
curl http://localhost:8765/api/history | python3 -m json.tool

# 30일 조회
curl "http://localhost:8765/api/history?days=30" | python3 -m json.tool
```

**파라미터:**

| 이름 | 타입 | 기본값 | 설명 |
|------|------|--------|------|
| `days` | int | 7 | 조회 기간 (일) |

**응답:**
```json
{
  "history": [
    {
      "date": "2026-03-04",
      "starting_balance": 500000,
      "ending_balance": 501230,
      "total_pnl": 1230,
      "total_pnl_pct": 0.0025,
      "trade_count": 4,
      "wins": 3,
      "losses": 1
    },
    {
      "date": "2026-03-03",
      "starting_balance": 500000,
      "ending_balance": 500000,
      "total_pnl": 0,
      "total_pnl_pct": 0,
      "trade_count": 0,
      "wins": 0,
      "losses": 0
    }
  ]
}
```

---

## 미구현 (Phase 테스트 완료 후 추가 예정)

### POST /api/close

특정 포지션 강제청산.

```bash
curl -X POST http://localhost:8765/api/close \
  -H "Content-Type: application/json" \
  -d '{"symbol": "KRW-BTC", "side": "SHORT"}'
```

**구현 방식:** `force_close_req.json` 플래그 파일 작성 → 봇 main.py 루프 진입 시 감지 → `close_position()` 호출

**보류 이유:** main.py에 플래그 파일 체크 코드 삽입 필요 → 컨테이너 재빌드 발생. Phase 테스트 완료 후 main 머지 시 함께 추가.

---

### POST /api/close-all

전체 포지션 강제청산. `/api/close`와 동일한 이유로 보류.

```bash
curl -X POST http://localhost:8765/api/close-all
```

---

## Docker 컨테이너 포트 매핑 (Phase별 테스트)

| 컨테이너 | 호스트 포트 | 연결 Phase |
|----------|------------|-----------|
| coinet-api-phase1 | 8771 | phase1 |
| coinet-api-phase2 | 8772 | phase2 |
| coinet-api-phase3 | 8773 | phase3 |
| coinet-api-phase4 | 8774 | phase4 |
| coinet-api-phase5 | 8775 | phase5 |

NAS 단일 운용 시 API 서버 1개만 띄우면 됨 (기본 포트 8765).
