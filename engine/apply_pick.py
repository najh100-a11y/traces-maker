"""Claude's photo choice (claude_pick.json in a work folder) -> plan_full.json.

    python engine/apply_pick.py <work_folder> [out.json]

claude_pick.json: {"months": {"5": "p006 p001 S:p004+p005 p023! v01 ..."}, "cover": "m05_p054.jpg",
                   "cover_set": {"fx": .5, "fy": .4, "top": true}, "faces": {"m12_p014.jpg": [.5, .52]}}
Tokens per month, in showing order: pNNN photo, vNN clip (vNN@47.7 starts at that second), S:pA+pB two portraits side by side, a trailing ! asks for
a pop + push-in on the face. Months get beats by how many entries they have; each month uses the program's approved
pace (full_month_slots) for exactly that many entries, and the program's transition rules. Title, cover texts and the
ending stay as the program made them; the arch takes the same number of tiles from the photos actually used.
The program's own plan is kept once as plan_full_auto_backup.json.
"""
import json, os, sys, random, shutil
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auto_plan as ap

W = sys.argv[1]
cfg = json.load(open(os.path.join(W, 'claude_pick.json'), encoding='utf-8'))
PICK = {int(k): v for k, v in cfg['months'].items()}
COVER, COVER_SET = cfg['cover'], cfg.get('cover_set') or {}
FACE = {k: tuple(v) for k, v in cfg.get('faces', {}).items()}

plan = json.load(open(W + '/plan_full.json', encoding='utf-8'))
song = json.load(open(W + '/song.json', encoding='utf-8'))
items = {i['file']: i for i in json.load(open(W + '/media.json', encoding='utf-8'))['items']}
B = song['beats']
rnd = random.Random(7)

def fname(m, tok):
    return f"m{m:02d}_{tok}." + ('mp4' if tok.startswith('v') else 'jpg')

head = [s for s in plan['shots'] if s.get('kind') in ('title', 'cover')]
mosaic = next(s for s in plan['shots'] if s.get('kind') == 'mosaic')
body0, body1 = 16, mosaic['beat']
months = sorted(PICK)
entries = {m: PICK[m].split() for m in months}
# beats by how many entries a month has; where the song is quiet (slower cuts) a month may need a little more
weight = {m: float(len(entries[m])) for m in months}
for _ in range(200):
    spans = ap.month_spans(months, [weight[m] for m in months], body0, body1)
    short = [m for m, m0, m1 in spans
             if len(ap.full_month_slots(song, m0, m1, False, random.Random(7), len(entries[m]))) < len(entries[m])]
    if not short:
        break
    for m in short:
        weight[m] *= 1.03

shots, recent, used = list(head), [], []
lift_beats = set(ap.lifts(song))
report = []
for m, m0, m1 in spans:
    ent = entries[m]
    slots = ap.full_month_slots(song, m0, m1, False, random.Random(7), len(ent))
    slots = [(b, n) for b, n, k in slots]
    if len(slots) < len(ent):
        raise SystemExit(f'month {m}: {len(slots)} slots for {len(ent)} entries')
    # a clip wants at least a beat, a split two beats: swap with the nearest later photo entry if not
    def need(tok):
        return 2 if tok.startswith('S:') else (1 if tok.startswith('v') else 0)
    for i in range(len(ent)):
        if slots[i][1] < need(ent[i]):
            j = next((j for j in list(range(i + 1, len(ent))) + list(range(i - 1, -1, -1))
                      if slots[j][1] >= need(ent[i]) and need(ent[j]) <= slots[i][1]), None)
            if j is not None:
                ent[i], ent[j] = ent[j], ent[i]
    loud_start = ap.level_at(song, m0) > 0
    for si, ((beat, n), tok) in enumerate(zip(slots, ent)):
        first = si == 0
        if tok.startswith('v'):
            tok, _, at = tok.partition('@')            # v51@47.7: from that second of the clip
            vid = items[fname(m, tok)]
            need_s = B[min(int(beat + n), len(B) - 1)] - B[int(beat)] + .4
            start = float(at) if at else round(max(0.0, vid['duration'] - need_s) * .35, 2)
            tr = 'flash' if beat in lift_beats else ap.choose_trans(
                ['leak', 'zoom', 'spin', 'whipL', 'whipR', 'whipU'] if n >= 2 else ap.POOL1, recent, rnd)
            shots.append(dict(beat=beat, kind='clip', src=vid['file'], **{'from': start},
                              layout='portrait' if ap.is_portrait(vid) else 'full', month=m, trans=tr))
            recent.append(tr); continue
        if tok.startswith('S:'):
            a, b = (items[fname(m, t)] for t in tok[2:].split('+'))
            shots.append(dict(beat=beat, kind='split', month=m, trans='split',
                              src=[[a['file'], *ap.focus(a)], [b['file'], *ap.focus(b)]]))
            used += [a['file'], b['file']]; recent.append('split'); continue
        punch = tok.endswith('!')
        it = items[fname(m, tok.rstrip('!'))]
        if first and shots[-1].get('kind') in ('title', 'cover'):
            tr = 'zoom'
        elif (first and loud_start) or beat in lift_beats:
            tr = 'flash'
        elif first:
            tr = ap.choose_trans(['zoom', 'spin', 'leak', 'whipL'], recent, rnd)
        else:
            tr = ap.choose_trans(ap.POOL2 if n >= 2 else ap.POOL1, recent, rnd)
        fx, fy = ap.focus(it)
        shot = dict(beat=beat, src=it['file'], month=m, trans=tr, fx=fx, fy=fy)
        used.append(it['file'])
        face = FACE.get(it['file']) or ap.big_face(it)
        if punch and face and n >= 2 and tr != 'flash':
            shot['trans'] = 'pop'
            shots.append(shot)
            shots.append(dict(beat=beat + 1, src=it['file'], month=m, trans='punch', zoom=1.7,
                              fx=min(max(face[0], .28), .72), fy=min(max(face[1], .28), .72)))
            recent += ['pop', 'punch']; continue
        if punch:
            report.append(f'  month {m}: {tok} got no punch-in (slot {n} beats, face {bool(face)})')
        shots.append(shot); recent.append(shot['trans'])
    report.append(f'month {m}: beats {m0}-{m1} ({m1 - m0}), {len(ent)} entries in {len(slots)} slots')

# cover: the park group photo, plate where it hides fewer faces
cov = next(s for s in shots if s.get('kind') == 'cover')
it = items[COVER]
fx, fy = COVER_SET.get('fx', ap.focus(it)[0]), COVER_SET.get('fy', ap.focus(it)[1])
ph = cov['panel'][3] - cov['panel'][1]
y0 = 50 if COVER_SET.get('top', ap.title_at_top(it, fy)) else 1032 - ph
dy = y0 - cov['panel_y']
cov.update(src=COVER, fx=fx, fy=fy, panel=[380, y0, 1540, y0 + ph], panel_y=y0)
for t in cov['texts']:
    t[4] += dy

# ending arch: the same number of tiles, sampled evenly from the photos actually used (in order)
k = len(mosaic['tiles'])
pool = [COVER] + used
pool = list(dict.fromkeys(pool))
tiles = [pool[int(i * len(pool) / k)] for i in range(k)] if len(pool) > k else pool
mosaic['tiles'] = [[f, *ap.focus(items[f])] for f in sorted(tiles, key=lambda f: (f[1:3], f))]
shots.append(mosaic)

plan['shots'] = shots
plan['edited'] = True
out = sys.argv[2] if len(sys.argv) > 2 else W + '/plan_full.json'
if out == W + '/plan_full.json' and not os.path.exists(W + '/plan_full_auto_backup.json'):
    shutil.copy(W + '/plan_full.json', W + '/plan_full_auto_backup.json')
json.dump(plan, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('\n'.join(report))
print(len(shots), 'shots,', len(set(used)), 'photos,', sum(1 for s in shots if s.get('kind') == 'clip'), 'clips; cover plate y', y0)
from collections import Counter
print(Counter(s['trans'] for s in shots))
print('repeats:', [f for f, c in Counter(used).items() if c > 1])
