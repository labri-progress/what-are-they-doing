#!/usr/bin/env python3
"""Count the repositories the cohort committed to.

The commit URLs in data/temporal-spatial/commits.csv name 455 distinct
repositories. Some of these names refer to the same repository:

- names that differ only in case (ruvnet/ruvector and ruvnet/RuVector);
- repositories that were renamed or transferred while we collected, so that
  commits were recorded under both the old and the new name
  (steipete/Peekaboo became openclaw/Peekaboo).

data/repositories/redirects.csv maps every recorded name to the name GitHub
resolves it to (`gh api repos/{name} --jq .full_name`), or NOT_FOUND for
deleted and private repositories, which keep their recorded name. The table
was built on 2026-12-18; `--resolve` rebuilds it and needs the `gh` CLI and
network access (Stage A). Counting needs neither (Stage B).

Usage:
    python script/count-repositories.py
    python script/count-repositories.py --resolve   # refresh the table first
"""

from __future__ import annotations

import argparse
import csv
import subprocess
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
COMMITS_CSV = REPO_ROOT / "data" / "temporal-spatial" / "commits.csv"
REDIRECTS_CSV = REPO_ROOT / "data" / "repositories" / "redirects.csv"
NOT_FOUND = "NOT_FOUND"


def recorded_repositories() -> set[str]:
    with COMMITS_CSV.open(newline="", encoding="utf-8") as handle:
        return {row["repo"] for row in csv.DictReader(handle)}


def resolve(repositories: set[str]) -> dict[str, str]:
    resolved = {}
    for name in sorted(repositories):
        result = subprocess.run(
            ["gh", "api", f"repos/{name}", "--jq", ".full_name"],
            capture_output=True,
            text=True,
        )
        resolved[name] = result.stdout.strip() if result.returncode == 0 else NOT_FOUND
    return resolved


def write_redirects(resolved: dict[str, str]) -> None:
    REDIRECTS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with REDIRECTS_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["repository", "resolved_as"])
        for name in sorted(resolved):
            writer.writerow([name, resolved[name]])


def read_redirects() -> dict[str, str]:
    with REDIRECTS_CSV.open(newline="", encoding="utf-8") as handle:
        return {row["repository"]: row["resolved_as"] for row in csv.DictReader(handle)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--resolve", action="store_true", help="Rebuild the redirect table with the gh CLI first.")
    args = parser.parse_args()

    names = recorded_repositories()
    if args.resolve:
        write_redirects(resolve(names))
    redirects = read_redirects()
    missing = names - redirects.keys()
    if missing:
        raise SystemExit(f"{len(missing)} recorded names are not in {REDIRECTS_CSV}; rerun with --resolve")

    case_folded = {name.lower() for name in names}
    groups: defaultdict[str, set[str]] = defaultdict(set)
    for name in names:
        target = redirects[name]
        canonical = name if target == NOT_FOUND else target
        groups[canonical.lower()].add(name)

    print(f"Recorded repository names:   {len(names)}")
    print(f"After case folding:          {len(case_folded)}")
    print(f"After renames and transfers: {len(groups)}")
    print(f"Not found on GitHub (kept):  {sum(1 for n in names if redirects[n] == NOT_FOUND)}")
    print("\nMerged names:")
    for canonical in sorted(groups):
        if len(groups[canonical]) > 1:
            print(f"  {canonical}: {', '.join(sorted(groups[canonical]))}")


if __name__ == "__main__":
    main()
