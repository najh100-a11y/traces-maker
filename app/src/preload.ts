// The small, safe bridge between the page and the main process.
import { contextBridge, ipcRenderer } from 'electron';

contextBridge.exposeInMainWorld('api', {
  loadSettings: () => ipcRenderer.invoke('settings:load'),
  saveSettings: (s: unknown) => ipcRenderer.invoke('settings:save', s),
  pickFolder: (title: string) => ipcRenderer.invoke('pick:folder', title),
  pickFile: (title: string, kind: string) => ipcRenderer.invoke('pick:file', title, kind),
  scan: (dir: string) => ipcRenderer.invoke('scan', dir),
  musicInfo: (song: string) => ipcRenderer.invoke('music:info', song),
  make: (s: unknown) => ipcRenderer.invoke('make', s),
  cancel: () => ipcRenderer.invoke('cancel'),
  reveal: (p: string) => ipcRenderer.invoke('reveal', p),
  open: (p: string) => ipcRenderer.invoke('open', p),
  onProgress: (f: (p: { stage: string; done: number; total: number }) => void) =>
    ipcRenderer.on('progress', (_e, p) => f(p)),
  onLog: (f: (line: string) => void) => ipcRenderer.on('log', (_e, l) => f(l)),
  planStatus: (s: unknown) => ipcRenderer.invoke('plan:status', s),
  openEditor: (s: unknown) => ipcRenderer.invoke('editor:open', s),
  editorBack: () => ipcRenderer.invoke('editor:back'),
  editorData: () => ipcRenderer.invoke('editor:data'),
  editorSave: (plan: unknown) => ipcRenderer.invoke('editor:save', plan),
  editorPreview: (plan: unknown, from: number, to: number) => ipcRenderer.invoke('editor:preview', plan, from, to),
  editorRender: (plan: unknown) => ipcRenderer.invoke('editor:render', plan),
  tplList: () => ipcRenderer.invoke('tpl:list'),
  tplApply: (id: string) => ipcRenderer.invoke('tpl:apply', id),
  tplSave: (name: string, s: unknown) => ipcRenderer.invoke('tpl:save', name, s),
  tplDelete: (id: string) => ipcRenderer.invoke('tpl:delete', id),
  tplExport: (id: string) => ipcRenderer.invoke('tpl:export', id),
  tplImport: () => ipcRenderer.invoke('tpl:import'),
  tplCapture: (key: string, scene: unknown) => ipcRenderer.invoke('tpl:capture', key, scene),
});
