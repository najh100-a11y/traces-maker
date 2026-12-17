// The page: choosing material, starting the engine, showing progress and the finished video.
interface Settings {
  photos: string; song: string; font: string; logo: string;
  year: number; title: string; church: string; motto: string; ending: string;
  length: 'test' | 'full'; outDir: string; template: string; clipSound: boolean;
}
interface TplInfo { id: string; name: string; saved: string }
interface MonthInfo { month: number; folder: string; photos: number; videos: number }
declare const api: {
  loadSettings(): Promise<Settings>;
  saveSettings(s: Settings): Promise<void>;
  pickFolder(title: string): Promise<string>;
  pickFile(title: string, kind: string): Promise<string>;
  scan(dir: string): Promise<MonthInfo[]>;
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
  await api.saveSettings(S);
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
  $('run-title').textContent = S.length === 'full' ? '노래 전체 영상을 만들고 있습니다' : '30초 시험 영상을 만들고 있습니다';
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
    };
  });
  document.querySelectorAll('input').forEach((i) => i.addEventListener('change', async () => {
    await save();
    if (i.name === 'length') refreshButton();
  }));
  $('edit').onclick = openEditor;
  $('edit2').onclick = openEditor;
  $('make').onclick = make;
  $('cancel').onclick = () => api.cancel();
  $('again').onclick = backToForm;
  $('back').onclick = backToForm;
}

init();
