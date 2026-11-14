import { useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/react";
import { API, useApi, errMsg } from "@/lib/api";

const W = 1280, H = 800;
const WS_URL = `${API.replace(/^http/, "ws")}/browser/ws`;
const HTTP = { click: (m) => ["/browser/click", { x: m.x, y: m.y }], type: (m) => ["/browser/type", { text: m.text }], key: (m) => ["/browser/key", { key: m.key }],
  scroll: (m) => ["/browser/scroll", { dy: m.dy }], back: () => ["/browser/nav/back"], reload: () => ["/browser/nav/reload"] };
export const stream = { live: false };
export const JOBS_EVENT = "notabh:jobs";

// Live picture of the cloud browser over one WebSocket; input goes back over the same socket.
export function useBrowserStream(canvasRef) {
  const { getToken } = useAuth();
  const api = useApi();
  const [meta, setMeta] = useState({ url: "", busy: false, agency: "" });
  const [hasFrame, setHasFrame] = useState(false);
  const [err, setErr] = useState("");
  const sock = useRef(null);
  const polling = useRef(false);

  useEffect(() => {
    let alive = true, fails = 0, everOpen = false, timer = null, drawing = false, next = null;
    const draw = async (blob) => {
      next = blob;
      if (drawing) return;
      drawing = true;
      while (next && alive) {
        const b = next;
        next = null;
        try {
          const bmp = await createImageBitmap(b);
          const c = canvasRef.current;
          if (c) {
            if (c.width !== bmp.width || c.height !== bmp.height) { c.width = bmp.width; c.height = bmp.height; }
            c.getContext("2d").drawImage(bmp, 0, 0);
            setHasFrame(true);
            setErr("");
          }
          bmp.close();
        } catch { /* skip a bad frame */ }
      }
      drawing = false;
    };
    const size = () => {
      const c = canvasRef.current;
      if (!c || sock.current?.readyState !== 1) return;
      const r = c.getBoundingClientRect();
      const shown = Math.min(r.width, (r.height * W) / H) * (window.devicePixelRatio || 1);
      sock.current.send(JSON.stringify({ t: "resize", w: Math.round(Math.min(W, Math.max(320, shown))) }));
    };
    const poll = async () => {
      if (!alive) return;
      try {
        const r = await api.get("/browser/frame", { responseType: "blob" });
        draw(r.data);
        setMeta({ url: r.headers["x-page-url"] || "", busy: r.headers["x-busy"] === "1", agency: r.headers["x-agency"] || "" });
      } catch (e) { setErr(errMsg(e)); }
      timer = setTimeout(poll, document.hidden ? 5000 : 1000);
    };
    const connect = async () => {
      if (!alive) return;
      let token;
      try { token = await getToken(); } catch { token = null; }
      if (!alive) return;
      const ws = new WebSocket(WS_URL);
      ws.binaryType = "blob";
      sock.current = ws;
      ws.onopen = () => ws.send(JSON.stringify({ t: "auth", token }));
      ws.onmessage = (e) => {
        if (typeof e.data !== "string") { everOpen = true; fails = 0; stream.live = true; return draw(e.data); }
        const m = JSON.parse(e.data);
        if (m.t === "meta") { everOpen = true; fails = 0; stream.live = true; setMeta(m); size(); }
        else if (m.t === "jobs") window.dispatchEvent(new Event(JOBS_EVENT));
        else if (m.t === "error") setErr(m.msg);
      };
      ws.onclose = (e) => {
        stream.live = false;
        if (!alive) return;
        if (e.code === 4403) return setErr("The cloud browser is available on Pro");
        const moved = e.code === 4421;
        if (!moved) fails += 1;
        if (!everOpen && fails >= 5) {
          polling.current = true;
          api.post("/browser/open").catch((x) => setErr(errMsg(x))).finally(poll);
          return;
        }
        timer = setTimeout(connect, moved ? 40 : e.code === 4503 ? 5000 : Math.min(3000, 300 * fails));
      };
    };
    connect();
    let rt = null;
    const ro = new ResizeObserver(() => { clearTimeout(rt); rt = setTimeout(size, 250); });
    if (canvasRef.current) ro.observe(canvasRef.current);
    return () => { alive = false; stream.live = false; clearTimeout(timer); clearTimeout(rt); ro.disconnect(); sock.current?.close(); };
  }, []); // eslint-disable-line

  const send = (m) => {
    if (sock.current?.readyState === 1) return sock.current.send(JSON.stringify(m));
    if (polling.current && HTTP[m.t]) api.post(...HTTP[m.t](m)).catch(() => {});
  };
  return { meta, hasFrame, err, send };
}
