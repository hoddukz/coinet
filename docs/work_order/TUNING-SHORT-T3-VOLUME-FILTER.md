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
SHORT_SCAN_MIN_VOLUME_KRW=100000000000   # 24시간 거래대금 최소값 (기본: 1,000억)
```
※ 현재 `SHORT_SCAN_MIN_VOLUME_KRW=100` (100원)으로 사실상 미적용 상태

## 구현 범위

### 1. `coinet.env.master` 및 NAS `.env`
- `SHORT_SCAN_MIN_VOLUME_KRW=100000000000` (1,000억)으로 변경
- 코드 수정 없음 — 이미 해당 환경변수를 스캐너가 읽고 있음

### 2. 동작 확인
- 현재 `SHORT_SCAN_MIN_VOLUME_KRW=100` → 사실상 모든 코인 통과
- `100000000000`으로 변경 시 CHIP, ORCA 등 소형코인 스캔 대상에서 제외

## 검증 기준
- KRW-CHIP, KRW-ORCA 등 소형코인이 스캐너 top_n에서 제외되는지 확인
- `grep "SHORT_SCAN" logs` → 필터링 확인
- 에러 0건 (3~5일 DRY_RUN)

## 완료 조건
- [ ] 소형코인 스캔 대상 제외 확인
- [ ] 3~5일 DRY_RUN 에러 0건
- [ ] **t3 → main merge** (t1~t3 누적 내용 전부 반영)
- [ ] t1, t2, t3 브랜치 삭제
