"""Build a single daily-snapshot CSV from the SonarQube .xlsx reports.

One row per (project, date) report; every metric as a column. This
replaces the notebook's 60-second parallel .xlsx load with a single
pd.read_csv().

Clippy correction (see missing_clippy.md): the original SonarQube runs
never executed clippy (toolchain too old), so Rust clippy lints are
missing from the reports. If a clippy report tree exists (--clippy-dir),
it is merged in: clippy rows on covered days are deduped against the
original rust issues on (rule, file, int(line)) — clippy canonical on
overlap — then folded into the severity/per-file aggregates. Adds columns:
clippy_status, clippy_issues, clippy_smell_issues, clippy_bug_issues,
clippy_debt_min, and the corrected passthroughs code_smells_corrected
(smell-type additions only — BUG-type rules such as S2193/S7444 go to
bugs_corrected), bugs_corrected, and sqale_debt_corrected (sqale_index +
per-rule remediation minutes from the sonar-rust rule metadata; see
CLIPPY_RULE_TYPE / CLIPPY_RULE_COST_MIN).
Omitting the clippy tree (--no-clippy or missing paths) reproduces the
plain output exactly (the clippy columns come out empty).

Usage:
    python build_metrics_csv.py [REPORTS_DIR] [OUTPUT_CSV] \
        [--clippy-dir DIR] [--index CSV] [--no-clippy]

Column groups (see metric-census.md for the full rationale):
  - identifiers: project, date, report_file
  - Resume passthrough (43 numeric + alert_status)
  - Issues per severity (5)
  - Derived from Function Size: avg/median/p25/p75/max function size,
    avg/median/p75/max functions per file, % of functions larger than
    20/50/100 lines, % of function lines in those functions
  - Derived from Fichiers - Metriques: avg/median/p75/max file size,
    max file (cognitive) complexity, % files with duplication > 5%,
    top-10-file NCLOC concentration, NCLOC excluding HTML/CSS,
    HTML/CSS share, top-10-file issue concentration
  - Language: n_languages, dominant_language (from
    ncloc_language_distribution)

Excluded by design (see census): coverage/test metrics (empty in this
corpus), new_* metrics (empty), issue-lifecycle counts (constant 0),
coupling metrics (not derivable without extra cost; dead in reports).
"""
import argparse
import csv
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import openpyxl

_ap = argparse.ArgumentParser(description=__doc__,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
_ap.add_argument("reports_dir", nargs="?", default="../../xlsx-reports")
_ap.add_argument("output_csv", nargs="?", default="metrics_snapshots.csv")
_ap.add_argument("--clippy-dir", default="../../clippy_reports/xlsx-reports",
                 help="clippy report tree (per-project subdirs of .xlsx)")
_ap.add_argument("--index", default="../../clippy_reports/index.csv",
                 help="clippy index.csv (project,commit_date,sha,clippy_status,report)")
_ap.add_argument("--no-clippy", action="store_true",
                 help="skip the clippy merge (plain output)")
_ARGS = _ap.parse_args()

REPORTS_DIR = Path(_ARGS.reports_dir)
OUTPUT_CSV = Path(_ARGS.output_csv)
CLIPPY_DIR = Path(_ARGS.clippy_dir)
CLIPPY_INDEX = Path(_ARGS.index)
USE_CLIPPY = not _ARGS.no_clippy

# The 12 clippy rule IDs that fired in the re-run (missing_clippy.md).
# Used to scope dedupe/kept counters; dedupe itself keys on the clippy
# rows' own rules, so this set only affects the reported statistics.
CLIPPY_RULE_IDS = frozenset({
    "S2193", "S2208", "S6164", "S107", "S4325", "S1488", "S1116",
    "S7089", "S7444", "S3498", "S2198", "S2185",
})

# Rule type and remediation cost for those 12 rules, EXTRACTED FROM SONAR:
# SonarSource/sonar-rust, per-rule metadata JSONs
#   sonar-rust-plugin/src/main/resources/org/sonar/l10n/rust/rules/rust/<KEY>.json
# (lint -> rule-key mapping in the sibling rules/clippy/rules.json, 87 lints).
# Fields used: "type" and "remediation" = {"func": "Constant/Issue",
# "constantCost": "Nmin"}. All 12 firing rules are Constant/Issue (no
# parameter-dependent cost). Values verified identical at tags 1.0.4.1325,
# 1.8.1.3395 and master (fetched 2026-12-16; see levels-vs-slopes.md §3.3).
# SonarQube counts an issue in `code_smells` iff its rule's type is
# CODE_SMELL, in `bugs` iff BUG — verified against the original reports
# (in all 12 pure-rust reports with clippy detections, bugs == #BUG-type
# issues and code_smells == #CODE_SMELL-type issues exactly). `sqale_index`
# sums remediation minutes over ALL issues regardless of type.
CLIPPY_RULE_TYPE = {
    "S107": "CODE_SMELL", "S1116": "CODE_SMELL", "S1488": "CODE_SMELL",
    "S2185": "CODE_SMELL", "S2193": "BUG", "S2198": "CODE_SMELL",
    "S2208": "CODE_SMELL", "S3498": "CODE_SMELL", "S4325": "CODE_SMELL",
    "S6164": "CODE_SMELL", "S7089": "CODE_SMELL", "S7444": "BUG",
}
CLIPPY_RULE_COST_MIN = {  # remediation constantCost per issue, minutes
    "S107": 20, "S1116": 2, "S1488": 2, "S2185": 15, "S2193": 5,
    "S2198": 15, "S2208": 5, "S3498": 1, "S4325": 1, "S6164": 5,
    "S7089": 5, "S7444": 5,
}

CLIPPY_COLS = [
    "clippy_status", "clippy_issues", "clippy_smell_issues",
    "clippy_bug_issues", "clippy_debt_min",
    "code_smells_corrected", "bugs_corrected", "sqale_debt_corrected",
]

FILENAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
PROJECT_RE = re.compile(
    r"^(?P<project>.+?)_(?P<date>\d{4}-\d{2}-\d{2})_(?P<hash>[0-9a-fA-F]+)_analyse\.xlsx$"
)

# --- Column layout -----------------------------------------------------------

ID_COLS = ["project", "date", "report_file"]

RESUME_NUMERIC_COLS = [
    # live subset of the notebook's NUMERIC_METRICS (the 5 nonexistent
    # metrics are dropped; coverage is excluded as always-empty)
    "bugs", "vulnerabilities", "code_smells", "security_hotspots",
    "complexity", "cognitive_complexity", "ncloc", "lines", "files",
    "functions", "classes", "statements", "comment_lines",
    "comment_lines_density", "duplicated_lines", "duplicated_blocks",
    "duplicated_files", "duplicated_lines_density", "sqale_index",
    "sqale_debt_ratio", "open_issues",
    "blocker_violations", "critical_violations", "major_violations",
    "minor_violations", "info_violations", "violations",
    # added by the census: ratings / effort / MQR counts
    "reliability_rating", "security_rating", "security_review_rating",
    "reliability_remediation_effort", "security_remediation_effort",
    "software_quality_maintainability_issues",
    "software_quality_reliability_issues",
    "software_quality_security_issues",
    # git activity (git_total_commits was plotted but never loaded before)
    "git_total_commits", "git_scattering", "git_scattering_commits_analyzed",
    "git_churn_lines_added", "git_churn_lines_removed",
    "git_files_changed", "git_files_changed_last_commit",
    "last_commit_date",
]

RESUME_STR_COLS = ["alert_status"]

ISSUE_SEVERITIES = ["BLOCKER", "CRITICAL", "MAJOR", "MINOR", "INFO"]

DERIVED_COLS = [
    # Function Size sheet
    "avg_function_size", "median_function_size", "p25_function_size",
    "p75_function_size", "p95_function_size", "max_function_size",
    "avg_functions_per_file", "median_functions_per_file",
    "p75_functions_per_file", "max_functions_per_file",
    "pct_functions_gt_20", "pct_functions_gt_50", "pct_functions_gt_100",
    "pct_fn_lines_gt_20", "pct_fn_lines_gt_50", "pct_fn_lines_gt_100",
    # Fichiers - Metriques sheet
    "avg_file_size", "median_file_size", "p75_file_size", "p95_file_size",
    "max_file_size",
    "max_file_complexity", "max_file_cognitive_complexity",
    "pct_files_dup_gt_5", "top10_ncloc_pct", "issues_top10_files_pct",
    "ncloc_excl_html_css", "html_css_pct",
    "pct_files_gt_1000", "pct_ncloc_gt_1000",
    # ncloc_language_distribution
    "n_languages", "dominant_language",
]

COLUMNS = ID_COLS + RESUME_NUMERIC_COLS + RESUME_STR_COLS + \
    [f"issues_{s}" for s in ISSUE_SEVERITIES] + DERIVED_COLS
if USE_CLIPPY:
    COLUMNS = COLUMNS + CLIPPY_COLS

EXCLUDED_EXTENSIONS = {".html", ".css"}

# --- Helpers -----------------------------------------------------------------


def to_number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _quantile(sorted_vals, q):
    """Linear-interpolation quantile, same semantics as pandas .quantile."""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def _median(sorted_vals):
    return _quantile(sorted_vals, 0.5)


def _parse_language_distribution(value):
    """'go=12;rust=4' -> (n_languages, dominant_language, {lang: ncloc})."""
    if value in (None, "", "None", "0"):
        return 0, None, {}
    langs = {}
    for part in str(value).split(";"):
        part = part.strip()
        if "=" in part:
            lang, n = part.split("=", 1)
            n = to_number(n)
            if n is not None and n > 0:
                langs[lang.strip()] = n
    if not langs:
        return 0, None, {}
    dominant = max(langs, key=langs.get)
    return len(langs), dominant, langs


def _parse_headered_sheet(ws):
    rows, headers = [], None
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            headers = row
            continue
        if not row or row[0] is None:
            continue
        rows.append(dict(zip(headers, row)))
    return rows


def _iline(v):
    """Line as int: the old reports serialize `line` as float (1965.0),
    clippy as int (1965) — same unit, normalize for the dedupe key."""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return v


def process_report(path_str, clippy_path=None):
    """Load one .xlsx and return the flat snapshot row (without IDs).

    If clippy_path is given, merge that day's clippy Issues into the
    severity/per-file aggregates (clippy canonical on (rule, file, line)
    overlap with original rust rows) and return merge stats in
    rec["_clippy"] = (added, dup_removed, kept_original, near_match).
    """
    path = Path(path_str)
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        rec = {}

        # -- Resume Projet -----------------------------------------------
        resume = {}
        if "Résumé Projet" in wb.sheetnames:
            ws = wb["Résumé Projet"]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if row and row[0] is not None:
                    resume[row[0]] = row[1]
        for m in RESUME_NUMERIC_COLS:
            rec[m] = to_number(resume.get(m))
        rec["alert_status"] = resume.get("alert_status")

        # -- Issues --------------------------------------------------------
        issue_sev = Counter()
        issues_per_file = Counter()
        rust_rows = []  # (rule, file, int(line)) of rule_source == 'rust'
        if "Issues" in wb.sheetnames:
            ws = wb["Issues"]
            headers = None
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i == 0:
                    headers = row
                    continue
                if not row or row[0] is None:
                    continue
                d = dict(zip(headers, row))
                issue_sev[d.get("severity")] += 1
                if d.get("file") is not None:
                    issues_per_file[d["file"]] += 1
                if d.get("rule_source") == "rust":
                    rust_rows.append(
                        (d.get("rule"), d.get("file"), _iline(d.get("line"))))

        # -- Clippy merge ----------------------------------------------------
        # stats: added, dup_removed, kept, near, added_smell, added_bug, added_debt_min
        rec["_clippy"] = (0, 0, 0, 0, 0, 0, 0)
        if clippy_path is not None:
            cwb = openpyxl.load_workbook(clippy_path, data_only=True,
                                         read_only=True)
            try:
                if "Issues" not in cwb.sheetnames:
                    raise ValueError(f"clippy workbook has no Issues sheet: {clippy_path}")
                cws = cwb["Issues"]
                cheaders = None
                clippy_rows = []
                for i, row in enumerate(cws.iter_rows(values_only=True)):
                    if i == 0:
                        cheaders = row
                        continue
                    if not row or row[0] is None:
                        continue
                    d = dict(zip(cheaders, row))
                    clippy_rows.append((d.get("rule"), d.get("file"),
                                        _iline(d.get("line")), d.get("severity")))
            finally:
                cwb.close()

            orig_keys = set(rust_rows)
            clippy_pairs = set((row[0], row[1]) for row in clippy_rows)
            added = dup_removed = added_smell = added_bug = added_debt = 0
            for (r, f, ln, sev) in clippy_rows:
                if (r, f, ln) in orig_keys:
                    dup_removed += 1  # clippy canonical; verified identical
                    continue
                issue_sev[sev] += 1
                if f is not None:
                    issues_per_file[f] += 1
                added += 1
                # classify by the rule's Sonar type (see CLIPPY_RULE_TYPE):
                # BUG rules belong in `bugs`, not `code_smells`; debt minutes
                # apply to every issue regardless of type.
                if CLIPPY_RULE_TYPE.get(r) == "BUG":
                    added_bug += 1
                else:
                    added_smell += 1
                added_debt += CLIPPY_RULE_COST_MIN.get(r, 0)
            clippy_keys = set((r, f, ln) for r, f, ln, _ in clippy_rows)
            kept = sum(1 for (r, f, ln) in rust_rows
                       if r in CLIPPY_RULE_IDS and (r, f, ln) not in clippy_keys)
            near = sum(1 for (r, f, ln) in rust_rows
                       if (r, f) in clippy_pairs and (r, f, ln) not in clippy_keys)
            rec["_clippy"] = (added, dup_removed, kept, near,
                              added_smell, added_bug, added_debt)
            rec["clippy_issues"] = added
            rec["clippy_smell_issues"] = added_smell
            rec["clippy_bug_issues"] = added_bug
            rec["clippy_debt_min"] = added_debt

        for s in ISSUE_SEVERITIES:
            rec[f"issues_{s}"] = issue_sev.get(s, 0)
        total_issues = sum(issue_sev.values())
        top10 = sum(c for _, c in issues_per_file.most_common(10))
        rec["issues_top10_files_pct"] = (
            top10 / total_issues * 100 if total_issues else None
        )

        # -- Fichiers - Metriques -----------------------------------------
        files_metrics = []
        if "Fichiers - Métriques" in wb.sheetnames:
            files_metrics = _parse_headered_sheet(wb["Fichiers - Métriques"])

        file_nclocs = sorted(
            n for n in (to_number(r.get("ncloc")) for r in files_metrics)
            if n is not None and n > 0
        )
        rec["avg_file_size"] = sum(file_nclocs) / len(file_nclocs) if file_nclocs else None
        rec["median_file_size"] = _median(file_nclocs)
        rec["p75_file_size"] = _quantile(file_nclocs, 0.75)
        rec["p95_file_size"] = _quantile(file_nclocs, 0.95)
        rec["max_file_size"] = file_nclocs[-1] if file_nclocs else None

        complexities = [to_number(r.get("complexity")) for r in files_metrics]
        rec["max_file_complexity"] = max(
            (c for c in complexities if c is not None), default=None
        )
        cog = [to_number(r.get("cognitive_complexity")) for r in files_metrics]
        rec["max_file_cognitive_complexity"] = max(
            (c for c in cog if c is not None), default=None
        )

        dup_vals = [
            d for d in (to_number(r.get("duplicated_lines_density")) for r in files_metrics)
            if d is not None
        ]
        rec["pct_files_dup_gt_5"] = (
            sum(1 for d in dup_vals if d > 5) / len(dup_vals) * 100 if dup_vals else None
        )

        if file_nclocs:
            top10_ncloc = sum(sorted(file_nclocs, reverse=True)[:10])
            rec["top10_ncloc_pct"] = top10_ncloc / sum(file_nclocs) * 100
        else:
            rec["top10_ncloc_pct"] = None

        # HTML/CSS filter values (stored, no longer filter-only)
        total = sum(file_nclocs)
        html_css = 0.0
        total_excl = 0.0
        for r in files_metrics:
            n = to_number(r.get("ncloc"))
            if n is None or n <= 0:
                continue
            ext = Path(str(r.get("file", ""))).suffix.lower()
            if ext in EXCLUDED_EXTENSIONS:
                html_css += n
            else:
                total_excl += n
        rec["ncloc_excl_html_css"] = total_excl
        rec["html_css_pct"] = (html_css / total * 100) if total > 0 else 0.0

        # large-file shares (count of files, share of NCLOC in them)
        if file_nclocs:
            big_files = [n for n in file_nclocs if n > 1000]
            rec["pct_files_gt_1000"] = len(big_files) / len(file_nclocs) * 100
            rec["pct_ncloc_gt_1000"] = (
                sum(big_files) / sum(file_nclocs) * 100 if file_nclocs else None
            )
        else:
            rec["pct_files_gt_1000"] = None
            rec["pct_ncloc_gt_1000"] = None

        # -- Function Size --------------------------------------------------
        function_rows = []
        if "Function Size" in wb.sheetnames:
            function_rows = _parse_headered_sheet(wb["Function Size"])

        sizes = sorted(
            s for s in (to_number(r.get("size_lines")) for r in function_rows)
            if s is not None
        )
        rec["avg_function_size"] = sum(sizes) / len(sizes) if sizes else None
        rec["median_function_size"] = _median(sizes)
        rec["p25_function_size"] = _quantile(sizes, 0.25)
        rec["p75_function_size"] = _quantile(sizes, 0.75)
        rec["p95_function_size"] = _quantile(sizes, 0.95)
        rec["max_function_size"] = sizes[-1] if sizes else None

        total_fn_lines = sum(sizes)
        for thr in (20, 50, 100):
            big = sum(s for s in sizes if s > thr)
            n_big = sum(1 for s in sizes if s > thr)
            rec[f"pct_functions_gt_{thr}"] = (
                n_big / len(sizes) * 100 if sizes else None
            )
            rec[f"pct_fn_lines_gt_{thr}"] = (
                big / total_fn_lines * 100 if total_fn_lines else None
            )

        func_per_file = Counter(
            r["file"] for r in function_rows if r.get("file") is not None
        )
        fcounts = sorted(func_per_file.values())
        rec["avg_functions_per_file"] = sum(fcounts) / len(fcounts) if fcounts else None
        rec["median_functions_per_file"] = _median(fcounts)
        rec["p75_functions_per_file"] = _quantile(fcounts, 0.75)
        rec["max_functions_per_file"] = fcounts[-1] if fcounts else None

        # -- Language ---------------------------------------------------------
        n_lang, dominant, _ = _parse_language_distribution(
            resume.get("ncloc_language_distribution")
        )
        rec["n_languages"] = n_lang
        rec["dominant_language"] = dominant

        return rec
    finally:
        wb.close()


# --- Main --------------------------------------------------------------------


def find_report_files(folder):
    by_project = defaultdict(list)
    for f in sorted(folder.rglob("*.xlsx")):
        if f.name.startswith("~$") or f.stat().st_size == 0:
            continue
        if not FILENAME_RE.search(f.name):
            continue
        m = PROJECT_RE.match(f.name)
        if not m:
            continue
        by_project[m.group("project")].append((m.group("date"), f))
    for project in by_project:
        by_project[project].sort(key=lambda x: (x[0], x[1].name))
    return by_project


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        if v == int(v) and abs(v) < 1e15:
            return str(int(v))
        return repr(v)  # shortest round-trip representation, no precision loss
    return str(v)


def load_clippy_index():
    """(project, date) -> index row from the clippy index.csv."""
    index = {}
    with open(CLIPPY_INDEX, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            index[(r["project"], r["commit_date"])] = r
    return index


def main():
    folder = Path(REPORTS_DIR)
    by_project = find_report_files(folder)
    all_files = [(p, d, f) for p, dated in by_project.items() for d, f in dated]
    print(f"{len(by_project)} project(s), {len(all_files)} report(s)")
    if not all_files:
        raise SystemExit(f"No report .xlsx found under {folder}")

    # -- clippy index & per-report clippy workbook paths --------------------
    index = {}
    clippy_paths = {}  # (project, date) -> Path
    if USE_CLIPPY:
        if not CLIPPY_DIR.is_dir() or not CLIPPY_INDEX.is_file():
            print(f"clippy tree not found ({CLIPPY_DIR} / {CLIPPY_INDEX}); "
                  "building without the clippy merge")
        else:
            index = load_clippy_index()
            sha_errors, missing = [], []
            for p, d, f in all_files:
                e = index.get((p, d))
                if e is None:
                    continue
                m = PROJECT_RE.match(f.name)
                if not m["hash"].lower().startswith(e["sha"][:7].lower()):
                    sha_errors.append((p, d, m["hash"], e["sha"]))
                if e["clippy_status"] in ("OK", "NO_MANIFEST"):
                    cp = CLIPPY_DIR / p / e["report"]
                    if cp.is_file():
                        clippy_paths[(p, d)] = cp
                    else:
                        missing.append((p, d, e["report"]))
            if sha_errors:
                for p, d, h7, full in sha_errors[:10]:
                    print(f"  sha mismatch {p} {d}: report {h7} vs index {full}")
                raise SystemExit(f"{len(sha_errors)} sha mismatch(es) between "
                                 "reports and clippy index — refusing to merge")
            if missing:
                for p, d, rep in missing[:10]:
                    print(f"  missing clippy report {p} {d}: {rep}")
                raise SystemExit(f"{len(missing)} indexed clippy report(s) "
                                 "not found on disk")
            print(f"clippy merge enabled: {len(clippy_paths)} report(s) to merge "
                  f"({len(index)} indexed commit-days)")

    t0 = time.time()
    rows, errors = [], []
    # added, dup_removed, kept_original, near_match, added_smell, added_bug, added_debt
    totals = [0, 0, 0, 0, 0, 0, 0]
    max_workers = os.cpu_count()
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(process_report, str(f), clippy_paths.get((p, d))):
                (p, d, f)
            for p, d, f in all_files
        }
        done = 0
        for future in as_completed(futures):
            p, d, f = futures[future]
            try:
                rec = future.result()
            except Exception as e:
                errors.append((f, f"{type(e).__name__}: {e}"))
                continue
            stats = rec.pop("_clippy", None)
            if stats:
                for i in range(7):
                    totals[i] += stats[i]
            row = {"project": p, "date": d, "report_file": f.name}
            row.update(rec)
            rows.append(row)
            done += 1
            if done % 500 == 0 or done == len(futures):
                print(f"  ... {done}/{len(futures)} reports", flush=True)

    rows.sort(key=lambda r: (r["project"], r["date"]))

    # -- clippy provenance columns ------------------------------------------
    if index:
        latest_lang = {r["project"]: r["dominant_language"] for r in rows}
        for r in rows:
            e = index.get((r["project"], r["date"]))
            if e is not None:
                r["clippy_status"] = e["clippy_status"]
            else:
                r["clippy_status"] = ("UNCOVERED"
                                      if latest_lang.get(r["project"]) == "rust"
                                      else "N/A")
            # clippy_* were set by the worker for merged (OK/NO_MANIFEST)
            # days; stay empty (None) elsewhere — never fill with a false 0.
            # Corrected columns, one rule per line:
            #   OK  -> base + deduped clippy additions (split by rule type:
            #          CODE_SMELL rules -> code_smells_corrected, BUG rules ->
            #          bugs_corrected; debt minutes -> sqale_debt_corrected)
            #   N/A -> base passthrough (non-rust project: clippy never
            #          applied, nothing was under-counted)
            #   anything else (NO_MANIFEST false-zero, BUILD_FAILED,
            #   PARTIAL_BUILD_FAILED, UNCOVERED) -> masked (empty): the true
            #   value is unknown, never mix corrected and uncorrected levels.
            if r["clippy_status"] == "OK" and r.get("clippy_issues") is not None:
                if r.get("code_smells") is not None:
                    r["code_smells_corrected"] = (
                        r["code_smells"] + r.get("clippy_smell_issues", 0))
                if r.get("bugs") is not None:
                    r["bugs_corrected"] = (
                        r["bugs"] + r.get("clippy_bug_issues", 0))
                if r.get("sqale_index") is not None:
                    r["sqale_debt_corrected"] = (
                        r["sqale_index"] + r.get("clippy_debt_min", 0))
            elif r["clippy_status"] == "N/A":
                if r.get("code_smells") is not None:
                    r["code_smells_corrected"] = r["code_smells"]
                if r.get("bugs") is not None:
                    r["bugs_corrected"] = r["bugs"]
                if r.get("sqale_index") is not None:
                    r["sqale_debt_corrected"] = r["sqale_index"]

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow([_fmt(row.get(c)) for c in COLUMNS])

    if index:
        print(f"clippy merge: +{totals[0]} issues added after dedupe "
              f"({totals[4]} smell-type, {totals[5]} bug-type, "
              f"{totals[6]} debt minutes); "
              f"{totals[1]} duplicates dropped (clippy canonical); "
              f"{totals[2]} original rust detections kept (clippy missed); "
              f"{totals[3]} near-match warning(s) "
              "(same rule+file, different line — expect 0)")
        if totals[3]:
            print("/!\\ near matches signal a data problem — inspect before "
                  "trusting the merge")

    print(f"-> wrote {len(rows)} rows x {len(COLUMNS)} cols to {OUTPUT_CSV} "
          f"in {time.time() - t0:.1f}s")
    if errors:
        print(f"/!\\ {len(errors)} report(s) could not be read:")
        for f, e in errors:
            print(f"  - {f}: {e}")


if __name__ == "__main__":
    main()
