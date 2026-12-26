"""Scan a folder of month sub-folders and prepare every photo and video for the renderer.

  python prepare_media.py <input_folder> <work_folder>

For each month folder ("1월", "01", "Jan", "January" ...) it
  - reads the shooting date (EXIF, then the file name, then the file time),
  - applies the EXIF / video rotation so everything is upright,
  - writes upright copies to <work_folder>/media/ (photos as JPG, videos as MP4),
  - measures size, sharpness, faces and a small fingerprint for spotting near-duplicates,
and saves the list to <work_folder>/media.json in shooting order.
"""
import cv2, numpy as np, json, os, re, subprocess, sys, unicodedata, datetime as dt
from PIL import Image, ImageOps
from tools import FFMPEG, progress, imread, imwrite, video_info, video_frame, face_detector

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:                                   # HEIC is optional
    pass

PHOTO_EXT = {'.jpg', '.jpeg', '.png', '.heic', '.heif'}
VIDEO_EXT = {'.mp4', '.mov', '.m4v'}
MAX_SIDE = 3200                                       # enough for 1.15x plate and a 1.7x punch-in
MONTHS_EN = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

FACE = face_detector()


def month_of(folder_name):
    s = folder_name.strip().lower()
    m = re.match(r'^(\d{1,2})', s)
    if m and 1 <= int(m.group(1)) <= 12:
        return int(m.group(1))
    for i, n in enumerate(MONTHS_EN):
        if s.startswith(n):
            return i + 1
    return None


# ---------- dates ----------
NAME_PATTERNS = [
    r'(20\d{2})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})',          # KakaoTalk_20260111_192107333, IMG_20260111_192107
    r'(20\d{2})-(\d{2})-(\d{2})[-_ ](\d{2})[-.](\d{2})[-.](\d{2})',  # KakaoTalk_Photo_2026-07-30-20-53-22
    r'(20\d{2})(\d{2})(\d{2})',                                    # anything with 20260111
    r'(20\d{2})-(\d{2})-(\d{2})',
]

def date_from_name(name):
    for p in NAME_PATTERNS:
        m = re.search(p, name)
        if m:
            g = [int(x) for x in m.groups()] + [0, 0, 0]
            try:
                return dt.datetime(*g[:6])
            except ValueError:
                pass
    return None

def exif_date(img):
    try:
        ex = img.getexif()
        sub = ex.get_ifd(0x8769)
        for v in (sub.get(36867), sub.get(36868), ex.get(306)):
            if v:
                return dt.datetime.strptime(str(v).strip()[:19], '%Y:%m:%d %H:%M:%S')
    except Exception:
        pass
    return None

def probe(path):
    """Shooting date and whether there is sound, read from ffmpeg's description of the file."""
    txt = subprocess.run([FFMPEG, '-hide_banner', '-i', path], capture_output=True, text=True,
                         encoding='utf-8', errors='replace').stderr
    m = (re.search(r'com\.apple\.quicktime\.creationdate\s*:\s*(\S+)', txt)
         or re.search(r'creation_time\s*:\s*(\S+)', txt))
    return dict(creation=m.group(1) if m else None, audio=bool(re.search(r'Stream #\S+.*: Audio:', txt)))


def video_date(info):
    v = info['creation']
    if v:
        try:
            return dt.datetime.fromisoformat(v.replace('Z', '+00:00')).replace(tzinfo=None)
        except ValueError:
            pass
    return None


# ---------- measurements ----------
def measure(bgr):
    h, w = bgr.shape[:2]
    s = 800 / max(h, w)
    small = cv2.resize(bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    bright = float(gray.mean())
    sh, sw = gray.shape
    found = FACE.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.1, minNeighbors=6,
                                  minSize=(max(24, sw // 25),) * 2)
    faces = [[round(x / sw, 4), round(y / sh, 4), round(fw / sw, 4), round(fh / sh, 4)] for (x, y, fw, fh) in found]
    d = cv2.dct(np.float32(cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA)))[:8, :8]
    bits = (d > np.median(d)).flatten()
    phash = ''.join('1' if b else '0' for b in bits)
    return dict(sharp=round(sharp, 1), bright=round(bright, 1), faces=faces, phash=phash)


def prepare_photo(path, out_path):
    img = Image.open(path)
    date = exif_date(img)
    img = ImageOps.exif_transpose(img).convert('RGB')
    w, h = img.size
    if max(w, h) > MAX_SIDE:
        s = MAX_SIDE / max(w, h)
        img = img.resize((round(w * s), round(h * s)), Image.LANCZOS)
    img.save(out_path, quality=92)
    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    return date, dict(w=img.size[0], h=img.size[1], orig_w=w, orig_h=h, **measure(bgr))


def prepare_video(path, out_path):
    info = probe(path)
    date = video_date(info)
    # ffmpeg turns the picture upright from the rotation tag on its own; long side at most 1920, 30 fps
    vf = "scale='if(gte(iw,ih),min(1920,iw),-2)':'if(gte(iw,ih),-2,min(1920,ih))',fps=30"
    subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', path, '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast',
                    '-crf', '18', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart',
                    out_path], check=True)
    vi = video_info(out_path)
    fr = video_frame(out_path, vi['duration'] / 3)
    m = measure(fr) if fr is not None else dict(sharp=0, bright=0, faces=[], phash='0' * 64)
    has_audio = info['audio']
    return date, dict(w=vi['w'], h=vi['h'], duration=round(vi['duration'], 3), audio=has_audio, **m)


def make_thumbs(work, size=360):
    """Small pictures for the editing screen: work/thumbs/<name>.jpg (videos: a frame a third in)."""
    media, out = os.path.join(work, 'media'), os.path.join(work, 'thumbs')
    os.makedirs(out, exist_ok=True)
    for it in json.load(open(os.path.join(work, 'media.json'), encoding='utf-8'))['items']:
        dst = os.path.join(out, os.path.splitext(it['file'])[0] + '.jpg')
        if os.path.exists(dst):
            continue
        src = os.path.join(media, it['file'])
        if it['kind'] == 'photo':
            img = imread(src, cv2.IMREAD_REDUCED_COLOR_4)
        else:
            img = video_frame(src, it.get('duration', 3) / 3)
        if img is None:
            continue
        h, w = img.shape[:2]
        s = size / max(h, w)
        imwrite(dst, cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA),
                    [cv2.IMWRITE_JPEG_QUALITY, 80])


def list_files(src, folder):
    return sorted(f for f in os.listdir(os.path.join(src, folder))
                  if os.path.splitext(f)[1].lower() in PHOTO_EXT | VIDEO_EXT and not f.startswith('.'))


def folder_when(month, folder, rows):
    """Where a folder falls inside its month when a month has several (one per event): the middle of its trusted
    dates, else what its name says ('5월 초', '7월 말'), else the middle of the month."""
    ok = sorted(r['date'] for r in rows if r['date_ok'])
    if ok and len(ok) >= len(rows) / 2:
        return ok[len(ok) // 2]
    year = rows[0]['date'].year if rows else 2000
    name = unicodedata.normalize('NFC', folder)
    day = 1 if re.search(r'월\s*초', name) else 28 if re.search(r'월\s*말', name) else 15
    return dt.datetime(year, month, day)


def main(src, work):
    out_dir = os.path.join(work, 'media')
    os.makedirs(out_dir, exist_ok=True)
    items = []
    months = sorted((month_of(d), d) for d in os.listdir(src)
                    if os.path.isdir(os.path.join(src, d)) and month_of(d))
    # same files as last time: reuse the prepared copies
    sig = []
    for _, folder in months:
        for f in list_files(src, folder):
            st = os.stat(os.path.join(src, folder, f))
            sig.append([os.path.join(folder, f), st.st_size, int(st.st_mtime)])
    old_path = os.path.join(work, 'media.json')
    if os.path.exists(old_path):
        try:
            old = json.load(open(old_path, encoding='utf-8'))
            if old.get('signature') == sig and old.get('source') == os.path.abspath(src) and all(
                    os.path.exists(os.path.join(out_dir, it['file'])) for it in old['items']):
                print('photos unchanged since last time: reusing', len(old['items']), 'prepared items')
                make_thumbs(work)
                progress('prepare', 1, 1)
                return
        except Exception:
            pass
    for d in (out_dir, os.path.join(work, 'thumbs')):  # start clean
        for name in os.listdir(d) if os.path.isdir(d) else []:
            os.remove(os.path.join(d, name))
    total, done = len(sig), 0
    progress('prepare', 0, total)
    ready, n_tmp = {}, 0                               # month -> [(folder, its rows in order, dates trusted?)]
    for month, folder in months:
        files = list_files(src, folder)
        rows = []
        for f in files:
            done += 1
            progress('prepare', done, total)
            path = os.path.join(src, folder, f)
            ext = os.path.splitext(f)[1].lower()
            kind = 'video' if ext in VIDEO_EXT else 'photo'
            try:
                if kind == 'photo':
                    date, meta = prepare_photo(path, os.path.join(out_dir, '_tmp.jpg'))
                else:
                    date, meta = prepare_video(path, os.path.join(out_dir, '_tmp.mp4'))
            except Exception as e:
                print(f'  skipped {folder}/{f}: {e}')
                continue
            source = 'exif' if date else None
            if not date:
                date, source = date_from_name(f), 'name'
            if not date:
                date, source = dt.datetime.fromtimestamp(os.path.getmtime(path)), 'file'
            rows.append(dict(kind=kind, month=month, src=os.path.join(folder, f), date=date,
                             date_source=source, **meta))
            n_tmp += 1
            os.replace(os.path.join(out_dir, '_tmp.jpg' if kind == 'photo' else '_tmp.mp4'),
                       os.path.join(out_dir, f'_{n_tmp:04d}' + ('.jpg' if kind == 'photo' else '.mp4')))
            rows[-1]['_tmp'] = f'_{n_tmp:04d}'
        # a date that falls outside the folder's month (e.g. the day it was downloaded) is not trusted
        for r in rows:
            r['date_ok'] = r['date'].month == month
        trusted = sum(r['date_ok'] for r in rows)
        if trusted >= len(rows) / 2:
            rows.sort(key=lambda r: (not r['date_ok'], r['date'] if r['date_ok'] else dt.datetime.max, r['src']))
        else:
            rows.sort(key=lambda r: r['src'])
        ready.setdefault(month, []).append((folder, rows, trusted >= len(rows) / 2))
    for month, parts in sorted(ready.items()):
        # several folders for one month ('12월 - 유아세례', '12월 성탄파티'): numbered as one month, each folder an
        # event of its own, folders by date
        if len(parts) > 1:
            parts.sort(key=lambda x: folder_when(month, x[0], x[1]))
        np_, nv = 0, 0
        for folder, rows, by_date in parts:
            p0, v0 = np_, nv
            for r in rows:
                if r['kind'] == 'photo':
                    np_ += 1; name = f'm{month:02d}_p{np_:03d}.jpg'
                else:
                    nv += 1; name = f'm{month:02d}_v{nv:02d}.mp4'
                os.replace(os.path.join(out_dir, r.pop('_tmp') + os.path.splitext(name)[1]), os.path.join(out_dir, name))
                r['file'] = name
                r['date'] = r['date'].isoformat(timespec='seconds')
                if len(parts) > 1:
                    r['event'] = folder
                items.append(r)
            print(f'month {month:2d} ({folder}): {np_ - p0} photos, {nv - v0} videos, '
                  f'{"date order" if by_date else "file-name order (dates not trusted)"}')
    json.dump(dict(source=os.path.abspath(src), signature=sig, items=items), open(os.path.join(work, 'media.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    make_thumbs(work)
    print('saved', os.path.join(work, 'media.json'), len(items), 'items')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
