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

  async moveTo(pt) {
    await this.js(`__nb.cursor(${pt.x}, ${pt.y})`);
    await this.cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: pt.x, y: pt.y });
    await sleep(520);
  }

  async clickAt(pt) {
    await this.moveTo(pt);
    await this.js(`__nb.cursor(${pt.x}, ${pt.y}, true)`);
    const ev = { x: pt.x, y: pt.y, button: 'left', clickCount: 1 };
    await this.cdp('Input.dispatchMouseEvent', { type: 'mousePressed', ...ev });
    await this.cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', ...ev });
    await sleep(180);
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
    const file = path.join(os.tmpdir(), `notabh-signature-${process.pid}.png`);
    fs.writeFileSync(file, Buffer.from(this.job.signature, 'base64'));
    try {
      const { result } = await this.cdp('Runtime.evaluate', { expression: '__nb.el' });
      await this.cdp('DOM.setFileInputFiles', { files: [file], objectId: result.objectId });
    } finally {
      setTimeout(() => fs.rm(file, { force: true }, () => {}), 5000);
    }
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
      await this.clickAt(await this.find(tgt, 'click'));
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

module.exports = { Runner };
