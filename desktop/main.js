const { app, BaseWindow, WebContentsView, ipcMain, shell } = require('electron');
const path = require('path');
const { Runner } = require('./executor.js');

const APP_URL = (process.env.NOTABH_URL || 'https://notabh.com').replace(/\/$/, '');
const PANEL_W = 400;
const BAR_H = 46;
let win, panel, bar, emr, runner = null, resume = null;

const fromApp = (e) => { try { return new URL(e.senderFrame.url).origin === APP_URL; } catch { return false; } };
const tellBar = () => { if (!bar.webContents.isDestroyed()) bar.webContents.send('emr-url', emr.webContents.getURL()); };

function layout() {
  const { width, height } = win.getContentBounds();
  panel.setBounds({ x: 0, y: 0, width: PANEL_W, height });
  bar.setBounds({ x: PANEL_W, y: 0, width: Math.max(0, width - PANEL_W), height: BAR_H });
  emr.setBounds({ x: PANEL_W, y: BAR_H, width: Math.max(0, width - PANEL_W), height: Math.max(0, height - BAR_H) });
}

function create() {
  win = new BaseWindow({ width: 1480, height: 920, minWidth: 1100, minHeight: 640, title: 'notaBH', backgroundColor: '#ffffff' });
  panel = new WebContentsView({ webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true } });
  bar = new WebContentsView({ webPreferences: { preload: path.join(__dirname, 'toolbar-preload.js'), contextIsolation: true, sandbox: true } });
  emr = new WebContentsView({ webPreferences: { partition: 'persist:emr', contextIsolation: true, sandbox: true } });
  [panel, bar, emr].forEach((v) => win.contentView.addChildView(v));
  layout();
  win.on('resize', layout);
  win.on('closed', () => app.quit());

  panel.webContents.loadURL(`${APP_URL}/desktop`);
  panel.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' }; });
  bar.webContents.loadFile(path.join(__dirname, 'toolbar.html'));
  emr.webContents.loadURL('about:blank');
  // EMRs such as ICANotes Classic open the chart in a second window that needs its opener.
  emr.webContents.setWindowOpenHandler(() => ({ action: 'allow', overrideBrowserWindowOptions: { width: 1280, height: 860, title: 'notaBH · EMR' } }));
  emr.webContents.on('did-navigate', tellBar);
  emr.webContents.on('did-navigate-in-page', tellBar);
}

ipcMain.handle('run-job', async (e, job) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  if (runner) throw new Error('Already working on a note');
  const emit = (ev) => { if (!panel.webContents.isDestroyed()) panel.webContents.send('job-event', { id: job.id, ...ev }); };
  runner = new Runner(emr.webContents, job, emit, { waitContinue: () => new Promise((r) => { resume = r; }) });
  try {
    return await runner.run();
  } finally {
    runner = null;
    resume = null;
  }
});
ipcMain.handle('continue-job', (e) => { if (fromApp(e) && resume) { resume(); resume = null; } });
ipcMain.handle('cancel-job', (e) => { if (fromApp(e) && runner) { runner.cancelled = true; if (resume) { resume(); resume = null; } } });
ipcMain.handle('open-emr', (e, url) => { if (fromApp(e) && /^https:\/\//.test(url)) return emr.webContents.loadURL(url).catch(() => {}); return null; });
ipcMain.handle('version', () => app.getVersion());

ipcMain.on('bar', (e, what, url) => {
  if (e.sender !== bar.webContents) return;
  const wc = emr.webContents;
  if (what === 'back' && wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack();
  else if (what === 'reload') wc.reload();
  else if (what === 'go' && typeof url === 'string') {
    const u = /^https?:\/\//.test(url) ? url : `https://${url}`;
    if (/^https:\/\//.test(u)) wc.loadURL(u).catch(() => {});
  } else if (what === 'ready') tellBar();
});

app.whenReady().then(create);
app.on('window-all-closed', () => app.quit());
