#!/usr/bin/env python3
"""Generate a Zenodo-friendly Markdown summary of the local dataset.

The summary combines:
- repository enumeration from developers.json, falling back to the union of
  the monthly files' `repos` key for developers whose registry entry is empty
  (clubanderson and steveyegge, added to the cohort later)
- commit totals from data/<handle>-YYYY-MM.json, counting each SHA once per
  developer (forked repositories repeat some commits across monthly records)
- harness signals from the Scala pipeline's per-developer attribution
  (figures/agent-harness-usage/csv/agent-harness-distribution.csv, written by
  `just agent-harness-distribution`), so Table tab:devs and RQ2 use one detector

Outputs a Markdown report to stdout and, by default, to
figures/zenodo-dataset-summary.md.
"""

from __future__ import annotations

import argparse
import json
import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DEVELOPERS_FILE = REPO_ROOT / "developers.json"
DEFAULT_OUTPUT = REPO_ROOT / "figures" / "zenodo-dataset-summary.md"
HARNESS_CSV = REPO_ROOT / "figures" / "agent-harness-usage" / "csv" / "agent-harness-distribution.csv"
SNAPSHOT_RE = re.compile(r"^(?P<handle>.+)-(?P<month>\d{4}-\d{2})(?:-\d+)?$")

# Labels of the Scala attribution that are not a single harness.
NON_HARNESS_LABELS = {"no_signal", "multi_agent"}


@dataclass
class DeveloperSummary:
    handle: str
    tracked_repos: int
    sampled_months: int = 0
    total_commits: int = 0
    active_days: int = 0
    peak_day_commits: int = 0
    first_month: str | None = None
    last_month: str | None = None
    agent_commits: int = 0
    top_agent: str = "-"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a Markdown summary of the extracted dataset."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Markdown output path (default: {DEFAULT_OUTPUT.relative_to(REPO_ROOT)}).",
    )
    parser.add_argument(
        "--stdout-only",
        action="store_true",
        help="Print the report to stdout without writing a file.",
    )
    return parser.parse_args()


def resolve_output(path: Path) -> Path:
    return path if path.is_absolute() else REPO_ROOT / path


def load_developers() -> list[dict[str, Any]]:
    return json.loads(DEVELOPERS_FILE.read_text())


def load_harness_attribution() -> dict[str, dict[str, int]]:
    """Per-developer commit counts by harness label, from the Scala export."""
    attribution: dict[str, dict[str, int]] = {}
    with HARNESS_CSV.open(newline="") as handle:
        for row in csv.DictReader(handle):
            counts = {"commits_total": int(row["commits_total"])}
            for key, value in row.items():
                if key.endswith("_count"):
                    counts[key.removesuffix("_count")] = int(value)
            attribution[row["developer"]] = counts
    return attribution


def safe_pct(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "-"
    return f"{numerator / denominator * 100:.1f}%"


def render_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    table = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        table.append("| " + " | ".join(row) + " |")
    return "\n".join(table)


def format_int(value: int) -> str:
    return f"{value:,}"


def summarize_dataset() -> str:
    developers = load_developers()
    attribution = load_harness_attribution()

    developer_summaries: dict[str, DeveloperSummary] = {
        dev["handle"]: DeveloperSummary(handle=dev["handle"], tracked_repos=0)
        for dev in developers
    }
    registry_repos: dict[str, set[str]] = {
        dev["handle"]: set(dev.get("repos", [])) for dev in developers
    }
    snapshot_repos: defaultdict[str, set[str]] = defaultdict(set)
    seen_shas: defaultdict[str, set[str]] = defaultdict(set)

    all_months: set[str] = set()
    snapshot_count = 0
    aggregate_daily: Counter[date] = Counter()
    sampled_developers: set[str] = set()
    total_records = 0
    total_commits = 0

    for path in sorted(DATA_DIR.glob("*.json")):
        match = SNAPSHOT_RE.match(path.stem)
        if not match:
            continue
        handle = match.group("handle")
        if handle not in developer_summaries:
            continue

        payload = json.loads(path.read_text())
        month_key = str(payload.get("month", match.group("month")))
        all_months.add(month_key)
        snapshot_count += 1
        sampled_developers.add(handle)
        snapshot_repos[handle].update(payload.get("repos", []))

        summary = developer_summaries[handle]
        summary.sampled_months += 1
        summary.first_month = month_key if summary.first_month is None else min(summary.first_month, month_key)
        summary.last_month = month_key if summary.last_month is None else max(summary.last_month, month_key)

        for day_str, day_info in payload.get("days", {}).items():
            day_value = date.fromisoformat(day_str)
            commits = day_info.get("commits", [])
            total_records += len(commits)
            # The same SHA can appear in several repository records (forks);
            # count it once per developer.
            day_count = 0
            for commit in commits:
                sha = commit.get("sha", "")
                if sha in seen_shas[handle]:
                    continue
                seen_shas[handle].add(sha)
                day_count += 1
            aggregate_daily[day_value] += day_count
            total_commits += day_count
            summary.total_commits += day_count
            if day_count:
                summary.active_days += 1
                summary.peak_day_commits = max(summary.peak_day_commits, day_count)

    harness_totals: Counter[str] = Counter()
    harness_developers: defaultdict[str, set[str]] = defaultdict(set)
    for handle, summary in developer_summaries.items():
        # clubanderson and steveyegge were enumerated by their own collectors,
        # which store the repository list only in the monthly files.
        repos = registry_repos[handle] or snapshot_repos[handle]
        summary.tracked_repos = len(repos)
        counts = attribution.get(handle)
        if counts is None:
            continue
        if counts["commits_total"] != summary.total_commits:
            raise SystemExit(
                f"{handle}: {summary.total_commits} unique commits in data/ but "
                f"{counts['commits_total']} in {HARNESS_CSV.name}; rerun the Scala export"
            )
        summary.agent_commits = summary.total_commits - counts.get("no_signal", 0)
        harnesses = {k: v for k, v in counts.items() if k != "commits_total" and k not in NON_HARNESS_LABELS}
        top = max(harnesses.items(), key=lambda item: item[1], default=("-", 0))
        summary.top_agent = top[0] if top[1] else "-"
        for label, value in counts.items():
            if label == "commits_total" or label == "no_signal" or not value:
                continue
            harness_totals[label] += value
            harness_developers[label].add(handle)

    agent_commit_count = sum(summary.agent_commits for summary in developer_summaries.values())
    repo_union = set().union(*(registry_repos[h] or snapshot_repos[h] for h in developer_summaries))
    aggregate_peak_day, aggregate_peak_count = max(aggregate_daily.items(), key=lambda item: item[1])
    top_harnesses = [(k, v) for k, v in harness_totals.most_common() if k not in NON_HARNESS_LABELS]

    overview_rows = [
        ["Observation window", f"{min(aggregate_daily).isoformat()} to {max(aggregate_daily).isoformat()}"],
        ["Enumerated repositories (union)", format_int(len(repo_union))],
        ["Embedded commit records", format_int(total_records)],
        ["Unique commits (per developer, by SHA)", format_int(total_commits)],
        ["Peak aggregate day", f"{aggregate_peak_day.isoformat()} ({format_int(aggregate_peak_count)} commits)"],
        [
            "Commits with >=1 harness signal",
            f"{format_int(agent_commit_count)} / {format_int(total_commits)} ({safe_pct(agent_commit_count, total_commits)})",
        ],
        ["Distinct harness labels", format_int(len(top_harnesses))],
        [
            "Most frequent harness",
            f"{top_harnesses[0][0]} ({format_int(top_harnesses[0][1])} commits)" if top_harnesses else "-",
        ],
    ]

    developer_rows: list[list[str]] = []
    for handle in sorted(developer_summaries):
        summary = developer_summaries[handle]
        month_span = (
            f"{summary.first_month}..{summary.last_month}" if summary.first_month and summary.last_month else "-"
        )
        sampled = bool(summary.sampled_months)
        developer_rows.append(
            [
                handle,
                month_span,
                format_int(summary.tracked_repos),
                format_int(summary.total_commits) if sampled else "-",
                format_int(summary.active_days) if sampled else "-",
                format_int(summary.peak_day_commits) if sampled else "-",
                format_int(summary.agent_commits) if sampled else "-",
                safe_pct(summary.agent_commits, summary.total_commits) if sampled else "-",
                summary.top_agent if sampled else "-",
            ]
        )

    agent_rows = [
        [label, format_int(value), safe_pct(value, total_commits), format_int(len(harness_developers[label]))]
        for label, value in harness_totals.most_common()
    ]

    notes = [
        "- `Embedded commit records` counts the commit objects stored in the monthly snapshot files; a commit that appears in several repositories (forks) is one record per repository. All other counts use unique commits, each SHA counted once per developer.",
        f"- Harness signals come from the Scala pipeline's attribution (`{HARNESS_CSV.relative_to(REPO_ROOT).as_posix()}`), which applies the `agent-mining` descriptors plus the custom heuristics in `HeuristicMatcher.scala`. `multi_agent` marks commits with signals of more than one harness.",
        "- `Tracked repos` is the enumeration in `developers.json`; for developers with an empty entry (clubanderson, steveyegge) it is the union of the `repos` key of their monthly files.",
        f"- The local dataset contains monthly snapshots for {len(sampled_developers)} of the {len(developer_summaries)} developers listed in `developers.json`.",
    ]

    sections = [
        "# Dataset Summary",
        "",
        "## Overview",
        render_markdown_table(["Metric", "Value"], overview_rows),
        "",
        "## Developer Coverage",
        render_markdown_table(
            [
                "Developer",
                "Month span",
                "Tracked repos",
                "Commits",
                "Active days",
                "Peak day",
                "Agent commits",
                "Agent %",
                "Top agent",
            ],
            developer_rows,
        ),
        "",
        "## Harness Signals",
        render_markdown_table(
            ["Label", "Commits", "Share of commits", "Developers with signal"],
            agent_rows or [["-", "-", "-", "-"]],
        ),
        "",
        "## Notes",
        *notes,
        "",
    ]
    return "\n".join(sections)


def main() -> None:
    args = parse_args()
    output_path = resolve_output(args.output)
    report = summarize_dataset()
    print(report)
    if not args.stdout_only:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report)
        print(f"\nSaved report to {output_path}")


if __name__ == "__main__":
    main()
