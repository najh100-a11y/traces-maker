"""Self-check for a fresh computer (used by GitHub's Mac and Windows build machines).

Makes made-up test material inside a folder with Korean letters in its name (month folders '1월', '2월',
photos, a portrait photo, a video with sound, a song with a quiet and a loud part), then runs the engine
on it: 30-second test, full song with clip sound, and a quick preview. No real photos are used.

  python engine/ci_smoke.py [engine command ...]
Without an engine command it runs engine/cli.py with this Python; give the bundled program to test that.
"""
import json, os, subprocess, sys, tempfile
import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
from tools import FFMPEG  # noqa: E402  (MONTAGE_FFMPEG or PATH)


def font_path():
    for p in (r'C:\Windows\Fonts\malgun.ttf', '/System/Library/Fonts/AppleSDGothicNeo.ttc',
              '/System/Library/Fonts/Supplemental/AppleGothic.ttf',
              os.path.join(ROOT, 'testdata', 'font', 'BMHANNAPro.ttf')):
        if os.path.exists(p):
            return p
    raise SystemExit('no Korean font found for the test')


def photo(path, w, h, seed):
    rnd = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    c1, c2 = rnd.integers(30, 225, 3), rnd.integers(30, 225, 3)
    t = ((x / w + y / h) / 2)[..., None]
    img = Image.fromarray((c1 * (1 - t) + c2 * t).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for _ in range(12):
        x0, y0 = int(rnd.integers(0, w)), int(rnd.integers(0, h))
        r = int(rnd.integers(w // 30, w // 6))
        d.ellipse([x0 - r, y0 - r, x0 + r, y0 + r], fill=tuple(int(v) for v in rnd.integers(0, 255, 3)))
    img.save(path, quality=90)


def make_material(base):
    photos = os.path.join(base, '사진 모음')
    for m, n in ((1, 14), (2, 14)):
        d = os.path.join(photos, f'{m}월')
        os.makedirs(d, exist_ok=True)
        for k in range(n):
            w, h = (1200, 1600) if k % 5 == 0 else (2400, 1600)        # some portrait photos
            photo(os.path.join(d, f'KakaoTalk_2026{m:02d}{k + 1:02d}_1200{k:02d}.jpg'), w, h, m * 100 + k)
    subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=1280x720:rate=30:duration=8,noise=alls=60:allf=t',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=8', '-shortest', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', os.path.join(photos, '1월', '영상_20260115.mp4')], check=True)
    # 110 BPM song: 30 s quiet clicks, then 50 s loud clicks with a bass note on every bar
    sr, bpm, dur = 22050, 110.0, 80.0
    t = np.arange(int(sr * dur)) / sr
    beat = 60 / bpm
    y = np.zeros_like(t)
    for k in range(int(dur / beat)):
        t0 = 0.37 + k * beat
        i = int(t0 * sr)
        env = np.exp(-np.arange(int(0.12 * sr)) / (0.02 * sr))
        amp = (0.15 if t0 < 30 else 0.7) * (1.6 if k % 4 == 0 else 1.0)
        tone = np.sin(2 * np.pi * (1000 if k % 4 == 0 else 700) * np.arange(len(env)) / sr) * env * amp
        y[i:i + len(env)] += tone[:max(0, len(y) - i)]
    y += np.where(t > 30, 0.15, 0.03) * np.sin(2 * np.pi * 110 * t)
    pcm = (np.clip(y, -1, 1) * 32767).astype('<i2').tobytes()
    song = os.path.join(base, '노래', '시험 노래.mp3')
    os.makedirs(os.path.dirname(song), exist_ok=True)
    subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 's16le', '-ar', str(sr), '-ac', '1', '-i', '-', song],
                   input=pcm, check=True)
    return photos, song


def check_video(path, min_s):
    txt = subprocess.run([FFMPEG, '-hide_banner', '-i', path], capture_output=True, text=True,
                         encoding='utf-8', errors='replace').stderr
    assert '1920x1080' in txt or '1280x720' in txt, txt
    assert 'Audio:' in txt, 'no sound in ' + path
    h, m, s = txt.split('Duration: ')[1].split(',')[0].split(':')
    secs = int(h) * 3600 + int(m) * 60 + float(s)
    assert secs >= min_s, f'{path} is only {secs:.1f}s'
    print(f'ok  {os.path.basename(path)}  {secs:.1f}s')


def main():
    engine = sys.argv[1:] or [sys.executable, os.path.join(ROOT, 'engine', 'cli.py')]
    base = tempfile.mkdtemp(prefix='traces_')
    base = os.path.join(base, '한글 폴더 시험')
    os.makedirs(base)
    photos, song = make_material(base)
    work, out = os.path.join(base, '작업'), os.path.join(base, '결과')
    os.makedirs(out)
    logo = os.path.join(ROOT, 'app', 'assets', 'logo_default.png')
    common = ['--logo', logo, '--font', font_path(), '--title', '진숲의 흔적들', '--ending', '내년에도 함께']
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')

    def run(args):
        print('>', ' '.join(args[:3]), flush=True)
        r = subprocess.run(engine + args, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
        if r.returncode:
            print(r.stdout[-3000:]); print(r.stderr[-3000:])
            raise SystemExit(f'engine failed: {args[0]}')

    # several folders for one month, one per event: nothing overwritten, folders in date order and kept apart
    ev = os.path.join(base, '행사별 폴더')
    for name, day in (('12월 - 가 나중 행사', 25), ('12월 - 나 먼저 행사', 6)):
        os.makedirs(os.path.join(ev, name))
        for k in range(3):
            photo(os.path.join(ev, name, f'KakaoTalk_202612{day:02d}_12000{k}.jpg'), 1200, 800, day * 10 + k)
    run(['prepare', ev, os.path.join(base, '행사별 작업')])
    got = json.load(open(os.path.join(base, '행사별 작업', 'media.json'), encoding='utf-8'))['items']
    assert [i['file'] for i in got] == [f'm12_p{k:03d}.jpg' for k in range(1, 7)], [i['file'] for i in got]
    assert len({i['phash'] if isinstance(i['phash'], str) else str(i['phash']) for i in got}) == 6, 'photos overwritten'
    assert [i['date'][8:10] for i in got] == ['06'] * 3 + ['25'] * 3, [i['date'] for i in got]
    assert len({i['event'] for i in got[:3]}) == 1 and got[0]['event'] != got[3]['event']
    print('ok  several folders for one month')
    run(['make', photos, song, work, os.path.join(out, 'test.mp4'), *common, '--test'])
    check_video(os.path.join(out, 'test.mp4'), 25)
    plan = os.path.join(work, 'plan_full.json')
    run(['make', photos, song, work, os.path.join(out, 'full.mp4'), *common, '--full', '--clip-sound',
         '--plan-file', plan])
    check_video(os.path.join(out, 'full.mp4'), 70)
    shots = json.load(open(plan, encoding='utf-8'))['shots']
    kinds = {s.get('kind', 'photo') for s in shots}
    assert {'title', 'cover', 'mosaic', 'clip'} <= kinds, kinds
    assert any(s.get('audio') for s in shots if s.get('kind') == 'clip'), 'clip sound not on'
    assert os.listdir(os.path.join(work, 'thumbs')), 'no thumbnails'
    run(['render', plan, os.path.join(out, 'preview.mp4'), '', '--from', '10', '--to', '16', '--preview'])
    check_video(os.path.join(out, 'preview.mp4'), 5)
    # the music panel's song reading, and a full plan cut to a stretch of the song with a fade-out
    run(['music', song, os.path.join(base, '노래 정보')])
    info = json.load(open(os.path.join(base, '노래 정보', 'music.json'), encoding='utf-8'))
    assert info['bars'] and info['bar_times'] and len(info['instrumental']) == len(info['bars']), 'bad music.json'
    assert {'2-3', '3-4', '4-5'} <= set(info['suggest']), info['suggest']
    cut = os.path.join(work, 'plan_cut.json')
    run(['plan', work, cut, *common, '--full', '--music-start', '0', '--music-end', '60'])
    p = json.load(open(cut, encoding='utf-8'))
    assert p['fade_beat'] == p['last_beat'] - 12 and p['tail'] == 1.5, (p['fade_beat'], p['last_beat'], p['tail'])
    assert {'title', 'cover', 'mosaic'} <= {s.get('kind', 'photo') for s in p['shots']}
    print('ok  music cut: last beat', p['last_beat'])
    print('all engine checks passed in', base)


if __name__ == '__main__':
    main()
