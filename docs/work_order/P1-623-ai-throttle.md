<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/P1-623-ai-throttle.md -->

# AI 호출 최적화 + 패닉콜 설계

## 개요
AI 분석은 `AI_ANALYSIS_INTERVAL_SEC`(환경변수, 기본 30분) 간격으로만 호출하되,
급변 상황(패닉콜) 시에는 시간 무시하고 즉시 AI 호출.
가격/추세/청산 체크는 매 5분 사이클마다 업비트 데이터로 수행.

## 수정 파일
1. `src/state/ai_throttle_state.py` (신규) - AI 스로틀 + 패닉콜 상태 관리
2. `main.py` - LONG/SHORT AI 게이트 적용
3. `.env` / `.env.example` - 환경변수 추가
