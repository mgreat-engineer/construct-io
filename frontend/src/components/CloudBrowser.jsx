import { useCallback, useEffect, useRef, useState } from "react";
import { RotateCw, ArrowLeft, Lock, Keyboard } from "lucide-react";
import { toast } from "sonner";
import { useApi, errMsg } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useMe } from "@/lib/me";

const W = 1280, H = 800;
const SPECIAL = ["Enter", "Tab", "Backspace", "Escape", "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"];

export const CloudBrowser = ({ compact, className, onFrameMeta }) => {
  const api = useApi();
  const [src, setSrc] = useState(null);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [focused, setFocused] = useState(false);
  const inputRef = useRef(null);
  const buf = useRef("");
  const timer = useRef(null);
  const alive = useRef(true);
  const { me } = useMe();
  const [sites, setSites] = useState([]);
  useEffect(() => {
    const own = (me?.agencies || []).map((a) => ({ name: a.emr_name || a.emr_key, url: a.emr_login_url }));
    const add = (extra) => setSites([...own, ...extra].filter((x, i, all) => x.url && all.findIndex((y) => y.url === x.url) === i));
    if (me?.role === "admin") api.get("/emrs").then((r) => add([{ name: "notaBH Demo EMR", url: "http://localhost:8001/api/demo-emr/login" }, ...r.data])).catch(() => add([]));
    else add([]);
  }, [me]); // eslint-disable-line
  const go = (u) => u && api.post("/browser/open", { url: u }).catch((e) => toast.error(errMsg(e)));

  const loop = useCallback(async () => {
    if (!alive.current) return;
    try {
      const r = await api.get("/browser/frame", { responseType: "blob" });
      const u = URL.createObjectURL(r.data);
      setSrc((old) => { if (old) URL.revokeObjectURL(old); return u; });
      setUrl(r.headers["x-page-url"] || "");
      const b = r.headers["x-busy"] === "1";
      setBusy(b);
      onFrameMeta?.({ busy: b });
      setErr("");
    } catch (e) { setErr(errMsg(e)); }
    if (alive.current) setTimeout(loop, document.hidden ? 2500 : 700);
  }, [api]); // eslint-disable-line

  useEffect(() => {
    alive.current = true;
    api.post("/browser/open").catch((e) => setErr(errMsg(e))).finally(loop);
    return () => { alive.current = false; };
  }, []); // eslint-disable-line

  const flush = () => {
    const t = buf.current;
    buf.current = "";
    if (t) api.post("/browser/type", { text: t }).catch(() => {});
  };
  const click = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    flush();
    api.post("/browser/click", { x: ((e.clientX - r.left) / r.width) * W, y: ((e.clientY - r.top) / r.height) * H }).catch((x) => toast.error(errMsg(x)));
    inputRef.current?.focus();
  };
  const keyDown = (e) => {
    if (SPECIAL.includes(e.key)) {
      e.preventDefault();
      flush();
      api.post("/browser/key", { key: e.key }).catch(() => {});
    } else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey) {
      e.preventDefault();
      buf.current += e.key;
      clearTimeout(timer.current);
      timer.current = setTimeout(flush, 180);
    }
  };
  const paste = (e) => {
    e.preventDefault();
    const t = e.clipboardData.getData("text");
    if (t) api.post("/browser/type", { text: t });
  };

  return (
    <div className={cn("rounded-2xl border bg-card overflow-hidden flex flex-col", className)} data-testid="cloud-browser">
      <div className="flex items-center gap-2 px-3 h-11 border-b bg-secondary/50">
        <button className="p-1.5 rounded-md hover:bg-secondary" onClick={() => api.post("/browser/nav/back")} data-testid="browser-back-btn"><ArrowLeft className="h-4 w-4" /></button>
        <button className="p-1.5 rounded-md hover:bg-secondary" onClick={() => api.post("/browser/nav/reload")} data-testid="browser-reload-btn"><RotateCw className="h-4 w-4" /></button>
        <div className="flex-1 flex items-center gap-2 rounded-lg bg-card border px-3 h-8 text-xs text-muted-foreground truncate" data-testid="browser-url">
          <Lock className="h-3 w-3 shrink-0" /><span className="truncate">{url || "Opening…"}</span>
        </div>
        {sites.length > 1 && (
          <select className="h-8 rounded-lg border bg-card px-2 text-xs max-w-[150px]" value="" onChange={(e) => go(e.target.value)} disabled={busy} data-testid="browser-emr-select" aria-label="Open EMR">
            <option value="">Open EMR…</option>
            {sites.map((x) => <option key={x.url} value={x.url}>{x.name}</option>)}
          </select>
        )}
        {busy && <span className="flex items-center gap-1.5 text-xs text-primary" data-testid="browser-agent-active"><span className="h-2 w-2 rounded-full bg-primary animate-pulse" />Agent working</span>}
      </div>
      <div className="relative bg-slate-100 dark:bg-slate-900" style={{ aspectRatio: `${W}/${H}` }}>
        {src ? (
          <img src={src} alt="Cloud browser" draggable={false} onClick={click} data-testid="browser-frame"
            onWheel={(e) => api.post("/browser/scroll", { dy: e.deltaY })}
            className="absolute inset-0 w-full h-full object-contain cursor-pointer select-none" />
        ) : (
          <div className="absolute inset-0 grid place-items-center text-sm text-muted-foreground">{err || "Starting cloud browser…"}</div>
        )}
        <input ref={inputRef} onKeyDown={keyDown} onPaste={paste} onFocus={() => setFocused(true)} onBlur={() => { flush(); setFocused(false); }}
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
