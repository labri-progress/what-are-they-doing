# Clippy issues per commit-day, in the SonarQube report format

These reports hold the **clippy issues** of 35 Rust projects, one report per commit-day. They use the
format of the SonarQube history pipeline's reports: the `Issues` sheet of
`<project>_<date>_<sha7>_analyse.xlsx`, plus its `csv/<project>_<date>_<sha7>_Issues.csv` copy.

## Why they exist

In the original pipeline, SonarQube's Rust analyzer was supposed to run clippy, but clippy never
succeeded: the Rust toolchain on the analysis machine was too old. So the original reports have **no
clippy issues**; their only Rust issues come from S3776 (cognitive complexity). These files supply the
clippy issues that pipeline should have produced.

## What they contain

**Only clippy issues.** Each workbook has only the `Issues` sheet. Metrics, Git scattering, function
size and non-clippy issues are in the original reports, which share these file names.

**Same commits as the original reports.** Window 2025-09-01 → 2026-04-30, the last commit of each day
on the default branch.

**Same lints as SonarQube.** The 77 clippy lints of SonarQube's "Sonar way" Rust profile, run with the
same `cargo clippy` command as SonarQube's Rust plugin. Each lint is mapped to the plugin's rule
(`S2208`, `S107`, ...).

**Columns, as SonarQube would have filled them:**

| Column | Content |
|---|---|
| `rule` | `Sxxxx` |
| `rule_source` | `rust` |
| `severity` | The rule's default severity |
| `status` | `OPEN` |
| `message` | The rule's SonarQube message |
| `issue_key` | Kept from one commit-day to the next as long as SonarQube's issue tracking would match the issue (same file and rule, then same line content or same line number) |
| `created_at` | Last change of the issue's lines (`git blame`, UTC) |
| `updated_at` | Date of the analysis that first reported the issue (midnight Paris time, in UTC) |

## Differences from a real SonarQube run

- **Missing commit-days.** No report exists for commit-days where the code could not be built, because
  clippy results are missing or partial there. These are 356 of 1,594 commit-days, all listed in
  `index.csv` with their status. Issue tracking continues from the previous commit-day with a report.
- **Help for the build.** To build as many commits as possible:
  - sibling repositories used through path dependencies were checked out at the same date;
  - lints that a repository sets to "deny" were turned into warnings;
  - a dated nightly toolchain was used when the floating `nightly` channel failed.

  None of these changes which issues are reported.
- **Renamed or moved files** get new issue keys; SonarQube might have tracked them across the move.
- **Issue keys** are generated deterministically, so a re-run gives the same keys. They are not the keys
  a real SonarQube server would have assigned.

## Coverage

Most projects have reports for at least 85% of their commit-days. Projects with no or few reports:
`ultrasearch`, `rust_scriptbots`, `frankensearch`, `pi_agent_rust` and `agentic-flow`. See `index.csv`.

## How they were produced

1. `clippy_history.py` runs clippy on every commit-day and writes raw per-issue results.
2. `clippy_reports.py` builds these reports from those results.

The raw results are in `clippy_history/run_20261211b/`.
