const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('notabhDesktop', {
  run: (job) => ipcRenderer.invoke('run-job', job),
  observe: () => ipcRenderer.invoke('observe'),
  act: (a) => ipcRenderer.invoke('act', a),
  resume: () => ipcRenderer.invoke('continue-job'),
  cancel: () => ipcRenderer.invoke('cancel-job'),
  openEmr: (url) => ipcRenderer.invoke('open-emr', url),
  version: () => ipcRenderer.invoke('version'),
  onEvent: (cb) => {
    const fn = (_e, ev) => cb(ev);
    ipcRenderer.on('job-event', fn);
    return () => ipcRenderer.removeListener('job-event', fn);
  },
});
