"""One program for every engine step, so the app calls a single executable.

  montage-engine prepare <photo_folder> <work_folder>
  montage-engine analyze <song.mp3> <work_folder>/song.json
  montage-engine plan    <work_folder> <plan.json> --logo L --font F [--from-beat B --to-beat B ...]
  montage-engine render  <plan.json> <out.mp4> [still_times] [--from S --to S] [--preview]
  montage-engine make    <photo_folder> <song.mp3> <work_folder> <out.mp4> --logo L --font F [...]
                         (all four steps in a row)
  montage-engine check   (prints versions and where ffmpeg was found)
"""
import os, sys, warnings

warnings.filterwarnings('ignore')
for _s in (sys.stdout, sys.stderr):                   # Korean text on Windows consoles and pipes
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main(argv):
    if not argv or argv[0] in ('-h', '--help', 'help'):
        print(__doc__); return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == 'check':
        import cv2, numpy, PIL, librosa, subprocess
        from tools import FFMPEG
        ver = subprocess.run([FFMPEG, '-version'], capture_output=True, text=True).stdout.split('\n')[0]
        print(f'opencv {cv2.__version__}  numpy {numpy.__version__}  pillow {PIL.__version__}  librosa {librosa.__version__}')
        print(f'ffmpeg  {FFMPEG}  ({ver})')
        return 0
    if cmd == 'prepare':
        import prepare_media; prepare_media.main(*rest[:2]); return 0
    if cmd == 'analyze':
        import analyze_song; analyze_song.main(*rest[:2]); return 0
    if cmd == 'plan':
        import auto_plan; sys.argv = ['plan'] + rest; auto_plan.main(); return 0
    if cmd == 'render':
        import montage
        args, opt = [], {}
        k = 0
        while k < len(rest):
            if rest[k] in ('--from', '--to'):
                opt[rest[k][2:]] = float(rest[k + 1]); k += 2
            elif rest[k] == '--preview':
                opt['preview'] = True; k += 1
            else:
                args.append(rest[k]); k += 1
        st = [float(x) for x in args[2].split(',')] if len(args) > 2 and args[2] else ()
        montage.run(args[0], args[1], st, start=opt.get('from'), end=opt.get('to'),
                    preview=opt.get('preview', False)); return 0
    if cmd == 'make':
        photos, song, work, out, opts = rest[0], rest[1], rest[2], rest[3], rest[4:]
        os.makedirs(work, exist_ok=True)
        plan = os.path.join(work, 'plan.json')
        if '--plan-file' in opts:                     # where to keep the plan (the app keeps one per length)
            k = opts.index('--plan-file')
            plan = opts[k + 1]
            opts = opts[:k] + opts[k + 2:]
        for step in (['prepare', photos, work], ['analyze', song, os.path.join(work, 'song.json')],
                     ['plan', work, plan] + opts, ['render', plan, out]):
            print(f'== {step[0]}', flush=True)
            main(step)
        return 0
    print(f'unknown command: {cmd}\n{__doc__}')
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
