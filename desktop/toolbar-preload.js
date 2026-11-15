const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('bar', {
  send: (what, url) => ipcRenderer.send('bar', what, url),
  onUrl: (cb) => ipcRenderer.on('emr-url', (_e, url) => cb(url)),
});
