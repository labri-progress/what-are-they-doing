#!/usr/bin/env python3
"""Recover each commit's local hour from the Git author date (paper, RQ1, Figure 2).

Commit dates in data/{author}-{YYYY-MM}.json are UTC, so the author's time zone is
lost. This script clones every repository of the dataset (commits only,
--filter=tree:0, shallow since 2025-07-01), reads each commit's Git author date,
which keeps the author's UTC offset, and writes one row per matched commit with
both the UTC and the local hour.

The hourly curves of Figure 2 in the paper are plotted from UTC hours, which is
why the paper has to call the low-activity phase an assumed rest period. With
local hours that assumption is no longer needed: the phase aligns with each
developer's own night.

Output: data/temporal-spatial/local-hours.csv
    developer, commit_sha, repo, utc_hour, local_hour, utc_offset_minutes

Usage:
    python script/collect-local-hours.py CLONE_DIR [--limit N]
"""

from __future__ import annotations

import argparse
import collections
import csv
import glob
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
DATA = REPO_ROOT / "data"
OUT = REPO_ROOT / "data" / "temporal-spatial" / "local-hours.csv"

START, END = "2025-09", "2026-04"
# A shallow clone would be cheaper, but --shallow-since filters on commit date and
# these repositories contain rebased and cherry-picked commits whose author date
# predates the window, so a shallow clone silently drops thousands of the shas we
# are looking for. Commits are fetched with --all instead and filtered by sha.


def collect_commits() -> dict[str, tuple[str, str]]:
    """Return {sha: (developer, repo)} for the observation window."""
    commits: dict[str, tuple[str, str]] = {}
    for path in sorted(glob.glob(os.path.join(DATA, "*-20*.json"))):
        m = re.match(r"(.+)-(\d{4}-\d{2})(?:-\d+)?\.json$", os.path.basename(path))
        if not m or not (START <= m.group(2) <= END):
            continue
        with open(path, encoding="utf-8") as fh:
            for day in json.load(fh).get("days", {}).values():
                for c in day.get("commits", []):
                    rm = re.match(r"https://github.com/([^/]+/[^/]+)/commit/",
                                  c.get("html_url", ""))
                    if rm:
                        commits[c["sha"]] = (m.group(1), rm.group(1))
    return commits


def remove_clone(dest: Path, attempts: int = 5) -> None:
    """Delete a clone, clearing the read-only bit that git sets on pack files.

    shutil.rmtree fails with WinError 5 on read-only files on Windows, and git
    marks pack and idx files read-only, so the attribute is cleared through the
    handler rather than by a pre-pass over every file.
    """
    def force(func, path, _exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError:
            pass

    for attempt in range(attempts):
        try:
            shutil.rmtree(dest, onexc=force)
            if not dest.exists():
                return
        except PermissionError:
            pass
        time.sleep(1.0 + attempt)
    shutil.rmtree(dest, onexc=force)


def valid_clone(dest: Path) -> bool:
    """A bare clone is usable if HEAD resolves or any ref exists."""
    out = subprocess.run(
        ["git", "-c", "safe.bareRepository=all", "-C", str(dest),
         "rev-parse", "--verify", "--quiet", "HEAD"],
        capture_output=True, text=True, timeout=120,
    )
    return out.returncode == 0


def clone(repo: str, clones: Path) -> str:
    """Clone one repository bare, unless a usable clone already exists.

    Existing clones are reused, so re-running after a partial failure only
    fetches what is missing. A clone that is shallow from an earlier run is
    removed and fetched again, since it silently lacks rebased commits.
    """
    dest = clones / (repo.replace("/", "__") + ".git")
    shallow = dest / "shallow"
    if shallow.exists():
        remove_clone(dest)
    elif dest.is_dir() and not valid_clone(dest):
        # A clone interrupted mid-fetch leaves a directory that git cannot read;
        # reusing it would silently yield zero matches for every sha in the repo.
        remove_clone(dest)
    if not dest.is_dir():
        subprocess.run(
            ["git", "clone", "-q", "--bare", "--filter=tree:0",
             f"https://github.com/{repo}.git", str(dest)],
            env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3600,
        )
    return str(dest)


AUTHOR_RE = re.compile(rb"^author .*? <[^>]*> (\d+) ([+-]\d{4})$", re.MULTILINE)


def read_author_dates(dest: str, wanted: set[str]) -> dict[str, datetime]:
    """Map sha -> author datetime for the shas we care about.

    Reading the objects directly with `cat-file --batch` rather than walking the
    history with `log --all` matters here: several of these repositories contain
    commits that are reachable from no branch or tag (rewritten history that the
    GitHub API still serves by sha), and a log walk silently omits them. Feeding
    the wanted shas in finds them as long as the object is in the pack.

    `cat-file --batch` answers "missing" for a sha that is genuinely absent, for
    example when it only ever existed on a deleted ref.

    A bare repository is refused by git unless safe.bareRepository allows it, so
    the flag is passed per invocation rather than relying on the user's config.
    """
    if not wanted:
        return {}
    payload = ("\n".join(sorted(wanted)) + "\n").encode()
    proc = subprocess.run(
        ["git", "-c", "safe.bareRepository=all", "-C", dest, "cat-file", "--batch"],
        input=payload, capture_output=True, timeout=1800,
    )
    # Framing is "<sha> <type> <size>\n" then exactly <size> bytes then "\n", so the
    # stream is parsed by byte count: a commit body contains newlines of its own.
    out = proc.stdout
    found: dict[str, datetime] = {}
    pos = 0
    while pos < len(out):
        nl = out.find(b"\n", pos)
        if nl < 0:
            break
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) != 3:  # "<sha> missing", "<sha> ambiguous", ...
            continue
        sha, kind, size = header[0].decode(), header[1], int(header[2])
        body = out[pos:pos + size]
        pos += size + 1  # skip the trailing newline
        if kind != b"commit":
            continue
        m = AUTHOR_RE.search(body)
        if not m:
            continue
        epoch, tz = int(m.group(1)), m.group(2).decode()
        sign = 1 if tz[0] == "+" else -1
        offset = sign * (int(tz[1:3]) * 60 + int(tz[3:5]))
        found[sha] = datetime.fromtimestamp(epoch, timezone(timedelta(minutes=offset)))
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("clones", type=Path)
    parser.add_argument("--limit", type=int, default=None,
                        help="Process only the first N repositories (for a dry run).")
    parser.add_argument("--missing-from", type=Path, default=None,
                        help="Only process repositories that are incomplete in this "
                             "local-hours CSV, so a partially failed run can be "
                             "resumed without recloning everything.")
    parser.add_argument("--refetch", action="store_true",
                        help="Delete existing clones of the selected repositories and "
                             "fetch them again. Needed when a clone was interrupted: "
                             "it can resolve HEAD yet have a fraction of the refs, "
                             "which looks valid but silently misses most shas.")
    args = parser.parse_args()

    commits = collect_commits()
    all_repos = sorted({repo for _, repo in commits.values()})
    repos = all_repos
    if args.missing_from and args.missing_from.is_file():
        have = set()
        with args.missing_from.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                have.add(row["commit_sha"])
        wanted = collections.Counter(
            repo for sha, (_, repo) in commits.items() if sha not in have)
        # Keep the repositories whose missing commits are at least 1% of their total,
        # so a handful of coincidentally missing shas does not trigger a full refetch.
        totals = collections.Counter(repo for _, repo in commits.values())
        repos = [r for r in all_repos if wanted[r] > 0.01 * totals[r]]
        print(f"{sum(wanted.values())} commits missing across {len(repos)} repositories",
              file=sys.stderr)
    if args.limit:
        repos = repos[: args.limit]
    print(f"{len(commits)} commits across {len(repos)} repositories", file=sys.stderr)

    args.clones.mkdir(parents=True, exist_ok=True)
    if args.refetch:
        for repo in repos:
            dest = args.clones / (repo.replace("/", "__") + ".git")
            if dest.is_dir():
                remove_clone(dest)
    with ThreadPoolExecutor(8) as pool:
        dests = list(pool.map(lambda r: clone(r, args.clones), repos))

    rows = []
    if OUT.is_file():
        # A resume run only processes some repositories, so the rows already
        # collected are kept and only the missing ones are added.
        with OUT.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        print(f"keeping {len(rows)} rows already collected", file=sys.stderr)

    matched = 0
    for i, dest in enumerate(dests, 1):
        if not os.path.isdir(dest):
            print(f"  [{i}/{len(dests)}] missing clone {os.path.basename(dest)}", file=sys.stderr)
            continue
        repo = os.path.basename(dest)[: -len(".git")].replace("__", "/")
        wanted = {sha for sha, (_, r) in commits.items() if r == repo}
        dates = read_author_dates(dest, wanted)
        matched += len(dates)
        for sha, t in dates.items():
            dev, repo_name = commits[sha]
            offset = t.utcoffset()
            rows.append({
                "developer": dev,
                "commit_sha": sha,
                "repo": repo_name,
                "utc_hour": t.astimezone(timezone.utc).hour,
                "local_hour": t.hour,
                "utc_offset_minutes": int(offset.total_seconds() // 60) if offset else 0,
            })
        print(f"  [{i}/{len(dests)}] {repo}: {len(dates)}/{len(wanted)}", file=sys.stderr)

    unique = {row["commit_sha"]: row for row in rows}
    rows = sorted(unique.values(), key=lambda r: (r["developer"], r["commit_sha"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=[
            "developer", "commit_sha", "repo", "utc_hour", "local_hour",
            "utc_offset_minutes"])
        writer.writeheader()
        writer.writerows(rows)

    total = collections.Counter(r["developer"] for r in rows)
    print(f"matched {matched}/{len(commits)} commits, wrote {OUT}", file=sys.stderr)
    for dev, n in sorted(total.items()):
        print(f"  {dev:<20} {n}", file=sys.stderr)


if __name__ == "__main__":
    main()
