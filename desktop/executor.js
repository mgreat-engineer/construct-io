// Carries out a taught skill in the EMR page on this computer, moving a visible arrow and clicking like a person.
const fs = require('fs');
const os = require('os');
const path = require('path');
const PAGELIB = require('./pagelib.js');

class StepError extends Error {
  constructor(kind, msg) { super(msg); this.kind = kind; }
}
class Stop extends Error {}
class Resume extends Error {
  constructor(mark) { super(mark); this.mark = mark; }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
const us = (d) => { const [y, m, dd] = d.split('-'); return `${m}/${dd}/${y}`; };
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const SIG_FILE = path.join(os.tmpdir(), `notabh-signature-${process.pid}.png`);
process.on('exit', () => { try { fs.rmSync(SIG_FILE, { force: true }); } catch { /* gone */ } });
const CODE_RX = /verification code|one-time code|security code|authenticator|6-digit code|two-factor|2-step/i;

class Runner {
  constructor(wc, job, emit, hooks) {
    Object.assign(this, { wc, job, emit, hooks, cancelled: false });
  }

  async js(code) {
    for (let i = 0; i < 20; i++) {
      try {
        await this.wc.executeJavaScript(PAGELIB, true);
        return await this.wc.executeJavaScript(code, true);
      } catch (e) {
        if (i === 19) throw e;
        await sleep(300); // the page is navigating
      }
    }
    return null;
  }

  async cdp(method, params) {
    if (!this.wc.debugger.isAttached()) this.wc.debugger.attach('1.3');
    return this.wc.debugger.sendCommand(method, params || {});
  }

  async settle() {
    await sleep(350);
    for (let i = 0; i < 40; i++) {
      if (!this.wc.isLoading() && (await this.js('document.readyState').catch(() => '')) === 'complete') return;
      await sleep(250);
    }
  }

  text() { return this.js('document.body.innerText'); }
  count(sel) { return this.js(`[...document.querySelectorAll(${JSON.stringify(sel)})].filter(e => e.offsetParent !== null).length`); }

  mouse(type, pt, extra) {
    return this.cdp('Input.dispatchMouseEvent', { type, ...extra, x: Math.round(pt.x), y: Math.round(pt.y) });
  }

  async moveTo(pt) {
    await this.js(`__nb.cursor(${pt.x}, ${pt.y})`);
    await this.mouse('mouseMoved', pt);
    await sleep(520);
  }

  async clickAt(pt, times = 1) {
    await this.moveTo(pt);
    if (pt.tag) {
      // The page may have moved while the arrow travelled (smooth scrolling, late-loading rows): measure the control again and aim at it.
      const now = await this.js('__nb.point()').catch(() => null);
      if (now && (Math.abs(now.x - pt.x) > 2 || Math.abs(now.y - pt.y) > 2)) { pt = { ...pt, x: now.x, y: now.y }; await this.moveTo(pt); }
    }
    await this.js(`__nb.cursor(${pt.x}, ${pt.y}, true)`);
    for (let n = 1; n <= times; n++) {
      const ev = { button: 'left', clickCount: n };
      await this.mouse('mousePressed', pt, ev);
      await this.mouse('mouseReleased', pt, ev);
    }
    await sleep(180);
  }

  // A click on a page control that is checked three ways: the spot belongs to the control, the control received the click, the page reacted.
  // If the mouse can't reach the control, or the click didn't arrive, the control is activated directly instead.
  async clickEl(pt) {
    await this.moveTo(pt);
    const now = await this.js('__nb.point()').catch(() => null);
    if (now && (Math.abs(now.x - pt.x) > 2 || Math.abs(now.y - pt.y) > 2)) { pt = { ...pt, x: now.x, y: now.y }; await this.moveTo(pt); }
    const before = await this.js('__nb.sig()').catch(() => '');
    const changed = async () => { await this.settle(); return (await this.js('__nb.sig()').catch(() => 'gone')) !== before; };
    let got = 'none', how = 'mouse';
    if (await this.js(`__nb.owns(${pt.x}, ${pt.y})`)) {
      await this.js('__nb.watch()');
      await this.clickAt({ x: pt.x, y: pt.y });
      got = await this.js('__nb.landed()').catch(() => 'gone');
      if (got.startsWith('other:')) return { ok: false, wrong: got.slice(6) };
    }
    let moved = got === 'none' ? false : await changed();
    if (got === 'none' && !(await changed())) {
      how = 'direct';
      const there = await this.js('!!(__nb.el && __nb.el.isConnected)').catch(() => false);
      if (!there) return { ok: false, gone: true };
      await this.js(`__nb.cursor(${pt.x}, ${pt.y}, true)`);
      await this.js('__nb.target().click()');
      moved = await changed();
    } else if (got === 'none') moved = true;
    return { ok: true, how, changed: moved };
  }

  async find(target, kind) {
    for (let i = 0; i < 12; i++) {
      const pt = await this.js(`__nb.find(${JSON.stringify(target)}, ${JSON.stringify(kind)})`);
      if (pt) return pt;
      await sleep(400);
    }
    if (await this.count('input[type=password]')) throw new StepError('needs_attention', 'The EMR is showing its sign-in page');
    throw new StepError('needs_attention', `Couldn't find “${target}” on the EMR screen`);
  }

  async fill(target, value) {
    await this.clickAt(await this.find(target, 'fill'));
    await this.js(`__nb.set(${JSON.stringify(value)})`);
  }

  async firstPoint(selector) {
    return this.js(`(() => { __nb.el = [...document.querySelectorAll(${JSON.stringify(selector)})].find(e => e.offsetParent !== null) || null; return __nb.point(); })()`);
  }

  async submitButton(rx) {
    return this.js(`(() => { const rx = new RegExp(${JSON.stringify(rx)}, 'i');
      const b = [...document.querySelectorAll('button,input[type=submit],input[type=button],a[role=button]')].filter(e => e.offsetParent !== null);
      __nb.el = b.find(e => rx.test((e.innerText || e.value || '').trim())) || b.find(e => e.type === 'submit') || null; return __nb.point(); })()`);
  }

  async login() {
    const { emr } = this.job;
    if (!(await this.count('input[type=password]')) && !(await this.count('input[type=email]'))) return this.emit({ level: 'info', msg: 'Already signed in' });
    if (!emr.username || !emr.password) return this.waitForPerson('Sign in to your EMR in the browser, then press Continue.');
    const user = (await this.js(`__nb.find('username', 'fill')`)) || (await this.firstPoint('input[type=email],input[type=text],input:not([type])'));
    if (!user) throw new StepError('needs_attention', "Couldn't find the sign-in fields");
    await this.clickAt(user);
    await this.js(`__nb.set(${JSON.stringify(emr.username)})`);
    if (!(await this.count('input[type=password]'))) {
      await this.clickAt(await this.submitButton('next|continue'));
      for (let i = 0; i < 20 && !(await this.count('input[type=password]')); i++) await sleep(400);
    }
    await this.clickAt(await this.firstPoint('input[type=password]'));
    await this.js(`__nb.set(${JSON.stringify(emr.password)})`);
    await this.clickAt(await this.submitButton('sign in|log ?[io]n|continue'));
    await this.settle();
    let body = await this.text();
    if (CODE_RX.test(body)) {
      await this.waitForPerson('Your EMR is asking for a sign-in code. Enter it in the browser, then press Continue.');
      await this.settle();
      body = await this.text();
    }
    if (/invalid|incorrect/i.test(body) && (await this.count('input[type=password]'))) {
      throw new StepError('needs_attention', 'The EMR rejected the sign-in. Update your saved EMR login.');
    }
    return null;
  }

  async waitForPerson(msg) {
    this.emit({ level: 'wait', msg });
    await this.hooks.waitContinue();
    if (this.cancelled) throw new StepError('cancelled', 'Cancelled');
  }

  async findClient() {
    const c = this.job.client;
    const eid = norm(c.emr_id).toLowerCase();
    if (!eid) throw new StepError('needs_attention', "Add this client's EMR ID number in notaBH first. Nothing was entered.");
    const who = [c.first_name, c.last_name];
    if (!(await this.js(`__nb.rows(${JSON.stringify([c.last_name])}).length`))) {
      const box = await this.js(`__nb.find('search', 'fill')`);
      if (box) {
        await this.clickAt(box);
        await this.js(`__nb.set(${JSON.stringify(c.last_name)})`);
        const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
        await this.cdp('Input.dispatchKeyEvent', { type: 'keyDown', text: '\r', ...key });
        await this.cdp('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
        await this.settle();
      }
    }
    const rows = await this.js(`__nb.rows(${JSON.stringify(who)})`);
    const dobs = [c.dob, us(c.dob)].map((d) => d.toLowerCase());
    const named = rows.filter((r) => dobs.some((d) => r.t.includes(d)));
    const idRx = new RegExp(`(?<![\\w-])${esc(eid)}(?![\\w-])`);
    const matches = named.filter((r) => idRx.test(r.t));
    if (!matches.length && named.length) throw new StepError('needs_attention', "A client with this name and date of birth is in the EMR, but the EMR ID number doesn't match. Nothing was entered.");
    if (!matches.length) throw new StepError('needs_attention', 'Client not found in the EMR with this name, date of birth and EMR ID number. Nothing was entered.');
    if (matches.length > 1) throw new StepError('needs_attention', 'More than one EMR client matches. Choose the right one manually.');
    this.emit({ level: 'info', msg: 'Matched by name, date of birth and EMR ID number' });
    await this.clickAt(await this.js(`__nb.rowLink(${matches[0].i})`));
    await this.settle();
  }

  async checkDuplicate() {
    const n = this.job.note;
    const parts = [us(n.service_date), n.type_label].concat(n.start_time ? [n.start_time] : []);
    const rows = await this.js(`__nb.rows(${JSON.stringify(parts)})`);
    if (!rows.length) return;
    await this.clickAt(await this.js(`__nb.rowLink(${rows[0].i})`));
    await this.settle();
    const body = norm(await this.text());
    if (body.includes(norm(n.text).slice(0, 120))) {
      if (body.includes('Signed')) { this.emit({ level: 'ok', msg: 'This note is already in the EMR and signed' }); throw new Stop(); }
      if (/\bSubmitted\b/.test(body) && this.job.steps.some((s) => s.mark === 'entered')) {
        this.emit({ level: 'heal', msg: 'This note is already saved in the EMR. Picking up at signing' });
        throw new Resume('entered');
      }
    }
    throw new StepError('needs_attention', 'A note for this date already exists in the EMR. Review it before sending again.');
  }

  async waitText(st) {
    const alts = [st.value].concat({ entered: ['Submitted', 'Saved', 'Success'], signed: ['Signed'] }[st.mark] || []).filter(Boolean);
    const rx = new RegExp(alts.map(esc).join('|'), 'i');
    for (let i = 0; i < 20; i++) {
      if (rx.test(await this.text())) return;
      await sleep(400);
    }
    if (st.uncertain || st.mark) throw new StepError('needs_attention', "Couldn't confirm the save. Check the EMR before trying again.");
    this.emit({ level: 'info', msg: `Didn't see “${st.value}”, continuing` });
  }

  async upload(target) {
    await this.moveTo(await this.find(target, 'upload'));
    await this.uploadEl();
  }

  async uploadEl() {
    // The browser reads the file when the form is sent, so it stays until notaBH closes.
    fs.writeFileSync(SIG_FILE, Buffer.from(this.job.signature, 'base64'));
    const { result } = await this.cdp('Runtime.evaluate', { expression: '__nb.el' });
    await this.cdp('DOM.setFileInputFiles', { files: [SIG_FILE], objectId: result.objectId });
  }

  async step(st) {
    const a = st.action;
    const tgt = st.target || '';
    const val = st.value || '';
    if (a === 'goto') {
      try { await this.wc.loadURL(val || tgt || this.job.emr.login_url); } catch (e) {
        if (!/ERR_ABORTED/.test(String(e))) throw new StepError('failed', "Couldn't open the EMR address");
      }
      await this.settle();
    } else if (a === 'login') await this.login();
    else if (a === 'fill') await this.fill(tgt, val);
    else if (a === 'select') {
      await this.clickAt(await this.find(tgt, 'select'));
      await this.cdp('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await this.cdp('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      if (!(await this.js(`__nb.choose(${JSON.stringify(val)})`))) throw new StepError('needs_attention', `“${val}” isn't a choice in “${tgt}”`);
    } else if (a === 'check') {
      const pt = await this.find(tgt, 'check');
      if (!(await this.js('__nb.el.checked'))) await this.clickAt(pt);
      if (!(await this.js('__nb.el.checked'))) await this.js('__nb.el.click()');
    } else if (a === 'click') {
      const pt = await this.find(tgt, 'click');
      // Supervised runs (a skill version not yet published) stop for the administrator before every Save and Sign.
      if (this.job.supervised && (st.mark || RISKY.test(tgt))) await this.waitForPerson(`Supervised run: about to press “${tgt}”. Continue?`);
      const c = await this.clickEl(pt);
      if (c.wrong) throw new StepError('needs_attention', `The click meant for “${tgt}” would have landed on “${c.wrong}”. Stopped before going further.`);
      if (c.gone) throw new StepError('needs_attention', `“${tgt}” disappeared before it could be clicked.`);
      await this.settle();
    } else if (a === 'upload_signature') await this.upload(tgt);
    else if (a === 'wait_text') await this.waitText(st);
    else if (a === 'find_client') await this.findClient();
    else if (a === 'check_duplicate') await this.checkDuplicate();
    else if (a === 'verify_field') {
      await this.find(tgt, 'fill');
      if (norm(await this.js('__nb.el.value')) !== norm(val)) throw new StepError('needs_attention', "Entered text didn't match the approved note. Nothing was submitted.");
    } else if (a === 'verify_saved') {
      for (let i = 0; i < 2; i++) {
        const body = norm(await this.text());
        if (!body.includes(norm(this.job.note.text).slice(0, 120)) || !body.includes('Signed')) throw new StepError('needs_attention', "Couldn't confirm the signed note in the EMR");
        this.wc.reload();
        await this.settle();
      }
    } else throw new StepError('failed', `Unknown step “${a}”`);
  }

  async run() {
    const { steps } = this.job;
    try {
      for (let i = 0; i < steps.length; i++) {
        if (this.cancelled) throw new StepError('cancelled', 'Cancelled');
        const st = steps[i];
        this.emit({ level: 'step', msg: st.note || st.action, step: i });
        try {
          await this.step(st);
        } catch (e) {
          if (!(e instanceof Resume)) throw e;
          this.emit({ mark: e.mark });
          i = steps.findIndex((s) => s.mark === e.mark);
          continue;
        }
        if (st.mark) this.emit({ mark: st.mark });
      }
      this.emit({ level: 'ok', msg: 'Verified in the EMR' });
      return { status: 'verified' };
    } catch (e) {
      if (e instanceof Stop) return { status: 'verified' };
      if (e instanceof StepError) {
        this.emit({ level: 'error', msg: e.message });
        return { status: e.kind, error: e.message };
      }
      const msg = `Unexpected problem: ${String(e.message || e).slice(0, 160)}`;
      this.emit({ level: 'error', msg });
      return { status: 'failed', error: msg };
    }
  }
}

const DANGER = /delete|remove|discard|void|archive/i;
const RISKY = /save|submit|finali[sz]e|approve|complete|send|\bpost\b|\bsign(?!\s*(in|on|out|up)\b)/i;

// One action chosen by the notaBH agent for the worker's chat command.
Runner.prototype.act = async function act(a) {
  try {
    if (a.ask && !a.confirmed) return { confirm: a.ask, ask: a.ask };
    if (a.action === 'goto') {
      if (!/^https:\/\//.test(a.value || '')) return { ok: false, msg: 'refused: only https addresses' };
      await this.step({ action: 'goto', value: a.value });
      return { ok: true, msg: 'opened' };
    }
    if (a.action === 'login') {
      await this.login();
      return { ok: true, msg: 'ok' };
    }
    if (a.action === 'find_client') {
      await this.findClient();
      try { await this.checkDuplicate(); } catch (e) {
        if (!(e instanceof Resume)) throw e;
        return { ok: true, flags: ['client_ok', 'filled'], msg: 'this note is already saved in the EMR; continue to signing' };
      }
      return { ok: true, flags: ['client_ok'], msg: 'chart is open, identity confirmed' };
    }
    if (a.action === 'confirm_done') return { ok: true, verified: true, msg: 'You confirmed the note is saved and signed in the EMR' };
    if (a.action === 'wait') { await sleep(1500); return { ok: true, msg: 'waited' }; }
    if (a.action === 'click_at') {
      const pt = { x: Math.round(Number(a.x)), y: Math.round(Number(a.y)) };
      if (!(pt.x >= 0 && pt.y >= 0)) return { ok: false, msg: 'refused: bad coordinates' };
      if (DANGER.test(a.name || '')) return { ok: false, msg: 'refused: that control could remove or discard a record' };
      if ((a.commits || RISKY.test(a.name || '')) && !a.confirmed) return { confirm: norm(a.name).slice(0, 60) || 'this button' };
      const before = await this.look();
      let tries = 0, moved = false;
      // A remote screen sometimes swallows the first click (it only gives the picture focus), so an unanswered click is repeated once, never for save/sign buttons.
      do {
        tries += 1;
        await this.clickAt(pt, a.double ? 2 : 1);
        await this.settle();
        await sleep(900);
        moved = this.differs(before, await this.look());
      } while (!moved && tries < 2 && !a.commits && !RISKY.test(a.name || ''));
      const said = `clicked “${norm(a.name)}” (read back before clicking) at ${pt.x},${pt.y}`;
      return { ok: true, x: pt.x, y: pt.y, msg: moved ? `${said}; the screen changed` : `${said}, but the screen did NOT change${tries > 1 ? ' after two tries' : ''}. Do not assume it worked` };
    }
    if (a.action === 'type') {
      await this.typeText(a.value || '');
      return { ok: true, flags: a.exact ? ['filled'] : [], msg: a.exact ? 'typed the approved note text' : a.secret ? `typed the ${a.name}` : 'typed' };
    }
    if (a.action === 'key') {
      const k = KEYS[String(a.value || '').toLowerCase()];
      if (/^select ?all$/i.test(String(a.value || ''))) { await this.selectAll(); return { ok: true, msg: 'selected everything in the field' }; }
      if (!k) return { ok: false, msg: 'refused: unknown key' };
      await this.press(k);
      await sleep(500);
      return { ok: true, msg: `pressed ${a.value}` };
    }
    if (a.action === 'scroll') {
      await this.mouse('mouseWheel', { x: Number(a.x) || 400, y: Number(a.y) || 400 }, { deltaX: 0, deltaY: Number(a.value) < 0 ? -400 : 400 });
      await sleep(500);
      return { ok: true, msg: 'scrolled' };
    }
    if (a.action === 'upload_signature' && this.chooser) {
      // The EMR opened a "choose a file" window; the saved signature is handed to it directly.
      fs.writeFileSync(SIG_FILE, Buffer.from(this.job.signature, 'base64'));
      await this.cdp('DOM.setFileInputFiles', { files: [SIG_FILE], backendNodeId: this.chooser });
      return { ok: true, used: 'chooser', msg: 'ok (signature file attached through the file window)' };
    }
    const pt = await this.js(`__nb.pick(${Number(a.index)})`);
    if (!pt) return { ok: false, msg: 'FAILED, that element is no longer on screen' };
    const name = `${pt.name} ${a.name || ''}`;
    if (a.action === 'click') {
      if (DANGER.test(name)) return { ok: false, msg: 'refused: that control could remove or discard a record' };
      if (RISKY.test(name) && !a.confirmed) return { confirm: norm(pt.name || a.name).slice(0, 60) };
      if (a.name && pt.name && norm(a.name).toLowerCase() !== norm(pt.name).toLowerCase().slice(0, 60)) return { ok: false, msg: `FAILED, that control is now “${norm(pt.name).slice(0, 40)}”, not “${norm(a.name)}”. The page changed; look again` };
      const c = await this.clickEl(pt);
      if (c.wrong) return { ok: false, msg: `FAILED, the click landed on “${c.wrong}” instead of “${norm(pt.name || a.name)}”. Look at the screen and recover before going on` };
      if (c.gone) return { ok: false, msg: 'FAILED, that control disappeared before it could be clicked; look again' };
      const said = `confirmed click on “${norm(pt.name || a.name).slice(0, 40)}”${c.how === 'direct' ? ' (it was covered, so it was activated directly)' : ''}`;
      return { ok: true, x: pt.x, y: pt.y, msg: c.changed ? `${said}; the page changed` : `${said}, but NOTHING changed on the page. Do not assume it worked` };
    } else if (a.action === 'fill') {
      if ((!['INPUT', 'TEXTAREA'].includes(pt.tag) && !pt.editable) || pt.type === 'password') return { ok: false, msg: 'refused: not a text field' };
      await this.clickAt(pt);
      let got = await this.js(`__nb.set(${JSON.stringify(a.value || '')})`);
      if (a.exact && norm(got) !== norm(a.value)) throw new StepError('needs_attention', "Entered text didn't match the approved note. Nothing was submitted.");
      if (a.exact) return { ok: true, x: pt.x, y: pt.y, flags: ['filled'], msg: 'ok (note text entered and checked)' };
      const want = await this.js(`__nb.want(${JSON.stringify(a.value || '')})`);
      if (norm(got) !== norm(want) && ['text', 'search', 'tel', ''].includes(pt.type) && !pt.editable) {
        // A masked or scripted box (many date and time boxes) ignored the value: type it with real key presses instead.
        await this.selectAll();
        await this.typeText(a.value || '');
        await sleep(250);
        got = await this.js('__nb.el && __nb.el.isConnected ? __nb.el.value : ""');
      }
      const popup = await this.js('__nb.popup()').catch(() => '');
      const tail = popup ? '. A calendar, list or popup is open now: pick from it, or press Escape or Tab to close it' : '';
      if (norm(got) === norm(want)) return { ok: true, x: pt.x, y: pt.y, msg: `ok, the field now shows “${norm(got).slice(0, 60)}”${tail}` };
      return { ok: false, msg: `FAILED, the field shows “${norm(got).slice(0, 60)}” instead of “${norm(a.value).slice(0, 60)}”. Try the format the field expects, or click the field and choose from its calendar or list${tail}` };
    } else if (a.action === 'select') {
      if (pt.tag !== 'SELECT') return { ok: false, msg: 'refused: not a list' };
      await this.moveTo(pt);
      if (!(await this.js(`__nb.choose(${JSON.stringify(a.value || '')})`))) return { ok: false, msg: `FAILED, “${a.value}” isn't a choice there` };
    } else if (a.action === 'check') {
      if (!(await this.js('__nb.el.checked'))) await this.clickAt(pt);
      if (!(await this.js('__nb.el.checked'))) await this.js('__nb.el.click()');
    } else if (a.action === 'upload_signature') {
      if (pt.type !== 'file') return { ok: false, msg: 'refused: not a file field' };
      await this.moveTo(pt);
      await this.uploadEl();
    } else return { ok: false, msg: 'refused: unknown action' };
    return { ok: true, x: pt.x, y: pt.y, msg: `ok (${norm(a.name)})` };
  } catch (e) {
    if (e instanceof Stop) return { ok: true, verified: true, msg: 'This note is already in the EMR and signed' };
    if (e instanceof StepError) return { ok: false, fatal: e.kind, msg: e.message };
    return { ok: false, msg: 'FAILED, that element could not be used' };
  }
};

const KEYS = {
  enter: ['Enter', 13, '\r'], tab: ['Tab', 9], escape: ['Escape', 27], backspace: ['Backspace', 8], delete: ['Delete', 46],
  up: ['ArrowUp', 38], down: ['ArrowDown', 40], left: ['ArrowLeft', 37], right: ['ArrowRight', 39], pagedown: ['PageDown', 34], pageup: ['PageUp', 33],
};

// A small copy of the screen, used to tell whether a click on a picture screen did anything.
Runner.prototype.look = async function look() {
  try {
    await this.js(`(() => { const c = document.querySelector('[data-notabh-cursor]'); if (c) c.remove(); })()`);
    return (await this.wc.capturePage()).resize({ width: 800 }).toBitmap();
  } catch { return null; }
};
Runner.prototype.differs = function differs(a, b) {
  if (!a || !b || a.length !== b.length) return true;
  let n = 0;
  for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]) > 90) n += 1;
  return n > 25;
};

Runner.prototype.selectAll = async function selectAll() {
  const ev = { key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65, nativeVirtualKeyCode: 65, modifiers: process.platform === 'darwin' ? 4 : 2 };
  await this.cdp('Input.dispatchKeyEvent', { type: 'rawKeyDown', commands: ['selectAll'], ...ev });
  await this.cdp('Input.dispatchKeyEvent', { type: 'keyUp', ...ev });
};

Runner.prototype.press = async function press([key, code, text]) {
  const ev = { key, code: key, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code };
  await this.cdp('Input.dispatchKeyEvent', { type: text ? 'keyDown' : 'rawKeyDown', ...(text ? { text } : {}), ...ev });
  await this.cdp('Input.dispatchKeyEvent', { type: 'keyUp', ...ev });
};

// Real key presses, for EMR screens that are a picture of a remote desktop and have no text fields to set.
Runner.prototype.typeText = async function typeText(value) {
  for (const ch of String(value).replace(/\r\n?/g, '\n')) {
    if (this.cancelled) throw new StepError('cancelled', 'Cancelled');
    if (ch === '\n') await this.press(KEYS.enter);
    else {
      const up = ch.toUpperCase();
      const code = /[A-Z0-9 ]/.test(up) ? up.charCodeAt(0) : 0;
      const ev = { key: ch, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code };
      await this.cdp('Input.dispatchKeyEvent', { type: 'keyDown', text: ch, unmodifiedText: ch, ...ev });
      await this.cdp('Input.dispatchKeyEvent', { type: 'keyUp', ...ev });
    }
    await sleep(8);
  }
};

async function observe(wc) {
  const r = new Runner(wc, {}, () => {}, {});
  await r.settle();
  const s = await r.js(`({ title: document.title, url: location.href.split('?')[0], text: document.body.innerText.slice(0, 20000), els: __nb.scan(), visual: __nb.visual(), size: [innerWidth, innerHeight], popup: __nb.popup(), dialogs: (window.__nbDialogs || []).splice(0) })`);
  // Parts of the page that live in embedded frames are read too, including what is typed in their fields.
  const READ = `(() => { const f = [...document.querySelectorAll('input,select,textarea')].filter((e) => !['password', 'hidden', 'file', 'submit', 'button'].includes(e.type) && e.value)
    .map((e) => { const l = e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); return ((l && l.innerText.trim()) || e.name || e.placeholder || e.id || 'field') + ': ' + (e.tagName === 'SELECT' ? (e.selectedOptions[0] || {}).text || '' : e.value).slice(0, 160); });
    return (document.body ? document.body.innerText : '').slice(0, 8000) + (f.length ? '\\nFields: ' + f.slice(0, 60).join('; ') : ''); })()`;
  for (const fr of wc.mainFrame.framesInSubtree.slice(1, 12)) {
    try {
      const t = await fr.executeJavaScript(READ, true);
      if (t && t.trim()) s.text += `\n[embedded frame]\n${t}`;
      s.dialogs.push(...((await fr.executeJavaScript('(window.__nbDialogs || []).splice(0)', true)) || []));
    } catch { /* frame is gone or blocked */ }
  }
  s.text = s.text.slice(0, 30000);
  if (s.visual) {
    await r.js(`(() => { const c = document.querySelector('[data-notabh-cursor]'); if (c) c.remove(); })()`);
    const img = await wc.capturePage();
    // Full sharpness (up to 2400px wide) so small menu text can be read when the server zooms in; clicks still use page coordinates (s.size).
    const full = img.getSize();
    s.shot = (full.width > 2400 ? img.resize({ width: 2400 }) : img).toJPEG(85).toString('base64');
  }
  return s;
}

const agentJob = (a) => ({ emr: a.emr || {}, client: a.client || {}, note: a.note || {}, signature: a.signature, steps: [{ mark: 'entered' }] });

module.exports = { Runner, observe, agentJob };
