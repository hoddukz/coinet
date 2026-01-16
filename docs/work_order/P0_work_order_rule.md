<!-- Tag: docs --> <!-- Path: /volume2/data1/my_project/coinet/docs/work_order/WORK_ORDER_NUMBERING_GUIDE.md -->
coinet 작업명세서 번호 체계 가이드 (정식)

대상: coinet (Synology NAS / Docker / Upbit bot)
목적: coinet 작업명세를 일관된 번호·리비전·패치 체계로 관리하여, 운영 안정성/회귀 방지를 강화한다.

0) 문서 범위 및 금지 사항
0.1 이 문서가 다루는 것

coinet 작업명세서 파일명/헤더 규칙

작업번호(P0/P1), 기능번호(###), Release/Patch 규칙

coinet용 카테고리(1XX~5XX) 재정의

기존 작업(P1-503/P1-507/P1-508 등)과의 연속성 유지 원칙

0.2 이 문서가 다루지 않는 것 (금지)

다른 프로젝트(예: Discubot/Tk)의 패치 지시문(PASS2, update_idletasks 등)

UI/RoleGuard/STATUS 등 coinet과 무관한 카테고리 설명

수정 지시: 기존 “번호 체계 정리” 문서에 다른 프로젝트 지시문이 섞여 있으면 즉시 분리(삭제 또는 다른 프로젝트 문서로 이동)한다. coinet 작업명세 문서에 혼입 금지.

1) 번호 규칙
1.1 형식

P#-###-R##-##

P#: Phase

P0: 긴급(Critical) – 운영 중단/데이터 손상/실거래 안전 가드 붕괴급

P1: 기능(Feature/Improvement) – 운영 개선, 기능 추가, 구조 개선, 관측성 강화 등

###: 기능 번호 (카테고리별)

R##: Release

“동일 기능 내 로직/정책의 전면 변경” 또는 “호환성/동작 의미 변화”가 있을 때 증가

##: Patch

동일 Release 내 버그 수정/로그 추가/리포트 개선/사소한 보완에 사용

1.2 파일명 규칙

docs/work_order/P#-###-R##-##.md

예:

docs/work_order/P1-507-R01-00.md

docs/work_order/P1-507-R01-01.md (같은 기능 버그 수정)

2) coinet 카테고리 (1XX~5XX) 재정의

기존(다른 프로젝트) 카테고리는 coinet에 의미가 맞지 않으므로, 범위는 유지하고 정의만 coinet용으로 고정한다.

범위	카테고리	설명
1XX	Runtime/Loop/Process	run.sh, 컨테이너 실행, 루프/재시작, LIVE 가드, 권한/유저, 운영 스크립트
2XX	Exchange/Orders	Upbit 주문/체결/포지션, 수수료/슬리피지, 최소주문, 리스크 실행부(손절/트레일링)
3XX	AI/News/Decision	LLM Provider(Gemini/OpenAI/disabled 등), 뉴스 필터, 판단(결정) 모듈, 프롬프트/파서
4XX	Data/DB/Persistence	OHLCV 수집/쿼리, DB 스키마/마이그레이션, trading_stats 저장, 데이터 정합성
5XX	Observability/Docs/Quality	로그/리포트/에러리포트, 모니터링/검증 스크립트, 문서/테스트/품질 게이트

수정 지시: 기존 문서에 “UI/Layout/Widget, Input/Scroll/Shortcuts, Agent/RoleGuard, STATUS/Data …” 등 coinet 무관 분류가 있으면 위 표로 교체한다.

3) 번호 부여 원칙
3.1 “동일 기능 수정”은 번호 유지

버그 수정/작은 보완/리포트 출력 개선은 기능번호(###) 유지

Release(R##)는 유지하고 Patch(##)만 증가시키는 것을 기본으로 한다.

예:

기존: P1-507-R01-00 (에러리포트 즉시 저장)

수정: P1-507-R01-01 (민감정보 필터 키 추가, 로그 포맷 개선 등)

3.2 Release(R##)를 올리는 기준 (엄격)

다음 중 하나면 Release를 올릴 수 있다.

정책 의미가 바뀜(예: “뉴스 차단” → “뉴스 감점(Soft Gate)”)

호환성/설정 의미 변화(환경변수 이름/우선순위/필수 값 변경 등)

출력 스키마 변경이 downstream(리포트 파서 등)에 영향

그 외 대부분은 Patch로 처리한다.

3.3 새 기능은 “다음 빈 번호”를 배정

이미 사용 중인 기능번호와 충돌하면 안 된다.
coinet에서는 이미 다음이 존재한다(예시):

P1-503: 로그 가시성(DecisionContext/BudgetContext 등)

P1-507: 에러리포트 즉시 저장

P1-308: disabled provider + Provider 선택 로직 (구 P1-508 → 3XX AI 카테고리로 재배정)

따라서 신규 기능은 각 카테고리의 다음 빈 번호로 배정한다.

4) P0 (긴급) vs P1 (기능) 판단 기준
P0로 올려야 하는 경우

LIVE 안전 가드 붕괴 가능(LIVE_CONFIRM 무력화 등)

잘못된 데이터로 매매 의사결정(시간 역행/고정 데이터/누락 데이터로 매수 발생)

DB 손상/로그 기록 불능으로 장애 분석 불가

무한 루프/크래시/컨테이너 반복 재시작 등 운영 중단급

P1로 충분한 경우

로그/리포트 개선(관측성)

스크립트 UX 개선

문서화

설계 정리(아직 적용 보류 포함)

5) 작업명세서 서식(필수 섹션)

모든 작업명세는 아래 섹션을 포함한다(최소).

제목 + 작업번호/리비전/우선순위/대상

목적

문제 정의(현재 상태/문제/리스크)

적용 범위(포함/제외)

구현 요구사항(번호로 명시)

완료 조건(Acceptance Criteria) – 체크리스트 형태

테스트/검증 절차 – NAS에서 실행 가능한 명령 포함

금지 사항(범위 확장 방지)

수정 지시: 기존 작업명세에서 위 항목이 누락되어 있으면 보완한다(특히 “적용 범위”와 “금지 사항”).

6) “혼입 문단” 정리 규칙 (강제)
6.1 혼입 예시 (금지)

“PASS2 내부 update_idletasks() … after_idle …” 등 Tk/UI 패치 지시

coinet과 무관한 프로젝트의 번호 매핑표

6.2 처리 지시

coinet 문서에서 해당 문단은 삭제하거나

원 프로젝트 문서로 이동한다

coinet 문서 내에는 “본 문서 범위 아님” 주석만 남길 수 있다

7) coinet에서의 적용 예 (매핑 가이드)

옵션 1(계측 강화): 5XX (Observability)

신규 기능이면: P1-509-R01-00 등

옵션 4(뉴스 하드/소프트 분리): 3XX (AI/News/Decision)

설계문서만 먼저면 5XX로도 가능(단, 실제 로직 변경은 3XX로 별도 작업 발행)

DB PK 마이그레이션 준비: 4XX (Data/DB/Persistence)

run.sh / scripts 정리: 1XX (Runtime/Loop/Process)

8) 기존 문서(사용자 제공)에서 “즉시 수정해야 할 점” 체크리스트

아래 항목이 존재하면 수정 필요:

 카테고리 표가 UI/RoleGuard/STATUS 중심으로 되어 있음 → coinet 카테고리 표로 교체

 번호 체계 문서에 다른 프로젝트 패치 지시문이 섞여 있음 → 삭제/이동

 “P0 매핑표(구번호/신번호)”가 coinet과 무관하게 유지되어 있음 → coinet 문서에서는 제거하거나 별도 ‘레거시 참고’로 분리

 coinet 실제 사용 중 번호(P1-503/507/508 등)와 충돌하는 신규 번호 할당 → 번호 재배정

9) 운영 원칙 (coinet 특화)

작업명세는 NAS에서 바로 실행 가능한 명령/검증 절차를 반드시 포함한다.

변경은 최소/안전하게 수행하고, LIVE 실수 방지 가드(LIVE_CONFIRM 등)는 유지한다.

민감정보(키/토큰)는 리포트/에러리포트에 절대 기록하지 않는다(화이트리스트 방식 유지).

작업명세에서는 ‘코딩봇’ 표현을 사용하지 않는다(다른 표현 사용).