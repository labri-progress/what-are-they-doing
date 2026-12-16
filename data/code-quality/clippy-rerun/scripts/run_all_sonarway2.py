#!/usr/bin/env python3
"""Run sonar-way-equivalent clippy on ALL RQ5 snapshot commits, project by project.

For every project in metrics_snapshots.csv (optionally --rust-only or --projects a,b):
  - resolve owner/repo -> GitHub URL (cached), clone into <clone-root>/<project>
  - for each snapshot commit (<date>_<sha7> in the xlsx report filename):
      checkout, skip if no root Cargo.toml, else run
      `cargo clippy --workspace --all-targets --no-deps --message-format=json`
      with the sonar-rust 'Sonar way' lint set (warn) + cognitive_complexity@15
  - map clippy lints -> Sonar rule keys (S####) via sonar-rust's own rules.json
  - write per-project CSVs whose columns mirror the xlsx 'Issues' sheet

Outputs under --out:
  <project>.issues.csv   one row per diagnostic (issue_key,file,rule,rule_source,severity,status,line,message,lint,snapshot_date,sha7)
  <project>.status.csv   one row per commit (snapshot_date,sha7,status,seconds,n_issues)
  summary.csv            per-project totals
  issues_by_rule.csv     rule x project counts (rule_source='rust' only)
  run.log                plain-text progress log (one line per commit)

Resume: commits already present in <project>.issues.csv/.status.csv are skipped.

Progress: two bars (overall projects, per-project commits) + run.log lines.

Example:
  PY=/Users/romainrobbes/projects/what-are-they-doing/gitevo-agents/Notebook/.venv/bin/python
  $PY run_all_sonarway.py --rust-only --jobs 2 \
      --clone-root /tmp/sonarway-clones --out /tmp/rq5-probe/all
"""
import argparse, csv, json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

BASE = "/Users/romainrobbes/projects/what-are-they-doing"
LINTS_FILE = "/tmp/sonar_way_lints.txt"
RULES_JSON = "/tmp/sonartest/jarx/org/sonar/l10n/rust/rules/clippy/rules.json"
RUST_RULES_DIR = "/tmp/sonartest/jarx/org/sonar/l10n/rust/rules/rust"

# ---------- sonar-way lint set, adjusted for clippy 1.90 ----------
def load_lints():
    lints = [l.strip() for l in open(LINTS_FILE) if l.strip()]
    lints = [l for l in lints if l != "clippy::misnamed_getter"]
    lints = ["clippy::invalid_null_arguments" if l == "clippy::invalid_null_ptr_usage" else l for l in lints]
    lints.append("clippy::cognitive_complexity")  # ~ native S3776
    return lints

LINTS = load_lints()
# --cap-lints warn neutralizes the project's own [lints] deny/forbid-attributed levels
# (clippy still reports everything, but at warn level and exit code 0);
# silence meta-noise about lints renamed/removed in newer clippy
CLIPPY_ARGS = ["--", "--cap-lints", "warn",
               "-A", "renamed_and_removed_lints", "-A", "unknown_lints"] + [f"-W{l}" for l in LINTS]

lint2rule = {e["lintId"]: e["ruleKey"] for e in json.load(open(RULES_JSON))}
lint2rule["clippy::cognitive_complexity"] = "S3776"
rule2sev = {}
for fn in os.listdir(RUST_RULES_DIR):
    if fn.startswith("S") and fn.endswith(".json"):
        d = json.load(open(os.path.join(RUST_RULES_DIR, fn)))
        rule2sev[d.get("sqKey", fn[:-5])] = d.get("defaultSeverity", "")

ISSUE_FIELDS = ["snapshot_date", "sha7", "issue_key", "file", "rule", "rule_source",
                "severity", "status", "line", "message", "lint"]
STATUS_FIELDS = ["snapshot_date", "sha7", "status", "seconds", "n_issues"]

# ---------- tiny two-line progress bar ----------
class Bars:
    def __init__(self):
        self.n_lines = 0
        self.enabled = sys.stdout.isatty()  # in nohup/piped output, stay quiet; run.log has the detail
    def _bar(self, done, total, width=28):
        f = int(width * done / max(total, 1))
        return f"[{'#'*f}{'-'*(width-f)}] {done}/{total}"
    def render(self, proj_line, commit_line):
        if not self.enabled:
            return
        prefix = "\x1b[2A" if self.n_lines else ""
        sys.stdout.write(f"{prefix}\r\x1b[K{proj_line}\n\x1b[K  {commit_line}\x1b[K")
        sys.stdout.flush()
        self.n_lines = 2
    def newline(self):
        if self.enabled:
            sys.stdout.write("\n")
            sys.stdout.flush()
        self.n_lines = 0

# ---------- git helpers ----------
def _write_json_atomic(path, obj):
    import threading
    tmp = path + f".tmp.{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)

def resolve_url(project, cache_path):
    cache = {}
    if os.path.exists(cache_path):
        try:
            cache = json.load(open(cache_path))
        except json.JSONDecodeError:
            cache = {}  # corrupted by a concurrent writer; rebuild
        if project in cache:
            return cache[project]
    # owner may contain dashes: try longest-prefix owners first
    parts = project.split("-")
    for i in range(len(parts) - 1, 0, -1):
        owner, repo = "-".join(parts[:i]), "-".join(parts[i:])
        url = f"https://github.com/{owner}/{repo}"
        r = subprocess.run(["git", "ls-remote", "--heads", url], capture_output=True, timeout=30)
        if r.returncode == 0:
            cache[project] = url
            _write_json_atomic(cache_path, cache)
            return url
    cache[project] = None
    _write_json_atomic(cache_path, cache)
    return None

def git(clone, *args, **kw):
    return subprocess.run(["git", "-C", clone] + list(args), capture_output=True, text=True, **kw)

URLMAP = {}  # project -> url, and "repo:<name>" -> project

def read_csv_safe(path):
    """read_csv that tolerates missing/empty (0-byte) files -> empty DataFrame."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype=str).fillna("")
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def try_fix_path_deps(stderr_text, clone_root, sdate, clone=None):
    """Sibling-repo path deps fail with one of:
         failed to read `<path>/Cargo.toml`      (path dep, manifest missing)
         Unable to update <path>                  (path dep, repo dir missing)
         no matching package named `x` / location searched: <path>   (path dep into crate dir)
       The dep may point AT the repo root (../asupersync) or INSIDE it
       (../frankensearch/crates/frankensearch-core). Clone the sibling repo at the
       REPO ROOT (first path component under clone_root), not at the dep path, so that
       sibling crate paths inside the repo also resolve. Repo name is matched against
       our project universe, with alias fallback (fsqlite -> frankensqlite,
       ftui -> frankentui, sqlmodel -> sqlmodel_rust: corpus project whose short name
       contains the missing name). Date-pin to the snapshot date."""
    fixed = False
    croot = os.path.realpath(clone_root)   # macOS: /tmp -> /private/tmp
    candidates = set()
    for m in re.finditer(r"failed to read [`']([^`']+?)/Cargo\.toml", stderr_text):
        candidates.add(m.group(1))
    for m in re.finditer(r"Unable to update ([^\s`']+)", stderr_text):
        candidates.add(m.group(1))
    for m in re.finditer(r"location searched: (\S+)", stderr_text):
        candidates.add(m.group(1))
    for raw in candidates:
        p = os.path.realpath(os.path.normpath(raw))
        if p.startswith("/dp/"):
            # author's local absolute path (e.g. /dp/frankensqlite/crates/fsqlite).
            # Map /dp/<repo>/... to <clone_root>/<repo>, clone it there (date-pinned;
            # if no commit predates the snapshot, use the repo's earliest commit), and
            # rewrite the absolute prefix in the checked-out manifests (the worktree is
            # disposable: reset --hard + clean before every commit).
            rest = p[len("/dp/"):]
            repo = rest.split(os.sep)[0]
            dest = os.path.join(croot, repo)
            proj = URLMAP.get("repo:" + repo)
            if not proj:
                matches = [q for q in URLMAP if not q.startswith("repo:")
                           for short in [URLMAP[q].rstrip("/").rsplit("/", 1)[-1]]
                           if repo in short or short in repo]
                proj = matches[0] if matches else None
            if not proj:
                for owner in sorted({u.split("github.com/")[1].split("/")[0] for u in URLMAP.values() if isinstance(u, str) and "github.com/" in u}):
                    url = f"https://github.com/{owner}/{repo}"
                    if subprocess.run(["git", "ls-remote", "--heads", url], capture_output=True, timeout=30).returncode == 0:
                        URLMAP["repo:" + repo] = "probe:" + url
                        URLMAP["probe:" + url] = url
                        proj = "probe:" + url
                        break
            if not proj:
                continue
            if not os.path.isdir(os.path.join(dest, ".git")):
                if os.path.exists(dest):
                    subprocess.run(["rm", "-rf", dest], check=False)
                r = subprocess.run(["git", "clone", "--quiet", URLMAP[proj], dest], capture_output=True, text=True, timeout=1800)
                if r.returncode != 0:
                    continue
            sha = subprocess.run(["git", "-C", dest, "rev-list", "-1", f"--before={sdate}T23:59:59", "HEAD"], capture_output=True, text=True).stdout.strip()
            if not sha:  # public history starts after the snapshot: use earliest commit
                roots = subprocess.run(["git", "-C", dest, "rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True).stdout.strip().splitlines()
                sha = roots[-1] if roots else ""
            if sha:
                subprocess.run(["git", "-C", dest, "checkout", "-q", sha], capture_output=True)
            if clone:
                n = 0
                r = subprocess.run(["git", "clone", "--quiet", URLMAP[proj], dest], capture_output=True, text=True, timeout=1800)

# ---------- per-project worker ----------
def run_project(project, snaps, clone_root, out, max_commits, log_lock, bars_lock, bars, proj_idx, proj_total, skip_existing=True):
    import pandas as pd
    xdir = os.path.join(args.xlsx_root, project)
    clone = os.path.join(clone_root, project)
    issues_csv = os.path.join(out, f"{project}.issues.csv")
    status_csv = os.path.join(out, f"{project}.status.csv")
    raw_dir = os.path.join(out, "raw", project)
    os.makedirs(raw_dir, exist_ok=True)

    done_shas = set()
    if skip_existing and os.path.exists(status_csv):
        done_shas = set(pd.read_csv(status_csv, dtype=str).sha7)

    # url + clone
    url = resolve_url(project, os.path.join(clone_root, "urls.json"))
    if url is None:
        return {"project": project, "clone_failed": 1}
    if not os.path.isdir(os.path.join(clone, ".git")):
        r = subprocess.run(["git", "clone", "--quiet", url, clone], capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            return {"project": project, "clone_failed": 1}
        if any(p.startswith(os.path.join(croot, proj) + os.sep) for proj in URLMAP if not proj.startswith("repo:")):
    todo = [(d, s, sh) for (d, s, sh) in snaps if sh not in done_shas]
    if max_commits:
        todo = todo[:max_commits]

    counts = {"project": project, "snapshots": len(snaps), "done": 0, "no_cargo_toml": 0,
              "ok": 0, "compile_error": 0, "denied_lints": 0, "cargo_failed": 0, "timeout": 0, "checkout_failed": 0, "unresolved": 0,
              "issues_rust": 0, "issues_clippy_unmapped": 0, "issues_rustc": 0,
              "issues_cargo_error": 0, "clone_failed": 0}
        proj = URLMAP.get("repo:" + first)
    if os.path.getsize(issues_csv) == 0:
        csv.DictWriter(iw, fieldnames=ISSUE_FIELDS).writeheader()
            matches = [q for q in URLMAP if not q.startswith("repo:")
                       for short in [URLMAP[q].rstrip("/").rsplit("/", 1)[-1]]
    if os.path.getsize(status_csv) == 0:
        csv.DictWriter(sw, fieldnames=STATUS_FIELDS).writeheader()
        if not proj or proj not in URLMAP:

            # which is not one of the 125 corpus projects)
            owners = sorted({u.split("github.com/")[1].split("/")[0] for u in URLMAP.values() if isinstance(u, str) and "github.com/" in u})
            bars.render(f"{bars._bar(proj_idx, proj_total, 28)} projects  {project}",
                        f"{bars._bar(i, len(todo), 34)} commits  {sdate} {sha7} ...")
        r = git(clone, "rev-parse", f"{sha7}^{{commit}}")
        if r.returncode != 0:
                    URLMAP["repo:" + first] = "probe:" + url
                    URLMAP["probe:" + url] = url
        full = r.stdout.strip()
        subprocess.run(["rm", "-f", os.path.join(clone, "clippy.toml")], check=False)
        git(clone, "reset", "--hard", "-q")  # drop cargo-induced Cargo.lock edits
        git(clone, "clean", "-fdq")          # drop our untracked clippy.toml files (root + subcrates)
        url = URLMAP[proj]
            counts["checkout_failed"] += 1
            continue
        # any Cargo.toml in the tree, not just at the root (e.g. rust/ascii-gen/Cargo.toml
        # in a mostly-Python project) — otherwise we silently skip Rust code Sonar scanned
        cts = [l for l in git(clone, "ls-tree", "-r", "--name-only", full).stdout.splitlines()
               if l.endswith("Cargo.toml") and "/target/" not in l and not l.startswith("target/")]
        if not cts:
            counts["no_cargo_toml"] += 1
            sw_w.writerow({"snapshot_date": sdate, "sha7": sha7, "status": "no_cargo_toml", "seconds": 0, "n_issues": 0})
            sw.flush()
            with log_lock:
                with open(os.path.join(out, "run.log"), "a") as lg:
                    lg.write(f"{time.strftime('%H:%M:%S')} {project} {sdate} {sha7} no_cargo_toml n=0 0s\n")
            continue
        cts = cts[:20]  # safety cap
        with open(os.path.join(clone, "clippy.toml"), "w") as f:
            f.write("cognitive-complexity-threshold = 15\n")
        t0 = time.time()
        rows, status = [], "ok"
        raw_out, raw_err = [], []
        env = dict(os.environ, PYO3_USE_ABI3_FORWARD_COMPATIBILITY="1")  # unblock pyo3-vs-new-python builds
        try:
            for ct in cts:
def pin_siblings(clone_root, sdate):
    """Re-pin every already-cloned sibling repo to the commit closest to sdate.
    Sibling clones are shared across projects (and parallel jobs), so without this a
    sibling may be checked out at another project's snapshot date (API drift / missing
    crates like asupersync/franken_decision)."""
    croot = os.path.realpath(clone_root)
    for key in list(URLMAP):
        if not key.startswith("repo:"):
            continue
        name = key[5:]
        dest = os.path.join(croot, name)
        if not os.path.isdir(os.path.join(dest, ".git")):
            continue
        sha = subprocess.run(["git", "-C", dest, "rev-list", "-1", f"--before={sdate}T23:59:59", "HEAD"],
                             capture_output=True, text=True).stdout.strip()
        if sha:
            cur = subprocess.run(["git", "-C", dest, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            if cur != sha:
                subprocess.run(["git", "-C", dest, "checkout", "-q", sha], capture_output=True)

def parse_clippy(stdout, clone, sdate, sha7):
    rows = []
    for line in stdout.splitlines():
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = m.get("message")
        if not msg or msg.get("level") not in ("warning", "error"):
            continue
        code = (msg.get("code") or {}).get("code") or ""
        spans = msg.get("spans") or [{}]
        span = next((s for s in spans if s.get("is_primary")), spans[0])
        fn = span.get("file_name", "")
        fn = fn.replace("/private", "", 1) if fn.startswith("/private") else fn
        f = os.path.relpath(fn, clone) if fn.startswith(clone) else fn
        lint = code if code.startswith("clippy::") else (f"rustc::{code}" if code else "")
        rule = lint2rule.get(lint, "")
        if rule:
            rsrc = "rust"
        elif lint.startswith("clippy::"):
            rsrc = "clippy-unmapped"
        elif lint:
            rsrc = "rustc"
        else:
            rsrc = "rustc-error"
        sev = rule2sev.get(rule, "") if rule else ("ERROR" if msg["level"] == "error" else "")
        rows.append({
            "snapshot_date": sdate, "sha7": sha7,
            "issue_key": f"{sha7}:{rule or lint}:{f}:{span.get('line_start','')}",
            "file": f, "rule": rule, "rule_source": rsrc, "severity": sev,
            "status": "OPEN", "line": span.get("line_start", ""),
            "message": msg.get("message", ""), "lint": lint,
        })
    return rows

# ---------- per-project worker ----------
def run_project(project, snaps, clone_root, out, max_commits, log_lock, bars_lock, bars, proj_idx, proj_total, skip_existing=True):
    import pandas as pd
    xdir = os.path.join(args.xlsx_root, project)
    clone = os.path.join(clone_root, project)
        if getattr(args, "redo_failed", False):
            failed_shas = set(st_df.loc[st_df.status != "ok", "sha7"])
            done_shas -= failed_shas
            if failed_shas and os.path.exists(issues_csv):
                # drop old (synthetic/partial) rows for failed shas so they are recomputed cleanly
                df = read_csv_safe(issues_csv)
                df = df[~df.sha7.isin(failed_shas)]
                df.to_csv(issues_csv, index=False)
                st_df = st_df[~st_df.sha7.isin(failed_shas)]
                st_df.to_csv(status_csv, index=False)

    # url + clone
    url = resolve_url(project, os.path.join(clone_root, "urls.json"))
    if url is None:
        return {"project": project, "clone_failed": 1}
    if not os.path.isdir(os.path.join(clone, ".git")):
                df = df[~df.sha7.isin(failed_shas)]
                df.to_csv(issues_csv, index=False)
                st_df = st_df[~st_df.sha7.isin(failed_shas)]
                st_df.to_csv(status_csv, index=False)

    # url + clone
    url = resolve_url(project, os.path.join(clone_root, "urls.json"))
                    if not try_fix_path_deps(p.stderr, args.clone_root, sdate):
        return {"project": project, "clone_failed": 1}
    if not os.path.isdir(os.path.join(clone, ".git")):
        r = subprocess.run(["git", "clone", "--quiet", url, clone], capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            return {"project": project, "clone_failed": 1}

    todo = [(d, s, sh) for (d, s, sh) in snaps if sh not in done_shas]
    if max_commits:
        todo = todo[:max_commits]

    counts = {"project": project, "snapshots": len(snaps), "done": 0, "no_cargo_toml": 0,
              "ok": 0, "compile_error": 0, "denied_lints": 0, "cargo_failed": 0, "timeout": 0, "checkout_failed": 0, "unresolved": 0,
              "issues_rust": 0, "issues_clippy_unmapped": 0, "issues_rustc": 0,
              "issues_cargo_error": 0, "clone_failed": 0}
    iw = open(issues_csv, "a", newline="")
    if os.path.getsize(issues_csv) == 0:
        csv.DictWriter(iw, fieldnames=ISSUE_FIELDS).writeheader()
    iw_w = csv.DictWriter(iw, fieldnames=ISSUE_FIELDS)
    sw = open(status_csv, "a", newline="")
    if os.path.getsize(status_csv) == 0:
        csv.DictWriter(sw, fieldnames=STATUS_FIELDS).writeheader()
    sw_w = csv.DictWriter(sw, fieldnames=STATUS_FIELDS)

    for i, (date, sdate, sha7) in enumerate(todo):
        with bars_lock:
            bars.render(f"{bars._bar(proj_idx, proj_total, 28)} projects  {project}",
                        f"{bars._bar(i, len(todo), 34)} commits  {sdate} {sha7} ...")
        r = git(clone, "rev-parse", f"{sha7}^{{commit}}")
        if r.returncode != 0:
            counts["unresolved"] += 1
            continue
        full = r.stdout.strip()
        subprocess.run(["rm", "-f", os.path.join(clone, "clippy.toml")], check=False)
        git(clone, "reset", "--hard", "-q")  # drop cargo-induced Cargo.lock edits
        git(clone, "clean", "-fdq")          # drop our untracked clippy.toml files (root + subcrates)
        if git(clone, "checkout", "-q", full).returncode != 0:
            sw.flush()
            with log_lock:
                with open(os.path.join(out, "run.log"), "a") as lg:
                    lg.write(f"{time.strftime('%H:%M:%S')} {project} {sdate} {sha7} no_cargo_toml n=0 0s\n")
            continue
        cts = cts[:20]  # safety cap
        with open(os.path.join(clone, "clippy.toml"), "w") as f:
            f.write("cognitive-complexity-threshold = 15\n")
        t0 = time.time()
        env = dict(os.environ, PYO3_USE_ABI3_FORWARD_COMPATIBILITY="1")  # unblock pyo3-vs-new-python builds
        retry_note = ""

        def attempt(tc, target):
            """One full pass over all manifests with a given toolchain+target."""
            rows, status = [], "ok"
            raw_out, raw_err = [], []
            env2 = env
            if target == "x86_64-unknown-linux-gnu" and os.path.exists("/tmp/zig/x86_64-linux-gnu-cc"):
                # zig cc as cross C compiler so C deps (ring, tree-sitter, ...) build
                # for the linux target too; wrapper translates the rust triple for zig
                env2 = dict(env,
                            CC_x86_64_unknown_linux_gnu="/tmp/zig/x86_64-linux-gnu-cc",
                            CXX_x86_64_unknown_linux_gnu="/tmp/zig/x86_64-linux-gnu-c++",
                            CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="/tmp/zig/x86_64-linux-gnu-cc")
            for ct in cts:
                # clippy.toml next to the manifest too (config discovery varies by clippy version)
                cdir = os.path.dirname(os.path.join(clone, ct))
                with open(os.path.join(cdir, "clippy.toml"), "w") as f:
                    f.write("cognitive-complexity-threshold = 15\n")
                cmd0 = ["cargo"] + ([f"+{tc}"] if tc else []) + ["clippy", "--manifest-path", ct]
                if target:
                    cmd0 += ["--target", target]
                cmd0 += ["--all-targets", "--no-deps", "--keep-going", "--message-format=json"] + CLIPPY_ARGS
                def run_clippy():
                    return subprocess.run(cmd0, cwd=clone, capture_output=True, text=True, timeout=900, env=env2)
                p = run_clippy()
                # sibling path-deps surface one at a time; clone each missing one (at the
                # repo root) and retry until clean or no progress
                for _attempt in range(10):
                    if p.returncode == 0:
                        break
                    if not try_fix_path_deps(p.stderr, args.clone_root, sdate, clone):
                        break
                    p = run_clippy()
                raw_out.append(p.stdout)
                raw_err.append(p.stderr)
                new_rows = parse_clippy(p.stdout, clone, sdate, sha7)
                rows += new_rows
                if p.returncode != 0:
                    hard = any(r["rule_source"] == "rustc-error" or r["lint"].startswith("rustc::E") for r in new_rows)
                    status = "compile_error" if hard else "denied_lints"
            if status != "ok" and not rows:
                # cargo failed before rustc emitted any JSON diagnostic (unresolvable git
                # dep, missing path-dep, lock error, ...): record the stderr reason as a
                # synthetic row so the gap is visible; relabel the status honestly
                tail = [l for l in "\n".join(raw_err).splitlines() if l.strip()]
                msg = tail[-1][:500] if tail else "cargo failed with no output"
                rows = [{"snapshot_date": sdate, "sha7": sha7,
                         "issue_key": f"{sha7}:cargo-error::",
                         "file": "", "rule": "", "rule_source": "cargo-error",
                         "severity": "ERROR", "status": "OPEN", "line": "",
                         "message": msg, "lint": ""}]
                status = "cargo_failed"
            return rows, status, raw_out, raw_err

        try:
            rows, status, raw_out, raw_err = attempt(None, None)
            if not args.no_retry and status in ("compile_error", "denied_lints", "cargo_failed"):
                # retry matrix: newer stable (MSRV), era nightly + linux cross-target
                # (x86_64/linux-only code on arm64-macOS), and both combined
                def mapped(rs): return sum(1 for r in rs if r["rule_source"] == "rust")
                best = (mapped(rows), len(rows))
                for tc, tg in [("1.99.1", None),
                               ("nightly-2026-04-28", "x86_64-unknown-linux-gnu"),
                               ("1.99.1", "x86_64-unknown-linux-gnu")]:
                    r2, s2, ro2, re2 = attempt(tc, tg)
                    if (mapped(r2), len(r2)) > best:
                        rows, status, raw_out, raw_err = r2, s2, ro2, re2
                        best = (mapped(r2), len(r2))
                        retry_note = f" [retry {tc}+{tg or 'host'} -> {s2}]"
                    if status == "ok" and mapped(rows) > 0:
                        break
            open(os.path.join(raw_dir, f"{sdate}_{sha7}.json"), "w").write("\n".join(raw_out))
            open(os.path.join(raw_dir, f"{sdate}_{sha7}.stderr"), "w").write("\n".join(raw_err))
        except subprocess.TimeoutExpired:
            status = "timeout"
            rows, raw_out, raw_err = [], [], []
        dur = time.time() - t0
        for row in rows:
            iw_w.writerow(row)
            rs = row["rule_source"]
            key = {"rust": "issues_rust", "clippy-unmapped": "issues_clippy_unmapped",
                   "cargo-error": "issues_cargo_error"}.get(rs, "issues_rustc")
            counts[key] = counts.get(key, 0) + 1
        iw.flush()
        sw_w.writerow({"snapshot_date": sdate, "sha7": sha7, "status": status, "seconds": round(dur), "n_issues": len(rows)})
        sw.flush()
        if status in ("ok", "compile_error", "denied_lints", "cargo_failed", "timeout"):
            counts[status] += 1
        counts["done"] += 1
        with log_lock:
            with open(os.path.join(out, "run.log"), "a") as lg:
                lg.write(f"{time.strftime('%H:%M:%S')} {project} {sdate} {sha7} {status} n={len(rows)} {dur:.0f}s{retry_note}\n")
        with bars_lock:
            bars.render(f"{bars._bar(proj_idx, proj_total, 28)} projects  {project}",
                        f"{bars._bar(i+1, len(todo), 34)} commits  {sdate} {sha7} -> {len(rows)} issues, {status}, {dur:.0f}s")
    iw.close()
    sw.close()
    if getattr(args, "clean_target", False):
        subprocess.run(["cargo", "clean"], cwd=clone, capture_output=True)
    return counts

# ---------- main ----------
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--metrics", default=f"{BASE}/gitevo-agents/Notebook/metrics_snapshots.csv")
    ap.add_argument("--xlsx-root", default=f"{BASE}/xlsx-reports")
    ap.add_argument("--clone-root", default="/tmp/sonarway-clones")
    ap.add_argument("--out", default="/tmp/rq5-probe/all")
    ap.add_argument("--projects", default="", help="comma-separated subset")
    ap.add_argument("--rust-only", action="store_true", help="only projects whose last snapshot is rust-dominant")
 MISSING 
 MISSING 
 MISSING 
 MISSING 
    ap.add_argument("--no-retry", action="store_true", help="disable the toolchain/target retry matrix on failed commits")
    ap.add_argument("--redo-failed", action="store_true", help="re-run commits whose previous status was not ok (with the retry matrix)")
    ap.add_argument("--clone-root", default="/tmp/sonarway-clones")
    ap.add_argument("--out", default="/tmp/rq5-probe/all")
    ap.add_argument("--projects", default="", help="comma-separated subset")
    ap.add_argument("--rust-only", action="store_true", help="only projects whose last snapshot is rust-dominant")
    ap.add_argument("--max-commits", type=int, default=0, help="per project, for smoke tests")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--clean-target", action="store_true", help="cargo clean each clone after its project finishes (reclaims disk)")
    ap.add_argument("--no-retry", action="store_true", help="disable the toolchain/target retry matrix on failed commits")
    ap.add_argument("--redo-failed", action="store_true", help="re-run commits whose previous status was not ok (with the retry matrix)")
    ap.add_argument("--keep-order", action="store_true", help="process --projects in the given order instead of alphabetical")
    args = ap.parse_args()

    import pandas as pd
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.clone_root, exist_ok=True)
    ms = pd.read_csv(args.metrics, usecols=["project", "date", "report_file", "dominant_language"])
    ms_all = pd.read_csv(args.metrics, usecols=["project"])
    if args.rust_only:
        last = ms.sort_values("date").groupby("project").tail(1)
        keep = set(last[last.dominant_language.str.lower() == "rust"].project)
        ms = ms[ms.project.isin(keep)]
    projs = sorted(ms.project.unique())
    if args.projects:
        want = args.projects.split(",")
        wset = set(want)
        projs = [p for p in projs if p in wset]
        if args.keep_order:
            projs = [p for p in want if p in wset]  # process in the given order (queue control)

    snaps_by_proj = {}
    for p in projs:
        sub = ms[ms.project == p]
        lst = []
        for _, r in sub.iterrows():
            m = re.match(r".*_(\d{4}-\d{2}-\d{2})_([0-9a-f]{7})_analyse\.xlsx$", r.report_file)
            if m:
                lst.append((r.date, m.group(1), m.group(2)))
        snaps_by_proj[p] = sorted(lst)
    total_commits = sum(len(v) for v in snaps_by_proj.values())
    print(f"{len(projs)} projects, {total_commits} snapshot commits", flush=True)
    print(f"out={args.out} clones={args.clone_root} jobs={args.jobs}", flush=True)

    # resolve URLs for ALL projects in the dataset (cached), not just the selected ones:
    # path-deps often point at sibling repos outside the selected subset (e.g. asupersync)
    all_projs = sorted(ms_all.project.unique())
    for p in all_projs:
        u = resolve_url(p, os.path.join(args.clone_root, "urls.json"))
        if u:
            URLMAP[p] = u
            URLMAP["repo:" + u.rstrip("/").rsplit("/", 1)[-1]] = p
    print(f"resolved {len([k for k in URLMAP if not k.startswith('repo:')])} repo URLs", flush=True)

    import threading
 MISSING 
 MISSING 
 MISSING 
 MISSING 
....
    pd.DataFrame(results).to_csv(os.path.join(args.out, "summary.csv"), index=False)
    # per-rule totals for rust-mapped issues
    allrows = []
    for p in projs:
        f = os.path.join(args.out, f"{p}.issues.csv")
        if os.path.exists(f):
            d = read_csv_safe(f)
            r = d[d.rule_source == "rust"]
            if len(r):
                allrows.append(r.assign(project=p))
    if allrows:
        pd.concat(allrows).groupby(["project", "rule"]).size().rename("n").reset_index().to_csv(
            os.path.join(args.out, "issues_by_rule.csv"), index=False)
    print("ALL DONE ->", os.path.join(args.out, "summary.csv"), flush=True)

