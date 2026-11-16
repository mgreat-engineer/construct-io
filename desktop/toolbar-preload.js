const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('bar', {
  send: (what, arg) => ipcRenderer.send('bar', what, arg),
  onState: (cb) => ipcRenderer.on('state', (_e, s) => cb(s)),
});
