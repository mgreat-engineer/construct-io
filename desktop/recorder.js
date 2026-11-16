// Runs inside the EMR page while "Watch me" is on: reports what the worker clicks and enters, and where it is on screen.
module.exports = `(() => {
  if (window.__nbRecOn) return;
  window.__nbRecOn = true;
  const send = (o) => { if (window.__nbRecOff) return; try { o.page = document.title; o.url = location.href.split('?')[0]; window.__nbRec(JSON.stringify(o)); } catch (e) {} };
  const pic = (t) => { if (!['CANVAS', 'IFRAME', 'EMBED', 'OBJECT', 'VIDEO', 'IMG'].includes(t.tagName)) return false; const r = t.getBoundingClientRect(); return r.width * r.height >= innerWidth * innerHeight * 0.45; };
  const where = (x, y) => ({ x: Math.round(x), y: Math.round(y), px: Math.round(100 * x / innerWidth), py: Math.round(100 * y / innerHeight) });
  const mid = (t) => { const r = t.getBoundingClientRect(); return where(r.left + r.width / 2, r.top + r.height / 2); };
  const desc = (el) => {
    const t = el.closest('button,a,input,select,textarea,label,[role=button]') || el;
    let label = '';
    if (t.id) { const l = document.querySelector('label[for="' + CSS.escape(t.id) + '"]'); if (l) label = l.innerText.trim(); }
    if (t.tagName === 'LABEL') label = t.innerText.trim();
    return { tag: t.tagName.toLowerCase(), type: t.type || '', id: t.id || '', label: label.slice(0, 60), placeholder: t.placeholder || '',
      text: (t.innerText || (t.type === 'password' ? '' : t.value) || t.getAttribute('aria-label') || t.title || '').trim().slice(0, 60) };
  };
  document.addEventListener('mousedown', (e) => { if (e.button === 0 && pic(e.target)) send({ k: 'see', ...where(e.clientX, e.clientY) }); }, true);
  document.addEventListener('click', (e) => { if (!pic(e.target)) send({ k: 'click', d: desc(e.target), ...where(e.clientX, e.clientY) }); }, true);
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (!t || !t.tagName) return;
    const v = t.type === 'password' ? '' : t.tagName === 'SELECT' ? (t.selectedOptions[0] || {}).text || '' : (t.value || '');
    send({ k: 'input', d: desc(t), v: v.slice(0, 3000), ...mid(t) });
  }, true);
  document.addEventListener('keydown', (e) => {
    const t = e.target;
    if (t && (['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName) || t.isContentEditable)) return;
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) send({ k: 'char', v: e.key });
    else if (['Enter', 'Tab', 'Escape'].includes(e.key)) send({ k: 'key', v: e.key });
  }, true);
})()`;
