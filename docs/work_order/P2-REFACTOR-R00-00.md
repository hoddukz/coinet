<!-- Tag: docs -->
<!-- Path: /Users/hodduk/Documents/git/coinet/docs/work_order/P2-REFACTOR-R00-00.md -->

# P2-REFACTOR: coinet 전면 리팩토링

## 개요
main.py 3,198줄 모놀리스 분리 + 기능 추가

## Phase 구성
1. **Phase 1**: Groq 멀티키 라운드 로빈
2. **Phase 2**: OrderExecutor 통합 (매수/매도 7개 경로 → 1개)
3. **Phase 3**: 사이클 모듈 분리 (LONG/SHORT/GENERAL)
4. **Phase 4**: LONG DCA 분할매수
5. **Phase 5**: SHORT 멀티심볼 분산

## 의존 관계
- Phase 1, 2: 병렬 가능
- Phase 3: Phase 2 완료 후
- Phase 4, 5: Phase 3 완료 후 병렬 가능
