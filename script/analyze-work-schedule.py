#!/usr/bin/env python3
"""Compute the local-time work schedule of each developer (paper, RQ1).

Commit dates in data/{author}-{YYYY-MM}.json are UTC, so the author's time zone
is lost; the Git author date keeps it. The script prints as JSON, per developer,
pooled, and for the median developer, the share of commits in 10:00-17:59, at
night (22:00-06:59), on Saturday and on the weekend, in the author's local time.
These are the measures of Karyotakis et al. used as pre-agent baseline in the
paper. It also reports the share of commits stamped +0000, which flags servers
and cloud agents.

Two modes:

    python script/analyze-work-schedule.py
        Stage B (the paper's numbers). Reads the shipped
        data/temporal-spatial/local-hours.csv, which holds each commit's local
        hour and author UTC offset (from script/collect-local-hours.py), and
        data/temporal-spatial/commits.csv for the commit instant. Hours are
        exact. The file stores no author date, so the weekday is that of the
        commit instant shifted by the author's UTC offset; the commit instant is
        the committer date, which differs from the author date for rebased or
        amended commits.

    python script/analyze-work-schedule.py --clones CLONE_DIR [--data data]
        Stage A. Clones every repository of the dataset (commits only,
        --filter=tree:0) and reads the Git author date itself, so the weekday is
        exact too. Needs network access and about 20 GB of disk.

Each commit counts once per developer (a commit pushed to a fork and its
upstream is one commit).
"""
from __future__ import annotations

import argparse
import collections
import csv
import glob
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPORAL = REPO_ROOT / "data" / "temporal-spatial"
START, END = "2025-09", "2026-04"
KEYS = ("office", "night", "saturday", "weekend", "utc_offset_zero")


def add(stats: collections.Counter, hour: int, weekday: int, offset_minutes: int) -> None:
    stats["n"] += 1
    stats["utc_offset_zero"] += offset_minutes == 0
    stats["office"] += 10 <= hour < 18
    stats["night"] += hour >= 22 or hour < 7
    stats["saturday"] += weekday == 5
    stats["weekend"] += weekday >= 5


def from_local_hours(local_hours: Path, commits_csv: Path) -> tuple[dict, dict]:
    instants: dict[tuple[str, str], datetime] = {}
    with commits_csv.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["developer"], row["commit_sha"])
            instants.setdefault(key, datetime.fromisoformat(row["committed_at_iso"]).astimezone(timezone.utc))
    stats: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    seen: set[tuple[str, str]] = set()
    with local_hours.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["developer"], row["commit_sha"])
            if key in seen or key not in instants:
                continue
            seen.add(key)
            offset = int(row["utc_offset_minutes"])
            weekday = (instants[key] + timedelta(minutes=offset)).weekday()
            add(stats[row["developer"]], int(row["local_hour"]), weekday, offset)
    for dev, _sha in instants.keys() - seen:
        stats[dev]["missing"] += 1
    meta = {"source": str(local_hours.relative_to(REPO_ROOT).as_posix()),
            "commits": len(instants), "matched": len(seen)}
    return stats, meta


def from_clones(data: str, clones: str) -> tuple[dict, dict]:
    commits: dict[tuple[str, str], str] = {}  # (dev, sha) -> repo
    for path in sorted(glob.glob(os.path.join(data, "*-20*.json"))):
        m = re.match(r"(.+)-(\d{4}-\d{2})(?:-\d+)?\.json$", os.path.basename(path))
        if not m or not (START <= m.group(2) <= END):
            continue
        for day in json.load(open(path)).get("days", {}).values():
            for c in day.get("commits", []):
                rm = re.match(r"https://github.com/([^/]+/[^/]+)/commit/", c.get("html_url", ""))
                if rm:
                    commits.setdefault((m.group(1), c["sha"]), rm.group(1))
    repos = sorted(set(commits.values()))

    def clone(repo: str) -> str:
        dest = os.path.join(clones, repo.replace("/", "__") + ".git")
        if not os.path.isdir(dest):
            subprocess.run(["git", "clone", "-q", "--bare", "--filter=tree:0",
                            f"https://github.com/{repo}.git", dest],
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800)
        return dest

    os.makedirs(clones, exist_ok=True)
    with ThreadPoolExecutor(8) as ex:
        dests = list(ex.map(clone, repos))

    wanted = {sha for _dev, sha in commits}
    local: dict[str, datetime] = {}
    cloned = 0
    for dest in dests:
        if not os.path.isdir(dest):
            continue
        cloned += 1
        out = subprocess.run(["git", "-C", dest, "log", "--all", "--format=%H %aI"],
                             capture_output=True, text=True).stdout
        for line in out.splitlines():
            sha, iso = line.split(" ", 1)
            if sha in wanted:
                local[sha] = datetime.fromisoformat(iso)  # wall-clock time in author's offset

    stats: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for dev, sha in commits:
        t = local.get(sha)
        if t is None:
            stats[dev]["missing"] += 1
            continue
        offset = t.utcoffset()
        add(stats[dev], t.hour, t.weekday(), int(offset.total_seconds() // 60) if offset else 0)
    meta = {"source": "clones", "repos": len(repos), "cloned": cloned,
            "commits": len(commits), "matched": sum(s["n"] for s in stats.values())}
    return stats, meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clones", help="clone directory; enables the Stage A mode")
    parser.add_argument("--data", default=str(REPO_ROOT / "data"), help="monthly JSON directory (Stage A)")
    parser.add_argument("--local-hours", type=Path, default=TEMPORAL / "local-hours.csv")
    parser.add_argument("--commits", type=Path, default=TEMPORAL / "commits.csv")
    args = parser.parse_args()

    if args.clones:
        stats, meta = from_clones(args.data, args.clones)
    else:
        stats, meta = from_local_hours(args.local_hours, args.commits)

    res = meta | {"devs": {}}
    tot: collections.Counter = collections.Counter()
    for dev, s in sorted(stats.items()):
        tot.update(s)
        res["devs"][dev] = {"n": s["n"], "missing": s["missing"]} | {
            k: round(s[k] / s["n"], 4) for k in KEYS if s["n"]}
    res["pooled"] = {k: round(tot[k] / tot["n"], 4) for k in KEYS}
    res["median_dev"] = {}
    for k in KEYS:
        vals = sorted(v[k] for v in res["devs"].values() if k in v)
        res["median_dev"][k] = vals[len(vals) // 2]
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
