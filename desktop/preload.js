const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('notabhDesktop', {
  role: process.argv.includes('--nb-role=panel') ? 'panel' : 'app',
  run: (job) => ipcRenderer.invoke('run-job', job),
  observe: () => ipcRenderer.invoke('observe'),
  act: (a) => ipcRenderer.invoke('act', a),
  resume: () => ipcRenderer.invoke('continue-job'),
  cancel: () => ipcRenderer.invoke('cancel-job'),
  openEmr: (url) => ipcRenderer.invoke('open-emr', url),
  workspace: (open) => ipcRenderer.invoke('workspace', open),
  openApp: (to) => ipcRenderer.invoke('open-app', to),
  watch: (on) => ipcRenderer.invoke('watch', on),
  update: () => ipcRenderer.invoke('update'),
  version: () => ipcRenderer.invoke('version'),
  onEvent: (cb) => {
    const fn = (_e, ev) => cb(ev);
    ipcRenderer.on('job-event', fn);
    return () => ipcRenderer.removeListener('job-event', fn);
  },
});
