import csv, glob, json, os, re, subprocess, collections

OUT = '/tmp/rq5-probe/probe15'
CLONES = '/tmp/rq5-probe/probe-clones'
status = {}
for l in open(f'{OUT}/probe.log'):
    m = re.match(r'\S+ (\S+) (\d{4}-\d{2}-\d{2}) ([0-9a-f]{7}) (\w+) n=(\d+)', l)
    if m:
        p, d, s, st, n = m.groups()
        status[(p, s)] = st

def git(clone, *a):
    return subprocess.run(['git', '-C', clone] + list(a), capture_output=True, text=True).stdout

print(f"{'project':44s} {'date':10s} {'sha':8s} {'rs_tot':>6s} {'rs_compiled':>11s} {'pct':>5s} {'rs_failed_crates':>16s} {'crates_ok':>9s} {'crates_fail':>10s}")
tot = [0,0,0,0,0]
for f in sorted(glob.glob(f'{OUT}/raw/*/*.json')):
    proj, fname = f[len(f'{OUT}/raw/'):].split('/', 1)
    m = re.match(r'(\d{4}-\d{2}-\d{2})_([0-9a-f]{7})\.json$', fname)
    if not m: continue
    d, s = m.groups()
    if status.get((proj, s)) != 'compile_error': continue
    clone = os.path.join(CLONES, proj)
    full = git(clone, 'rev-parse', f'{s}^{{commit}}').strip()
    tree = git(clone, 'ls-tree', '-r', '--name-only', full).splitlines()
    rs_all = [l for l in tree if l.endswith('.rs')]
    rs_set = set(rs_all)
    # workspace manifests (path deps, not registry)
    manifests = [l for l in tree if l.endswith('Cargo.toml')]
    ws_dirs = {os.path.dirname(ct) for ct in manifests}
    compiled_dirs = set()
    pkg_crates = 0
    for line in open(f):
        try: msg = json.loads(line)
        except: continue
        if msg.get('reason') == 'compiler-artifact':
            pid = msg.get('package_id', '')
            mp = msg.get('manifest_path', '')
            if not pid.startswith('registry+') and mp:
                compiled_dirs.add(os.path.relpath(mp, os.path.realpath(clone)).rsplit('/', 1)[0] if '/' in os.path.relpath(mp, os.path.realpath(clone)) else '.')
                pkg_crates += 1
    rs_compiled = sum(1 for r in rs_all if any(r == dd or r.startswith(dd + '/') for dd in compiled_dirs))
    # failed workspace crates = ws dirs not compiled
    failed_dirs = ws_dirs - compiled_dirs - {''}
    rs_failed = sum(1 for r in rs_all if any(r.startswith(dd + '/') for dd in failed_dirs))
    pct = 100.0 * rs_compiled / len(rs_all) if rs_all else 0
    print(f"{proj:44s} {d:10s} {s:8s} {len(rs_all):6d} {rs_compiled:11d} {pct:4.0f}% {rs_failed:16d} {len(compiled_dirs):9d} {len(failed_dirs):10d}")
    tot[0] += len(rs_all); tot[1] += rs_compiled; tot[2] += rs_failed; tot[3] += len(compiled_dirs); tot[4] += len(failed_dirs)
print('-'*120)
print(f"TOTAL rs={tot[0]}  compiled={tot[1]} ({100.0*tot[1]/tot[0]:.0f}%)  in-failed-crates={tot[2]}  crates_ok={tot[3]}  crates_failed={tot[4]}")
