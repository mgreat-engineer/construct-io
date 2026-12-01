const { app, BaseWindow, WebContentsView, ipcMain, shell, session } = require('electron');
const fs = require('fs');
const path = require('path');
const { Runner, observe, agentJob } = require('./executor.js');
const REC = require('./recorder.js');
const AUTO = require('./auto.js');
const { autoUpdater } = require('electron-updater');

const APP_URL = (process.env.NOTABH_URL || 'https://notabh.com').replace(/\/$/, '');
const BAR_H = 80;
const GRIP_W = 6;
const MAX_TABS = 3;
const EMR_PREFS = { partition: 'persist:emr', contextIsolation: true, sandbox: true };
// Two parts: the notaBH app (full window) and the workspace (assistant panel + EMR browser), opened only to submit notes.
let win, appView, panel, bar, grip, cur = null, working = false, collapsed = false, ratio = 0.25, runner = null, agent = null, resume = null, rec = null;
const tabs = [];
const emr = { get webContents() { return cur.webContents; } };

const fromApp = (e) => { try { return new URL(e.senderFrame.url).origin === APP_URL; } catch { return false; } };
const alive = () => win && !win.isDestroyed();
const toPanel = (ev) => { if (alive() && !panel.webContents.isDestroyed()) panel.webContents.send('job-event', ev); };
function tellBar() {
  if (!alive() || bar.webContents.isDestroyed()) return;
  bar.webContents.send('state', { zoom: Math.round((cur.webContents.getZoomFactor() || 1) * 100), url: cur.webContents.getURL(), collapsed, full: tabs.length >= MAX_TABS, tabs: tabs.map((t) => ({ title: t.webContents.getTitle() || 'New tab', active: t === cur })) });
}

function layout() {
  const { width, height } = win.getContentBounds();
  appView.setVisible(!working);
  [panel, bar, grip].forEach((v) => v.setVisible(working));
  tabs.forEach((t) => t.setVisible(working && t === cur));
  appView.setBounds({ x: 0, y: 0, width, height });
  const pw = collapsed ? 0 : Math.round(Math.min(Math.max(ratio * width, 300), width - 520));
  const x = collapsed ? 0 : pw + GRIP_W;
  panel.setVisible(working && !collapsed);
  grip.setVisible(working && !collapsed);
  panel.setBounds({ x: 0, y: 0, width: pw, height });
  grip.setBounds({ x: pw, y: 0, width: GRIP_W, height });
  bar.setBounds({ x, y: 0, width: Math.max(0, width - x), height: BAR_H });
  cur.setBounds({ x, y: BAR_H, width: Math.max(0, width - x), height: Math.max(0, height - BAR_H) });
}

function workspace(open) {
  working = !!open;
  if (working && !panel.webContents.getURL().startsWith(`${APP_URL}/desktop`)) panel.webContents.loadURL(`${APP_URL}/desktop`);
  layout();
  tellBar();
}

// Shrink a page that is wider than its tab so the whole page shows without sideways scrolling. A zoom the worker picks by hand is kept.
async function fit(v) {
  const w = v.webContents;
  if (v.manualZoom || w.isDestroyed() || !/^https?:|^file:/.test(w.getURL())) return;
  try {
    w.setZoomFactor(1);
    await new Promise((r) => setTimeout(r, 150));
    const [need, have] = await w.executeJavaScript('[document.documentElement.scrollWidth, innerWidth]', true);
    if (need > have + 8) w.setZoomFactor(Math.max(0.6, Math.floor(100 * have / need) / 100));
  } catch { /* page is navigating */ }
  tellBar();
}
let fitTimer = null;
const fitSoon = () => { clearTimeout(fitTimer); fitTimer = setTimeout(() => { if (alive() && working && !runner && !agent) fit(cur); }, 400); };

function zoomBy(step) {
  const w = cur.webContents;
  cur.manualZoom = true;
  w.setZoomFactor(Math.min(2, Math.max(0.5, Math.round(((w.getZoomFactor() || 1) + step) * 10) / 10)));
  tellBar();
}

function select(v) {
  cur = v;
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

// ---- Agent mode: while the agent works, nothing the EMR pops up may freeze it (message boxes, print windows, "choose a file" windows, leave-page questions) ----
let autoOn = false, autoTimer = null;
const downloads = [];
async function autoAttach(v) {
  const d = v.webContents.debugger;
  try {
    if (!d.isAttached()) d.attach('1.3');
    await d.sendCommand('Page.enable');
    if (!v.autoScript) v.autoScript = (await d.sendCommand('Page.addScriptToEvaluateOnNewDocument', { source: AUTO })).identifier;
    await d.sendCommand('Page.setInterceptFileChooserDialog', { enabled: true });
    for (const fr of v.webContents.mainFrame.framesInSubtree) fr.executeJavaScript(AUTO, true).catch(() => {});
  } catch { /* the page is navigating; the script is added on the next load */ }
}
async function autoDetach(v) {
  const d = v.webContents.debugger;
  v.chooser = null;
  try {
    if (v.autoScript) await d.sendCommand('Page.removeScriptToEvaluateOnNewDocument', { identifier: v.autoScript });
    v.autoScript = null;
    await d.sendCommand('Page.setInterceptFileChooserDialog', { enabled: false });
    for (const fr of v.webContents.mainFrame.framesInSubtree) fr.executeJavaScript('if (window.__nbAutoOn) window.__nbAutoOn = false', true).catch(() => {});
  } catch { /* tab is gone */ }
}
// Called whenever the agent looks or acts; agent mode ends by itself 90 seconds after the agent's last move, giving the EMR back to the worker.
async function touch() {
  clearTimeout(autoTimer);
  autoTimer = setTimeout(function off() {
    if (runner || agent) { autoTimer = setTimeout(off, 30000); return; }
    autoOn = false;
    tabs.forEach(autoDetach);
  }, 90000);
  if (autoOn) return;
  autoOn = true;
  await Promise.all(tabs.map(autoAttach));
}

function watchDownloads() {
  // Files the EMR downloads are saved straight into the Downloads folder instead of stopping on a "Save as" window.
  session.fromPartition('persist:emr').on('will-download', (_e, item) => {
    const dir = app.getPath('downloads');
    const name = item.getFilename() || 'download';
    const dot = name.lastIndexOf('.');
    let file = path.join(dir, name);
    for (let n = 1; fs.existsSync(file); n++) file = path.join(dir, dot > 0 ? `${name.slice(0, dot)} (${n})${name.slice(dot)}` : `${name} (${n})`);
    item.setSavePath(file);
    item.once('done', (_ev, state) => {
      const ok = state === 'completed';
      downloads.push(`${path.basename(file)}: ${ok ? 'saved to the Downloads folder' : 'download did not finish'}`);
      toPanel({ id: 'agent', level: ok ? 'info' : 'error', msg: ok ? `Downloaded “${path.basename(file)}” to your Downloads folder` : `The download of “${name}” did not finish` });
    });
  });
}

// ---- Watch me: every click and entry the worker makes in the EMR is noted (what, where on screen, which page) ----
async function recAttach(v) {
  const d = v.webContents.debugger;
  try {
    if (!d.isAttached()) d.attach('1.3');
    await d.sendCommand('Runtime.enable');
    await d.sendCommand('Runtime.addBinding', { name: '__nbRec' });
    await d.sendCommand('Page.enable');
    v.recScript = (await d.sendCommand('Page.addScriptToEvaluateOnNewDocument', { source: REC })).identifier;
    await v.webContents.executeJavaScript(`window.__nbRecOff = false; ${REC}`, true);
  } catch { /* the page is navigating; the script is added on the next load */ }
}

async function recDetach(v) {
  const d = v.webContents.debugger;
  try {
    if (v.recScript) await d.sendCommand('Page.removeScriptToEvaluateOnNewDocument', { identifier: v.recScript });
    v.recScript = null;
    await v.webContents.executeJavaScript('window.__nbRecOff = true', true);
  } catch { /* tab is gone */ }
}

async function snap(v) {
  const wc = v.webContents;
  const [w, h] = await wc.executeJavaScript('[innerWidth, innerHeight]', true);
  const img = (await wc.capturePage()).resize({ width: w, height: h });
  return { img, w, h };
}

async function onRec(v, ev) {
  if (!rec || rec.events.length >= 200) return;
  ev.t = Date.now();
  const last = rec.events[rec.events.length - 1];
  if (ev.k === 'char') {
    if (last && last.k === 'type' && ev.t - last.t < 15000) { last.v += ev.v; last.t = ev.t; return; }
    ev = { ...ev, k: 'type' };
  }
  rec.events.push(ev);
  toPanel({ id: 'rec', count: rec.events.length });
  if ((ev.k === 'see' || ev.k === 'click') && rec.shots < 40) {
    rec.shots += 1;
    try {
      // The picture taken just before the click shows the control as the worker saw it.
      const f = rec.frame && rec.frame.v === v && rec.frame.url === ev.url && ev.t - rec.frame.t < 3000 ? rec.frame.s : await snap(v);
      const box = { x: Math.max(0, Math.min(f.w - 640, ev.x - 320)), y: Math.max(0, Math.min(f.h - 420, ev.y - 210)), width: Math.min(640, f.w), height: Math.min(420, f.h) };
      Object.assign(ev, { shot: f.img.crop(box).toJPEG(60).toString('base64'), cx: ev.x - box.x, cy: ev.y - box.y, cw: box.width, ch: box.height });
    } catch { /* no picture for this click */ }
  }
}

function newTab(options) {
  const v = new WebContentsView(options && options.webContents ? { webContents: options.webContents } : { webPreferences: EMR_PREFS });
  const w = v.webContents;
  // Windows the EMR opens itself (ICANotes Classic charts) become tabs here, up to three.
  w.setWindowOpenHandler(() => {
    // While the agent works, a new EMR window is never refused: the oldest other tab makes room for it.
    if (tabs.length >= MAX_TABS && autoOn) closeTab(tabs.find((t) => t !== cur && t !== v) || tabs[0]);
    return tabs.length >= MAX_TABS ? { action: 'deny' } : { action: 'allow', createWindow: (o) => newTab(o).webContents };
  });
  // "Leave this page?" questions would silently keep the agent on the old page.
  w.on('will-prevent-unload', (e) => { if (autoOn) e.preventDefault(); });
  ['did-navigate', 'did-navigate-in-page', 'page-title-updated'].forEach((ev) => w.on(ev, tellBar));
  w.on('destroyed', () => closeTab(v));
  w.on('did-finish-load', () => { if (!runner && !agent) fit(v); });
  w.on('zoom-changed', (_e, dir) => { if (v === cur) zoomBy(dir === 'in' ? 0.1 : -0.1); });
  w.debugger.on('message', (_e, method, params) => {
    if (method === 'Runtime.bindingCalled' && params.name === '__nbRec') { try { onRec(v, JSON.parse(params.payload)); } catch { /* not ours */ } }
    if (method === 'Page.fileChooserOpened') v.chooser = params.backendNodeId || null;
    if (method === 'Page.javascriptDialogOpening' && autoOn) w.debugger.sendCommand('Page.handleJavaScriptDialog', { accept: !/delete|remove|discard|void|archive/i.test(params.message || '') }).catch(() => {});
  });
  tabs.push(v);
  win.contentView.addChildView(v);
  if (rec) recAttach(v);
  if (autoOn) autoAttach(v);
  select(v);
  return v;
}

function create() {
  win = new BaseWindow({ width: 1480, height: 920, minWidth: 1100, minHeight: 640, title: 'notaBH', backgroundColor: '#ffffff' });
  const prefs = (role) => ({ preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, backgroundThrottling: false, additionalArguments: [`--nb-role=${role}`] });
  appView = new WebContentsView({ webPreferences: prefs('app') });
  panel = new WebContentsView({ webPreferences: prefs('panel') });
  bar = new WebContentsView({ webPreferences: { preload: path.join(__dirname, 'toolbar-preload.js'), contextIsolation: true, sandbox: true } });
  grip = new WebContentsView({ webPreferences: { preload: path.join(__dirname, 'toolbar-preload.js'), contextIsolation: true, sandbox: true } });
  [appView, panel, bar, grip].forEach((v) => win.contentView.addChildView(v));
  newTab().webContents.loadURL('about:blank');
  win.on('resize', () => { layout(); fitSoon(); });
  win.on('closed', () => app.quit());

  appView.webContents.loadURL(APP_URL);
  panel.webContents.loadURL(`${APP_URL}/desktop`);
  [appView, panel].forEach((v) => v.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' }; }));
  // Signing in happens in the app; the hidden assistant panel then loads so it can pick up approved notes.
  appView.webContents.on('did-navigate-in-page', () => {
    const at = panel.webContents.getURL();
    if (!at.startsWith(`${APP_URL}/desktop`) && !/\/sign-(in|up)/.test(appView.webContents.getURL())) panel.webContents.loadURL(`${APP_URL}/desktop`);
  });
  bar.webContents.loadFile(path.join(__dirname, 'toolbar.html'));
  grip.webContents.loadFile(path.join(__dirname, 'grip.html'));
}

ipcMain.handle('run-job', async (e, job) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  if (runner || agent || rec) throw new Error('Already working on a note');
  const emit = (ev) => toPanel({ id: job.id, ...ev });
  await touch();
  runner = new Runner(emr.webContents, job, emit, { waitContinue: () => new Promise((r) => { resume = r; }) });
  try {
    return await runner.run();
  } finally {
    runner = null;
    resume = null;
  }
});
ipcMain.handle('observe', async (e) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  await touch();
  const s = await observe(emr.webContents);
  s.tabs = tabs.map((t) => ({ title: (t.webContents.getTitle() || 'New tab').slice(0, 60), active: t === cur }));
  s.chooser = !!cur.chooser;
  s.downloads = downloads.splice(0);
  return s;
});
ipcMain.handle('act', async (e, a) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  if (runner || agent || rec) throw new Error('Already working');
  await touch();
  if (a.action === 'switch_tab') {
    if (!tabs[a.index]) return { ok: false, msg: 'FAILED, there is no such tab' };
    select(tabs[a.index]);
    return { ok: true, msg: `now on the tab “${(cur.webContents.getTitle() || 'New tab').slice(0, 40)}”` };
  }
  if (a.action === 'close_tab') {
    if (tabs.length < 2) return { ok: false, msg: 'refused: this is the only tab' };
    closeTab(cur);
    return { ok: true, msg: `closed it; now on the tab “${(cur.webContents.getTitle() || 'New tab').slice(0, 40)}”` };
  }
  const view = cur, had = view.chooser, count = tabs.length;
  agent = new Runner(emr.webContents, agentJob(a), (ev) => toPanel({ id: 'agent', ...ev }), { waitContinue: () => new Promise((r) => { resume = r; }) });
  agent.chooser = a.action === 'upload_signature' ? view.chooser : null;
  try {
    const res = await agent.act(a);
    if (res.used === 'chooser') view.chooser = null;
    else if (view.chooser && view.chooser !== had && res.msg) res.msg += '. A "choose a file" window opened: use upload_signature to attach the saved signature';
    if (tabs.length > count && res.msg) res.msg += `. A new window opened as the tab “${(cur.webContents.getTitle() || 'New tab').slice(0, 40)}”; you are on it now`;
    return res;
  } finally {
    agent = null;
    resume = null;
  }
});
ipcMain.handle('continue-job', (e) => { if (fromApp(e) && resume) { resume(); resume = null; } });
ipcMain.handle('cancel-job', (e) => { if (!fromApp(e)) return; [runner, agent].forEach((r) => { if (r) r.cancelled = true; }); if (resume) { resume(); resume = null; } });
ipcMain.handle('open-emr', (e, url) => { if (fromApp(e) && /^https:\/\//.test(url)) { workspace(true); return emr.webContents.loadURL(url).catch(() => {}); } return null; });
ipcMain.handle('workspace', (e, open) => { if (fromApp(e)) workspace(open); });
ipcMain.handle('open-app', (e, to) => {
  if (!fromApp(e) || typeof to !== 'string' || !to.startsWith('/')) return;
  workspace(false);
  appView.webContents.loadURL(APP_URL + to);
});
ipcMain.handle('watch', async (e, on) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  if (on) {
    if (runner || agent) throw new Error('Wait for the current note to finish');
    rec = { events: [], shots: 0, frame: null };
    rec.timer = setInterval(async () => {
      if (!rec || !alive() || cur.webContents.isDestroyed()) return;
      const v = cur;
      const url = v.webContents.getURL().split('?')[0];
      try { const s = await snap(v); if (rec && v.webContents.getURL().split('?')[0] === url) rec.frame = { v, url, t: Date.now(), s }; } catch { /* page busy */ }
    }, 600);
    await Promise.all(tabs.map(recAttach));
    return { title: emr.webContents.getTitle(), url: emr.webContents.getURL() };
  }
  if (!rec) return { events: [] };
  const out = { events: rec.events, url: (rec.events.filter((x) => x.url).pop() || {}).url || emr.webContents.getURL() };
  clearInterval(rec.timer);
  rec = null;
  await Promise.all(tabs.map(recDetach));
  return out;
});
ipcMain.handle('version', () => app.getVersion());

// Updates download in the background and are applied the next time notaBH is opened (Windows).
let updateReady = '';
const canUpdate = () => app.isPackaged && process.platform === 'win32';
function watchUpdates() {
  if (!canUpdate()) return;
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.on('update-downloaded', (info) => { updateReady = info.version; });
  autoUpdater.on('error', () => {});
  const check = () => autoUpdater.checkForUpdates().catch(() => {});
  check();
  setInterval(check, 3 * 60 * 60 * 1000);
}
ipcMain.handle('update', async (e) => {
  if (!fromApp(e)) throw new Error('Not allowed');
  if (!canUpdate()) return { state: 'manual', version: app.getVersion() };
  if (updateReady) {
    if (runner || agent || rec) return { state: 'busy', version: updateReady };
    setImmediate(() => autoUpdater.quitAndInstall(true, true));
    return { state: 'restarting', version: updateReady };
  }
  try {
    const r = await autoUpdater.checkForUpdates();
    const newer = r && r.updateInfo && r.updateInfo.version !== app.getVersion();
    return { state: newer ? 'downloading' : 'current', version: newer ? r.updateInfo.version : app.getVersion() };
  } catch (err) {
    const msg = String((err && err.message) || err);
    const reason = /app-update\.yml|ENOENT/i.test(msg) ? 'no-address' : /\b404\b|not found|latest\.yml/i.test(msg) ? 'not-found' : /ENOTFOUND|ETIMEDOUT|ECONNRE|net::|network/i.test(msg) ? 'offline' : 'other';
    return { state: 'failed', reason, detail: msg.replace(/https?:\/\/\S+/g, '[address]').slice(0, 200), version: app.getVersion() };
  }
});

ipcMain.on('bar', (e, what, arg) => {
  if (e.sender === grip.webContents) {
    if (what === 'drag' && typeof arg === 'number') { const b = win.getContentBounds(); ratio = Math.min(0.6, Math.max(0.15, (arg - b.x) / b.width)); layout(); fitSoon(); }
    return;
  }
  if (e.sender !== bar.webContents) return;
  const wc = emr.webContents;
  if (what === 'back' && wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack();
  else if (what === 'reload') wc.reload();
  else if (what === 'go' && typeof arg === 'string') {
    const u = /^https?:\/\//.test(arg) ? arg : `https://${arg}`;
    if (/^https:\/\//.test(u)) wc.loadURL(u).catch(() => {});
  } else if (what === 'tab' && tabs[arg]) select(tabs[arg]);
  else if (what === 'close-tab' && tabs[arg]) closeTab(tabs[arg]);
  else if (what === 'new-tab' && tabs.length < MAX_TABS) newTab().webContents.loadURL('about:blank');
  else if (what === 'panel') { collapsed = !collapsed; layout(); tellBar(); fitSoon(); }
  else if (what === 'zoom-in') zoomBy(0.1);
  else if (what === 'zoom-out') zoomBy(-0.1);
  else if (what === 'zoom-fit') { cur.manualZoom = false; fit(cur); }
  else if (what === 'close') workspace(false);
  else if (what === 'ready') tellBar();
});

app.whenReady().then(() => { create(); watchDownloads(); watchUpdates(); });
app.on('window-all-closed', () => app.quit());
