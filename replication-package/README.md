# Replication package: assembly plan

Planning directory for the artifact that accompanies
`What Are They Doing? A Commit-Level Study of Hyperactive AI-Augmented Developers on GitHub`.

**Status: nothing is shipped yet.** This directory holds the manifest and the decisions behind it.
No package has been built, no DOI reserved, no distribution channel chosen.

The paper promises, in the introduction and in Section 3.1, "the complete dataset, collection and
analysis scripts, per-developer analysis notes, and documented false positives". That promise now
covers all four research questions. For RQ4 the analysis starts from a merged SonarQube snapshot
table rather than from the raw scans, see [RQ4](#rq4-code-quality-and-growth).

## Documents

| File | Contents |
| --- | --- |
| `README.md` | This file: scope, layout, decisions, gaps, open questions. |
| `MANIFEST.md` | The itemized list of what goes in, with file counts and sizes per entry. |

## Two stages

The package is organized around one distinction: regenerating the dataset versus analyzing it.

| Stage | Question | Size | Needs | Optional |
| --- | --- | ---: | --- | --- |
| **B. Analyze** | Given the dataset, how is every paper claim produced? | 848 MB (no commit cache) | nothing but the shipped files | no |
| **A. Regenerate** | Given GitHub, how was the dataset produced? | 4.6 GB output, days of API time | a GitHub token, ~20 GB of clones | yes |

Stage B is the default path and needs no network. Stage A ships in full so the collection method is
auditable and the dataset can be rebuilt, but no reviewer has to run it to check a number. The
manifest splits its script listings along this line: Section 2 is Stage B, Section 3 is Stage A.

Two scripts sit in Stage A despite looking like analysis code, because they rebuild shipped data
rather than measure it: `collect-local-hours.py` (needs bare clones to recover author time zones) and
`calculate-from-git.py` (needs clones to recompute churn and file records). Both have their outputs
shipped in `data/temporal-spatial/` and `script/git-statistics/output/`, so Stage B never calls them.

## Scope of the first release

| Research question | Reproducible from the package | Missing |
| --- | --- | --- |
| RQ1 temporal and spatial work patterns | yes | nothing |
| RQ2 coding agent harness usage | yes, needs Scala toolchain | nothing |
| RQ3 commit characteristics | yes | nothing |
| RQ4 code quality and growth | yes, from the merged snapshot table | the raw SonarQube scans and the solo-authorship selection, see below |

### RQ4: code quality and growth

RQ4 has a committed pipeline. `script/rq5_pipeline.py` (named after the RQ's earlier number) reads
`data/code-quality/metrics_snapshots.csv`, 3,449 per-commit-day SonarQube snapshots of 125
projects with the clippy correction merged in, and writes everything RQ4 reports into `script/out/`:

- the 55-project corpus and Table 2 (`tab:corpus-context`),
- Table 10 (`tab:quality-slopes`) and Table 11 (`tab:quality-levels`),
- Fig. 10 (`fig:growth-accounting`, `growth_accounting.pdf`),
- `summary.txt`, which prints each headline number next to the value the paper states.

The run is `cd script && python rq5_pipeline.py --csv ../data/code-quality/metrics_snapshots.csv --outdir out`,
and its committed outputs match that invocation. The table fragments are pasted into `paper.tex`, not
`\input`, as for RQ3.

`script/berciu_baseline_comparison.py` produces the comparison with Berciu et al. in the Discussion.
It is the one Stage B script that needs the network: it downloads three files of their published
dataset from figshare on first run.

What RQ4 does not ship is the step before the snapshot table:

- **The raw scans.** The SonarQube workbooks (about 4.8 GB) and the clippy workbooks live outside
  this repository, in `gitevo-agents`. The merged table carries every metric the paper uses, so
  every RQ4 number reproduces without them. `data/code-quality/build_metrics_csv.py`, which built
  the table, cannot be rerun from repository contents alone.
- **The solo-authorship selection.** The 125 projects in the snapshot table are the ones that pass
  the solo-authorship rule (over 90% of commits by one cohort member, at least 50 commits). No
  committed script applies that rule, so the 125 is an input here, not a result. The paper no
  longer states the 125. The second filter, from 125 to 55 (at least 10k lines excluding HTML and
  CSS, at most 10% HTML and CSS), is in the pipeline.

The clippy re-run that corrects the code-smells count is Stage A: its scripts in
`data/code-quality/clippy-rerun/scripts/` need clones and Rust toolchains. Their output is shipped
in `data/code-quality/clippy_reports/`.


## Cost of the two open items

The awkward part of this package is `data/commits/`, 3,798 MB in 146,587 files. It is the largest
component by four orders of magnitude, and it is required in both stages. Stage B's
`git-statistics` notebook loads it first and keeps only commits with a cache entry
(`analysis = commits.loc[commits["cache_present"]]`), before the Git records are merged in, so
without it the RQ3 analysis is empty. Stage A writes it via `collect-individual-commits.py` and
audits it via `calculate-from-git.py --scope all`.

Without it the package is 848 MB in 1,735 files, which fits in a git repository. With it, the
package is 4.6 GB in 148,322 files, which does not fit comfortably in git, in Zenodo's web upload,
or in a single reviewer's patience for a clone.

Three ways out, none chosen yet:

1. **Zenodo tarball.** Git keeps everything else plus a download script and checksums. Reviewers who
   want to run RQ3, or the Stage A audit, fetch 3.8 GB once.
2. **Ship derivations, not raw cache.** `script/git-statistics/output/` already holds
   `git-diff-statistics.jsonl.gz` (14.5 MB) and `git-file-changes.csv.gz` (13.8 MB), which are what
   the notebook consumes after its first pass. A reviewer could reproduce every RQ3 number from
   28 MB and never touch the raw cache. This is the cheapest option but weakens the claim that the
   raw per-commit detail is published.
3. **Both**, with the tarball as the archival copy and the two gzipped derivations in git for
   convenience.

Note that option 2 needs one notebook change to work at all: the `cache_present` filter has to be
skipped when the Git records are preferred, otherwise the analysis frame is empty. That is a
one-line change to the notebook, and worth making regardless, because it makes the Git
recomputation a genuine alternative source rather than a patch on top of the cached one.

## Assembly procedure (when the channel is decided)

The manifest lists paths relative to the repository root, so assembly is a copy of the listed entries
into a clean directory, followed by four edits:

1. Replace `README.md` with a package-specific version. The current one is the dataset README and
   describes only `data/`; the package needs install and run instructions for all three toolchains,
   and a short "Stage B first" note so a reviewer does not start with the collection scripts.
2. Add `LICENSE` (MIT, as the README already claims) and `CITATION.cff`.
3. Add a top-level dependency manifest for the Python scripts. See gaps.
4. Drop the entries listed under "Excluded" in the manifest, all of which are working files, build
   products, or dead artifacts.

## Known gaps

Blocking, must be fixed before submission:

- **Fig. 10 is not the pipeline's output.** `paper/figures/growth_accounting.pdf` predates
  `rq5_pipeline.py` and was made by the notebook chain the pipeline replaces. It shows the same
  values as `script/out/figures/growth_accounting.pdf`, but with different styling and
  dimensions. Either copy the pipeline's figure into `paper/figures/` and recheck the page, or
  state in the package README that the shipped figure comes from the older chain.
- **No `LICENSE` file.** `README.md` says MIT; no file says MIT.
- **No `CITATION.cff` and no DOI.** Both replication URLs in the paper point at the GitHub repository
  only. `paper/review-checklist.md` item B3 records this.
- **No dependency manifest for the top-level scripts.** They import `keyring`, `requests`,
  `matplotlib`, `numpy`, and `pandas`, none of which is pinned anywhere. Only
  `script/git-statistics/pyproject.toml` and `script/github-sourcing/requirements.txt` exist.
- **`data/commits/` distribution channel.** See above.

Not blocking, but the package README has to state them:

- **RQ4 starts from the snapshot table.** The raw SonarQube scans and the solo-authorship selection
  are not shipped, see [RQ4](#rq4-code-quality-and-growth).
- **The Berciu comparison needs the network.** It downloads its baseline from figshare.
