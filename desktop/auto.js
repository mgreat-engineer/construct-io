// While the agent is working, the EMR's own message boxes must not freeze the page: they are answered, noted and reported to the agent.
module.exports = `(() => {
  if (window.__nbAutoOn !== undefined) { window.__nbAutoOn = true; return; }
  window.__nbAutoOn = true;
  window.__nbDialogs = [];
  const DANGER = /delete|remove|discard|void|archive/i;
  const say = (kind, msg, ans) => { window.__nbDialogs.push(kind + ' "' + String(msg == null ? '' : msg).slice(0, 300) + '" -> ' + ans); if (window.__nbDialogs.length > 6) window.__nbDialogs.shift(); };
  const a = window.alert, c = window.confirm, p = window.prompt, pr = window.print;
  window.alert = function (m) { if (!window.__nbAutoOn) return a.call(window, m); say('message box', m, 'closed'); };
  window.confirm = function (m) { if (!window.__nbAutoOn) return c.call(window, m); const ok = !DANGER.test(String(m)); say('question box', m, ok ? 'answered OK' : 'answered Cancel'); return ok; };
  window.prompt = function (m, d) { if (!window.__nbAutoOn) return p.call(window, m, d); say('input box', m, 'cancelled'); return null; };
  window.print = function () { if (!window.__nbAutoOn) return pr.call(window); say('print window', 'the page asked to print', 'skipped'); };
})()`;
