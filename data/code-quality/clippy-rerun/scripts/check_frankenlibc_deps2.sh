#!/bin/bash
# Fast check: does <repo>@<sha> depend on frankenlibc? -> grep its Cargo.lock (one raw fetch per sha).
set -u
METRICS=/Users/romainrobbes/projects/what-are-they-doing/gitevo-agents/Notebook/metrics_snapshots.csv
for proj in Dicklesworthstone-frankenfs Dicklesworthstone-frankenjax Dicklesworthstone-frankenscipy; do
  repo=${proj#Dicklesworthstone-}
  echo "===== $proj"
  shas=$(python3 -c "
import csv
rows=[(r['date'], r['report_file'].rsplit('_',2)[1]) for r in csv.DictReader(open('$METRICS')) if r['project']=='$proj']
n=len(rows); idx=sorted({0, n//5, 2*n//5, 3*n//5, 4*n//5, n-1})
print('\n'.join(f'{d} {s}' for d,s in (rows[i] for i in idx)))
")
  echo "$shas" | while read d sha; do
    (
      lock=$(curl -sf "https://raw.githubusercontent.com/Dicklesworthstone/$repo/$sha/Cargo.lock")
      if [ -n "$lock" ] && echo "$lock" | grep -q frankenlibc; then
        echo "  $d $sha  DEPENDS on frankenlibc:"
        echo "$lock" | grep -B1 -A3 'name = "frankenlibc"' | head -8 | sed 's/^/    /'
      else
        echo "  $d $sha  no frankenlibc in Cargo.lock"
      fi
    ) &
  done
  wait
done
