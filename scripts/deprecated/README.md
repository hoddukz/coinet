# Deprecated Scripts

이 폴더의 스크립트들은 `ops_console.sh`에 통합되어 더 이상 직접 사용하지 않습니다.

## 통합된 스크립트
| 스크립트 | 통합된 위치 | 설명 |
|---------|-----------|------|
| ops_start.sh | ops_console.sh → fn_ops_start() | 프리플라이트 체크 + 봇 시작 |
| ops_stop.sh | ops_console.sh → fn_ops_stop() | 안전 종료 |
| ops_status.sh | ops_console.sh → fn_quick_status_line() | 빠른 상태 출력 |

## 사용법
```bash
# 기존 방식 (deprecated)
./scripts/ops_start.sh
./scripts/ops_stop.sh
./scripts/ops_status.sh

# 새로운 방식 (권장)
./scripts/ops_console.sh
```

## 삭제 안내
이 폴더는 2026-01 이후 삭제될 수 있습니다.
필요 시 백업해두세요.
