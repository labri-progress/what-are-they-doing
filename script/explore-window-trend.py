#!/usr/bin/env python3
"""Overlay a Theil-Sen trend line on the weekly panels of the paper's Figure 7.

This is an exploration script, not a paper figure. It rebuilds the per-developer
stacked-harness panels from the `agent-share` CSVs and adds one Theil-Sen fit
per panel, the median of the slopes between every pair of weeks in the
developer's own active span, placed through the median residual.

The span runs from his first active week to his last week with data, so a late
joiner is compared only against weeks he existed for and is not credited with a
ramp-up out of weeks before he started. The slope is reported per month
(52/12 weeks). Its interval is a residual moving block bootstrap, since weekly
commit counts are strongly autocorrelated and the textbook Sen interval assumes
they are not.

Panels share the week axis, matching Figure 7, but not the y scale: weekly
volumes span two orders of magnitude between developers.

Usage:
    python script/explore-window-trend.py
"""

from __future__ import annotations

import collections
import csv
import math
import random
import statistics
from datetime import date, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

# Figure 7's SVGGraphLib pins this stack because the matplotlib default face
# renders narrower and makes the panels look unlike the paper's own plots.
plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = [
    "Helvetica", "Arial", "Liberation Sans", "DejaVu Sans",
]

REPO_ROOT = Path(__file__).parent.parent
SHARE_DIR = REPO_ROOT / "figures" / "agent-harness-usage" / "agent-share"
OUT_DIR = REPO_ROOT / "figures" / "explore-window-trend"

WEEKS_PER_MONTH = 52.0 / 12.0

# A moving block bootstrap needs a fixed seed to be reproducible; the interval
# is reported next to the point estimate, so the exact endpoint must not drift
# between runs.
BOOTSTRAP_SEED = 20260430
BOOTSTRAP_ROUNDS = 4000

# Colours copied from RQ2Renderer.agentColors so the panels read like Figure 7.
AGENT_COLORS = {
    "claude_code": "#e76f51",
    "cursor": "#2a9d8f",
    "copilot": "#264653",
    "codex": "#f4a261",
    "amp": "#577590",
    "pi": "#e83e8c",
    "gemini": "#4285f4",
    "qwen_code": "#43aa8b",
    "gastown": "#6a4c93",
    "multi_agent": "#c77dff",
    "no_signal": "#e9ecef",
}
AGENT_ORDER = [
    "claude_code", "codex", "copilot", "cursor", "amp", "pi",
    "gemini", "qwen_code", "gastown", "multi_agent", "no_signal",
]
SIGNIFICANCE_THRESHOLD = 50
ORDER = [
    "Dicklesworthstone", "steipete", "ruvnet", "clubanderson", "teamchong",
    "steveyegge", "obra", "mavam", "philipp-spiess",
]

# Style constants lifted from SVGGraphLib so the panels read like Figure 7:
# 0.78 slot-width bars with white 0.6px seams, #e9ecef gridlines, #343a40
# axes, and a dashed 6-4 total-commits line with diamond markers.
BAR_WIDTH = 0.78
GRID_COLOR = "#e9ecef"
AXIS_COLOR = "#343a40"
TICK_COLOR = "#495057"
LINE_COLOR = "#343a40"
TREND_COLOR = "#4d9fd6"
COLLAPSE_COLOR = "#4a00e0"
PLOTTED_COLLAPSES = 3


def mondays(start: date, end: date) -> list[date]:
    """All Mondays in [start, end]. The CSVs label each week by its Monday."""
    day = start
    while day.weekday() != 0:
        day += timedelta(days=1)
    out = []
    while day <= end:
        out.append(day)
        day += timedelta(days=7)
    return out


# Same observation window as DataAnalysis.timelineStart / timelineEnd in the
# Scala pipeline, so every panel shares Figure 7's week axis instead of
# starting at each developer's own first active week.
TIMELINE_START = date(2025, 9, 1)
TIMELINE_END = date(2026, 4, 27)
ALL_WEEKS = mondays(TIMELINE_START, TIMELINE_END)

# The collection window closes on 2026-04-30, a Thursday, so the last week slot
# covers four days instead of seven and its count is an undercount, not a real
# drop in activity. Measured next to full weeks it reads as a decline the data
# does not support, so the partial week is dropped from the series entirely
# rather than only from the fit: no bar, no line point, no axis slot.
WINDOW_END = date(2026, 4, 30)
SHARED_WEEKS = [d for d in ALL_WEEKS if d + timedelta(days=6) <= WINDOW_END]
SHARED_INDEX = {d: i for i, d in enumerate(SHARED_WEEKS)}
N_FULL_WEEKS = len(SHARED_WEEKS)
FULL_WEEK_SET = set(SHARED_WEEKS)
LAST_FULL_WEEK = SHARED_WEEKS[-1]


def load_shares(handle: str) -> list[dict]:
    """Weekly rows inside the window, with the partial final week removed.

    The file ends with mean/median/stddev summary rows, and its last week row
    covers only part of a week, so both are dropped here rather than at each use
    site. Every consumer therefore sees the same set of full weeks.
    """
    path = SHARE_DIR / f"{handle}.csv"
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return [r for r in rows
            if r["week"][:2] == "20"
            and date.fromisoformat(r["week"]) in FULL_WEEK_SET]


def weekly_series(handle: str) -> tuple[date, dict[date, int]]:
    """Commits per week, plus the first active week.

    Only weeks present in the file are returned; callers fill the rest with
    zeros. Absent weeks are always either before the developer's first activity
    or genuinely silent, never missing data.
    """
    rows = load_shares(handle)
    totals = {
        date.fromisoformat(r["week"]): int(float(r["commits_total"] or 0))
        for r in rows
    }
    first_active = next(d for d in sorted(totals) if totals[d] > 0)
    return first_active, totals


GROW_RATIO = 2.0
SHRINK_RATIO = 0.5

# The two thresholds above are end/start ratios. A straight fit through the span
# crosses its own median level at its midpoint, so end = ratio * start implies a
# change across the span of 2*(ratio - 1)/(ratio + 1) of that median level. That
# change-relative form is what the fit is judged on, because the end/start ratio
# is undefined whenever the fit extrapolates through zero at the start of a
# developer's span - which happens for anyone whose first weeks are near-silent.
GROW_CHANGE = 2.0 * (GROW_RATIO - 1.0) / (GROW_RATIO + 1.0)
SHRINK_CHANGE = 2.0 * (SHRINK_RATIO - 1.0) / (SHRINK_RATIO + 1.0)


def classify(change: float) -> str:
    """Direction from the fit's change across the span, relative to its level.

    Doubling (or halving) between the two ends of the span is a change large
    enough to survive the week-to-week spread of a series this short; anything
    inside that band is called flat.
    """
    if change != change:  # NaN, no activity to measure a level against
        return "n/a"
    if change >= GROW_CHANGE:
        return "growing"
    if change <= SHRINK_CHANGE:
        return "shrinking"
    return "flat"


def si_label(value: float) -> str:
    """Tick label in Figure 7's style: 0, 600, 1.2k, 3k."""
    rounded = round(value)
    if abs(rounded) < 1000:
        return f"{rounded:,}"
    thousands = f"{rounded / 1000.0:.1f}"
    if thousands.endswith(".0"):
        thousands = thousands[:-2]
    return f"{thousands}k"


def nice_ticks(lo: float, hi: float) -> list[float]:
    """Round tick values spanning [lo, hi], like SVGGraphLib.tightCountScale."""
    span = hi - lo
    raw = span / 4.0
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for multiplier in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0):
        step = multiplier * magnitude
        if step >= raw:
            break
    start = math.floor(lo / step) * step
    ticks = []
    value = start
    while value <= hi + step * 0.001:
        ticks.append(value)
        value += step
    return ticks


def year_row_labels() -> dict[int, str]:
    """Indices where an italic year label belongs, as Figure 7 draws them."""
    rows = {}
    for i, day in enumerate(SHARED_WEEKS):
        if day.month == 1 and day.day <= 7:
            rows[i] = f"'{day.year % 100}"
        elif i == 0:
            rows[i] = f"'{day.year % 100}"
    return rows


YEAR_ROWS = year_row_labels()


def collapse_spans(totals: dict[date, int],
                   span: list[date]) -> list[tuple[int, int]]:
    """Maximal runs of consecutive weeks with strictly decreasing commits.

    This mirrors `script/analyze-temporal-collapses.py`: a run is described by
    its peak week (the last week before the slide) and its floor week (the last
    week before the count rises again), so a single-week fall is a run of
    length one and no averaging is involved. Interior silence inside a
    developer's span is a real zero, so a run may end on it.

    Runs are ranked by peak-to-valley elevation, ties broken by the longer
    slide, which is the same order the collapse script reports under its
    "largest peak-valley elevation" heading.

    Returned as inclusive index pairs into SHARED_WEEKS.
    """
    values = [totals.get(d, 0) for d in span]
    runs = []
    i = 0
    n = len(values)
    while i < n - 1:
        if values[i] > values[i + 1]:
            j = i
            while j < n - 1 and values[j] > values[j + 1]:
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    # Elevation descending, then the longer slide, matching the collapse
    # script's ordering.
    runs.sort(key=lambda run: (-(values[run[0]] - values[run[1]]),
                               -(run[1] - run[0])))
    return [(SHARED_INDEX[span[a]], SHARED_INDEX[span[b]]) for a, b in runs]


def theil_sen(values: list[float], xs: list[float]) -> dict:
    """Median of pairwise slopes, with a residual moving block bootstrap.

    The point estimate is the median of the slopes between every pair of weeks,
    so one freak week contributes only a handful of entries to a list of
    hundreds and cannot lever the line the way the mean would.

    Two defects in the obvious interval are fixed here.

    The textbook Sen interval is an order statistic on the pairwise slopes and
    assumes independent observations. Weekly commit counts are strongly
    autocorrelated (lag-1 between 0.44 and 0.72 here), so that interval is far
    too narrow: the effective sample size is closer to six than to thirty.

    The interval is therefore a percentile interval from resampling contiguous
    blocks of weeks, which preserves the local clumping. Critically the blocks
    are drawn from the *residuals* around the fitted line, not from the raw
    values. Resampling raw values destroys the trend being estimated, which
    recentres the resampled median slope on zero and can leave the point
    estimate outside its own interval. Resampling residuals keeps the fit and
    shuffles only the wobble around it.

    Block length grows as the cube root of the span, the usual rule for a
    series this short, and the seed is fixed so the numbers are reproducible.
    """
    slopes = [
        (values[j] - values[i]) / (xs[j] - xs[i])
        for i in range(len(xs))
        for j in range(i + 1, len(xs))
    ]
    if not slopes:
        return {"median": 0.0, "lo": 0.0, "hi": 0.0, "intercept": 0.0}

    beta = statistics.median(slopes)
    # Robust intercept: the median offset rather than the least-squares one, so
    # the line passes through the middle of the data instead of being pulled by
    # the largest week.
    alpha = statistics.median([v - beta * x for v, x in zip(values, xs)])
    fitted = [alpha + beta * x for x in xs]
    residuals = [v - f for v, f in zip(values, fitted)]

    n = len(values)
    block = max(3, round(n ** (1.0 / 3.0)))
    rng = random.Random(BOOTSTRAP_SEED)
    resampled = []
    for _ in range(BOOTSTRAP_ROUNDS):
        index: list[int] = []
        while len(index) < n:
            start = rng.randrange(0, n - block + 1)
            index.extend(range(start, start + block))
        sample = [fitted[i] + residuals[j] for i, j in enumerate(index[:n])]
        resampled.append(statistics.median([
            (sample[j] - sample[i]) / (j - i)
            for i in range(n)
            for j in range(i + 1, n)
        ]))
    resampled.sort()

    def quantile(q: float) -> float:
        return resampled[min(len(resampled) - 1, int(q * len(resampled)))]

    return {
        "median": beta,
        "lo": quantile(0.025),
        "hi": quantile(0.975),
        "intercept": alpha,
    }


def trend(handle: str) -> dict:
    """Theil-Sen fit over the developer's own active span.

    The span runs from his first active week to his last week that lies
    entirely inside the collection window, so a late joiner is compared only
    against weeks he existed for. The fit is the median of the slopes between
    every pair of weeks in that span, and the line is placed through the median
    residual so it passes through the middle of the data.
    """
    first_active, totals = weekly_series(handle)
    last = min(max(d for d in totals if d >= first_active), LAST_FULL_WEEK)
    span = mondays(first_active, last)

    ts = theil_sen([totals.get(d, 0) for d in span],
                   [SHARED_INDEX[d] for d in span])

    def ts_at(x: float) -> float:
        return ts["intercept"] + ts["median"] * x

    x_lo = SHARED_INDEX[first_active] - 0.5
    x_hi = SHARED_INDEX[last] + 0.5

    # Classify the fit by how much it changes across the span, relative to its
    # own median level. The end/start ratio is not used: a developer whose first
    # weeks are near-silent gets a near-zero fitted start, which makes the ratio
    # explode or undefined without saying anything about direction.
    levels = [ts_at(x) for x in range(int(round(x_lo)), int(round(x_hi)) + 1)]
    mid_level = statistics.median(levels)
    change = (ts_at(x_hi) - ts_at(x_lo)) / mid_level if mid_level > 0 \
        else float("nan")

    # A slope on weekly counts is commits per week, per week. Multiplying by
    # weeks-per-month turns the time axis into months but leaves the volume in
    # commits per week, so the unit is "commits/week per month" and not
    # "commits per month, per month" - the two differ by a further 52/12.
    return {
        "ts_slope": ts["median"],
        "ts_lo": ts["lo"],
        "ts_hi": ts["hi"],
        "ts_per_month": ts["median"] * WEEKS_PER_MONTH,
        "ts_lo_month": ts["lo"] * WEEKS_PER_MONTH,
        "ts_hi_month": ts["hi"] * WEEKS_PER_MONTH,
        "change": change,
        # The paper's %/mo: the monthly slope over the fitted level at the
        # midpoint of the developer's span (the mean of the fitted end levels,
        # since the fit is a line).
        "pct_per_month": 100 * ts["median"] * WEEKS_PER_MONTH
        / ((ts_at(x_lo) + ts_at(x_hi)) / 2) if ts_at(x_lo) + ts_at(x_hi) > 0
        else float("nan"),
        "ts_class": classify(change),
        "ts_excludes_zero": ts["lo"] > 0 or ts["hi"] < 0,
        "x_lo": x_lo,
        "x_hi": x_hi,
        "ts_y_lo": ts_at(x_lo),
        "ts_y_hi": ts_at(x_hi),
        "first_active": first_active,
        "last": last,
        "span": span,
        "totals": totals,
        "collapses": collapse_spans(totals, span),
    }


def panel_ylim(handle: str, t: dict) -> tuple[float, float]:
    """Y range for one panel, anchoring at zero.

    Panels share the week axis but not the height: weekly volumes span two
    orders of magnitude between developers, so a common y range would flatten
    everyone except Dicklesworthstone. Each panel is scaled to its own data
    instead. The axis always starts at zero - commit counts are non-negative, so
    a negative baseline would be a lie - which means a declining developer's
    trend line is clipped by the axis rather than drawn below it.
    """
    rows = load_shares(handle)
    hi = max(max(int(float(r["commits_total"] or 0)) for r in rows),
             t["ts_y_lo"], t["ts_y_hi"])
    return 0.0, hi * 1.10


def panel(handle: str, ax: plt.Axes) -> dict:
    t = trend(handle)
    ylim = panel_ylim(handle, t)
    rows = load_shares(handle)
    weeks = [date.fromisoformat(r["week"]) for r in rows]

    n = len(SHARED_WEEKS)

    totals_by_agent = collections.Counter()
    for row in rows:
        for agent in AGENT_ORDER:
            key = f"{agent}_count"
            if key in row:
                totals_by_agent[agent] += int(float(row[key] or 0))
    active = [a for a in AGENT_ORDER
              if totals_by_agent[a] >= SIGNIFICANCE_THRESHOLD
              and a != "no_signal"]

    xs = [SHARED_INDEX[d] for d in weeks]
    bottom = [0] * len(weeks)
    for agent in active:
        key = f"{agent}_count"
        vals = [int(float(r[key] or 0)) for r in rows]
        ax.bar(xs, vals, bottom=bottom, width=BAR_WIDTH,
               color=AGENT_COLORS[agent], edgecolor="white", linewidth=0.6,
               zorder=2)
        bottom = [b + v for b, v in zip(bottom, vals)]
    nsig = [int(float(r["no_signal_count"] or 0)) for r in rows]
    ax.bar(xs, nsig, bottom=bottom, width=BAR_WIDTH,
           color=AGENT_COLORS["no_signal"], edgecolor="white",
           linewidth=0.6, zorder=2)

    # Drawn over the developer's whole span rather than only the weeks that have
    # a row: absent interior weeks are genuine zero-commit weeks, and joining
    # the neighbours across them would draw a straight segment where the real
    # series dips to zero. This is also what DataAnalysis.alignToTimeline does.
    line_xs = [SHARED_INDEX[d] for d in t["span"]]
    line_ys = [t["totals"].get(d, 0) for d in t["span"]]
    ax.plot(line_xs, line_ys, color=LINE_COLOR, linewidth=1.0, zorder=4,
            linestyle=(0, (2, 1.4)), marker="D", markersize=2.4,
            markerfacecolor=LINE_COLOR, markeredgecolor="none",
            label="total commits")

    # Hatch the slots before the developer's first commit, matching Figure 7's
    # "no data yet" region.
    gap = SHARED_INDEX[t["first_active"]]
    if gap > 0:
        ax.add_patch(plt.Rectangle(
            (-0.5, ylim[0]), gap, ylim[1] - ylim[0],
            facecolor="#f8f9fa", edgecolor="#adb5bd", hatch="////",
            linewidth=0.0, zorder=1,
        ))

    # One violet segment for each of the three largest collapses, ranked
    # by peak-to-valley elevation, drawn from the peak of the drop down to its
    # floor, matching analyze-temporal-collapses.py. Sits on top of the
    # total-commits line (zorder 4) so both endpoints stay readable against it.
    for rank, (lo, hi) in enumerate(t["collapses"][:PLOTTED_COLLAPSES]):
        ax.plot([lo, hi], [t["totals"].get(SHARED_WEEKS[lo], 0),
                           t["totals"].get(SHARED_WEEKS[hi], 0)],
                color=COLLAPSE_COLOR, linewidth=1.9, solid_capstyle="round",
                marker="o", markersize=2.6, markerfacecolor=COLLAPSE_COLOR,
                markeredgecolor="none", zorder=7,
                label="collapse" if rank == 0 else None)

    # The Theil-Sen fit is the median-of-pairwise-slopes line, the same one the
    # reported interval is built around, so the picture and the table describe
    # the same estimator. Drawn at the collapse line's weight so the two
    # overlay annotations read as peers. Clipped at zero by the axis.
    ax.plot([t["x_lo"], t["x_hi"]], [t["ts_y_lo"], t["ts_y_hi"]],
            color=TREND_COLOR, linewidth=1.9, zorder=6,
            label="Theil-Sen trend")

    # Shared week axis across the grid, but each panel keeps its own y scale:
    # weekly volumes span two orders of magnitude, so a common range would
    # flatten every developer except the largest.
    ax.set_xlim(-0.5, n - 0.5)
    ax.set_ylim(*ylim)
    ax.set_yticks(nice_ticks(*ylim))
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: si_label(v)))

    # Week numbers are drawn by week_row() rather than as tick labels, so they
    # can be staggered over two rows and stay legible at 35 slots per panel.
    # The ticks themselves still come from the axis, one per week slot.
    ax.set_xticks(range(n))
    ax.set_xticklabels([])
    ax.grid(axis="y", color=GRID_COLOR, linewidth=1.0, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS_COLOR)
        ax.spines[side].set_linewidth(1.2)
    ax.tick_params(axis="y", labelsize=8.5, colors=TICK_COLOR,
                   length=3.0, width=0.8, pad=2)
    ax.tick_params(axis="x", length=2.5, width=0.7, color=TICK_COLOR)
    ax.set_ylabel("Commits", fontsize=10.0, color="#212529", labelpad=2)
    # Square plotting area, so a 35-week spread and the commit axis read at the
    # same visual pitch in every panel.
    ax.set_box_aspect(1.0)

    ax.set_title(f"@{handle}", fontsize=11.5, loc="left", pad=4,
                 color="#111827")
    return t


def week_row(ax: plt.Axes) -> None:
    """Week numbers under the axis, staggered over two rows.

    35 slots in a panel this width leaves about 8px per label, so consecutive
    numbers would collide. Odd and even slots alternate between two rows, which
    doubles the effective pitch; the year sits italic beneath both.
    """
    n = len(SHARED_WEEKS)
    for i in range(n):
        row = i % 2
        ax.text(i, -0.048 - row * 0.055, f"{SHARED_WEEKS[i].isocalendar()[1]}",
                transform=ax.get_xaxis_transform(), ha="center", va="top",
                fontsize=7.0, color=TICK_COLOR, clip_on=False)
    for index, text in YEAR_ROWS.items():
        ax.text(index, -0.165, text, transform=ax.get_xaxis_transform(),
                ha="center", va="top", fontsize=7.2, fontstyle="italic",
                color=TICK_COLOR, clip_on=False)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(3, 3, figsize=(11.6, 12.2), sharex=True)
    results = {}
    for ax, handle in zip(axes.ravel(), ORDER):
        results[handle] = panel(handle, ax)
        week_row(ax)

    handles = [Patch(facecolor=AGENT_COLORS[a], label=a.replace("_", " "))
               for a in AGENT_ORDER]
    handles.append(plt.Line2D([], [], color=LINE_COLOR, linewidth=1.0,
                              linestyle=(0, (2, 1.4)), marker="D",
                              markersize=2.4, label="total commits"))
    handles.append(plt.Line2D([], [], color=TREND_COLOR, linewidth=1.9,
                              label="Theil-Sen trend"))
    handles.append(Patch(facecolor="#f8f9fa", edgecolor="#adb5bd",
                         hatch="////", label="no data"))
    handles.append(plt.Line2D([], [], color=COLLAPSE_COLOR, linewidth=1.9,
                              marker="o", markersize=2.6,
                              markeredgecolor="none",
                              label="top 3 collapses"))
    fig.legend(handles=handles, loc="lower center", ncol=7, fontsize=10.0,
               frameon=False, bbox_to_anchor=(0.5, 0.005))
    # The legend wraps to three rows and fills the very bottom of the canvas,
    # so the axis label has to sit clearly above it.
    fig.supxlabel("Calendar week", fontsize=11.5, color="#212529", y=0.075)
    # The title is set as separate lines instead of one long string: a single
    # unwrapped line is wider than the canvas and gets clipped at both edges.
    fig.text(
        0.5, 0.988,
        "Weekly commits by detected harness, with a light blue Theil-Sen\n"
        "trend line per developer across his own active span, and a violet\n"
        "segment from the peak to the valley of each developer's three\n"
        "largest collapses",
        ha="center", va="top", multialignment="center",
        fontsize=11.0, color="#111827", fontweight="bold", linespacing=1.25,
    )
    fig.text(
        0.5, 0.918,
        "(shared 2025-09-01 to 2026-04-20 week axis, per-panel y scale)",
        ha="center", va="top",
        fontsize=10.0, color="#111827",
    )
    fig.tight_layout(rect=(0, 0.098, 1, 0.895), w_pad=0.9)
    for suffix, kwargs in (("svg", {"format": "svg"}), ("png", {"dpi": 200})):
        out = OUT_DIR / f"window-trend-grid.{suffix}"
        fig.savefig(out, **kwargs)
        print(f"wrote {out.relative_to(REPO_ROOT)}")
    plt.close(fig)

    print(f"\n{'developer':19s} {'wks':>3s} "
          f"{'Theil-Sen':>10s} {'95% interval (residual block bootstrap)':>38s}"
          f" {'excl 0':>7s} {'change':>7s} {'%/mo':>6s} {'class':>9s}")
    for handle in ORDER:
        t = results[handle]
        print(f"{handle:19s} {len(t['span']):3d}"
              f" {t['ts_per_month']:+10,.1f}"
              f" [{t['ts_lo_month']:+9,.1f},{t['ts_hi_month']:+9,.1f}]"
              f" {'yes' if t['ts_excludes_zero'] else 'no':>7s}"
              f" {t['change']:7.2f} {t['pct_per_month']:+6.1f} {t['ts_class']:>9s}")

    # The per-developer series are short and autocorrelated, so the sign of the
    # slope is the only output worth quoting.
    excl = [h for h in ORDER if results[h]["ts_excludes_zero"]]
    print(f"\nTheil-Sen is the median of pairwise weekly slopes, reported per "
          f"month as commits/week per month")
    print(f"the interval is a residual moving block bootstrap, which keeps the "
          f"fitted trend while resampling the wobble around it")
    print(f"change is the fitted end level minus the fitted start level, over "
          f"the fitted median level; class uses the equivalent of a 2x / 0.5x "
          f"end-to-start band ({GROW_CHANGE:.2f} / {SHRINK_CHANGE:.2f})")
    print(f"%/mo is the monthly slope in percent of the fitted level at the "
          f"midpoint of the span (Table tab:rq1-shape)")
    print(f"the interval excludes zero for {len(excl)} of {len(ORDER)}: "
          f"{', '.join(excl)}")


if __name__ == "__main__":
    main()
