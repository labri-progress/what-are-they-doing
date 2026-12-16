import csv, glob, os, re, collections

OUT = '/tmp/rq5-probe/probe15'
# last log line per (project, sha) across both runs
last = {}
for l in open(f'{OUT}/probe.log'):
    m = re.match(r'\S+ (\S+) (\d{4}-\d{2}-\d{2}) ([0-9a-f]{7}) (\w+) n=(\d+)', l)
    if m:
        p, d, s, st, n = m.groups()
        last[(p, s)] = (d, st, int(n))

per = collections.defaultdict(collections.Counter)
for (p, s), (d, st, n) in last.items():
    per[p][st] += 1

issues = collections.defaultdict(int)
rules = collections.Counter()
src = collections.Counter()
for f in glob.glob(f'{OUT}/*.issues.csv'):
    proj = os.path.basename(f)[:-len('.issues.csv')]
    with open(f) as fh:
        for r in csv.DictReader(fh):
            issues[proj] += 1
            src[r['rule_source']] += 1
            if r['rule_source'] == 'rust':
                rules[r['rule']] += 1

print(f"{'project':50s} {'ok':>3s} {'cerr':>4s} {'cfail':>5s} {'denied':>6s} {'nocargo':>7s} {'tot':>4s} {'issues':>7s}")
tot = collections.Counter()
for p in sorted(per):
    c = per[p]
    print(f"{p:50s} {c['ok']:3d} {c['compile_error']:4d} {c['cargo_failed']:5d} {c['denied_lints']:6d} {c['no_cargo_toml']:7d} {sum(c.values()):4d} {issues.get(p,0):7d}")
    for k, v in c.items(): tot[k] += v
print('-'*95)
print(f"{'TOTAL':50s} {tot['ok']:3d} {tot['compile_error']:4d} {tot['cargo_failed']:5d} {tot['denied_lints']:6d} {tot['no_cargo_toml']:7d} {sum(tot.values()):4d} {sum(issues.values()):7d}")
print('\nrule_source totals:', dict(src))
print('top rust-mapped rules:', rules.most_common(8))
