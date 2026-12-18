"""Build a shot plan automatically from prepared media and the song analysis.

  python auto_plan.py <work_folder> <plan_out.json> --logo logo.png --font font.ttf
                      [--from-beat 40 --to-beat 96] [--year 2026] [--seed 1]

Follows the rules the church approved for the test video:
  - every cut and effect lands on a beat; quiet bars show a photo for two beats,
    louder bars mix one- and two-beat photos,
  - when the music is up and a new month starts, the first beat gets a white flash and a pop,
  - other cuts mix whip, zoom, spin, glitch, light leak, split, pop and a face punch-in,
  - two portrait photos next to each other share the screen (split),
  - a video clip of the month runs for two beats (quiet) or a bar (loud), sound off.
Photo choice: spread over the month in shooting order, sharper/larger photos first,
near-duplicates (burst shots) skipped.
"""
import argparse, json, math, os, random
import numpy as np
import cv2
import scenes
from tools import imread, imwrite
import templates
import grouping

WHEAT = [235, 207, 150]
WHITE = [255, 255, 255]
CORAL = [238, 123, 106]


def two_lines(text, limit=16):
    """Long motto -> two lines split at the space nearest the middle."""
    if len(text) <= limit or ' ' not in text:
        return [text]
    mid = len(text) / 2
    k = min((i for i, ch in enumerate(text) if ch == ' '), key=lambda i: abs(i - mid))
    return [text[:k].strip(), text[k + 1:].strip()]


def title_at_top(it, fy):
    """Screen band (top or bottom quarter) that covers less face area once the photo is cropped to 16:9."""
    v = min(1.0, (it['w'] / it['h']) / (16 / 9))     # visible share of the photo's height
    off = min(max(fy - v / 2, 0), 1 - v)
    def area(b0, b1):
        a = 0.0
        for (x, y, fw, fh) in it['faces']:
            y0, y1 = (y - off) / v, (y + fh - off) / v
            a += fw * max(0.0, min(y1, b1) - max(y0, b0))
        return a
    return area(.04, .30) < area(.71, .97)


def pick_cover(items):
    """The group photo: a wide, sharp photo with the most faces."""
    wide = [it for it in items if it['kind'] == 'photo' and is_full(it)]
    if not wide:
        return None
    return max(wide, key=lambda it: min(len(it['faces']), 12) + 2 * quality(it))


# ---------- logo badge: the arch on top of the church logo ----------
def make_badge(logo_path, out_path):
    im = imread(logo_path, cv2.IMREAD_UNCHANGED)
    if im.shape[2] < 4:                               # no transparency: use as is
        imwrite(out_path, im)
        return out_path
    a = im[..., 3] > 10
    rows = np.where(a.any(1))[0]
    top = rows[0]
    gaps = np.where(np.diff(rows) > im.shape[0] * 0.01)[0]
    bottom = rows[gaps[0]] if len(gaps) else rows[-1]   # first transparent gap ends the arch
    cols = np.where(a[top:bottom + 1].any(0))[0]
    crop = im[top:bottom + 1, cols[0]:cols[-1] + 1]
    pad = int(max(crop.shape[:2]) * 0.04)
    crop = cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
    imwrite(out_path, crop)
    return out_path


# ---------- photo choice ----------
def hamming(a, b):
    return sum(x != y for x, y in zip(a, b))

def quality(it):
    px = min(it['w'] * it['h'], 1920 * 1080) / (1920 * 1080)
    sharp = min(it['sharp'], 800) / 800
    face = .3 if it['faces'] else 0               # people first: it is a church family album
    dark = -.3 if it['bright'] < 45 else 0
    return .45 * sharp + .4 * px + face + dark

def is_portrait(it):
    return it['h'] > it['w'] * 1.05

def is_full(it):                                      # landscape with enough pixels to fill the screen
    return not is_portrait(it) and it['w'] >= 1400

def dedupe(items):
    kept = []
    for it in sorted(items, key=quality, reverse=True):
        if all(hamming(it['phash'], k['phash']) > 12 for k in kept):
            kept.append(it)
    return sorted(kept, key=lambda r: r['order'])

def pick(items, k):
    """k photos spread over the month: split into k runs, best of each run."""
    if k >= len(items):
        return list(items)
    runs = np.array_split(np.arange(len(items)), k)
    return [max((items[i] for i in r), key=quality) for r in runs]

def focus(it):
    """Point to keep in frame when cropping: the faces, else slightly above centre."""
    if not it['faces']:
        return .5, .45
    f = np.array(it['faces'])
    wts = f[:, 2] * f[:, 3]
    cx = float(np.sum((f[:, 0] + f[:, 2] / 2) * wts) / wts.sum())
    cy = float(np.sum((f[:, 1] + f[:, 3] / 2) * wts) / wts.sum())
    return round(min(max(cx, .2), .8), 3), round(min(max(cy, .2), .7), 3)

def big_face(it):
    if not it['faces'] or not is_full(it):
        return None
    f = max(it['faces'], key=lambda f: f[2] * f[3])
    if f[2] < .07:                                    # too small to punch into
        return None
    return round(f[0] + f[2] / 2, 3), round(f[1] + f[3] / 2, 3)


# ---------- timeline ----------
def level_at(song, beat):
    lv = 0
    for b in song['bars']:
        if b['beat'] <= beat:
            lv = b['level']
    return lv

def month_spans(months, counts, b0, b1):
    """Share the beats b0..b1 among months in whole bars, more bars for months with more photos."""
    bars = (b1 - b0) // 4
    n = len(months)
    alloc = [1] * n
    if bars >= 2 * n:
        alloc = [2] * n
    left = bars - sum(alloc)
    w = np.array(counts, float)
    while left > 0:
        k = int(np.argmax(w / np.array(alloc)))
        alloc[k] += 1; left -= 1
    spans, b = [], b0
    for m, a in zip(months, alloc):
        spans.append((m, b, b + 4 * a)); b += 4 * a
    return spans


POOL2 = ['whipL', 'zoom', 'whipU', 'spin', 'whipR', 'leak', 'glitch', 'whipD']
POOL1 = ['pop', 'whipL', 'glitch', 'whipR', 'pop', 'whipU']

def choose_trans(pool, recent, rnd):
    """Least-used transition so far that was not used in the last three cuts."""
    opts = [t for t in pool if t not in recent[-3:]] or pool
    low = min(recent.count(t) for t in opts)
    return rnd.choice([t for t in opts if recent.count(t) == low])


def month_slots(song, m0, m1, has_clip, rnd, dense=0, clip_beats=None):
    """Beat slots for one month: (beat, length, kind).
    dense 0: the approved pace (quiet 2 beats, loud 1-2 beats); used when there are enough photos.
    dense 1: quiet one bar, loud 2 beats.  dense 2: one bar each (few photos for a long song)."""
    clip_len = 4 if level_at(song, m0) > 0 else 2
    if clip_beats:                                    # a clip with its sound on gets longer, to be heard
        clip_len = max(clip_len, clip_beats)
    clip_at = None
    if has_clip and m1 - m0 >= clip_len + 4:
        clip_at = m1 - clip_len - (2 if m1 - m0 >= 12 else 0)
    slots, b = [], m0
    while b < m1:
        if b == clip_at:
            slots.append((b, clip_len, 'clip')); b += clip_len; continue
        limit = (clip_at if clip_at is not None and b < clip_at else m1) - b
        lv = level_at(song, b)
        if dense == 2:
            n = 4
        elif dense == 1:
            n = 4 if lv == 0 else 2
        elif lv == 0 or b == m0:
            n = 2
        else:
            n = rnd.choice([1, 1, 2]) if lv == 2 else rnd.choice([1, 2, 2])
        n = min(n, limit)
        slots.append((b, n, 'photo')); b += n
    return slots


# ---------- full song: save photos in quiet parts, spend them where the drums drive ----------
# beats per new photo for (quiet, middle, loud) bars; denser tiers first, the first one the photos can fill is used
TIERS = [(2, 2, 1), (4, 2, 2), (4, 4, 2), (8, 4, 2), (8, 4, 4), (16, 4, 4), (16, 8, 4), (16, 8, 8)]
BUILD = [0, 2, 4, 5, 6, 7]                            # the 8 beats before the song lifts: cuts come faster and faster
ACCENT = 1.6                                          # a beat with this much more cymbal/snare than usual


def lifts(song):
    """Beats where the song lifts: sudden openings, and bars that step up to a louder level and stay there."""
    bars = song['bars']
    out = {r['beat'] for r in song.get('rises', [])}
    for k in range(1, len(bars) - 2):
        lv = bars[k]['level']
        if lv > bars[k - 1]['level'] and bars[k + 1]['level'] >= lv and bars[k + 2]['level'] >= lv:
            out.add(bars[k]['beat'])
    return sorted(out)


def full_slots(song, m0, m1, has_clip, tier, clip_beats=None, clip_frac=None):
    """Slots (beat, length, kind) for a month of the full-song video. kind: 'photo' (a new photo), 'clip',
    or 'punch:<zoom>' / 'push:<zoom>' (closer in on the photo before: punch shakes on a drum hit, push is a
    plain cut-in). Quiet bars hold one photo; middle bars add a cut-in on the strongest drum hit; loud bars
    step in on every beat; the 8 beats before a lift bring new photos faster and faster, down to half beats."""
    q, mid, loud = TIERS[tier]
    acc = song.get('accent') or []
    accent = lambda k: acc[int(k)] if 0 <= int(k) < len(acc) else 1.0
    lift = lifts(song)
    clip_len = 4 if level_at(song, m0) > 0 else 2
    if clip_beats:
        clip_len = max(clip_len, clip_beats)
    clip_at = None
    down = song['downbeat']
    if has_clip and m1 - m0 >= clip_len + 4:
        clip_at = m1 - clip_len - (2 if m1 - m0 >= 12 else 0)
        if clip_frac is not None:                     # next to its own event: on a bar line, clear of build-ups
            want = m0 + clip_frac * (m1 - m0)
            cands = [b for b in range(m0 + 4, m1 - clip_len + 1) if (b - down) % 4 == 0
                     and not any(x - 8 <= b + k < x + 2 for x in lifts(song) for k in range(clip_len))]
            if cands:
                clip_at = min(cands, key=lambda b: abs(b - want))
    slots, b = [], m0
    while b < m1:
        if b == clip_at:
            slots.append((b, clip_len, 'clip')); b += clip_len; continue
        stop = min(m1, clip_at if clip_at is not None and b < clip_at else m1)
        L = next((x for x in lift if x - 8 <= b < x), None)
        if L is not None and (b != m0 or L - b <= 4):
            nxt = next((L - 8 + k for k in BUILD if L - 8 + k > b), L)
            n = min(nxt, stop) - b
            if nxt == L and n == 1:
                slots += [(b, .5, 'photo'), (b + .5, .5, 'punch:1.5')]
            else:
                slots.append((b, n, 'photo'))
            b += n; continue
        lv = level_at(song, b)
        unit = (q, mid, loud)[lv]
        if any(x <= b < x + 8 for x in lift):         # the two bars after a lift: step in on every beat
            lv, unit = 2, min(loud, 4)
        if b == m0:
            unit = max(unit, 2)
        if unit >= 4:                                 # long units start and end on bar lines
            g = 4 if unit == 4 else 8 if unit == 8 else 16
            unit = min(unit, g - ((b - down) % g))
        nxt_lift = next((x - 8 for x in lift if x - 8 > b), 10 ** 6)
        unit = max(1, min(unit, stop - b, nxt_lift - b))
        slots.append((b, unit, 'photo'))
        if lv == 2 and unit >= 2:                     # loud: closer on every beat
            for k in range(1, int(unit)):
                z = (1.25, 1.5, 1.75)[(k - 1) % 3]
                slots.append((b + k, 1, f"{'punch' if accent(b + k) >= ACCENT else 'push'}:{z}"))
        elif lv == 1 and unit >= 2:                   # middle: one cut-in, on the strongest drum hit if there is one
            hits = [k for k in range(int(b) + 1, int(b + unit)) if accent(k) >= ACCENT]
            if hits or unit >= 4:                     # a 2-beat photo with no hit just stays
                cut = max(hits, key=accent) if hits else b + unit // 2
                slots.append((cut, b + unit - cut, 'punch:1.6' if hits else 'push:1.35'))
        b += unit
    # lengths from the next slot's start
    return [(s[0], (slots[i + 1][0] if i + 1 < len(slots) else m1) - s[0], s[2]) for i, s in enumerate(slots)]


def build(work, logo, font, b0, b1, year, seed, title, church, motto, mode='test', ending='', template=None,
          clip_sound=False):
    rnd = random.Random(seed)
    media = json.load(open(os.path.join(work, 'media.json'), encoding='utf-8'))
    song = json.load(open(os.path.join(work, 'song.json'), encoding='utf-8'))
    items = media['items']
    for i, it in enumerate(items):
        it['order'] = i
    months = sorted({it['month'] for it in items})
    badge = make_badge(logo, os.path.abspath(os.path.join(work, 'logo_badge.png')))
    full = mode == 'full'
    cover = pick_cover(items) if full else None
    if full:
        # events and scenes (same kind of moment together), near-duplicates gone
        groups = {}
        for m in months:
            groups[m], _f = grouping.month_groups(work, [i for i in items if i['month'] == m and i['kind'] == 'photo'
                                                        and i is not cover], quality)
            groups[m] = [(ev, _f) for ev in groups[m]]
        photos = {m: [x for ev, _ in groups[m] for sc in ev for x in sc] for m in months}
    else:
        photos = {m: dedupe([i for i in items if i['month'] == m and i['kind'] == 'photo' and i is not cover])
                  for m in months}
    videos = {m: [i for i in items if i['month'] == m and i['kind'] == 'video'] for m in months}
    by_file = {i['file']: i for i in items}

    tpl = templates.load(template)
    vals = {'연도': year, '제목': title, '교회': church, '표어': motto, '마지막문구': ending}
    if full:
        # the opening and ending scenes follow the template ('틀')
        shots = []
        b = b0
        intro, cov, endt = tpl['intro'], tpl['cover'], tpl['ending']
        if intro.get('on', True):
            # logo on the first strong beat, then the church name and the motto
            shots.append(dict(beat=b, kind='title', scene='intro', trans='fadein',
                              texts=templates.expand(intro['lines'], vals, b, badge)))
            b += int(intro.get('beats', 8))
        if not cov.get('on', True):
            cover = None
        if cover:
            fx, fy = focus(cover)
            ph = int(cov.get('panel_h', 262))
            y0 = 50 if title_at_top(cover, fy) else 1032 - ph   # the plate goes where it hides fewer faces
            shots.append(dict(beat=b, kind='cover', scene='cover', src=cover['file'], fx=fx, fy=fy,
                              trans='leak' if shots else 'fadein', panel=[380, y0, 1540, y0 + ph], panel_y=y0,
                              texts=templates.expand(cov['lines'], vals, b, badge, y0=y0)))
            b += int(cov.get('beats', 8))
        body0 = b
        after = max([ln.get('beat', 0) for ln in endt['lines']] + [4]) + 9
        if endt.get('on', True):
            # ending: every photo pops into the arch, one per sixteenth note
            allp = dedupe([i for i in items if i['kind'] == 'photo'])
            n_cells = len(scenes.arch_layout(min(160, max(40, len(allp))))[1])
            tiles = pick(allp, n_cells) if len(allp) >= n_cells else [allp[k % len(allp)] for k in range(n_cells)]
            fill_beats = math.ceil(n_cells / 4)
            end0 = b1 - fill_beats - after
        else:
            end0 = b1 - after
        end0 -= (end0 - song['downbeat']) % 4
        body1 = end0
    else:
        shots = [dict(beat=b0, kind='title', trans='fadein',
                      texts=[[b0, f'{year}년', 84, WHEAT, 400], [b0 + 2, title, 190, WHITE, 565],
                             [b0 + 4, church, 64, WHEAT, 745]])]
        body0, body1 = b0 + 8, b1 - 4                 # 2 bars of title, 1 bar of ending
    weight = (lambda c: c ** .75) if full else (lambda c: c)     # full song: big months a little less dominant
    spans = month_spans(months, [weight(len(photos[m]) + 3 * len(videos[m])) for m in months], body0, body1)
    recent = []
    for (m, m0, m1) in spans:
        # a bright, sharp clip long enough for a bar; dark clips (night, fireworks) last
        cand = videos[m]
        if full:                                      # no people and little detail (sky, floor): leave it out
            cand = [v for v in cand if (v['faces'] or v['sharp'] >= 300) and v['bright'] >= 50]
        vid = max(cand, key=lambda v: min(v['duration'], 4) / 4 + min(v['bright'], 110) / 110
                  + min(v['sharp'], 400) / 800 + (.3 if v['faces'] else 0) - (1 if v['bright'] < 50 else 0),
                  default=None)
        sound_beats = None
        if clip_sound and vid is not None and vid.get('audio'):
            beat_s = (song['beats'][-1] - song['beats'][0]) / (len(song['beats']) - 1)
            sound_beats = min(8, int((vid['duration'] - .3) / beat_s) // 2 * 2) or None
        # the quickest pace this month's photos can fill without repeating
        if full:
            # densest pace this month's photos can fill; quiet bars give way first, builds and loud bars stay quick
            evs = [ev for ev, _ in groups[m]]
            feats = groups[m][0][1] if groups[m] else {}
            # the clip goes right after the photos of its own event
            ei = grouping.event_of(evs, vid) if vid is not None and evs else len(evs) - 1
            n_a = sum(len(sc) for ev in evs[:ei + 1] for sc in ev)
            n_b = sum(len(sc) for ev in evs[ei + 1:] for sc in ev)
            clip_frac = n_a / (n_a + n_b) if n_b and n_a + n_b else None
            for tier in range(1, len(TIERS)):        # even with photos to spare, quiet bars keep a whole bar
                slots = full_slots(song, m0, m1, vid is not None, tier, clip_beats=sound_beats, clip_frac=clip_frac)
                if sum(1 for s in slots if s[2] == 'photo') <= len(photos[m]):
                    break
            print(f'month {m}: beats {m0}-{m1}, {len(photos[m])} photos, pace {TIERS[tier]} (quiet/middle/loud beats per photo)')
        else:
            for dense in (0, 1, 2):
                slots = month_slots(song, m0, m1, vid is not None, random.Random(seed * 1000 + m * 10 + dense), dense,
                                    clip_beats=sound_beats)
                if sum(1 for s in slots if s[2] == 'photo') <= len(photos[m]):
                    break
        need = sum(1 for s in slots if s[2] == 'photo') + 2
        if full:
            # as many photos as the music asks for, scene by scene; those of the clip's event come before it
            ci = next((k for k, s_ in enumerate(slots) if s_[2] == 'clip'), len(slots))
            k_a = sum(1 for s_ in slots[:ci] if s_[2] == 'photo')
            if clip_frac is None:
                k_a = need
            k_a = min(k_a, n_a); k_b = min(need - k_a, n_b); k_a = min(need - k_b, n_a)
            queue = grouping.select(evs[:ei + 1], feats, k_a, quality) + grouping.select(evs[ei + 1:], feats, k_b, quality)
        else:
            queue = pick(photos[m], need)
        loud_start = level_at(song, m0) > 0 and len(shots) > 1
        split_done, punch_done = False, False
        lift_beats = set(lifts(song)) if full else set()
        for si, (beat, n, kind) in enumerate(slots):
            if kind.startswith(('punch:', 'push:')):
                # closer in on the photo before (crop and zoom only); after a clip or a split it just keeps going
                prev = shots[-1]
                if prev.get('kind', 'photo') != 'photo' or not isinstance(prev.get('src'), str):
                    continue
                it = by_file[prev['src']]
                face = big_face(it) or focus(it)
                shot = dict(beat=beat, src=prev['src'], month=m, trans='punch', zoom=float(kind.split(':')[1]),
                            fx=min(max(face[0], .28), .72), fy=min(max(face[1], .28), .72))
                if kind.startswith('push:'):
                    shot['soft'] = True                   # a plain cut-in: no shake
                shots.append(shot); continue
            if kind == 'clip':
                need_s = song['beats'][min(beat + n, len(song['beats']) - 1)] - song['beats'][beat] + .4
                start = round(max(0.0, vid['duration'] - need_s) * .35, 2)
                tr = choose_trans(['leak', 'zoom', 'spin'], recent, rnd)
                if clip_sound and vid.get('audio'):
                    extra = dict(audio=True)
                else:
                    extra = {}
                shots.append(dict(beat=beat, kind='clip', src=vid['file'], **{'from': start}, **extra,
                                  layout='portrait' if is_portrait(vid) else 'full', month=m, trans=tr))
                recent.append(tr); continue
            if not queue:                             # ran out of this month's photos
                # the month's last photo (a clip may sit in between)
                prev = next((x for x in reversed(shots) if x.get('month') == m and x.get('kind', 'photo') == 'photo'
                             and isinstance(x.get('src'), str)), {})
                if full and prev:
                    it = by_file[prev['src']]; fx, fy = focus(it)   # full song: a cut-in, not a repeat
                    shots.append(dict(beat=beat, src=prev['src'], month=m, trans='punch', zoom=1.3, soft=True,
                                      fx=min(max(fx, .28), .72), fy=min(max(fy, .28), .72)))
                    continue
                queue = list(photos[m])               # go round the month again
            first = si == 0
            if first and shots and shots[-1].get('kind') in ('title', 'cover'):
                tr = 'zoom'                           # out of the title card
            elif first and loud_start or beat in lift_beats:
                tr = 'flash'
            elif first:
                tr = choose_trans(['zoom', 'spin', 'leak', 'whipL'], recent, rnd)
            else:
                tr = choose_trans(POOL2 if n >= 2 else POOL1, recent, rnd)
            # the flash hit wants a big landscape photo
            if tr == 'flash':
                j = next((j for j, it in enumerate(queue[:2]) if is_full(it)), 0)
                queue.insert(0, queue.pop(j))
            it = queue[0]
            # two portraits side by side
            if (not first and n >= 2 and not split_done and len(queue) > 1
                    and is_portrait(it) and is_portrait(queue[1])):
                a, b = queue.pop(0), queue.pop(0)
                shots.append(dict(beat=beat, kind='split', month=m, trans='split',
                                  src=[[a['file'], *focus(a)], [b['file'], *focus(b)]]))
                split_done = True; recent.append('split'); continue
            queue.pop(0)
            fx, fy = focus(it)
            shot = dict(beat=beat, src=it['file'], month=m, trans=tr, fx=fx, fy=fy)
            # in loud bars a two-beat face photo becomes a pop, then a punch-in on the face
            face = big_face(it)
            if face and not full and not punch_done and n == 2 and not first and level_at(song, beat) > 0:
                shot['trans'] = 'pop'
                shots.append(shot)
                shots.append(dict(beat=beat + 1, src=it['file'], month=m, trans='punch', zoom=1.7,
                                  fx=min(max(face[0], .28), .72), fy=min(max(face[1], .28), .72)))
                punch_done = True; recent += ['pop', 'punch']; continue
            shots.append(shot); recent.append(shot['trans'])

    if full and endt.get('on', True):
        fill = end0 + 1
        ring = fill + fill_beats
        shots.append(dict(beat=end0, kind='mosaic', scene='ending', trans='leak', fill_beat=fill, ring_beat=ring,
                          slide_beats=[ring + 1, ring + 2], tiles=[[t['file'], *focus(t)] for t in tiles],
                          texts=templates.expand(endt['lines'], vals, ring, badge, x=endt.get('x', 1350))))
    elif full:
        # no arch: the same words on the forest background, centred
        shots.append(dict(beat=end0, kind='end', scene='ending', trans='leak',
                          texts=templates.expand(endt['lines'], vals, end0 - 1, badge, x=960)))
    else:
        shots.append(dict(beat=body1, kind='end', trans='leak',
                          texts=[[body1, badge, 430, None, 440], [body1 + 2, motto, 50, WHEAT, 820]]))
    song_audio = song['song']
    return dict(song=os.path.abspath(os.path.join(work, 'song.json')), audio=os.path.abspath(song_audio),
                media_dir=os.path.abspath(os.path.join(work, 'media')), assets_dir=os.path.abspath(work),
                font=os.path.abspath(font), year=year, first_beat=b0, last_beat=b1, fade_beat=b1 - 3,
                tail=.9, preroll=round(min(1.0, song['beats'][b0]), 3) if full else 0.0, mode=mode,
                label_format=tpl.get('label', '{연도}년 {월}월의 흔적들').replace('{연도}', str(year)),
                template_vals={k: str(v) for k, v in vals.items()}, shots=shots)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('work'); ap.add_argument('out')
    ap.add_argument('--logo', required=True); ap.add_argument('--font', required=True)
    ap.add_argument('--from-beat', type=int, default=40); ap.add_argument('--to-beat', type=int, default=96)
    ap.add_argument('--full', action='store_true', help='use the whole song instead of --from-beat/--to-beat')
    ap.add_argument('--test', action='store_true',
                    help='a 31-second test around the first place the song opens up (title, quiet part, loud part)')
    ap.add_argument('--year', type=int, default=2026); ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--title', default='진숲의 흔적들'); ap.add_argument('--church', default='진실한숲교회')
    ap.add_argument('--motto', default='하나님, 우리, 세상을 향해 진실하게 대답하는 교회')
    ap.add_argument('--ending', default='', help='closing words on the last scene (full mode)')
    ap.add_argument('--template', default='', help="scene template JSON ('틀'); built-in default if omitted")
    ap.add_argument('--clip-sound', action='store_true', help="keep the clips' own sound (the music goes down)")
    a = ap.parse_args()
    song = json.load(open(os.path.join(a.work, 'song.json'), encoding='utf-8'))
    if a.test:
        rise = song['rises'][0]['beat'] if song['rises'] else song['downbeat'] + 56
        a.from_beat = max(song['downbeat'], rise - 24)
        a.from_beat -= (a.from_beat - song['downbeat']) % 4
        a.to_beat = min(a.from_beat + 56, len(song['beats']) - 1)
    if a.full:
        a.from_beat = 0
        a.to_beat = max(i for i, t in enumerate(song['beats']) if t <= song['duration'] - 1.0)
    plan = build(a.work, a.logo, a.font, a.from_beat, a.to_beat, a.year, a.seed, a.title, a.church, a.motto,
                 mode='full' if a.full else 'test', ending=a.ending, template=a.template or None,
                 clip_sound=a.clip_sound)
    json.dump(plan, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    kinds = [s.get('trans') for s in plan['shots']]
    print(f'{len(plan["shots"])} shots; transitions:', ', '.join(f'{k}×{kinds.count(k)}' for k in sorted(set(kinds))))


if __name__ == '__main__':
    main()
