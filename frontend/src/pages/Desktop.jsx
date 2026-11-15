import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Download, Play, X, Check, AlertCircle, Loader2, MonitorDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { BrowserAssistant } from "@/components/BrowserAssistant";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/lib/me";

const bridge = () => window.notabhDesktop;

export const DownloadButtons = ({ links }) => (
  <div className="flex flex-wrap gap-3" data-testid="desktop-downloads">
    {links.win && <a href={links.win} className="inline-flex items-center gap-2 rounded-xl bg-primary text-primary-foreground px-5 py-3 text-sm font-medium hover:opacity-95" data-testid="download-windows-btn"><Download className="h-4 w-4" />Download for Windows</a>}
    {links.mac && <a href={links.mac} className="inline-flex items-center gap-2 rounded-xl border px-5 py-3 text-sm font-medium hover:bg-secondary" data-testid="download-mac-btn"><Download className="h-4 w-4" />Download for Mac</a>}
  </div>
);

const GetDesktop = () => {
  const api = useApi();
  const { me } = useMe();
  const [links, setLinks] = useState({ win: "", mac: "" });
  useEffect(() => { api.get("/desktop/downloads").then((r) => setLinks(r.data)).catch(() => {}); }, [api]);
  const save = async () => { try { await api.put("/desktop/downloads", links); toast.success("Saved"); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <div className="max-w-xl mx-auto px-6 py-16 space-y-6" data-testid="desktop-get-page">
      <MonitorDown className="h-8 w-8 text-primary" />
      <h1 className="text-3xl font-semibold tracking-tight">notaBH Desktop</h1>
      <p className="text-sm text-muted-foreground">Write and approve notes anywhere. To send them to your EMR, open notaBH Desktop on your Windows or Mac computer and sign in. It enters each note in your EMR on your own computer while you watch.</p>
      {links.win || links.mac ? <DownloadButtons links={links} /> : <p className="text-sm" data-testid="desktop-not-ready">The download isn't published yet.</p>}
      {me?.role === "admin" && (
        <div className="rounded-2xl border p-4 space-y-3" data-testid="desktop-admin-links">
          <p className="text-sm font-medium">Download addresses (admin)</p>
          <Input placeholder="https://… Windows installer (.exe)" value={links.win} onChange={(e) => setLinks({ ...links, win: e.target.value })} data-testid="desktop-win-url-input" />
          <Input placeholder="https://… Mac installer (.dmg)" value={links.mac} onChange={(e) => setLinks({ ...links, mac: e.target.value })} data-testid="desktop-mac-url-input" />
          <Button size="sm" onClick={save} data-testid="desktop-links-save-btn">Save</Button>
        </div>
      )}
    </div>
  );
};

const ICON = { ok: <Check className="h-3.5 w-3.5 text-emerald-600" />, error: <AlertCircle className="h-3.5 w-3.5 text-rose-600" />, wait: <AlertCircle className="h-3.5 w-3.5 text-amber-600" /> };

const Runner = () => {
  const api = useApi();
  const { me } = useMe();
  const [job, setJob] = useState(null);
  const [log, setLog] = useState([]);
  const [waiting, setWaiting] = useState(0);
  const [needsYou, setNeedsYou] = useState("");
  const [last, setLast] = useState(null);
  const busy = useRef(false);
  const current = useRef(null);
  const sending = useRef(Promise.resolve());

  useEffect(() => bridge().onEvent((ev) => {
    if (!current.current || ev.id !== current.current) return;
    if (ev.msg) setLog((l) => [...l, ev]);
    if (ev.level === "wait") setNeedsYou(ev.msg);
    sending.current = sending.current.then(() => api.post(`/desktop/jobs/${ev.id}/event`, { level: ev.level || "step", msg: ev.msg || "", step: ev.step ?? null, mark: ev.mark || null })
      .then((r) => { if (r.data.cancel) bridge().cancel(); }).catch(() => {}));
  }), [api]);

  const tick = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const { data } = await api.post("/desktop/claim");
      const q = await api.get("/jobs").catch(() => null);
      setWaiting(q ? q.data.jobs.filter((x) => x.status === "queued").length : 0);
      if (data.job) {
        current.current = data.job.id;
        setJob(data.job); setLog([]); setLast(null); setNeedsYou("");
        const res = await bridge().run(data.job);
        await sending.current;
        await api.post(`/desktop/jobs/${data.job.id}/finish`, { status: res.status, error: res.error || "" });
        setLast({ ...res, who: `${data.job.client.first_name} ${data.job.client.last_name}` });
        current.current = null;
        setJob(null); setNeedsYou("");
      }
    } catch (e) { if (current.current) { toast.error(errMsg(e)); current.current = null; setJob(null); } } finally { busy.current = false; }
  }, [api]);
  useEffect(() => { tick(); const t = setInterval(tick, 4000); return () => clearInterval(t); }, [tick]);

  const test = async () => { try { await api.post("/desktop/test"); toast.success("Test note queued"); tick(); } catch (e) { toast.error(errMsg(e)); } };
  const go = () => { setNeedsYou(""); bridge().resume(); };
  const agencies = (me?.agencies || []).filter((a) => a.emr_login_url?.startsWith("https://"));

  return (
    <div className="h-screen flex flex-col p-4 gap-3" data-testid="desktop-runner">
      <div className="flex items-center justify-between">
        <p className="text-lg font-semibold tracking-tight">notaBH<span className="text-primary">.</span> <span className="text-xs font-normal text-muted-foreground">Desktop</span></p>
        <span className="text-xs text-muted-foreground" data-testid="desktop-waiting">{waiting} waiting</span>
      </div>
      <div className="rounded-2xl border p-3 space-y-2">
        <div className="flex items-center gap-2 text-sm font-medium" data-testid="desktop-status">
          {job ? <><Loader2 className="h-4 w-4 animate-spin text-primary" />Entering note for {job.client.first_name} {job.client.last_name}</> : "Ready. Approved notes are entered here automatically."}
        </div>
        {needsYou && <div className="rounded-xl bg-amber-500/10 border border-amber-300 p-2 text-xs space-y-2" data-testid="desktop-needs-you"><p>{needsYou}</p><Button size="sm" onClick={go} data-testid="desktop-continue-btn">Continue</Button></div>}
        {log.length > 0 && (
          <div className="max-h-44 overflow-y-auto space-y-1" data-testid="desktop-log">
            {log.map((l, i) => <p key={i} className="text-xs flex items-start gap-1.5"><span className="mt-0.5 shrink-0 w-3.5">{ICON[l.level] || null}</span><span className={l.level === "info" ? "text-muted-foreground" : ""}>{l.msg}</span></p>)}
          </div>
        )}
        {last && <p className={`text-xs ${last.status === "verified" ? "text-emerald-700" : "text-rose-600"}`} data-testid="desktop-last-result">{last.who}: {last.status === "verified" ? "entered, signed and verified" : last.error || last.status}</p>}
        <div className="flex flex-wrap gap-2">
          {job ? <Button size="sm" variant="outline" onClick={() => bridge().cancel()} data-testid="desktop-cancel-btn"><X className="h-4 w-4 mr-1" />Stop</Button>
            : <Button size="sm" variant="outline" onClick={test} data-testid="desktop-test-btn"><Play className="h-4 w-4 mr-1" />Run a test note on the Demo EMR</Button>}
          {!job && agencies.map((a) => <Button key={a.id} size="sm" variant="ghost" onClick={() => bridge().openEmr(a.emr_login_url)} data-testid={`desktop-open-emr-${a.id}`}>Open {a.emr_name || a.name}</Button>)}
        </div>
      </div>
      <div className="flex-1 min-h-0 rounded-2xl border p-3"><BrowserAssistant /></div>
    </div>
  );
};

export default function Desktop() {
  return bridge() ? <Runner /> : <GetDesktop />;
}
