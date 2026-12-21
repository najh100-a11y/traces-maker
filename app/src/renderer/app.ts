// The page: choosing material, starting the engine, showing progress and the finished video.
interface Settings {
  photos: string; song: string; font: string; logo: string;
  year: number; title: string; church: string; motto: string; ending: string;
  length: 'test' | 'full'; outDir: string; template: string; clipSound: boolean;
  musicMode: 'whole' | 'auto' | 'manual'; musicMinutes: number; musicStart: number; musicEnd: number;
}
interface MusicInfo {
  error?: string; song: string; duration: number; bpm: number; bars: [number, number][];
  bar_times: number[]; lifts: number[]; fade: number; suggest: Record<string, [number, number]>; instrumental: number[];
}
interface TplInfo { id: string; name: string; saved: string }
interface MonthInfo { month: number; folder: string; photos: number; videos: number }
declare const api: {
  loadSettings(): Promise<Settings>;
  saveSettings(s: Settings): Promise<void>;
  pickFolder(title: string): Promise<string>;
  pickFile(title: string, kind: string): Promise<string>;
  scan(dir: string): Promise<MonthInfo[]>;
  musicInfo(song: string): Promise<MusicInfo>;
  make(s: Settings): Promise<{ ok: boolean; out?: string; error?: string }>;
  cancel(): Promise<void>;
  reveal(p: string): Promise<void>;
  open(p: string): Promise<string>;
  onProgress(f: (p: { stage: string; done: number; total: number }) => void): void;
  onLog(f: (line: string) => void): void;
  planStatus(s: Settings): Promise<{ exists: boolean; edited: boolean }>;
  openEditor(s: Settings): Promise<void>;
  tplList(): Promise<TplInfo[]>;
  tplApply(id: string): Promise<Partial<Settings>>;
  tplSave(name: string, s: Settings): Promise<string>;
  tplDelete(id: string): Promise<void>;
  tplExport(id: string): Promise<string>;
  tplImport(): Promise<{ id: string; error?: string }>;
};

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const baseName = (p: string) => p.split(/[\\/]/).pop() || p;
let S: Settings;
let months: MonthInfo[] = [];

const PICKS: Record<string, { title: string; kind?: string }> = {
  photos: { title: '1월, 2월 … 폴더가 들어 있는 사진 폴더를 고르세요' },
  song: { title: '노래 파일을 고르세요', kind: 'song' },
  font: { title: '서체 파일을 고르세요', kind: 'font' },
  logo: { title: '교회 로고 그림을 고르세요', kind: 'logo' },
  outDir: { title: '영상을 저장할 폴더를 고르세요' },
};

function fileUrl(p: string) {
  return (/^[A-Za-z]:/.test(p) ? 'file:///' : 'file://') + encodeURI(p.replace(/\\/g, '/')).replace(/#/g, '%23').replace(/\?/g, '%3F');
}

function show(key: keyof Settings) {
  const v = String(S[key] || '');
  const el = $(key + '-value');
  if (!el) return;
  if (key === 'logo') {
    $<HTMLImageElement>('logo-img').src = v ? fileUrl(v) : '';
    el.textContent = v ? baseName(v) : '';
    return;
  }
  const span = document.createElement('bdi');           // keeps a long path's start in place; cut on the left
  span.textContent = v ? (key === 'photos' || key === 'outDir' ? v : baseName(v)) : (key === 'font' ? '배민 한나체 Pro를 찾지 못했습니다. 골라 주세요' : '아직 고르지 않았습니다');
  el.replaceChildren(span);
  el.classList.toggle('set', !!v);
}

async function showMonths() {
  const box = $('months');
  months = S.photos ? await api.scan(S.photos) : [];
  box.hidden = !S.photos;
  if (!S.photos) return;
  box.innerHTML = '';
  if (!months.length) {
    const s = document.createElement('span');
    s.className = 'warn';
    s.textContent = '달 폴더(1월, 2월 …)를 찾지 못했습니다';
    box.appendChild(s);
    return;
  }
  for (const m of months) {
    const s = document.createElement('span');
    s.textContent = `${m.month}월 사진 ${m.photos}${m.videos ? ` · 영상 ${m.videos}` : ''}`;
    if (!m.photos) s.className = 'warn';
    box.appendChild(s);
  }
}

function check(): string {
  if (!S.photos) return '사진 폴더를 골라 주세요.';
  if (!months.length) return '사진 폴더 안에 1월, 2월 같은 달 폴더가 있어야 합니다.';
  if (!S.song) return '노래 파일을 골라 주세요.';
  if (!S.font) return '서체 파일을 골라 주세요.';
  if (!S.logo) return '교회 로고 그림을 골라 주세요.';
  return '';
}

let planState = { exists: false, edited: false };
async function refreshButton() {
  const msg = check();
  $('missing').textContent = msg;
  $<HTMLButtonElement>('make').disabled = !!msg;
  planState = msg ? { exists: false, edited: false } : await api.planStatus(S);
  $('edit').hidden = !planState.exists;
  $('edited-note').hidden = !planState.edited;
}

// ---------- templates ----------
let templates: TplInfo[] = [];
function tplMsg(t: string) { $('tpl-msg').textContent = t; }

async function showTemplates() {
  templates = await api.tplList();
  const sel = $<HTMLSelectElement>('tpl-select');
  sel.textContent = '';
  const o0 = document.createElement('option');
  o0.value = ''; o0.textContent = '기본 틀';
  sel.append(o0);
  for (const t of templates) {
    const o = document.createElement('option');
    o.value = t.id; o.textContent = `${t.name}  (${t.saved})`;
    sel.append(o);
  }
  if (!templates.some((t) => t.id === S.template)) S.template = '';
  sel.value = S.template;
  $<HTMLButtonElement>('tpl-export').disabled = !S.template;
  $<HTMLButtonElement>('tpl-delete').disabled = !S.template;
}

function fillForm() {
  for (const k of ['photos', 'song', 'font', 'logo', 'outDir'] as const) show(k);
  $<HTMLInputElement>('year').value = String(S.year);
  $<HTMLInputElement>('title').value = S.title;
  $<HTMLInputElement>('church').value = S.church;
  $<HTMLInputElement>('motto').value = S.motto;
  $<HTMLInputElement>('ending').value = S.ending || '';
  $<HTMLInputElement>('clipSound').checked = !!S.clipSound;
}

async function useTemplate(id: string) {
  S.template = id;
  if (id) Object.assign(S, await api.tplApply(id));
  fillForm();
  await api.saveSettings(S);
  await showTemplates();
  refreshButton();
  const t = templates.find((x) => x.id === id);
  tplMsg(t ? `'${t.name}' 틀을 불러왔습니다.` : '기본 틀을 씁니다. 글자는 지금 적힌 그대로입니다.');
}

function askName(initial: string): Promise<string> {
  const d = $<HTMLDialogElement>('name-dialog');
  const inp = $<HTMLInputElement>('tpl-name');
  inp.value = initial;
  return new Promise((resolve) => {
    d.onclose = () => resolve(d.returnValue === 'ok' ? inp.value.trim() : '');
    d.showModal();
    inp.select();
  });
}

function initTemplates() {
  $('tpl-select').onchange = () => useTemplate($<HTMLSelectElement>('tpl-select').value);
  $('tpl-save').onclick = async () => {
    await save();
    const cur = templates.find((t) => t.id === S.template);
    const name = await askName(cur ? cur.name : `${S.church} 틀`);
    if (!name) return;
    S.template = await api.tplSave(name, S);
    Object.assign(S, await api.tplApply(S.template));
    fillForm();
    await api.saveSettings(S);
    await showTemplates();
    tplMsg(`'${name}' 틀로 저장했습니다.`);
  };
  $('tpl-import').onclick = async () => {
    const r = await api.tplImport();
    if (r.error) { tplMsg('불러오지 못했습니다: ' + r.error); return; }
    if (r.id) await useTemplate(r.id);
  };
  $('tpl-export').onclick = async () => {
    if (!S.template) return;
    const f = await api.tplExport(S.template);
    if (f) tplMsg(`파일로 내보냈습니다: ${f}`);
  };
  $('tpl-delete').onclick = async () => {
    const t = templates.find((x) => x.id === S.template);
    if (!t || !confirm(`'${t.name}' 틀을 지울까요? 지운 틀은 되살릴 수 없습니다.`)) return;
    await api.tplDelete(t.id);
    S.template = '';
    await api.saveSettings(S);
    await showTemplates();
    tplMsg(`'${t.name}' 틀을 지웠습니다.`);
  };
}

async function openEditor() {
  await save();
  await api.openEditor(S);
}

async function save() {
  for (const k of ['title', 'church', 'motto'] as const) S[k] = $<HTMLInputElement>(k).value.trim() || S[k];
  S.ending = $<HTMLInputElement>('ending').value.trim();
  S.year = parseInt($<HTMLInputElement>('year').value, 10) || S.year;
  const r = document.querySelector<HTMLInputElement>('input[name=length]:checked');
  S.length = (r?.value as 'test' | 'full') || 'test';
  S.clipSound = $<HTMLInputElement>('clipSound').checked;
  const mm = document.querySelector<HTMLInputElement>('input[name=musicMode]:checked');
  S.musicMode = (mm?.value as Settings['musicMode']) || S.musicMode || 'whole';
  S.musicMinutes = parseFloat($<HTMLSelectElement>('musicMinutes').value) || 3;
  await api.saveSettings(S);
}

// ---------- music length ----------
let music: MusicInfo | null = null;
let musicFor = '';
const mmss = (t: number) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
const ko = (t: number) => (t >= 60 ? `${Math.floor(t / 60)}분 ` : '') + `${Math.round(t % 60)}초`;

/** The stretch of the song the video will use, in seconds. */
function musicRange(): [number, number, boolean] {
  if (!music) return [0, 0, false];
  const end = music.bar_times[music.bar_times.length - 1];
  if (S.musicMode === 'auto') {
    return [...autoRange(), true] as [number, number, boolean];
  }
  if (S.musicMode === 'manual' && S.musicEnd > S.musicStart) return [S.musicStart, S.musicEnd, S.musicEnd < music.duration - 3];
  return [music.bar_times[0], Math.max(end, music.duration - 1), false];
}
function autoRange(): [number, number] {
  const m = Math.round(+S.musicMinutes) || 3;
  const r = music!.suggest[`${m}-${m + 1}`] || music!.suggest['3-4'];
  return [r[0], r[1]];
}
const snap = (t: number) => music!.bar_times.reduce((a, b) => (Math.abs(b - t) < Math.abs(a - t) ? b : a));

function drawStrip() {
  const cv = $<HTMLCanvasElement>('music-strip');
  const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  const g = cv.getContext('2d')!;
  g.scale(dpr, dpr);
  g.clearRect(0, 0, w, h);
  if (!music) return;
  const X = (t: number) => (t / music!.duration) * w;
  const [a, b, cut] = musicRange();
  const base = h - 16;
  music.bars.forEach(([t, lv], i) => {
    const t2 = i + 1 < music!.bars.length ? music!.bars[i + 1][0] : music!.duration;
    const bh = [10, 26, 44][lv] || 10;
    const inside = t >= a - 0.01 && t < b - 0.01;
    g.fillStyle = inside ? (lv === 2 ? '#0C4237' : lv === 1 ? '#3F7A69' : '#9DBDB1') : '#E3E0D6';
    g.fillRect(X(t) + 0.5, base - bh, Math.max(1, X(t2) - X(t) - 1), bh);
    if ((music!.instrumental?.[i] ?? 0) >= 0.5) {          // an interlude: no singing
      g.fillStyle = '#D9B66A';
      g.fillRect(X(t), base + 2, Math.max(1, X(t2) - X(t)), 3);
    }
  });
  if (cut) {                                       // the fade-out: stripes over its last seconds
    const f0 = X(Math.max(a, b - music.fade + 1.5)), f1 = X(b + 1.5);
    g.save(); g.beginPath(); g.rect(f0, 6, f1 - f0, base - 6); g.clip();
    g.strokeStyle = 'rgba(238,123,106,.75)'; g.lineWidth = 2;
    for (let x = f0 - base; x < f1; x += 7) { g.beginPath(); g.moveTo(x, base); g.lineTo(x + base, 6); g.stroke(); }
    g.restore();
  }
  for (const [t, label] of [[a, '시작'], [b, '끝']] as [number, string][]) {   // the two handles
    g.fillStyle = '#EE7B6A';
    g.fillRect(X(t) - 1.5, 2, 3, base - 2);
    g.beginPath(); g.arc(X(t), 8, 6, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#1F2A27'; g.font = '11px -apple-system, sans-serif';
    g.textAlign = label === '시작' ? 'left' : 'right';
    g.fillText(label, X(t) + (label === '시작' ? 9 : -9), 12);
  }
  g.fillStyle = '#6B746F'; g.font = '11px -apple-system, sans-serif'; g.textAlign = 'center';
  for (let t = 60; t < music.duration - 10; t += 60) g.fillText(`${t / 60}분`, X(t), h - 3);
}

function showMusic() {
  const panel = $('music-panel');
  panel.hidden = S.length !== 'full';
  if (panel.hidden) return;
  const r = document.querySelector<HTMLInputElement>(`input[name=musicMode][value=${S.musicMode || 'whole'}]`);
  if (r) r.checked = true;
  $<HTMLSelectElement>('musicMinutes').value = String(Math.round(+S.musicMinutes) || 3);
  if (!S.song) { $('music-note').textContent = '노래를 먼저 고르세요.'; music = null; drawStrip(); $('range-text').textContent = ''; return; }
  if (musicFor !== S.song) {
    musicFor = S.song; music = null;
    $('music-note').textContent = '노래를 살펴보고 있습니다… (처음 한 번은 10초쯤 걸립니다)';
    $('range-text').textContent = '';
    drawStrip();
    const want = S.song;
    api.musicInfo(want).then((m) => {
      if (S.song !== want) return;
      if (m.error) { $('music-note').textContent = '노래를 읽지 못했습니다: ' + m.error; return; }
      music = m;
      showMusic();
    });
    return;
  }
  if (!music) return;
  $('song-len').textContent = `(${mmss(music.duration)})`;
  const [a, b, cut] = musicRange();
  $('music-note').textContent = S.musicMode === 'auto'
    ? '노래 처음부터 시작해, 노래가 쉬는 간주에서 소리가 줄며 끝나도록 골랐습니다.'
    : S.musicMode === 'manual' ? '손잡이를 끌거나 아래 듣기 버튼으로 확인하세요.' : '노래를 끝까지 씁니다.';
  $('range-text').textContent = `${mmss(a)} ~ ${mmss(b)} · 영상 약 ${ko(b - a + (cut ? 1.5 : 1))}` +
    (cut ? ` · 끝 ${Math.round(music.fade)}초 동안 소리가 줄어듭니다` : '');
  drawStrip();
}

function initMusic() {
  const cv = $<HTMLCanvasElement>('music-strip');
  let drag: 'start' | 'end' | null = null;
  const tAt = (e: PointerEvent) => ((e.clientX - cv.getBoundingClientRect().left) / cv.clientWidth) * (music ? music.duration : 1);
  cv.addEventListener('pointerdown', (e) => {
    if (!music) return;
    const [a, b] = musicRange();
    const t = tAt(e);
    drag = Math.abs(t - a) < Math.abs(t - b) ? 'start' : 'end';
    if (S.musicMode !== 'manual') { S.musicStart = a; S.musicEnd = b; S.musicMode = 'manual'; }
    try { cv.setPointerCapture(e.pointerId); } catch { /* a synthetic pointer */ }
    move(e);
  });
  const move = (e: PointerEvent) => {
    if (!drag || !music) return;
    const t = snap(Math.min(Math.max(tAt(e), 0), music.duration));
    if (drag === 'start') S.musicStart = Math.min(t, snap(S.musicEnd - 60));
    else S.musicEnd = Math.max(t, snap(S.musicStart + 60));
    showMusic();
  };
  cv.addEventListener('pointermove', move);
  cv.addEventListener('pointerup', async () => { if (drag) { drag = null; await api.saveSettings(S); } });
  document.querySelectorAll<HTMLInputElement>('input[name=musicMode]').forEach((r) => r.addEventListener('change', () => {
    S.musicMode = r.value as Settings['musicMode'];
    if (S.musicMode === 'manual' && music && !(S.musicEnd > S.musicStart)) {
      [S.musicStart, S.musicEnd] = autoRange();
    }
    showMusic();
  }));
  $('musicMinutes').addEventListener('change', async () => {
    S.musicMinutes = parseFloat($<HTMLSelectElement>('musicMinutes').value) || 3;
    S.musicMode = 'auto';
    await api.saveSettings(S);
    showMusic();
  });
  window.addEventListener('resize', drawStrip);

  // listening: the start of the stretch, or its end with the same fade-out the video will have
  const au = $<HTMLAudioElement>('song-audio');
  let timer = 0;
  const stop = () => { au.pause(); cancelAnimationFrame(timer); $('play-stop').hidden = true; };
  const play = (from: number, to: number, fadeFrom: number) => {
    if (!music) return;
    stop();
    if (!au.src || decodeURI(au.src) !== decodeURI(fileUrl(S.song))) au.src = fileUrl(S.song);
    au.currentTime = Math.max(0, from); au.volume = 1;
    au.play();
    $('play-stop').hidden = false;
    const tick = () => {
      const t = au.currentTime;
      au.volume = t > fadeFrom ? Math.max(0, Math.min(1, (to - t) / Math.max(0.1, to - fadeFrom))) : 1;
      if (t >= to || au.paused) { stop(); return; }
      timer = requestAnimationFrame(tick);
    };
    timer = requestAnimationFrame(tick);
  };
  $('play-start').onclick = () => { const [a] = musicRange(); play(a - 0.4, a + 12, 1e9); };
  $('play-end').onclick = () => {
    const [, b, cut] = musicRange();
    if (!music) return;
    if (cut) play(b - music.fade - 6, b + 1.5, b - music.fade + 1.5);
    else play(Math.max(0, b - 14), music.duration, 1e9);
  };
  $('play-stop').onclick = stop;
}

// ---------- progress ----------
const STAGES = ['prepare', 'analyze', 'plan', 'render'];
const STATUS: Record<string, string> = {
  prepare: '사진을 똑바로 세우고 찍은 날짜를 읽고 있습니다',
  analyze: '노래의 박자와 커지는 대목을 찾고 있습니다',
  plan: '사진을 고르고 박자에 맞춰 배치하고 있습니다',
  render: '영상을 한 장면씩 그리고 있습니다',
};
let weights: Record<string, number> = {};
let renderStart = 0;

function setStage(stage: string, frac: number, extra = '') {
  const idx = STAGES.indexOf(stage);
  document.querySelectorAll<HTMLLIElement>('.stages li').forEach((li, i) => {
    li.classList.toggle('done', i < idx || (i === idx && frac >= 1));
    li.classList.toggle('active', i === idx && frac < 1);
  });
  let total = 0;
  STAGES.forEach((s, i) => { if (i < idx) total += weights[s]; });
  total += weights[stage] * Math.min(1, frac);
  $('bar-fill').style.width = `${Math.round(total * 100)}%`;
  $('run-status').textContent = `${STATUS[stage]}… ${Math.floor(frac * 100)}%${extra}`;
}

api.onProgress(({ stage, done, total }) => {
  const frac = total ? done / total : 1;
  let extra = '';
  if (stage === 'render') {
    if (done === 0 || !renderStart) renderStart = Date.now();
    const el = (Date.now() - renderStart) / 1000;
    if (frac > 0.03 && frac < 1) {
      const left = Math.round(el / frac - el);
      extra = left >= 60 ? ` · 약 ${Math.ceil(left / 60)}분 남음` : ` · 약 ${left}초 남음`;
    }
  }
  setStage(stage, frac, extra);
});

api.onLog((line) => {
  const pre = $('log');
  pre.textContent = (pre.textContent + line + '\n').slice(-20000);
  pre.scrollTop = pre.scrollHeight;
});

async function make() {
  await save();
  planState = await api.planStatus(S);
  if (planState.edited && !confirm('손본 내용이 사라지고 장면을 새로 짭니다. 계속할까요?')) return;
  weights = S.length === 'full'
    ? { prepare: 0.2, analyze: 0.04, plan: 0.01, render: 0.75 }
    : { prepare: 0.45, analyze: 0.1, plan: 0.02, render: 0.43 };
  renderStart = 0;
  $('form-view').hidden = true;
  $('run-view').hidden = false;
  $('result').hidden = true;
  $('failure').hidden = true;
  $('running-actions').hidden = false;
  const [ma, mb, mcut] = musicRange();
  $('run-title').textContent = S.length !== 'full' ? '30초 시험 영상을 만들고 있습니다'
    : mcut ? `약 ${ko(mb - ma)} 영상을 만들고 있습니다` : '노래 전체 영상을 만들고 있습니다';
  $('log').textContent = '';
  setStage('prepare', 0);

  const r = await api.make(S);
  $('running-actions').hidden = true;
  if (r.ok && r.out) {
    document.querySelectorAll('.stages li').forEach((li) => { li.classList.remove('active'); li.classList.add('done'); });
    $('bar-fill').style.width = '100%';
    $('run-title').textContent = '영상이 완성되었습니다';
    $('run-status').textContent = '';
    $('result').hidden = false;
    $('out-path').textContent = r.out;
    const v = $<HTMLVideoElement>('player');
    v.src = fileUrl(r.out);
    $('reveal').onclick = () => api.reveal(r.out!);
  } else if (r.error === 'cancelled') {
    backToForm();
  } else {
    $('run-title').textContent = '영상을 만들지 못했습니다';
    $('run-status').textContent = '';
    $('failure').hidden = false;
    $('error-msg').textContent = '아래 자세한 내용을 캡처해서 보내 주시면 고치겠습니다.';
    $('error-detail').textContent = r.error || '';
  }
}

function backToForm() {
  $<HTMLVideoElement>('player').pause();
  $('run-view').hidden = true;
  $('form-view').hidden = false;
  refreshButton();
}

async function init() {
  S = await api.loadSettings();
  fillForm();
  await showTemplates();
  initTemplates();
  const radio = document.querySelector<HTMLInputElement>(`input[name=length][value=${S.length}]`);
  if (radio) radio.checked = true;
  await showMonths();
  refreshButton();
  initMusic();
  showMusic();

  document.querySelectorAll<HTMLButtonElement>('button[data-pick]').forEach((b) => {
    b.onclick = async () => {
      const key = b.dataset.pick as keyof Settings;
      const p = PICKS[key];
      const v = p.kind ? await api.pickFile(p.title, p.kind) : await api.pickFolder(p.title);
      if (!v) return;
      (S as any)[key] = v;
      show(key);
      if (key === 'photos') await showMonths();
      refreshButton();
      await save();
      if (key === 'song') { S.musicStart = 0; S.musicEnd = 0; if (S.musicMode === 'manual') S.musicMode = 'auto'; showMusic(); }
    };
  });
  document.querySelectorAll('input').forEach((i) => i.addEventListener('change', async () => {
    await save();
    if (i.name === 'length') { refreshButton(); showMusic(); }
  }));
  $('edit').onclick = openEditor;
  $('edit2').onclick = openEditor;
  $('make').onclick = make;
  $('cancel').onclick = () => api.cancel();
  $('again').onclick = backToForm;
  $('back').onclick = backToForm;
}

init();
