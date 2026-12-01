// Runs inside the EMR page: finds controls by their visible labels and draws the agent's arrow.
module.exports = `(() => {
  if (window.__nb) return;
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const low = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const names = (e) => {
    const out = [];
    if (e.id) { const l = document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); if (l) out.push(l.innerText); }
    const wrap = e.closest('label'); if (wrap) out.push(wrap.innerText);
    out.push(e.getAttribute('aria-label'), e.placeholder, e.title);
    if (!['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName) || ['submit', 'button'].includes(e.type)) out.push(e.innerText, e.value);
    out.push(e.name);
    return out.map(low).filter(Boolean);
  };
  const SEL = {
    click: 'button,a,[role=button],input[type=submit],input[type=button]',
    fill: 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=submit]):not([type=button]),textarea',
    select: 'select', check: 'input[type=checkbox],input[type=radio]', upload: 'input[type=file]',
  };
  let cur = null;
  const nb = window.__nb = {
    el: null,
    els: [],
    scan() {
      nb.els = [...document.querySelectorAll('a,button,input,select,textarea,[role=button]')].filter((e) => e.type !== 'hidden' && (e.type === 'file' || vis(e))).slice(0, 160);
      return nb.els.map((e, i) => {
        let l = '';
        if (e.id) { const x = document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); if (x) l = x.innerText.trim(); }
        const f = ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName), btn = ['submit', 'button'].includes(e.type);
        const o = { i, tag: e.tagName.toLowerCase(), type: e.type || '', label: l.slice(0, 60), text: (f ? (btn ? e.value || '' : '') : (e.innerText || e.getAttribute('aria-label') || e.title || '')).trim().slice(0, 50), name: e.name || '', placeholder: e.placeholder || '' };
        const row = e.tagName === 'A' && e.closest('tr,[role=row],li');
        if (row) o.row = row.innerText.replace(/\\s+/g, ' ').trim().slice(0, 100);
        if (e.tagName === 'SELECT') o.options = [...e.options].map((x) => x.text).slice(0, 12);
        if (f && !btn && e.type !== 'password' && e.type !== 'file') {
          o.filled = ['checkbox', 'radio'].includes(e.type) ? e.checked : !!e.value;
          // What is typed or chosen in a field is not part of the page text, so it is reported here.
          if (!['checkbox', 'radio'].includes(e.type)) o.value = (e.tagName === 'SELECT' ? (e.selectedOptions[0] || {}).text || '' : e.value || '').slice(0, 160);
        }
        if (e.readOnly || e.disabled) o.readonly = true;
        return o;
      });
    },
    visual() {
      const area = innerWidth * innerHeight;
      return [...document.querySelectorAll('canvas,iframe,embed,object,video,img')].some((e) => { const r = e.getBoundingClientRect(); return vis(e) && r.width * r.height >= area * 0.45; });
    },
    pick(i) {
      nb.el = nb.els[i] && nb.els[i].isConnected ? nb.els[i] : null;
      const p = nb.point();
      if (p) p.name = names(nb.el)[0] || '';
      return p;
    },
    find(target, kind) {
      const t = low(target);
      const els = [...document.querySelectorAll(SEL[kind] || SEL.click)].filter((e) => kind === 'upload' || vis(e));
      const pick = (test) => els.find((e) => names(e).some(test));
      nb.el = pick((n) => n === t) || pick((n) => n.startsWith(t)) || pick((n) => n.includes(t)) || null;
      return nb.point();
    },
    point() {
      if (!nb.el) return null;
      nb.el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
      let e = nb.el;
      if (!vis(e) && e.id) e = document.querySelector('label[for="' + CSS.escape(e.id) + '"]') || e;
      const r = e.getBoundingClientRect();
      // Aim at a spot that really belongs to this control (not one covered by a sticky header or a neighbour).
      const mine = (x, y) => { const h = document.elementFromPoint(x, y); return h && (h === e || e.contains(h) || h.contains(e)); };
      const xs = [Math.min(r.width / 2, 140), r.width / 2, r.width * 0.25, r.width * 0.75], ys = [r.height / 2, r.height * 0.3, r.height * 0.7];
      let x = r.left + xs[0], y = r.top + ys[0];
      search: for (const dy of ys) for (const dx of xs) if (mine(r.left + dx, r.top + dy)) { x = r.left + dx; y = r.top + dy; break search; }
      return { x: Math.round(x), y: Math.round(y), tag: nb.el.tagName, type: nb.el.type || '' };
    },
    set(v) {
      const e = nb.el;
      const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      e.focus();
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(e, v);
      e.dispatchEvent(new Event('input', { bubbles: true }));
      e.dispatchEvent(new Event('change', { bubbles: true }));
      return e.value;
    },
    choose(v) {
      const e = nb.el, t = low(v);
      const o = [...e.options].find((x) => low(x.text) === t) || [...e.options].find((x) => low(x.value) === t);
      if (!o) return false;
      e.value = o.value;
      e.dispatchEvent(new Event('input', { bubbles: true }));
      e.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    },
    rows(parts) {
      return [...document.querySelectorAll('tr')].map((r, i) => ({ i, t: low(r.innerText) })).filter((r) => parts.every((p) => r.t.includes(low(p))));
    },
    rowLink(i) {
      nb.el = document.querySelectorAll('tr')[i].querySelector('a');
      return nb.point();
    },
    // --- confirming clicks: is this spot really the control, did the control receive the click, did the page react ---
    target() { let e = nb.el; if (e && !vis(e) && e.id) e = document.querySelector('label[for="' + CSS.escape(e.id) + '"]') || e; return e; },
    owns(x, y) { const e = nb.target(), h = document.elementFromPoint(x, y); return !!(e && h && (h === e || e.contains(h) || h.contains(e))); },
    cover(x, y) { const h = document.elementFromPoint(x, y); return h ? (names(h)[0] || h.innerText || h.tagName || '').trim().slice(0, 50) : 'nothing'; },
    watch() {
      nb.got = null;
      const h = (ev) => { nb.got = ev.target; };
      window.addEventListener('mousedown', h, { capture: true, once: true });
    },
    landed() {
      const g = nb.got, e = nb.target();
      nb.got = null;
      if (!g) return 'none';
      return e && (g === e || e.contains(g) || g.contains(e)) ? 'ok' : 'other:' + ((names(g)[0] || g.innerText || g.tagName || '') + '').trim().slice(0, 50);
    },
    sig() {
      const t = document.body ? document.body.innerText : '';
      let h = 0;
      for (let i = 0; i < t.length; i += 7) h = (h * 31 + t.charCodeAt(i)) | 0;
      return [location.href, t.length, h, document.querySelectorAll('dialog[open],[role=dialog],[aria-expanded=true],:checked').length].join('|');
    },
    cursor(x, y, press) {
      if (!cur || !cur.isConnected) {
        cur = document.createElement('div');
        cur.setAttribute('data-notabh-cursor', '');
        cur.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;width:26px;height:26px;transition:transform .45s cubic-bezier(.2,.7,.2,1);filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))';
        cur.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M4 2l7.5 18 2.4-7.1L21 10.5z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
        const last = window.__nbLast || { x: innerWidth / 2, y: innerHeight / 2 };
        cur.style.transform = 'translate(' + last.x + 'px,' + last.y + 'px)';
        document.documentElement.appendChild(cur);
        cur.getBoundingClientRect();
      }
      cur.style.transform = 'translate(' + (x - 4) + 'px,' + (y - 2) + 'px)';
      window.__nbLast = { x, y };
      if (press) {
        const rp = document.createElement('div');
        rp.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;left:' + (x - 16) + 'px;top:' + (y - 16) + 'px;width:32px;height:32px;border-radius:50%;border:3px solid #2563eb;opacity:.9;transition:transform .4s ease-out,opacity .4s ease-out';
        document.documentElement.appendChild(rp);
        requestAnimationFrame(() => { rp.style.transform = 'scale(1.9)'; rp.style.opacity = '0'; });
        setTimeout(() => rp.remove(), 450);
      }
    },
  };
})()`;
