# Tag: core
# Path: /Users/hodduk/Documents/git/coinet/src/utils/alert_dedup.py

"""
P1-599: 알림 디듀프(중복 제거) 모듈

역할:
- 동일한 정합성 불일치 이벤트에 대해 중복 알림 방지
- TTL 기반 쿨다운 (기본 30분)
- 복구 알림 지원 (옵션)
- 재시작 내구성 (파일 기반 상태 저장)

키 형식: {scope}:{symbol}:{case}
- scope: SHORT/LONG/SYNC
- case: GHOST_STATE/MISSING_STATE/QTY_DIFF/VALUE_DIFF/UNKNOWN
"""

import os
import json
import time
from typing import Optional, Dict, Tuple
from datetime import datetime
from pathlib import Path


class AlertDedup:
    """알림 디듀프 관리자"""

    def __init__(self, state_file: str = None):
        """
        Args:
            state_file: 상태 파일 경로 (기본: data/alert_dedup_state.json)
        """
        # 환경변수 로드
        self.ttl_sec = int(os.getenv("ALERT_DEDUP_SEC", "1800"))
        self.max_keys = int(os.getenv("ALERT_DEDUP_MAX_KEYS", "2000"))
        self.recovery_notify = os.getenv("ALERT_RECOVERY_NOTIFY", "true").lower() in ("true", "1", "yes")

        # 상태 파일 경로
        if state_file:
            self.state_file = Path(state_file)
        else:
            base_dir = Path(__file__).parent.parent.parent / "data"
            base_dir.mkdir(parents=True, exist_ok=True)
            self.state_file = base_dir / "alert_dedup_state.json"

        # 상태 로드
        self._state: Dict[str, Dict] = {}
        self._load_state()

    def _load_state(self):
        """상태 파일 로드 (깨짐/없음 안전 처리)"""
        if not self.state_file.exists():
            print("[ALERT_STATE] load missing")
            self._state = {}
            return

        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    print("[ALERT_STATE] load empty")
                    self._state = {}
                    return
                self._state = json.loads(content)
            print(f"[ALERT_STATE] load ok keys={len(self._state)}")
        except (json.JSONDecodeError, ValueError) as e:
            # 백업 후 초기화
            backup_path = self.state_file.with_suffix(
                f".corrupt.{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            )
            try:
                self.state_file.rename(backup_path)
                print(f"[ALERT_STATE] load corrupt backed_up={backup_path}")
            except Exception:
                print(f"[ALERT_STATE] load corrupt backup_failed error={e}")
            self._state = {}
        except Exception as e:
            print(f"[ALERT_STATE] load error={e}")
            self._state = {}

    def _save_state(self):
        """상태 파일 저장"""
        try:
            # 키 수 제한 (LRU 방식으로 오래된 것 제거)
            if len(self._state) > self.max_keys:
                self._cleanup_old_keys()

            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(self._state, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[ALERT_STATE] save error={e}")

    def _cleanup_old_keys(self):
        """오래된 키 정리 (LRU)"""
        if not self._state:
            return

        # last_sent_ts 기준으로 정렬 후 오래된 것 제거
        sorted_keys = sorted(
            self._state.keys(),
            key=lambda k: self._state[k].get("last_sent_ts", 0)
        )

        # 최대 개수의 절반만 유지
        keys_to_remove = sorted_keys[:len(sorted_keys) - self.max_keys // 2]
        for key in keys_to_remove:
            del self._state[key]

        print(f"[ALERT_STATE] cleanup removed={len(keys_to_remove)} remaining={len(self._state)}")

    def make_key(self, scope: str, symbol: str, case: str) -> str:
        """
        알림 키 생성

        Args:
            scope: SHORT/LONG/SYNC
            symbol: 심볼 (예: KRW-BTC)
            case: GHOST_STATE/MISSING_STATE/QTY_DIFF/VALUE_DIFF/UNKNOWN

        Returns:
            키 문자열 (예: SHORT:KRW-BTC:GHOST_STATE)
        """
        return f"{scope}:{symbol}:{case}"

    def should_send(self, key: str) -> Tuple[bool, str]:
        """
        알림 발송 여부 판단

        Args:
            key: 알림 키

        Returns:
            tuple: (발송 여부, 사유)
                - (True, "first") - 최초 발생
                - (True, "recur") - TTL 만료 후 재발
                - (False, "dedup") - 중복 스킵
        """
        now = time.time()
        entry = self._state.get(key)

        if entry is None:
            # 최초 발생
            return True, "first"

        last_sent_ts = entry.get("last_sent_ts", 0)
        elapsed = now - last_sent_ts

        if elapsed >= self.ttl_sec:
            # TTL 만료 → 재발
            return True, "recur"

        # 중복 스킵
        remaining = int(self.ttl_sec - elapsed)
        return False, f"dedup:remaining={remaining}s"

    def record_sent(self, key: str, message_hash: str = None, status: str = "alert"):
        """
        알림 발송 기록

        Args:
            key: 알림 키
            message_hash: 메시지 해시 (선택)
            status: 상태 (alert/recovered)
        """
        self._state[key] = {
            "last_sent_ts": time.time(),
            "last_message_hash": message_hash,
            "last_status": status,
        }
        self._save_state()

    def check_recovery(self, key: str) -> Tuple[bool, str]:
        """
        복구 알림 발송 여부 판단

        정상 상태로 돌아왔을 때, 이전에 문제가 있었으면 복구 알림 발송

        Args:
            key: 알림 키

        Returns:
            tuple: (발송 여부, 사유)
        """
        if not self.recovery_notify:
            return False, "recovery_disabled"

        entry = self._state.get(key)
        if entry is None:
            return False, "no_previous_alert"

        last_status = entry.get("last_status", "")
        if last_status != "alert":
            return False, "already_recovered"

        # TTL 체크 (복구 알림도 TTL 적용)
        now = time.time()
        last_sent_ts = entry.get("last_sent_ts", 0)
        elapsed = now - last_sent_ts

        if elapsed < self.ttl_sec:
            remaining = int(self.ttl_sec - elapsed)
            return False, f"recovery_dedup:remaining={remaining}s"

        return True, "recovered"

    def record_recovery(self, key: str):
        """복구 상태 기록"""
        if key in self._state:
            self._state[key]["last_status"] = "recovered"
            self._state[key]["last_sent_ts"] = time.time()
            self._save_state()

    def clear_key(self, key: str):
        """특정 키 제거"""
        if key in self._state:
            del self._state[key]
            self._save_state()

    def get_stats(self) -> Dict:
        """통계 반환"""
        return {
            "total_keys": len(self._state),
            "ttl_sec": self.ttl_sec,
            "max_keys": self.max_keys,
            "recovery_notify": self.recovery_notify,
        }


# 싱글톤 인스턴스
_alert_dedup: Optional[AlertDedup] = None


def get_alert_dedup() -> AlertDedup:
    """AlertDedup 싱글톤 반환"""
    global _alert_dedup
    if _alert_dedup is None:
        _alert_dedup = AlertDedup()
    return _alert_dedup


def send_deduped_alert(
    notifier,
    scope: str,
    symbol: str,
    case: str,
    message: str,
    context: str = None,
) -> bool:
    """
    디듀프 적용 알림 발송 헬퍼

    Args:
        notifier: TelegramNotifier 인스턴스
        scope: SHORT/LONG/SYNC
        symbol: 심볼
        case: 케이스 (GHOST_STATE 등)
        message: 알림 메시지
        context: 상황 설명 (선택)

    Returns:
        발송 성공 여부
    """
    if notifier is None:
        return False

    dedup = get_alert_dedup()
    key = dedup.make_key(scope, symbol, case)

    should_send, reason = dedup.should_send(key)

    if not should_send:
        # 디듀프 스킵
        remaining = reason.split("=")[-1] if "=" in reason else "?"
        print(f"[ALERT] skip_dedup key={key} remaining={remaining}")
        return False

    # 재발인 경우 메시지에 표시
    if reason == "recur":
        message = f"[재발] {message}"

    # 알림 발송
    print(f"[ALERT] send key={key} ttl={dedup.ttl_sec}s reason={reason}")
    success = notifier.send_error_alert(message, context)

    if success:
        dedup.record_sent(key, status="alert")

    return success


def send_recovery_alert(
    notifier,
    scope: str,
    symbol: str,
    case: str,
    message: str = None,
) -> bool:
    """
    복구 알림 발송 헬퍼

    Args:
        notifier: TelegramNotifier 인스턴스
        scope: SHORT/LONG/SYNC
        symbol: 심볼
        case: 케이스
        message: 커스텀 메시지 (선택)

    Returns:
        발송 성공 여부
    """
    if notifier is None:
        return False

    dedup = get_alert_dedup()
    key = dedup.make_key(scope, symbol, case)

    should_send, reason = dedup.check_recovery(key)

    if not should_send:
        if "dedup" in reason:
            remaining = reason.split("=")[-1] if "=" in reason else "?"
            print(f"[ALERT] skip_recovery_dedup key={key} remaining={remaining}")
        return False

    # 복구 알림 발송
    if message is None:
        message = f"[복구됨] {scope}:{symbol}:{case} 정합성 복구 확인"

    print(f"[ALERT] send_recovery key={key}")
    success = notifier.send_message(f"✅ {message}")

    if success:
        dedup.record_recovery(key)

    return success
