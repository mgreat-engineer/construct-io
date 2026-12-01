import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useApi, errMsg } from "@/lib/api";

const KINDS = [
  { key: "note", label: "Progress notes", hint: "Example: Use the headings Service Provided, Client Response, Progress, Plan. 180 to 240 words. Start by naming the goal worked on. Write 'Writer' for me. Never use bullet points." },
  { key: "summary", label: "Monthly summaries", hint: "Example: One paragraph per goal, then Barriers and Plan for next month. 300 words. Mention how many sessions were held." },
];

export const WritingSkill = ({ agency, onClose, onSaved }) => {
  const api = useApi();
  const [w, setW] = useState({ note: agency.writing?.note || "", summary: agency.writing?.summary || "" });
  const [sample, setSample] = useState({});
  const [busy, setBusy] = useState("");
  const save = async () => {
    setBusy("save");
    try { await api.put(`/agencies/${agency.id}/writing`, w); toast.success("Saved. Your next note uses this."); onSaved(); onClose(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(""); }
  };
  const tryIt = async (kind) => {
    setBusy(kind);
    try { const { data } = await api.post(`/agencies/${agency.id}/writing/try`, { kind, prompt: w[kind] }); setSample((s) => ({ ...s, [kind]: data.text })); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(""); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl max-h-[88vh] overflow-y-auto" data-testid="writing-skill-dialog">
        <DialogHeader><DialogTitle>How to write notes for {agency.name}</DialogTitle></DialogHeader>
        <p className="text-sm text-muted-foreground">Tell notaBH how this agency wants notes written, in your own words: sections, order, length, tone, phrases to use or avoid. You can change it any time.</p>
        {KINDS.map((k) => (
          <div key={k.key} className="space-y-2">
            <p className="text-sm font-medium">{k.label}</p>
            <Textarea rows={6} value={w[k.key]} placeholder={k.hint} onChange={(e) => setW({ ...w, [k.key]: e.target.value })} data-testid={`writing-prompt-${k.key}`} />
            <Button size="sm" variant="outline" disabled={!!busy} onClick={() => tryIt(k.key)} data-testid={`writing-try-${k.key}`}>{busy === k.key ? "Writing a sample…" : "Try it"}</Button>
            {sample[k.key] && (
              <div className="rounded-xl border bg-secondary/40 p-3" data-testid={`writing-sample-${k.key}`}>
                <p className="text-xs text-muted-foreground mb-1">Sample about a made-up client</p>
                <p className="text-sm whitespace-pre-wrap leading-relaxed">{sample[k.key]}</p>
              </div>
            )}
          </div>
        ))}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} data-testid="writing-cancel-btn">Cancel</Button>
          <Button onClick={save} disabled={!!busy} data-testid="writing-save-btn">Save</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};
