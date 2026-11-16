import { useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApi } from "@/lib/api";

const Marked = ({ src, shot, className }) => (
  <span className={`relative inline-block overflow-hidden rounded-lg border ${className}`}>
    <img src={src} alt="What was clicked" className="block w-full" />
    <span className="absolute h-6 w-6 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-rose-500 bg-rose-500/20" style={{ left: `${shot.x}%`, top: `${shot.y}%` }} />
  </span>
);

export const StepShot = ({ sid, shot, label }) => {
  const api = useApi();
  const [src, setSrc] = useState("");
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let url = "";
    api.get(`/desktop/skills/${sid}/shots/${shot.n}`, { responseType: "blob" }).then((r) => { url = URL.createObjectURL(r.data); setSrc(url); }).catch(() => {});
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [api, sid, shot.n]);
  if (!src) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="block transition-opacity hover:opacity-90" aria-label="Enlarge picture" data-testid={`step-shot-${shot.n}`}>
        <Marked src={src} shot={shot} className="w-40" />
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-3xl">
          <DialogHeader><DialogTitle className="text-base">{label || "What was clicked"}</DialogTitle></DialogHeader>
          <Marked src={src} shot={shot} className="w-full" />
        </DialogContent>
      </Dialog>
    </>
  );
};
