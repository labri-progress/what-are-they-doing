#!/usr/bin/env python3
"""Plot the hourly activity curve per developer, in local time (paper, RQ1).

The rendering is the UTC figure's, unchanged: one 10x7 in panel, nine tab10
colours, one sample per point joined by straight segments, one x tick per hour,
the labels "Hour" and "Commits proportion", and the legend inside the upper
center in three columns. The only change is the clock: hours are taken from each
commit's Git author date, which keeps the author's UTC offset, recovered by
script/collect-local-hours.py. On the UTC day the low-activity phase sits at an
arbitrary hour and the paper had to call it an *assumed* rest period; on the
local day it falls on each developer's own night.

The curve is sampled twice per hour so that the polyline traces the fit instead
of cutting a corner at every hour.

Reads data/temporal-spatial/local-hours.csv and writes
paper/figures/temporal-spatial/hourly-local.pdf.

The y axis is the share of a developer's commits in that hour, normalized per
developer, and the curve is LOWESS-smoothed with a circular window (an hour near
midnight is adjacent to both 23:00 and 00:00). LOWESS is reimplemented here as a
local linear regression in a wrapped neighbourhood so the figure does not add a
statsmodels dependency to the repository.

Usage:
    python script/plot-hourly-local.py
"""

from __future__ import annotations

import collections
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).parent.parent
DATA = REPO_ROOT / "data" / "temporal-spatial" / "local-hours.csv"
OUT = REPO_ROOT / "paper" / "figures" / "temporal-spatial" / "hourly-local.pdf"

ORDER = [
    "Dicklesworthstone", "clubanderson", "mavam",
    "obra", "philipp-spiess", "ruvnet",
    "steipete", "steveyegge", "teamchong",
]
HOURS = 24
# Vertices per curve: two per hour, so the polyline traces the fitted curve
# closely instead of cutting corners between the hourly samples.
GRID = 48
# Fraction of the day in each local regression; 0.30 of 24 h is a 7-hour window,
# wide enough to smooth hourly noise without flattening the night trough.
BANDWIDTH = 0.30


def load() -> dict[str, list[int]]:
    """Return {developer: [commits per local hour]}."""
    counts: dict[str, list[int]] = collections.defaultdict(lambda: [0] * HOURS)
    with DATA.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            counts[row["developer"]][int(row["local_hour"])] += 1
    return counts


def circular_lowess(counts: list[int], bandwidth: float = BANDWIDTH,
                    grid: int = GRID) -> np.ndarray:
    """Tricube-weighted local linear fit on a circle of 24 hours.

    Each output point regresses the hourly counts on a wrapped distance, so the
    fit is continuous across midnight instead of being pulled to zero at 00:00.
    The fit is evaluated at `grid` points around the day; the hourly counts are
    the data, the sampling density only controls how finely the curve is drawn.
    """
    x = np.arange(HOURS) / HOURS
    total = sum(counts)
    y = np.array(counts, dtype=float) / total if total else np.zeros(HOURS)
    targets = np.arange(grid) / grid
    out = np.empty(grid)
    for i, g in enumerate(targets):
        d = np.abs(x - g)
        d = np.minimum(d, 1.0 - d)  # distance on the circle
        u = np.clip(d / bandwidth, 0.0, 1.0)
        w = (1.0 - u ** 3) ** 3  # tricube
        keep = w > 0
        if keep.sum() < 3:
            out[i] = y.mean()
            continue
        xs, ys, ws = x[keep], y[keep], w[keep]
        # Local linear regression with the wrapped distances centred on g.
        dx = (xs - g + 0.5) % 1.0 - 0.5
        sw = ws.sum()
        sx = (ws * dx).sum()
        sxx = (ws * dx * dx).sum()
        sy = (ws * ys).sum()
        sxy = (ws * dx * ys).sum()
        denom = sw * sxx - sx * sx
        slope = (sw * sxy - sx * sy) / denom if abs(denom) > 1e-12 else 0.0
        intercept = (sy - slope * sx) / sw
        out[i] = intercept
    return np.clip(out, 0.0, None)


def main() -> None:
    counts = load()
    if not counts:
        raise SystemExit(f"no rows in {DATA}; run script/collect-local-hours.py first")

    plt.rcParams.update({"font.size": 15})
    fig, ax = plt.subplots(figsize=(10.0, 7.0))
    hours = np.arange(GRID) * HOURS / GRID
    colors = plt.get_cmap("tab10").colors

    curves = [circular_lowess(counts[dev]) for dev in ORDER]
    for color, dev, curve in zip(colors, ORDER, curves):
        ax.plot(hours, curve, color=color, linewidth=2.6, label=dev)

    ax.set_xticks(range(HOURS))
    ax.set_xlabel("Hour")
    ax.set_ylabel("Commits proportion")
    ax.grid(True)
    ax.legend(fontsize=12, ncol=3, loc="upper center", handlelength=2.4)

    fig.tight_layout()
    fig.savefig(OUT)
    plt.close(fig)
    print(f"wrote {OUT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
