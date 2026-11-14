import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { RotateCw, ArrowLeft, Lock, LogIn, MousePointerClick, ExternalLink } from "lucide-react";
import { useApi, errMsg } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useMe } from "@/lib/me";

const STATUS_MS = 3000;

// The worker's cloud browser: a live, directly interactive view hosted by Browserbase.
export const CloudBrowser = ({ compact, className, onFrameMeta, actions, fill }) => {
  const api = useApi();
  const { me } = useMe();
  const [live, setLive] = useState("");
  const [meta, setMeta] = useState({ url: "", busy: false, agency_id: "" });
  const [err, setErr] = useState("");
  const [signing, setSigning] = useState(false);
  const [extra, setExtra] = useState([]);
  const sid = useRef("");
  const opening = useRef(false);
  const retryAt = useRef(0);

  const open = useCallback(async (body) => {
    if (opening.current) return;
    opening.current = true;
    try {
      const { data } = await api.post("/browser/open", body);
      sid.current = data.sid;
      setLive(data.live_url);
      setMeta({ url: data.url, busy: data.busy, agency_id: data.agency_id || "" });
      setErr("");
    } catch (e) { setErr(errMsg(e)); retryAt.current = Date.now() + 45000; if (body) toast.error(errMsg(e)); } finally { opening.current = false; }
  }, [api]);

  useEffect(() => {
    let alive = true;
    open();
    const tick = async () => {
      if (!alive || document.hidden || opening.current) return;
      try {
        const { data } = await api.get("/browser/status");
        if (!alive) return;
        if (!data.open || data.sid !== sid.current) return Date.now() >= retryAt.current ? open() : undefined;
        if (data.live_url) setLive(data.live_url);
        setMeta({ url: data.url, busy: data.busy, agency_id: data.agency_id || "" });
      } catch { /* next tick retries */ }
    };
    const t = setInterval(tick, STATUS_MS);
    const seen = () => { if (!document.hidden) tick(); };
    document.addEventListener("visibilitychange", seen);
    return () => { alive = false; clearInterval(t); document.removeEventListener("visibilitychange", seen); };
  }, []); // eslint-disable-line
  useEffect(() => { onFrameMeta?.({ busy: meta.busy }); }, [meta.busy]); // eslint-disable-line
  useEffect(() => { if (me?.role === "admin") api.get("/emrs").then((r) => setExtra(r.data)).catch(() => {}); }, [me?.role]); // eslint-disable-line

  const agencies = me?.agencies || [];
  const go = (v) => v && open(v.startsWith("url:") ? { url: v.slice(4) } : { agency_id: v });
  const nav = (what) => api.post(`/browser/nav/${what}`).then((r) => setMeta((m) => ({ ...m, url: r.data.url }))).catch((e) => toast.error(errMsg(e)));
  const signIn = async () => {
    setSigning(true);
    try { await api.post("/browser/login"); toast.success("Signed in with your saved EMR login"); } catch (e) { toast.error(errMsg(e)); } finally { setSigning(false); }
  };

  return (
    <div className={cn("rounded-2xl border bg-card overflow-hidden flex flex-col", className)} data-testid="cloud-browser">
      <div className="flex items-center gap-2 px-3 py-2 border-b">
        <button className="h-8 w-8 grid place-items-center rounded-lg hover:bg-secondary" onClick={() => nav("back")} data-testid="browser-back-btn" aria-label="Back"><ArrowLeft className="h-4 w-4" /></button>
        <button className="h-8 w-8 grid place-items-center rounded-lg hover:bg-secondary" onClick={() => nav("reload")} data-testid="browser-reload-btn" aria-label="Reload"><RotateCw className="h-4 w-4" /></button>
        <div className="flex-1 min-w-0 h-8 rounded-lg border bg-background px-3 flex items-center gap-2 text-xs text-muted-foreground">
          <Lock className="h-3.5 w-3.5 shrink-0" /><span className="truncate" data-testid="browser-url">{meta.url || "Starting…"}</span>
        </div>
        {(agencies.length > 1 || extra.length > 0) && (
          <select className="h-8 rounded-lg border bg-card px-2 text-xs max-w-[170px]" value={meta.agency_id} onChange={(e) => go(e.target.value)} disabled={meta.busy} data-testid="browser-emr-select" aria-label="Agency EMR">
            {!meta.agency_id && <option value="">Open EMR…</option>}
            {agencies.map((a) => <option key={a.id} value={a.id}>{a.name} · {a.emr_name || a.emr_key}</option>)}
            {extra.map((x) => <option key={x.url} value={`url:${x.url}`}>{x.name}</option>)}
          </select>
        )}
        {agencies.length > 0 && <button className="h-8 px-2.5 rounded-lg border bg-card text-xs flex items-center gap-1 hover:bg-secondary disabled:opacity-50" onClick={signIn} disabled={meta.busy || signing} data-testid="browser-login-btn"><LogIn className="h-3.5 w-3.5" />{signing ? "Signing in…" : "Sign in"}</button>}
        {live && <button className="h-8 px-2.5 rounded-lg border bg-card text-xs flex items-center gap-1 hover:bg-secondary" onClick={() => window.open(live, "_blank")} data-testid="browser-new-window-btn" title="Open this same cloud browser in its own window"><ExternalLink className="h-3.5 w-3.5" />New window</button>}
        {actions}
        {meta.busy && <span className="flex items-center gap-1.5 text-xs text-primary shrink-0" data-testid="browser-agent-active"><span className="h-2 w-2 rounded-full bg-primary animate-pulse" />Agent working</span>}
      </div>
      <div className={cn("relative bg-slate-100 dark:bg-slate-900", fill && "flex-1 min-h-0")} style={fill ? undefined : { aspectRatio: "1280/800" }}>
        {live && <iframe title="Cloud browser" src={live} key={live} className="absolute inset-0 w-full h-full border-0" sandbox="allow-same-origin allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads allow-top-navigation-by-user-activation" allow="clipboard-read; clipboard-write" data-testid="browser-frame" />}
        {(!live || err) && <div className={cn("absolute grid place-items-center text-sm text-muted-foreground", live ? "left-2 bottom-2 rounded-lg bg-card/90 border px-3 py-1.5" : "inset-0")} data-testid="browser-status-msg">{err || "Starting cloud browser…"}</div>}
      </div>
      {!compact && <p className="px-3 py-1.5 border-t text-xs text-muted-foreground flex items-center gap-1.5"><MousePointerClick className="h-3.5 w-3.5" />Click, type and scroll right in the page · only your EMR addresses open here</p>}
    </div>
  );
};
