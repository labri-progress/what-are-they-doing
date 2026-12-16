#!/usr/bin/env python3
"""Probe: compile a handful of snapshots for each of the 15 projects with no data yet,
using the same sonar-way clippy invocation as the main sweep. Writes to /tmp/rq5-probe/probe15."""
import csv, json, os, re, subprocess, sys, time, threading
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, "/tmp/rq5-probe")
import run_all_sonarway2 as R  # reuse parse_clippy, CLIPPY_ARGS, try_fix_path_deps, pin_siblings, resolve_url, git

BASE = "/Users/romainrobbes/projects/what-are-they-doing"
METRICS = f"{BASE}/gitevo-agents/Notebook/metrics_snapshots.csv"
CLONE_ROOT = "/tmp/rq5-probe/probe-clones"
OUT = "/tmp/rq5-probe/probe15"
N_PER_PROJ = 4
JOBS = 4

PROJECTS = ["Dicklesworthstone-franken_networkx", "Dicklesworthstone-frankenfs",
            "Dicklesworthstone-frankenjax", "Dicklesworthstone-frankenscipy",
            "Dicklesworthstone-opentui_rust", "Dicklesworthstone-pi_agent_rust",
            "Dicklesworthstone-rano", "Dicklesworthstone-remote_compilation_helper",
            "Dicklesworthstone-rich_rust", "Dicklesworthstone-rust_proxy",
            "Dicklesworthstone-rust_scriptbots", "Dicklesworthstone-sqlmodel_rust",
            "Dicklesworthstone-ultrasearch", "Dicklesworthstone-vibe_cockpit",
            "ruvnet-agentic-flow"]

os.makedirs(CLONE_ROOT, exist_ok=True)
os.makedirs(OUT, exist_ok=True)
log_lock = threading.Lock()

def log(msg):
    with log_lock:
        with open(os.path.join(OUT, "probe.log"), "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    print(msg, flush=True)

# --- snapshots per project ---
snaps_by_proj = {}
all_projs = set()
with open(METRICS) as f:
    for r in csv.DictReader(f):
        all_projs.add(r["project"])
        m = re.match(r".*_(\d{4}-\d{2}-\d{2})_([0-9a-f]{7})_analyse\.xlsx$", r["report_file"])
        if m and r["project"] in PROJECTS:
            snaps_by_proj.setdefault(r["project"], []).append((r["date"], m.group(1), m.group(2)))

# --- resolve URLs for all corpus projects (parallel ls-remote), fill R.URLMAP ---
urlcache = os.path.join(CLONE_ROOT, "urls.json")
def _res(p):
    return p, R.resolve_url(p, urlcache)
with ThreadPoolExecutor(8) as ex:
    for p, u in ex.map(_res, sorted(all_projs)):
        if u:
            R.URLMAP[p] = u
            R.URLMAP["repo:" + u.rstrip("/").rsplit("/", 1)[-1]] = p
log(f"resolved {len([k for k in R.URLMAP if not k.startswith('repo:')])} urls")

def attempt(clone, cts, sdate, sha7, tc, target):
    rows, status = [], "ok"
    raw_out, raw_err = [], []
    env = dict(os.environ, PYO3_USE_ABI3_FORWARD_COMPATIBILITY="1")
    if target == "x86_64-unknown-linux-gnu" and os.path.exists("/tmp/zig/x86_64-linux-gnu-cc"):
        env = dict(env,
                   CC_x86_64_unknown_linux_gnu="/tmp/zig/x86_64-linux-gnu-cc",
                   CXX_x86_64_unknown_linux_gnu="/tmp/zig/x86_64-linux-gnu-c++",
                   CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="/tmp/zig/x86_64-linux-gnu-cc")
    for ct in cts:
        cdir = os.path.dirname(os.path.join(clone, ct))
        with open(os.path.join(cdir, "clippy.toml"), "w") as f:
            f.write("cognitive-complexity-threshold = 15\n")
        cmd0 = ["cargo"] + ([f"+{tc}"] if tc else []) + ["clippy", "--manifest-path", ct]
        if target:
            cmd0 += ["--target", target]
        cmd0 += ["--all-targets", "--no-deps", "--keep-going", "--message-format=json"] + R.CLIPPY_ARGS
        def run_clippy():
            return subprocess.run(cmd0, cwd=clone, capture_output=True, text=True, timeout=900, env=env)
        p = run_clippy()
        for _ in range(10):
            if p.returncode == 0:
                break
            if not R.try_fix_path_deps(p.stderr, CLONE_ROOT, sdate, clone):
                break
            p = run_clippy()
        raw_out.append(p.stdout)
        raw_err.append(p.stderr)
        rows += R.parse_clippy(p.stdout, clone, sdate, sha7)
        if p.returncode != 0:
            hard = any(r["rule_source"] == "rustc-error" or r["lint"].startswith("rustc::E") for r in rows)
            status = "compile_error" if hard else "denied_lints"
    if status != "ok" and not rows:
        tail = [l for l in "\n".join(raw_err).splitlines() if l.strip()]
        msg = tail[-1][:500] if tail else "cargo failed with no output"
        rows = [{"snapshot_date": sdate, "sha7": sha7, "issue_key": f"{sha7}:cargo-error::",
                 "file": "", "rule": "", "rule_source": "cargo-error", "severity": "ERROR",
                 "status": "OPEN", "line": "", "message": msg, "lint": ""}]
        status = "cargo_failed"
    return rows, status, raw_out, raw_err

def probe_project(project):
    snaps = sorted(snaps_by_proj.get(project, []))
    if not snaps:
        log(f"{project} NO SNAPSHOTS")
        return
    n = len(snaps)
    idx = sorted({0, n // 3, 2 * n // 3, n - 1})[:N_PER_PROJ]
    todo = [snaps[i] for i in idx]
    clone = os.path.join(CLONE_ROOT, project)
    url = R.resolve_url(project, os.path.join(CLONE_ROOT, "urls.json"))
    if not url:
        log(f"{project} NO URL")
        return
    if not os.path.isdir(os.path.join(clone, ".git")):
        log(f"{project} cloning {url}")
        r = subprocess.run(["git", "clone", "--quiet", url, clone], capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            log(f"{project} CLONE_FAILED {r.stderr[-200:]}")
            return
    iw = open(os.path.join(OUT, f"{project}.issues.csv"), "a", newline="")
    if os.path.getsize(iw.name) == 0:
        csv.DictWriter(iw, fieldnames=R.ISSUE_FIELDS).writeheader()
    iw_w = csv.DictWriter(iw, fieldnames=R.ISSUE_FIELDS)
    raw_dir = os.path.join(OUT, "raw", project)
    os.makedirs(raw_dir, exist_ok=True)
    for (date, sdate, sha7) in todo:
        t0 = time.time()
        r = R.git(clone, "rev-parse", f"{sha7}^{{commit}}")
        if r.returncode != 0:
            log(f"{project} {sdate} {sha7} unresolved")
            continue
        full = r.stdout.strip()
        R.git(clone, "reset", "--hard", "-q")
        R.git(clone, "clean", "-fdq")
        if R.git(clone, "checkout", "-q", full).returncode != 0:
            log(f"{project} {sdate} {sha7} checkout_failed")
            continue
        R.pin_siblings(CLONE_ROOT, sdate)
        cts = [l for l in R.git(clone, "ls-tree", "-r", "--name-only", full).stdout.splitlines()
               if l.endswith("Cargo.toml")]
        if not cts:
            log(f"{project} {sdate} {sha7} no_cargo_toml n=0 0s")
            continue
        cts = cts[:20]
        with open(os.path.join(clone, "clippy.toml"), "w") as f:
            f.write("cognitive-complexity-threshold = 15\n")
        retry_note = ""
        rows, status, raw_out, raw_err = attempt(clone, cts, sdate, sha7, None, None)
        if status in ("compile_error", "denied_lints", "cargo_failed"):
            def mapped(rs): return sum(1 for r in rs if r["rule_source"] == "rust")
            best = (mapped(rows), len(rows))
            for tc, tg in [("1.99.1", None), ("nightly-2026-04-28", "x86_64-unknown-linux-gnu")]:
                r2, s2, ro2, re2 = attempt(clone, cts, sdate, sha7, tc, tg)
                if (mapped(r2), len(r2)) > best:
                    rows, status, raw_out, raw_err = r2, s2, ro2, re2
                    best = (mapped(r2), len(r2))
                    retry_note = f" [retry {tc}+{tg or 'host'} -> {s2}]"
                if status == "ok" and mapped(rows) > 0:
                    break
        open(os.path.join(raw_dir, f"{sdate}_{sha7}.json"), "w").write("\n".join(raw_out))
        open(os.path.join(raw_dir, f"{sdate}_{sha7}.stderr"), "w").write("\n".join(raw_err))
        for row in rows:
            iw_w.writerow(row)
        iw.flush()
        dur = time.time() - t0
        log(f"{project} {sdate} {sha7} {status} n={len(rows)} {dur:.0f}s{retry_note}")
    iw.close()

t0 = time.time()
with ThreadPoolExecutor(JOBS) as ex:
    list(ex.map(probe_project, PROJECTS))
log(f"PROBE DONE in {time.time()-t0:.0f}s")
