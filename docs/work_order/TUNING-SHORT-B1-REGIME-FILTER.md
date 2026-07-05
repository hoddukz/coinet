<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/TUNING-SHORT-B1-REGIME-FILTER.md -->

# TUNING-SHORT-B1: 심볼별 추세 필터 + AI 섀도 로깅

**상위 문서:** `STRATEGY-REBUILD-MASTER-R01.md` Phase B
**브랜치:** `tuning/short-b-regime` (fix/short-a-bugs 위에서 분기 — 누적 브랜치)
**배포:** Phase A 판정(7/7) 통과 → A main merge 후. **그 전까지 배포 금지.**

## 배경

- SHORT SL 48건/107건(44%)의 주범: 하락 중인 코인의 과매도(RSI 15~35) 진입
- 기존 추세 필터가 무용지물: BTC만 보고(거래 심볼 무관) + 임계값 0.90(=MA20이 MA60보다 10% 아래여야 차단) → 2,770회 연속 allow

## 작업 1: 심볼별 추세 필터 (B1)

### 수정 위치
1. `src/strategies/short_track.py:594` — `trend_filter_4h.evaluate()` → `trend_filter_4h.evaluate(symbol=symbol)`
   - 차단 메시지도 "BTC 하락추세" → 해당 심볼 기준으로 수정
2. `src/filters/trend_filter.py` — SHORT 필터(`trend_filter_4h` 인스턴스)의 히스테리시스 제거:
   - 현재 `_confirm_count`가 필터 전역 1개 + 파일 저장이라, 심볼이 바뀌면 다른 심볼의 확인 횟수를 이어받는 구조적 결함
   - **SHORT 필터는 무상태(stateless) 평가로 단순화**: 현재봉+직전봉 ratio 둘 다 임계값 이상 → ALLOW, 아니면 BLOCK (기존 수식이 이미 2봉 확인을 내장)
   - 생성자에 `stateless: bool = False` 파라미터 추가, `trend_filter_4h`만 `stateless=True`
   - stateless일 때: confirm_count/WARMUP/상태파일 로직 건너뜀
   - **LONG 일봉 필터(`trend_filter_daily`)는 기존 동작 그대로** (수정 금지)
3. 임계값: env `TREND_FILTER_RATIO_THRESHOLD_SHORT=0.99` (`coinet.env.master`에 추가, NAS는 배포 시)
   - 의미: 심볼의 1H MA20 < MA60×0.99 (뚜렷한 하락) → 진입 차단

### 주의
- 데이터 부족(<60봉, 신규상장) 시 기존처럼 BLOCK 유지 (안전 우선)
- `evaluate()` 시그니처는 이미 `symbol` 파라미터 존재 — 호출부만 전달하면 됨
- 로그 포맷 유지: `[TREND_FILTER] SHORT_1H state=... ratio=...` + symbol 필드 추가

## 작업 2: AI 섀도 로깅 (Phase C 채점용 데이터 수집)

### 구조
1. **신규** `src/ai/shadow_logger.py`:
   - `log_shadow_analysis(contexts, primary_decisions)` 함수
   - `AI_SHADOW_ENABLED=true`가 아니면 즉시 return (no-op)
   - 최초 호출 시 `OpenAIProvider` 1회 생성 (lazy, 실패 시 비활성 처리 후 재시도 안 함)
   - `analyze_multiple(contexts)` 호출 → 결과를 primary와 함께 jsonl append:
     `archive/db/ai_shadow_log.jsonl` (경로는 기존 `src/paths.py` 패턴 따름)
   - 레코드: `{ts, symbol, price, primary_model, primary_action, primary_confidence, shadow_model, shadow_action, shadow_confidence}`
   - **함수 전체 try/except — 어떤 예외도 상위로 전파 금지** (섀도 실패 = 로그 한 줄 남기고 무시)
2. `main.py` 배치 섹션 (~754행 `ai.analyze_multiple` 직후 또는 787행 record 이후):
   - `shadow_logger.log_shadow_analysis(_batch_contexts_list, _batch_decisions)` 1줄 삽입 (try/except로 감싸기)
3. env (`coinet.env.master`): `AI_SHADOW_ENABLED=false`(기본 꺼짐), `OPENAI_API_KEY=`(빈값), `OPENAI_MODEL`(기본값은 구현 시 OpenAI 문서에서 저가 모델 확인)
4. `requirements.txt`에 `openai` 추가 (shadow 비활성 시 import 안 하므로 无키 환경에도 무해)

### 기존 자산 재사용
- `src/ai/openai_provider.py` 이미 존재 (`analyze_multiple` 포함) — 그대로 사용, 수정 최소화

## 검증 기준

- [ ] 단위: stateless 필터 — ratio 시나리오별 ALLOW/BLOCK (2봉 통과/1봉만/데이터부족)
- [ ] 단위: shadow_logger — AI_SHADOW_ENABLED=false면 no-op / OpenAI 예외 시 전파 없음 (mock)
- [ ] `python -m py_compile` 전체 통과
- [ ] LONG 필터 동작 무변경 확인 (`trend_filter_daily` diff 없음)
- [ ] 배포 후(7/7 이후): `[TREND_FILTER] SHORT_1H` 로그에 진입 심볼 MA 확인, 하락 심볼 block 발생, `candidates > 0` 유지, shadow jsonl 누적

## 사용자 숙제
- OpenAI API 키 발급 (platform.openai.com) → 배포 전 NAS .env에 `OPENAI_API_KEY` + `AI_SHADOW_ENABLED=true` 설정 (키 없으면 섀도만 꺼진 채 B1은 정상 동작)
