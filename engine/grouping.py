"""Picking a month's photos for the full-song video the way a person would.

  * events: photos taken hours apart are different events (an untrusted date joins the event it looks like)
  * scenes: inside an event, photos that look alike and were taken close together are one scene
    (the meal, the game, the group photo), so the video shows one kind of moment at a time
  * near-duplicates (bursts, the same pose twice) keep only the best one
  * the number of photos comes from the music; scenes share it, and inside a scene the picks are
    good and different from each other (wide and close, portrait and landscape)
  * order: events by date, scenes by time, photos by time; the month's video sits next to its event
"""
import os
from datetime import datetime

import cv2
import numpy as np

import tools

EVENT_GAP_H = 2.0          # hours between photos that start a new event
DUP_SECONDS = 90           # photos this close in time that look alike are the same shot
DUP_DIST = .34             # look-alike distance for near-duplicates
SCENE_DIST = .70           # look-alike distance (with time) that still counts as one scene


def _time(it):
    if not it.get('date') or it.get('date_ok') is False:
        return None
    try:
        return datetime.fromisoformat(it['date']).timestamp()
    except ValueError:
        return None


def features(work, items):
    """A small look-alike signature per item: colour mix (HSV histogram) plus a coarse colour layout."""
    out = {}
    for it in items:
        name = os.path.splitext(it['file'])[0] + '.jpg'
        img = None
        for p in (os.path.join(work, 'thumbs', name), os.path.join(work, 'media', it['file'])):
            if os.path.exists(p) and not p.endswith('.mp4'):
                img = tools.imread(p)
                if img is not None:
                    break
        if img is None:
            out[it['file']] = None; continue
        img = cv2.resize(img, (96, 72), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1, 2], None, [8, 3, 3], [0, 180, 0, 256, 0, 256]).ravel()
        h = np.sqrt(h / max(h.sum(), 1))                      # Hellinger: distances between 0 and ~1.4
        lab = cv2.cvtColor(cv2.resize(img, (4, 3), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
        lay = lab.reshape(-1).astype(np.float32) / 255.0
        out[it['file']] = np.concatenate([h, .8 * lay])
    return out


def _dist(fa, fb):
    if fa is None or fb is None:
        return 1.0
    return float(np.linalg.norm(fa - fb)) / 1.6


def _hamming(a, b):
    return sum(x != y for x, y in zip(a, b))


def events(items, feats):
    """Lists of items, one per event, in date order."""
    names = list(dict.fromkeys(i.get('event') for i in sorted(items, key=lambda x: x['order'])))
    if len(names) > 1:                              # folders named by event: never mixed with each other
        return [g for n in names for g in events([i for i in items if i.get('event') == n], feats)]
    timed = sorted([i for i in items if _time(i) is not None], key=_time)
    groups, last = [], None
    for it in timed:
        t = _time(it)
        if last is None or t - last > EVENT_GAP_H * 3600:
            groups.append([])
        groups[-1].append(it); last = t
    for it in [i for i in items if _time(i) is None]:   # untrusted date: the event it looks most like
        best, bd = None, 1e9
        for g in groups:
            d = np.mean(sorted(_dist(feats[it['file']], feats[x['file']]) for x in g)[:5])
            if d < bd:
                best, bd = g, d
        if best is not None and bd < SCENE_DIST:
            best.append(it)
        else:
            groups.append([it])
    groups.sort(key=lambda g: np.median([x['order'] for x in g]))
    return groups


def scenes(event, feats):
    """Split one event into scenes (look alike and close in time); each scene in time order."""
    ev = sorted(event, key=lambda x: x['order'])
    n = len(ev)
    if n < 6:
        return [ev]
    ts = [_time(x) for x in ev]
    D = np.zeros((n, n))
    for a in range(n):
        for b in range(a + 1, n):
            d = _dist(feats[ev[a]['file']], feats[ev[b]['file']])
            if ts[a] is not None and ts[b] is not None:
                d += min(abs(ts[a] - ts[b]) / 3600.0, 2.0) * .08    # same kind of scene gathers even hours apart
            else:
                d += min(abs(a - b) / n, 1.0) * .2
            D[a, b] = D[b, a] = d
    from scipy.cluster.hierarchy import linkage, fcluster
    from scipy.spatial.distance import squareform
    lab = fcluster(linkage(squareform(D, checks=False), 'average'), SCENE_DIST, 'distance')
    groups = {}
    for it, l in zip(ev, lab):
        groups.setdefault(l, []).append(it)
    out = list(groups.values())
    # tiny scenes (one or two photos) join the scene they look most like
    big = [g for g in out if len(g) >= 3] or out
    for g in [g for g in out if len(g) < 3 and g not in big]:
        tgt = min(big, key=lambda h: np.mean([D[ev.index(a), ev.index(b)] for a in g for b in h]))
        tgt.extend(g)
    for g in big:
        g.sort(key=lambda x: x['order'])
    # the earliest scene first, then always the scene that looks most like the last one (like next to like)
    cen = [np.mean([feats[x['file']] for x in g if feats[x['file']] is not None] or [np.zeros(1)], axis=0) for g in big]
    left = sorted(range(len(big)), key=lambda i: np.median([x['order'] for x in big[i]]))
    chain = [left.pop(0)]
    while left:
        last = cen[chain[-1]]
        nxt = min(left, key=lambda i: float(np.linalg.norm(cen[i] - last)) if cen[i].shape == last.shape else 9)
        left.remove(nxt); chain.append(nxt)
    return [big[i] for i in chain]


def drop_duplicates(scene, feats, quality):
    """Bursts and repeats: keep the best of photos taken moments apart that look alike."""
    kept = []
    for it in sorted(scene, key=quality, reverse=True):
        t = _time(it)
        dup = False
        for k in kept:
            tk = _time(k)
            gap = abs(t - tk) if t is not None and tk is not None else None
            d = _dist(feats[it['file']], feats[k['file']])
            if (_hamming(it['phash'], k['phash']) <= 18 or d < DUP_DIST * .75
                    or (gap is not None and gap <= DUP_SECONDS and d < DUP_DIST)
                    or (gap is not None and gap <= 10 and d < .55)):      # seconds apart: the same moment
                dup = True; break
        if not dup:
            kept.append(it)
    return sorted(kept, key=lambda x: x['order'])


def _diverse(scene, k, feats, quality):
    """k good photos that differ from each other (MMR); in time order."""
    if k <= 0:
        return []
    if k >= len(scene):
        return list(scene)
    q = {x['file']: quality(x) for x in scene}
    qs = np.array(list(q.values()))
    lo, hi = qs.min(), max(qs.max(), qs.min() + 1e-6)
    qn = {f: (v - lo) / (hi - lo) for f, v in q.items()}
    # blurry or dark photos only when the scene has nothing better
    good = [x for x in scene if qn[x['file']] >= .3 and x['sharp'] >= 90]
    if len(good) >= k:
        scene = good
    chosen = [max(scene, key=lambda x: q[x['file']])]
    while len(chosen) < k:
        def score(x):
            md = min(_dist(feats[x['file']], feats[c['file']]) for c in chosen)
            shape = .15 if any((c['h'] > c['w']) != (x['h'] > x['w']) for c in chosen[-2:]) else 0
            return .65 * qn[x['file']] + .35 * min(md / .5, 1.0) + shape
        chosen.append(max((x for x in scene if x not in chosen), key=score))
    return sorted(chosen, key=lambda x: x['order'])


def _share(sizes, n):
    """n photos shared among scenes of these sizes (more for bigger scenes, but not in proportion)."""
    m = len(sizes)
    if n <= 0:
        return [0] * m
    if n < m:                                   # fewer photos than scenes: the biggest scenes get one each
        top = set(sorted(range(m), key=lambda i: -sizes[i])[:n])
        return [1 if i in top else 0 for i in range(m)]
    w = np.sqrt(np.array(sizes, float))
    quota = [1] * m
    left = n - m
    while left > 0:
        room = [i for i in range(m) if quota[i] < sizes[i]]
        if not room:
            break
        i = max(room, key=lambda i: w[i] / quota[i])
        quota[i] += 1; left -= 1
    return quota


def month_groups(work, items, quality):
    """The month as a list of events, each a list of scenes (near-duplicates already gone)."""
    feats = features(work, items)
    evs = []
    for ev in events(items, feats):
        evs.append([s for s in (drop_duplicates(sc, feats, quality) for sc in scenes(ev, feats)) if s])
    return evs, feats


def select(groups, feats, n, quality):
    """n photos from the month's events and scenes, grouped and in order."""
    flat = [sc for ev in groups for sc in ev]
    sizes = [len(sc) for sc in flat]
    total = sum(sizes)
    if n >= total:
        return [x for sc in flat for x in sc]
    quota = _share(sizes, n)
    return [x for sc, k in zip(flat, quota) for x in _diverse(sc, k, feats, quality)]


def event_of(groups, video):
    """Index of the event a video belongs to (nearest in time, else in order)."""
    tv = _time(video)
    best, bd = 0, 1e18
    for i, ev in enumerate(groups):
        xs = [x for sc in ev for x in sc]
        if not xs:
            continue
        if tv is not None and any(_time(x) is not None for x in xs):
            d = min(abs(tv - _time(x)) for x in xs if _time(x) is not None)
        else:
            d = min(abs(video.get('order', 0) - x['order']) for x in xs) * 1e6
        if d < bd:
            best, bd = i, d
    return best


def order_key(groups):
    """Sort key that puts a month's photos and videos in showing order: events by date, photos of an event in
    their scene order, a video right after the photos of its event, and a video from a moment with no photos
    (an event of its own) at its place in time."""
    pos, ev_of, ev_t, spans = {}, {}, [], []
    k = 0
    for i, ev in enumerate(groups):
        xs = [x for sc in ev for x in sc]
        for x in xs:
            pos[x['file']] = k; ev_of[x['file']] = i; k += 1
        ts = [t for t in (_time(x) for x in xs) if t is not None]
        spans.append((min(ts), max(ts)) if ts else None)
    last = None
    for i, sp in enumerate(spans):                # an event without dates sits just after the one before it
        t = sp[0] if sp else (last + 1 if last is not None else None)
        ev_t.append(t)
        last = t if t is not None else last
    timed = all(t is not None for t in ev_t)
    gap = EVENT_GAP_H * 3600

    def key(it):
        if it['file'] in pos:
            i = ev_of[it['file']]
            return (ev_t[i] if timed else i, 0, pos[it['file']])
        tv = _time(it)
        if timed and tv is not None:
            near = [(min(abs(tv - sp[0]), abs(tv - sp[1])) if not (sp[0] <= tv <= sp[1]) else 0, i)
                    for i, sp in enumerate(spans) if sp]
            d, i = min(near) if near else (1e18, 0)
            if d <= gap:
                return (ev_t[i], 1, tv)
            return (tv, -1, 0)                     # a moment of its own
        i = event_of(groups, it) if groups else 0
        return (ev_t[i] if timed else i, 1, it.get('order', 0))
    return key


def lone_moments(groups, videos):
    """How many separate moments (2 hours apart) the videos show that no photo of the month shows."""
    key = order_key(groups)
    ts = sorted(key(v)[0] for v in videos if key(v)[1] == -1)
    return sum(1 for a, b in zip([None] + ts, ts) if a is None or b - a > EVENT_GAP_H * 3600)
