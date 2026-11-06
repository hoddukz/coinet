# Tag: util (CLEANUP-R02 — 설정·코드 배선 기계 대조. CI/테스트에서 재사용)
# Path: /Users/hodduk/Documents/git/coinet/scripts/audit_config_wiring.py

r"""
설정과 코드의 배선을 **기계적으로** 대조한다.

## 왜 필요한가
2026-08~09에 사람이 읽는 감사를 4파트 수행해 위험 46건을 찾았다(가정 173개).
그 방식은 "이 코드가 어떤 가정을 하는가"를 깊게 캤고 유효했다.

**그런데 2026-10-03에 세 종류의 결함이 또 터졌다:**

| 결함 | 왜 사람 감사가 놓쳤나 |
|---|---|
| `LONG_TRAIL_*`가 읽히기만 하고 안 쓰임 | 한 파일을 깊게 읽어선 "안 쓴다"가 안 보인다 |
| `reconcile_all`의 DRY_RUN 가드 비대칭 | 두 파일을 **나란히** 놓아야 보인다 |
| pnl을 두 곳에서 다른 수수료로 계산 | 계산 지점을 **전수 모아** 비교해야 보인다 |

**깊이는 있었고 넓이가 없었다.** 파일 사이의 불일치는 사람이 읽어서 찾기 어렵다.
기계가 대조하면 즉시 나온다. 이 도구가 그 역할이다.

## 검사 4종
  C1  .env에 있는데 코드에서 **한 번도 참조되지 않는** 설정
  C2  `os.getenv()`로 **읽었는데 그 값을 쓰지 않는** 설정  ← LONG_TRAIL을 잡는다
  C3  LONG/SHORT 같은 기능의 **DRY_RUN 분기 비대칭**       ← A1을 잡는다
  C4  같은 값을 계산하는 지점의 **수식 불일치**            ← X-08을 잡는다
  C5  코드에 있으나 **한 번도 실행된 적 없는 분기**        ← X-02 / LONG_TRAIL을 잡는다

사용:
  venv/bin/python scripts/audit_config_wiring.py          # 전체 보고
  venv/bin/python scripts/audit_config_wiring.py --json   # 테스트용
"""

import ast
import datetime as _dt
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(ROOT, "scripts"))
from data_source import stale_warning as _stale_warning  # noqa: E402  낡음 판정 단일화

# 동적으로 조립해 읽는 설정 — C1에서 오탐이므로 제외
DYNAMIC_PREFIXES = ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "UPBIT_")


def _py_files():
    out = []
    for pat in ("src/**/*.py", "main.py", "dashboard/*.py"):
        out += glob.glob(os.path.join(ROOT, pat), recursive=True)
    return [f for f in out if "__pycache__" not in f]


ENV_PATH = os.path.join(ROOT, ".env")


def env_file_missing():
    """`.env`가 없으면 C1은 **검사 불가**다 — "0건"과 구분해야 한다.

    🔴 2026-10-11에 실제로 헷갈렸다. 워크트리(.env는 gitignore 대상이라 없다)에서
       돌리니 C1이 "0건"으로 나왔는데, 직전 기록은 21건이었다. 문제가 사라진 게
       아니라 **대조할 목록이 비어 있었던 것**이다.
       C5가 앓던 "조용한 0건"과 똑같은 병이다 (CLEANUP-R02-BACKLOG §9).
    """
    return not os.path.exists(ENV_PATH)


def _env_keys():
    p = ENV_PATH
    if not os.path.exists(p):
        return []
    keys = []
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.append(line.split("=", 1)[0].strip())
    return keys


# ──────────────────────────────────────────────────────────────
# C1: 코드에서 참조 0회
# ──────────────────────────────────────────────────────────────
def c1_unreferenced():
    src = ""
    for f in _py_files():
        try:
            src += open(f, encoding="utf-8").read()
        except OSError:
            pass
    out = []
    for k in _env_keys():
        if k.startswith(DYNAMIC_PREFIXES):
            continue
        if src.count(f'"{k}"') + src.count(f"'{k}'") == 0:
            out.append(k)
    return sorted(out)


# ──────────────────────────────────────────────────────────────
# C2: getenv로 읽었으나 그 값을 쓰지 않음  ← LONG_TRAIL 유형
# ──────────────────────────────────────────────────────────────
class _GetenvVisitor(ast.NodeVisitor):
    """`self.X = _parse(os.getenv("KEY"))` 형태에서 X가 이후 쓰이는지 본다.

    ⚠️ **간접 참조를 따라가야 한다.** 실제 코드는 흔히 두 단계다:
          trail_on_env = os.getenv("LONG_TRAIL_ON_PCT", "")   # 1단계
          self.trail_on_pct = _parse(trail_on_env)            # 2단계 ← 여기가 죽은 배선
       1단계만 보면 `trail_on_env`가 쓰였으니 "사용됨"으로 오판한다.
       (2026-10-03: 이 맹점 때문에 검사가 LONG_TRAIL을 놓쳤다. 알려진 결함으로
        검사기를 시험해 발견했다 — 탐지기는 반드시 실제 사례로 검증해야 한다)
    """

    def __init__(self):
        self.assigned = {}   # 속성/변수명 -> env 키
        self.used = set()
        self._env_locals = {}  # 지역변수 -> env 키 (간접 추적용)

    def visit_Assign(self, node):
        keys = _getenv_keys_in(node.value)
        names = [_target_name(t) for t in node.targets]
        names = [n for n in names if n]

        if keys:
            for n in names:
                # 지역변수(점 없음)에 담긴 경우는 중간 경유지로 기록
                if "." not in n:
                    self._env_locals[n] = keys[0]
                else:
                    self.assigned[n] = keys[0]
        else:
            # 간접: 값 안에 env를 담은 지역변수가 있으면 그 키를 승계한다
            inherited = next(
                (self._env_locals[v] for v in _names_in(node.value)
                 if v in self._env_locals), None)
            if inherited:
                for n in names:
                    if "." in n:
                        self.assigned[n] = inherited
                    else:
                        self._env_locals[n] = inherited
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load):
            self.used.add(_target_name(node) or "")
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.used.add(node.id)
        self.generic_visit(node)


def _getenv_keys_in(node):
    keys = []
    for n in ast.walk(node):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "getenv" and n.args
                and isinstance(n.args[0], ast.Constant)
                and isinstance(n.args[0].value, str)):
            keys.append(n.args[0].value)
    return keys


def _names_in(node):
    """표현식 안의 Name 식별자 전부."""
    return [n.id for n in ast.walk(node) if isinstance(n, ast.Name)]


def _target_name(t):
    if isinstance(t, ast.Name):
        return t.id
    if isinstance(t, ast.Attribute):
        base = _target_name(t.value)
        return f"{base}.{t.attr}" if base else t.attr
    return None


def c2_read_but_unused():
    out = []
    for f in _py_files():
        try:
            tree = ast.parse(open(f, encoding="utf-8").read())
        except (OSError, SyntaxError):
            continue
        v = _GetenvVisitor()
        v.visit(tree)
        for name, key in v.assigned.items():
            short = name.split(".")[-1]
            # 대입 외에 한 번도 Load되지 않았으면 죽은 배선
            if name not in v.used and short not in {u.split(".")[-1] for u in v.used}:
                out.append({"file": os.path.relpath(f, ROOT), "var": name, "env": key})
    return sorted(out, key=lambda x: (x["file"], x["var"]))


# ──────────────────────────────────────────────────────────────
# C3: LONG/SHORT DRY_RUN 분기 비대칭  ← A1 유형
# ──────────────────────────────────────────────────────────────
def c3_dry_run_asymmetry():
    """양 트랙이 같은 함수를 부르는데 한쪽만 dry_run을 전달하면 보고한다."""
    pairs = [("src/cycle/long_cycle.py", "src/cycle/short_cycle.py")]
    findings = []
    for a, b in pairs:
        pa, pb = os.path.join(ROOT, a), os.path.join(ROOT, b)
        if not (os.path.exists(pa) and os.path.exists(pb)):
            continue
        sa, sb = open(pa, encoding="utf-8").read(), open(pb, encoding="utf-8").read()
        for fn in set(re.findall(r"\.(\w*reconcile\w*)\(", sa)) & \
                   set(re.findall(r"\.(\w*reconcile\w*)\(", sb)):
            ga = _passes_dry_run(sa, fn)
            gb = _passes_dry_run(sb, fn)
            if ga != gb:
                findings.append({"func": fn, a: ga, b: gb})
    return findings


def _passes_dry_run(src, fn):
    i = src.find(f".{fn}(")
    if i < 0:
        return None
    return "dry_run" in src[i:i + 500]


# ──────────────────────────────────────────────────────────────
# C4: 같은 값의 계산 수식 불일치  ← X-08 유형
# ──────────────────────────────────────────────────────────────
def c4_formula_divergence():
    """pnl 계산 수식을 전수 수집해 서로 다른 변종이 몇 개인지 보고한다."""
    variants = {}
    for f in _py_files():
        try:
            lines = open(f, encoding="utf-8").read().split("\n")
        except OSError:
            continue
        for i, ln in enumerate(lines, 1):
            m = re.search(r"^\s*(?:self\.)?pnl\s*=\s*(.+)$", ln)
            if not m:
                continue
            expr = re.sub(r"\s+", "", m.group(1)).split("if")[0]
            if "exit" not in expr and "result.price" not in expr:
                continue
            # 2026-10-05: 단일 진입점(compute_pnl) 호출은 **인자 이름이 달라도 한 변종**이다.
            # 그렇지 않으면 X-08을 고친 뒤에도 호출 지점 수만큼 변종으로 집계된다.
            if "compute_pnl" in expr:
                expr = "compute_pnl(...)  ← 단일 진입점"
            variants.setdefault(expr, []).append(f"{os.path.relpath(f, ROOT)}:{i}")
    return variants



# ──────────────────────────────────────────────────────────────
# C5: 실행 흔적 0건 — "있지만 안 도는 코드"  ← X-02 / LONG_TRAIL 유형
# ──────────────────────────────────────────────────────────────
#
# 왜 필요한가
#   C1~C4는 "코드와 설정"만 본다. 그런데 2026-10-05에 터진 세 문제는
#   **문법적으로 멀쩡하지만 실행되지 않는 코드**였다:
#     - LONG_TRAIL_*  : 설정을 읽지만 쓰지 않음
#     - TP3 트레일링  : `if tp_stage >= 2` 안에 있어 TP2 미발동 시 도달 불가
#     - HALT(X-02)    : `if position > 0` 안에 있고 DRY_RUN은 항상 0
#   읽으면 안 보인다. **실행 흔적(이력 집계)** 을 봐야 보인다.
#
#   실측: 청산 사유 분포에서 HALT 0건 / LONG trailing 0건이 즉시 드러났다.
#   코드 1,000줄 읽기보다 이 10줄 집계가 많이 찾았다.
#
# 🔴 중요 — "0건"은 "버그"가 아니라 "검증 안 됨"이다
#   발생 조건이 아직 오지 않은 것(HALT는 LIVE에서만)과
#   도달 불가한 것을 집계만으로는 구분할 수 없다. 그래서 판정하지 않고 **보고만** 한다.
#
# 🔴 더 중요 — "0건"이 **사실이 아닐 수도** 있다 (2026-10-05 발견, 10-11 보강)
#   `take_profit_2`는 실제로 발동했는데 집계가 0건으로 봤다(기록 누락).
#   그래서 0건을 보면 "버그인가?"보다 **"정말 0건인가?"** 를 먼저 물어야 한다.
#   집계가 거짓말하는 경로가 셋이다:
#     (1) 기록 누락     — 한쪽 파일에만 남는다          → 두 파일을 모두 본다
#     (2) 데이터 오염   — 테스트 레코드가 섞인다        → 합성 레코드를 제외한다
#     (3) 출처 불명     — 낡은/로컬 파일을 조용히 읽는다 → 출처·건수·기간을 반드시 출력한다
#   (2)(3)은 이 검사가 **파일이 없을 때만** 에러를 내던 탓에 오래 숨어 있었다.


# 테스트가 만든 "가짜 청산 기록"을 운영 실적으로 집계하면 안 된다.
# 실제 사례: 로컬 `archive/db/position_history.json` 149건 중 **148건이 테스트 합성**
#   이었다 (tests/test_p1_610_multi_position.py, test_reconcile_dry_run_guard.py,
#   test_pnl.py 가 운영 경로에 직접 쓴다 — 테스트를 돌릴 때마다 4건씩 늘어난다).
#   실거래는 1건(`reconcile_live_cleared`)뿐인데 `take_profit` 46건으로 보였다.
TEST_EXIT_REASONS = frozenset({"test", "force_exit_test", "test_force_exit"})
TEST_ENTRY_MARKERS = ("test", "테스트")
# 진입~청산이 1초 미만이면 실거래가 아니다. 운영은 분 단위 사이클이고
# PriceWatcher도 10초 간격이다. 실제 reconcile 기록은 보유가 며칠이다.
SYNTHETIC_HOLD_SEC = 1.0


def _parse_dt(v):
    try:
        return _dt.datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None


def _synthetic_why(r):
    """합성(테스트) 레코드면 그 이유를, 실거래로 보이면 None을 돌려준다."""
    if str(r.get("exit_reason", "")) in TEST_EXIT_REASONS:
        return "exit_reason=test"
    entry_reason = str(r.get("entry_reason", "")).lower()
    if any(m in entry_reason for m in TEST_ENTRY_MARKERS):
        return "entry_reason=test"
    a, b = _parse_dt(r.get("entry_time")), _parse_dt(r.get("exit_time"))
    if a and b and 0 <= (b - a).total_seconds() < SYNTHETIC_HOLD_SEC:
        return "hold<1s"
    return None


def _exit_reason_catalog():
    """코드에 정의된 청산 사유 문자열을 전수 수집한다 (enum 값)."""
    out = {}
    pat = re.compile(r'^\s*([A-Z_][A-Z0-9_]*)\s*=\s*"([a-z0-9_]+)"')
    for f in _py_files():
        try:
            lines = open(f, encoding="utf-8").read().split("\n")
        except OSError:
            continue
        in_enum = False
        for ln in lines:
            if re.match(r"^\s*class \w*(ExitReason|Reason)\w*", ln):
                in_enum = True
                continue
            if in_enum:
                if ln.strip() and not ln.startswith((" ", "\t")):
                    in_enum = False
                    continue
                m = pat.match(ln)
                if m:
                    out.setdefault(m.group(2), []).append(
                        f"{os.path.relpath(f, ROOT)}:{m.group(1)}")
    return out


def c5_never_executed(history_path=None, stats_path=None):
    """정의된 청산 사유 중 **어느 기록에도** 한 번도 없는 것을 보고한다.

    🔴 2026-10-05 수정: 처음엔 `position_history`만 봤는데, **기록 누락을
       "실행 안 됨"으로 오판**했다.
       실제: `take_profit_2`가 0건으로 나와 "TP2 미도달"이라 보고했으나,
             `all_trades`에는 2026-08-20에 발동 기록이 있었다.
             부분익절 히스토리 누락 버그(2026-08-23 `a9eabba`에서 수정)로
             `position_history`에만 안 남았던 것이다.
    → **두 기록을 모두 본다.** 한쪽에라도 있으면 "실행됨"이다.

    🔴 2026-10-11 2차 수정 — 집계가 거짓말하는 나머지 경로를 막는다:
       (2) **테스트 레코드 제외.** 로컬 `archive/db/position_history.json`은
           149건 중 148건이 테스트 합성이었다. `take_profit` 46건으로 보였지만
           실거래는 1건뿐이다. 합성 레코드는 "운영에서 실행됨"의 증거가 아니다.
       (3) **출처를 반드시 출력한다.** 이전엔 파일이 *없을 때만* 에러를 냈다.
           낡은 파일·로컬 파일을 찾으면 조용히 권위 있는 집계처럼 보고했다.
           이제 경로·총건수·제외건수·기간을 `meta`에 담아 함께 돌려준다.

    Returns: {"catalog": N, "observed": {...}, "never": [...], "sources": {...},
              "meta": {"files": [...], "warnings": [...]}}
              observed = **합성 제외 후** 운영 집계
              meta.files[].excluded_by = 제외 사유별 건수
    """
    catalog = _exit_reason_catalog()
    # 🔴 경로 순서가 결과를 바꾼다 (2026-10-05 실측, 같은 도구·같은 코드):
    #      coinet-phase3/archive/db  (컨테이너 마운트 = 정본)  → 0건 **8종**
    #      NAS 리포 옆 coinet/archive/db (2026-03-04에 멈춘 잔재) → 0건 **12종**
    #      로컬 리포 archive/db (149건 중 148건 테스트 합성)      → 0건 **18종**
    #    NAS에서 돌리면 ROOT가 `/volume2/.../coinet`이라 **낡은 잔재**를 읽었다.
    #    그래서 컨테이너가 실제로 쓰는 경로를 1순위로 둔다.
    LIVE_DB = "/volume2/data1/my_project/coinet-phase3/archive/db"
    paths = [history_path] if history_path else [
        os.path.join(LIVE_DB, "position_history.json"),
        os.path.join(ROOT, "archive", "db", "position_history.json"),
        os.path.join(ROOT, "archive", "position_history", "position_history.json"),
    ]
    records, hist_path = None, None
    for cand in paths:
        if cand and os.path.exists(cand):
            try:
                d = json.load(open(cand, encoding="utf-8"))
                records = d["records"] if isinstance(d, dict) and "records" in d else d
                hist_path = cand
                break
            except (OSError, json.JSONDecodeError, KeyError):
                continue
    if records is None:
        return {"catalog": len(catalog), "observed": {}, "never": [],
                "error": "position_history.json을 찾을 수 없다 — NAS 데이터로 돌릴 것"}

    observed, sources, files = {}, {}, []

    def _tally(rows, path, role, label):
        """합성 레코드를 걸러내고 집계한다. 출처 통계를 files에 append한다."""
        total = counted = 0
        excluded_by, times = {}, []
        for r in rows:
            if not isinstance(r, dict):
                continue
            total += 1
            why = _synthetic_why(r)
            if why:
                excluded_by[why] = excluded_by.get(why, 0) + 1
                continue
            reason = str(r.get("exit_reason", ""))
            for prefix in ("closed_", "reconcile_", "recovered_closing_"):
                if reason.startswith(prefix):
                    reason = reason[len(prefix):]
            base = reason.split(" ")[0]  # "take_profit (10.45% >= ...)" 꼬리 제거
            if not base:
                # 청산 사유가 없는 레코드 = 진입(BUY) 기록이다. 청산 집계 대상이 아니다.
                # 🔴 이것도 반드시 세어서 보고한다. 조용히 버리면
                #    "제외 85건"인데 내역 합이 17건인 식으로 숫자가 안 맞는다
                #    (실제로 NAS 데이터 227건 중 74건이 진입 기록이었다).
                excluded_by["청산사유 없음(진입기록)"] = \
                    excluded_by.get("청산사유 없음(진입기록)", 0) + 1
                continue
            counted += 1
            t = _parse_dt(r.get("exit_time") or r.get("timestamp"))
            if t:
                times.append(t)   # 집계에 **쓴** 레코드의 기간만 보고한다
            observed[base] = observed.get(base, 0) + 1
            sources.setdefault(base, set()).add(label)
        files.append({
            "role": role,
            "path": os.path.relpath(path, ROOT) if path else None,
            "total": total,
            "counted": counted,
            "excluded": total - counted,
            "excluded_by": excluded_by,
            "range": [min(times).isoformat()[:10], max(times).isoformat()[:10]] if times else None,
        })

    _tally(records, hist_path, "position_history", "history")

    # all_trades도 함께 — history 기록 누락을 "실행 안 됨"으로 오판하지 않기 위해
    sp = stats_path
    if not sp:
        for cand in (os.path.join(os.path.dirname(hist_path or ""), "trading_stats.json"),
                     os.path.join(ROOT, "archive", "db", "trading_stats.json")):
            # 장부는 **히스토리와 같은 디렉터리**에서 찾는다.
            # 서로 다른 세대의 파일을 짝지으면 "한쪽에만 있다"가 전부 거짓이 된다.
            if cand and os.path.exists(cand):
                sp = cand
                break
        sp = sp or os.path.join(ROOT, "archive", "db", "trading_stats.json")
    if os.path.exists(sp):
        try:
            _tally(json.load(open(sp, encoding="utf-8")).get("all_trades", []),
                   sp, "trading_stats.all_trades", "all_trades")
        except (OSError, json.JSONDecodeError):
            files.append({"role": "trading_stats.all_trades",
                          "path": os.path.relpath(sp, ROOT), "total": 0, "counted": 0,
                          "excluded": 0, "excluded_by": {}, "range": None,
                          "note": "읽기 실패"})
    else:
        files.append({"role": "trading_stats.all_trades",
                      "path": os.path.relpath(sp, ROOT), "total": 0, "counted": 0,
                      "excluded": 0, "excluded_by": {}, "range": None,
                      "note": "파일 없음"})

    # ── 출처가 운영 데이터인지 소리 내어 의심한다
    warnings = []
    real = sum(f["counted"] for f in files)
    gross = sum(f["total"] for f in files)
    if real == 0:
        warnings.append(
            f"집계 대상 레코드가 0건이다 (원본 {gross}건 전부 테스트/합성). "
            "이 결과로 '0건'을 판단하면 안 된다 — 운영 데이터로 다시 돌릴 것")
    elif gross and real < gross * 0.5:
        warnings.append(
            f"레코드의 {100 * (gross - real) / gross:.0f}%가 테스트/합성이다 "
            f"({gross}건 중 {real}건만 운영). 운영 데이터가 맞는지 확인할 것")
    if real and real < 20:
        warnings.append(f"운영 레코드가 {real}건뿐이다 — 표본이 작아 '0건'의 의미가 약하다")
    # 낡은 데이터 경고 — 이게 없어서 2026-03-04에 멈춘 파일을 7개월간 못 알아봤다.
    # 판정은 `data_source`에 모아둔다 (같은 판정을 여러 벌 두면 갈라진다 — X-08 교훈).
    latest = max((f["range"][1] for f in files if f.get("range")), default=None)
    _w = _stale_warning(latest)
    if _w:
        warnings.append(_w)
    for f in files:
        if f.get("note"):
            warnings.append(f"{f['role']}: {f['note']} ({f['path']}) — "
                            "한쪽만 보면 기록 누락을 '실행 안 됨'으로 오판한다")

    never = sorted(k for k in catalog if observed.get(k, 0) == 0)
    return {"catalog": len(catalog), "observed": observed, "never": never,
            "defs": catalog,
            "sources": {k: sorted(v) for k, v in sources.items()},
            "meta": {"files": files, "warnings": warnings}}


def main():
    as_json = "--json" in sys.argv
    r = {
        "C1_unreferenced": c1_unreferenced(),
        "C2_read_but_unused": c2_read_but_unused(),
        "C3_dry_run_asymmetry": c3_dry_run_asymmetry(),
        "C4_formula_variants": c4_formula_divergence(),
        "C5_never_executed": c5_never_executed(),
    }
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    print("=" * 76)
    print("설정·코드 배선 기계 대조")
    print("=" * 76)

    print(f"\n[C1] .env에 있으나 코드 참조 0회 — {len(r['C1_unreferenced'])}건")
    if env_file_missing():
        # 🔴 "0건"으로 읽히면 안 된다. 대조할 목록 자체가 없다.
        print(f"     🔴 **검사 불가** — `.env`가 없다 ({os.path.relpath(ENV_PATH, ROOT)}). "
              "0건은 '문제 없음'이 아니라 '확인 안 함'이다")
        print("        .env는 gitignore 대상이다 — 워크트리/CI에서는 없는 게 정상이다")
    for k in r["C1_unreferenced"]:
        print(f"     {k}")

    print(f"\n[C2] getenv로 읽었으나 값을 쓰지 않음 — {len(r['C2_read_but_unused'])}건")
    print("     ⚠️ LONG_TRAIL_* 유형. 설정이 있어 '작동한다'고 오해하게 된다")
    for d in r["C2_read_but_unused"]:
        print(f"     {d['env']:32s} {d['file']}  ({d['var']})")

    print(f"\n[C3] LONG/SHORT DRY_RUN 분기 비대칭 — {len(r['C3_dry_run_asymmetry'])}건")
    for d in r["C3_dry_run_asymmetry"]:
        print(f"     {d}")

    v = r["C4_formula_variants"]
    print(f"\n[C4] pnl 계산 수식 변종 — {len(v)}종")
    if len(v) > 1:
        print("     ⚠️ 같은 값을 다른 수식으로 계산하면 화면마다 숫자가 달라진다 (X-08)")
    for expr, locs in v.items():
        print(f"     {expr}")
        for l in locs:
            print(f"        └ {l}")

    c5 = r["C5_never_executed"]   # 재호출하지 않는다 (파일을 두 번 읽는다)
    print(f"\n[C5] 코드에 있으나 실행 흔적 0건 — {len(c5.get('never', []))}건 "
          f"(정의 {c5.get('catalog', 0)}종)")
    if c5.get("error"):
        print(f"     ⚠️ {c5['error']}")
    else:
        meta = c5.get("meta", {})

        # ── 출처를 먼저 밝힌다. 이게 없으면 낡은 파일로 낸 숫자를 구분할 수 없다
        print("     ── 집계에 쓴 데이터 ──")
        for f in meta.get("files", []):
            rng = f" {f['range'][0]}~{f['range'][1]}" if f.get("range") else " 기간없음"
            note = f"  ⚠️{f['note']}" if f.get("note") else ""
            print(f"     {f['role']:26s} {f['path']}")
            print(f"       {'운영 ' + str(f['counted']) + '건':12s}"
                  f" / 원본 {f['total']}건 (제외 {f['excluded']}건){rng}{note}")
            if f.get("excluded_by"):
                detail = ", ".join(f"{k} {v}건" for k, v in sorted(f["excluded_by"].items()))
                print(f"       제외 내역: {detail}")

        for w in meta.get("warnings", []):
            print(f"     🔴 {w}")

        print("     🔴 '0건'은 버그가 아니라 **검증 안 됨**이다 "
              "(발생 조건이 아직 안 온 것과 도달 불가를 구분할 수 없다)")
        print("     🔴 그리고 '정말 0건인가'를 먼저 의심할 것 — 위 출처를 보고 판단한다")
        for k in c5["never"]:
            print(f"     {k:24s} ← {', '.join(c5['defs'][k][:2])}")
        print("     ── 실행된 것 (운영 레코드만) ──")
        if not c5["observed"]:
            print("     (없음)")
        for k, v in sorted(c5["observed"].items(), key=lambda x: -x[1])[:8]:
            src = ", ".join(c5.get("sources", {}).get(k, []))
            # 한쪽에만 있으면 기록 누락 신호 — 단 reconcile(cleared)은 장부에 안 남는 게 정상
            flag = "  ← 한쪽 기록에만" if src and "," not in src else ""
            print(f"     {k:24s} {v}건  [{src}]{flag}")

    print("\n" + "=" * 76)
    return 0


if __name__ == "__main__":
    sys.exit(main())
