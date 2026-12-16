#!/usr/bin/env python3
"""Plot the weekday profile behind RQ1.

- `paper/figures/temporal-spatial/weekday-profile.pdf`: heatmap of the share of
  a developer's commits falling on each weekday.

The monthly trajectory grid that used to be produced here was dropped from the
paper: monthly peaks cannot separate a sustained change of pace from a one-off
burst, so trends are estimated from the weekly series instead.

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
OUT_WEEKDAY = FIG_DIR / "weekday-profile.pdf"

DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ORDER = [
    "Dicklesworthstone", "steipete", "ruvnet",
    "clubanderson", "teamchong", "steveyegge",
    "obra", "mavam", "philipp-spiess",
]
CMAP = LinearSegmentedColormap.from_list("share", ["#f7f7f7", "#9ecae1", "#2b5d8a"])


def plot_weekday() -> None:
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
    cbar.set_label("share of commits (%)", fontsize=7.5)
    cbar.outline.set_visible(False)

    fig.tight_layout(pad=0.2)
    fig.savefig(OUT_WEEKDAY, bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)
    print(f"wrote {OUT_WEEKDAY.relative_to(REPO_ROOT)}")


def main() -> None:
    plot_weekday()


if __name__ == "__main__":
    main()
