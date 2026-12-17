"""Opening and ending pieces that are more than a photo on screen.

  ArchMosaic  - every photo pops in, one per sixteenth note, filling the church logo's arch
                (a window with a round top); then a white ring closes it and it slides aside.
  arch_layout - the grid of square cells inside the arch (shared by the planner and renderer).
  burst       - a thin ring of light that spreads from a logo as it lands on the beat.
  panel       - a rounded, see-through forest-green plate for titles over a photo.
"""
import math
import numpy as np
import cv2

FOREST = (0x37, 0x42, 0x0C)                   # BGR #0C4237
FOREST_DEEP = (0x2B, 0x34, 0x09)
WHEAT = (0x96, 0xCF, 0xEB)                    # BGR #EBCF96

ARCH_H = 880                                  # arch height while it fills the screen
ARCH_W = int(ARCH_H * 0.8)                    # the logo's window is about 4:5
GAP = 3                                       # forest lines between the tiles
POP_S = 0.22                                  # how long a tile takes to land


def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x

def eob(x, s=1.70158):
    x = clamp(x) - 1
    return x * x * ((s + 1) * x + s) + 1

def eio(x):
    x = clamp(x)
    return 4 * x ** 3 if x < .5 else 1 - (-2 * x + 2) ** 3 / 2


def covered(x, y, c, w, h):
    """Does a c-sized cell centred at (x, y) cover a fair part of the arch? (the arch outline trims it)"""
    r = w / 2
    pts = [(x + dx * c / 2, y + dy * c / 2) for dx in (-.6, 0, .6) for dy in (-.6, 0, .6)]
    inside = 0
    for (px, py) in pts:
        if 0 <= px <= w and py <= h and (py >= r or (px - r) ** 2 + (py - r) ** 2 <= r * r):
            inside += 1
    return inside >= 3


def _cells(c, w, h):
    cols = int(np.ceil(w / c))
    x_off = (w - cols * c) / 2
    out = []
    for row in range(int(np.ceil(h / c))):
        rowcells = [(col * c + c / 2 + x_off, h - (row * c + c / 2)) for col in range(cols)]
        rowcells = [p for p in rowcells if covered(p[0], p[1], c, w, h)]
        out += rowcells if row % 2 == 0 else rowcells[::-1]
    return out


def arch_layout(n_target, w=ARCH_W, h=ARCH_H):
    """Cell size and cell centres (in arch coordinates), filled bottom row first, snaking left/right.
    Cells reach past the curve a little so the arch outline cuts them and leaves no empty corners."""
    c = 24
    while len(_cells(c, w, h)) > n_target:
        c += 1
    return c, _cells(c, w, h)


def _arch_mask(w, h, pad, grow=0.0, ss=4):
    """Anti-aliased filled arch (float 0..1) on a canvas with padding."""
    W2, H2 = (w + 2 * pad) * ss, (h + 2 * pad) * ss
    m = np.zeros((H2, W2), np.uint8)
    r = (w / 2 + grow) * ss
    cx, top = (pad + w / 2) * ss, (pad - grow) * ss
    bottom = (pad + h) * ss
    cv2.rectangle(m, (int(cx - r), int(top + r)), (int(cx + r), int(bottom)), 255, -1)
    cv2.circle(m, (int(cx), int(top + r)), int(r), 255, -1, cv2.LINE_AA)
    return cv2.resize(m, (w + 2 * pad, h + 2 * pad), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


def square_tile(img, size, fx=.5, fy=.45):
    h, w = img.shape[:2]
    s = size / min(h, w)
    r = cv2.resize(img, (max(size, round(w * s)), max(size, round(h * s))), interpolation=cv2.INTER_AREA)
    rh, rw = r.shape[:2]
    x = int(clamp(fx * rw - size / 2, 0, rw - size))
    y = int(clamp(fy * rh - size / 2, 0, rh - size))
    return r[y:y + size, x:x + size]


class ArchMosaic:
    """pop_times: when each tile lands; appear: when the empty arch shows; ring: when the white ring closes;
    slide: (t0, t1) when it moves from the centre to its place beside the words."""

    def __init__(self, tiles, pop_times, appear, ring, slide, center1=(600, 540), scale1=0.9):
        self.c, self.cells = arch_layout(len(tiles))
        self.pad = 40
        w, h, p = ARCH_W, ARCH_H, self.pad
        self.pop_times = pop_times
        self.appear, self.ring_t, self.slide = appear, ring, slide
        self.center1, self.scale1 = center1, scale1
        size = self.c - GAP
        self.tiles = [square_tile(im, size, fx, fy) for (im, fx, fy) in tiles]
        self.mask = _arch_mask(w, h, p)
        self.base = np.empty((h + 2 * p, w + 2 * p, 3), np.uint8)
        self.base[:] = FOREST_DEEP
        outer = _arch_mask(w, h, p, grow=18)
        inner = _arch_mask(w, h, p, grow=8)
        self.ring = np.clip(outer - inner, 0, 1)
        sh = cv2.GaussianBlur(_arch_mask(w, h, p, grow=10), (0, 0), 14)
        self.shadow = np.roll(sh, 14, axis=0) * .55
        self.settled = 0

    def _paste(self, img, k, scale=1.0, alpha=1.0):
        x, y = self.cells[k]
        x, y = x + self.pad, y + self.pad
        t = self.tiles[k]
        if scale != 1.0:
            s = max(2, int(round(t.shape[0] * scale)))
            t = cv2.resize(t, (s, s), interpolation=cv2.INTER_LINEAR)
        n = t.shape[0]
        x0, y0 = int(round(x - n / 2)), int(round(y - n / 2))
        H, W = img.shape[:2]
        sx0, sy0 = max(0, -x0), max(0, -y0)
        x0c, y0c, x1, y1 = max(0, x0), max(0, y0), min(W, x0 + n), min(H, y0 + n)
        if x1 <= x0c or y1 <= y0c:
            return
        part = t[sy0:sy0 + y1 - y0c, sx0:sx0 + x1 - x0c]
        if alpha >= 1:
            img[y0c:y1, x0c:x1] = part
        else:
            img[y0c:y1, x0c:x1] = cv2.addWeighted(img[y0c:y1, x0c:x1], 1 - alpha, part, alpha, 0)

    def draw(self, frame, t):
        if t < self.appear:
            return frame
        while self.settled < len(self.tiles) and t >= self.pop_times[self.settled] + POP_S:
            self._paste(self.base, self.settled)
            self.settled += 1
        img = self.base.copy()
        for k in range(self.settled, len(self.tiles)):
            lt = t - self.pop_times[k]
            if lt < 0:
                break
            self._paste(img, k, scale=max(0.05, eob(lt / POP_S)), alpha=clamp(lt / .06))
        # where and how big
        u = eio((t - self.slide[0]) / max(1e-3, self.slide[1] - self.slide[0]))
        cx = 960 + (self.center1[0] - 960) * u
        cy = 540 + (self.center1[1] - 540) * u
        s = 1 + (self.scale1 - 1) * u
        mask, shadow, ring = self.mask, self.shadow, self.ring
        if abs(s - 1) > 1e-3:
            sz = (round(img.shape[1] * s), round(img.shape[0] * s))
            img = cv2.resize(img, sz, interpolation=cv2.INTER_AREA)
            mask, shadow, ring = (cv2.resize(m, sz, interpolation=cv2.INTER_AREA) for m in (mask, shadow, ring))
        fade = clamp((t - self.appear) / .4)
        ring_a = 0.0
        if t >= self.ring_t:
            rt = t - self.ring_t
            ring_a = clamp(rt / .1)
            rs = 1 + .06 * (1 - eob(rt / .35))     # lands from slightly larger
            if rs > 1.001:
                h0, w0 = ring.shape
                big = cv2.resize(ring, None, fx=rs, fy=rs, interpolation=cv2.INTER_LINEAR)
                y0, x0 = (big.shape[0] - h0) // 2, (big.shape[1] - w0) // 2
                ring = big[y0:y0 + h0, x0:x0 + w0]
        h, w = img.shape[:2]
        x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
        X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(frame.shape[1], x0 + w), min(frame.shape[0], y0 + h)
        sl = (slice(Y0 - y0, Y1 - y0), slice(X0 - x0, X1 - x0))
        reg = frame[Y0:Y1, X0:X1].astype(np.float32)
        a_sh = (shadow[sl] * fade)[..., None]
        reg *= 1 - a_sh
        a = (mask[sl] * fade)[..., None]
        reg = reg * (1 - a) + img[sl].astype(np.float32) * a
        if ring_a > 0:
            ar = (ring[sl] * ring_a)[..., None]
            reg = reg * (1 - ar) + 250 * ar
        frame[Y0:Y1, X0:X1] = np.clip(reg, 0, 255).astype(np.uint8)
        return frame


def burst(frame, cx, cy, tt, r0=180, r1=620, life=.75):
    """A thin wheat-coloured ring of light spreading outward."""
    if tt < 0 or tt > life:
        return frame
    u = tt / life
    r = int(r0 + (r1 - r0) * (1 - (1 - u) ** 3))
    layer = np.zeros_like(frame)
    cv2.circle(layer, (int(cx), int(cy)), r, WHEAT, max(2, int(10 * (1 - u))), cv2.LINE_AA)
    layer = cv2.GaussianBlur(layer, (0, 0), 3)
    return cv2.add(frame, (layer * (0.9 * (1 - u))).astype(np.uint8))


def panel(frame, x0, y0, x1, y1, alpha, radius=28):
    """See-through rounded forest plate (for titles on a photo); alpha 0..1."""
    if alpha <= 0:
        return frame
    m = np.zeros(frame.shape[:2], np.uint8)
    r = radius
    cv2.rectangle(m, (x0 + r, y0), (x1 - r, y1), 255, -1)
    cv2.rectangle(m, (x0, y0 + r), (x1, y1 - r), 255, -1)
    for (px, py) in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
        cv2.circle(m, (px, py), r, 255, -1, cv2.LINE_AA)
    a = (m[y0:y1, x0:x1].astype(np.float32) / 255 * alpha)[..., None]
    reg = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (reg * (1 - a) + np.array(FOREST, np.float32) * a).astype(np.uint8)
    return frame
