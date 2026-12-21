// Main process: window, file pickers, settings, and running the montage engine.
import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron';
import { spawn, ChildProcess } from 'child_process';
import * as crypto from 'crypto';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

const isWin = process.platform === 'win32';
let win: BrowserWindow | null = null;
let job: ChildProcess | null = null;
let cancelled = false;

// ---------- where things are ----------
const repoRoot = path.resolve(__dirname, '..', '..');            // app/dist -> project folder (development)

function engineCommand(): { cmd: string; pre: string[] } {
  if (app.isPackaged) {
    const exe = path.join(process.resourcesPath, 'engine', isWin ? 'montage-engine.exe' : 'montage-engine');
    return { cmd: exe, pre: [] };
  }
  const py = path.join(repoRoot, '.venv', isWin ? 'Scripts/python.exe' : 'bin/python');
  return { cmd: py, pre: ['-u', path.join(repoRoot, 'engine', 'cli.py')] };
}

function ffmpegPath(): string {
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const p: string = require('ffmpeg-static');
  return p.replace('app.asar' + path.sep, 'app.asar.unpacked' + path.sep);
}

function assetPath(name: string): string {
  // assets are unpacked from app.asar so the Python engine can read them
  return path.join(app.getAppPath().replace(/app\.asar$/, 'app.asar.unpacked'), 'assets', name);
}

const settingsFile = () => path.join(app.getPath('userData'), 'settings.json');
const defaultTemplateFile = () => app.isPackaged
  ? path.join(process.resourcesPath, 'default_template.json')
  : path.join(repoRoot, 'engine', 'default_template.json');

function findDefaultFont(): string {
  const home = os.homedir();
  const dirs = isWin
    ? [path.join(process.env.LOCALAPPDATA || '', 'Microsoft', 'Windows', 'Fonts'), 'C:\\Windows\\Fonts']
    : [path.join(home, 'Library', 'Fonts'), '/Library/Fonts'];
  const names = ['BMHANNAPro.ttf', 'BMHANNAProOTF.otf', 'BMHANNAPro.otf', 'BMHANNAPro_ttf.ttf'];
  for (const d of dirs) for (const n of names) {
    const p = path.join(d, n);
    if (fs.existsSync(p)) return p;
  }
  return '';
}

function defaults() {
  const year = new Date().getMonth() >= 9 ? new Date().getFullYear() : new Date().getFullYear() - 1;
  return {
    photos: '', song: '', font: findDefaultFont(), logo: assetPath('logo_default.png'),
    year, title: '진숲의 흔적들', church: '진실한숲교회',
    motto: '하나님, 우리, 세상을 향해 진실하게 대답하는 교회', ending: '',
    length: 'test', outDir: path.join(app.getPath('videos'), 'TracesMaker'), template: '', clipSound: false,
    musicMode: 'whole', musicMinutes: 3, musicStart: 0, musicEnd: 0,
  };
}

function loadSettings() {
  const d = defaults();
  try {
    const s = JSON.parse(fs.readFileSync(settingsFile(), 'utf8'));
    const merged = { ...d, ...s };
    if (!merged.font || !fs.existsSync(merged.font)) merged.font = d.font;
    if (!merged.logo || !fs.existsSync(merged.logo)) merged.logo = d.logo;
    if (merged.template && !fs.existsSync(templateFile(merged.template))) merged.template = '';
    return merged;
  } catch {
    return d;
  }
}

// ---------- templates ('틀'): opening/ending scenes plus the church's words, logo and font ----------
// userData/templates/<id>/template.json (+ logo and font copies). Exported as one JSON file with the
// logo and font inside, so it can be carried to another computer or kept for next year.
interface Template {
  version: number; name: string; saved: string;
  settings: { title: string; church: string; motto: string; ending: string };
  logo: string; font: string; scenes: any;
}
const templatesDir = () => path.join(app.getPath('userData'), 'templates');
const templateFile = (id: string) => path.join(templatesDir(), id, 'template.json');
const readTemplate = (id: string): Template => JSON.parse(fs.readFileSync(templateFile(id), 'utf8'));
const defaultScenes = () => JSON.parse(fs.readFileSync(defaultTemplateFile(), 'utf8'));
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

function listTemplates() {
  if (!fs.existsSync(templatesDir())) return [];
  return fs.readdirSync(templatesDir())
    .filter((id) => fs.existsSync(templateFile(id)))
    .map((id) => { const t = readTemplate(id); return { id, name: t.name, saved: t.saved }; })
    .sort((a, b) => a.name.localeCompare(b.name, 'ko'));
}

function newTemplateId() { return 't' + Date.now().toString(36); }

function copyInto(dir: string, src: string, base: string): string {
  if (!src || !fs.existsSync(src)) return '';
  const name = base + path.extname(src).toLowerCase();
  const dst = path.join(dir, name);
  if (path.resolve(src) !== path.resolve(dst)) fs.copyFileSync(src, dst);
  return name;
}

/** Save the current words, logo and font with scenes (from the chosen template, or the default). */
function saveTemplate(name: string, s: any, scenes?: any): string {
  const existing = listTemplates().find((t) => t.name === name);
  const id = existing ? existing.id : newTemplateId();
  const dir = path.join(templatesDir(), id);
  fs.mkdirSync(dir, { recursive: true });
  if (!scenes) {
    scenes = s.template && fs.existsSync(templateFile(s.template)) ? readTemplate(s.template).scenes : defaultScenes();
  }
  const t: Template = {
    version: 1, name, saved: today(),
    settings: { title: s.title, church: s.church, motto: s.motto, ending: s.ending || '' },
    logo: copyInto(dir, s.logo, 'logo'), font: copyInto(dir, s.font, 'font'),
    scenes: { ...scenes, name },
  };
  fs.writeFileSync(templateFile(id), JSON.stringify(t, null, 1));
  return id;
}

function applyTemplate(id: string) {
  const t = readTemplate(id);
  const dir = path.join(templatesDir(), id);
  const out: any = { ...t.settings, template: id };
  if (t.logo) out.logo = path.join(dir, t.logo);
  if (t.font) out.font = path.join(dir, t.font);
  return out;
}

function exportTemplate(id: string, file: string) {
  const t = readTemplate(id);
  const dir = path.join(templatesDir(), id);
  const pack = (f: string) => (f ? { name: f, data: fs.readFileSync(path.join(dir, f)).toString('base64') } : null);
  fs.writeFileSync(file, JSON.stringify({ kind: 'traces-template', ...t, logo: pack(t.logo), font: pack(t.font) }));
}

function importTemplate(file: string): string {
  const p = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (p.kind !== 'traces-template' || !p.scenes) throw new Error('틀 파일이 아닙니다.');
  let name = p.name || '불러온 틀';
  const names = new Set(listTemplates().map((t) => t.name));
  for (let k = 2; names.has(name); k++) name = `${p.name} (${k})`;
  const id = newTemplateId();
  const dir = path.join(templatesDir(), id);
  fs.mkdirSync(dir, { recursive: true });
  const unpack = (x: any) => {
    if (!x || !x.data) return '';
    const f = path.basename(x.name);
    fs.writeFileSync(path.join(dir, f), Buffer.from(x.data, 'base64'));
    return f;
  };
  const t: Template = { version: 1, name, saved: p.saved || today(), settings: p.settings,
    logo: unpack(p.logo), font: unpack(p.font), scenes: { ...p.scenes, name } };
  fs.writeFileSync(templateFile(id), JSON.stringify(t, null, 1));
  return id;
}

function registerTemplates() {
  ipcMain.handle('tpl:list', () => listTemplates());
  ipcMain.handle('tpl:apply', (_e, id: string) => applyTemplate(id));
  ipcMain.handle('tpl:save', (_e, name: string, s) => saveTemplate(name, s));
  ipcMain.handle('tpl:delete', (_e, id: string) => fs.rmSync(path.join(templatesDir(), id), { recursive: true, force: true }));
  ipcMain.handle('tpl:export', async (_e, id: string) => {
    const r = await dialog.showSaveDialog(win!, {
      title: '틀을 파일로 내보내기', defaultPath: path.join(app.getPath('documents'), `traces_template_${today()}.json`),
      filters: [{ name: '틀 파일', extensions: ['json'] }],
    });
    if (r.canceled || !r.filePath) return '';
    exportTemplate(id, r.filePath);
    return r.filePath;
  });
  ipcMain.handle('tpl:import', async () => {
    const r = await dialog.showOpenDialog(win!, {
      title: '틀 파일 불러오기', properties: ['openFile'], filters: [{ name: '틀 파일', extensions: ['json'] }],
    });
    if (r.canceled || !r.filePaths[0]) return { id: '' };
    try { return { id: importTemplate(r.filePaths[0]) }; } catch (e: any) { return { id: '', error: String(e.message || e) }; }
  });
  // from the editing screen: keep this scene's layout in the chosen template (a new one if none is chosen)
  ipcMain.handle('tpl:capture', (_e, key: string, scene: any) => {
    const s = loadSettings();
    let created = false;
    if (!s.template) {
      const base = `${s.church} 틀`;
      const names = new Set(listTemplates().map((t) => t.name));
      let name = base;
      for (let k = 2; names.has(name); k++) name = `${base} ${k}`;
      s.template = saveTemplate(name, s);
      created = true;
      fs.writeFileSync(settingsFile(), JSON.stringify(s, null, 1));
    }
    const t = readTemplate(s.template);
    t.scenes[key] = { ...(t.scenes[key] || {}), ...scene };
    t.saved = today();
    fs.writeFileSync(templateFile(s.template), JSON.stringify(t, null, 1));
    return { name: t.name, created };
  });
}

// ---------- month folders (quick look, before the engine runs) ----------
const MONTHS_EN = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
function monthOf(name: string): number | null {
  const s = name.trim().toLowerCase();
  const m = s.match(/^(\d{1,2})/);
  if (m && +m[1] >= 1 && +m[1] <= 12) return +m[1];
  const i = MONTHS_EN.findIndex((n) => s.startsWith(n));
  return i >= 0 ? i + 1 : null;
}

function scanFolder(dir: string) {
  const months: { month: number; folder: string; photos: number; videos: number }[] = [];
  for (const d of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!d.isDirectory()) continue;
    const m = monthOf(d.name);
    if (!m) continue;
    let photos = 0, videos = 0;
    for (const f of fs.readdirSync(path.join(dir, d.name))) {
      if (f.startsWith('.')) continue;
      const ext = path.extname(f).toLowerCase();
      if (['.jpg', '.jpeg', '.png', '.heic', '.heif'].includes(ext)) photos++;
      else if (['.mp4', '.mov', '.m4v'].includes(ext)) videos++;
    }
    months.push({ month: m, folder: d.name, photos, videos });
  }
  return months.sort((a, b) => a.month - b.month);
}

function freeName(dir: string, base: string): string {
  let p = path.join(dir, base + '.mp4');
  for (let k = 2; fs.existsSync(p); k++) p = path.join(dir, `${base}_${k}.mp4`);
  return p;
}

// ---------- window ----------
function createWindow() {
  win = new BrowserWindow({
    width: 1080, height: 820, minWidth: 900, minHeight: 680,
    title: '진숲의 흔적들 만들기', backgroundColor: '#F7F3EA',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false },
  });
  win.setMenuBarVisibility(false);
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
}

app.whenReady().then(() => {
  ipcMain.handle('settings:load', () => loadSettings());
  ipcMain.handle('settings:save', (_e, s) => {
    fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
    fs.writeFileSync(settingsFile(), JSON.stringify(s, null, 1));
  });
  ipcMain.handle('pick:folder', async (_e, title: string) => {
    const r = await dialog.showOpenDialog(win!, { title, properties: ['openDirectory', 'createDirectory'] });
    return r.canceled ? '' : r.filePaths[0];
  });
  ipcMain.handle('pick:file', async (_e, title: string, kind: string) => {
    const filters = {
      song: [{ name: '음원', extensions: ['mp3', 'm4a', 'wav', 'aac', 'flac'] }],
      font: [{ name: '서체', extensions: ['ttf', 'otf'] }],
      logo: [{ name: '그림', extensions: ['png', 'jpg', 'jpeg'] }],
    }[kind] || [];
    const r = await dialog.showOpenDialog(win!, { title, properties: ['openFile'], filters });
    return r.canceled ? '' : r.filePaths[0];
  });
  ipcMain.handle('scan', (_e, dir: string) => {
    try { return scanFolder(dir); } catch { return []; }
  });
  ipcMain.handle('music:info', (_e, song: string) => musicInfo(song));
  ipcMain.handle('reveal', (_e, p: string) => shell.showItemInFolder(p));
  ipcMain.handle('open', (_e, p: string) => shell.openPath(p));
  ipcMain.handle('cancel', () => {
    if (job) { cancelled = true; stopJob(job); }
  });
  ipcMain.handle('make', (_e, s) => runEngine(s));
  registerEditor();
  registerTemplates();
  createWindow();
});

app.on('window-all-closed', () => {
  if (job) stopJob(job);
  app.quit();
});

// ---------- running the engine ----------
/** Stop the engine and the ffmpeg it started (on Windows killing the parent alone leaves ffmpeg running). */
function stopJob(p: ChildProcess) {
  if (isWin && p.pid) spawn('taskkill', ['/pid', String(p.pid), '/T', '/F'], { windowsHide: true });
  else p.kill();
}

const workDir = (s: any) => path.join(app.getPath('userData'), 'work',
  crypto.createHash('sha1').update(s.photos).digest('hex').slice(0, 12));
const planFile = (work: string, length: string) => path.join(work, `plan_${length === 'full' ? 'full' : 'test'}.json`);
let current: { work: string; plan: string; outDir: string; base: string } | null = null;

function runEngine(s: any): Promise<{ ok: boolean; out?: string; error?: string }> {
  const work = workDir(s);
  fs.mkdirSync(work, { recursive: true });
  fs.mkdirSync(s.outDir, { recursive: true });
  const base = `traces_${s.year}_${s.length === 'full' ? musicTag(s) : 'test'}`;
  const out = freeName(s.outDir, base);
  const plan = planFile(work, s.length);
  current = { work, plan, outDir: s.outDir, base };
  return spawnEngine(['make', s.photos, s.song, work, out,
    '--logo', s.logo, '--font', s.font, '--year', String(s.year),
    '--title', s.title, '--church', s.church, '--motto', s.motto, '--ending', s.ending || '',
    s.length === 'full' ? '--full' : '--test', '--plan-file', plan, ...(s.clipSound ? ['--clip-sound'] : []),
    ...(s.length === 'full' ? musicArgs(s) : []),
    ...(s.template && fs.existsSync(templateFile(s.template)) ? ['--template', templateFile(s.template)] : [])], out);
}

function spawnEngine(engineArgs: string[], out: string, quiet = false): Promise<{ ok: boolean; out?: string; error?: string }> {
  const { cmd, pre } = engineCommand();
  const send = (ch: string, v: any) => !quiet && win && !win.isDestroyed() && win.webContents.send(ch, v);
  return new Promise((resolve) => {
    cancelled = false;
    let errText = '';
    const child = spawn(cmd, [...pre, ...engineArgs], {
      env: { ...process.env, MONTAGE_FFMPEG: ffmpegPath(), PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
      windowsHide: true,
    });
    if (!quiet) job = child;
    let buf = '';
    child.stdout!.on('data', (d: Buffer) => {
      buf += d.toString('utf8');
      let i;
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        const m = line.match(/^@progress (\w+) (\d+) (\d+)$/);
        if (m) send('progress', { stage: m[1], done: +m[2], total: +m[3] });
        else if (line) send('log', line);
      }
    });
    child.stderr!.on('data', (d: Buffer) => {
      const t = d.toString('utf8');
      errText = (errText + t).slice(-4000);
      send('log', t.trim());
    });
    child.on('error', (e) => { errText += String(e); });
    child.on('close', (code) => {
      if (!quiet) job = null;
      if (cancelled && !quiet) resolve({ ok: false, error: 'cancelled' });
      else if (code === 0 && fs.existsSync(out)) resolve({ ok: true, out });
      else resolve({ ok: false, error: errText.trim() || `엔진이 코드 ${code}로 멈췄습니다.` });
    });
  });
}

// ---------- the music: the whole song, about N minutes chosen automatically, or a stretch the user picks ----------
function musicArgs(s: any): string[] {
  if (s.musicMode === 'auto') { const m = +s.musicMinutes || 3; return ['--music-range', `${m * 60}-${(m + 1) * 60}`]; }
  if (s.musicMode === 'manual' && +s.musicEnd > +s.musicStart)
    return ['--music-start', String(+s.musicStart), '--music-end', String(+s.musicEnd)];
  return [];
}
function musicTag(s: any): string {
  if (s.musicMode === 'auto') { const m = +s.musicMinutes || 3; return `${m}to${m + 1}min`; }
  if (s.musicMode === 'manual' && +s.musicEnd > +s.musicStart) return `${Math.round((s.musicEnd - s.musicStart) / 60)}min`;
  return 'full';
}
const songCache = (song: string) => path.join(app.getPath('userData'), 'songs',
  crypto.createHash('sha1').update(song).digest('hex').slice(0, 12));

async function musicInfo(song: string): Promise<any> {
  if (!song || !fs.existsSync(song)) return { error: '노래 파일을 찾지 못했습니다.' };
  const dir = songCache(song);
  const info = path.join(dir, 'music.json');
  const fresh = () => {
    try {   // an older app's music.json lacks the interlude measure: read the song again
      return fs.statSync(info).mtimeMs > fs.statSync(song).mtimeMs && 'instrumental' in readJson(info);
    } catch { return false; }
  };
  if (!fresh()) {
    fs.mkdirSync(dir, { recursive: true });
    try { fs.unlinkSync(info); } catch { /* none yet */ }
    const r = await spawnEngine(['music', song, dir], info, true);
    if (!r.ok) return { error: r.error || '노래를 읽지 못했습니다.' };
  }
  try { return readJson(info); } catch (e) { return { error: String(e) }; }
}

// ---------- editing screen ----------
function readJson(p: string) { return JSON.parse(fs.readFileSync(p, 'utf8')); }

function registerEditor() {
  ipcMain.handle('plan:status', (_e, s) => {
    if (!s.photos) return { exists: false, edited: false };
    const p = planFile(workDir(s), s.length);
    if (!fs.existsSync(p)) return { exists: false, edited: false };
    try { return { exists: true, edited: !!readJson(p).edited }; } catch { return { exists: false, edited: false }; }
  });
  ipcMain.handle('editor:open', (_e, s) => {
    const work = workDir(s);
    current = { work, plan: planFile(work, s.length), outDir: s.outDir,
      base: `traces_${s.year}_${s.length === 'full' ? musicTag(s) : 'test'}` };
    win!.loadFile(path.join(__dirname, 'renderer', 'editor.html'));
  });
  ipcMain.handle('editor:back', () => win!.loadFile(path.join(__dirname, 'renderer', 'index.html')));
  ipcMain.handle('editor:data', () => {
    if (!current || !fs.existsSync(current.plan)) return null;
    const plan = readJson(current.plan);
    const song = readJson(plan.song);
    const media = readJson(path.join(current.work, 'media.json'));
    return { plan, beats: song.beats, items: media.items, thumbs: path.join(current.work, 'thumbs'),
      media: plan.media_dir, planPath: current.plan };
  });
  ipcMain.handle('editor:save', (_e, plan) => {
    if (!current) return;
    plan.edited = true;
    fs.writeFileSync(current.plan, JSON.stringify(plan, null, 1));
  });
  let previewN = 0;
  ipcMain.handle('editor:preview', async (_e, plan, from: number, to: number) => {
    if (!current) return { ok: false, error: 'no plan' };
    const dir = path.join(current.work, 'preview');
    fs.mkdirSync(dir, { recursive: true });
    for (const f of fs.readdirSync(dir)) fs.rmSync(path.join(dir, f), { force: true });
    const pp = path.join(dir, 'plan.json');
    fs.writeFileSync(pp, JSON.stringify(plan));
    const out = path.join(dir, `preview_${++previewN}.mp4`);
    return spawnEngine(['render', pp, out, '', '--from', from.toFixed(3), '--to', to.toFixed(3), '--preview'], out, true);
  });
  ipcMain.handle('editor:render', async (_e, plan) => {
    if (!current) return { ok: false, error: 'no plan' };
    plan.edited = true;
    fs.writeFileSync(current.plan, JSON.stringify(plan, null, 1));
    fs.mkdirSync(current.outDir, { recursive: true });
    const out = freeName(current.outDir, current.base + '_edited');
    return spawnEngine(['render', current.plan, out], out);
  });
}
