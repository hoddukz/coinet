# Tag: util
# Path: /Users/hodduk/Documents/git/coinet/scripts/data_source.py
"""
"지금 어떤 데이터를 보고 있는가"를 한 곳에서 판정한다 (CLEANUP-R02-BACKLOG §9).

🔴 왜 필요한가

도구들이 `ARCHIVE_DIR`(기본 `"archive"`, **cwd 상대**)로 데이터를 찾는다.
즉 **어디서 돌리느냐가 어떤 데이터를 읽느냐를 결정한다.** 실측(2026-10-11):

    coinet-phase3/archive/db   컨테이너 마운트 = 정본   C5 0건 → 8종   04-19~10-03
    coinet/archive/db          리포 옆, 03-04에 멈춤    C5 0건 → 12종  215일 낡음
    <로컬 리포>/archive/db      149건 중 148건 테스트     C5 0건 → 18종  운영 1건

같은 코드가 8/12/18로 갈렸다. 에러도 경고도 없었다 — **그래서 7개월간 몰랐다.**

함정이 하나 더 있다: `src/paths/paths.py:ensure_archive_dirs()`가 디렉터리를
**자동 생성**한다. 그래서 잔재를 지워도 도구가 빈 `archive/`를 만들고
"0건"을 멀쩡하게 보고한다. **없는 데이터와 0건인 데이터를 구분해야 한다.**

→ 판정을 여기 하나로 모은다. 같은 판정을 여러 벌 두면 갈라진다
  (X-08에서 pnl 수식 6종으로 겪었다).

사용:
    from data_source import report_lines
    for ln in report_lines(ARCHIVE_DIR):
        print(ln)
"""

import datetime as _dt
import json
import os

# 컨테이너가 실제로 마운트하는 정본 (`docker inspect coinet-phase3`로 확인)
LIVE_ARCHIVE = "/volume2/data1/my_project/coinet-phase3/archive"

# 최신 기록이 이보다 낡으면 경고한다. 운영은 매 사이클 쓰므로 하루만 멀어도 이상하다.
# 14일은 "연휴·중단을 감안해도 이건 다른 데이터다"로 읽을 만한 선.
STALE_DAYS = 14


def _load_records(path):
    """position_history(records) / trading_stats(all_trades) 양쪽을 읽는다."""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if isinstance(d, dict):
        for k in ("records", "all_trades"):
            if isinstance(d.get(k), list):
                return d[k]
    return d if isinstance(d, list) else None


def _dates(rows):
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        v = r.get("exit_time") or r.get("timestamp") or r.get("entry_time")
        try:
            out.append(_dt.datetime.fromisoformat(str(v)).date())
        except (TypeError, ValueError):
            pass
    return out


def stale_warning(latest_date, label="집계 데이터"):
    """최신 기록이 낡았으면 경고 문장을, 아니면 None."""
    if latest_date is None:
        return None
    if isinstance(latest_date, str):
        try:
            latest_date = _dt.date.fromisoformat(latest_date[:10])
        except ValueError:
            return None
    age = (_dt.date.today() - latest_date).days
    if age <= STALE_DAYS:
        return None
    return (f"{label}의 최신 기록이 {latest_date.isoformat()} — **{age}일 낡았다.** "
            "컨테이너가 쓰는 경로가 맞는지 확인할 것 "
            "(`docker inspect <컨테이너> --format '{{range .Mounts}}{{.Source}}{{end}}'`)")


def describe(archive_dir):
    """이 아카이브가 무엇인지 사실만 담아 돌려준다. 판정은 호출자가 한다."""
    hist = os.path.join(archive_dir, "db", "position_history.json")
    rows = _load_records(hist) if os.path.exists(hist) else None
    ds = _dates(rows)
    return {
        "archive_dir": os.path.abspath(archive_dir),
        "is_live": os.path.abspath(archive_dir) == os.path.abspath(LIVE_ARCHIVE),
        "history_path": hist,
        "history_exists": os.path.exists(hist),
        "records": len(rows) if rows is not None else None,
        "latest": max(ds).isoformat() if ds else None,
        "earliest": min(ds).isoformat() if ds else None,
    }


def report_lines(archive_dir, prefix="  "):
    """도구 시작 시 출력할 '출처 보고' 줄들. 의심스러우면 🔴를 붙인다."""
    d = describe(archive_dir)
    out = [f"{prefix}데이터 출처: {d['archive_dir']}"
           + ("  ✅ 정본(컨테이너 마운트)" if d["is_live"] else "")]

    if not d["history_exists"]:
        out.append(f"{prefix}🔴 position_history.json이 없다 — "
                   "빈 아카이브다. '0건'은 **데이터가 없다는 뜻**이지 "
                   "'실행 안 됨'이 아니다")
        out.append(f"{prefix}   정본: {LIVE_ARCHIVE}  "
                   "(ARCHIVE_DIR로 지정하거나 컨테이너 안에서 돌릴 것)")
        return out

    if d["records"] == 0:
        out.append(f"{prefix}🔴 레코드가 0건이다 — 빈 파일이다. 판단 근거로 쓰지 말 것")
        return out

    out.append(f"{prefix}레코드 {d['records']}건  {d['earliest']}~{d['latest']}")
    w = stale_warning(d["latest"])
    if w:
        out.append(f"{prefix}🔴 {w}")
    if not d["is_live"]:
        out.append(f"{prefix}⚠️ 정본이 아니다. 정본은 {LIVE_ARCHIVE}")
    return out
