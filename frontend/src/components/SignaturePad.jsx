import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Eraser, Upload } from "lucide-react";

export const SignaturePad = ({ onChange }) => {
  const ref = useRef(null);
  const drawing = useRef(false);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    const c = ref.current;
    const ctx = c.getContext("2d");
    ctx.lineWidth = 2.4;
    ctx.lineCap = "round";
    ctx.strokeStyle = "#1A1D20";
  }, []);

  const pos = (e) => {
    const r = ref.current.getBoundingClientRect();
    return [((e.clientX - r.left) * ref.current.width) / r.width, ((e.clientY - r.top) * ref.current.height) / r.height];
  };
  const down = (e) => {
    drawing.current = true;
    const ctx = ref.current.getContext("2d");
    ctx.beginPath();
    ctx.moveTo(...pos(e));
    ref.current.setPointerCapture(e.pointerId);
  };
  const move = (e) => {
    if (!drawing.current) return;
    const ctx = ref.current.getContext("2d");
    ctx.lineTo(...pos(e));
    ctx.stroke();
  };
  const up = () => {
    if (!drawing.current) return;
    drawing.current = false;
    setDirty(true);
    onChange(ref.current.toDataURL("image/png"));
  };
  const clear = () => {
    ref.current.getContext("2d").clearRect(0, 0, ref.current.width, ref.current.height);
    setDirty(false);
    onChange(null);
  };
  const upload = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const img = new Image();
    img.onload = () => {
      const c = ref.current;
      const ctx = c.getContext("2d");
      ctx.clearRect(0, 0, c.width, c.height);
      const s = Math.min(c.width / img.width, c.height / img.height);
      ctx.drawImage(img, (c.width - img.width * s) / 2, (c.height - img.height * s) / 2, img.width * s, img.height * s);
      setDirty(true);
      onChange(c.toDataURL("image/png"));
    };
    img.src = URL.createObjectURL(f);
  };

  return (
    <div className="space-y-3">
      <canvas
        ref={ref} width={600} height={200} data-testid="signature-canvas"
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerLeave={up}
        className="w-full h-40 rounded-xl border border-dashed border-slate-300 dark:border-slate-600 bg-white touch-none cursor-crosshair"
      />
      <div className="flex gap-2">
        <Button type="button" variant="outline" size="sm" onClick={clear} disabled={!dirty} data-testid="signature-clear-btn"><Eraser className="h-4 w-4 mr-1" />Clear</Button>
        <label className="inline-flex items-center gap-1 text-sm px-3 h-9 rounded-md border cursor-pointer hover:bg-secondary" data-testid="signature-upload-label">
          <Upload className="h-4 w-4" />Upload image
          <input type="file" accept="image/*" className="hidden" onChange={upload} data-testid="signature-upload-input" />
        </label>
      </div>
    </div>
  );
};
