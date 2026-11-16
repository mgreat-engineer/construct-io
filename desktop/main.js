const { app, BaseWindow, WebContentsView, ipcMain, shell } = require('electron');
const path = require('path');
const { Runner, observe, agentJob } = require('./executor.js');

const APP_URL = (process.env.NOTABH_URL || 'https://notabh.com').replace(/\/$/, '');
const PANEL_W = 420;
const BAR_H = 80;
const EMR_PREFS = { partition: 'persist:emr', contextIsolation: true, sandbox: true };
let win, panel, bar, cur = null, collapsed = false, runner = null, agent = null, resume = null;
const tabs = [];
const emr = { get webContents() { return cur.webContents; } };

const fromApp = (e) => { try { return new URL(e.senderFrame.url).origin === APP_URL; } catch { return false; } };
const alive = () => win && !win.isDestroyed();
function tellBar() {
  if (!alive() || bar.webContents.isDestroyed()) return;
  bar.webContents.send('state', { url: cur.webContents.getURL(), collapsed, tabs: tabs.map((t) => ({ title: t.webContents.getTitle() || 'New tab', active: t === cur })) });
}

function layout() {
  const { width, height } = win.getContentBounds();
  const pw = collapsed ? 0 : PANEL_W;
  panel.setVisible(!collapsed);
  panel.setBounds({ x: 0, y: 0, width: pw, height });
  bar.setBounds({ x: pw, y: 0, width: Math.max(0, width - pw), height: BAR_H });
  cur.setBounds({ x: pw, y: BAR_H, width: Math.max(0, width - pw), height: Math.max(0, height - BAR_H) });
}

function select(v) {
  cur = v;
  tabs.forEach((t) => t.setVisible(t === v));
  layout();
  tellBar();
}

function closeTab(v) {
  const i = tabs.indexOf(v);
  if (i < 0 || !alive()) return;
  tabs.splice(i, 1);
  win.contentView.removeChildView(v);
  if (!v.webContents.isDestroyed()) v.webContents.close();
  if (!tabs.length) newTab().webContents.loadURL('about:blank');
  else if (cur === v) select(tabs[Math.max(0, i - 1)]);
  else tellBar();
}

// Every EMR page, including windows the EMR opens itself (ICANotes Classic charts), is a tab inside notaBH.
function newTab(options) {
  const v = new WebContentsView(options && options.webContents ? { webContents: options.webContents } : { webPreferences: EMR_PREFS });
  const w = v.webContents;
  w.setWindowOpenHandler(() => ({ action: 'allow', createWindow: (o) => newTab(o).webContents }));
  ['did-navigate', 'did-navigate-in-page', 'page-title-updated'].forEach((ev) => w.on(ev, tellBar));
  w.on('destroyed', () => closeTab(v));
  tabs.push(v);
  win.contentView.addChildView(v);
  select(v);
  return v;
}

function create() {
  win = new BaseWindow({ width: 1480, height: 920, minWidth: 1100, minHeight: 640, title: 'notaBH', backgroundColor: '#ffffff' });
  panel = new WebContentsView({ webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true } });
  bar = new WebContentsView({ webPreferences: { preload: path.join(__dirname, 'toolbar-preload.js'), contextIsolation: true, sandbox: true } });
  [panel, bar].forEach((v) => win.contentView.addChildView(v));
  newTab().webContents.loadURL('about:blank');
  win.on('resize', layout);
  win.on('closed', () => app.quit());

  panel.webContents.loadURL(`${APP_URL}/desktop`);
  panel.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' }; });
  bar.webContents.loadFile(path.join(__dirname, 'toolbar.html'));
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
ipcMain.handle('observe', (e) => { if (!fromApp(e)) throw new Error('Not allowed'); return observe(emr.webContents); });
ipcMain.handle('act', async (e, a) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  if (runner || agent) throw new Error('Already working');
  const emit = (ev) => { if (!panel.webContents.isDestroyed()) panel.webContents.send('job-event', { id: 'agent', ...ev }); };
  agent = new Runner(emr.webContents, agentJob(a), emit, { waitContinue: () => new Promise((r) => { resume = r; }) });
  try {
    return await agent.act(a);
  } finally {
    agent = null;
    resume = null;
  }
});
ipcMain.handle('continue-job', (e) => { if (fromApp(e) && resume) { resume(); resume = null; } });
ipcMain.handle('cancel-job', (e) => { if (!fromApp(e)) return; [runner, agent].forEach((r) => { if (r) r.cancelled = true; }); if (resume) { resume(); resume = null; } });
ipcMain.handle('open-emr', (e, url) => { if (fromApp(e) && /^https:\/\//.test(url)) return emr.webContents.loadURL(url).catch(() => {}); return null; });
ipcMain.handle('version', () => app.getVersion());

ipcMain.on('bar', (e, what, arg) => {
  if (e.sender !== bar.webContents) return;
  const wc = emr.webContents;
  if (what === 'back' && wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack();
  else if (what === 'reload') wc.reload();
  else if (what === 'go' && typeof arg === 'string') {
    const u = /^https?:\/\//.test(arg) ? arg : `https://${arg}`;
    if (/^https:\/\//.test(u)) wc.loadURL(u).catch(() => {});
  } else if (what === 'tab' && tabs[arg]) select(tabs[arg]);
  else if (what === 'close-tab' && tabs[arg]) closeTab(tabs[arg]);
  else if (what === 'new-tab') newTab().webContents.loadURL('about:blank');
  else if (what === 'panel') { collapsed = !collapsed; layout(); tellBar(); }
  else if (what === 'exit') app.quit();
  else if (what === 'ready') tellBar();
});

app.whenReady().then(create);
app.on('window-all-closed', () => app.quit());
