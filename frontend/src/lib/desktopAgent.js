import { useCallback, useEffect, useRef, useState } from "react";
import { useApi, errMsg } from "@/lib/api";

const bridge = () => window.notabhDesktop;
const SID_KEY = "notabh_assistant_session";
const sessionId = () => {
  let s = sessionStorage.getItem(SID_KEY);
  if (!s) { s = crypto.randomUUID(); sessionStorage.setItem(SID_KEY, s); }
  return s;
};
const MAX_TURNS = 45;

export function useDesktopAgent() {
  const api = useApi();
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState(null);
  const [waiting, setWaiting] = useState(0);
  const [ask, setAskRaw] = useState(null);
  const [watching, setWatching] = useState(null);
  const [saveable, setSaveable] = useState(null);
  const explain = useRef([]);
  const setAsk = useCallback((a) => { if (a) bridge().workspace(true); setAskRaw(a); }, []);
  const working = useRef(false);
  const stopped = useRef(false);
  const current = useRef(null);
  const answer = useRef(null);
  const sending = useRef(Promise.resolve());
  const tickRef = useRef(null);

  const push = useCallback((role, text, extra) => setItems((l) => [...l, { role, text, ...extra }]), []);
  const report = useCallback((id, ev) => {
    sending.current = sending.current.then(() => api.post(`/desktop/jobs/${id}/event`, ev).then((r) => { if (r.data.cancel) { stopped.current = true; bridge().cancel(); } }).catch(() => {}));
  }, [api]);

  useEffect(() => { api.get(`/browser/chat?session_id=${sessionId()}`).then((r) => setItems(r.data.map((m) => ({ role: m.role, text: m.text })))).catch(() => {}); }, [api]);

  useEffect(() => bridge().onEvent((ev) => {
    if (ev.id === "rec") { setWatching((w) => (w ? { count: ev.count } : w)); return; }
    if (ev.id !== "agent" && ev.id !== current.current) return;
    if (ev.level === "wait") setAsk({ kind: "wait", text: ev.msg });
    else if (ev.msg) push(ev.level || "step", ev.msg);
    if (ev.id !== "agent") report(ev.id, { level: ev.level || "step", msg: ev.msg || "", step: ev.step ?? null, mark: ev.mark || null });
  }), [push, report, setAsk]);

  useEffect(() => {
    const t = setInterval(() => { if (current.current) report(current.current, { level: "beat", msg: "" }); }, 30000);
    return () => clearInterval(t);
  }, [report]);

  const confirm = useCallback((text) => new Promise((res) => { answer.current = res; setAsk({ kind: "confirm", text }); }), [setAsk]);
  const reply = (yes) => {
    const kind = ask?.kind;
    setAsk(null);
    if (kind === "wait") { if (yes) bridge().resume(); else stop(); return; }
    answer.current?.(yes); answer.current = null;
  };
  const stop = () => {
    stopped.current = true;
    bridge().cancel();
    setAsk(null);
    answer.current?.(false); answer.current = null;
  };

  const loop = useCallback(async (message, jb) => {
    const history = [];
    const flags = {};
    const trail = [];
    let url = "";
    setSaveable(null);
    let msg = message, last = "", same = 0, result = null, error = "", start = false;
    try {
      for (let turn = 1; turn <= MAX_TURNS && !stopped.current; turn++) {
        const screen = await bridge().observe();
        url = screen.url || url;
        const { data } = await api.post("/desktop/agent", { session_id: sessionId(), message: msg, job_id: jb?.id || null, screen, history, flags });
        msg = "";
        if (stopped.current) break;
        if (data.done) { push("assistant", data.say, { learned: data.learned }); result = data.status; start = !!data.start; break; }
        if (data.feedback) { history.push(`${turn}. ${data.feedback}`); continue; }
        const a = data.action;
        const sig = JSON.stringify([a.kind || a.action, a.index, a.secret ? "" : a.value, a.x, a.y, screen.url]);
        same = sig === last ? same + 1 : 0;
        last = sig;
        if (same >= (screen.shot ? 3 : 2)) { error = "I got stuck on this screen. Check the EMR, or tell me what to do next."; result = "needs_attention"; break; }
        push("step", data.say);
        if (jb) report(jb.id, { level: "step", msg: data.say, step: turn });
        let res = await bridge().act(a);
        // A published skill runs without asking; supervised runs, improvised runs and typed commands ask before Save and Sign.
        if (res.confirm && !res.ask && jb && jb.guided && !jb.supervised) res = await bridge().act({ ...a, confirmed: true });
        if (res.confirm) {
          if (!(await confirm(res.ask || `Press “${res.confirm}” in your EMR?`))) { if (!stopped.current) { error = res.ask ? "Stopped. Nothing more was done." : `Stopped before pressing “${res.confirm}”. Nothing was pressed.`; result = "cancelled"; } break; }
          res = await bridge().act({ ...a, confirmed: true });
        }
        (res.flags || []).forEach((f) => { flags[f] = true; });
        if (["click", "click_at"].includes(a.action) && res.msg && !res.fatal) {
          // Every click is checked; the worker sees the result of the check.
          const what = a.name ? `“${a.name}”` : "the control";
          if (!res.ok) push("info", `Check failed: ${res.msg.replace(/^FAILED, /, "")}. Correcting.`);
          else if (/NOTHING changed|did NOT change/.test(res.msg)) push("info", `Clicked ${what}, but the screen didn't change. Looking again.`);
          else push("ok", `Confirmed: clicked ${what}`);
        }
        if (res.verified) { push("ok", res.msg); result = "verified"; break; }
        if (res.fatal) { error = res.msg; result = res.fatal; break; }
        // Saved EMR logins are typed by the app and never kept in the chat, the history or a saved skill.
        if (res.ok) trail.push(a.secret ? { action: "login", say: data.say } : { action: a.action, name: a.name, value: a.value, raw: a.raw, x: res.x, y: res.y, size: screen.size, page: screen.title, say: data.say });
        history.push(`${turn}. ${a.kind || a.action} ${a.secret ? "" : a.name || a.value || ""} -> ${res.msg}`);
      }
      if (!result) { result = stopped.current ? "cancelled" : "needs_attention"; error = stopped.current ? "Stopped." : "I ran out of steps. Check the EMR before trying again."; }
    } catch (e) { result = "failed"; error = errMsg(e); }
    if (error) push(result === "cancelled" ? "info" : "error", error);
    if (trail.length >= 2 && (result === "verified" || (!jb && result === "done"))) setSaveable({ steps: trail, url });
    if (jb) {
      await sending.current;
      const status = ["verified", "needs_attention", "failed", "cancelled"].includes(result) ? result : "needs_attention";
      await api.post(`/desktop/jobs/${jb.id}/finish`, { status, error: status === "verified" ? "" : error }).catch(() => {});
      if (status === "verified") push("ok", `${jb.client.first_name} ${jb.client.last_name}: entered, signed and verified`);
    }
    return start;
  }, [api, push, report, confirm]);

  const run = useCallback(async (fn) => {
    if (working.current) return;
    working.current = true; stopped.current = false;
    let again = false;
    try { again = await fn(); } finally { working.current = false; current.current = null; setBusy(false); setJob(null); setAsk(null); }
    if (again) tickRef.current?.();
  }, [setAsk]);

  const tick = useCallback(() => run(async () => {
    const { data } = await api.post("/desktop/claim").catch(() => ({ data: {} }));
    const q = await api.get("/jobs").catch(() => null);
    setWaiting(q ? q.data.jobs.filter((x) => x.status === "queued").length : 0);
    const jb = data.job;
    if (!jb) return false;
    current.current = jb.id;
    bridge().workspace(true);
    setJob(jb); setBusy(true);
    const who = `${jb.client.first_name} ${jb.client.last_name}`;
    push("info", jb.supervised ? `Supervised run for ${who}: I'll ask before every Save and Sign` : `Entering the note for ${who}`);
    if (jb.mode === "agent") { await loop("", jb); return true; }
    const res = await bridge().run(jb);
    await sending.current;
    await api.post(`/desktop/jobs/${jb.id}/finish`, { status: res.status, error: res.error || "" });
    if (res.status === "verified") push("ok", `${who}: entered, signed and verified`);
    return true;
  }).catch((e) => push("error", errMsg(e))), [api, loop, push, run]);
  tickRef.current = tick;
  useEffect(() => { tick(); const t = setInterval(tick, 4000); return () => clearInterval(t); }, [tick]);

  const build = async (payload) => {
    const { data } = await api.post("/desktop/skills/build?bg=true", payload);
    for (let i = 0; i < 150; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      const b = (await api.get(`/desktop/skills/build/${data.build_id}`)).data;
      if (b.status === "done") return b.result;
      if (b.status === "failed") throw new Error(b.error);
    }
    throw new Error("This is taking too long. Check Skills in a few minutes; if the draft isn't there, record it again.");
  };
  const built = (data, how) => push("skill", `Saved a draft skill: ${data.name}`, { id: data.id, steps: data.steps, how });
  const saveRun = async () => {
    const run = saveable;
    setSaveable(null); setBusy(true);
    try { built(await build({ source: "chat", steps: run.steps, url: run.url }), "from this run"); }
    catch (e) { push("error", errMsg(e)); setSaveable(run); } finally { setBusy(false); }
  };
  const watch = async () => {
    if (working.current) return;
    working.current = true;
    explain.current = [];
    try { await bridge().watch(true); setWatching({ count: 0 }); setSaveable(null); push("info", "Watching. Do the task in your EMR; type here to explain a step. Press Stop when you're done."); }
    catch (e) { working.current = false; push("error", errMsg(e)); }
  };
  const stopWatch = async () => {
    setWatching(null); setBusy(true);
    try {
      const { events, url } = await bridge().watch(false);
      push("info", "Turning your recording into a skill. This can take a minute.");
      built(await build({ source: "watch", events, explain: explain.current, url }), "from watching you");
    } catch (e) { push("error", errMsg(e)); } finally { working.current = false; setBusy(false); }
  };

  const send = (text) => {
    const q = text.trim();
    if (q && watching) { explain.current.push({ t: Date.now(), text: q }); push("worker", q); return true; }
    if (!q || working.current) return false;
    push("worker", q);
    setBusy(true);
    run(() => loop(q, null));
    return true;
  };
  const test = async () => { try { await api.post("/desktop/test"); tick(); } catch (e) { push("error", errMsg(e)); } };

  const update = async () => {
    try {
      const r = await bridge().update();
      const text = { restarting: `Restarting to install version ${r.version}…`, downloading: `Version ${r.version} is downloading. Choose Check for updates again in a minute to install it.`,
        current: `You have the latest version (${r.version}).`, busy: "An update is ready. Finish the current note first, then check again.",
        manual: "Automatic updates work in the installed Windows app. On Mac, download the new version from notabh.com/desktop.", failed: {
          "no-address": `This installed copy (${r.version}) was built without an update address, so it can't update itself. Download and install the newest build once; after that it updates on its own.`,
          "not-found": `No update files were found (you have ${r.version}). Either the latest GitHub build didn't finish, or the GitHub repo is private. Check that the newest run is green and the repo is public.`,
          offline: "Couldn't reach the update server. Check your internet connection and try again.",
        }[r.reason] || `Couldn't check for updates (you have ${r.version}).${r.detail ? ` Details: ${r.detail}` : ""}` }[r.state];
      push(r.state === "failed" ? "error" : "info", text);
    } catch (e) { push("error", errMsg(e)); }
  };

  return { update, items, busy, job, waiting, ask, reply, stop, send, test, watching, watch, stopWatch, saveable, saveRun };
}
