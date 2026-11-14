import { X, Plus } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";

export const MemoryEditor = ({ value, onChange }) => {
  const items = value.items || [];
  const setItem = (i, text) => onChange({ ...value, items: items.map((x, j) => (j === i ? { ...x, text } : x)) });
  return (
    <div className="space-y-4" data-testid="memory-editor">
      <Textarea rows={3} value={value.summary || ""} placeholder="Overview" onChange={(e) => onChange({ ...value, summary: e.target.value })} data-testid="memory-summary-input" />
      <div className="space-y-2">
        {items.map((it, i) => (
          <div key={it.id || i} className="flex items-center gap-2">
            <span className="text-[11px] uppercase tracking-wide text-muted-foreground w-20 shrink-0 truncate">{it.category || "note"}</span>
            <Input value={it.text} onChange={(e) => setItem(i, e.target.value)} data-testid={`memory-item-input-${i}`} />
            <button onClick={() => onChange({ ...value, items: items.filter((_, j) => j !== i) })} className="p-2 text-muted-foreground hover:text-rose-600" data-testid={`memory-item-remove-${i}`}><X className="h-4 w-4" /></button>
          </div>
        ))}
      </div>
      <Button variant="outline" size="sm" onClick={() => onChange({ ...value, items: [...items, { text: "", category: "note", source: "worker" }] })} data-testid="memory-add-item-btn"><Plus className="h-4 w-4 mr-1" />Add</Button>
    </div>
  );
};

const list = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);

export const GoalsEditor = ({ goals, onChange }) => {
  const set = (i, patch) => onChange(goals.map((g, j) => (j === i ? { ...g, ...patch } : g)));
  return (
    <div className="space-y-4" data-testid="goals-editor">
      {goals.map((g, i) => (
        <div key={g.id || i} className="rounded-xl border p-4 space-y-2">
          <div className="flex gap-2">
            <Input value={g.text} placeholder="Goal" onChange={(e) => set(i, { text: e.target.value })} data-testid={`goal-text-input-${i}`} />
            <button onClick={() => onChange(goals.filter((_, j) => j !== i))} className="p-2 text-muted-foreground hover:text-rose-600" data-testid={`goal-remove-${i}`}><X className="h-4 w-4" /></button>
          </div>
          <Input value={(g.objectives || []).join(", ")} placeholder="Objectives (comma separated)" onChange={(e) => set(i, { objectives: list(e.target.value) })} data-testid={`goal-objectives-input-${i}`} />
          <Input value={(g.interventions || []).join(", ")} placeholder="Activities you use (become tap suggestions)" onChange={(e) => set(i, { interventions: list(e.target.value) })} data-testid={`goal-interventions-input-${i}`} />
        </div>
      ))}
      <Button variant="outline" size="sm" onClick={() => onChange([...goals, { text: "", objectives: [], interventions: [] }])} data-testid="goal-add-btn"><Plus className="h-4 w-4 mr-1" />Add goal</Button>
    </div>
  );
};
