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

사용:
  venv/bin/python scripts/audit_config_wiring.py          # 전체 보고
  venv/bin/python scripts/audit_config_wiring.py --json   # 테스트용
"""

import ast
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 동적으로 조립해 읽는 설정 — C1에서 오탐이므로 제외
DYNAMIC_PREFIXES = ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "UPBIT_")


def _py_files():
    out = []
    for pat in ("src/**/*.py", "main.py", "dashboard/*.py"):
        out += glob.glob(os.path.join(ROOT, pat), recursive=True)
    return [f for f in out if "__pycache__" not in f]


def _env_keys():
    p = os.path.join(ROOT, ".env")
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


def main():
    as_json = "--json" in sys.argv
    r = {
        "C1_unreferenced": c1_unreferenced(),
        "C2_read_but_unused": c2_read_but_unused(),
        "C3_dry_run_asymmetry": c3_dry_run_asymmetry(),
        "C4_formula_variants": c4_formula_divergence(),
    }
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    print("=" * 76)
    print("설정·코드 배선 기계 대조")
    print("=" * 76)

    print(f"\n[C1] .env에 있으나 코드 참조 0회 — {len(r['C1_unreferenced'])}건")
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

    print("\n" + "=" * 76)
    return 0


if __name__ == "__main__":
    sys.exit(main())
