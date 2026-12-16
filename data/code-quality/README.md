# Code-quality data (RQ4 of the paper)

Per-commit-day SonarQube metrics for the 55-project corpus, with the clippy
correction merged in. This is the data behind `tab:corpus-context`,
`tab:quality-slopes` and `tab:quality-levels` in `paper/paper.tex`.

## Contents

- `metrics_snapshots.csv` — the merged snapshot table: 3,449 rows x 92 columns.
  Columns 1-84 are the original SonarQube Community Edition v10.3 metrics
  (`bugs`, `code_smells`, `cognitive_complexity`, `ncloc`,
  `duplicated_lines_density`, `sqale_index`, git churn/scattering, function
  and file size statistics, ratings, ...). Columns 85-92 are the clippy
  correction: `clippy_status`, `clippy_issues`, `clippy_smell_issues`,
  `clippy_bug_issues`, `clippy_debt_min`, and the merged
  `code_smells_corrected` / `bugs_corrected` / `sqale_debt_corrected`.
  Semantics: corrected on clippy-OK days; `N/A` passthrough (original value)
  for non-rust projects; empty (masked) on days clippy could not run.
- `build_metrics_csv.py` — regenerates the CSV; contains the
  `CLIPPY_RULE_TYPE` / `CLIPPY_RULE_COST_MIN` tables extracted from the
  sonar-rust plugin rule JSONs.
- `clippy_reports/` — the clippy re-run: `index.csv` (one row per run:
  project, commit_date, sha, status, report, issue count; 1,594 runs over 35
  rust projects: 1,218 OK / 315 BUILD_FAILED / 20 NO_MANIFEST /
  41 PARTIAL_BUILD_FAILED), `README.md`, and `csv/` with one Issues CSV per
  run (1,238 files, SonarQube `Issues`-sheet format).
- `clippy-rerun/` — the scripts that produced the clippy re-run, plus
  `REPORT.md`.

## What is NOT here, and why

- The original SonarQube workbooks (`xlsx-reports/`, ~4.8 GB) and the clippy
  xlsx workbooks (~15 MB) are not in this repository. The merged
  `metrics_snapshots.csv` already carries every original metric per snapshot,
  so all numbers in the paper reproduce from the CSV alone. Note the CSV holds
  per-metric counts, not rule-level rows for the non-clippy issues; the raw
  workbooks (kept outside this repo, in `gitevo-agents`) are needed for
  those. Consequently `build_metrics_csv.py --clippy-dir` (which expects xlsx)
  is not re-runnable from repo contents alone; the committed CSV and clippy CSVs
  are the reproducible artifacts.

## Reproduce the paper's tables

```
cd script
python rq5_pipeline.py --csv ../data/code-quality/metrics_snapshots.csv --outdir out
```

writes `out/table_quality_slopes.tex`, `out/table_quality_levels.tex`,
`out/table_corpus_context.tex`, the supporting CSVs, the growth figure and
`out/summary.txt`.
