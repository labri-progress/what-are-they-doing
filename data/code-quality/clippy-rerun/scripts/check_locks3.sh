#!/bin/bash
set -u
METRICS=/Users/romainrobbes/projects/what-are-they-doing/gitevo-agents/Notebook/metrics_snapshots.csv
for proj in Dicklesworthstone-frankenfs Dicklesworthstone-frankenjax Dicklesworthstone-frankenscipy Dicklesworthstone-frankensearch Dicklesworthstone-frankentui Dicklesworthstone-frankensqlite Dicklesworthstone-franken_numpy Dicklesworthstone-frankenredis; do
  repo=${proj#Dicklesworthstone-}
  python3 -c "
import csv, subprocess, sys
rows=[(r['date'], r['report_file'].rsplit('_',2)[1]) for r in csv.DictReader(open('$METRICS')) if r['project']=='$proj']
n=len(rows); idx=sorted({0, n//4, n//2, 3*n//4, n-1})
for d,s in (rows[i] for i in idx):
    url=f'https://raw.githubusercontent.com/Dicklesworthstone/$repo/{s}/Cargo.lock'
    lock=subprocess.run(['curl','-sf',url],capture_output=True,text=True).stdout
    hit = 'FRANKENLIBC' if 'frankenlibc' in lock else ('no-lock' if not lock.strip() else 'clean')
    print(f'  {d} {s}  {hit}')
" | sed "s/^/$repo /"
done
