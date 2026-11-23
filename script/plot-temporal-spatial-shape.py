#!/usr/bin/env python3
"""Plot the activity shape behind RQ1: monthly trajectories and the weekday profile.

Replaces the nine per-developer `figures/<dev>-timeframe.pdf` line charts and the
nine `figures/<dev>-weekdays.pdf` heatmaps with two figures, so that the trajectory
claim and the weekday claim of RQ1 both stay supported by a figure:

- `paper/figures/temporal-spatial/monthly-shape.pdf`: 3x3 monthly commit counts
  per developer, split into weekday and weekend commits, with the peak month
  labelled.
- `paper/figures/temporal-spatial/weekday-profile.pdf`: heatmap of the share of
  a developer's commits falling on each weekday.

The old per-developer files are left untouched, so they can be restored by
reverting the `\\includegraphics` lines only.

Reads `data/temporal-spatial/commits.csv` (developer, day_iso, repo, ...).
Weekdays come from the UTC day of each commit, the same basis as the `Weekend`
column of `tab:rq1-shape`.

Usage:
    python script/plot-temporal-spatial-shape.py
"""

from __future__ import annotations

import collections
import csv
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

REPO_ROOT = Path(__file__).parent.parent
DATA = REPO_ROOT / "data" / "temporal-spatial" / "commits.csv"
FIG_DIR = REPO_ROOT / "paper" / "figures" / "temporal-spatial"
OUT_MONTHLY = FIG_DIR / "monthly-shape.pdf"
OUT_WEEKDAY = FIG_DIR / "weekday-profile.pdf"

MONTHS = [f"2025-{m:02d}" for m in (9, 10, 11, 12)] + [f"2026-{m:02d}" for m in (1, 2, 3, 4)]
MONTH_LABELS = ["Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr"]
DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ORDER = [
    "Dicklesworthstone", "steipete", "ruvnet",
    "clubanderson", "teamchong", "steveyegge",
    "obra", "mavam", "philipp-spiess",
]
WEEKEND = "#c0504d"
WEEKDAY = "#4f81bd"
CMAP = LinearSegmentedColormap.from_list("share", ["#f7f7f7", "#9ecae1", "#2b5d8a"])


def load() -> dict[str, dict[str, list[int]]]:
    """Return {developer: {month: [weekday_commits, weekend_commits]}}."""
    counts: dict[str, dict[str, list[int]]] = collections.defaultdict(
        lambda: collections.defaultdict(lambda: [0, 0])
    )
    with DATA.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            month = row["day_iso"][:7]
            is_weekend = date.fromisoformat(row["day_iso"]).weekday() >= 5
            counts[row["developer"]][month][is_weekend] += 1
    return counts


def plot_monthly(counts: dict[str, dict[str, list[int]]]) -> None:
    fig, axes = plt.subplots(3, 3, figsize=(7.2, 3.2), sharex=True)
    axes = axes.ravel()

    for ax, dev in zip(axes, ORDER):
        weekday = [counts[dev][m][0] for m in MONTHS]
        weekend = [counts[dev][m][1] for m in MONTHS]
        peak = max(range(len(MONTHS)), key=lambda i: weekday[i] + weekend[i])
        xs = range(len(MONTHS))

        ax.bar(xs, weekday, color=WEEKDAY, width=0.78, linewidth=0)
        ax.bar(xs, weekend, bottom=weekday, color=WEEKEND, width=0.78, linewidth=0)

        total = weekday[peak] + weekend[peak]
        ax.annotate(
            f"{total:,}",
            xy=(peak, total),
            xytext=(0, 2),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=6,
        )

        ax.set_title(dev, fontsize=8, pad=2)
        ax.tick_params(axis="both", labelsize=6, length=2, pad=1)
        ax.set_ylim(0, max(total, 1) * 1.22)
        ax.set_yticks([])
        ax.spines[["top", "right"]].set_visible(False)
        ax.margins(x=0.02)

    for ax in axes[-3:]:
        ax.set_xticks(range(len(MONTHS)))
        ax.set_xticklabels(MONTH_LABELS, fontsize=6)
    for ax in axes[::3]:
        ax.set_ylabel("commits", fontsize=6, labelpad=1)

    handles = [
        plt.Rectangle((0, 0), 1, 1, color=WEEKDAY),
        plt.Rectangle((0, 0), 1, 1, color=WEEKEND),
    ]
    fig.legend(
        handles,
        ["weekday", "weekend"],
        loc="lower center",
        ncol=2,
        fontsize=7,
        frameon=False,
        bbox_to_anchor=(0.5, -0.005),
    )
    fig.tight_layout(rect=(0, 0.05, 1, 1), h_pad=0.6, w_pad=1.2)

    OUT_MONTHLY.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_MONTHLY, bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)
    print(f"wrote {OUT_MONTHLY.relative_to(REPO_ROOT)}")


def plot_weekday(counts: dict[str, dict[str, list[int]]]) -> None:
    """Heatmap of the share of each developer's commits per weekday (UTC)."""
    per_day: dict[str, list[int]] = collections.defaultdict(lambda: [0] * 7)
    with DATA.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            per_day[row["developer"]][date.fromisoformat(row["day_iso"]).weekday()] += 1

    matrix = []
    for dev in ORDER:
        total = sum(per_day[dev])
        matrix.append([100 * c / total for c in per_day[dev]])

    fig, ax = plt.subplots(figsize=(4.2, 2.2))
    vmax = max(max(row) for row in matrix)
    im = ax.imshow(matrix, aspect="auto", cmap=CMAP, vmin=0, vmax=vmax)

    ax.set_xticks(range(7))
    ax.set_xticklabels(DAY_LABELS, fontsize=7)
    ax.set_yticks(range(len(ORDER)))
    ax.set_yticklabels(ORDER, fontsize=7)
    ax.tick_params(length=0, pad=2)
    for spine in ax.spines.values():
        spine.set_visible(False)

    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            ax.text(
                j, i, f"{value:.1f}",
                ha="center", va="center", fontsize=6,
                color="white" if value > 0.6 * vmax else "#222222",
            )

    cbar = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    cbar.ax.tick_params(labelsize=6, length=2)
    cbar.set_label("share of commits (%)", fontsize=6)
    cbar.outline.set_visible(False)

    fig.tight_layout(pad=0.2)
    fig.savefig(OUT_WEEKDAY, bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)
    print(f"wrote {OUT_WEEKDAY.relative_to(REPO_ROOT)}")


def main() -> None:
    counts = load()
    plot_monthly(counts)
    plot_weekday(counts)


if __name__ == "__main__":
    main()
