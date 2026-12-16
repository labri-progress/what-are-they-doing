# Recovered: "sonar-way clippy" sweep over Rust snapshot commits

Reconstructed from Vibe session logs (`~/.vibe/logs/session/unified/7c4cbfb0-8467-1cd5-64c3-1500cf363d07`,
titled "RQ4 code quality sources", Nov 23–26 2026, working dir `what-are-they-doing`).
See "Recovery provenance" at the bottom for how this was rebuilt and what is approximate.

## Why we were doing this

The paper's RQ5 compares SonarQube issue densities against agent activity. Sonar's Rust analyzer
(plugin `sonar-rust`, `SonarSource/sonar-rust` / `SonarCommunity/sonar-rust`) **runs clippy under the
hood** with an explicit lint list and maps lint IDs to Sonar rule keys (S3776, S7089, …). A reviewer
question forced the check: *is clippy actually running on the Rust projects in our corpus, and does the
clippy data match what the Sonar xlsx reports show?* Sonar parses with tree-sitter, so it reports issues
(e.g. S3776 cognitive complexity) even on code that does not compile — clippy cannot. We wanted to
quantify that gap on our own corpus: the 55-project corpus from `metrics_snapshots.csv`
(filter: last-snapshot `ncloc_excl_html_css >= 10_000`, `html_css_pct <= 10`, ≥30 days of history),
of which **35 projects contain Rust** (30 rust-dominant; ~5.84M rust ncloc total).

## Approach

For each project, take the snapshot commits already recorded in `metrics_snapshots.csv`
(`report_file` = `<project>_<date>_<sha7>_analyse.xlsx` — the same commits Sonar scanned), clone the
GitHub repo, `git checkout` the date-pinned SHA, and run clippy exactly "the sonar way":

```
cargo +<toolchain> clippy --manifest-path <Cargo.toml> --all-targets --no-deps --keep-going \
  --message-format=json -- --cap-lints warn -A renamed_and_removed_lints -A unknown_lints \
  -W <77 sonar-way lints> -W clippy::cognitive_complexity
```

- Lint set: the **77 "sonar way" lints** derived from the plugin jar (unpacked to
  `/tmp/sonartest/jarx`), where `org/sonar/l10n/rust/rules/clippy/rules.json` maps **87 clippy lints →
  Sonar rule keys** (`metadata.json` lists 815 lints known to rust 1.97.1 clippy). One rename was
  adjusted for clippy 1.90 (`invalid_null_ptr_usage` → `invalid_null_arguments`).
- `--cap-lints warn` neutralizes the projects' own `deny`/`forbid` lint levels so clippy exits 0 and
  still emits everything (this is how we distinguish `ok` from `denied_lints`).
- Env `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1` for pyo3-based projects; 900 s timeout per run;
  `clippy.toml` (e.g. `cognitive-complexity-threshold = 15`) written at the clone root.
- Raw JSON diagnostics → `raw/<project>/<date>_<sha7>.json` (+`.stderr`); parsed rows →
  `<project>.issues.csv` (rule-mapped via rules.json: `rule_source` = rust | clippy-unmapped | rustc |
  cargo-error); one status row per commit → `<project>.status.csv` (`ok`, `compile_error`,
  `cargo_failed`, `denied_lints`, `no_cargo_toml`, `timeout`, …); `run.log` one line per commit.
- **Retry matrix**: host attempt (arm64 macOS, respects `rust-toolchain.toml`), then one retry with
  `+1.99.1` or `+nightly-2026-04-28` and target `+x86_64-unknown-linux-gnu`, gated on non-ok statuses
  (`run_all_sonarway2.py:447`). `cargo +tc` overrides the repo-pinned toolchain.
- **Sibling path-deps** (`asupersync`, `rich_rust`, `toon_rust`, `frankensearch-core`, …) are not in the
  35; `resolve_url` builds `urls.json` for all **125 corpus projects** via `git ls-remote` (no cloning),
  and `try_fix_path_deps` / `pin_siblings` clone + date-pin the needed siblings on demand.

Launch command (main sweep):

```
nohup $PY /tmp/rq5-probe/run_all_sonarway2.py --projects "$(cat projects_reordered.txt)" \
  --keep-order --jobs 4 --clean-target --redo-failed \
  --clone-root /tmp/sonarway-clones --out /tmp/rq5-probe/rust55 >> /tmp/rq5-probe/rust55.log 2>&1 &
```

($PY = `gitevo-agents/Notebook/.venv/bin/python`; clones in `/tmp/sonarway-clones`, probe clones in
`/tmp/rq5-probe/probe-clones`.)

## Projects

- `projects_rust55.txt` — the 35 Rust-containing corpus projects (34 `github.com/Dicklesworthstone/*`
  + `ruvnet/agentic-flow`), comma-joined as generated.
- `projects_probe15.txt` — the 15 projects with zero data when the sweep crashed (610 commits behind
  frankensqlite in the queue), probed separately with 4 snapshots each (60 total).

## Results snapshot (from the logs)

Main sweep at crash time (35 projects, 1584 commits in corpus, 974 done):
`583 ok, 177 compile_error, 186 cargo_failed, 11 denied_lints, 17 no_cargo_toml; 622,933 issue rows`.
Worst: frankenlibc 61/74 compile_error; mcp_agent_mail_rust 80/80 denied_lints; franken_whisper 24/24
denied; frankensearch 48/50 denied. Best large: meta_skill 200,815 issues, beads_rust 71,424.

Probe of the 15 uncovered projects (60 snapshots): **22 ok, 29 compile_error, 4 cargo_failed,
4 denied_lints, 1 no_cargo_toml; 12,231 issue rows**, of which 6,540 rust-mapped — dominated by
S3776 ×5,991, then S2193 ×275, S6164 ×190, and S7089 ×5 (the rule seen once in the xlsx) — confirming
the Sonar rule profile is really clippy underneath. Key finding: **compile_error/denied_lints commits
still yield rich partial lint data**; only cargo_failed/no_cargo_toml yield none.

## Changes made over time (as seen in the logged edits)

1. `run_all_sonarway.py` (v1) → copied to `run_all_sonarway2.py` (v2), then patched.
2. Added `--keep-going` so other workspace crates still get linted when one fails.
3. Crash fix: `pandas.errors.EmptyDataError` on 0-byte `status.csv` at line 318 → added
   `read_csv_safe()` (missing/0-byte → empty DataFrame) at all 3 read sites (318, 325, 571);
   deleted the 8 zero-byte CSVs.
4. `--redo-failed` / resume support: drop stale rows for non-ok SHAs, skip done SHAs.
5. `try_fix_path_deps` hardening: guard empty `rev-list --max-parents=0` (IndexError when a sibling
   clone failed, line ~187); `pin_siblings()` for workspace-level path deps.
6. Retry gate at line 447 (`compile_error`/`denied_lints`/`cargo_failed` → retry with newer toolchain +
   linux target); lint rename adjusted for clippy 1.90.
7. Separate probe (`probe15.py`) with resume (skip pairs already in `probe.log`) for the 15 uncovered
   projects; user killed and resumed it mid-run (21 → 60 snapshots).

## Open difficulties (what was not working)

- **Inherent**: on `compile_error`, rustc aborts the failing crate and clippy never lints it — only
  error diagnostics are emitted; lint data for that crate is missing vs Sonar's parser-based S3776.
  `--keep-going` only helps other workspace members.
- **Toolchain pinning**: many repos pin `nightly-2026-02-13` in `rust-toolchain.toml`, which had **no
  clippy component installed** → 37 commits `cargo_failed` ("clippy not installed") until the
  `+1.99.1`/`+nightly-2026-04-28` overrides were used.
- **`cargo_failed` causes**: missing sibling path-deps (`frankensearch-core` ×30, `asupersync`),
  `no matching package named 'toon_rust' found` (git dep gone / rev mismatch), broken bench manifests,
  lockfile version issues, network hiccups.
- **`denied_lints`**: projects with `#![deny(warnings)]` / strict lints tables (mcp_agent_mail_rust
  80/80, frankensearch 48, franken_whisper 24).
- **`no_cargo_toml`**: commits before the project had a root Cargo.toml (jeffreysprompts.com ×15).
- **Operational**: the sweep process died at 13:02:43 (EmptyDataError); `/tmp/sonarway-clones` was
  found wiped empty mid-session; big clones + long compiles (frankensqlite 1182 s vs 900 s timeout)
  made runs slow; several one-off bugs (SHA extraction passing dates to the GitHub trees API, zsh not
  word-splitting `$spec`, frankensearch/frankentui lacking a root `Cargo.lock`).

## Setup on the original machine (arm64 macOS) — what was installed

Host: Apple Silicon macOS, rustup default toolchain **1.90.0-aarch64-apple-darwin** (active).

- **rustup toolchains installed** (`rustup toolchain list`): `stable`, `nightly`,
  `nightly-2026-02-13`, `nightly-2026-02-19`, `nightly-2026-02-20`, `nightly-2026-04-28`,
  `1.90.0` (default), `1.99.1` — all `-aarch64-apple-darwin`. The 2026-02-* nightlies exist
  *because repos pin them* in `rust-toolchain.toml`.
- **Components**: `clippy` initially missing on the pinned `nightly-2026-02-13` → 37
  `cargo_failed` ("'cargo-clippy' not installed"); fixed with
  `rustup component add clippy --toolchain nightly-2026-02-13-aarch64-apple-darwin`
  (verified `clippy 0.1.95`), then added to the other pinned nightlies as well;
  `clippy` + `rust-src` on `1.99.1` and `nightly-2026-04-28`. (In the hyperast session the
  repo-pinned 1.90.0 was provisioned with `clippy`, `rust-src` and the `wasm32-unknown-unknown`
  target.)
- **Cross targets**: `rustup target add x86_64-unknown-linux-gnu` for the 1.90.0 default,
  `1.99.1` and `nightly-2026-04-28` — this is what makes the retry matrix work without a linker
  (`cargo clippy --target` only needs to *check*). Other targets discussed but not needed:
  `x86_64-pc-windows-gnu`, `*-musl`, `aarch64-unknown-linux-musl`, `x86_64-apple-darwin`.
  Crates with C code in build scripts (e.g. bundled sqlite in frankensqlite) would additionally
  need a cross C compiler — `zig cc` / `o64-clang` / osxcross were considered
  (`brew install zig`), Docker was *not* available on the machine.
- **Homebrew**: `cmake` (needed by vendored libgit2 when compiling hyperast itself), also
  `trunk`, `cmake-docs`. Java: tried running `sonarlint-cli` standalone — needs Java 17 +
  `--add-opens java.base/java.lang=ALL-UNNAMED` (`brew install --cask temurin@17` considered);
  blocked anyway because sonar-rust 1.0.4–1.8.1 is "not compatible with SonarLint". The full
  SonarQube server path (880 MB `sonarqube.zip`) was downloaded to `/tmp/sonartest/` but not used —
  we only needed the plugin jar's `rules.json`, not a running Sonar.
- **Python**: the sweep ran with `gitevo-agents/Notebook/.venv/bin/python` (Python 3.12,
  `pandas` + `openpyxl` already present) — the EmptyDataError traceback comes from that venv.
- **GitHub access**: `gh` CLI authenticated (`gh auth status`), used for API tree/blob fetches
  and `git ls-remote` URL resolution; plain `git clone` for the repos.

## How this changes on a Linux machine

The setup list above is macOS/arm64-specific, and several choices would be different on Linux:

- **No cross-target needed**: the `+x86_64-unknown-linux-gnu` retry exists only because the host is
  arm64 macOS. On x86_64 Linux the retry target is native; expect fewer `ok`-via-retry flips and
  somewhat faster compiles (no cross-std download). On aarch64 Linux, add `aarch64-unknown-linux-gnu`.
- **Toolchain pinning still bites**: `rust-toolchain.toml` pins (e.g. nightly-2026-02-13) are honored
  the same way; keep the `cargo +<tc>` overrides, and `rustup component add clippy` per toolchain used.
  Stable Linux installs usually ship clippy out of the box, so the "clippy not installed" class of
  `cargo_failed` largely disappears — but install the component for every *pinned* toolchain you
  expect to hit, same as here.
- **Install manager**: everything above came from `brew` on macOS (cmake, zig if needed,
  temurin@17 for the sonarlint-cli experiment); on Linux use `apt`/`dnf` equivalents
  (`cmake`, `zig`, `openjdk-17-jre`) or a rustup-managed toolchain. Docker is usually available on
  a Linux box, which would replace the `zig cc` / `o64-clang` cross-C-compiler workaround for
  crates with C build scripts (none of the 60 probed snapshots actually needed it — pure-Rust deps
  checked fine with just the target installed).
- **Platform-specific deps invert the failure direction**: crates needing Apple frameworks
  (`objc`, `core-foundation`, `Security.framework`) that build on macOS will now fail on Linux —
  new `compile_error`/`cargo_failed` sources to expect (vendored `libgit2` needs `cmake` — apt, not
  homebrew; pyo3 still wants `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1`).
- **Filesystem differences**: `/tmp` is not symlinked to `/private/tmp` — the `realpath` handling in
  `try_fix_path_deps` (line 143 comment) becomes a no-op; APFS case-insensitivity disappears, so
  case-mismatched path deps that silently worked on macOS may break on ext4.
- **Shell/tooling**: `sed -i ''` is macOS syntax — on Linux use `sed -i` (the two logged `sed -i`
  patches and any rerun of the check scripts need this); zsh word-splitting quirks disappear under
  bash; `nohup … &` and `ps` output formats differ slightly.
- **Paths**: `BASE`, venv path, `/tmp/rq5-probe`, `/tmp/sonarway-clones` are all macOS-specific;
  re-point them. Concurrency (`--jobs 4`) and timeouts behave the same; disk is usually faster than
  the mac's, so the 900 s timeout will bite less often.
- **What stays the same**: the sonar-way lint list, rules.json mapping, status taxonomy, retry gate,
  path-dep auto-cloning, and the compile_error partial-data limitation are all platform-independent.

## Recovery provenance & caveats

- Source: session `7c4cbfb0-…` chunks (`chunks/*.json`, `tool-results/*.json`). Only 3 sessions mention
  these scripts; the original creation events were compacted away, but line-numbered
  `sed -n 'A,Bp'` / `grep -n` dumps plus `edit` (old/new) and `write_file` (full content) calls cover
  the files.
- `scripts/run_all_sonarway.py`: 403/403 lines recovered (line 59 was a blank line), **parses cleanly**.
  `scripts/run_all_sonarway2.py`: all 592 lines have content, but ~lines 195–246 are a mis-splice:
  the line map merged v1-numbered `run_project` lines with v2-numbered `resolve_url` fragments
  (the `read_csv_safe` insertion shifted v2's line numbers vs the v1 copy it was seeded from).
  The correct v2 `run_project` body is in the logged `sed -n '310,335p'/'336,380p'/'380,500p'` dumps
  (v2 numbering) and the `resolve_url` body in the `grep -n URLMAP` dump — repair by splicing those.
  The 11 helper scripts are byte-exact from `write_file` and all parse.
- Caveats: two `sed -i` one-line patches on v1 and one edit whose anchor didn't match are applied
  only if a later dump included them; truncated tool results were skipped; `run_sonarway_clippy.py`,
  `lints_by_date.py` and the `rust55/` CSV/JSON data itself were not dumped in full and are **not**
  recovered (the data dir under `/tmp/rq5-probe/rust55` was wiped; only quoted summaries survive in
  the logs).
- Raw extracts kept during recovery: `/tmp/vibe-extract/` (full text `7c4cbfb0.txt`, ordered event
  stream `events_ordered.json`, reconstructed files in `recovered/`).
