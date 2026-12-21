#!/usr/bin/env python3
"""Build the two Zenodo archives of the dataset at one commit.

Usage: build-archives.py COMMIT OUTDIR [--list-only]

Clones https://github.com/labri-progress/what-are-they-doing at COMMIT into OUTDIR/src and writes
OUTDIR/what-are-they-doing-<sha7>.zip (the package without data/commits/) and
OUTDIR/what-are-they-doing-commits-<sha7>.tar.gz (data/commits/ alone), with SHA256SUMS.
The exclusions are section 5 of replication-package/MANIFEST.md, plus the paper's writing tooling.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO = "https://github.com/labri-progress/what-are-they-doing.git"
EXCLUDED = (
    "data/commits/", "interviews/", "data/projects/", "replication-package/", "CLAWBOT-RELEASING.md",
    "script/collect-commit-per-month-BROKEN.py", "paper/what-are-they-doing_2026-11-13.pdf",
    "paper/AGENTS.md", "paper/taste.md", "paper/IDEAS.md", "paper/check-headers.py",
    "paper/implications.tex", "paper/zenodo/", "paper/figures/agent-harness-usage/rq2-legend.pdf",
)
EXCLUDED_RE = re.compile(
    r"figures/[^/]+-(intraday|timeframe|weekdays)\.pdf|figures/rq1-[^/]+\.png"
    r"|paper/figures/agent-harness-usage/[^/]+-colored-table\.pdf"
)


def excluded(path: str) -> bool:
    return any(path == e or (e.endswith("/") and path.startswith(e)) for e in EXCLUDED) or bool(
        EXCLUDED_RE.fullmatch(path)
    )


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> None:
    commit, out = sys.argv[1], Path(sys.argv[2])
    src = out / "src"
    if not src.exists():
        subprocess.run(["git", "clone", "-q", "--no-checkout", REPO, str(src)], check=True)
    subprocess.run(["git", "-C", str(src), "checkout", "-q", "--detach", commit], check=True)
    sha = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], check=True, capture_output=True,
                         text=True).stdout.strip()
    files = subprocess.run(["git", "-C", str(src), "ls-files", "-z"], check=True, capture_output=True,
                           text=True).stdout.split("\0")
    files = [f for f in files if f]
    package = [f for f in files if not excluded(f)]
    commits = [f for f in files if f.startswith("data/commits/")]
    for name, sel in (("package", package), ("commits", commits)):
        size = sum((src / f).stat().st_size for f in sel)
        print(f"{name}: {len(sel)} files, {size / 1e6:.1f} MB")
    if "--list-only" in sys.argv:
        return
    top = f"what-are-they-doing-{sha[:7]}"
    zip_path = out / f"{top}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in package:
            z.write(src / f, f"{top}/{f}")
    tar_path = out / f"what-are-they-doing-commits-{sha[:7]}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        for f in commits:
            t.add(src / f, f"{top}/{f}")
    sums = "".join(f"{sha256(p)}  {p.name}\n" for p in (zip_path, tar_path))
    (out / "SHA256SUMS").write_text(sums)
    print(f"commit {sha}\n{sums}", end="")


if __name__ == "__main__":
    main()
