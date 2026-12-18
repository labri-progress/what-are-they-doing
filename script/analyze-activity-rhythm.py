#!/usr/bin/env python3
"""Turn the visual analyses of RQ1 and RQ3 into a small set of interpretable numbers.

The paper merges RQ1 (temporal activity) and RQ3 (repository switching) into one
section about the shape of a hyperactive developer's workload. This script produces
the numbers for both halves of that section, from the same two exports, so that the
merged section can be a table plus a few sentences rather than a set of curves that
the reader has to compare by eye.

Two constraints shape the design.

First, the collected data carry no local time zone: 144,537 of 146,940 commits in
data/temporal-spatial/commits.csv are stamped +00:00, so fixed-clock windows such as
10:00-17:59 measure the wrong clock. The measures here are therefore either
time-zone invariant (circular windows, run lengths) or anchored to each developer's
own densest window. The fixed-clock shares still belong in the paper; they come from
script/analyze-work-schedule.py, which clones repositories and reads Git author dates
to recover the UTC offset.

Second, volume differs by two orders of magnitude across the cohort, so every
dispersion measure is normalized: shares, coefficients of variation, and entropies
rather than raw counts.

Five families of measures:

1. Trajectory shape (monthly): peak month, last-month-over-peak ratio, active months,
   monthly entropy, and a peak-to-tail ratio. Separates sustained growth from
   burst-and-collapse without reading curves.

2. Dispersion over time (daily): active-day share, coefficient of variation on active
   days, and Goh and Barabasi's burstiness B = (sigma - mu) / (sigma + mu), which is
   scale free, runs from -1 (metronomic) through 0 (Poisson) to 1 (a single burst).
   Burstiness answers "is the series uneven", not "does it rise and then fall", and at
   daily, weekly, and monthly resolution B stays near 0 for almost the whole cohort
   (only ruvnet's daily series is bursty, at 0.224). Burstiness therefore does not
   support calling these trajectories burst-and-collapse; the tail ratio added to
   family 1 does, because it compares the peak month to the months after it.

3. Daily rhythm (hourly): share of commits in the developer's own densest 8-hour
   window and its offset (time-zone invariant, UTC), and the length of the longest
   run of hours below a rate threshold, the numeric counterpart of the "rest phase"
   the paper describes. The rest phase is measured on the local clock, from the Git
   author dates of data/temporal-spatial/local-hours.csv (script/collect-local-hours.py):
   a developer whose UTC offset varies has a different hourly curve on each clock. Baseline: Claes et al. (ICSE'18) measure a mean of 60% of
   commits in a per-contributor densest 8-hour window, s.d. 12.0, min-max 31-91%,
   over 87 projects, re-anchoring windows per contributor for the same time-zone
   reason, which makes our densest-window share directly comparable.

4. Repository dispersion (RQ3): active repositories per week, the weekly Gini
   coefficient of the commit distribution across repositories, day-level and
   session-level repository switches, and sessions per active day. These are the
   measures RQ3 already reports in prose; computing them here is what lets the merged
   section carry one table instead of four paragraphs.

5. Episodes of elevated activity (multi-scale): a single peak cannot describe a
   developer who speeds up and slows down repeatedly, and a monthly series cannot
   resolve a burst that lasts ten days. Family 5 counts *episodes*: spans where a
   smoothed log commit rate stays above its median, at smoothing widths of 7, 14, and
   28 days, using 1 + log so that single days do not dominate. For each width it
   reports the number of episodes, their median length, the median and minimum gap
   between them, the share of all commits falling inside an episode, and the ratio of
   the mean rate inside to outside. Episode counts shrink as the smoothing width grows,
   so the paper should quote one width and name it rather than mixing widths.

6. Session structure: where repository switching actually happens. The median switches
   per session is 0 for eight of the nine developers, but that median is dominated by
   sessions that are barely sessions: 28% of sessions are a single commit and cannot
   contain a switch by construction. Attributing each consecutive-pair switch to inside
   or across a session shows that 96% of switching interleaves repositories *within* a
   session, and weighting sessions by length shows that the 5% of sessions longer than
   four hours carry 64% of the switches. Family 6 reports both, plus the share of
   switches carried by the busiest 1% and 5% of sessions. Note that commits must be
   ordered by parsed instant rather than by the ISO string: a small number of commits
   from the same developer carry -05:00 or -06:00 rather than +00:00, and
   lexicographic order misplaces them.

Usage:
    python script/analyze-activity-rhythm.py [--commits PATH] [--sessions PATH]
        [--local-hours PATH]

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import csv
import json
import math
import statistics
from datetime import datetime, timedelta, timezone

# Pre-agent baselines, quoted from the sources rather than from our own Section 2.
# Karyotakis et al. 2024 shares reproduce exactly from the replication package
# (CommitPercentagesPerHour.csv / PerDay.csv); only the published endpoints are
# listed, since intermediate years are not published and cannot be cited.
BASELINES = {
    "claes2018_densest_8h_mean": 60.0,
    "claes2018_densest_8h_sd": 12.0,
    "claes2018_densest_8h_range": [31.0, 91.0],
    "claes2018_densest_10h_mean": 68.0,
    "karyotakis2024_office_10_18": 55.55,
    "karyotakis2024_night_22_07": 17.18,
    "karyotakis2024_saturday": 6.67,
    # Vasilescu et al. (ICSE'16) Table 1 is restricted to multi-project developer-weeks
    # (min = 2 on both the Repositories and Projects rows), so it must be compared
    # against our multi-project weeks, not against all weeks.
    "vasilescu2016_repos_per_week_mean": 3.70,
    "vasilescu2016_repos_per_week_median": 3,
    "vasilescu2016_repos_per_week_max": 18,
}


def entropy(counts: collections.Counter | list[float]) -> float:
    values = list(counts.values()) if isinstance(counts, collections.Counter) else list(counts)
    n = sum(values)
    if n == 0:
        return 0.0
    return max(0.0, -sum((c / n) * math.log2(c / n) for c in values if c > 0))


def burstiness(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    mu = statistics.mean(values)
    sd = statistics.stdev(values)
    if sd + mu == 0:
        return None
    return (sd - mu) / (sd + mu)


def densest_window(hourly: list[int], width: int) -> tuple[float, int]:
    """Share of commits and start hour of the densest circular `width`-hour window."""
    total = sum(hourly)
    if total == 0:
        return 0.0, 0
    best_share, best_start = -1.0, 0
    for start in range(24):
        hits = sum(hourly[(start + i) % 24] for i in range(width))
        if hits > best_share:
            best_share, best_start = hits, start
    return best_share / total, best_start


def longest_quiet_run(hourly: list[int], threshold: float = 1.0) -> int:
    """Longest circular run of consecutive hours below `threshold` x the mean rate.

    This is the numeric counterpart of the rest phase of the paper (RQ1). Runs are
    circular, so a rest phase that straddles midnight is counted once. Run lengths
    are invariant to a constant clock offset, but not to an offset that varies across
    a developer's commits, so the paper's figure is computed on local hours.

    The result depends on the threshold, which is why `--quiet-threshold` exists and
    why the cohort summary reports the measure at several thresholds. On local hours,
    at 1.0 x mean the cohort median is 9 h (range 8-13 h, the paper's figure); at
    0.75 x it is 8 h.
    """
    total = sum(hourly)
    if total == 0:
        return 0
    limit = threshold * total / 24
    flags = [c < limit for c in hourly]
    if all(flags):
        return 24
    best = current = 0
    for i in range(24 * 2):
        if flags[i % 24]:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return min(best, 24)


def load_commits(path: str) -> dict[str, list[datetime]]:
    # TODO: count each (developer, commit_sha) once, as load_local_hourly does. commits.csv
    # lists 353 commits twice, once in a third-party fork (e.g. ruvnet/ruvector and
    # subnirvake/vector-sh), so every measure but the rest phase counts 146,940 commits
    # where the paper analyzes 146,587; load_repository_activity has the same issue.
    # Recheck the paper's RQ1 figures after the change.
    per: dict[str, list[datetime]] = collections.defaultdict(list)
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            per[row["developer"]].append(datetime.fromisoformat(row["committed_at_iso"]))
    return per


def load_local_hourly(path: str, commits_path: str) -> dict[str, list[int]]:
    """Per developer, commits per local hour, each analyzed commit counted once.

    Only commits of `commits_path` count, and a commit listed under two repositories
    (a fork) counts once, as in the paper's analyzed dataset.
    """
    keep: set[tuple[str, str]] = set()
    with open(commits_path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            keep.add((row["developer"], row["commit_sha"]))
    hourly: dict[str, list[int]] = collections.defaultdict(lambda: [0] * 24)
    seen: set[tuple[str, str]] = set()
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["developer"], row["commit_sha"])
            if key in keep and key not in seen:
                seen.add(key)
                hourly[row["developer"]][int(row["local_hour"])] += 1
    return dict(hourly)


def summarize(dev: str, stamps: list[datetime], quiet_threshold: float = 1.0,
              local_hourly: list[int] | None = None) -> dict:
    months = collections.Counter(t.strftime("%Y-%m") for t in stamps)
    days = collections.Counter(t.date().isoformat() for t in stamps)
    hourly = [0] * 24
    weekday = collections.Counter()
    for t in stamps:
        hourly[t.hour] += 1
        weekday[t.weekday()] += 1

    first, last = min(stamps).date(), max(stamps).date()
    span = (last - first).days + 1
    daily = [days.get((first + timedelta(days=i)).isoformat(), 0) for i in range(span)]
    active = [d for d in daily if d > 0]

    month_values = [months[m] for m in sorted(months)]
    peak = max(month_values)
    peak_index = month_values.index(peak)
    tail = month_values[peak_index + 1:]
    tail_ratio = round(peak / statistics.mean(tail), 2) if tail and statistics.mean(tail) > 0 else None
    share8, start8 = densest_window(hourly, 8)

    return {
        "commits": len(stamps),
        "months_observed": len(months),
        "peak_month": sorted(months)[month_values.index(peak)],
        "peak_month_commits": peak,
        "last_over_peak": round(month_values[-1] / peak, 3) if peak else None,
        "peak_tail_ratio": tail_ratio,
        "monthly_entropy": round(entropy(months), 3),
        "active_day_share": round(len(active) / span, 3),
        "cv_daily_active": round(statistics.stdev(active) / statistics.mean(active), 3)
        if len(active) > 1 else None,
        "burstiness_active": round(burstiness(active), 3) if len(active) > 1 else None,
        "burstiness_all_days": round(burstiness(daily), 3) if len(daily) > 1 else None,
        "median_commits_active_day": statistics.median(active) if active else 0,
        "weekday_entropy": round(entropy(weekday), 3),
        "weekday_entropy_max": round(math.log2(7), 3),
        "weekend_share": round(sum(weekday[i] for i in (5, 6)) / len(stamps), 3),
        "densest_8h_share": round(share8, 3),
        "densest_8h_start_hour_utc": start8,
        "rest_phase_hours": longest_quiet_run(local_hourly or hourly, quiet_threshold),
        "rest_phase_clock": "local" if local_hourly else "utc",
        "episodes_7d": episode_summary(daily, 7),
        "episodes_14d": episode_summary(daily, 14),
        "episodes_28d": episode_summary(daily, 28),
    }


def load_repository_activity(path: str) -> dict[str, list[tuple[datetime, str]]]:
    """Per developer, (UTC instant, repo) in commit order.

    Matches `analyze-repo-switching.py --export-all`, which wrote the shipped
    day_summary.csv: instants are converted to UTC, so a day is a UTC day even for
    the 2,403 commits stamped -05:00 or -06:00, and commits sharing a timestamp are
    ordered by SHA. Consumers rely on this order and must not re-sort by repo.
    """
    per: dict[str, list[tuple[datetime, str, str]]] = collections.defaultdict(list)
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            stamp = datetime.fromisoformat(row["committed_at_iso"]).astimezone(timezone.utc)
            per[row["developer"]].append((stamp, row["commit_sha"], row["repo"]))
    return {
        dev: [(stamp, repo) for stamp, _sha, repo in sorted(rows)]
        for dev, rows in per.items()
    }


def load_sessions(path: str) -> dict[str, list[dict[str, str]]]:
    per: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            per[row["developer"]].append(row)
    return per


def summarize_session_structure(
    items: list[tuple[datetime, str]],
    sessions: list[dict[str, str]],
    long_minutes: float = 240.0,
) -> dict:
    """How repository switching distributes over sessions.

    The paper originally read the median switches per session (0 for all but one
    developer) as evidence that switching happens between sessions. It does not:
    most sessions are tiny, and a session with one commit cannot contain a switch
    by construction, so the median is dominated by sessions that are barely
    sessions. Two measures correct this.

    First, a consecutive-pair switch is attributed to *inside* a session when both
    commits fall within one recorded session span, and to *across* otherwise. This
    is the share of switching that interleaves repositories within a session
    rather than between them.

    Second, switches and commits are weighted by session length. Switching turns
    out to be concentrated in the long tail, so the volume-weighted view and the
    per-session median point in opposite directions.
    """
    if not sessions:
        return {}

    spans = sorted(
        (datetime.fromisoformat(s["start_iso"]), datetime.fromisoformat(s["end_iso"]))
        for s in sessions
    )
    starts = [s for s, _ in spans]

    def inside(moment: datetime) -> int | None:
        slot = bisect.bisect_right(starts, moment) - 1
        if slot < 0:
            return None
        return slot if moment <= spans[slot][1] else None

    # Items arrive ordered by (UTC instant, SHA), the order of the shipped export.
    # Commits from one developer can share a timestamp (4,993 collisions, up to 57
    # in one second), so the tie order matters: it moves the switch total by under
    # 0.1%, and it is what makes the per-day switch medians match day_summary.csv.
    ordered = list(items)
    total = within = 0
    for (stamp_a, repo_a), (stamp_b, repo_b) in zip(ordered, ordered[1:]):
        if repo_a == repo_b:
            continue
        total += 1
        slot = inside(stamp_a)
        if slot is not None and inside(stamp_b) == slot:
            within += 1

    # Within-day reach: distinct repositories touched on one UTC day. This is the
    # comparator to Vasilescu et al.'s AvgProjectsPerDay row (mean 1.44, median 1.33,
    # max 6.00 over 1,193 developers and 78,552 developer-weeks), and it is a
    # stricter count than theirs because we do not merge forks into projects.
    per_day: dict[str, set[str]] = collections.defaultdict(set)
    for stamp, repo in items:
        per_day[stamp.date().isoformat()].add(repo)
    day_counts = sorted(len(s) for s in per_day.values())

    per_day_switches: dict[str, int] = collections.defaultdict(int)
    for (stamp_a, repo_a), (stamp_b, repo_b) in zip(ordered, ordered[1:]):
        if repo_a != repo_b:
            per_day_switches[stamp_b.date().isoformat()] += 1
    switch_days = sorted(per_day_switches.values())

    same_day = sum(
        1 for (stamp_a, repo_a), (stamp_b, repo_b) in zip(ordered, ordered[1:])
        if repo_a != repo_b and stamp_a.date() == stamp_b.date()
    )

    switches = [int(s["switches_in_session"]) for s in sessions]
    commits = [int(s["commits_in_session"]) for s in sessions]
    durations = [float(s["duration_minutes"]) for s in sessions]
    repos = [int(s["unique_repos_in_session"]) for s in sessions]

    total_commits = sum(commits)
    total_switches = sum(switches)
    long_sessions = [i for i, d in enumerate(durations) if d > long_minutes]

    # Concentration: what share of all switches the busiest sessions carry.
    ranked = sorted(switches, reverse=True)

    def top_share(fraction: float) -> float:
        k = max(1, int(len(ranked) * fraction))
        return round(100 * sum(ranked[:k]) / total_switches, 1) if total_switches else 0.0

    zero = [i for i, v in enumerate(switches) if v == 0]
    single_commit = sum(1 for c in commits if c == 1)
    few_commits = sum(1 for c in commits if c <= 3)

    return {
        "switch_pairs_total": total,
        "switch_pairs_within_session": within,
        "switch_share_within_session": round(100 * within / total, 1) if total else None,
        "switch_share_across_session": round(100 * (total - within) / total, 1) if total else None,
        "sessions": len(sessions),
        "single_commit_sessions_share": round(100 * single_commit / len(sessions), 1),
        "sessions_le3_commits_share": round(100 * few_commits / len(sessions), 1),
        "zero_switch_sessions_share": round(100 * len(zero) / len(sessions), 1),
        "zero_switch_commit_share": round(100 * sum(commits[i] for i in zero) / total_commits, 1)
        if total_commits else None,
        "long_session_share": round(100 * len(long_sessions) / len(sessions), 1),
        "long_session_commit_share": round(
            100 * sum(commits[i] for i in long_sessions) / total_commits, 1) if total_commits else None,
        "long_session_switch_share": round(
            100 * sum(switches[i] for i in long_sessions) / total_switches, 1) if total_switches else None,
        "long_session_switches_median": statistics.median(
            switches[i] for i in long_sessions) if long_sessions else None,
        "long_session_repos_median": statistics.median(
            repos[i] for i in long_sessions) if long_sessions else None,
        "switch_share_top1pct": top_share(0.01),
        "switch_share_top5pct": top_share(0.05),
        "repos_per_active_day_mean": round(statistics.mean(day_counts), 2) if day_counts else None,
        "repos_per_active_day_median": statistics.median(day_counts) if day_counts else None,
        "repos_per_active_day_max": max(day_counts) if day_counts else None,
        "days_exceeding_baseline_max": sum(1 for v in day_counts if v > 6.0),
        "switch_share_same_day": round(100 * same_day / total, 1) if total else None,
        "switches_per_day_max": max(switch_days) if switch_days else None,
    }


def summarize_repository_windows(
    commits: list[dict[str, str]],
    min_commits: int = 100,
) -> dict:
    """Densest-window share at the repository unit, the unit Claes et al. use.

    Claes et al. search each project for the densest eight-hour window of commits
    to that project and report a mean of 60% across 87 Mozilla and Apache projects.
    Our headline figure is per developer, which is a different unit, so this reports
    the same measure at their unit for comparison. Two refinements matter for the
    Threats-to-Validity discussion:

    - Single-contributor repositories have no team whose hours could smear the peak,
      so they are the closest analogue to a one-person project.
    - Within our data the share falls as repositories grow (Pearson r = -0.26), and
      the baseline projects are large, so a size-matched comparison is the stricter
      test.

    Both refinements lower our share, which means the mismatch works against our
    claim rather than in its favor: the individual-level gap is the conservative one.
    """
    hourly: dict[str, list[int]] = collections.defaultdict(lambda: [0] * 24)
    owners: dict[str, set[str]] = collections.defaultdict(set)
    counts: collections.Counter[str] = collections.Counter()
    for row in commits:
        repo = row["repo"]
        hourly[repo][datetime.fromisoformat(row["committed_at_iso"]).hour] += 1
        owners[repo].add(row["developer"])
        counts[repo] += 1

    def share(repo: str) -> float:
        values = hourly[repo]
        total = sum(values)
        best = max(sum(values[(s + i) % 24] for i in range(8)) for s in range(24))
        return 100 * best / total

    def summarize(selection: list[str]) -> dict:
        if not selection:
            return {"n": 0}
        values = sorted(share(r) for r in selection)
        return {
            "n": len(values),
            "mean": round(statistics.mean(values), 1),
            "median": round(statistics.median(values), 1),
        }

    eligible = [r for r in counts if counts[r] >= min_commits]
    single = [r for r in eligible if len(owners[r]) == 1]
    large = [r for r in single if counts[r] >= 1000]
    sizes = [counts[r] for r in single]
    shares = [share(r) for r in single]
    correlation = None
    if len(single) > 2:
        mean_x, mean_y = statistics.mean(sizes), statistics.mean(shares)
        numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(sizes, shares))
        denominator = math.sqrt(
            sum((x - mean_x) ** 2 for x in sizes) * sum((y - mean_y) ** 2 for y in shares)
        )
        correlation = round(numerator / denominator, 2) if denominator else None

    return {
        "all_repositories_min_commits": min_commits,
        "all_repositories": summarize(eligible),
        "single_contributor": summarize(single),
        "single_contributor_over_1000_commits": summarize(large),
        "size_vs_share_correlation": correlation,
        "claes2018_project_mean": 60.0,
        "claes2018_project_sd": 12.0,
    }


def smooth(values: list[float], width: int) -> list[float]:
    """Centered moving average, truncated at the ends rather than padded."""
    half = width // 2
    out = []
    for i in range(len(values)):
        start = max(0, i - half)
        end = min(len(values), i + half + 1)
        out.append(sum(values[start:end]) / (end - start))
    return out


def episodes(values: list[float], width: int, min_days: int = 7) -> list[tuple[int, int]]:
    """Spans where the smoothed log rate stays above its median.

    Works on log(1 + commits) so that a single day with an outsized commit count does
    not create an episode of its own. `min_days` discards excursions too short to be
    a change of pace, which is what makes the count stable across smoothing widths
    instead of picking up day-level noise.
    """
    if not values:
        return []
    logged = smooth([math.log1p(v) for v in values], width)
    median = statistics.median(logged)
    found: list[tuple[int, int]] = []
    start = None
    for i, value in enumerate(logged):
        if value > median and start is None:
            start = i
        elif value <= median and start is not None:
            if i - start >= min_days:
                found.append((start, i - 1))
            start = None
    if start is not None and len(logged) - start >= min_days:
        found.append((start, len(logged) - 1))
    return found


def episode_summary(values: list[float], width: int, min_days: int = 7) -> dict:
    """Episode count, length, and spacing.

    The split is at the median of the smoothed series, so episodes hold close to half
    the days by construction: report `share_days_in_episodes` alongside
    `share_commits_in_episodes` or the second number looks like a finding when part of
    it is definitional. What varies across developers is how much of the total commit
    volume those half of the days carry, from 73% to 97% in this cohort.
    """
    found = episodes(values, width, min_days)
    total = sum(values)
    if not found or total == 0:
        return {"episodes": 0, "episode_median_days": None, "episode_min_gap_days": None,
                "episode_median_gap_days": None, "share_days_in_episodes": None,
                "share_commits_in_episodes": None}
    lengths = [end - start + 1 for start, end in found]
    gaps = [found[i + 1][0] - found[i][1] - 1 for i in range(len(found) - 1)]
    inside = sum(sum(values[start:end + 1]) for start, end in found)
    return {
        "episodes": len(found),
        "episode_median_days": statistics.median(lengths),
        "episode_min_gap_days": min(gaps) if gaps else None,
        "episode_median_gap_days": statistics.median(gaps) if gaps else None,
        "share_days_in_episodes": round(sum(lengths) / len(values), 3),
        "share_commits_in_episodes": round(inside / total, 3),
    }


def load_weekly_summary(path: str) -> dict[str, list[dict[str, str]]]:
    """Weekly aggregates as shipped in data/temporal-spatial/weekly_summary.csv.

    Weeks are ISO calendar weeks, taken from the UTC day of each commit, so a week
    that straddles a month boundary is one row. Read the file rather than
    recomputing the aggregates: it also carries the per-week Gini coefficient and
    active-repository count that the repo-distribution measures need.
    """
    per: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            per[row["developer"]].append(row)
    return per


def summarize_repositories(
    items: list[tuple[datetime, str]],
    sessions: list[dict[str, str]],
    weeks: list[dict[str, str]],
) -> dict:
    """RQ3 measures: breadth, concentration, and switching across repositories."""
    days: dict[str, list[tuple[datetime, str]]] = collections.defaultdict(list)
    for stamp, repo in items:
        days[stamp.date().isoformat()].append((stamp, repo))

    active_repos = [int(w["active_repos_ge2"]) for w in weeks]
    week_gini = [float(w["gini"]) for w in weeks]
    # Multi-project weeks, the filter Vasilescu et al.'s table is restricted to.
    multi = [int(w["active_repos_ge2"]) for w in weeks if int(w["active_repos_ge2"]) >= 2]

    day_switches = []
    for seq in days.values():
        day_switches.append(sum(1 for a, b in zip(seq, seq[1:]) if a[1] != b[1]))
    day_switches.sort()

    switches = sorted(int(s["switches_in_session"]) for s in sessions) if sessions else []
    unique_repos = sorted(int(s["unique_repos_in_session"]) for s in sessions) if sessions else []

    def q(values: list[float], fraction: float) -> float | None:
        if not values:
            return None
        return values[min(len(values) - 1, int(len(values) * fraction))]

    return {
        "weeks_observed": len(weeks),
        "active_repos_mean": round(statistics.mean(active_repos), 2) if active_repos else None,
        "active_repos_median": statistics.median(active_repos) if active_repos else None,
        "active_repos_max": max(active_repos) if active_repos else None,
        "multi_project_week_share": round(len(multi) / len(weeks), 3) if weeks else None,
        "multi_project_repos_mean": round(statistics.mean(multi), 2) if multi else None,
        "multi_project_repos_median": statistics.median(multi) if multi else None,
        "weekly_gini_median": round(statistics.median(week_gini), 3) if week_gini else None,
        "day_switches_median": statistics.median(day_switches) if day_switches else None,
        "day_switches_p95": q(day_switches, 0.95),
        "day_switches_max": max(day_switches) if day_switches else None,
        "sessions": len(sessions),
        "session_switches_median": statistics.median(switches) if switches else None,
        "session_switches_max": max(switches) if switches else None,
        "session_unique_repos_median": statistics.median(unique_repos) if unique_repos else None,
        "sessions_per_active_day": round(len(sessions) / len(days), 2) if days else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commits", default="data/temporal-spatial/commits.csv")
    parser.add_argument("--sessions", default="data/temporal-spatial/sessions.csv")
    parser.add_argument("--weekly", default="data/temporal-spatial/weekly_summary.csv")
    parser.add_argument("--json", default=None, help="write the full result to this path")
    parser.add_argument("--quiet-threshold", type=float, default=1.0,
                        help="rest phase = longest run of hours below this multiple of the "
                             "mean hourly rate (default 1.0)")
    parser.add_argument("--local-hours", default="data/temporal-spatial/local-hours.csv",
                        help="local commit hours from script/collect-local-hours.py, for the "
                             "rest phase; an empty value falls back to UTC hours")
    args = parser.parse_args()

    per = load_commits(args.commits)
    local = load_local_hourly(args.local_hours, args.commits) if args.local_hours else {}
    results = {dev: summarize(dev, stamps, args.quiet_threshold, local.get(dev))
               for dev, stamps in per.items()}

    activity = load_repository_activity(args.commits)
    sessions = load_sessions(args.sessions) if args.sessions else {}
    weekly = load_weekly_summary(args.weekly) if args.weekly else {}
    repos = {
        dev: summarize_repositories(activity[dev], sessions.get(dev, []), weekly.get(dev, []))
        for dev in activity
    }
    structure = {
        dev: summarize_session_structure(activity[dev], sessions.get(dev, []))
        for dev in activity
    }

    for dev, values in repos.items():
        results[dev].update(values)
    for dev, values in structure.items():
        results[dev].update(values)

    # Repository-unit working-hours comparison: one pooled block, not per developer.
    rows: list[dict[str, str]] = []
    with open(args.commits, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    repo_windows = summarize_repository_windows(rows)

    numeric = ["densest_8h_share", "rest_phase_hours", "weekend_share",
               "burstiness_active", "active_day_share", "monthly_entropy"]
    cohort = {}
    for key in numeric:
        values = [r[key] for r in results.values() if r[key] is not None]
        cohort[key] = {"median": round(statistics.median(values), 3), "min": min(values), "max": max(values)}

    order = sorted(results, key=lambda d: -results[d]["commits"])
    header = ["developer", "commits", "densest_8h_share", "densest_8h_start_hour_utc",
              "rest_phase_hours", "burstiness_active", "active_day_share",
              "weekend_share", "monthly_entropy", "peak_month", "last_over_peak",
              "peak_tail_ratio"]
    print(" ".join(f"{h[:9]:>9}" if h != "developer" else f"{h:20}" for h in header))
    for dev in order:
        row = results[dev]
        cells = []
        for h in header:
            value = dev if h == "developer" else row.get(h)
            if h == "developer":
                cells.append(f"{value:20}")
            else:
                cells.append(f"{'n/a' if value is None else value:>9}")
        print(" ".join(cells))

    print()
    print("RQ1: episodes of elevated activity (above-median spans, min 7 days)")
    print("  widths: 7 = weekly, 14 = bi-weekly, 28 = monthly; cells are w7/w14/w28")
    print(f"{'developer':20s} {'n_episodes':>11} {'med_len_d':>12} {'med_gap_d':>12} {'commit%':>16}")
    for dev in order:
        row = results[dev]
        counts, lengths, gaps, shares = [], [], [], []
        for width in (7, 14, 28):
            e = row[f"episodes_{width}d"]
            counts.append(str(e["episodes"]))
            lengths.append("-" if e["episode_median_days"] is None
                           else f"{e['episode_median_days']:.0f}")
            gaps.append("-" if e["episode_median_gap_days"] is None
                        else f"{e['episode_median_gap_days']:.0f}")
            shares.append("-" if e["share_commits_in_episodes"] is None
                          else f"{100 * e['share_commits_in_episodes']:.1f}")
        print(f"{dev:20s} {'/'.join(counts):>11} {'/'.join(lengths):>12} "
              f"{'/'.join(gaps):>12} {'/'.join(shares):>16}")
    print("  commit% is the share of all commits inside episodes at each width; "
          "episodes cover ~50% of days by construction")
    print("  commit% changes little across widths (mean within-developer spread 3.9 pp) "
          "because it is set by how uneven the workload is, not by the resolution")

    print()
    print("RQ3: repository dispersion")
    repo_header = ["developer", "weeks_observed", "active_repos_mean", "active_repos_median",
                   "active_repos_max", "weekly_gini_median", "day_switches_median",
                   "day_switches_max", "session_switches_median",
                   "session_unique_repos_median", "sessions_per_active_day"]
    print(" ".join(f"{h[:9]:>9}" if h != "developer" else f"{h:20}" for h in repo_header))
    for dev in order:
        row = results[dev]
        cells = []
        for h in repo_header:
            value = dev if h == "developer" else row.get(h)
            if h == "developer":
                cells.append(f"{value:20}")
            else:
                cells.append(f"{'n/a' if value is None else value:>9}")
        print(" ".join(cells))

    print()
    print("session structure: where repository switching actually happens")
    header2 = ["developer", "sessions", "switch_share_within_session",
               "switch_share_across_session", "long_session_share",
               "long_session_switch_share", "switch_share_top5pct"]
    print(" ".join(f"{h[:11]:>11}" if h != "developer" else f"{h:20}" for h in header2))
    for dev in order:
        row = results[dev]
        cells = []
        for h in header2:
            value = dev if h == "developer" else row.get(h)
            if h == "developer":
                cells.append(f"{value:20}")
            else:
                cells.append(f"{'n/a' if value is None else value:>11}")
        print(" ".join(cells))
    print("  a switch is a pair of consecutive commits targeting different repositories;")
    print("  within-session means both commits fall inside one recorded 30-minute-gap session")
    pooled = [r for r in results.values() if r.get("switch_pairs_total")]
    if pooled:
        tot = sum(r["switch_pairs_total"] for r in pooled)
        within = sum(r["switch_pairs_within_session"] for r in pooled)
        print(f"  cohort: {within}/{tot} switches = {100 * within / tot:.1f}% inside a session")

    print()
    print("within-day reach (comparator: Vasilescu et al. mean 1.44, median 1.33, max 6.00)")
    header3 = ["developer", "repos_per_active_day_mean", "repos_per_active_day_median",
               "repos_per_active_day_max", "days_exceeding_baseline_max", "switch_share_same_day"]
    print(" ".join(f"{h[:13]:>13}" if h != "developer" else f"{h:20}" for h in header3))
    for dev in order:
        row = results[dev]
        cells = []
        for h in header3:
            value = dev if h == "developer" else row.get(h)
            if h == "developer":
                cells.append(f"{value:20}")
            else:
                cells.append(f"{'n/a' if value is None else value:>13}")
        print(" ".join(cells))

    print()
    print("repository-unit densest-8h share (comparator: Claes et al. 60.0 mean, sd 12.0)")
    for key, label in [
        ("all_repositories", "repositories with >=100 commits"),
        ("single_contributor", "single-contributor repositories"),
        ("single_contributor_over_1000_commits", "single-contributor, >=1,000 commits"),
    ]:
        block = repo_windows[key]
        if not block.get("n"):
            continue
        gap = (60.0 - block["mean"]) / 12.0
        print(f"  {label:38} n={block['n']:>3}  mean={block['mean']:>5.1f}  "
              f"median={block['median']:>5.1f}  gap={gap:>4.2f} sd")
    print(f"  size vs share correlation (single-contributor): "
          f"{repo_windows['size_vs_share_correlation']}")

    print()
    clock = "local" if local else "UTC"
    print(f"rest phase at several thresholds, {clock} hours (cohort median / range)")
    hourly = {dev: [0] * 24 for dev in per}
    for dev, stamps in per.items():
        for t in stamps:
            hourly[dev][t.hour] += 1
    hourly.update(local)
    for threshold in (1.25, 1.0, 0.75, 0.5):
        values = sorted(longest_quiet_run(hourly[dev], threshold) for dev in per)
        print(f"  < {threshold:>4.2f} x mean rate: median={values[len(values) // 2]:>2} h"
              f"  range={values[0]}-{values[-1]} h")

    print()
    print("daily volume: commits per active day (unique commits, UTC days)")
    unique_days: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    seen_commits: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["developer"], row["commit_sha"])
        if key not in seen_commits:
            seen_commits.add(key)
            unique_days[row["developer"]][row["day_iso"]] += 1
    daily_means = {dev: sum(c.values()) / len(c) for dev, c in unique_days.items()}
    daily_medians = {dev: statistics.median(c.values()) for dev, c in unique_days.items()}
    for dev in order:
        print(f"  {dev:20} mean={daily_means[dev]:>7.2f}  median={daily_medians[dev]:>6}")
    print(f"  median developer's mean: {statistics.median(daily_means.values()):.2f}, "
          f"lowest mean: {min(daily_means.values()):.2f}")
    print(f"  median developer's median: {statistics.median(daily_medians.values())}, "
          f"lowest median: {min(daily_medians.values())}")

    print()
    print("repositories per active day, averaged per developer-week "
          "(comparator: Vasilescu et al. 1.44 mean, 1.33 median)")
    multi_weeks = {
        (dev, w["iso_week"]) for dev, ws in weekly.items() for w in ws
        if int(w["active_repos_ge2"]) >= 2
    }
    week_days: dict[tuple[str, str], dict[str, set[str]]] = collections.defaultdict(
        lambda: collections.defaultdict(set))
    for dev, items in activity.items():
        for stamp, repo in items:
            iso = stamp.date().isocalendar()
            week_days[(dev, f"{iso.year}-{iso.week:02d}")][stamp.date().isoformat()].add(repo)
    week_values = {key: statistics.mean(len(r) for r in days.values())
                   for key, days in week_days.items()}
    for label, keys in [("all developer-weeks", list(week_values)),
                        ("multi-repository weeks", [k for k in week_values if k in multi_weeks])]:
        values = [week_values[k] for k in keys]
        print(f"  {label:24} n={len(values):>3}  mean={statistics.mean(values):.2f}  "
              f"median={statistics.median(values)}  max={max(values):.2f}")

    print()
    print("sessions longer than 40 hours (30-minute-gap sessions)")
    for dev, rows_s in sessions.items():
        for row in rows_s:
            minutes = float(row["duration_minutes"])
            if minutes > 40 * 60:
                print(f"  {dev:20} start={row['start_iso']}  {minutes / 60:.1f} h  "
                      f"commits={row['commits_in_session']}  repos={row['unique_repos_in_session']}")

    print()
    print("cohort medians")
    for key, stats in cohort.items():
        print(f"  {key:34} median={stats['median']:>7}  range={stats['min']}-{stats['max']}")
    print()
    print("pre-agent baselines")
    for key, value in BASELINES.items():
        print(f"  {key:34} {value}")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"developers": results, "cohort": cohort, "baselines": BASELINES},
                      handle, indent=1)


if __name__ == "__main__":
    main()
