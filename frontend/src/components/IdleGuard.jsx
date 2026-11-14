import { useEffect } from "react";
import { useClerk } from "@clerk/react";
import { toast } from "sonner";
import { useApi } from "@/lib/api";
import { useMe } from "@/lib/me";

const KEY = "notabh_last_active";

export const ClearIdle = () => { useEffect(() => { localStorage.removeItem(KEY); }, []); return null; };

export const IdleGuard = () => {
  const { me } = useMe();
  const { signOut } = useClerk();
  const api = useApi();
  const minutes = me?.idle_minutes || 15;
  useEffect(() => {
    const ms = minutes * 60000;
    let warned = false;
    const out = async () => {
      localStorage.removeItem(KEY);
      await api.post("/me/idle-signout").catch(() => {});
      signOut();
    };
    const last = Number(localStorage.getItem(KEY));
    if (last && Date.now() - last >= ms) { out(); return undefined; }
    let stamp = 0;
    const mark = () => {
      const n = Date.now();
      if (n - stamp < 5000) return;
      stamp = n;
      localStorage.setItem(KEY, String(n));
      if (warned) { warned = false; toast.dismiss("idle"); }
    };
    mark();
    const t = setInterval(() => {
      const idle = Date.now() - Number(localStorage.getItem(KEY) || stamp);
      if (idle >= ms) out();
      else if (idle >= ms - 60000 && !warned) { warned = true; toast.warning("Signing out in 1 minute to protect client data. Move or tap to stay signed in.", { id: "idle", duration: 60000 }); }
    }, 10000);
    const evs = ["mousemove", "keydown", "click", "touchstart", "scroll"];
    evs.forEach((e) => window.addEventListener(e, mark, { passive: true }));
    return () => { clearInterval(t); evs.forEach((e) => window.removeEventListener(e, mark)); };
  }, [minutes, api, signOut]);
  return null;
};
