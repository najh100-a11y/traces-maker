// The editing screen: every scene of the plan, laid out by month. Change photos, order, transitions,
// clip start, captions and texts; preview a stretch; render the edited plan.
(() => {
  type Shot = any;
  interface Item { file: string; kind: 'photo' | 'video'; month: number; w: number; h: number; duration?: number; date?: string }
  interface Data { plan: any; beats: number[]; items: Item[]; thumbs: string; media: string; planPath: string }
  interface Result { ok: boolean; out?: string; error?: string }
  const api = (window as any).api as {
    editorData(): Promise<Data | null>;
    editorSave(plan: unknown): Promise<void>;
    editorBack(): Promise<void>;
    editorPreview(plan: unknown, from: number, to: number): Promise<Result>;
    editorRender(plan: unknown): Promise<Result>;
    cancel(): Promise<void>;
    reveal(p: string): Promise<void>;
    onProgress(f: (p: { stage: string; done: number; total: number }) => void): void;
    tplCapture(key: string, scene: unknown): Promise<{ name: string; created: boolean }>;
  };

  const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
  const el = <K extends keyof HTMLElementTagNameMap>(tag: K, cls = '', text = '') => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  };
  const fileUrl = (p: string) =>
    (/^[A-Za-z]:/.test(p) ? 'file:///' : 'file://') + encodeURI(p.replace(/\\/g, '/')).replace(/#/g, '%23').replace(/\?/g, '%3F');
  const join = (a: string, b: string) => a.replace(/[\\/]$/, '') + '/' + b;
  const stem = (f: string) => f.replace(/\.[^.]+$/, '');
  const clock = (t: number) => {
    const m = Math.floor(t / 60), s = t - m * 60;
    return `${m}:${s.toFixed(1).padStart(4, '0')}`;
  };

  const TRANS: Record<string, string> = {
    zoom: '확대해 빨려 들어가기', spin: '빙글 돌기', glitch: '지직거리는 글리치', leak: '빛 번짐',
    whipL: '옆으로 휙 (왼쪽으로)', whipR: '옆으로 휙 (오른쪽으로)', whipU: '위로 휙', whipD: '아래로 휙',
    pop: '톡 튀어나오기', flash: '하얀 섬광과 함께 튀어나오기', cut: '그냥 바꾸기',
    split: '위아래에서 밀려들기', punch: '얼굴로 당겨 들어가기', fadein: '서서히 나타나기',
  };
  const SHORT: Record<string, string> = {
    zoom: '확대', spin: '돌기', glitch: '글리치', leak: '빛 번짐', whipL: '휙←', whipR: '휙→', whipU: '휙↑',
    whipD: '휙↓', pop: '팝', flash: '섬광', cut: '컷', split: '나누기', punch: '얼굴로', fadein: '나타나기',
  };
  const LAYOUTS: [string, string][] = [
    ['', '자동 (사진 모양에 맞춰)'], ['full', '화면 가득 채우기'],
    ['card', '흰 테두리 사진으로 살짝 기울여 놓기'], ['portrait', '흐린 배경 위에 세워 놓기'],
  ];
  const KIND_NAME: Record<string, string> = {
    title: '로고 인트로', cover: '단체사진 표지', end: '끝 화면', mosaic: '사진 아치 엔딩',
    split: '두 장 나누기', clip: '영상',
  };

  let D: Data;
  let plan: any;
  let shots: Shot[];
  let sel = 0;
  const undo: string[] = [];
  let saveTimer = 0;
  let dirty = false;                     // changed since the screen opened
  const flush = async () => { clearTimeout(saveTimer); if (dirty) await api.editorSave(plan); };
  const byFile = new Map<string, Item>();

  // ---------- time ----------
  const T0 = () => D.beats[plan.first_beat] - (plan.preroll || 0);
  const beatTime = (b: number) => {
    const i = Math.floor(b), f = b - i;
    const t = f && i + 1 < D.beats.length ? D.beats[i] * (1 - f) + D.beats[i + 1] * f : D.beats[i];
    return t - T0();
  };
  const shotStart = (i: number) => (i === 0 ? 0 : beatTime(shots[i].beat));
  const shotEnd = (i: number) => (i + 1 < shots.length ? beatTime(shots[i + 1].beat) : beatTime(plan.last_beat));
  const kindOf = (s: Shot) => s.kind || 'photo';
  const isCard = (s: Shot) => ['title', 'end', 'mosaic'].includes(kindOf(s));
  const isLinked = (i: number) => shots[i].trans === 'punch' && i > 0 && shots[i - 1].src === shots[i].src;

  // ---------- changes ----------
  function change(fn: () => void, redraw: 'all' | 'card' | 'none' = 'all') {
    undo.push(JSON.stringify(plan));
    if (undo.length > 80) undo.shift();
    dirty = true;
    fn();
    $<HTMLButtonElement>('undo').disabled = false;
    $('saved').textContent = '저장하는 중…';
    clearTimeout(saveTimer);
    saveTimer = window.setTimeout(async () => {
      await api.editorSave(plan);
      $('saved').textContent = '저장됨';
    }, 350);
    if (redraw === 'all') { drawStrip(); drawInspector(); } else if (redraw === 'card') redrawCard(sel);
  }

  function doUndo() {
    const prev = undo.pop();
    if (!prev) return;
    plan = JSON.parse(prev);
    shots = plan.shots;
    sel = Math.min(sel, shots.length - 1);
    $<HTMLButtonElement>('undo').disabled = !undo.length;
    api.editorSave(plan).then(() => { $('saved').textContent = '저장됨'; });
    drawStrip(); drawInspector();
  }

  /** Put a photo (with its focus point) into shot i, keeping the shot's timing and transition. */
  function setPhoto(i: number, file: string, slot = -1) {
    const it = byFile.get(file);
    const s = shots[i];
    const [fx, fy] = focusOf(it);
    if (slot >= 0) { s.src[slot] = [file, fx, fy]; return; }
    const old = s.src;
    s.src = file; s.fx = fx; s.fy = fy;
    delete s.layout;
    if (kindOf(s) === 'clip') { delete s.kind; delete s.from; }
    for (const j of chain(i, old)) { shots[j].src = file; shots[j].fx = fx; shots[j].fy = fy; }
  }
  /** The push-ins right after scene i that follow its photo (old). */
  function chain(i: number, old: any): number[] {
    const r: number[] = [];
    for (let j = i + 1; j < shots.length && shots[j].trans === 'punch' && shots[j].src === old; j++) r.push(j);
    return r;
  }
  function setClip(i: number, file: string) {
    const s = shots[i];
    const old = s.src;
    const it = byFile.get(file)!;
    const len = shotEnd(i) - shotStart(i);
    s.kind = 'clip'; s.src = file;
    s.from = Math.max(0, Math.round(((it.duration || len) - len) * 0.3 * 100) / 100);
    s.layout = it.h > it.w ? 'portrait' : 'full';
    delete s.fx; delete s.fy;
    const ch = chain(i, old);
    if (ch.length) shots.splice(i + 1, ch.length);   // a video has no push-ins: it simply plays on
    if (s.trans === 'punch' || s.trans === 'split') s.trans = 'zoom';
  }
  function focusOf(it?: Item): [number, number] {
    const faces: number[][] = (it as any)?.faces || [];
    if (!faces.length) return [0.5, 0.45];
    let sx = 0, sy = 0, sw = 0;
    for (const [x, y, w, h] of faces) { const a = w * h; sx += (x + w / 2) * a; sy += (y + h / 2) * a; sw += a; }
    return [Math.round(sx / sw * 1000) / 1000, Math.round(sy / sw * 1000) / 1000];
  }

  /** Swap what two scenes show (photos, clips or split pairs); timing and transitions stay. */
  function swap(a: number, b: number) {
    const A = shots[a], B = shots[b];
    const ka = kindOf(A), kb = kindOf(B);
    const movable = (k: string) => k === 'photo' || k === 'clip';
    if (!((movable(ka) && movable(kb)) || (ka === 'split' && kb === 'split'))) return false;
    if (isLinked(a) || isLinked(b)) return false;
    const KEYS = ['kind', 'src', 'fx', 'fy', 'from', 'layout'];
    const pick = (s: Shot) => Object.fromEntries(KEYS.filter((k) => k in s).map((k) => [k, s[k]]));
    const pa = pick(A), pb = pick(B);
    change(() => {
      const oldA = A.src, oldB = B.src;
      const chA = chain(a, oldA), chB = chain(b, oldB);
      for (const k of KEYS) { delete A[k]; delete B[k]; }
      Object.assign(A, pb); Object.assign(B, pa);
      const drop: number[] = [];
      for (const [s, ch] of [[A, chA], [B, chB]] as [Shot, number[]][]) {
        for (const j of ch) {
          if (kindOf(s) === 'clip') drop.push(j);      // a video has no push-ins: it simply plays on
          else { shots[j].src = s.src; shots[j].fx = s.fx; shots[j].fy = s.fy; }
        }
        if (kindOf(s) === 'clip' && s.trans === 'punch') s.trans = 'zoom';
      }
      for (const j of drop.sort((x, y) => y - x)) shots.splice(j, 1);
    });
    return true;
  }

  // ---------- scene strip ----------
  function thumb(file: string) { return fileUrl(join(D.thumbs, stem(file) + '.jpg')); }
  function badge() { return fileUrl(join(plan.assets_dir, 'logo_badge.png')); }

  function cardPics(s: Shot): string[] {
    const k = kindOf(s);
    if (k === 'split') return s.src.map((x: any) => thumb(x[0]));
    if (k === 'title' || k === 'end' || k === 'mosaic') return [badge()];
    return [thumb(s.src)];
  }

  function makeCard(i: number) {
    const s = shots[i];
    const k = kindOf(s);
    const c = el('div', 'scene');
    c.dataset.i = String(i);
    if (i === sel) c.classList.add('sel');
    if (isLinked(i)) c.classList.add('linked');
    const pics = el('div', 'pics');
    for (const u of cardPics(s)) {
      const im = el('img', isCard(s) ? 'contain' : '');
      im.src = u; im.draggable = false;
      pics.append(im);
    }
    c.append(pics);
    if (KIND_NAME[k]) c.append(el('span', 'kind', KIND_NAME[k] + (k === 'clip' && s.audio ? ' 🔊' : '')));
    else if (isLinked(i)) c.append(el('span', 'kind', '얼굴로'));
    const tag = el('div', 'tag');
    tag.append(el('span', '', clock(shotStart(i))), el('span', '', SHORT[s.trans] || ''));
    c.append(tag);
    c.onclick = () => select(i);
    // drag onto another scene to swap
    const draggable = (k === 'photo' || k === 'clip' || k === 'split') && !isLinked(i);
    c.draggable = draggable;
    c.ondragstart = (e) => { e.dataTransfer!.setData('text/plain', String(i)); e.dataTransfer!.effectAllowed = 'move'; };
    c.ondragover = (e) => { e.preventDefault(); c.classList.add('drop'); };
    c.ondragleave = () => c.classList.remove('drop');
    c.ondrop = (e) => {
      e.preventDefault(); c.classList.remove('drop');
      const from = parseInt(e.dataTransfer!.getData('text/plain'), 10);
      if (Number.isNaN(from) || from === i) return;
      if (swap(from, i)) select(i);
    };
    return c;
  }

  function redrawCard(i: number) {
    const old = document.querySelector(`.scene[data-i="${i}"]`);
    if (old) old.replaceWith(makeCard(i));
  }

  function groups() {
    const out: { key: string; name: string; month?: number; idx: number[] }[] = [];
    shots.forEach((s, i) => {
      let key: string, name: string;
      if (s.month) { key = 'm' + s.month; name = `${s.month}월`; }
      else if (i === 0 || kindOf(s) === 'cover') { key = 'open'; name = '처음'; }
      else { key = 'close'; name = '끝'; }
      const g = out[out.length - 1];
      if (g && g.key === key) g.idx.push(i);
      else out.push({ key, name, month: s.month, idx: [i] });
    });
    return out;
  }

  function drawStrip() {
    const strip = $('strip');
    const top = strip.scrollTop;
    strip.textContent = '';
    for (const g of groups()) {
      const box = el('div', 'group');
      const head = el('div', 'group-head');
      head.append(el('b', '', g.name),
        el('span', 'time', `${clock(shotStart(g.idx[0]))} – ${clock(shotEnd(g.idx[g.idx.length - 1]))}`));
      if (g.month) {
        const inp = el('input');
        const dflt = `${plan.year}년 ${g.month}월의 흔적들`;
        inp.placeholder = `자막: ${dflt}`;
        inp.title = '왼쪽 위 달 자막. 비워 두면 기본 문구를 씁니다.';
        inp.value = (plan.labels || {})[String(g.month)] || '';
        inp.onchange = () => change(() => {
          plan.labels = plan.labels || {};
          const v = inp.value.trim();
          if (v) plan.labels[String(g.month)] = v; else delete plan.labels[String(g.month)];
        }, 'none');
        head.append(inp);
      }
      const cards = el('div', 'cards');
      for (const i of g.idx) cards.append(makeCard(i));
      box.append(head, cards);
      strip.append(box);
    }
    strip.scrollTop = top;
  }

  function select(i: number) {
    if (i < 0 || i >= shots.length) return;
    document.querySelector('.scene.sel')?.classList.remove('sel');
    sel = i;
    const c = document.querySelector(`.scene[data-i="${i}"]`);
    c?.classList.add('sel');
    c?.scrollIntoView({ block: 'nearest' });
    drawInspector();
  }

  // ---------- inspector ----------
  function field(label: string, ...kids: (HTMLElement | string)[]) {
    const f = el('div', 'field');
    f.append(el('div', 'flabel', label), ...kids);
    return f;
  }
  function hint(t: string) { return el('p', 'hint', t); }

  function photoBox(file: string, fx: number, fy: number, onFocus: (x: number, y: number) => void,
    onPick: () => void, pickLabel = '사진 바꾸기') {
    const p = el('div', 'photo');
    const wrap = el('div', 'focus-wrap');
    const im = el('img');
    im.src = fileUrl(join(D.media, file));
    const dot = el('div', 'focus-dot');
    const place = () => {
      // where the picture actually sits inside the box (object-fit: contain)
      const bw = im.clientWidth, bh = im.clientHeight, r = im.naturalWidth / im.naturalHeight;
      const w = Math.min(bw, bh * r), h = w / r;
      dot.style.left = `${(bw - w) / 2 + fx * w}px`;
      dot.style.top = `${(bh - h) / 2 + fy * h}px`;
    };
    im.onload = place;
    wrap.onclick = (e) => {
      const rc = im.getBoundingClientRect(), r = im.naturalWidth / im.naturalHeight;
      const w = Math.min(rc.width, rc.height * r), h = w / r;
      const x = (e.clientX - rc.left - (rc.width - w) / 2) / w, y = (e.clientY - rc.top - (rc.height - h) / 2) / h;
      if (x < 0 || x > 1 || y < 0 || y > 1) return;
      fx = Math.round(x * 1000) / 1000; fy = Math.round(y * 1000) / 1000;
      place();
      onFocus(fx, fy);
    };
    wrap.append(im, dot);
    const btns = el('div', 'btns');
    const b = el('button', '', pickLabel);
    b.onclick = onPick;
    btns.append(b);
    p.append(wrap, btns);
    return p;
  }

  function transSelect(s: Shot) {
    const k = kindOf(s);
    const sel_ = el('select');
    let names = ['zoom', 'spin', 'glitch', 'leak', 'whipL', 'whipR', 'whipU', 'whipD', 'pop', 'flash', 'cut'];
    if (k === 'split') names = ['split', ...names];
    if (!names.includes(s.trans)) names.unshift(s.trans);
    for (const n of names) {
      const o = el('option', '', TRANS[n] || n);
      o.value = n;
      sel_.append(o);
    }
    sel_.value = s.trans;
    sel_.onchange = () => change(() => { s.trans = sel_.value; }, 'card');
    return sel_;
  }

  // ---------- words on the opening/ending scenes ----------
  const COLORS: [string, string, number[]][] = [
    ['white', '흰색', [255, 255, 255]], ['wheat', '밀빛', [235, 207, 150]],
    ['coral', '산호색', [238, 123, 106]], ['yellow', '노란색', [246, 226, 90]],
  ];
  const isPic = (t: any[]) => typeof t[1] === 'string' && /\.(png|jpe?g)$/i.test(t[1]);
  const colorName = (c: number[] | null) => {
    if (!c) return 'white';
    const hit = COLORS.find(([, , v]) => v.join() === c.join());
    return hit ? hit[0] : '#' + c.map((x) => x.toString(16).padStart(2, '0')).join('');
  };
  const anchorOf = (s: Shot) => (kindOf(s) === 'mosaic' ? s.ring_beat : kindOf(s) === 'end' && s.scene ? s.beat - 1 : s.beat);
  const defaultX = (s: Shot) => (kindOf(s) === 'mosaic' ? 1350 : 960);

  function num(v: number, step: number, onset: (x: number) => void, title: string) {
    const i = el('input') as HTMLInputElement;
    i.type = 'number'; i.step = String(step); i.value = String(Math.round(v * 100) / 100); i.title = title;
    i.onchange = () => { const x = parseFloat(i.value); if (!Number.isNaN(x)) onset(x); };
    return i;
  }

  function lineEditor(s: Shot) {
    const box = el('div', 'lines');
    const texts: any[] = s.texts || (s.texts = []);
    const head = el('div', 'line-row head');
    for (const h of ['박', '글자', '크기', '색', '세로', '']) head.append(el('span', '', h));
    box.append(head);
    const a = anchorOf(s);
    texts.forEach((t, j) => {
      const row = el('div', 'line-row');
      row.append(num(t[0] - a, 0.5, (x) => change(() => { t[0] = a + x; }, 'none'), '몇 번째 박에 뜰지'));
      if (isPic(t)) {
        row.append(el('span', 'pic', '교회 로고'));
      } else {
        const inp = el('input') as HTMLInputElement;
        inp.type = 'text'; inp.value = t[1];
        inp.onchange = () => { const v = inp.value.trim(); if (v) change(() => { t[1] = v; }, 'none'); };
        row.append(inp);
      }
      row.append(num(t[2], 2, (x) => change(() => { t[2] = Math.max(12, Math.round(x)); }, 'none'), '글자 크기(화면 높이 1080 기준)'));
      if (isPic(t)) row.append(el('span'));
      else {
        const c = el('select') as HTMLSelectElement;
        const cur = colorName(t[3]);
        for (const [v, n] of COLORS) { const o = el('option', '', n); o.value = v; c.append(o); }
        if (!COLORS.some(([v]) => v === cur)) { const o = el('option', '', cur); o.value = cur; c.append(o); }
        c.value = cur;
        c.onchange = () => change(() => { t[3] = (COLORS.find(([v]) => v === c.value) || COLORS[0])[2]; }, 'none');
        row.append(c);
      }
      row.append(num(t[4], 5, (x) => change(() => { t[4] = Math.round(x); }, 'none'), '세로 위치(위에서부터, 화면 높이 1080 기준)'));
      const del = el('button', 'del', '✕');
      del.title = '이 줄 빼기';
      del.onclick = () => change(() => { texts.splice(j, 1); });
      row.append(del);
      box.append(row);
    });
    const add = el('button', 'add', '+ 줄 더하기');
    add.onclick = () => change(() => {
      const last = texts[texts.length - 1];
      const x = kindOf(s) === 'mosaic' ? 1350 : null;
      texts.push([last ? last[0] + 1 : a, '새 글자', 60, [255, 255, 255], last ? Math.min(1020, last[4] + 90) : 540, x, {}]);
    });
    box.append(add);
    return box;
  }

  function twoLines(text: string, limit = 16) {
    if (text.length <= limit || !text.includes(' ')) return [text];
    const mid = text.length / 2;
    let k = -1;
    for (let i = 0; i < text.length; i++) if (text[i] === ' ' && (k < 0 || Math.abs(i - mid) < Math.abs(k - mid))) k = i;
    return [text.slice(0, k).trim(), text.slice(k + 1).trim()];
  }

  /** Scene words -> template lines: unchanged words keep their {교회}-style placeholder, so next year's
   *  name, motto and year fill in by themselves. */
  function sceneLines(s: Shot) {
    const vals: Record<string, string> = plan.template_vals || {};
    const fill = (t: string) => Object.entries(vals).reduce((a, [k, v]) => a.split(`{${k}}`).join(v), t).trim();
    const back = (txt: string) => {
      for (const k of ['표어', '제목', '교회', '마지막문구']) if (vals[k] && txt === vals[k]) return `{${k}}`;
      return vals['연도'] ? txt.split(vals['연도']).join('{연도}') : txt;
    };
    const a = anchorOf(s), y0 = kindOf(s) === 'cover' ? (s.panel_y ?? s.panel?.[1] ?? 0) : 0, dx = defaultX(s);
    const texts: any[] = s.texts || [];
    const lines: any[] = [];
    for (let j = 0; j < texts.length; j++) {
      const t = texts[j], o = t[6] || {};
      const ln: any = { beat: Math.round((t[0] - a) * 100) / 100, size: t[2], y: Math.round(t[4] - y0) };
      if (t[5] != null && Math.round(t[5]) !== dx) ln.x = Math.round(t[5]);
      if (isPic(t)) {
        ln.text = '{로고}';
        if (o.burst) ln.burst = true;
      } else {
        ln.color = colorName(t[3]);
        const nx = texts[j + 1];
        const parts = o.tpl ? twoLines(fill(o.tpl)) : [];
        if (o.wrap && o.part === 0 && nx && (nx[6] || {}).part === 1 && parts.length === 2
            && t[1] === parts[0] && nx[1] === parts[1]) {
          ln.text = o.tpl; ln.wrap = true; j++;
        } else if (o.tpl && !o.wrap && t[1] === fill(o.tpl)) {
          ln.text = o.tpl;
        } else {
          ln.text = back(t[1]);
        }
      }
      lines.push(ln);
    }
    return lines;
  }

  async function capture(s: Shot, btn: HTMLButtonElement) {
    const key = s.scene as string;
    const scene: any = { on: true, lines: sceneLines(s) };
    btn.disabled = true;
    const r = await api.tplCapture(key, scene);
    btn.disabled = false;
    const msg = $('capture-msg');
    msg.textContent = r.created
      ? `새 틀 '${r.name}'을 만들어 이 장면 모양을 담았습니다. 처음 화면에서 이 틀이 골라져 있습니다.`
      : `'${r.name}' 틀에 이 장면 모양을 담았습니다. 다음에 '영상 만들기'를 하면 이 모양으로 나옵니다.`;
  }

  function drawInspector() {
    const s = shots[sel];
    const k = kindOf(s);
    const body = $('insp-body');
    body.textContent = '';
    const len = shotEnd(sel) - shotStart(sel);
    const beats = Math.round((shotEnd(sel) - shotStart(sel)) / ((D.beats[1] - D.beats[0]) || 0.5));
    let title = KIND_NAME[k] || '사진';
    if (isLinked(sel)) title = '얼굴로 당겨 들어가기';
    $('insp-title').textContent = `${sel + 1}번 장면 · ${title}`;
    $('insp-sub').textContent =
      `${s.month ? s.month + '월 · ' : ''}${clock(shotStart(sel))}부터 ${len.toFixed(1)}초 (${beats}박)`;
    $<HTMLButtonElement>('prev').disabled = sel === 0;
    $<HTMLButtonElement>('next').disabled = sel === shots.length - 1;

    if (k === 'photo' && isLinked(sel)) {
      body.append(hint('앞 장면 사진의 얼굴로 확 당겨 들어가는 장면입니다. 앞 장면의 사진을 바꾸면 이 장면도 같이 바뀝니다.'));
      body.append(field('얼굴 위치 (사진을 누르면 그곳으로 당겨 들어갑니다)',
        photoBox(s.src, s.fx, s.fy, (x, y) => change(() => { s.fx = x; s.fy = y; }, 'none'),
          () => select(sel - 1), '앞 장면 보기')));
      return;
    }
    if (k === 'photo' || k === 'cover') {
      body.append(field('사진', photoBox(s.src, s.fx ?? .5, s.fy ?? .45,
        (x, y) => change(() => { s.fx = x; s.fy = y; }, 'none'),
        () => openPicker('photo', (f) => change(() => setPhoto(sel, f))),
        k === 'cover' ? '표지 사진 바꾸기' : '다른 사진으로 바꾸기'),
      hint('사진을 누르면 그 자리가 화면 가운데 오도록 잘립니다(얼굴이 잘릴 때 쓰세요).')));
      if (k === 'photo') {
        const b = el('button', '', '영상으로 바꾸기');
        b.onclick = () => openPicker('video', (f) => change(() => setClip(sel, f)));
        body.append(b);
        const lay = el('select');
        for (const [v, n] of LAYOUTS) { const o = el('option', '', n); o.value = v; lay.append(o); }
        lay.value = s.layout || '';
        lay.onchange = () => change(() => { if (lay.value) s.layout = lay.value; else delete s.layout; }, 'none');
        body.append(field('보여 주는 방식', lay));
      }
    }
    if (k === 'split') {
      const box = el('div', 'photo-box');
      s.src.forEach((x: any, j: number) => box.append(photoBox(x[0], x[1], x[2],
        (fx, fy) => change(() => { x[1] = fx; x[2] = fy; }, 'none'),
        () => openPicker('photo', (f) => change(() => setPhoto(sel, f, j))), j ? '아래쪽 바꾸기' : '위쪽 바꾸기')));
      body.append(field('두 장 (화면을 반씩 나눠 차례로 들어옵니다)', box));
    }
    if (k === 'clip') body.append(clipEditor(s, len));
    if (k === 'photo' || k === 'clip' || k === 'split') body.append(field('들어오는 효과', transSelect(s)));
    if (k === 'title' || k === 'cover' || k === 'end' || k === 'mosaic') {
      body.append(field('화면 글자', lineEditor(s),
        hint('박은 장면이 시작된 뒤(엔딩은 아치가 다 찬 뒤) 몇 번째 박에 뜰지입니다. 크기와 세로 위치는 화면 높이 1080 기준입니다.')));
      if (plan.mode === 'full' && s.scene) {
        const b = el('button', 'capture', '이 장면 모양을 틀에 담기') as HTMLButtonElement;
        b.onclick = () => capture(s, b);
        body.append(field('틀', b, hint('내년에도 이 글자 배치를 쓰려면 누르세요. 교회 이름·표어·연도는 그해 값으로 저절로 바뀝니다.'),
          el('p', 'capture-msg')));
        body.querySelector('.capture-msg')!.id = 'capture-msg';
      }
    }
    if (k === 'mosaic') {
      body.append(hint(`엔딩 아치에는 사진 ${s.tiles.length}장이 찍은 순서대로 16분음표마다 한 장씩 들어갑니다.`));
    }
    if (k === 'photo' || k === 'clip' || k === 'split') {
      body.append(hint('왼쪽 목록에서 장면을 끌어다 다른 장면 위에 놓으면 두 장면의 사진이 서로 바뀝니다.'));
    }
  }

  /** The clip's own sound: on/off and how loud. The music goes down by itself while it plays. */
  function soundField(s: Shot, it: Item | undefined, v: HTMLVideoElement, len: number) {
    const hasAudio = !!(it as any)?.audio;
    const box = el('div');
    const on = el('input') as HTMLInputElement;
    on.type = 'checkbox'; on.checked = !!s.audio; on.disabled = !hasAudio;
    const lab = el('label', 'sound-on');
    lab.append(on, el('span', '', hasAudio ? '이 영상의 소리 켜기 (그동안 노래를 낮춥니다)' : '이 영상에는 소리가 없습니다'));
    const vol = el('input') as HTMLInputElement;
    vol.type = 'range'; vol.min = '0'; vol.max = '2'; vol.step = '0.05';
    vol.value = String(s.volume ?? 1);
    const vl = el('span');
    const row = el('div', 'range-row');
    row.append(vol, vl);
    const showVol = () => {
      vl.textContent = `소리 크기 ${Math.round(parseFloat(vol.value) * 100)}%`;
      row.style.display = on.checked ? '' : 'none';
      v.muted = !on.checked;
      v.volume = Math.min(1, parseFloat(vol.value));
    };
    on.onchange = () => change(() => { if (on.checked) s.audio = true; else { delete s.audio; delete s.volume; } showVol(); }, 'card');
    vol.oninput = showVol;
    vol.onchange = () => change(() => { s.volume = Math.round(parseFloat(vol.value) * 100) / 100; }, 'none');
    showVol();
    const tips = [hint('100%는 프로그램이 알맞게 맞춘 크기입니다. 작은 목소리도 저절로 키웁니다.')];
    if (on.checked && len < 3) tips.push(hint(`이 장면은 ${len.toFixed(1)}초뿐이라 말소리가 잘릴 수 있습니다. 처음 화면에서 '영상 소리 켜기'를 고르고 영상을 새로 만들면 소리 나는 영상이 두 마디로 길게 들어갑니다.`));
    box.append(field('소리', lab, row, ...tips));
    return box;
  }

  function clipEditor(s: Shot, len: number) {
    const it = byFile.get(s.src);
    const dur = it?.duration || len;
    const box = el('div');
    const v = el('video', 'clip-video') as HTMLVideoElement;
    v.src = fileUrl(join(D.media, s.src));
    v.muted = true;
    v.preload = 'auto';
    const range = el('input') as HTMLInputElement;
    range.type = 'range'; range.min = '0'; range.step = '0.05';
    range.max = String(Math.max(0, dur - len));
    range.value = String(s.from || 0);
    const lab = el('span');
    const show = () => {
      const a = parseFloat(range.value);
      lab.textContent = `${a.toFixed(1)}초 ~ ${(a + len).toFixed(1)}초 / ${dur.toFixed(1)}초`;
    };
    let stopAt = 0;
    v.ontimeupdate = () => { if (stopAt && v.currentTime >= stopAt) { v.pause(); stopAt = 0; } };
    range.oninput = () => { show(); v.currentTime = parseFloat(range.value); };
    range.onchange = () => change(() => { s.from = Math.round(parseFloat(range.value) * 100) / 100; }, 'none');
    v.onloadedmetadata = () => { v.currentTime = s.from || 0; };
    const row = el('div', 'range-row');
    row.append(range, lab);
    const play = el('button', '', '쓰는 구간 재생');
    play.onclick = () => { v.currentTime = parseFloat(range.value); stopAt = parseFloat(range.value) + len; v.play(); };
    const other = el('button', '', '다른 영상으로 바꾸기');
    other.onclick = () => openPicker('video', (f) => change(() => setClip(sel, f)));
    const photo = el('button', '', '사진으로 바꾸기');
    photo.onclick = () => openPicker('photo', (f) => change(() => setPhoto(sel, f)));
    const btns = el('div', 'btns');
    btns.style.display = 'flex'; btns.style.gap = '6px'; btns.style.marginTop = '6px';
    btns.append(play, other, photo);
    show();
    box.append(field('영상 (장면 길이만큼만 씁니다)', v, row, btns,
      hint('막대를 움직여 영상의 어느 부분을 쓸지 고르세요.')));
    box.append(soundField(s, it, v, len));
    return box;
  }

  // ---------- picker ----------
  let pickCb: ((f: string) => void) | null = null;
  let pickKind: 'photo' | 'video' = 'photo';
  function usedCounts() {
    const n = new Map<string, number>();
    const add = (f: string) => n.set(f, (n.get(f) || 0) + 1);
    shots.forEach((s, i) => {
      if (isLinked(i)) return;
      if (kindOf(s) === 'split') s.src.forEach((x: any) => add(x[0]));
      else if (typeof s.src === 'string') add(s.src);
    });
    return n;
  }
  function openPicker(kind: 'photo' | 'video', cb: (f: string) => void) {
    pickCb = cb; pickKind = kind;
    $('picker-title').textContent = kind === 'photo' ? '넣을 사진을 고르세요' : '넣을 영상을 고르세요';
    drawPicker();
    $('picker').hidden = false;
  }
  function drawPicker() {
    const grid = $('picker-grid');
    grid.textContent = '';
    const used = usedCounts();
    const only = $<HTMLInputElement>('only-unused').checked;
    const cur = shots[sel];
    const curMonth = cur.month;
    const items = D.items.filter((it) => it.kind === pickKind && !(only && used.get(it.file)));
    const months = [...new Set(items.map((it) => it.month))].sort((a, b) => a - b);
    // the current scene's month first
    if (curMonth && months.includes(curMonth)) months.splice(months.indexOf(curMonth), 1), months.unshift(curMonth);
    if (!items.length) grid.append(el('p', 'hint', '고를 수 있는 것이 없습니다.'));
    for (const m of months) {
      grid.append(el('h3', '', `${m}월`));
      const g = el('div', 'pgrid');
      for (const it of items.filter((x) => x.month === m)) {
        const c = el('div', 'pick-item');
        const im = el('img');
        im.src = thumb(it.file); im.loading = 'lazy';
        c.append(im);
        const u = used.get(it.file);
        if (u) c.append(el('span', 'used', u > 1 ? `${u}번 씀` : '쓰는 중'));
        if (it.kind === 'video' && it.duration) c.append(el('span', 'len', `${it.duration.toFixed(0)}초`));
        c.onclick = () => { $('picker').hidden = true; pickCb?.(it.file); };
        g.append(c);
      }
      grid.append(g);
    }
  }

  // ---------- preview and final render ----------
  let previewBusy = false;
  async function preview() {
    if (previewBusy) return;
    previewBusy = true;
    const a = Math.max(0, shotStart(sel) - 1.2);
    const b = Math.min(shotEnd(shots.length - 1), Math.max(shotEnd(sel) + 1.2, a + 4));
    const v = $<HTMLVideoElement>('preview');
    v.pause(); v.hidden = true;
    $('preview-wait').hidden = false;
    $('preview-wait').textContent = `미리보기를 만드는 중입니다… (${clock(a)} ~ ${clock(b)})`;
    await flush();
    const r = await api.editorPreview(plan, a, b);
    previewBusy = false;
    if (r.ok && r.out) {
      $('preview-wait').hidden = true;
      v.hidden = false;
      v.src = fileUrl(r.out);
      v.play();
    } else {
      $('preview-wait').textContent = '미리보기를 만들지 못했습니다. ' + (r.error || '').slice(-300);
    }
  }

  let renderT0 = 0;
  function onProgress(p: { stage: string; done: number; total: number }) {
    if (p.stage !== 'render' || !p.total || $('render-view').hidden) return;
    const f = p.done / p.total;
    $('rv-fill').style.width = `${(f * 100).toFixed(1)}%`;
    const used = (Date.now() - renderT0) / 1000;
    const left = f > 0.03 ? Math.round(used / f - used) : 0;
    $('rv-status').textContent = `영상을 한 장면씩 그리고 있습니다… ${Math.round(f * 100)}%` +
      (left ? ` · 약 ${left >= 60 ? Math.round(left / 60) + '분' : left + '초'} 남음` : '');
  }

  async function renderAll() {
    await flush();
    $('render-view').hidden = false;
    $('rv-title').textContent = '손본 대로 영상을 만들고 있습니다';
    $('rv-fill').style.width = '0%';
    $('rv-status').textContent = '준비하고 있습니다…';
    $('rv-result').hidden = true; $('rv-error').hidden = true;
    $('rv-cancel').hidden = false; $('rv-reveal').hidden = true; $('rv-close').hidden = true;
    renderT0 = Date.now();
    const r = await api.editorRender(plan);
    $('rv-cancel').hidden = true; $('rv-close').hidden = false;
    if (r.ok && r.out) {
      $('rv-title').textContent = '영상이 완성되었습니다';
      $('rv-fill').style.width = '100%';
      $('rv-status').textContent = '';
      $('rv-result').hidden = false;
      $('rv-path').textContent = r.out;
      $<HTMLVideoElement>('rv-player').src = fileUrl(r.out);
      $('rv-reveal').hidden = false;
      $('rv-reveal').onclick = () => api.reveal(r.out!);
    } else if (r.error === 'cancelled') {
      $('render-view').hidden = true;
    } else {
      $('rv-title').textContent = '영상을 만들지 못했습니다';
      $('rv-error').hidden = false;
      $('rv-error').textContent = r.error || '';
    }
  }

  // ---------- start ----------
  async function init() {
    const d = await api.editorData();
    if (!d) {
      $('insp-body').append(hint('손볼 장면 계획이 없습니다. 처음 화면에서 영상을 한 번 만든 뒤 오세요.'));
      $('back').onclick = () => api.editorBack();
      return;
    }
    D = d;
    plan = d.plan;
    shots = plan.shots;
    for (const it of d.items) byFile.set(it.file, it);
    const total = beatTime(plan.last_beat) + (plan.tail || 0);
    $('summary').textContent = `장면 ${shots.length}개 · ${clock(total)}`;
    $('saved').textContent = plan.edited ? '손본 내용이 저장되어 있습니다' : '';
    sel = shots.findIndex((s: Shot) => s.month);
    if (sel < 0) sel = 0;
    drawStrip();
    select(sel);

    $('back').onclick = async () => { await flush(); api.editorBack(); };
    $('undo').onclick = doUndo;
    $('prev').onclick = () => select(sel - 1);
    $('next').onclick = () => select(sel + 1);
    $('preview-btn').onclick = preview;
    $('render').onclick = renderAll;
    $('picker-close').onclick = () => { $('picker').hidden = true; };
    $('only-unused').onchange = drawPicker;
    $('rv-cancel').onclick = () => api.cancel();
    api.onProgress(onProgress);
    $('rv-close').onclick = () => { $<HTMLVideoElement>('rv-player').pause(); $('render-view').hidden = true; };
    document.addEventListener('keydown', (e) => {
      const tag = (e.target as HTMLElement).tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
      if (!$('picker').hidden || !$('render-view').hidden) {
        if (e.key === 'Escape') $('picker').hidden = true;
        return;
      }
      if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { select(sel - 1); e.preventDefault(); }
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { select(sel + 1); e.preventDefault(); }
      if (e.key === ' ') { preview(); e.preventDefault(); }
      if ((e.metaKey || e.ctrlKey) && e.key === 'z') { doUndo(); e.preventDefault(); }
    });
  }
  init();
})();
