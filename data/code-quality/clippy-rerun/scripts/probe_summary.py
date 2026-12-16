import csv, glob, os, collections, json

OUT = '/tmp/rq5-probe/probe15'
print("== per-commit results (probe.log) ==")
rows = []
for l in open(f'{OUT}/probe.log'):
    parts = l.split()
    if len(parts) >= 6 and parts[1].startswith('Dicklesworthstone') or (len(parts) >= 2 and parts[1] == 'ruvnet-agentic-flow'):
        rows.append(l.rstrip())
for l in rows:
    print(l)

print("\n== per-project rollup ==")
per = collections.defaultdict(collections.Counter)
n_issues = collections.defaultdict(int)
for f in glob.glob(f'{OUT}/*.issues.csv'):
    proj = os.path.basename(f)[:-len('.issues.csv')]
    with open(f) as fh:
        rd = csv.DictReader(fh)
        for r in rd:
            per[proj][r['rule_source']] += 1
            n_issues[proj] += 1
for proj in sorted(per):
    print(f"  {proj:52s} issues={n_issues[proj]:6d}  {dict(per[proj])}")

print("\n== rule distribution (rule_source=rust) ==")
rules = collections.Counter()
for f in glob.glob(f'{OUT}/*.issues.csv'):
    with open(f) as fh:
        for r in csv.DictReader(fh):
            if r['rule_source'] == 'rust':
                rules[r['rule']] += 1
for rule, n in rules.most_common(15):
    print(f"  {rule:8s} {n}")
