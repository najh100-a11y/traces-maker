"""Analyse a song: tempo, beat positions, bar starts and how loud each bar is.

  python analyze_song.py <song.mp3> <out.json>

Writes beats (seconds), bpm, which beat starts a bar, a loudness level per bar
(0 quiet, 1 middle, 2 loud), the moments where the song suddenly opens up, and
how hard the drums hit on each beat (cymbal and snare energy, 1 = the song's usual beat).
"""
import json, sys
import numpy as np
import librosa
from tools import load_audio, progress
import os

SR = 22050
HOP = 256                                             # ~12 ms steps for beat times
VERSION = 3                                           # bump when the analysis gains new fields


def constant_grid(beat_t, dur):
    """Fit one steady tempo through the tracked beats; return grid and how far beats stray from it."""
    period = float(np.median(np.diff(beat_t)))
    idx = np.concatenate([[0], np.cumsum(np.round(np.diff(beat_t) / period))])
    for _ in range(3):                                # robust line fit, dropping stray beats
        A = np.vstack([idx, np.ones_like(idx)]).T
        (p, c), *_ = np.linalg.lstsq(A, beat_t, rcond=None)
        res = beat_t - (p * idx + c)
        keep = np.abs(res) < max(0.04, 3 * np.std(res))
        idx, beat_t = idx[keep], beat_t[keep]
    phase = c % p
    grid = np.arange(phase, dur, p)
    return grid, p, np.abs(res[keep])


def vocal_by_bar(y, sr, beats, bars):
    hop, nfft = 1024, 2048
    S = np.abs(librosa.stft(y, n_fft=nfft, hop_length=hop))
    lm = librosa.power_to_db(librosa.feature.melspectrogram(S=S ** 2, sr=sr, n_mels=96))
    rec = librosa.segment.recurrence_matrix(lm, mode='affinity', metric='cosine', width=int(2 * sr / hop),
                                            sparse=True, k=25)
    bg = np.minimum(S, librosa.decompose.nn_filter(S, rec=rec, aggregate=np.median))
    V = librosa.util.softmask(S - bg, 2 * bg, power=2) * S
    f = librosa.fft_frequencies(sr=sr, n_fft=nfft)
    band = (f > 250) & (f < 3500)
    ratio = (V[band] ** 2).sum(0) / ((S[band] ** 2).sum(0) + 1e-9)
    t = librosa.frames_to_time(np.arange(len(ratio)), sr=sr, hop_length=hop)
    out = []
    for b in bars:
        a, e = beats[b['beat']], beats[min(b['beat'] + 4, len(beats) - 1)]
        m = (t >= a) & (t < e)
        out.append(round(float(ratio[m].mean()), 3) if m.any() else 0.0)
    return out


def main(song, out):
    st = os.stat(song)
    sig = [os.path.abspath(song), st.st_size, int(st.st_mtime)]
    if os.path.exists(out):
        try:
            old = json.load(open(out, encoding='utf-8'))
            if old.get('signature') == sig and old.get('version', 1) >= VERSION:
                print('same song as last time: reusing the analysis')
                progress('analyze', 1, 1)
                return
        except Exception:
            pass
    progress('analyze', 0, 1)
    y, sr = load_audio(song, SR), SR
    dur = len(y) / sr
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    tempo, frames = librosa.beat.beat_track(onset_envelope=onset, sr=sr, hop_length=HOP, start_bpm=110, tightness=200)
    tracked = librosa.frames_to_time(frames, sr=sr, hop_length=HOP)
    grid, period, res = constant_grid(tracked, dur)

    rms = librosa.feature.rms(y=y, hop_length=HOP)[0]
    rt = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=HOP)
    db = 20 * np.log10(rms + 1e-6)

    # the steady grid can start before the music; begin at the first beat with sound
    loud_from = rt[np.argmax(db > db.max() - 40)]
    grid = grid[grid >= loud_from - period * 0.5]

    if np.percentile(res, 90) < 0.03:
        beats, how = grid, 'steady tempo'
    else:                                             # tempo wanders: use the tracked beats themselves
        beats, how = tracked, 'tracked beats (tempo not steady)'

    # which of the four beats starts a bar: the one with the strongest low-end punch
    S = np.abs(librosa.stft(y, hop_length=HOP))
    low = S[:int(S.shape[0] * 150 / (sr / 2))].sum(0)
    low_at = np.array([low[min(len(low) - 1, librosa.time_to_frames(b, sr=sr, hop_length=HOP))] for b in beats])
    on_at = np.array([onset[min(len(onset) - 1, librosa.time_to_frames(b, sr=sr, hop_length=HOP))] for b in beats])
    score = [np.mean(low_at[k::4] / low_at.mean() + on_at[k::4] / on_at.mean()) for k in range(4)]
    down = int(np.argmax(score))

    # loudness per bar
    bars = []
    for i in range(down, len(beats) - 4, 4):
        a, b = beats[i], beats[i + 4]
        m = (rt >= a) & (rt < b)
        bars.append(dict(beat=i, time=round(float(a), 3), db=round(float(np.mean(db[m])), 2)))
    # levels are measured against the song's usual full sound (the median bar)
    bdb = np.array([b['db'] for b in bars])
    full = float(np.median(bdb))
    lv = [0 if x < full - 5.5 else 2 if x >= full + 0.5 else 1 for x in bdb]
    for k in range(1, len(lv) - 1):                   # a lone bar takes its neighbours' level
        if lv[k - 1] == lv[k + 1] != lv[k] and (lv[k] == 0) != (lv[k - 1] == 0):
            lv[k] = lv[k - 1]
    for b, l in zip(bars, lv):
        b['level'] = l

    # sudden openings: a bar much louder than the two before it
    rises = []
    for k in range(2, len(bars)):
        jump = bars[k]['db'] - max(bars[k - 1]['db'], bars[k - 2]['db'])
        if jump > 2.5 and bars[k]['db'] > full - 5.5:
            rises.append(dict(time=bars[k]['time'], beat=bars[k]['beat'], jump_db=round(jump, 1)))

    # drum accents: cymbal/snare energy (percussive part, above 3 kHz) on each beat, against the song's usual beat
    yp = librosa.effects.percussive(y, margin=3.0)
    Sp = np.abs(librosa.stft(yp, hop_length=HOP))
    hi = Sp[librosa.fft_frequencies(sr=sr) > 3000].sum(0)
    ht = librosa.frames_to_time(np.arange(len(hi)), sr=sr, hop_length=HOP)
    acc = []
    for k in range(len(beats)):
        a = beats[k]; b = beats[k + 1] if k + 1 < len(beats) else a + period
        m = (ht >= a - .03) & (ht < b - .03)
        acc.append(float(hi[m].mean()) if m.any() else 0.0)
    acc = np.array(acc)
    ref = float(np.median(acc[acc > 0])) if (acc > 0).any() else 1.0
    accent = [round(float(x / ref), 2) for x in acc]

    # singing per bar (0..1): the part of the voice band that does not repeat like the backing does
    # (nearest-neighbour filtering, as in librosa's vocal separation); low = instrumental (intro, interlude)
    vocal = vocal_by_bar(y, sr, beats, bars)

    res_ms = np.round(np.percentile(res, [50, 90]) * 1000, 1).tolist()
    data = dict(song=os.path.abspath(song), signature=sig, duration=round(dur, 3), bpm=round(60 / period, 2), beat_period=round(period, 4),
                method=how, grid_error_ms_median_p90=res_ms, downbeat=down,
                beats=[round(float(b), 4) for b in beats], bars=bars, rises=rises, accent=accent, vocal=vocal,
                version=VERSION)
    json.dump(data, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    progress('analyze', 1, 1)

    print(f'length {dur:.2f}s  bpm {60 / period:.2f}  beat {period:.4f}s  first beat {beats[0]:.3f}s  '
          f'beats {len(beats)}  bar starts on beat {down} of 4  ({how}, tracked beats off grid by {res_ms} ms)')
    print('sudden openings:', ', '.join(f"{r['time']:.2f}s (beat {r['beat']}, +{r['jump_db']}dB)" for r in rises))
    line = ''.join('_-#'[b['level']] for b in bars)
    print('loudness by bar (_ quiet, - middle, # loud):')
    for k in range(0, len(line), 32):
        print(f'  {bars[k]["time"]:6.1f}s  {line[k:k + 32]}')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
