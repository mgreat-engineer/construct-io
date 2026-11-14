import { useEffect, useRef, useState } from "react";
import { RotateCw, ArrowLeft, Lock, Keyboard, LogIn } from "lucide-react";
import { toast } from "sonner";
import { useApi, errMsg } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useMe } from "@/lib/me";
import { useBrowserStream } from "@/lib/browserStream";

const W = 1280, H = 800;
const SPECIAL = ["Enter", "Tab", "Backspace", "Escape", "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"];

export const CloudBrowser = ({ compact, className, onFrameMeta, actions, fill }) => {
  const api = useApi();
  const canvasRef = useRef(null);
  const { meta, hasFrame, err, send } = useBrowserStream(canvasRef);
  const { url, busy, agency } = meta;
  const [focused, setFocused] = useState(false);
  const inputRef = useRef(null);
  const scrollBy = useRef(0);
  const scrollTimer = useRef(null);
  const { me } = useMe();
  const [extra, setExtra] = useState([]);
  useEffect(() => { if (me?.role === "admin") api.get("/emrs").then((r) => setExtra([{ name: "notaBH Demo EMR", url: "http://localhost:8001/api/demo-emr/login" }, ...r.data])).catch(() => {}); }, [me?.role]); // eslint-disable-line
  const agencies = me?.agencies || [];
  const go = (v) => {
    if (!v) return;
    const body = v.startsWith("url:") ? { url: v.slice(4) } : { agency_id: v };
    api.post("/browser/open", body).catch((e) => toast.error(errMsg(e)));
  };
  const signIn = async () => {
    setSigning(true);
    try { await api.post("/browser/login"); toast.success("Signed in with your saved EMR login"); } catch (e) { toast.error(errMsg(e)); } finally { setSigning(false); }
  };
  const [signing, setSigning] = useState(false);
  useEffect(() => { onFrameMeta?.({ busy }); }, [busy]); // eslint-disable-line

  const click = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const k = Math.min(r.width / W, r.height / H);
    const x = (e.clientX - r.left - (r.width - W * k) / 2) / k, y = (e.clientY - r.top - (r.height - H * k) / 2) / k;
    if (x < 0 || y < 0 || x > W || y > H) return;
    send({ t: "click", x, y });
    inputRef.current?.focus();
  };
  const keyDown = (e) => {
    if (SPECIAL.includes(e.key)) {
      e.preventDefault();
      send({ t: "key", key: e.key });
    } else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey) {
      e.preventDefault();
      send({ t: "type", text: e.key });
    }
  };
  const paste = (e) => {
    e.preventDefault();
    const t = e.clipboardData.getData("text");
    if (t) send({ t: "type", text: t });
  };
  const wheel = (e) => {
    scrollBy.current += e.deltaY;
    if (scrollTimer.current) return;
    scrollTimer.current = setTimeout(() => { send({ t: "scroll", dy: scrollBy.current }); scrollBy.current = 0; scrollTimer.current = null; }, 50);
  };

  return (
    <div className={cn("rounded-2xl border bg-card overflow-hidden flex flex-col", className)} data-testid="cloud-browser">
      <div className="flex items-center gap-2 px-3 h-11 border-b bg-secondary/50">
        <button className="p-1.5 rounded-md hover:bg-secondary" onClick={() => send({ t: "back" })} data-testid="browser-back-btn"><ArrowLeft className="h-4 w-4" /></button>
        <button className="p-1.5 rounded-md hover:bg-secondary" onClick={() => send({ t: "reload" })} data-testid="browser-reload-btn"><RotateCw className="h-4 w-4" /></button>
        <div className="flex-1 flex items-center gap-2 rounded-lg bg-card border px-3 h-8 text-xs text-muted-foreground truncate" data-testid="browser-url">
          <Lock className="h-3 w-3 shrink-0" /><span className="truncate">{url || "Opening…"}</span>
        </div>
        {(agencies.length > 1 || extra.length > 0) && (
          <select className="h-8 rounded-lg border bg-card px-2 text-xs max-w-[170px]" value={agency} onChange={(e) => go(e.target.value)} disabled={busy} data-testid="browser-emr-select" aria-label="Agency EMR">
            {!agency && <option value="">Open EMR…</option>}
            {agencies.map((a) => <option key={a.id} value={a.id}>{a.name} · {a.emr_name || a.emr_key}</option>)}
            {extra.map((x) => <option key={x.url} value={`url:${x.url}`}>{x.name}</option>)}
          </select>
        )}
        {agencies.length > 0 && <button className="h-8 px-2.5 rounded-lg border bg-card text-xs flex items-center gap-1 hover:bg-secondary disabled:opacity-50" onClick={signIn} disabled={busy || signing} data-testid="browser-login-btn"><LogIn className="h-3.5 w-3.5" />{signing ? "Signing in…" : "Sign in"}</button>}
        {actions}
        {busy && <span className="flex items-center gap-1.5 text-xs text-primary" data-testid="browser-agent-active"><span className="h-2 w-2 rounded-full bg-primary animate-pulse" />Agent working</span>}
      </div>
      <div className={cn("relative bg-slate-100 dark:bg-slate-900", fill && "flex-1 min-h-0")} style={fill ? undefined : { aspectRatio: `${W}/${H}` }}>
        <canvas ref={canvasRef} width={W} height={H} onClick={click} onWheel={wheel} data-testid="browser-frame" data-live={hasFrame ? "1" : "0"}
          className={cn("absolute inset-0 w-full h-full object-contain cursor-pointer select-none", !hasFrame && "opacity-0")} />
        {(!hasFrame || err) && <div className={cn("absolute grid place-items-center text-sm text-muted-foreground", hasFrame ? "left-2 bottom-2 rounded-lg bg-card/90 border px-3 py-1.5" : "inset-0")} data-testid="browser-status-msg">{err || "Starting cloud browser…"}</div>}
        <input ref={inputRef} onKeyDown={keyDown} onPaste={paste} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
          className="absolute opacity-0 pointer-events-none h-0 w-0" aria-label="Browser keyboard" data-testid="browser-keyboard-input" />
      </div>
      {!compact && (
        <div className="px-3 py-2 text-[11px] text-muted-foreground flex items-center gap-1.5 border-t">
          <Keyboard className="h-3 w-3" />{focused ? "Typing goes to the browser" : "Click the page to take over"} · only your EMR addresses open here
        </div>
      )}
    </div>
  );
};
