# Tag: util (보조 기능 - 거래 리포트 HTML 생성)
# Path: scripts/report/generate_dashboard.py
"""
거래 대시보드 HTML 생성 스크립트

Usage:
    python scripts/report/generate_dashboard.py
    → archive/reports/dashboard_YYYY-MM-DD.html
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

# 프로젝트 루트 기준 경로
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "archive" / "db" / "position_history.json"
OUTPUT_DIR = PROJECT_ROOT / "archive" / "reports"

CHARTJS_URL = "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"
CHARTJS_ADAPTER_URL = "https://cdn.jsdelivr.net/npm/chartjs-adapter-date-fns@3.0.0/dist/chartjs-adapter-date-fns.bundle.min.js"
CHARTJS_CACHE_DIR = PROJECT_ROOT / "archive" / "reports" / ".cache"


def fetch_js(url: str, name: str) -> str:
    """JS를 CDN에서 가져와 캐시, 실패 시 CDN 태그 반환"""
    CHARTJS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CHARTJS_CACHE_DIR / name

    # 캐시 있으면 재사용
    if cache_file.exists():
        return cache_file.read_text(encoding="utf-8")

    # CDN에서 다운로드
    try:
        print(f"[Dashboard] Fetching {name} from CDN...")
        req = urllib.request.Request(url, headers={"User-Agent": "coinet-dashboard/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            js_content = resp.read().decode("utf-8")
        cache_file.write_text(js_content, encoding="utf-8")
        print(f"[Dashboard] Cached {name} ({len(js_content) // 1024}KB)")
        return js_content
    except Exception as e:
        print(f"[Dashboard] CDN fetch failed ({name}): {e}")
        return None


def load_records():
    """position_history.json 에서 종료된 거래만 로드"""
    if not DB_PATH.exists():
        print(f"[ERROR] {DB_PATH} not found", file=sys.stderr)
        sys.exit(1)

    with open(DB_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    records = data.get("records", [])
    # exit_price > 0 인 것만 (종료된 거래)
    closed = [r for r in records if r.get("exit_price", 0) > 0]
    # exit_time 기준 정렬
    closed.sort(key=lambda r: r.get("exit_time", ""))
    return closed


def calc_stats(records):
    """통계 계산"""
    if not records:
        return {
            "total": 0, "wins": 0, "losses": 0, "win_rate": 0,
            "total_pnl": 0, "avg_win": 0, "avg_loss": 0, "profit_factor": None,
        }

    wins = [r for r in records if r.get("pnl", 0) > 0]
    losses = [r for r in records if r.get("pnl", 0) < 0]
    draws = [r for r in records if r.get("pnl", 0) == 0]

    total_win_pnl = sum(r["pnl"] for r in wins)
    total_loss_pnl = abs(sum(r["pnl"] for r in losses))

    return {
        "total": len(records),
        "wins": len(wins),
        "losses": len(losses),
        "draws": len(draws),
        "win_rate": len(wins) / len(records) * 100 if records else 0,
        "total_pnl": sum(r.get("pnl", 0) for r in records),
        "avg_win": total_win_pnl / len(wins) if wins else 0,
        "avg_loss": total_loss_pnl / len(losses) if losses else 0,
        "profit_factor": total_win_pnl / total_loss_pnl if total_loss_pnl > 0 else float("inf") if total_win_pnl > 0 else 0,
    }


def records_to_json(records):
    """레코드를 JS에서 사용할 JSON 문자열로 변환"""
    js_records = []
    for r in records:
        js_records.append({
            "track": r.get("track", ""),
            "symbol": r.get("symbol", ""),
            "entry_price": r.get("entry_price", 0),
            "exit_price": r.get("exit_price", 0),
            "quantity": r.get("quantity", 0),
            "entry_time": r.get("entry_time", ""),
            "exit_time": r.get("exit_time", ""),
            "exit_reason": r.get("exit_reason", ""),
            "pnl": r.get("pnl", 0),
            "pnl_pct": r.get("pnl_pct", 0),
        })
    # </script> 이스케이프 (XSS 방지: HTML script 블록 탈출 차단)
    return json.dumps(js_records, ensure_ascii=False).replace("</", "<\\/")


def generate_html(records):
    """HTML 대시보드 생성"""
    # Chart.js 인라인 임베드 (텔레그램 뷰어 등 오프라인 대응)
    chartjs_code = fetch_js(CHARTJS_URL, "chart.umd.min.js")
    adapter_code = fetch_js(CHARTJS_ADAPTER_URL, "chartjs-adapter-date-fns.bundle.min.js")

    if chartjs_code and adapter_code:
        chartjs_tags = f"<script>{chartjs_code}</script>\n<script>{adapter_code}</script>"
    else:
        # 인라인 실패 시 CDN 폴백
        chartjs_tags = (
            '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>\n'
            '<script src="https://cdn.jsdelivr.net/npm/chartjs-adapter-date-fns@3.0.0/dist/chartjs-adapter-date-fns.bundle.min.js"></script>'
        )

    stats_all = calc_stats(records)
    short_records = [r for r in records if r.get("track") == "SHORT"]
    long_records = [r for r in records if r.get("track") == "LONG"]
    stats_short = calc_stats(short_records)
    stats_long = calc_stats(long_records)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    records_json = records_to_json(records)

    def _fmt_pf(pf):
        if pf is None: return "-"
        if pf == float("inf"): return "INF"
        return f"{pf:.2f}"

    pf_all = _fmt_pf(stats_all["profit_factor"])
    pf_short = _fmt_pf(stats_short["profit_factor"])
    pf_long = _fmt_pf(stats_long["profit_factor"])

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>coinet Trading Dashboard</title>
{chartjs_tags}
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f1117; color: #e1e5ee; padding: 20px; }}
.header {{ text-align: center; margin-bottom: 24px; }}
.header h1 {{ font-size: 24px; color: #fff; }}
.header .sub {{ color: #8b92a5; font-size: 13px; margin-top: 4px; }}
.filter-bar {{ display: flex; justify-content: center; gap: 8px; margin-bottom: 24px; }}
.filter-btn {{ padding: 8px 20px; border: 1px solid #2a2e3a; border-radius: 6px; background: #1a1d27; color: #8b92a5; cursor: pointer; font-size: 13px; transition: all 0.2s; }}
.filter-btn:hover {{ border-color: #4a9eff; color: #4a9eff; }}
.filter-btn.active {{ background: #4a9eff; color: #fff; border-color: #4a9eff; }}
.stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 24px; }}
.stat-card {{ background: #1a1d27; border: 1px solid #2a2e3a; border-radius: 8px; padding: 16px; text-align: center; }}
.stat-card .label {{ font-size: 11px; color: #8b92a5; text-transform: uppercase; letter-spacing: 0.5px; }}
.stat-card .value {{ font-size: 22px; font-weight: 700; margin-top: 6px; }}
.stat-card .value.green {{ color: #00c853; }}
.stat-card .value.red {{ color: #ff5252; }}
.stat-card .value.blue {{ color: #4a9eff; }}
.track-tabs {{ display: flex; gap: 8px; margin-bottom: 16px; }}
.track-tab {{ padding: 6px 16px; border: 1px solid #2a2e3a; border-radius: 6px; background: #1a1d27; color: #8b92a5; cursor: pointer; font-size: 13px; }}
.track-tab.active {{ background: #4a9eff; color: #fff; border-color: #4a9eff; }}
.charts-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 24px; }}
@media (max-width: 800px) {{ .charts-grid {{ grid-template-columns: 1fr; }} }}
.chart-box {{ background: #1a1d27; border: 1px solid #2a2e3a; border-radius: 8px; padding: 16px; }}
.chart-box h3 {{ font-size: 14px; color: #8b92a5; margin-bottom: 12px; }}
.chart-box canvas {{ width: 100% !important; }}
.table-box {{ background: #1a1d27; border: 1px solid #2a2e3a; border-radius: 8px; padding: 16px; overflow-x: auto; }}
.table-box h3 {{ font-size: 14px; color: #8b92a5; margin-bottom: 12px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th {{ padding: 10px 8px; text-align: left; border-bottom: 1px solid #2a2e3a; color: #8b92a5; cursor: pointer; user-select: none; white-space: nowrap; }}
th:hover {{ color: #4a9eff; }}
th.sorted-asc::after {{ content: ' \\25B2'; }}
th.sorted-desc::after {{ content: ' \\25BC'; }}
td {{ padding: 8px; border-bottom: 1px solid #1e2130; white-space: nowrap; }}
tr:hover {{ background: #1e2130; }}
.badge {{ padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }}
.badge.short {{ background: rgba(255,82,82,0.15); color: #ff5252; }}
.badge.long {{ background: rgba(74,158,255,0.15); color: #4a9eff; }}
.pnl-pos {{ color: #00c853; }}
.pnl-neg {{ color: #ff5252; }}
.section-stats {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-bottom: 16px; }}
.section-stats .mini-card {{ background: #12141c; border: 1px solid #2a2e3a; border-radius: 6px; padding: 10px; text-align: center; }}
.section-stats .mini-card .lbl {{ font-size: 10px; color: #8b92a5; }}
.section-stats .mini-card .val {{ font-size: 16px; font-weight: 700; margin-top: 2px; }}
</style>
</head>
<body>

<div class="header">
  <h1>coinet Trading Dashboard</h1>
  <div class="sub">Generated: {now_str}</div>
</div>

<div class="filter-bar">
  <button class="filter-btn" data-period="1d">1D</button>
  <button class="filter-btn" data-period="7d">1W</button>
  <button class="filter-btn" data-period="30d">1M</button>
  <button class="filter-btn active" data-period="all">ALL</button>
</div>

<div id="stats-container">
  <div class="stats-grid" id="stats-grid"></div>
</div>

<div class="track-tabs">
  <button class="track-tab active" data-track="all">All</button>
  <button class="track-tab" data-track="SHORT">SHORT</button>
  <button class="track-tab" data-track="LONG">LONG</button>
</div>

<div class="section-stats" id="track-stats"></div>

<div class="charts-grid">
  <div class="chart-box">
    <h3>Cumulative PnL</h3>
    <canvas id="chartCumPnl"></canvas>
  </div>
  <div class="chart-box">
    <h3>Daily PnL</h3>
    <canvas id="chartDailyPnl"></canvas>
  </div>
  <div class="chart-box">
    <h3>Win / Loss Ratio</h3>
    <canvas id="chartPie"></canvas>
  </div>
  <div class="chart-box">
    <h3>PnL Distribution by Track</h3>
    <canvas id="chartTrack"></canvas>
  </div>
</div>

<div class="table-box">
  <h3>Trade History</h3>
  <table id="tradeTable">
    <thead>
      <tr>
        <th data-col="idx">#</th>
        <th data-col="track">Track</th>
        <th data-col="symbol">Symbol</th>
        <th data-col="entry_price">Entry</th>
        <th data-col="exit_price">Exit</th>
        <th data-col="pnl_pct">PnL %</th>
        <th data-col="pnl">PnL (KRW)</th>
        <th data-col="exit_reason">Reason</th>
        <th data-col="entry_time">Entry Time</th>
        <th data-col="exit_time">Exit Time</th>
      </tr>
    </thead>
    <tbody id="tradeBody"></tbody>
  </table>
</div>

<script>
const ALL_RECORDS = {records_json};

let currentPeriod = 'all';
let currentTrack = 'all';
let sortCol = 'exit_time';
let sortDir = 'desc';

// ---- Utility ----
function filterRecords() {{
  let recs = ALL_RECORDS;
  // Period filter
  if (currentPeriod !== 'all') {{
    const days = parseInt(currentPeriod);
    const cutoff = new Date(Date.now() - days * 86400000);
    recs = recs.filter(r => new Date(r.exit_time) >= cutoff);
  }}
  // Track filter
  if (currentTrack !== 'all') {{
    recs = recs.filter(r => r.track === currentTrack);
  }}
  return recs;
}}

function calcStats(recs) {{
  if (!recs.length) return {{ total:0, wins:0, losses:0, draws:0, winRate:0, totalPnl:0, avgWin:0, avgLoss:0, pf:null }};
  const wins = recs.filter(r => r.pnl > 0);
  const losses = recs.filter(r => r.pnl < 0);
  const draws = recs.filter(r => r.pnl === 0);
  const totalWin = wins.reduce((s,r) => s + r.pnl, 0);
  const totalLoss = Math.abs(losses.reduce((s,r) => s + r.pnl, 0));
  return {{
    total: recs.length,
    wins: wins.length,
    losses: losses.length,
    draws: draws.length,
    winRate: (wins.length / recs.length * 100),
    totalPnl: recs.reduce((s,r) => s + r.pnl, 0),
    avgWin: wins.length ? totalWin / wins.length : 0,
    avgLoss: losses.length ? totalLoss / losses.length : 0,
    pf: totalLoss > 0 ? totalWin / totalLoss : (totalWin > 0 ? Infinity : 0),
  }};
}}

function fmt(n, dec=0) {{ return n.toLocaleString('ko-KR', {{maximumFractionDigits: dec}}); }}
function fmtPct(n) {{ return (n >= 0 ? '+' : '') + n.toFixed(2) + '%'; }}
function fmtPnl(n) {{ return (n >= 0 ? '+' : '') + fmt(n, 0); }}

// ---- Stats Cards ----
function renderStats() {{
  const recs = filterRecords();
  const s = calcStats(recs);
  const pfStr = s.pf === null ? '-' : s.pf === Infinity ? 'INF' : s.pf.toFixed(2);
  const pnlClass = s.totalPnl >= 0 ? 'green' : 'red';
  document.getElementById('stats-grid').innerHTML = `
    <div class="stat-card"><div class="label">Total Trades</div><div class="value blue">${{s.total}}</div></div>
    <div class="stat-card"><div class="label">Win Rate</div><div class="value ${{s.winRate >= 50 ? 'green' : 'red'}}">${{s.winRate.toFixed(1)}}%</div></div>
    <div class="stat-card"><div class="label">Total PnL</div><div class="value ${{pnlClass}}">${{fmtPnl(s.totalPnl)}}</div></div>
    <div class="stat-card"><div class="label">Profit Factor</div><div class="value blue">${{pfStr}}</div></div>
    <div class="stat-card"><div class="label">Avg Win</div><div class="value green">${{fmt(s.avgWin, 0)}}</div></div>
    <div class="stat-card"><div class="label">Avg Loss</div><div class="value red">${{fmt(s.avgLoss, 0)}}</div></div>
  `;

  // Track sub-stats
  const shortRecs = recs.filter(r => r.track === 'SHORT');
  const longRecs = recs.filter(r => r.track === 'LONG');
  const ss = calcStats(shortRecs);
  const ls = calcStats(longRecs);
  document.getElementById('track-stats').innerHTML = `
    <div class="mini-card"><div class="lbl">SHORT Trades</div><div class="val" style="color:#ff5252">${{ss.total}} (${{ss.winRate.toFixed(0)}}%W)</div></div>
    <div class="mini-card"><div class="lbl">LONG Trades</div><div class="val" style="color:#4a9eff">${{ls.total}} (${{ls.winRate.toFixed(0)}}%W)</div></div>
    <div class="mini-card"><div class="lbl">Wins / Losses</div><div class="val">${{ss.wins+ls.wins}}W ${{ss.losses+ls.losses}}L</div></div>
  `;
}}

// ---- Charts ----
let chartCum, chartDaily, chartPie, chartTrack;

function destroyCharts() {{
  [chartCum, chartDaily, chartPie, chartTrack].forEach(c => {{ if(c) c.destroy(); }});
}}

function renderCharts() {{
  destroyCharts();
  const recs = filterRecords();
  if (!recs.length) return;

  // 1. Cumulative PnL
  let cumPnl = 0;
  const cumData = recs.map(r => {{
    cumPnl += r.pnl;
    return {{ x: r.exit_time, y: cumPnl }};
  }});
  chartCum = new Chart(document.getElementById('chartCumPnl'), {{
    type: 'line',
    data: {{
      datasets: [{{
        label: 'Cumulative PnL (KRW)',
        data: cumData,
        borderColor: cumPnl >= 0 ? '#00c853' : '#ff5252',
        backgroundColor: cumPnl >= 0 ? 'rgba(0,200,83,0.1)' : 'rgba(255,82,82,0.1)',
        fill: true,
        tension: 0.3,
        pointRadius: 3,
      }}],
    }},
    options: {{
      responsive: true,
      scales: {{
        x: {{ type: 'time', time: {{ unit: 'day' }}, ticks: {{ color: '#8b92a5' }}, grid: {{ color: '#1e2130' }} }},
        y: {{ ticks: {{ color: '#8b92a5' }}, grid: {{ color: '#1e2130' }} }},
      }},
      plugins: {{ legend: {{ display: false }} }},
    }},
  }});

  // 2. Daily PnL bar
  const dailyMap = {{}};
  recs.forEach(r => {{
    const day = r.exit_time.slice(0, 10);
    dailyMap[day] = (dailyMap[day] || 0) + r.pnl;
  }});
  const dailyLabels = Object.keys(dailyMap).sort();
  const dailyValues = dailyLabels.map(d => dailyMap[d]);
  const dailyColors = dailyValues.map(v => v >= 0 ? '#00c853' : '#ff5252');
  chartDaily = new Chart(document.getElementById('chartDailyPnl'), {{
    type: 'bar',
    data: {{
      labels: dailyLabels,
      datasets: [{{ label: 'Daily PnL', data: dailyValues, backgroundColor: dailyColors }}],
    }},
    options: {{
      responsive: true,
      scales: {{
        x: {{ ticks: {{ color: '#8b92a5' }}, grid: {{ color: '#1e2130' }} }},
        y: {{ ticks: {{ color: '#8b92a5' }}, grid: {{ color: '#1e2130' }} }},
      }},
      plugins: {{ legend: {{ display: false }} }},
    }},
  }});

  // 3. Win/Loss Pie
  const st = calcStats(recs);
  chartPie = new Chart(document.getElementById('chartPie'), {{
    type: 'doughnut',
    data: {{
      labels: ['Win', 'Loss', 'Draw'],
      datasets: [{{ data: [st.wins, st.losses, st.draws], backgroundColor: ['#00c853', '#ff5252', '#8b92a5'] }}],
    }},
    options: {{
      responsive: true,
      plugins: {{
        legend: {{ position: 'bottom', labels: {{ color: '#8b92a5' }} }},
      }},
    }},
  }});

  // 4. Track PnL comparison
  const shortPnl = recs.filter(r => r.track === 'SHORT').reduce((s,r) => s + r.pnl, 0);
  const longPnl = recs.filter(r => r.track === 'LONG').reduce((s,r) => s + r.pnl, 0);
  chartTrack = new Chart(document.getElementById('chartTrack'), {{
    type: 'bar',
    data: {{
      labels: ['SHORT', 'LONG'],
      datasets: [{{
        label: 'Total PnL',
        data: [shortPnl, longPnl],
        backgroundColor: ['rgba(255,82,82,0.7)', 'rgba(74,158,255,0.7)'],
        borderColor: ['#ff5252', '#4a9eff'],
        borderWidth: 1,
      }}],
    }},
    options: {{
      responsive: true,
      indexAxis: 'y',
      scales: {{
        x: {{ ticks: {{ color: '#8b92a5' }}, grid: {{ color: '#1e2130' }} }},
        y: {{ ticks: {{ color: '#8b92a5' }}, grid: {{ color: '#1e2130' }} }},
      }},
      plugins: {{ legend: {{ display: false }} }},
    }},
  }});
}}

// ---- Table ----
function renderTable() {{
  const recs = filterRecords().slice();
  // Sort
  recs.sort((a, b) => {{
    let va = a[sortCol], vb = b[sortCol];
    if (typeof va === 'string') return sortDir === 'asc' ? va.localeCompare(vb) : vb.localeCompare(va);
    return sortDir === 'asc' ? va - vb : vb - va;
  }});

  const tbody = document.getElementById('tradeBody');
  tbody.innerHTML = recs.map((r, i) => {{
    const pnlCls = r.pnl >= 0 ? 'pnl-pos' : 'pnl-neg';
    const trackCls = r.track === 'SHORT' ? 'short' : 'long';
    const entryT = r.entry_time ? r.entry_time.replace('T', ' ').slice(0, 19) : '';
    const exitT = r.exit_time ? r.exit_time.replace('T', ' ').slice(0, 19) : '';
    return `<tr>
      <td>${{i+1}}</td>
      <td><span class="badge ${{trackCls}}">${{r.track}}</span></td>
      <td>${{r.symbol}}</td>
      <td>${{fmt(r.entry_price)}}</td>
      <td>${{fmt(r.exit_price)}}</td>
      <td class="${{pnlCls}}">${{fmtPct(r.pnl_pct)}}</td>
      <td class="${{pnlCls}}">${{fmtPnl(r.pnl)}}</td>
      <td>${{r.exit_reason}}</td>
      <td>${{entryT}}</td>
      <td>${{exitT}}</td>
    </tr>`;
  }}).join('');

  // Update sort indicator
  document.querySelectorAll('#tradeTable th').forEach(th => {{
    th.classList.remove('sorted-asc', 'sorted-desc');
    if (th.dataset.col === sortCol) th.classList.add(sortDir === 'asc' ? 'sorted-asc' : 'sorted-desc');
  }});
}}

// ---- Events ----
document.querySelectorAll('.filter-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    currentPeriod = btn.dataset.period;
    refresh();
  }});
}});

document.querySelectorAll('.track-tab').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.track-tab').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    currentTrack = btn.dataset.track;
    refresh();
  }});
}});

document.querySelectorAll('#tradeTable th').forEach(th => {{
  th.addEventListener('click', () => {{
    const col = th.dataset.col;
    if (!col) return;
    if (sortCol === col) sortDir = sortDir === 'asc' ? 'desc' : 'asc';
    else {{ sortCol = col; sortDir = 'desc'; }}
    renderTable();
  }});
}});

function refresh() {{
  renderStats();
  renderCharts();
  renderTable();
}}

// Init
refresh();
</script>
</body>
</html>"""

    return html


def main():
    records = load_records()
    print(f"[Dashboard] Loaded {len(records)} closed trades from {DB_PATH}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime("%Y-%m-%d")
    out_path = OUTPUT_DIR / f"dashboard_{date_str}.html"

    html = generate_html(records)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"[Dashboard] Generated: {out_path}")
    print(f"[Dashboard] File size: {out_path.stat().st_size / 1024:.1f} KB")
    return str(out_path)


if __name__ == "__main__":
    main()
