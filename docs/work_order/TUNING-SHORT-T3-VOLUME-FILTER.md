<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/TUNING-SHORT-T3-VOLUME-FILTER.md -->

# TUNING-SHORT-T3: 소형코인 거래대금 필터

## 목적
24시간 거래대금 1,000억 미만 코인 SHORT 진입 제외 → -3.20%(KRW-CHIP) 류 슬리피지 방지.

## 배경
- Phase 3 최대 손실: KRW-CHIP -3.20% (-4,283원) — PriceWatcher 10초 주기로 대응 불가한 갭다운
- 소형코인은 호가창이 얇아 SL 1.5% 설정해도 실제 체결가가 훨씬 나쁨
- 거래대금 필터로 유동성 확보 → 슬리피지 최소화

## 브랜치
```
git checkout -b tuning/short-t3-volume-filter tuning/short-t2-breakeven
```
(t2 위에서 분기)

## 환경변수 추가
```
SHORT_SCAN_MIN_VOLUME_KRW=100   # 24시간 거래대금 최소값 (억 단위 입력: 100 = 100억)
```

### ⚠️ 단위 주의사항 (2026-05-23 버그 발견)
- `src/short_symbol_scanner.py` line 99: `self.min_volume_krw = self._parse_float("SHORT_SCAN_MIN_VOLUME_KRW", 0) * 1e8`
- 코드가 env 값에 **1e8을 곱해서** 실제 KRW로 변환함 → **억 단위로 입력해야 함**
- 잘못된 예: `SHORT_SCAN_MIN_VOLUME_KRW=100000000000` → threshold = 10^19 KRW → 전 코인 차단
- 올바른 예: `SHORT_SCAN_MIN_VOLUME_KRW=100` → 100 * 1e8 = 10,000,000,000 = 100억

## 구현 범위

### 1. `coinet.env.master` 및 NAS `.env`
- `SHORT_SCAN_MIN_VOLUME_KRW=100` (100억, 억 단위)으로 설정
- 코드 수정 없음 — 이미 해당 환경변수를 스캐너가 읽고 있음

### 2. 동작 확인 (2026-05-23 배포 결과)
- 필터 통과 코인: SUI(375억), SOL(210억), ADA(116억), SAHARA(255억), IRYS(128억) → **5개 후보 정상 출력**
- `filtered_by_volume=193` (193개 100억 미만 코인 제외)
- `candidates=5`, `source=scanner` 확인

## 검증 기준
- 소형코인(KRW-CHIP, KRW-ORCA 등)이 스캐너 top_n에서 제외되는지 확인
- `candidates > 0` 유지되는지 확인
- 에러 0건 (3~5일 DRY_RUN)

## 완료 조건
- [x] 소형코인 스캔 대상 제외 확인 (100억 미만 193개 차단)
- [x] 후보 정상 출력 확인 (5개)
- [ ] 3~5일 DRY_RUN 에러 0건
- [ ] **t3 → main merge** (t0~t3 누적 내용 전부 반영)
- [ ] t0, t1, t2, t3 브랜치 삭제
