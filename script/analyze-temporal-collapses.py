#!/usr/bin/env python3
"""Report weekly activity collapses per developer.

A *collapse* is a maximal run of consecutive ISO calendar weeks in which the
commit count strictly decreases. The run is described by its peak (the last week
before the slide) and its floor (the last week before the count rises again), so
no averaging is involved and a single-week fall is a valid collapse of length 1.

Reads `data/temporal-spatial/commits.csv`, which is the authoritative commit
stream. Use that file rather than `weekly_summary.csv`: weeks there are
aggregated per developer, so a week that straddles a month boundary is one row,
and the weekly grid needed for run detection has to be rebuilt from raw commits
anyway.

ISO weeks that the corpus does not cover completely are excluded. The collection
window starts and ends mid-week, so the first and last weeks hold fewer than seven
days, and counting them understates the week's own total. The excluded weeks are
reported in the output header rather than dropped silently.

Two rankings are reported per developer, because they select different runs:

- steepest: max((peak - floor) / weeks), i.e. commits lost per week per week
- elevation: max(peak - floor), i.e. the absolute peak-to-valley difference

They agree for developers whose deepest fall is also their fastest, and diverge
for a developer who has both a short one-week dip and a slower multi-week slide.

Usage:
    python script/analyze-temporal-collapses.py
    python script/analyze-temporal-collapses.py --top 5 --developer steipete
"""

from __future__ import annotations

import argparse
import collections
import csv
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
DEFAULT_COMMITS = REPO_ROOT / "data" / "temporal-spatial" / "commits.csv"

Run = collections.namedtuple(
    "Run", "start end peak floor weeks drop slope wk_start wk_floor"
)


def iso_week(day: str) -> tuple[int, int]:
    d = date.fromisoformat(day)
    return d.isocalendar()[:2]


def week_start(year: int, week: int) -> date:
    return date.fromisocalendar(year, week, 1)


def load_weekly(
    path: Path,
) -> tuple[dict[str, dict[tuple[int, int], int]], date, date]:
    """Return {developer: {week: commits}} plus the first and last day of the data."""
    counts: dict[str, collections.Counter[tuple[int, int]]] = collections.defaultdict(
        collections.Counter
    )
    first: date | None = None
    last: date | None = None
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            day = date.fromisoformat(row["day_iso"])
            counts[row["developer"]][iso_week(row["day_iso"])] += 1
            first = day if first is None or day < first else first
            last = day if last is None or day > last else last
    if first is None or last is None:
        raise SystemExit(f"no commits found in {path}")
    return counts, first, last


def fully_covered(week: tuple[int, int], first: date, last: date) -> bool:
    """True when all seven days of the ISO week lie inside the data range.

    The collection window starts and ends mid-week (2025-09-01 is a Monday, but
    2026-04-30 is a Thursday), so the first and last ISO weeks of the corpus hold
    fewer than seven days. A partial week understates its own count, which makes
    the step into it look like a steeper decline than it is: the final week of
    the corpus would otherwise rank as the sharpest collapse in the whole cohort
    for the highest-volume developers. Such weeks cannot participate in a run.
    """
    monday = week_start(*week)
    return monday >= first and monday + timedelta(days=6) <= last


def weekly_grid(
    weeks: dict[tuple[int, int], int], first: date, last: date
) -> list[tuple[date, int]]:
    """Expand to every Monday between the first and last observed week, filling gaps.

    A week with no commits has no row in the input, but it is a real zero rather
    than missing data, so it must occupy its slot in the series. Filling it is
    what lets a collapse run pass through a zero week.

    Weeks not fully covered by the data are dropped rather than treated as zeros:
    a partial week is an artifact of the collection window, not a decline.
    """
    covered = {w: c for w, c in weeks.items() if fully_covered(w, first, last)}
    if not covered:
        return []
    monday = week_start(*min(covered))
    end = week_start(*max(covered))
    grid = []
    while monday <= end:
        key = monday.isocalendar()[:2]
        grid.append((monday, covered.get(key, 0)))
        monday += timedelta(days=7)
    return grid


def find_runs(values: list[int]) -> list[tuple[int, int]]:
    """Return (peak, floor) index pairs of maximal strictly-decreasing runs."""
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
    return runs


def describe(grid: list[tuple[date, int]], peak: int, floor: int) -> Run:
    weeks = floor - peak
    drop = grid[peak][1] - grid[floor][1]
    return Run(
        start=grid[peak][1],
        end=grid[floor][1],
        peak=peak,
        floor=floor,
        weeks=weeks,
        drop=drop,
        slope=drop / weeks,
        wk_start=grid[peak][0],
        wk_floor=grid[floor][0],
    )


def report(runs: list[Run], top: int, label: str) -> None:
    print(f"\n{label}")
    for rank, r in enumerate(runs[:top], 1):
        pct = 100 * r.drop / r.start if r.start else 0.0
        start = r.wk_start.isocalendar()
        end = r.wk_floor.isocalendar()
        span = f"CW{start[0]}-{start[1]:02d}"
        if (end[0], end[1]) != (start[0], start[1]):
            span += f" -> CW{end[0]}-{end[1]:02d}"
        dates = f"{r.wk_start}..{r.wk_floor + timedelta(days=6)}"
        print(
            f"   {rank}. {span} ({dates}): "
            f"{r.start:,} -> {r.end:,} = {r.drop:,} commits, {pct:.0f}%, "
            f"{r.slope:,.1f} c/wk per wk over {r.weeks} wk"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commits", type=Path, default=DEFAULT_COMMITS)
    parser.add_argument("--top", type=int, default=3, help="runs to show per developer")
    parser.add_argument("--developer", help="restrict to one developer")
    args = parser.parse_args()

    weekly, first_day, last_day = load_weekly(args.commits)
    order = sorted(weekly, key=lambda d: -sum(weekly[d].values()))
    if args.developer:
        order = [d for d in order if d == args.developer]

    print(f"source: {args.commits.relative_to(REPO_ROOT)}")
    print(f"collapse = maximal run of consecutive weeks with strictly decreasing commits")
    print(f"data covers {first_day}..{last_day}; partial ISO weeks at the edges are excluded")

    print("\n" + "=" * 78)
    print("(i) STEEPEST SLOPE  max((peak - floor) / weeks)")
    print("=" * 78)
    for dev in order:
        grid = weekly_grid(weekly[dev], first_day, last_day)
        runs = [describe(grid, i, j) for i, j in find_runs([v for _, v in grid])]
        print(f"\n* {dev}  ({len(runs)} collapses)")
        report(sorted(runs, key=lambda r: -r.slope), args.top, "steepest:")

    print("\n" + "=" * 78)
    print("(ii) LARGEST PEAK-VALLEY ELEVATION  max(peak - floor)")
    print("=" * 78)
    for dev in order:
        grid = weekly_grid(weekly[dev], first_day, last_day)
        runs = [describe(grid, i, j) for i, j in find_runs([v for _, v in grid])]
        print(f"\n* {dev}  ({len(runs)} collapses)")
        report(sorted(runs, key=lambda r: (-r.drop, r.weeks)), args.top, "elevation:")


if __name__ == "__main__":
    main()
