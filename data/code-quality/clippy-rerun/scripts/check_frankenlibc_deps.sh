#!/bin/bash
# For each project+sample of snapshot shas, list Cargo.toml files in the git tree
# at that sha and grep their contents for frankenlibc (via GitHub API, no cloning).
set -u
METRICS=/Users/romainrobbes/projects/what-are-they-doing/gitevo-agents/Notebook/metrics_snapshots.csv
for proj in Dicklesworthstone-frankenfs Dicklesworthstone-frankenjax Dicklesworthstone-frankenscipy; do
  repo=${proj#Dicklesworthstone-}
  echo "===== $proj"
  # sample up to 6 snapshot shas spread over the range
  shas=$(python3 -c "
import csv,sys
rows=[r['report_file'].rsplit('_',2)[0].split('_')[-1] for r in csv.DictReader(open('$METRICS')) if r['project']=='$proj']
n=len(rows); idx=sorted({0, n//5, 2*n//5, 3*n//5, 4*n//5, n-1})
print(' '.join(rows[i] for i in idx))
")
  for sha in $shas; do
    tree=$(gh api "repos/Dicklesworthstone/$repo/git/trees/$sha?recursive=1" --jq '.tree[] | select(.path|endswith("Cargo.toml")) | .path' 2>/dev/null)
    nct=$(echo "$tree" | grep -c "" )
    hits=0
    for ct in $tree; do
      if gh api "repos/Dicklesworthstone/$repo/contents/$ct?ref=$sha" --jq '.content' 2>/dev/null | base64 -d 2>/dev/null | grep -q "frankenlibc"; then
        echo "  $sha  FRANKENLIBC in $ct"
        hits=1
      fi
    done
    [ "$hits" = "0" ] && echo "  $sha  ($nct Cargo.tomls) no frankenlibc"
  done
done
