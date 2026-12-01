import { Link } from "react-router-dom";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/react";
import { toast } from "sonner";
import { Mic, Square, Sparkles, ChevronLeft, ChevronRight, MapPin, History, Check, Copy, Download, Send, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { StatusBadge } from "@/components/StatusBadge";
import { API, useApi, errMsg, fmt12, fmtDate } from "@/lib/api";
import { useMe } from "@/lib/me";
import { LimitWarning } from "@/components/UsageMeter";
import { cn } from "@/lib/utils";

const WAIT = {
  queued: "Waiting. Open the Workspace in the notaBH desktop app and it will be entered in your EMR.",
  no_skill: "Waiting. Submission for this EMR is not set up yet. Your administrator has been told.",
  not_connected: "Waiting. Save this agency's EMR login under Settings, Agencies, then press Send to EMR.",
};

export const useRecorder = (onText) => {
  const api = useApi();
  const [rec, setRec] = useState(false);
  const [busy, setBusy] = useState(false);
  const mr = useRef(null);
  const start = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const m = new MediaRecorder(stream);
      m.ondataavailable = (e) => chunks.push(e.data);
      m.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setBusy(true);
        const fd = new FormData();
        fd.append("file", new Blob(chunks, { type: "audio/webm" }), "speech.webm");
        try { const { data } = await api.post("/ai/transcribe", fd); if (data.text) onText(data.text.trim()); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      };
      m.start();
      mr.current = m;
      setRec(true);
    } catch { toast.error("Microphone not available"); }
  };
  const stop = () => { mr.current?.stop(); setRec(false); };
  return { rec, busy, start, stop };
};

export const MicButton = ({ onText, testId = "mic-btn" }) => {
  const { rec, busy, start, stop } = useRecorder(onText);
  return (
    <button type="button" onClick={rec ? stop : start} disabled={busy} data-testid={testId}
      className={cn("h-10 w-10 rounded-full grid place-items-center border transition-colors shrink-0", rec ? "bg-rose-500 text-white border-rose-500 animate-pulse" : "hover:bg-secondary")}
      aria-label={rec ? "Stop recording" : "Speak"}>
      {busy ? <span className="h-3 w-3 rounded-full border-2 border-primary border-t-transparent animate-spin" /> : rec ? <Square className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
    </button>
  );
};

export const NoteComposer = ({ noteId, onOpenSession, onChanged }) => {
  const api = useApi();
  const { getToken } = useAuth();
  const { me, reload } = useMe();
  const [n, setN] = useState(null);
  const [f, setF] = useState(null);
  const [saved, setSaved] = useState("");
  const [gen, setGen] = useState(false);
  const [editAddr, setEditAddr] = useState(false);
  const [versions, setVersions] = useState(false);
  const [log, setLog] = useState([]);
  const last = useRef(null);
  const genRef = useRef(false);

  const load = useCallback(async () => {
    const { data } = await api.get(`/notes/${noteId}`);
    setN(data);
    const ff = { chips: data.chips || [], input_text: data.input_text || "", address: data.address || "", text: data.text || "" };
    setF(ff);
    last.current = ff;
    return data;
  }, [api, noteId]);
  useEffect(() => { setN(null); load(); }, [load]);

  useEffect(() => {
    if (!f || !n || n.status === "approved" || genRef.current) return;
    const diff = Object.fromEntries(Object.entries(f).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(last.current[k])));
    if (!Object.keys(diff).length) return;
    setSaved("Saving…");
    const t = setTimeout(async () => {
      try { await api.patch(`/notes/${noteId}`, diff); last.current = { ...last.current, ...diff }; setSaved("Saved"); onChanged?.(); }
      catch (e) { setSaved(""); toast.error(errMsg(e)); }
    }, 700);
    return () => clearTimeout(t);
  }, [f]); // eslint-disable-line

  const toggleChip = (c) => setF((x) => ({ ...x, chips: x.chips.includes(c) ? x.chips.filter((y) => y !== c) : [...x.chips, c] }));

  const [checking, setChecking] = useState(false);
  const generate = async () => {
    if (!f.chips.length && !f.input_text.trim()) return toast.error("Tap an activity or add a few words");
    await api.patch(`/notes/${noteId}`, { chips: f.chips, input_text: f.input_text, address: f.address });
    last.current = { ...last.current, chips: f.chips, input_text: f.input_text, address: f.address };
    genRef.current = true;
    setGen(true);
    setF((x) => ({ ...x, text: "" }));
    const final = (msg) => Object.assign(new Error(msg), { final: true });
    const write = async () => {
      const res = await fetch(`${API}/notes/${noteId}/generate`, { method: "POST", headers: { Authorization: `Bearer ${await getToken()}` } });
      if (!res.ok) {
        const msg = (await res.json().catch(() => ({}))).detail || "Writing failed";
        throw res.status < 500 ? final(msg) : new Error(msg);
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let b = "", full = "", finished = false;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        b += dec.decode(value, { stream: true });
        const parts = b.split("\n\n");
        b = parts.pop();
        for (const p of parts) {
          if (!p.startsWith("data: ")) continue;
          const d = JSON.parse(p.slice(6));
          if (d.t) { full += d.t; setF((x) => ({ ...x, text: full })); }
          if (d.retrying) { full = ""; setF((x) => ({ ...x, text: "" })); }
          if (d.checking) setChecking(true);
          if (d.replace) { full = d.replace; setF((x) => ({ ...x, text: full })); }
          if (d.error) throw final(d.error);
          if (d.done) finished = true;
        }
      }
      if (!finished) throw new Error("The connection dropped while writing. Try again.");
    };
    try {
      // A dropped connection is tried once more on its own before the worker is asked to do anything.
      try { await write(); } catch (e) { if (e.final) throw e; setChecking(false); setF((x) => ({ ...x, text: "" })); await write(); }
      await load();
      setSaved("Saved");
    } catch (e) { toast.error(e.message); await load().catch(() => {}); }
    finally { genRef.current = false; setGen(false); setChecking(false); reload().catch(() => {}); }
  };

  const approve = async () => {
    try {
      await api.patch(`/notes/${noteId}`, { text: f.text });
      await api.post(`/notes/${noteId}/approve`);
      toast.success(me.is_pro ? "Approved — sending to your EMR" : "Approved and signed");
      await load();
      onChanged?.();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const reopen = async () => { try { await api.post(`/notes/${noteId}/reopen`); await load(); onChanged?.(); } catch (e) { toast.error(errMsg(e)); } };
  const send = async () => { try { await api.post(`/notes/${noteId}/send`); await load(); } catch (e) { toast.error(errMsg(e)); } };
  const openVersions = async () => { setVersions(true); setLog((await api.get(`/notes/${noteId}/signing-log`)).data); };
  const download = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([f.text], { type: "text/plain" }));
    a.download = `${n.client.last_name}_${n.service_date}_${n.kind}.txt`;
    a.click();
  };

  if (!n || !f) return <div className="h-64 rounded-2xl border animate-pulse bg-card" data-testid="note-loading" />;
  const locked = n.status === "approved";
  const idx = n.siblings.findIndex((s) => s.id === n.session_id);
  const prev = idx > 0 ? n.siblings[idx - 1] : null;
  const next = idx >= 0 && idx < n.siblings.length - 1 ? n.siblings[idx + 1] : null;
  const isSummary = n.kind === "summary";

  return (
    <div className="space-y-6" data-testid="note-composer">
      <LimitWarning />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm text-muted-foreground">{n.client.first_name} {n.client.last_name}</p>
          <p className="text-lg font-semibold tracking-tight" data-testid="note-heading">
            {isSummary ? `Monthly summary · ${fmtDate(`${n.month}-01`, { month: "long", year: "numeric" })}` : `${fmtDate(n.service_date, { weekday: "short", month: "short", day: "numeric" })} · ${fmt12(n.start)}–${fmt12(n.end)}`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge status={n.status} testId="note-status-badge" />
          {n.entry_status && n.entry_status !== "ready" && <StatusBadge status={n.entry_status} testId="note-entry-status-badge" />}
          {!isSummary && (
            <>
              <Button size="icon" variant="outline" disabled={!prev} onClick={() => onOpenSession(prev.id)} data-testid="note-prev-btn"><ChevronLeft className="h-4 w-4" /></Button>
              <Button size="icon" variant="outline" disabled={!next} onClick={() => onOpenSession(next.id)} data-testid="note-next-btn"><ChevronRight className="h-4 w-4" /></Button>
            </>
          )}
        </div>
      </div>

      {!locked && (
        <div className="rounded-2xl border bg-card p-5 space-y-4">
          <p className="font-medium">{isSummary ? "Anything to highlight this month?" : "What did you work on with this client today?"}</p>
          <div className="flex flex-wrap gap-2" data-testid="note-chips">
            {n.client.chips.map((c) => (
              <button key={c} onClick={() => toggleChip(c)} data-testid={`chip-${c.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`}
                className={cn("rounded-full px-3 py-1.5 text-xs font-medium border transition-colors",
                  f.chips.includes(c) ? "bg-primary text-white border-primary" : "bg-accent text-accent-foreground border-indigo-100 dark:border-indigo-900 hover:bg-indigo-100 dark:hover:bg-indigo-900/60")}>
                {c}
              </button>
            ))}
          </div>
          <div className="flex items-start gap-2">
            <Textarea rows={2} placeholder="A few words, or speak" value={f.input_text} data-testid="note-input-text"
              onChange={(e) => setF({ ...f, input_text: e.target.value })} className="resize-none" />
            <MicButton onText={(t) => setF((x) => ({ ...x, input_text: `${x.input_text}${x.input_text ? " " : ""}${t}` }))} testId="note-mic-btn" />
          </div>
          {!isSummary && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <MapPin className="h-4 w-4 shrink-0" />
              {editAddr ? <Input autoFocus value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} onBlur={() => setEditAddr(false)} data-testid="note-address-input" className="h-8" />
                : <><span className="truncate" data-testid="note-address">{f.address || "Community"}</span><button className="text-primary text-xs" onClick={() => setEditAddr(true)} data-testid="note-address-change-btn">Change</button></>}
            </div>
          )}
          <div className="flex items-center justify-between">
            <span className="text-xs text-muted-foreground" data-testid="note-autosave-status">{saved}</span>
            <Button onClick={generate} disabled={gen} data-testid="note-generate-btn"><Sparkles className="h-4 w-4 mr-1.5" />{checking ? "Checking against your earlier notes…" : gen ? "Writing…" : f.text ? "Rewrite" : isSummary ? "Write summary" : "Write note"}</Button>
          </div>
        </div>
      )}

      <div className="rounded-2xl border bg-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <p className="font-medium flex items-center gap-2">{locked && <Lock className="h-4 w-4 text-muted-foreground" />}{isSummary ? "Summary" : "Note"}</p>
          <button className="text-xs text-muted-foreground flex items-center gap-1 hover:text-foreground" onClick={openVersions} data-testid="note-versions-btn"><History className="h-3.5 w-3.5" />{n.versions.length} {n.versions.length === 1 ? "version" : "versions"}</button>
        </div>
        <Textarea value={f.text} readOnly={locked || gen} rows={14} data-testid="note-text" placeholder="Your note appears here."
          onChange={(e) => setF({ ...f, text: e.target.value })} className="leading-relaxed text-[15px]" />
        {!locked && n.unique?.close && <p className="rounded-xl border border-amber-300 bg-amber-500/10 px-3 py-2 text-sm text-amber-800" data-testid="note-similar-warning">This note still reads close to one of your earlier notes after {n.unique.rewrites} rewrites. Edit it before approving.</p>}
        {!locked && n.unique?.rewrites > 0 && !n.unique.close && <p className="text-xs text-muted-foreground" data-testid="note-rewritten-line">Rewritten {n.unique.rewrites === 1 ? "once" : `${n.unique.rewrites} times`} so it doesn't read like an earlier note.</p>}
        {!locked && n.writing_taught === false && <p className="text-xs text-muted-foreground" data-testid="note-teach-reminder">Using the standard layout. <Link className="text-primary" to="/settings">Teach notaBH how {n.agency_name || "this agency"} wants notes written</Link>.</p>}
        {locked && WAIT[n.entry_status] && <p className="text-sm text-muted-foreground" data-testid="note-waiting-reason">{WAIT[n.entry_status]}</p>}
        {["failed", "needs_attention"].includes(n.entry_status) && <p className="text-sm text-rose-600" data-testid="note-entry-message">{n.entry_message || n.job?.error || "The EMR screen did not match what was expected."}</p>}
        <div className="flex flex-wrap gap-2 justify-end">
          {!locked && <Button onClick={approve} disabled={!f.text.trim() || gen} data-testid="note-approve-btn"><Check className="h-4 w-4 mr-1.5" />Approve &amp; sign</Button>}
          {locked && (
            <>
              <Button variant="outline" onClick={() => { navigator.clipboard.writeText(f.text); toast.success("Copied"); }} data-testid="note-copy-btn"><Copy className="h-4 w-4 mr-1.5" />Copy</Button>
              <Button variant="outline" onClick={download} data-testid="note-download-btn"><Download className="h-4 w-4 mr-1.5" />Download</Button>
              {me.is_pro && ["no_skill", "not_connected", "failed", "needs_attention", "ready"].includes(n.entry_status) && (
                <Button variant="outline" onClick={send} data-testid="note-send-emr-btn"><Send className="h-4 w-4 mr-1.5" />Send to EMR</Button>
              )}
              {!["running", "entered", "signed", "verified"].includes(n.entry_status) && <Button variant="ghost" onClick={reopen} data-testid="note-reopen-btn">Reopen</Button>}
            </>
          )}
        </div>
      </div>

      <Dialog open={versions} onOpenChange={setVersions}>
        <DialogContent className="max-w-2xl max-h-[80vh] overflow-y-auto">
          <DialogHeader><DialogTitle>Versions</DialogTitle></DialogHeader>
          <div className="space-y-4" data-testid="note-versions-list">
            {[...n.versions].reverse().map((v) => (
              <div key={v.v} className="rounded-xl border p-3">
                <p className="text-xs text-muted-foreground mb-2">v{v.v} · {v.source === "ai" ? "notaBH" : "You"} · {new Date(v.at).toLocaleString()}{n.approved_version === v.v && " · approved"}</p>
                <p className="text-sm whitespace-pre-wrap line-clamp-6">{v.text}</p>
              </div>
            ))}
            {log.length > 0 && (
              <div>
                <p className="text-sm font-medium mb-2">Signing log</p>
                {log.map((l) => <p key={l.id} className="text-xs text-muted-foreground">{new Date(l.at).toLocaleString()} · v{l.version} · {l.detail}</p>)}
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
};
