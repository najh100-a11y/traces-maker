"""Where to find ffmpeg, and audio decoding through ffmpeg.

Looked up in this order:
  1. MONTAGE_FFMPEG environment variable (the app sets it),
  2. next to the engine program (bundled app: <engine folder>/bin/ffmpeg),
  3. the system PATH (development on this Mac: Homebrew ffmpeg).
"""
import os, shutil, subprocess, sys
import numpy as np


def _find(name):
    env = os.environ.get('MONTAGE_' + name.upper())
    if env and os.path.exists(env):
        return env
    exe = name + ('.exe' if os.name == 'nt' else '')
    roots = [os.path.dirname(sys.executable), getattr(sys, '_MEIPASS', ''), os.path.dirname(os.path.abspath(__file__))]
    for r in roots:
        for sub in ('bin', ''):
            p = os.path.join(r, sub, exe)
            if r and os.path.isfile(p):
                return p
    found = shutil.which(name)
    if not found:
        for p in ('/opt/homebrew/bin/' + name, '/usr/local/bin/' + name):   # PATH can be bare in apps
            if os.path.isfile(p):
                return p
    return found or name


FFMPEG = _find('ffmpeg')


def progress(stage, done, total):
    """Machine-readable progress line for the app: @progress <stage> <done> <total>"""
    print(f'@progress {stage} {done} {total}', flush=True)


def load_audio(path, sr=22050):
    """Decode any audio file to mono float32 samples at sr with ffmpeg."""
    out = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, np.float32).copy()


# ---------- file access that works with any path, Korean folder names included ----------
# OpenCV cannot open files whose path has non-ASCII letters on Windows (for example '1월' folders or a
# Korean user name), so pictures are read and written through numpy, and videos are decoded by ffmpeg.
import re
import cv2


def imread(path, flags=cv2.IMREAD_COLOR):
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, flags) if data.size else None


def imwrite(path, img, params=()):
    ok, buf = cv2.imencode(os.path.splitext(path)[1] or '.jpg', img, list(params))
    if ok:
        buf.tofile(path)
    return ok


def _describe(path):
    return subprocess.run([FFMPEG, '-hide_banner', '-i', path], capture_output=True, text=True,
                          encoding='utf-8', errors='replace').stderr


def video_info(path):
    """Width, height, fps and duration of a video file."""
    txt = _describe(path)
    m = re.search(r'Video:.*?, (\d{2,5})x(\d{2,5})[\s,\[]', txt)
    f = re.search(r'([\d.]+) fps', txt)
    d = re.search(r'Duration: (\d+):(\d+):([\d.]+)', txt)
    return dict(w=int(m.group(1)) if m else 0, h=int(m.group(2)) if m else 0,
                fps=float(f.group(1)) if f else 30.0,
                duration=int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else 0.0)


def video_frame(path, t):
    """One frame (BGR) at t seconds."""
    out = subprocess.run([FFMPEG, '-v', 'error', '-ss', f'{max(0.0, t):.3f}', '-i', path, '-frames:v', '1',
                          '-f', 'image2pipe', '-c:v', 'png', '-'], capture_output=True).stdout
    return cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR) if out else None


class VideoReader:
    """Frames of a video one after another from `start` seconds, decoded by ffmpeg."""
    def __init__(self, path, start=0.0):
        info = video_info(path)
        self.w, self.h, self.fps = info['w'], info['h'], info['fps'] or 30.0
        self.proc = subprocess.Popen([FFMPEG, '-v', 'error', '-ss', f'{max(0.0, start):.3f}', '-i', path, '-an',
                                      '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'],
                                     stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def read(self):
        n = self.w * self.h * 3
        buf = self.proc.stdout.read(n) if n else b''
        if len(buf) < n or not n:
            return None
        return np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 3)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.stdout.close()
        self.proc.wait()


def face_detector():
    """OpenCV's face finder, loaded from memory so an unusual install folder does not matter."""
    path = os.path.join(cv2.data.haarcascades, 'haarcascade_frontalface_default.xml')
    with open(path, encoding='utf-8') as f:
        xml = f.read()
    fs = cv2.FileStorage(xml, cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY)
    det = cv2.CascadeClassifier()
    det.read(fs.getFirstTopLevelNode())
    return det
