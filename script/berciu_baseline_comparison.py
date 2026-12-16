#!/usr/bin/env python3
"""Baseline comparison for the RQ5 levels table: our 55-project corpus vs the
public dataset of Berciu et al. 2026 (berciu2026longterm/berciu2026dataset).

Why: the paper's baseline section (paper.tex, "Industry issue densities")
cites Berciu et al. as the closest baseline -- same SonarQube Community
Edition v10.3, a stock of open issues per scan. Their published files hold
per-release issue counts and sqale_debt_ratio, but NOT per-kLoC densities:
those are derived here (our computation over their raw data, see caveats).

What is directly comparable (no derivation): per-scan sqale_debt_ratio and
issue-type counts. What is derived: smells per kLoC, using their
last_release_cloc (CLOC, comment-inclusive -- not NCLOC, so their true
per-NCLOC density is higher than what we compute).

Requires: pandas, numpy, openpyxl (pip install openpyxl).

Usage:
  python berciu_baseline_comparison.py [--csv PATH_TO_metrics_snapshots.csv]
                                       [--cache DIR]

Downloads the three needed files from figshare article 26999296 into
--cache (default: ./data/berciu2026) if not already present.
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

FIGSHARE_ARTICLE = 26999296
NEEDED_FILES = [
    "sonarqube_software_quality_categories_metrics.csv",
    "repositories_sonarqube_issue_types.xlsx",
    "repositories_general_data.xlsx",
]

# our corpus filter, identical to rq5_pipeline.py
MIN_PROJECT_LINES = 10_000
MAX_HTML_CSS_PCT = 10
MIN_ACTIVITY_DAYS = 30


def q(s):
    s = pd.Series(s).dropna()
    if s.empty:
        return "n=0"
    return (f"n={len(s)} min={s.min():.3g} p25={s.quantile(.25):.3g} "
            f"med={s.median():.3g} p75={s.quantile(.75):.3g} max={s.max():.3g}")


def fetch_berciu(cache):
    import json, urllib.request
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    meta = json.load(urllib.request.urlopen(
        f"https://api.figshare.com/v2/articles/{FIGSHARE_ARTICLE}"))
    paths = {}
    for f in meta["files"]:
        if f["name"] in NEEDED_FILES:
            p = cache / f["name"]
            if not p.exists():
                urllib.request.urlretrieve(f["download_url"], p)
            paths[f["name"]] = p
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default="../../gitevo-agents/Notebook/metrics_snapshots.csv",
                    help="our metrics_snapshots.csv")
    ap.add_argument("--cache", default="data/berciu2026", help="figshare download cache")
    args = ap.parse_args()

    files = fetch_berciu(args.cache)
    m = pd.read_csv(files["sonarqube_software_quality_categories_metrics.csv"])
    t = pd.read_excel(files["repositories_sonarqube_issue_types.xlsx"])
    g = pd.read_excel(files["repositories_general_data.xlsx"])

    print(f"=== Berciu et al. dataset: {m['repository'].nunique()} repos, "
          f"{len(m)} release scans (paper text says 57 repos; files ship "
          f"{m['repository'].nunique()}) ===")
    print("per-release sqale_debt_ratio: ", q(m["sqale_debt_ratio"]))
    print("per-release smells (maintainability_count):", q(m["maintainability_count"]))
    print("per-release bugs (types file):  ", q(t["bug"]))
    print("per-release vulns (types file): ", q(t["vulnerability"]))

    last = m.sort_values("published_at").groupby("repository").tail(1).set_index("repository")
    j = last.join(g.set_index("repository")[["last_release_cloc"]])
    j = j[j["last_release_cloc"] > 0]
    berciu_smell_kloc = j["maintainability_count"] / j["last_release_cloc"] * 1000
    print("\nBerciu smells per kCLOC at last release (DERIVED, CLOC not NCLOC):")
    print("  ", q(berciu_smell_kloc))
    print("last-release sqale_debt_ratio:", q(last["sqale_debt_ratio"]))

    # ---- ours ----
    df = pd.read_csv(args.csv, parse_dates=["date"])
    def keep(g):
        last_ = g.sort_values("date").iloc[-1]
        span = (g["date"].max() - g["date"].min()).days
        return (last_["ncloc_excl_html_css"] >= MIN_PROJECT_LINES
                and last_["html_css_pct"] <= MAX_HTML_CSS_PCT and span >= MIN_ACTIVITY_DAYS)
    data = {p: g.sort_values("date") for p, g in df.groupby("project") if keep(g)}
    snap = pd.concat(data.values())
    print(f"\n=== ours: {len(data)} projects, {len(snap)} snapshots ===")
    print("per-snapshot sqale_debt_ratio:   ", q(snap["sqale_debt_ratio"]))
    print("per-snapshot smells (corrected): ", q(snap["code_smells_corrected"]))
    print("per-snapshot bugs (corrected):   ", q(snap["bugs_corrected"]))
    print("per-snapshot violations:         ", q(snap["violations"]))

    lastsnap = snap.sort_values("date").groupby("project").tail(1)
    ours_smell_kloc = lastsnap["code_smells_corrected"] / lastsnap["ncloc"] * 1000
    print("\nours last-snapshot smells/kLoC (NCLOC):", q(ours_smell_kloc))
    print("ours last-snapshot violations/kLoC:    ",
          q(lastsnap["violations"] / lastsnap["ncloc"] * 1000))
    print("ours last-snapshot debt min/kLoC:       ",
          q(lastsnap["sqale_index"] / lastsnap["ncloc"] * 1000),
          "(not computable for Berciu: no sqale_index in their dataset)")
    print("ours last-snapshot sqale_debt_ratio:    ", q(lastsnap["sqale_debt_ratio"]))

    print("\nHeadline: our smells/kLoC median is ~%.0fx lower than Berciu's "
          "per-kCLOC median; debt ratio median %.1f%% vs %.1f%%."
          % (berciu_smell_kloc.median() / ours_smell_kloc.median(),
             last["sqale_debt_ratio"].median(), lastsnap["sqale_debt_ratio"].median()))


if __name__ == "__main__":
    main()
