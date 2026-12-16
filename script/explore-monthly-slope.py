#!/usr/bin/env python3
"""Overlay a Theil-Sen monthly trend on the per-developer weekly activity panels.

This is an exploration script, not a paper figure. It rebuilds the per-developer
stacked-harness panels of the paper's Figure 7 from the `agent-share` CSVs and
adds two things on top:

- a Theil-Sen fit through the monthly commit totals, drawn over the weekly bars,
  so the trend can be read against the activity it summarizes;
- a text block giving the normalized slope, its sign, and a classification.

Why the slope is measured on months, not weeks: the weekly bars are what the
figure shows, but a weekly fit through them is dominated by burst-and-collapse
noise. The trend claim in the paper is about the trajectory's direction, so the
fit runs on monthly aggregates, one point per month.

Why the fit starts at the developer's first active month: several developers have
sparse leading months that belong to ramp-up rather than to the observation. A
common window would score steveyegge at -12.3% of peak per month and mavam at
-7.0%, while their own series give -0.2% and +1.1%. The common window silently
measures the ramp-up instead of the trajectory.

Normalization is by peak monthly commits, which makes the slopes comparable
across developers whose volumes differ by two orders of magnitude. Raw slopes
would rank by volume rather than by shape: Dicklesworthstone's +3,507 commits per
month would dwarf everyone, purely because he commits far more.

The fit is drawn as a single straight line spanning the whole window, extended to
the panel edges. An earlier version joined one point per month instead, which
produced visible kinks: months hold four or five weeks, so the month centres are
unevenly spaced on the week axis and the same constant slope is resampled onto a
non-uniform grid. The line looked like it changed trend when nothing had. The
y-range is widened to include both line ends so the fit is never cut off.

Usage:
    python script/explore-monthly-slope.py
"""

from __future__ import annotations

import collections
import csv
import statistics
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

REPO_ROOT = Path(__file__).parent.parent
SHARE_DIR = REPO_ROOT / "figures" / "agent-harness-usage" / "agent-share"
COMMITS = REPO_ROOT / "data" / "temporal-spatial" / "commits.csv"
OUT_DIR = REPO_ROOT / "figures" / "explore-monthly-slope"

with COMMITS.open(newline="", encoding="utf-8") as _fh:
    ALL_COMMITS = list(csv.DictReader(_fh))
ALL_MONTHS = sorted({r["month"] for r in ALL_COMMITS})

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


def load_shares(handle: str) -> list[dict]:
    """Weekly rows only; the file ends with mean/median/stddev summary rows."""
    path = SHARE_DIR / f"{handle}.csv"
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return [r for r in rows if r["week"][:2] == "20"]


def month_of(week_start: str) -> str:
    return week_start[:7]


def monthly_totals(handle: str) -> dict[str, int]:
    """Monthly commit totals for one developer, from the per-commit stream.

    The weekly rows only carry a Monday, so grouping them by month attributes a
    week that straddles a boundary wholly to the Monday's month. For mavam that
    moves December from 802 commits to 831 and March from 458 to 506, which is
    enough to flip his slope sign. The per-commit table knows each commit's real
    month, so it is the correct source for a monthly fit.

    Months in which the developer committed nothing have no row at all, and they
    are filled with zero rather than skipped: a month with no commits is a real
    zero in the trajectory, and omitting it would shift every later month one
    step left in the fit. philipp-spiess has no November, so skipping would move
    December from position 3 to position 2.
    """
    totals: collections.Counter[str] = collections.Counter()
    for row in ALL_COMMITS:
        if row["developer"] == handle:
            totals[row["month"]] += 1
    if not totals:
        return {}
    span = [m for m in ALL_MONTHS if m >= min(totals)]
    return {m: totals.get(m, 0) for m in span}


def theil_sen(xs: list[float], ys: list[float]) -> float:
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for i in range(len(xs))
        for j in range(i + 1, len(xs))
    ]
    return statistics.median(slopes) if slopes else 0.0


def active_months(monthly: dict[str, int]) -> list[tuple[str, int]]:
    """Drop leading months with no commits, which belong to ramp-up."""
    items = list(monthly.items())
    first = next((i for i, (_, c) in enumerate(items) if c > 0), None)
    return items[first:] if first is not None else []


def classify(normalized: float) -> str:
    if normalized >= 5.0:
        return "growing"
    if normalized <= -2.0:
        return "shrinking"
    return "flat"


def panel(handle: str, ax: plt.Axes) -> dict:
    rows = load_shares(handle)
    weeks = [r["week"] for r in rows]
    totals = [int(float(r["commits_total"] or 0)) for r in rows]

    totals_by_agent = collections.Counter()
    for row in rows:
        for agent in AGENT_ORDER:
            key = f"{agent}_count"
            if key in row:
                totals_by_agent[agent] += int(float(row[key] or 0))
    active = {
        a for a in AGENT_ORDER
        if totals_by_agent[a] >= SIGNIFICANCE_THRESHOLD and a != "no_signal"
    }
    # "no signal" is drawn last so it sits underneath the harness colours.
    active = [a for a in AGENT_ORDER if a in active]

    xs = list(range(len(weeks)))
    bottom = [0] * len(weeks)
    for agent in active:
        key = f"{agent}_count"
        vals = [int(float(r[key] or 0)) for r in rows]
        ax.bar(xs, vals, bottom=bottom, width=0.85,
               color=AGENT_COLORS[agent], edgecolor="none", zorder=2)
        bottom = [b + v for b, v in zip(bottom, vals)]
    nsig = [int(float(r["no_signal_count"] or 0)) for r in rows]
    ax.bar(xs, nsig, bottom=bottom, width=0.85,
           color=AGENT_COLORS["no_signal"], edgecolor="#adb5bd",
           linewidth=0.3, zorder=2)

    ax.plot(xs, totals, color="#343a40", linewidth=1.6, zorder=4,
            label="total commits")

    # Theil-Sen fit through monthly totals, drawn as one straight line over the
    # whole window. The fit lives in month-index space, so the month centres are
    # mapped onto the week axis first and the line is then taken through the two
    # extreme centres and extended to the panel edges: joining one point per
    # month instead would bend wherever a month holds four weeks rather than
    # five, which looks like a change of trend but is only an x-axis artifact.
    monthly = active_months(monthly_totals(handle))
    trend = None
    line_y: list[float] = []
    if len(monthly) >= 3:
        mx = [float(i) for i in range(len(monthly))]
        my = [float(c) for _, c in monthly]
        slope = theil_sen(mx, my)
        intercept = statistics.median(
            [y - slope * x for x, y in zip(mx, my)]
        )
        first_month = monthly[0][0]
        anchors = []
        for i, (month, _) in enumerate(monthly):
            # Centre the fit on the weeks that fall inside this month.
            idxs = [k for k, w in enumerate(weeks) if month_of(w) == month]
            if not idxs:
                continue
            anchors.append((statistics.mean(idxs), slope * i + intercept))
        if len(anchors) >= 2:
            (k0, y0), (k1, y1) = anchors[0], anchors[-1]
            x_lo, x_hi = -0.7, len(weeks) - 0.3
            if k1 > k0:
                per_week = (y1 - y0) / (k1 - k0)
                line_y = [y0 + per_week * (x_lo - k0),
                          y0 + per_week * (x_hi - k0)]
            else:
                line_y = [y0, y1]
            ax.plot([x_lo, x_hi], line_y, color="#d00000", linewidth=2.4,
                    linestyle="--", zorder=5, label="Theil-Sen (monthly)")

        peak = max(my)
        norm = slope / peak * 100 if peak else 0.0
        trend = {"slope": slope, "norm": norm, "n": len(monthly),
                 "first": first_month, "peak": peak}

    # Month boundaries as light separators, plus month labels on the top row.
    boundaries = []
    for k in range(1, len(weeks)):
        if month_of(weeks[k]) != month_of(weeks[k - 1]):
            boundaries.append(k - 0.5)
    for b in boundaries:
        ax.axvline(b, color="#dee2e6", linewidth=0.6, zorder=1)

    ax.set_xlim(-0.7, len(weeks) - 0.3)
    # The fit is extended to the panel edges, so the y-range has to cover it too,
    # including the case where it runs below zero at one end.
    y_lo = min([0.0] + line_y)
    y_hi = max(list(totals) + line_y) if totals or line_y else 1
    pad = (y_hi - y_lo) * 0.10 or 1
    ax.set_ylim(y_lo - (pad if y_lo < 0 else 0), y_hi + pad)
    ax.set_xticks([])
    ax.tick_params(axis="y", labelsize=7)
    ax.grid(axis="y", color="#f1f3f5", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)

    title = f"{handle}"
    if trend:
        title += (f"   TS={trend['slope']:+,.0f}/mo"
                  f"  ({trend['norm']:+.1f}% peak/mo, n={trend['n']})"
                  f"  \u2192 {classify(trend['norm'])}")
    ax.set_title(title, fontsize=8.5, loc="left", pad=3)
    return trend


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # One tall per-developer column: weekly bars, trend, month rules.
    fig, axes = plt.subplots(len(ORDER), 1, figsize=(9.5, 22.0))
    results = {}
    for ax, handle in zip(axes, ORDER):
        results[handle] = panel(handle, ax)

    handles = [Patch(facecolor=AGENT_COLORS[a], label=a.replace("_", " "))
               for a in AGENT_ORDER]
    handles.append(plt.Line2D([], [], color="#343a40", label="total commits"))
    handles.append(plt.Line2D([], [], color="#d00000", linestyle="--",
                              linewidth=2.4, label="Theil-Sen (monthly)"))
    fig.legend(handles=handles, loc="lower center", ncol=7, fontsize=8,
               frameon=False, bbox_to_anchor=(0.5, 0.0))
    fig.suptitle(
        "Weekly commits by detected harness, with a Theil-Sen trend through "
        "monthly totals\n(vertical rules are month boundaries; the fit starts "
        "at each developer's first active month)",
        fontsize=10, y=0.995,
    )
    fig.tight_layout(rect=(0, 0.022, 1, 0.985))
    out = OUT_DIR / "monthly-slope-per-developer.svg"
    fig.savefig(out, format="svg")
    plt.close(fig)
    print(f"wrote {out.relative_to(REPO_ROOT)}")

    # A compact 3x3 view, for comparing shapes side by side.
    fig2, axes2 = plt.subplots(3, 3, figsize=(13.5, 9.5), sharex=False)
    for ax, handle in zip(axes2.ravel(), ORDER):
        panel(handle, ax)
    fig2.legend(handles=handles, loc="lower center", ncol=7, fontsize=7,
                frameon=False, bbox_to_anchor=(0.5, 0.0))
    fig2.tight_layout(rect=(0, 0.03, 1, 1.0))
    out2 = OUT_DIR / "monthly-slope-grid.svg"
    fig2.savefig(out2, format="svg")
    plt.close(fig2)
    print(f"wrote {out2.relative_to(REPO_ROOT)}")

    print(f"\n{'developer':19s} {'TS/mo':>10s} {'%peak/mo':>9s} {'n':>3s} {'from':>8s}  class")
    for handle in ORDER:
        t = results[handle]
        if not t:
            print(f"{handle:19s} {'n/a':>10s}")
            continue
        print(f"{handle:19s} {t['slope']:10,.0f} {t['norm']:9.1f} "
              f"{t['n']:3d} {t['first']:>8s}  {classify(t['norm'])}")


if __name__ == "__main__":
    main()
