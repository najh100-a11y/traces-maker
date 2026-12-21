"""Beat-synced photo/video montage renderer (prototype engine).

Renders a plan of shots aligned to the song's beats into an MP4 with the song.
Layouts are chosen from each photo's shape and resolution; every cut, pop,
flash and transition lands on a beat.
"""
import cv2, numpy as np, json, re, subprocess, math, os, sys
from tools import FFMPEG, progress, imread, imwrite, VideoReader
import io
import scenes
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H, FPS = 1920, 1080, 30
K = 1.15                                   # plate oversize for push/pan without upscaling
# set from the plan in run(): media folder, font, song audio, beat times
PHOTOS = CLIPS = FONT = SONG = None
YEAR = 2026
GREEN = np.array([0x37, 0x42, 0x0C], np.uint8)          # #0C4237 in BGR
WHEAT = (0xEB, 0xCF, 0x96)                               # RGB
LABEL = (0xF6, 0xE2, 0x5A)                               # RGB yellow like the 2025 labels
Wp, Hp = int(W * K), int(H * K)

beats = None


def beat_time(b):
    """Time of a (possibly fractional) beat number, from the start of the video."""
    return float(np.interp(b, np.arange(len(beats)), beats)) - T0


# ---------- easing ----------
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x

def eob(x, s=1.70158):
    x = clamp(x) - 1
    return x * x * ((s + 1) * x + s) + 1

def eio(x):
    x = clamp(x)
    return 4 * x ** 3 if x < .5 else 1 - (-2 * x + 2) ** 3 / 2

def ein(x):
    return clamp(x) ** 3

def eout(x):
    return 1 - (1 - clamp(x)) ** 3


# ---------- image helpers ----------
def cover(img, tw, th, fx=.5, fy=.5):
    h, w = img.shape[:2]
    s = max(tw / w, th / h)
    nw, nh = max(tw, int(round(w * s))), max(th, int(round(h * s)))
    r = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    x = int(clamp(fx * nw - tw / 2, 0, nw - tw))
    y = int(clamp(fy * nh - th / 2, 0, nh - th))
    return r[y:y + th, x:x + tw]

def fit(img, tw, th):
    h, w = img.shape[:2]
    s = min(tw / w, th / h)
    return cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)

def blurbg(img, tw, th):
    small = cover(img, 240, 135)
    small = cv2.GaussianBlur(small, (0, 0), 4)
    big = cv2.resize(small, (tw, th), interpolation=cv2.INTER_CUBIC)
    tint = np.empty_like(big); tint[:] = GREEN
    return cv2.addWeighted(big, .42, tint, .35, 0)

def drop_shadow(canvas, mask, off=(0, 16), sigma=22, strength=.6):
    """Darken canvas under a soft, offset copy of mask (float 0..1, canvas size)."""
    sm = cv2.resize(mask, (canvas.shape[1] // 4, canvas.shape[0] // 4), interpolation=cv2.INTER_AREA)
    sm = cv2.GaussianBlur(sm, (0, 0), sigma / 4)
    sm = cv2.resize(sm, (canvas.shape[1], canvas.shape[0]), interpolation=cv2.INTER_LINEAR)
    M = np.float32([[1, 0, off[0]], [0, 1, off[1]]])
    sm = cv2.warpAffine(sm, M, (canvas.shape[1], canvas.shape[0]))
    return (canvas.astype(np.float32) * (1 - strength * sm[..., None])).astype(np.uint8)

def place(canvas, img, angle=0.0, border=0):
    """Paste img centred on canvas, optionally rotated with a white border and a shadow."""
    if border:
        img = cv2.copyMakeBorder(img, border, border, border, border, cv2.BORDER_CONSTANT, value=(250, 250, 250))
    ch, cw = canvas.shape[:2]
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    M[0, 2] += cw / 2 - w / 2
    M[1, 2] += ch / 2 - h / 2
    warped = cv2.warpAffine(img, M, (cw, ch), flags=cv2.INTER_LINEAR)
    m = cv2.warpAffine(np.ones((h, w), np.float32), M, (cw, ch), flags=cv2.INTER_LINEAR)
    canvas = drop_shadow(canvas, m)
    m3 = m[..., None]
    return (canvas.astype(np.float32) * (1 - m3) + warped.astype(np.float32) * m3).astype(np.uint8)


# ---------- plates (one prepared picture per shot) ----------
def layout_of(img, forced=None):
    if forced:
        return forced
    h, w = img.shape[:2]
    if h > w * 1.05:
        return 'portrait'
    if w < 1400:
        return 'card'
    return 'full'

def build_plate(img, layout, fx=.5, fy=.5, angle=0.0):
    if layout == 'full':
        return cover(img, Wp, Hp, fx, fy)
    if layout == 'portrait':
        c = blurbg(img, Wp, Hp)
        return place(c, fit(img, Wp, int(Hp * .9)))
    if layout == 'card':
        c = blurbg(img, Wp, Hp)
        return place(c, fit(img, int(Wp * .66), int(Hp * .74)), angle=angle, border=14)
    raise ValueError(layout)

def build_split(a, b):
    gap = 12
    hw = (Wp - gap) // 2
    c = np.empty((Hp, Wp, 3), np.uint8); c[:] = GREEN
    c[:, :hw] = cover(a[0], hw, Hp, *a[1:])
    c[:, Wp - hw:] = cover(b[0], hw, Hp, *b[1:])
    return c


# ---------- text ----------
_FONT_BYTES = {}


def text_sprite(txt, size, color, shadow=.75):
    if FONT not in _FONT_BYTES:                       # read once; works with any path on Windows
        with open(FONT, 'rb') as f:
            _FONT_BYTES[FONT] = f.read()
    font = ImageFont.truetype(io.BytesIO(_FONT_BYTES[FONT]), size)
    l, t, r, b = font.getbbox(txt)
    pad = int(size * .4)
    w, h = r - l + 2 * pad, b - t + 2 * pad
    layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    if shadow:
        s = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        o = max(2, size // 22)
        ImageDraw.Draw(s).text((pad - l + o, pad - t + o), txt, font=font, fill=(0, 0, 0, int(255 * shadow)))
        s = s.filter(ImageFilter.GaussianBlur(max(2, size * .07)))
        layer = Image.alpha_composite(layer, s)
    ImageDraw.Draw(layer).text((pad - l, pad - t), txt, font=font, fill=tuple(color) + (255,))
    a = np.array(layer)
    return np.dstack([a[..., 2], a[..., 1], a[..., 0], a[..., 3]])

def overlay(frame, spr, cx, cy, scale=1.0, alpha=1.0):
    if scale <= .02 or alpha <= .01:
        return
    s = spr if abs(scale - 1) < 1e-3 else cv2.resize(spr, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    h, w = s.shape[:2]
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    x1, y1 = x0 + w, y0 + h
    sx0, sy0 = max(0, -x0), max(0, -y0)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 <= x0 or y1 <= y0:
        return
    s = s[sy0:sy0 + (y1 - y0), sx0:sx0 + (x1 - x0)]
    a = s[..., 3:4].astype(np.float32) / 255 * alpha
    reg = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (reg * (1 - a) + s[..., :3].astype(np.float32) * a).astype(np.uint8)


# ---------- soft light background for title and ending ----------
rng = np.random.default_rng(7)
PARTS = [dict(x=rng.uniform(0, 480), y=rng.uniform(0, 270), r=rng.uniform(6, 26),
              vx=rng.uniform(-6, 6), vy=rng.uniform(-5, -1), a=rng.uniform(.12, .35)) for _ in range(26)]
VIG = None

def bokeh(t):
    global VIG
    q = np.empty((270, 480, 3), np.float32); q[:] = GREEN
    if VIG is None:
        yy, xx = np.mgrid[0:270, 0:480]
        d = np.sqrt(((xx - 240) / 240) ** 2 + ((yy - 135) / 135) ** 2)
        VIG = (1 - .45 * np.clip(d - .3, 0, 1))[..., None].astype(np.float32)
    wheat = np.array(WHEAT[::-1], np.float32)
    for p in PARTS:
        x = (p['x'] + p['vx'] * t) % 520 - 20
        y = (p['y'] + p['vy'] * t) % 310 - 20
        layer = np.zeros((270, 480), np.float32)
        cv2.circle(layer, (int(x), int(y)), int(p['r']), 1.0, -1, cv2.LINE_AA)
        q += layer[..., None] * (wheat - q) * p['a']
    q = cv2.GaussianBlur(q, (0, 0), 2.2) * VIG
    return cv2.resize(np.clip(q, 0, 255).astype(np.uint8), (W, H), interpolation=cv2.INTER_CUBIC)


# ---------- shots ----------
class Clip:
    def __init__(self, name, start):
        self.cap = VideoReader(os.path.join(CLIPS, name), start)
        self.fps = self.cap.fps
        self.start, self.cur, self.frame = start, -1, None

    def get(self, lt):
        idx = int(max(0.0, lt) * self.fps)
        while self.cur < idx:
            f = self.cap.read()
            if f is None:
                break
            self.cur += 1
            self.frame = f
        return self.frame


KB = [dict(z=(1.04, 1.10), p=(0, 0), q=(0, 0)),       # push in
      dict(z=(1.10, 1.04), p=(0, 0), q=(0, 0)),       # pull out
      dict(z=(1.08, 1.08), p=(.016, -.016), q=(0, 0)),  # pan left
      dict(z=(1.08, 1.08), p=(-.016, .016), q=(0, 0)),  # pan right
      dict(z=(1.08, 1.08), p=(0, 0), q=(.014, -.014))]  # drift up

CARDS = ('title', 'end', 'cover', 'mosaic')        # scenes without a month label
POP = {'pop': 1.18, 'flash': 1.26, 'punch': 1.08}
WIN = {'pop': (0, 0), 'flash': (0, 0), 'punch': (0, 0), 'cut': (0, 0),
       'whipL': (.12, .12), 'whipR': (.12, .12), 'whipU': (.12, .12), 'whipD': (.12, .12),
       'zoom': (.15, .18), 'spin': (.15, .18), 'glitch': (.1, .12), 'leak': (.25, .3),
       'split': (0, .36), 'fadein': (0, .5)}


class Shot:
    def __init__(self, spec, idx, t0):
        self.spec = spec
        self.kind = spec.get('kind', 'photo')
        self.start = float(np.interp(spec['beat'], np.arange(len(beats)), beats)) - t0   # beats may be halves
        self.trans = spec.get('trans', 'cut')
        self.pre, self.post = WIN[self.trans]
        self.month = spec.get('month')
        self.kb = KB[idx % len(KB)]
        self.plate, self.clip, self.idx = None, None, idx

    def load(self):
        if self.plate is not None or self.clip is not None or self.kind in ('title', 'end'):
            return
        spec, idx = self.spec, self.idx
        if self.kind == 'mosaic':
            if getattr(self, 'mosaic', None) is None:
                tiles = []
                for (src, fx, fy) in spec['tiles']:
                    im = imread(os.path.join(PHOTOS, src), cv2.IMREAD_REDUCED_COLOR_4)
                    tiles.append((im, fx, fy))
                fb = spec['fill_beat']
                self.mosaic = scenes.ArchMosaic(
                    tiles, [beat_time(fb + k / 4) for k in range(len(tiles))],
                    appear=self.start, ring=beat_time(spec['ring_beat']),
                    slide=(beat_time(spec['slide_beats'][0]), beat_time(spec['slide_beats'][1])))
            self.plate = True
            return
        if self.kind == 'cover':
            self.kb = dict(z=(1.04, 1.13), p=(0, 0), q=(0, 0))
        if self.kind in ('photo', 'cover'):
            img = imread(os.path.join(PHOTOS, spec['src']))
            lay = layout_of(img, spec.get('layout'))
            self.plate = build_plate(img, lay, spec.get('fx', .5), spec.get('fy', .5),
                                     spec.get('angle', (-2.2, 1.8, -1.4, 2.4)[idx % 4]))
            if 'zoom' in spec:                      # punch-in: tighter, steady
                z = spec['zoom']
                self.kb = dict(z=(z, z * 1.02), p=((.5 - spec['fx']) * z * .9,) * 2, q=((.5 - spec['fy']) * z * .9,) * 2)
        elif self.kind == 'split':
            a, b = spec['src']
            self.plate = build_split((imread(os.path.join(PHOTOS, a[0])), a[1], a[2]),
                                     (imread(os.path.join(PHOTOS, b[0])), b[1], b[2]))
        elif self.kind == 'clip':
            self.clip = Clip(spec['src'], spec.get('from', 0))
            self.clip_layout = spec.get('layout', 'full')

    def unload(self):
        self.plate = None
        if self.clip is not None:
            self.clip.cap.close()
            self.clip = None

    def plate_at(self, lt):
        self.load()
        if self.clip is None:
            return self.plate
        f = self.clip.get(lt)
        if f is None:
            f = np.zeros((H, W, 3), np.uint8); f[:] = GREEN
        if self.clip_layout == 'full':
            return cover(f, Wp, Hp)
        c = blurbg(f, Wp, Hp)
        fg = fit(f, Wp, int(Hp * .9))
        h, w = fg.shape[:2]
        y, x = (Hp - h) // 2, (Wp - w) // 2
        c = drop_shadow(c, np.pad(np.ones((h, w), np.float32), ((y, Hp - h - y), (x, Wp - w - x))))
        c[y:y + h, x:x + w] = fg
        return c

    def render(self, t, sc=1.0, rot=0.0, dx=0.0, dy=0.0):
        self.load()                                 # before reading self.kb (a punch-in sets it)
        lt = t - self.start
        if self.kind in ('title', 'end', 'mosaic', 'cover'):
            fr = self.render_card(t, lt)
            if sc != 1 or rot or dx or dy:
                M = cv2.getRotationMatrix2D((W / 2, H / 2), rot, sc)
                M[0, 2] += dx; M[1, 2] += dy
                fr = cv2.warpAffine(fr, M, (W, H), borderMode=cv2.BORDER_REFLECT)
            return fr
        return self.render_photo(t, lt, sc, rot, dx, dy)

    def render_photo(self, t, lt, sc=1.0, rot=0.0, dx=0.0, dy=0.0):
        p = clamp(lt / self.dur)
        e = eio(p) * .35 + p * .65
        z = self.kb['z'][0] + (self.kb['z'][1] - self.kb['z'][0]) * e
        px = self.kb['p'][0] + (self.kb['p'][1] - self.kb['p'][0]) * e
        py = self.kb['q'][0] + (self.kb['q'][1] - self.kb['q'][0]) * e
        soft = self.spec.get('soft')                # a plain cut-in: no pop, no shake
        if self.trans in POP and not soft and 0 <= lt < .3:
            s0 = POP[self.trans]
            z *= s0 + (1 - s0) * eob(lt / .3)
        if self.trans in ('flash', 'punch') and not soft and 0 <= lt < .3:
            amp = 14 if self.trans == 'flash' else 9
            dx += amp * math.exp(-lt / .07) * math.sin(lt * 95)
            dy += amp * .6 * math.exp(-lt / .07) * math.cos(lt * 80)
        z *= sc
        plate = self.plate_at(lt)
        ph, pw = plate.shape[:2]
        M = cv2.getRotationMatrix2D((pw / 2, ph / 2), rot, z * W / pw)
        M[0, 2] += W / 2 - pw / 2 + px * W + dx
        M[1, 2] += H / 2 - ph / 2 + py * H + dy
        return cv2.warpAffine(plate, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

    def render_card(self, t, lt):
        if self.kind == 'cover':                    # group photo with a see-through title plate
            fr = self.render_photo(t, lt)
            if self.texts:
                pt = t - self.texts[0][0]
                if pt >= 0:
                    x0, y0, x1, y1 = self.spec['panel']
                    fr = scenes.panel(fr, x0, y0, x1, y1, .62 * clamp(pt / .3))
        else:
            fr = bokeh(t)
            if self.kind == 'mosaic':
                self.mosaic.draw(fr, t)
        for (bt, spr, cx, cy, opts) in self.texts:
            tt = t - bt
            if tt >= 0:
                if opts.get('burst'):
                    fr = scenes.burst(fr, cx, cy, tt)
                overlay(fr, spr, cx, cy, scale=max(0.0, eob(tt / .32)), alpha=clamp(tt / .12))
        return fr


# ---------- transitions ----------
LEAK = None

def leak_img():
    global LEAK
    if LEAK is None:
        yy, xx = np.mgrid[0:270, 0:480].astype(np.float32)
        a = np.exp(-(((xx - 60) / 220) ** 2 + ((yy - 40) / 160) ** 2))
        b = np.exp(-(((xx - 420) / 180) ** 2 + ((yy - 250) / 120) ** 2)) * .6
        col1 = np.array([70, 150, 255], np.float32)     # warm orange (BGR)
        col2 = np.array([150, 207, 235], np.float32)    # wheat
        img = a[..., None] * col1 + b[..., None] * col2
        img = cv2.GaussianBlur(img, (0, 0), 8)
        LEAK = cv2.resize(np.clip(img, 0, 255).astype(np.uint8), (W, H), interpolation=cv2.INTER_CUBIC)
    return LEAK

def zoom_blur(fr, amt):
    if amt < .004:
        return fr
    acc = fr.astype(np.float32)
    for k in (1, 2, 3):
        M = cv2.getRotationMatrix2D((W / 2, H / 2), 0, 1 + amt * k)
        acc += cv2.warpAffine(fr, M, (W, H), borderMode=cv2.BORDER_REFLECT)
    return (acc / 4).astype(np.uint8)

def transition(A, B, t, f):
    T = B.start
    u = clamp((t - (T - B.pre)) / (B.pre + B.post))
    kind = B.trans
    if kind.startswith('whip'):
        e = eio(u)
        horiz = kind in ('whipL', 'whipR')
        span = W if horiz else H
        off = int(round(span * e))
        sgn = -1 if kind in ('whipL', 'whipU') else 1
        if horiz:
            a = A.render(t, dx=sgn * off); b = B.render(t, dx=sgn * (off - span))
        else:
            a = A.render(t, dy=sgn * off); b = B.render(t, dy=sgn * (off - span))
        out = a.copy()
        if horiz:
            if sgn < 0: out[:, W - off:] = b[:, W - off:]
            else: out[:, :off] = b[:, :off]
        else:
            if sgn < 0: out[H - off:] = b[H - off:]
            else: out[:off] = b[:off]
        k = int(1 + 230 * math.sin(math.pi * u))
        return cv2.blur(out, (k, 1) if horiz else (1, k))
    if kind == 'zoom':
        if u < .5:
            fr = A.render(t, sc=1 + .9 * ein(u * 2))
        else:
            fr = B.render(t, sc=1 + .55 * (1 - eout((u - .5) * 2)))
        if abs(u - .5) < .1:
            other = B.render(t, sc=1.55) if u < .5 else A.render(t, sc=1.9)
            w = .5 - abs(u - .5) * 5
            fr = cv2.addWeighted(fr, 1 - w, other, w, 0)
        return zoom_blur(fr, .045 * math.sin(math.pi * u))
    if kind == 'spin':
        if u < .5:
            fr = A.render(t, sc=1 + .35 * ein(u * 2), rot=-32 * ein(u * 2))
        else:
            v = 1 - eout((u - .5) * 2)
            fr = B.render(t, sc=1 + .35 * v, rot=32 * v)
        k = int(1 + 34 * math.sin(math.pi * u))
        return cv2.blur(fr, (k, k))
    if kind == 'glitch':
        fr = (A if t < T else B).render(t)
        g = math.sin(math.pi * u)
        r = np.random.default_rng(f)
        sh = int(34 * g)
        b_, g_, r_ = cv2.split(fr)
        r_ = np.roll(r_, sh, axis=1); b_ = np.roll(b_, -sh, axis=1)
        fr = cv2.merge([b_, g_, r_])
        for _ in range(7):
            y = int(r.integers(0, H - 40)); hh = int(r.integers(14, 130))
            fr[y:y + hh] = np.roll(fr[y:y + hh], int(r.integers(-140, 140) * g), axis=1)
        return fr
    if kind == 'leak':
        a = A.render(t); b = B.render(t)
        fr = cv2.addWeighted(a, 1 - eio(u), b, eio(u), 0)
        return cv2.addWeighted(fr, 1, leak_img(), .95 * math.sin(math.pi * u), 0)
    if kind == 'split':
        base = A.render(t)
        b = B.render(t)
        out = base.copy()
        half = W // 2
        for (cols, delay, sgn) in ((slice(0, half), 0, -1), (slice(half, W), .07, 1)):
            v = eout((t - T - delay) / .28)
            d = int(round((1 - v) * H))
            if d >= H:
                continue
            if sgn < 0:
                out[0:H - d, cols] = b[d:H, cols]
            else:
                out[d:H, cols] = b[0:H - d, cols]
        return out
    if kind == 'fadein':
        return cv2.convertScaleAbs(B.render(t), alpha=eio(u))
    return B.render(t)


# ---------- main ----------
DUCK = 0.2          # music level while a clip's own sound plays (about -14 dB)
DUCK_RAMP = 0.35    # seconds the music takes to go down and come back


def has_audio(path):
    r = subprocess.run([FFMPEG, '-hide_banner', '-i', path], capture_output=True, text=True, encoding='utf-8', errors='replace')
    return 'Audio:' in r.stderr


def clip_gain(path, start, length):
    """Gain that brings a clip's sound to a steady level: quiet phone recordings are raised (at most x4),
    loud ones lowered. Measured on the part that is used."""
    r = subprocess.run([FFMPEG, '-hide_banner', '-ss', f'{start:.3f}', '-t', f'{length:.3f}', '-i', path, '-vn',
                        '-af', 'volumedetect', '-f', 'null', '-'], capture_output=True, text=True, encoding='utf-8', errors='replace')
    m = re.search(r'mean_volume: (-?[\d.]+) dB', r.stderr)
    if not m:
        return 1.0
    return float(min(4.0, max(0.25, 10 ** ((-17.0 - float(m.group(1))) / 20))))


def audio_graph(sounds, ta, tb, fo_rel, fade_all):
    """ffmpeg filter graph: the song (input 1), lowered while clips speak, mixed with each clip's sound
    (inputs 2..). sounds: (start, end, clip_from, gain, path) in video seconds."""
    L = tb - ta
    parts, labels, windows = [], [], []
    for k, (a, b, frm, gain, _) in enumerate(sounds):
        a2, b2, f2 = a - ta, b - ta, frm
        if a2 < 0:
            f2 += -a2; a2 = 0.0
        b2 = min(b2, L)
        dur = b2 - a2
        if dur <= 0.05:
            continue
        windows.append((a2, b2))
        fi = min(.12, dur / 3)
        parts.append(f'[{k + 2}:a]atrim=start={f2:.3f}:duration={dur:.3f},asetpts=PTS-STARTPTS,'
                     f'aformat=sample_rates=48000:channel_layouts=stereo,'
                     f'afade=t=in:d={fi:.3f},afade=t=out:st={max(0, dur - .15):.3f}:d={min(.15, dur):.3f},'
                     f'volume={gain:.3f},adelay={int(a2 * 1000)}:all=1[c{k}]')
        labels.append(f'[c{k}]')
    song = '[1:a]aformat=sample_rates=48000:channel_layouts=stereo'
    if windows:
        r = DUCK_RAMP
        terms = [f'(1-{1 - DUCK:.3f}*clip((t-{a - r:.3f})/{r},0,1)*clip(({b + r:.3f}-t)/{r},0,1))' for a, b in windows]
        expr = terms[0]
        for t in terms[1:]:
            expr = f'min({expr},{t})'
        song += f",volume='{expr}':eval=frame"
    parts.append(song + '[m]')
    tail = fade_all
    if labels:
        parts.append(f'[m]{"".join(labels)}amix=inputs={len(labels) + 1}:normalize=0:duration=first,{tail}[aout]')
    else:
        parts.append(f'[m]{tail}[aout]')
    return ';'.join(parts)


def run(plan_path, out_path, stills=(), start=None, end=None, preview=False):
    """Render the plan. start/end (seconds of the video) render only that stretch;
    preview=True encodes quickly at 1280x720 for the editing screen."""
    global T0, PHOTOS, CLIPS, FONT, SONG, ASSETS, YEAR, beats
    plan = json.load(open(plan_path, encoding='utf-8'))
    PHOTOS = CLIPS = plan['media_dir']
    ASSETS = plan.get('assets_dir', PHOTOS)
    FONT, YEAR = plan['font'], plan.get('year', YEAR)
    song = json.load(open(plan['song'], encoding='utf-8'))
    SONG, beats = plan.get('audio', song['song']), np.array(song['beats'])
    b0, b1, tail = plan['first_beat'], plan['last_beat'], plan.get('tail', .9)
    T0 = beats[b0] - plan.get('preroll', 0.0)       # a moment before the first beat, so a pop lands on it
    D = beats[b1] - T0 + tail
    shots = [Shot(s, i, T0) for i, s in enumerate(plan['shots'])]
    for i, s in enumerate(shots):
        s.dur = (shots[i + 1].start if i + 1 < len(shots) else D) - s.start
        s.texts = []
        if s.kind in ('title', 'end', 'cover', 'mosaic'):
            for entry in s.spec.get('texts', []):
                beat, txt, size, color, cy = entry[:5]
                cx = entry[5] if len(entry) > 5 and entry[5] is not None else W / 2
                opts = entry[6] if len(entry) > 6 else {}
                if txt.endswith('.png'):
                    im = imread(txt if os.path.isabs(txt) else os.path.join(ASSETS, txt), cv2.IMREAD_UNCHANGED)
                    sc = size / max(im.shape[:2])
                    spr = cv2.resize(im, (round(im.shape[1] * sc), round(im.shape[0] * sc)), interpolation=cv2.INTER_AREA)
                else:
                    spr = text_sprite(txt, size, color)
                s.texts.append((beat_time(beat), spr, cx, cy, opts))
    labels = {}
    custom = plan.get('labels', {})                  # month label text changed on the editing screen
    for s in shots:
        if s.month and s.month not in labels:
            fmt = plan.get('label_format') or f'{YEAR}년 {{월}}월의 흔적들'
            labels[s.month] = text_sprite(custom.get(str(s.month)) or fmt.replace('{월}', str(s.month)), 54, LABEL)
    month_start = {}
    for s in shots:
        if s.month and s.month not in month_start:
            month_start[s.month] = s.start

    ta = max(0.0, start or 0.0)
    tb = min(D, end) if end else D
    F0, N = int(round(ta * FPS)), int(tb * FPS)
    fo = beats[plan.get('fade_beat', b1 - 2)] - T0
    if F0 == 0 and tb >= D:
        af = f'afade=t=in:d={plan.get("fade_in", .25):.3f},afade=t=out:st={fo:.3f}:d={D - fo:.3f}'
    else:
        af = f'afade=t=in:d=0.1,afade=t=out:st={max(0, tb - ta - .3):.3f}:d=0.3'
    # clips whose own sound is on: the music goes down while they play
    sounds = []
    for s in shots:
        if s.kind == 'clip' and s.spec.get('audio'):
            path = os.path.join(CLIPS, s.spec['src'])
            a, b = s.start, s.start + s.dur
            if b <= ta or a >= tb or not has_audio(path):
                continue
            frm = s.spec.get('from', 0)
            g = clip_gain(path, frm, s.dur) * float(s.spec.get('volume', 1.0))
            sounds.append((a, b, frm, g, path))
    clip_inputs = [x for (*_, p) in sounds for x in ('-i', p)]
    # (scaling goes inside the one filter graph: ffmpeg 6 drops the sound when -vf and -filter_complex mix)
    vopt = ['-preset', 'ultrafast', '-crf', '26'] if preview else ['-preset', 'veryfast', '-crf', '20']
    graph = audio_graph(sounds, ta, tb, fo - ta, af)
    vmap = '0:v'
    if preview:
        graph = '[0:v]scale=1280:720[vout];' + graph
        vmap = '[vout]'
    cmd = [FFMPEG, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
           '-ss', f'{T0 + ta:.3f}', '-t', f'{tb - ta:.3f}', '-i', SONG, *clip_inputs,
           '-filter_complex', graph,
           '-map', vmap, '-map', '[aout]', '-c:v', 'libx264', *vopt,
           '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', out_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    starts = [s.start for s in shots]
    stills = set(int(round(x * FPS)) for x in stills)
    for f in range(F0, N):
        t = f / FPS
        i = max(0, int(np.searchsorted(starts, t + 1e-6, side='right')) - 1)
        cur = shots[i]
        nxt = shots[i + 1] if i + 1 < len(shots) else None
        if nxt is not None and nxt.pre and t >= nxt.start - nxt.pre:
            fr = transition(cur, nxt, t, f)
        elif i > 0 and cur.post and t < cur.start + cur.post:
            fr = transition(shots[i - 1], cur, t, f)
        elif i == 0 and cur.trans == 'fadein' and t < cur.post:
            fr = cv2.convertScaleAbs(cur.render(t), alpha=eio(t / cur.post))
        else:
            fr = cur.render(t)
        # month label
        m = cur.month if cur.kind not in CARDS else None
        if nxt is not None and t >= nxt.start - nxt.pre and nxt.kind in CARDS:
            m = None
        if m:
            spr = labels[m]
            tt = t - month_start[m]
            sc = eob(tt / .3) if tt < .3 else 1.0
            sh, sw = spr.shape[:2]
            overlay(fr, spr, 40 + sw * sc / 2, 30 + sh / 2, scale=sc, alpha=clamp(tt / .08))
        # flash on hits
        if cur.trans == 'flash':
            lt = t - cur.start
            if 0 <= lt < .35:
                a = .85 * math.exp(-lt / .085)
                fr = cv2.addWeighted(fr, 1 - a, np.full_like(fr, 255), a, 0)
        # fade out at the very end
        if t > D - .6:
            fr = cv2.convertScaleAbs(fr, alpha=clamp((D - t) / .6))
        if f in stills:
            imwrite(os.path.join(os.path.dirname(os.path.abspath(out_path)), f'still_{f:04d}.jpg'), fr,
                        [cv2.IMWRITE_JPEG_QUALITY, 85])
        proc.stdin.write(np.ascontiguousarray(fr).tobytes())
        for k in range(max(0, i - 3), i - 1):      # pictures no longer on screen
            shots[k].unload()
        if f % 15 == 0:
            progress('render', f - F0, N - F0)
    proc.stdin.close()
    proc.wait()
    if proc.returncode:
        raise RuntimeError(f'ffmpeg failed while writing {out_path}')
    progress('render', N - F0, N - F0)
    print('done', out_path, round(D, 3))


if __name__ == '__main__':
    st = [float(x) for x in sys.argv[3].split(',')] if len(sys.argv) > 3 else ()
    run(sys.argv[1], sys.argv[2], st)
