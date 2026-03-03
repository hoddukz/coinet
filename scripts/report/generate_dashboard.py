# Tag: util (보조 기능 - 거래 리포트 PNG 대시보드 생성)
# Path: scripts/report/generate_dashboard.py
"""
Trading dashboard PNG generation script using matplotlib.

Usage:
    python scripts/report/generate_dashboard.py
    -> archive/reports/dashboard_YYYY-MM-DD.png
"""

import json
import sys
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from matplotlib.patches import FancyBboxPatch

plt.rcParams['font.family'] = 'DejaVu Sans'

# Project root based paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "archive" / "db" / "position_history.json"
OUTPUT_DIR = PROJECT_ROOT / "archive" / "reports"

# Color scheme
BG_FIGURE = '#0f1117'
BG_AXES = '#1a1d27'
COLOR_GREEN = '#00c853'
COLOR_RED = '#ff5252'
COLOR_BLUE = '#4a9eff'
COLOR_TEXT_LABEL = '#8b92a5'
COLOR_TEXT_VALUE = '#ffffff'
COLOR_GRID = '#2a2e3a'


def load_records():
    """Load only closed trades from position_history.json"""
    if not DB_PATH.exists():
        print(f"[ERROR] {DB_PATH} not found", file=sys.stderr)
        sys.exit(1)

    with open(DB_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    records = data.get("records", [])
    closed = [r for r in records if r.get("exit_price", 0) > 0]
    closed.sort(key=lambda r: r.get("exit_time", ""))
    return closed


def calc_stats(records):
    """Calculate trading statistics"""
    if not records:
        return {
            "total": 0, "wins": 0, "losses": 0, "draws": 0, "win_rate": 0,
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
        "profit_factor": (
            total_win_pnl / total_loss_pnl if total_loss_pnl > 0
            else float("inf") if total_win_pnl > 0
            else 0
        ),
    }


def _fmt_pnl(value):
    """Format PnL value with sign and comma separator"""
    sign = '+' if value >= 0 else ''
    return f"{sign}{value:,.0f}"


def _fmt_pf(pf):
    """Format profit factor"""
    if pf is None:
        return '-'
    if pf == float('inf'):
        return 'INF'
    return f"{pf:.2f}"


def _style_ax(ax):
    """Apply dark theme styling to an axes"""
    ax.set_facecolor(BG_AXES)
    ax.tick_params(colors=COLOR_TEXT_LABEL, labelsize=8)
    ax.xaxis.label.set_color(COLOR_TEXT_LABEL)
    ax.yaxis.label.set_color(COLOR_TEXT_LABEL)
    for spine in ax.spines.values():
        spine.set_edgecolor(COLOR_GRID)
    ax.grid(color=COLOR_GRID, linewidth=0.5, alpha=0.7)


def draw_stats_summary(ax, records):
    """Row 0: Text-based stats cards + track breakdown line"""
    ax.set_facecolor(BG_FIGURE)
    ax.axis('off')

    if not records:
        ax.text(0.5, 0.5, 'No trades recorded', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=14, transform=ax.transAxes)
        return

    stats = calc_stats(records)
    short_records = [r for r in records if r.get("track") == "SHORT"]
    long_records = [r for r in records if r.get("track") == "LONG"]
    stats_short = calc_stats(short_records)
    stats_long = calc_stats(long_records)

    pnl_color = COLOR_GREEN if stats['total_pnl'] >= 0 else COLOR_RED
    wr_color = COLOR_GREEN if stats['win_rate'] >= 50 else COLOR_RED

    cards = [
        ("Total Trades", str(stats['total']), COLOR_BLUE),
        ("Win Rate", f"{stats['win_rate']:.1f}%", wr_color),
        ("Total PnL", _fmt_pnl(stats['total_pnl']), pnl_color),
        ("Profit Factor", _fmt_pf(stats['profit_factor']), COLOR_BLUE),
        ("Avg Win", f"{stats['avg_win']:,.0f}", COLOR_GREEN),
        ("Avg Loss", f"{stats['avg_loss']:,.0f}", COLOR_RED),
    ]

    card_width = 1.0 / len(cards)
    for i, (label, value, color) in enumerate(cards):
        cx = (i + 0.5) * card_width
        # Card background
        rect = FancyBboxPatch(
            (i * card_width + 0.01, 0.25), card_width - 0.02, 0.65,
            boxstyle="round,pad=0.01", linewidth=1,
            edgecolor=COLOR_GRID, facecolor=BG_AXES,
            transform=ax.transAxes, clip_on=False
        )
        ax.add_patch(rect)
        # Label
        ax.text(cx, 0.78, label.upper(), ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=7.5, fontweight='normal',
                transform=ax.transAxes, style='normal')
        # Value
        ax.text(cx, 0.50, value, ha='center', va='center',
                color=color, fontsize=16, fontweight='bold',
                transform=ax.transAxes)

    # Track breakdown line
    s_pnl_str = _fmt_pnl(stats_short['total_pnl'])
    l_pnl_str = _fmt_pnl(stats_long['total_pnl'])
    track_line = (
        f"SHORT: {stats_short['total']} trades, "
        f"{stats_short['win_rate']:.0f}%W, PnL: {s_pnl_str}    |    "
        f"LONG: {stats_long['total']} trades, "
        f"{stats_long['win_rate']:.0f}%W, PnL: {l_pnl_str}"
    )
    ax.text(0.5, 0.10, track_line, ha='center', va='center',
            color=COLOR_TEXT_LABEL, fontsize=9,
            transform=ax.transAxes)


def draw_cumulative_pnl(ax, records):
    """Row 1: Cumulative PnL line chart"""
    _style_ax(ax)
    ax.set_title('Cumulative PnL', color=COLOR_TEXT_LABEL, fontsize=10, pad=8)

    if not records:
        ax.text(0.5, 0.5, 'No data', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=11, transform=ax.transAxes)
        return

    dates = []
    cum_pnl = []
    running = 0.0
    for r in records:
        exit_time = r.get('exit_time', '')
        try:
            dt = datetime.fromisoformat(exit_time[:19])
        except (ValueError, TypeError):
            continue
        running += r.get('pnl', 0)
        dates.append(dt)
        cum_pnl.append(running)

    if not dates:
        ax.text(0.5, 0.5, 'No data', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=11, transform=ax.transAxes)
        return

    final_color = COLOR_GREEN if cum_pnl[-1] >= 0 else COLOR_RED
    ax.plot(dates, cum_pnl, color=final_color, linewidth=1.5, marker='o',
            markersize=3, zorder=3)

    # Fill above/below zero
    zeros = [0.0] * len(cum_pnl)
    ax.fill_between(dates, cum_pnl, zeros,
                    where=[v >= 0 for v in cum_pnl],
                    color=COLOR_GREEN, alpha=0.15)
    ax.fill_between(dates, cum_pnl, zeros,
                    where=[v < 0 for v in cum_pnl],
                    color=COLOR_RED, alpha=0.15)
    ax.axhline(0, color=COLOR_GRID, linewidth=0.8, linestyle='--')

    ax.xaxis.set_major_formatter(
        matplotlib.dates.DateFormatter('%m/%d')
    )
    ax.tick_params(axis='x', rotation=30, labelsize=7)
    ax.tick_params(axis='y', labelsize=7)
    ax.yaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda x, _: f"{x:,.0f}")
    )


def draw_daily_pnl(ax, records):
    """Row 2, Col 0: Daily PnL bar chart"""
    _style_ax(ax)
    ax.set_title('Daily PnL', color=COLOR_TEXT_LABEL, fontsize=10, pad=8)

    if not records:
        ax.text(0.5, 0.5, 'No data', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=11, transform=ax.transAxes)
        return

    daily_map = {}
    for r in records:
        day = r.get('exit_time', '')[:10]
        if day:
            daily_map[day] = daily_map.get(day, 0) + r.get('pnl', 0)

    if not daily_map:
        ax.text(0.5, 0.5, 'No data', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=11, transform=ax.transAxes)
        return

    labels = sorted(daily_map.keys())
    values = [daily_map[d] for d in labels]
    colors = [COLOR_GREEN if v >= 0 else COLOR_RED for v in values]

    x_pos = range(len(labels))
    ax.bar(x_pos, values, color=colors, width=0.6, zorder=3)
    ax.axhline(0, color=COLOR_GRID, linewidth=0.8, linestyle='--')

    # Format x-axis dates as MM/DD
    short_labels = [d[5:] for d in labels]  # MM-DD -> strip to MM-DD (slice from index 5)
    ax.set_xticks(list(x_pos))
    ax.set_xticklabels(short_labels, rotation=30, ha='right', fontsize=7)
    ax.tick_params(axis='y', labelsize=7)
    ax.yaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda x, _: f"{x:,.0f}")
    )


def draw_win_loss_pie(ax, records):
    """Row 2, Col 1: Win/Loss doughnut chart"""
    ax.set_facecolor(BG_AXES)
    ax.set_title('Win / Loss Ratio', color=COLOR_TEXT_LABEL, fontsize=10, pad=8)

    stats = calc_stats(records)

    if stats['total'] == 0:
        ax.text(0.5, 0.5, 'No data', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=11, transform=ax.transAxes)
        ax.axis('off')
        return

    sizes = []
    labels = []
    colors = []
    for count, label, color in [
        (stats['wins'], 'Win', COLOR_GREEN),
        (stats['losses'], 'Loss', COLOR_RED),
        (stats['draws'], 'Draw', COLOR_TEXT_LABEL),
    ]:
        if count > 0:
            sizes.append(count)
            pct = count / stats['total'] * 100
            labels.append(f"{label}\n{count} ({pct:.0f}%)")
            colors.append(color)

    wedges, texts = ax.pie(
        sizes, labels=labels, colors=colors,
        startangle=90, counterclock=False,
        wedgeprops=dict(width=0.55, edgecolor=BG_FIGURE, linewidth=1.5),
        textprops=dict(color=COLOR_TEXT_LABEL, fontsize=8)
    )
    ax.axis('equal')


def draw_track_pnl(ax, records):
    """Row 3, Col 0: Track PnL horizontal bar"""
    _style_ax(ax)
    ax.set_title('PnL by Track', color=COLOR_TEXT_LABEL, fontsize=10, pad=8)

    short_records = [r for r in records if r.get("track") == "SHORT"]
    long_records = [r for r in records if r.get("track") == "LONG"]
    short_pnl = sum(r.get('pnl', 0) for r in short_records)
    long_pnl = sum(r.get('pnl', 0) for r in long_records)

    tracks = ['SHORT', 'LONG']
    values = [short_pnl, long_pnl]
    colors = [COLOR_GREEN if v >= 0 else COLOR_RED for v in values]

    y_pos = [0, 1]
    bars = ax.barh(y_pos, values, color=colors, height=0.4, zorder=3)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(tracks, color=COLOR_TEXT_VALUE, fontsize=9)
    ax.axvline(0, color=COLOR_GRID, linewidth=0.8, linestyle='--')

    # Value labels — positive: outside right end, negative: inside bar near 0
    for bar, value in zip(bars, values):
        y_center = bar.get_y() + bar.get_height() / 2
        if value >= 0:
            ax.text(bar.get_width(), y_center, f'  {_fmt_pnl(value)}',
                    va='center', ha='left',
                    color=COLOR_TEXT_VALUE, fontsize=8, fontweight='bold')
        else:
            # 바 안쪽 0 근처에 표시 (y축 라벨과 겹침 방지)
            ax.text(0, y_center, f'{_fmt_pnl(value)}  ',
                    va='center', ha='right',
                    color=COLOR_TEXT_VALUE, fontsize=8, fontweight='bold')

    ax.tick_params(axis='x', labelsize=7)
    ax.xaxis.set_major_formatter(
        matplotlib.ticker.FuncFormatter(lambda x, _: f"{x:,.0f}")
    )
    ax.grid(axis='x', color=COLOR_GRID, linewidth=0.5, alpha=0.7)
    ax.grid(axis='y', visible=False)


def draw_recent_trades(ax, records):
    """Row 3, Col 1: Recent trades table (last 10)"""
    ax.set_facecolor(BG_AXES)
    ax.set_title('Recent Trades (last 10)', color=COLOR_TEXT_LABEL, fontsize=10, pad=8)
    ax.axis('off')

    recent = records[-10:][::-1]  # Last 10, newest first

    if not recent:
        ax.text(0.5, 0.5, 'No trades', ha='center', va='center',
                color=COLOR_TEXT_LABEL, fontsize=11, transform=ax.transAxes)
        return

    col_headers = ['Track', 'Symbol', 'PnL (KRW)', 'Exit Date']
    rows = []
    cell_colors = []

    for r in recent:
        track = r.get('track', '-')
        symbol = r.get('symbol', '-').replace('KRW-', '')
        pnl = r.get('pnl', 0)
        exit_time = r.get('exit_time', '')[:10]
        pnl_str = _fmt_pnl(pnl)
        rows.append([track, symbol, pnl_str, exit_time])

        pnl_color = [0.0, 0.31, 0.2, 1.0] if pnl >= 0 else [0.4, 0.08, 0.08, 1.0]
        cell_colors.append([
            [0.1, 0.11, 0.15, 1.0],
            [0.1, 0.11, 0.15, 1.0],
            pnl_color,
            [0.1, 0.11, 0.15, 1.0],
        ])

    table = ax.table(
        cellText=rows,
        colLabels=col_headers,
        cellLoc='center',
        loc='center',
        cellColours=cell_colors,
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.4)

    # Style header
    for col_idx in range(len(col_headers)):
        cell = table[0, col_idx]
        cell.set_facecolor(COLOR_GRID)
        cell.set_text_props(color=COLOR_TEXT_VALUE, fontweight='bold', fontsize=8)

    # Style data cells text color
    for row_idx in range(1, len(rows) + 1):
        for col_idx in range(len(col_headers)):
            cell = table[row_idx, col_idx]
            cell.set_text_props(color=COLOR_TEXT_VALUE, fontsize=8)
            cell.set_edgecolor(BG_FIGURE)


def generate_png(records):
    """Generate dashboard PNG and return output path string"""
    fig = plt.figure(figsize=(14, 18), facecolor=BG_FIGURE, dpi=120)

    gs = gridspec.GridSpec(
        4, 2,
        figure=fig,
        hspace=0.45,
        wspace=0.3,
        top=0.95,
        bottom=0.04,
        left=0.07,
        right=0.97,
    )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fig.text(
        0.5, 0.975,
        f"coinet Trading Dashboard  |  Generated: {now_str}",
        ha='center', va='top',
        color=COLOR_TEXT_VALUE, fontsize=13, fontweight='bold'
    )

    # Row 0: Stats summary (full width)
    ax0 = fig.add_subplot(gs[0, :])
    draw_stats_summary(ax0, records)

    # Row 1: Cumulative PnL (full width)
    ax1 = fig.add_subplot(gs[1, :])
    draw_cumulative_pnl(ax1, records)

    # Row 2, Col 0: Daily PnL bar
    ax2 = fig.add_subplot(gs[2, 0])
    draw_daily_pnl(ax2, records)

    # Row 2, Col 1: Win/Loss pie
    ax3 = fig.add_subplot(gs[2, 1])
    draw_win_loss_pie(ax3, records)

    # Row 3, Col 0: Track PnL horizontal bar
    ax4 = fig.add_subplot(gs[3, 0])
    draw_track_pnl(ax4, records)

    # Row 3, Col 1: Recent trades table
    ax5 = fig.add_subplot(gs[3, 1])
    draw_recent_trades(ax5, records)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now().strftime("%Y-%m-%d")
    out_path = OUTPUT_DIR / f"dashboard_{date_str}.png"

    fig.savefig(str(out_path), dpi=120, bbox_inches='tight', facecolor=BG_FIGURE)
    plt.close(fig)

    return str(out_path)


def main():
    records = load_records()
    print(f"[Dashboard] Loaded {len(records)} closed trades from {DB_PATH}", file=sys.stderr)

    out_path = generate_png(records)

    print(f"[Dashboard] Generated: {out_path}", file=sys.stderr)
    size_kb = Path(out_path).stat().st_size / 1024
    print(f"[Dashboard] File size: {size_kb:.1f} KB", file=sys.stderr)

    # stdout: only the output file path (for subprocess reading)
    print(out_path)

    return out_path


if __name__ == "__main__":
    main()
