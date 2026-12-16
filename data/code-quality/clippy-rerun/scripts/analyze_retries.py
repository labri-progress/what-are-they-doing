import re, collections
lines = open('/tmp/rq5-probe/rust55/run.log').read().splitlines()
last = {}
order = []
for l in lines:
    m = re.match(r'(\S+) (\S+) (\S+) (\S+) (\S+) n=(\d+) (\S+)s(.*)', l)
    if not m: continue
    t,p,d,s,st,n,dur,note = m.groups()
    key=(p,d,s)
    if key not in last: order.append(key)
    last[key]=(st,int(n),note.strip())
c = collections.Counter(v[0] for v in last.values())
print("final status counts over", len(last), "commits:", dict(c))
retry = collections.Counter()
no_retry_ok = 0
for k,(st,n,note) in last.items():
    if 'retry' in note:
        m = re.search(r'\[retry (\S+) -> (\S+)\]', note)
        retry[(m.group(1), m.group(2))]+=1
    elif st=='ok':
        no_retry_ok+=1
print("\nretry outcome matrix (winning attempt -> final status):")
for k,v in sorted(retry.items()): print(f"  {k[0]:60s} -> {k[1]:15s} x{v}")
print("\nok on first host attempt (no retry):", no_retry_ok)
for k,v in last.items():
    if k[0]=='Dicklesworthstone-frankentorch' and k[2]=='7ae63cc':
        print("\nfrankentorch 7ae63cc final:", v)
# how many commits were retried at all
print("\ncommits with any retry:", sum(retry.values()), "of", len(last))
