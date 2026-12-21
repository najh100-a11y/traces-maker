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

def main_clip(cand):
    """The month's clip for a whole bar: bright, sharp, long enough, people in it; dark clips last."""
    return max(cand, key=lambda v: min(v['duration'], 4) / 4 + min(v['bright'], 110) / 110
               + min(v['sharp'], 400) / 800 + (.3 if v['faces'] else 0) - (1 if v['bright'] < 50 else 0),
               default=None)


def usable_clips(videos, full):
    """Whole song: no people and little detail (sky, floor) or too dark: leave it out."""
    if not full:
        return list(videos)
    return [v for v in videos if (v['faces'] or v['sharp'] >= 300) and v['bright'] >= 50]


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


def month_slots(song, m0, m1, has_clip, rnd, dense=0, clip_beats=None, clip_frac=None, grid=False):
    """Beat slots for one month: (beat, length, kind).
    dense 0: the approved pace (quiet 2 beats, loud 1-2 beats); used when there are enough photos.
    dense 1: quiet one bar, loud 2 beats.  dense 2: one bar each (few photos for a long song)."""
    clip_len = 4 if level_at(song, m0) > 0 else 2
    if clip_beats:                                    # a clip with its sound on gets longer, to be heard
        clip_len = max(clip_len, clip_beats)
    clip_at = None
    if has_clip and m1 - m0 >= clip_len + 4:
        clip_at = m1 - clip_len - (2 if m1 - m0 >= 12 else 0)
        if clip_frac is not None:                     # full song: next to its own event, on a bar line, clear of run-ups
            down = song['downbeat']
            cands = [b for b in range(m0 + 4, m1 - clip_len + 1) if (b - down) % 4 == 0
                     and not any(x - 8 <= b + k < x + 2 for x in lifts(song) for k in range(clip_len))]
            if cands:
                clip_at = min(cands, key=lambda b: abs(b - (m0 + clip_frac * (m1 - m0))))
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
        if grid and n == 2 and (b - song['downbeat']) % 2:
            n = 1                                     # full song: two-beat photos start on beat 1 or 3
        n = min(n, limit)
        slots.append((b, n, 'photo')); b += n
    return slots


# ---------- full song: the approved pace, plus a run-up of faster cuts before the song lifts ----------
BUILD = [0, 2, 4, 5, 6, 7, 7.5]                       # new photos in the 8 beats before a lift: faster and faster


def lifts(song):
    """Beats where the song lifts: sudden openings, and bars that step up to a louder level and stay there."""
    bars = song['bars']
    out = {r['beat'] for r in song.get('rises', [])}
    for k in range(1, len(bars) - 2):
        lv = bars[k]['level']
        if lv > bars[k - 1]['level'] and bars[k + 1]['level'] >= lv and bars[k + 2]['level'] >= lv:
            out.add(bars[k]['beat'])
    return sorted(out)


def full_month_slots(song, m0, m1, has_clip, rnd, supply, clip_beats=None, clip_frac=None):
    """The approved month pace (on the beat grid), with three changes for the whole song:
    the clip sits next to its own event (clip_frac); the 8 beats before each lift bring new photos faster and
    faster (2, 2, 1, 1, 1, then two half beats); and when there are fewer photos than the approved pace needs,
    neighbouring cuts are joined only where needed (one-beat pairs in middle bars first, then quiet bars,
    then loud bars), spread over the month, never inside a run-up."""
    slots = month_slots(song, m0, m1, has_clip, rnd, 0, clip_beats=clip_beats, clip_frac=clip_frac, grid=True)
    clip = next(((b, n) for b, n, k in slots if k == 'clip'), None)
    runups = []
    for L in lifts(song):
        if not (m0 <= L - 8 and L <= m1):
            continue
        if clip and clip[0] < L + 1 and clip[0] + clip[1] > L - 8:
            continue                                  # the clip plays through here: leave it
        runups.append(L)
        keep = [x for x in slots if not (L - 8 <= x[0] < L)]
        starts = {x[0] for x in keep}
        add = [(L - 8 + k, 0, 'photo') for k in BUILD]
        if L < m1 and L not in starts:
            add.append((L, 0, 'photo'))
        slots = sorted(keep + add)
    fix = lambda sl: [(b, (sl[i + 1][0] if i + 1 < len(sl) else m1) - b, k) for i, (b, n, k) in enumerate(sl)]
    slots = fix(slots)
    down = song['downbeat']
    in_run = lambda b: any(L - 8 <= b < L for L in runups)
    for size, levels in ((1, (1,)), (1, (2,)), (2, (0,)), (2, (1,)), (2, (2,)), (4, (0, 1, 2))):
        excess = sum(1 for x in slots if x[2] == 'photo') - supply
        if excess <= 0:
            break
        # pairs of neighbouring photo cuts of this size that make one cut on the grid
        cands = [i for i in range(len(slots) - 1)
                 if slots[i][2] == slots[i + 1][2] == 'photo' and slots[i][1] == slots[i + 1][1] == size
                 and (slots[i][0] - down) % (2 * size) == 0 and level_at(song, slots[i][0]) in levels
                 and not in_run(slots[i][0]) and not in_run(slots[i + 1][0]) and slots[i][0] != m0]
        pick_ = []
        for i in cands:                               # no overlapping pairs
            if not pick_ or i > pick_[-1] + 1:
                pick_.append(i)
        if len(pick_) > excess:                       # spread the joins over the month
            pick_ = [pick_[int(k * len(pick_) / excess)] for k in range(excess)]
        drop = {i + 1 for i in pick_}
        slots = fix([x for i, x in enumerate(slots) if i not in drop])
    return slots


# ---------- the music: the whole song, or a stretch of it that fades out ----------
FADE_BEATS = 12                                       # a song cut short fades out over its last three bars


def bar_beats(song):
    """Beats that start a bar (on the downbeat grid)."""
    d = song['downbeat']
    return [b for b in range(d, len(song['beats'])) if (b - d) % 4 == 0]


def snap_bar(song, t):
    """The bar start nearest to t seconds."""
    B = song['beats']
    return min(bar_beats(song), key=lambda b: abs(B[b] - t))


def instrumental(song):
    """Per bar, how sure we are that nobody sings (0..1), from the analysis' voice measure."""
    v = np.array(song.get('vocal') or [], float)
    if not len(v):
        return np.zeros(len(song['bars']))
    ref = float(np.median(v))
    return np.clip((ref * 1.05 - v) / (ref * .55), 0, 1)


def suggest_cut(song, lo=180.0, hi=240.0):
    """A stretch between lo and hi seconds long: from the start of the song (the logo lands on its first beat)
    to a bar where the fade-out falls on an interlude (no singing) and the song steps down into a new part,
    so it ends like the song itself pauses there. Returns (first_beat, last_beat)."""
    B, bars = song['beats'], song['bars']
    last = max(i for i, t in enumerate(B) if t <= song['duration'] - 1.0)
    if B[last] <= hi:
        return 0, last
    lv = {b['beat']: b['level'] for b in bars}
    inst = {b['beat']: x for b, x in zip(bars, instrumental(song))}
    db = {b['beat']: b['db'] for b in bars}
    lift = set(lifts(song))
    d = song['downbeat']
    mean = lambda f, ks: float(np.mean([f.get(k, 0) for k in ks]))
    best, bs = None, -1e9
    for e in bar_beats(song):
        if not (lo <= B[e] <= hi) or e > last:
            continue
        before, after = [e - 4 * k for k in (1, 2)], [e + 4 * k for k in (0, 1)]
        fade = [e - 4 * k for k in (1, 2, 3)]          # the bars the fade-out covers
        sc = 2.0 * mean(inst, fade)                    # fade over an interlude, not over someone singing
        if mean(lv, before) > mean(lv, after) or mean(db, before) - mean(db, after) > 3:
            sc += 1.0                                  # the song steps down into a new part here
        if e in lift:
            sc += .3
        if (e - d) % 16 == 0:
            sc += .3
        sc -= abs(B[e] - (lo + hi) / 2) / (hi - lo) * .6   # a little toward the middle of the range
        if sc > bs:
            best, bs = e, sc
    return 0, best if best is not None else snap_bar(song, (lo + hi) / 2)


def build(work, logo, font, b0, b1, year, seed, title, church, motto, mode='test', ending='', template=None,
          clip_sound=False, cut=False):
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
            cap = int(min(160, max(40, (b1 - b0) // 4)))   # a shorter video gets a smaller arch
            n_cells = len(scenes.arch_layout(min(cap, max(40, len(allp))))[1])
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
    if full:
        # each month's main clip, and its other clips (look-alikes gone) that can stand in for photos
        main_vid, extras = {}, {}
        for m in months:
            cand = usable_clips(videos[m], True)
            main_vid[m] = main_clip(cand)
            rest = [v for v in cand if v is not main_vid[m]]
            if rest:
                fv = grouping.features(work, rest)
                rest = grouping.drop_duplicates(rest, fv, quality)
            extras[m] = sorted(rest, key=lambda v: v['order'])
        # beats follow what will be shown: photos, the main clip (a bar, like two photos) and the other clips,
        # never more of those than the month has photos (a month of videos does not swallow the song)
        counts = [len(photos[m]) + (2 if main_vid[m] else 0) + min(len(extras[m]), len(photos[m]) + 2)
                  for m in months]
    else:
        counts = [len(photos[m]) + 3 * len(videos[m]) for m in months]
    spans = month_spans(months, counts, body0, body1)
    recent = []
    for (m, m0, m1) in spans:
        # a bright, sharp clip long enough for a bar; dark clips (night, fireworks) last
        vid = main_vid[m] if full else main_clip(usable_clips(videos[m], False))
        sound_beats = None
        if clip_sound and vid is not None and vid.get('audio'):
            beat_s = (song['beats'][-1] - song['beats'][0]) / (len(song['beats']) - 1)
            sound_beats = min(8, int((vid['duration'] - .3) / beat_s) // 2 * 2) or None
        # the quickest pace this month's photos can fill without repeating
        if full:
            evs = [ev for ev, _ in groups[m]]
            feats = groups[m][0][1] if groups[m] else {}
            key = grouping.order_key(evs)
            ext = extras[m]
            # the main clip goes where it falls among the month's photos and clips (right after its own event)
            mat = photos[m] + ext
            kv = key(vid) if vid is not None else None
            if kv is not None and kv[1] == 1:         # the bar-long clip closes its event, after its other clips
                kv = (kv[0], 2, kv[2])
            before = sum(1 for x in mat if kv is not None and key(x) < kv)
            clip_frac = before / len(mat) if mat and before < len(mat) else None
            slots = full_month_slots(song, m0, m1, vid is not None, random.Random(seed * 1000 + m * 10),
                                     len(photos[m]) + len(ext), clip_beats=sound_beats, clip_frac=clip_frac)
            n_slots = sum(1 for x in slots if x[2] == 'photo')
            ci = next((k for k, s_ in enumerate(slots) if s_[2] == 'clip'), len(slots))
            side_slots = [sum(1 for s_ in slots[:ci] if s_[2] == 'photo'), sum(1 for s_ in slots[ci:] if s_[2] == 'photo')]
            if kv is None:
                side_slots = [n_slots, 0]
            before_main = (lambda x: kv is None or key(x) < kv)
            pools = [([x for x in photos[m] if before_main(x)], [v for v in ext if before_main(v)]),
                     ([x for x in photos[m] if not before_main(x)], [v for v in ext if not before_main(v)])]
            # photos first; the other clips stand in where photos run short, and a moment shown only on video
            # still gets its clips
            ext_used, n_photo = [], []
            for (ph, ex), k in zip(pools, side_slots):
                n_ext = min(len(ex), max(k - len(ph), grouping.lone_moments(evs, ex) if ex else 0), max(k, 0))
                ext_used += [ex[int(j * len(ex) / n_ext)] for j in range(n_ext)] if n_ext else []
                n_photo.append(max(0, k - n_ext))
            print(f'month {m}: beats {m0}-{m1}, {len(photos[m])} photos, {len(ext_used)} short clips, '
                  f'{n_slots} used')
        else:
            for dense in (0, 1, 2):
                slots = month_slots(song, m0, m1, vid is not None, random.Random(seed * 1000 + m * 10 + dense), dense,
                                    clip_beats=sound_beats)
                if sum(1 for s in slots if s[2] == 'photo') <= len(photos[m]):
                    break
        need = sum(1 for s in slots if s[2] == 'photo') + 2
        if full:
            # as many photos as the music asks for, scene by scene; those before the main clip come before it
            # (one spare photo a side, for a pair of portraits)
            evs_a = [ev for ev in evs if before_main(next(x for sc in ev for x in sc))]
            evs_b = [ev for ev in evs if ev not in evs_a]
            sel_a = grouping.select(evs_a, feats, n_photo[0] + 1, quality)
            sel_b = grouping.select(evs_b, feats, n_photo[1] + 1, quality)
            queue = sorted(sel_a + [v for v in ext_used if before_main(v)], key=key)
            queue_after = sorted(sel_b + [v for v in ext_used if not before_main(v)], key=key)
        else:
            queue = pick(photos[m], need)
            queue_after = None
        loud_start = level_at(song, m0) > 0 and len(shots) > 1
        split_done, punch_done = False, False
        lift_beats = set(lifts(song)) if full else set()
        for si, (beat, n, kind) in enumerate(slots):
            if kind == 'clip':
                if full:                              # what comes after the main clip, after it
                    queue = queue_after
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
                    continue                          # full song: the photo before simply stays longer
                queue = list(photos[m])               # go round the month again
                if not queue:
                    continue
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
                j = next((j for j, it in enumerate(queue[:2]) if it['kind'] == 'photo' and is_full(it)), 0)
                queue.insert(0, queue.pop(j))
            # half a beat is too short for a clip: the next photo if it is right there, else the shot before stays
            if queue[0]['kind'] == 'video' and n < 1:
                if len(queue) > 1 and queue[1]['kind'] == 'photo':
                    queue.insert(0, queue.pop(1))
                elif len(shots) > 1:
                    continue
            it = queue[0]
            if it['kind'] == 'video':                 # a short clip standing in for a photo (no sound)
                queue.pop(0)
                need_s = song['beats'][min(int(beat + max(n, 1)), len(song['beats']) - 1)] - song['beats'][int(beat)] + .4
                start = round(max(0.0, it['duration'] - need_s) * .35, 2)
                if tr != 'flash' and not first:
                    tr = choose_trans(['leak', 'zoom', 'spin', 'whipL', 'whipR'] if n >= 2 else POOL1, recent, rnd)
                shots.append(dict(beat=beat, kind='clip', src=it['file'], **{'from': start},
                                  layout='portrait' if is_portrait(it) else 'full', month=m, trans=tr))
                recent.append(tr); continue
            # two portraits side by side
            if (not first and n >= 2 and not split_done and len(queue) > 1
                    and is_portrait(it) and queue[1]['kind'] == 'photo' and is_portrait(queue[1])):
                a, b = queue.pop(0), queue.pop(0)
                shots.append(dict(beat=beat, kind='split', month=m, trans='split',
                                  src=[[a['file'], *focus(a)], [b['file'], *focus(b)]]))
                split_done = True; recent.append('split'); continue
            queue.pop(0)
            fx, fy = focus(it)
            shot = dict(beat=beat, src=it['file'], month=m, trans=tr, fx=fx, fy=fy)
            # in loud bars a two-beat face photo becomes a pop, then a punch-in on the face
            face = big_face(it)
            if face and not punch_done and n == 2 and not first and level_at(song, beat) > 0:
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
                font=os.path.abspath(font), year=year, first_beat=b0, last_beat=b1,
                fade_beat=b1 - (FADE_BEATS if cut else 3), tail=.9 if not cut else 1.5,
                preroll=round(min(1.0, song['beats'][b0]), 3) if full else 0.0, mode=mode,
                **({'fade_in': round(min(1.0, song['beats'][b0]), 3)} if full and b0 > 0 else {}),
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
    ap.add_argument('--music-range', default='',
                    help="full mode: 'LO-HI' seconds; the song is cut at an interlude in that range and fades out")
    ap.add_argument('--music-start', type=float, default=None, help='full mode: the music starts here (seconds)')
    ap.add_argument('--music-end', type=float, default=None, help='full mode: the music fades out by here (seconds)')
    a = ap.parse_args()
    song = json.load(open(os.path.join(a.work, 'song.json'), encoding='utf-8'))
    if a.test:
        rise = song['rises'][0]['beat'] if song['rises'] else song['downbeat'] + 56
        a.from_beat = max(song['downbeat'], rise - 24)
        a.from_beat -= (a.from_beat - song['downbeat']) % 4
        a.to_beat = min(a.from_beat + 56, len(song['beats']) - 1)
    cut = False
    if a.full:
        last = max(i for i, t in enumerate(song['beats']) if t <= song['duration'] - 1.0)
        a.from_beat, a.to_beat = 0, last
        if a.music_start is not None or a.music_end is not None:     # the stretch the user chose, on bar lines
            if a.music_start:
                a.from_beat = snap_bar(song, a.music_start)
            if a.music_end is not None and a.music_end < song['duration'] - 1.0:
                a.to_beat = min(snap_bar(song, a.music_end), last)
        elif a.music_range:
            lo, hi = (float(x) for x in a.music_range.split('-'))
            a.from_beat, a.to_beat = suggest_cut(song, lo, hi)
        if a.to_beat - a.from_beat < 64:              # at least 16 bars: intro, cover, a month, the ending
            a.to_beat = min(last, a.from_beat + 64)
        cut = a.to_beat < last - 4
        B = song['beats']
        print(f'music {B[a.from_beat]:.1f}s - {B[a.to_beat]:.1f}s ({B[a.to_beat] - B[a.from_beat]:.0f}s)'
              f'{", fading out" if cut else ""}')
    plan = build(a.work, a.logo, a.font, a.from_beat, a.to_beat, a.year, a.seed, a.title, a.church, a.motto,
                 mode='full' if a.full else 'test', ending=a.ending, template=a.template or None,
                 clip_sound=a.clip_sound, cut=cut)
    json.dump(plan, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    kinds = [s.get('trans') for s in plan['shots']]
    print(f'{len(plan["shots"])} shots; transitions:', ', '.join(f'{k}×{kinds.count(k)}' for k in sorted(set(kinds))))


if __name__ == '__main__':
    main()
