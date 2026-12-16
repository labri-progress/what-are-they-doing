import csv, re, collections, os

OUT = '/tmp/rq5-probe/rust55'
BASE = '/Users/romainrobbes/projects/what-are-they-doing'

# 1. corpus commits per project (from metrics_snapshots.csv)
corpus = collections.Counter()
with open(f'{BASE}/gitevo-agents/Notebook/metrics_snapshots.csv') as f:
    for r in csv.DictReader(f):
        corpus[r['project']] += 1

rust55 = [p.strip() for p in open('/tmp/rq5-probe/projects_reordered.txt').read().strip().split(',') if p.strip()]

# 2. latest status per commit from run.log
last = {}
with open(f'{OUT}/run.log') as f:
    for l in f:
        m = re.match(r'(\S+) (\S+) (\S+) (\S+) (\S+) n=(\d+) (\S+)s(.*)', l.rstrip('\n'))
        if not m: continue
        t, p, d, s, st, n, dur, note = m.groups()
        last[(p, d, s)] = (st, int(n), note.strip())

# 3. per-project status counts (latest line per commit)
per_proj = collections.defaultdict(collections.Counter)
per_proj_n = collections.defaultdict(int)
for (p, d, s), (st, n, note) in last.items():
    per_proj[p][st] += 1
    per_proj_n[p] += n

print(f"{'project':52s} {'corpus':>6s} {'done':>5s} {'ok':>5s} {'cerr':>5s} {'cfail':>5s} {'denied':>6s} {'nocargo':>7s} {'issues':>8s}")
tot = collections.Counter()
for p in rust55:
    c = per_proj.get(p, collections.Counter())
    done = sum(c.values())
    print(f"{p:52s} {corpus.get(p,0):6d} {done:5d} {c['ok']:5d} {c['compile_error']:5d} {c['cargo_failed']:5d} {c['denied_lints']:6d} {c['no_cargo_toml']:7d} {per_proj_n.get(p,0):8d}")
    for k, v in c.items(): tot[k] += v
    tot['done'] += done
print('-'*110)
print(f"{'TOTAL (35 rust projects)':52s} {sum(corpus.get(p,0) for p in rust55):6d} {tot['done']:5d} {tot['ok']:5d} {tot['compile_error']:5d} {tot['cargo_failed']:5d} {tot['denied_lints']:6d} {tot['no_cargo_toml']:7d} {sum(per_proj_n.values()):8d}")

# projects with zero progress
print('\nprojects with no commits logged:', [p for p in rust55 if p not in per_proj])

# status files present?
have_status = [f[:-11] for f in os.listdir(OUT) if f.endswith('.status.csv')]
print('projects with status.csv:', len(have_status))
