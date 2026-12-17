"""Scene templates ('틀'): how the opening and ending scenes are laid out, kept as a JSON file
so a church can reuse them every year. Text may hold placeholders that are filled at plan time:
{연도} year, {제목} title, {교회} church name, {표어} motto, {마지막문구} closing words, {로고} the logo picture.
Line: {"beat": offset, "text": ..., "size": px, "color": white|wheat|coral|yellow|#RRGGBB, "y": px,
       ("x": px), ("wrap": true splits long text into two lines), ("burst": true rings out the logo)}
"""
import copy, json, os, sys

COLORS = {'white': [255, 255, 255], 'wheat': [235, 207, 150], 'coral': [238, 123, 106],
          'yellow': [246, 226, 90], 'forest': [12, 66, 55]}
LOGO = '{로고}'


def resource(name):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load(path=None):
    default = json.load(open(resource('default_template.json'), encoding='utf-8'))
    if not path:
        return default
    t = json.load(open(path, encoding='utf-8'))
    t = t.get('scenes', t)                           # the app keeps scenes inside a bigger file
    out = copy.deepcopy(default)
    for k, v in t.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def color(c):
    if not c or c == 'none':
        return [255, 255, 255]
    if isinstance(c, list):
        return c
    if c.startswith('#') and len(c) == 7:
        return [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    return COLORS.get(c, COLORS['white'])


def fill(text, vals):
    for k, v in vals.items():
        text = text.replace('{' + k + '}', str(v))
    return text


def two_lines(text, limit=16):
    """Long text -> two lines split at the space nearest the middle."""
    if len(text) <= limit or ' ' not in text:
        return [text]
    mid = len(text) / 2
    k = min((i for i, ch in enumerate(text) if ch == ' '), key=lambda i: abs(i - mid))
    return [text[:k].strip(), text[k + 1:].strip()]


def expand(lines, vals, anchor, badge, x=None, y0=0):
    """Template lines -> plan text entries [beat, text|png, size, color, y, x, opts].
    opts.tpl keeps the template text so the editing screen can store changes back into the template."""
    out = []
    for ln in lines:
        tpl = ln.get('text', '')
        cx = ln.get('x', x)
        if tpl.strip() == LOGO:
            opts = {'tpl': tpl}
            if ln.get('burst'):
                opts['burst'] = True
            out.append([anchor + ln.get('beat', 0), badge, ln.get('size', 300), None, y0 + ln.get('y', 540), cx, opts])
            continue
        txt = fill(tpl, vals).strip()
        if not txt:
            continue
        size = ln.get('size', 60)
        parts = two_lines(txt) if ln.get('wrap') else [txt]
        for k, p in enumerate(parts):
            opts = {'tpl': tpl, 'part': k, 'parts': len(parts)}
            if ln.get('wrap'):
                opts['wrap'] = True
            out.append([anchor + ln.get('beat', 0) + k * .5, p, size, color(ln.get('color')),
                        y0 + ln.get('y', 540) + k * round(size * 1.35), cx, opts])
    return out
