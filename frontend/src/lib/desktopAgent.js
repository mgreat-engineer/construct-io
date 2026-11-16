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
  const [ask, setAsk] = useState(null);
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
    if (ev.id !== "agent" && ev.id !== current.current) return;
    if (ev.level === "wait") setAsk({ kind: "wait", text: ev.msg });
    else if (ev.msg) push(ev.level || "step", ev.msg);
    if (ev.id !== "agent") report(ev.id, { level: ev.level || "step", msg: ev.msg || "", step: ev.step ?? null, mark: ev.mark || null });
  }), [push, report]);

  useEffect(() => {
    const t = setInterval(() => { if (current.current) report(current.current, { level: "beat", msg: "" }); }, 30000);
    return () => clearInterval(t);
  }, [report]);

  const confirm = (text) => new Promise((res) => { answer.current = res; setAsk({ kind: "confirm", text }); });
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
    let msg = message, last = "", same = 0, result = null, error = "", start = false;
    try {
      for (let turn = 1; turn <= MAX_TURNS && !stopped.current; turn++) {
        const screen = await bridge().observe();
        const { data } = await api.post("/desktop/agent", { session_id: sessionId(), message: msg, job_id: jb?.id || null, screen, history, flags });
        msg = "";
        if (stopped.current) break;
        if (data.done) { push("assistant", data.say, { learned: data.learned }); result = data.status; start = !!data.start; break; }
        if (data.feedback) { history.push(`${turn}. ${data.feedback}`); continue; }
        const a = data.action;
        const sig = JSON.stringify([a.action, a.index, a.value, a.x, a.y, screen.url]);
        same = sig === last ? same + 1 : 0;
        last = sig;
        if (same >= (screen.shot ? 3 : 2)) { error = "I got stuck on this screen. Check the EMR, or tell me what to do next."; result = "needs_attention"; break; }
        push("step", data.say);
        if (jb) report(jb.id, { level: "step", msg: data.say, step: turn });
        let res = await bridge().act(a);
        if (res.confirm) {
          if (!(await confirm(res.ask || `Press “${res.confirm}” in your EMR?`))) { if (!stopped.current) { error = res.ask ? "Stopped. Nothing more was done." : `Stopped before pressing “${res.confirm}”. Nothing was pressed.`; result = "cancelled"; } break; }
          res = await bridge().act({ ...a, confirmed: true });
        }
        (res.flags || []).forEach((f) => { flags[f] = true; });
        if (res.verified) { push("ok", res.msg); result = "verified"; break; }
        if (res.fatal) { error = res.msg; result = res.fatal; break; }
        history.push(`${turn}. ${a.action} ${a.name || a.value || ""} -> ${res.msg}`);
      }
      if (!result) { result = stopped.current ? "cancelled" : "needs_attention"; error = stopped.current ? "Stopped." : "I ran out of steps. Check the EMR before trying again."; }
    } catch (e) { result = "failed"; error = errMsg(e); }
    if (error) push(result === "cancelled" ? "info" : "error", error);
    if (jb) {
      await sending.current;
      const status = ["verified", "needs_attention", "failed", "cancelled"].includes(result) ? result : "needs_attention";
      await api.post(`/desktop/jobs/${jb.id}/finish`, { status, error: status === "verified" ? "" : error }).catch(() => {});
      if (status === "verified") push("ok", `${jb.client.first_name} ${jb.client.last_name}: entered, signed and verified`);
    }
    return start;
  }, [api, push, report]);

  const run = useCallback(async (fn) => {
    if (working.current) return;
    working.current = true; stopped.current = false;
    let again = false;
    try { again = await fn(); } finally { working.current = false; current.current = null; setBusy(false); setJob(null); setAsk(null); }
    if (again) tickRef.current?.();
  }, []);

  const tick = useCallback(() => run(async () => {
    const { data } = await api.post("/desktop/claim").catch(() => ({ data: {} }));
    const q = await api.get("/jobs").catch(() => null);
    setWaiting(q ? q.data.jobs.filter((x) => x.status === "queued").length : 0);
    const jb = data.job;
    if (!jb) return false;
    current.current = jb.id;
    setJob(jb); setBusy(true);
    const who = `${jb.client.first_name} ${jb.client.last_name}`;
    push("info", `Entering the note for ${who}`);
    if (jb.mode === "agent") { await loop("", jb); return true; }
    const res = await bridge().run(jb);
    await sending.current;
    await api.post(`/desktop/jobs/${jb.id}/finish`, { status: res.status, error: res.error || "" });
    if (res.status === "verified") push("ok", `${who}: entered, signed and verified`);
    return true;
  }).catch((e) => push("error", errMsg(e))), [api, loop, push, run]);
  tickRef.current = tick;
  useEffect(() => { tick(); const t = setInterval(tick, 4000); return () => clearInterval(t); }, [tick]);

  const send = (text) => {
    const q = text.trim();
    if (!q || working.current) return false;
    push("worker", q);
    setBusy(true);
    run(() => loop(q, null));
    return true;
  };
  const test = async () => { try { await api.post("/desktop/test"); tick(); } catch (e) { push("error", errMsg(e)); } };

  return { items, busy, job, waiting, ask, reply, stop, send, test };
}
