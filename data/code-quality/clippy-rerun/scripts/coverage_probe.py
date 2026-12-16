import csv, glob, json, os, re, subprocess, collections

OUT = '/tmp/rq5-probe/probe15'
CLONES = '/tmp/rq5-probe/probe-clones'

# status per (proj, sha) from probe.log (last wins)
status = {}
for l in open(f'{OUT}/probe.log'):
    m = re.match(r'\S+ (\S+) (\d{4}-\d{2}-\d{2}) ([0-9a-f]{7}) (\w+) n=(\d+)', l)
    if m:
        p, d, s, st, n = m.groups()
        status[(p, s)] = (d, st, int(n))

def git(clone, *a):
    return subprocess.run(['git', '-C', clone] + list(a), capture_output=True, text=True).stdout

rows = []
for f in sorted(glob.glob(f'{OUT}/raw/*/*.json')):
    rel = f[len(f'{OUT}/raw/'):]
    proj, fname = rel.split('/', 1)
    m = re.match(r'(\d{4}-\d{2}-\d{2})_([0-9a-f]{7})\.json$', fname)
    if not m: continue
    d, s = m.groups()
    st = status.get((proj, s), ('?', '?', 0))[1]
    if st not in ('compile_error', 'denied_lints'): continue
    clone = os.path.join(CLONES, proj)
    full = git(clone, 'rev-parse', f'{s}^{{commit}}').strip()
    if not full: continue
    rs_total = len([l for l in git(clone, 'ls-tree', '-r', '--name-only', full).splitlines() if l.endswith('.rs')])
    manifests = len([l for l in git(clone, 'ls-tree', '-r', '--name-only', full).splitlines() if l.endswith('Cargo.toml')])
    files_diag = set()
    crates_artifact = set()
    levels = collections.Counter()
    for line in open(f):
        try: msg = json.loads(line)
        except: continue
        if msg.get('reason') == 'compiler-artifact':
            crates_artifact.add(msg.get('package_id', ''))
            continue
        m2 = msg.get('message')
        if not m2: continue
        levels[m2.get('level', '?')] += 1
        for sp in m2.get('spans') or []:
            fn = sp.get('file_name', '')
            if fn.endswith('.rs'):
                files_diag.add(os.path.relpath(fn, os.path.realpath(clone)) if fn.startswith('/') else fn)
    rows.append((proj, d, s, st, rs_total, len(files_diag), manifests, len(crates_artifact), dict(levels)))

rows.sort(key=lambda r: (r[0], r[1]))
print(f"{'project':44s} {'date':10s} {'sha':8s} {'status':14s} {'rs_tot':>6s} {'rs_diag':>7s} {'pct':>5s} {'mani':>4s} {'crates':>6s} {'errs':>5s} {'warns':>5s}")
for proj, d, s, st, rs_t, rs_d, mani, cr, lv in rows:
    pct = 100.0 * rs_d / rs_t if rs_t else 0
    print(f"{proj:44s} {d:10s} {s:8s} {st:14s} {rs_t:6d} {rs_d:7d} {pct:4.0f}% {mani:4d} {cr:6d} {lv.get('error',0):5d} {lv.get('warning',0):5d}")

# aggregate for compile_error only
ce = [r for r in rows if r[3] == 'compile_error']
if ce:
    import statistics
    pcts = [100.0 * r[5] / r[4] if r[4] else 0 for r in ce]
    print(f"\ncompile_error commits: {len(ce)}, file-diag coverage pct: min={min(pcts):.0f} med={statistics.median(pcts):.0f} max={max(pcts):.0f}")
    print(f"total rs files: {sum(r[4] for r in ce)}, with >=1 diag: {sum(r[5] for r in ce)} ({100.0*sum(r[5] for r in ce)/max(1,sum(r[4] for r in ce)):.0f}%)")
    print(f"crates with artifact: {sum(r[7] for r in ce)} / manifests {sum(r[6] for r in ce)}")
