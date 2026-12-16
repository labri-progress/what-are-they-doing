import json, glob, os, re, collections

OUT = '/tmp/rq5-probe/probe15'
TARGETS = [
    ('Dicklesworthstone-opentui_rust', '2026-01-30', '183ab5c'),
    ('Dicklesworthstone-opentui_rust', '2026-02-15', '93cbfc4'),
    ('Dicklesworthstone-opentui_rust', '2026-04-28', 'f9f779b'),
    ('Dicklesworthstone-pi_agent_rust', '2026-03-08', 'e4426bd'),
    ('Dicklesworthstone-pi_agent_rust', '2026-04-02', 'c1116c4'),
    ('Dicklesworthstone-rich_rust', '2026-01-27', '9df47c6'),
    ('Dicklesworthstone-rust_proxy', '2026-01-17', '4cf7097'),
    ('Dicklesworthstone-vibe_cockpit', '2026-04-30', 'e0daa5c'),
]
for proj, d, s in TARGETS:
    f = f'{OUT}/raw/{proj}/{d}_{s}.json'
    if not os.path.exists(f):
        print(f'== {proj} {d} {s}: NO RAW'); continue
    errs, warns = [], collections.Counter()
    for line in open(f):
        try: msg = json.loads(line)
        except: continue
        m = msg.get('message')
        if not m: continue
        code = (m.get('code') or {}).get('code', '')
        span = next((sp for sp in m.get('spans') or [] if sp.get('is_primary')), None)
        loc = f"{os.path.basename(span.get('file_name',''))}:{span.get('line_start','')}" if span else ''
        if m.get('level') == 'error':
            errs.append((code, loc, m.get('message','')[:110]))
        elif m.get('level') == 'warning':
            warns[code or 'no-code'] += 1
    print(f'== {proj} {d} {s}')
    print(f'   errors: {len(errs)}, warnings: {sum(warns.values())} {dict(warns.most_common(6))}')
    seen = collections.Counter()
    for code, loc, mtext in errs:
        key = (code, mtext[:60])
        if seen[key] < 2:
            print(f'   ERR {code:24s} {loc:24s} {mtext}')
        seen[key] += 1
    if errs:
        print(f'   (distinct error kinds: {len(seen)}, top: {seen.most_common(3)})')
    print()
