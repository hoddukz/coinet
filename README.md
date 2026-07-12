<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/README.md -->

# Coinet — 자동매매 시스템 (코인 + 국내주식)

> **북극성: 계좌가 녹지 않고, 느리더라도 우상향하는 자동매매 시스템.**
> 모든 판단 기준은 [docs/NORTH_STAR.md](docs/NORTH_STAR.md)를 따른다.

## 구성

| 트랙 | 시장 | 방식 | 상태 |
|---|---|---|---|
| LONG | 업비트 BTC/ETH | RSI/BB 눌림목 매수 (AI 보조) | DRY_RUN |
| SHORT | 업비트 알트 (스캐너 선정) | 규칙 기반 단기매매 (공매도 아님) | DRY_RUN — **생존 판정 예정** (NORTH_STAR 참조) |
| KIS LONG | 국내주식 ETF/대형주 | LONG 규칙 이식 v0 | 개발 중 (`kis/adapter-skeleton`) |
| 대시보드 | — | 웹 모니터링 (읽기 전용) | 가동 중: http://100.81.3.49:8080 (Tailscale) |

## 문서 지도 (여기서 시작)

```
docs/
├── NORTH_STAR.md      ← 헌법: 성공 정의, 판정 기준, 운영 규칙 (모든 문서보다 우선)
├── STATUS.md          ← 관제탑: 현재 상태·데드라인·다음 작업 (세션 시작 시 첫 열람)
├── WORKLOG.md         ← 일지: 날짜별 작업 기록
├── KIS_EXPANSION_NOTES.md  ← 주식 확장 설계 요구사항
├── SHORT_OPS_GUIDE.md      ← 운영 가이드
├── work_order/        ← 활성 작업명세서 (마스터플랜 3개 + 최근 명세)
│   └── archive/       ← 완료된 과거 명세서 (P0~P2 시대)
└── archive/           ← 과거 참고 문서
```

**세션 시작 절차**: STATUS.md → WORKLOG/git log로 실제 완료 확인 → 다음 작업 보고 후 시작

## 아키텍처 원칙

- **거래소 추상화**: 거래소 API 호출은 `src/adapters/`에만. 전략 로직은 거래소를 모른다 ([.claude/CLAUDE.md](.claude/CLAUDE.md))
- **모노레포**: 코인·주식·대시보드 한 레포, 운영 격리는 컨테이너 분리로 (분리 트리거는 KIS 마스터플랜 참조)
- **관찰 후 머지**: 모든 변경은 브랜치 → NAS DRY_RUN 관찰 → 판정 → main merge

```
coinet/
├── main.py             # 코인 봇 진입점 (LONG+SHORT 루프)
├── main_kis.py         # 주식 봇 진입점 (독립 루프)
├── dashboard/          # 웹 대시보드 (FastAPI, 별도 컨테이너)
├── scripts/            # 유틸 (score_shadow.py: AI 채점 등)
├── src/
│   ├── adapters/       # 거래소 어댑터 (kis/)
│   ├── strategies/     # 전략 (long/short/kis_long_track)
│   ├── state/          # 포지션·가드레일 상태
│   ├── ai/             # AI 프로바이더 (Groq 주 + GPT 섀도)
│   ├── filters/        # 추세 필터
│   └── cycle/          # 사이클 오케스트레이션
└── archive/            # 런타임 상태·히스토리 (Docker volume, NAS)
```

## 실행 (NAS 운영 기준)

```bash
# 코인 봇 (컨테이너 재생성 — restart로는 .env 반영 안 됨!)
ssh vpn_hodduk
cd /volume2/data1/my_project/coinet && git pull
/usr/local/bin/docker build --network host -t coinet-phase3 .
/usr/local/bin/docker rm -f coinet-phase3
/usr/local/bin/docker run -d --name coinet-phase3 --network host \
  --env-file /volume2/data1/my_project/coinet/.env \
  -v /volume2/data1/my_project/coinet-phase3/archive:/app/archive \
  coinet-phase3 bash -lc 'while true; do cd /app && python main.py --loop --symbol KRW-BTC; sleep 5; done'

# 배포 후 핵심 env 확인 (필수 절차)
/usr/local/bin/docker exec coinet-phase3 printenv \
  SHORT_BREAKEVEN_TRIGGER_PCT AI_SHADOW_ENABLED TREND_FILTER_RATIO_THRESHOLD_SHORT
```

- 환경변수: 로컬 마스터 `coinet.env.master` ↔ NAS `.env` **양쪽 동기화** (키 종류는 마스터 파일 주석 참조)
- `SHORT_SCAN_MIN_VOLUME_KRW`는 **억 단위** 입력 (코드가 ×1e8)
- 로컬 테스트: `venv/bin/python -m pytest tests/ -v`

## 안전 수칙

- 업비트/KIS API 키에 **출금 권한 절대 부여 금지**
- LIVE 전환은 NORTH_STAR의 게이트(모의 검증 → 소액 → 증액 기준) 통과 후에만
- 투자 책임은 본인에게 있음
