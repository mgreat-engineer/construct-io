import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useApi } from "@/lib/api";
import { useMe } from "@/lib/me";
import { StatusBadge } from "@/components/StatusBadge";
import { PageHead, Empty } from "@/pages/_parts";

const F = ({ value, onChange, items, testId, placeholder }) => (
  <Select value={value} onValueChange={onChange}>
    <SelectTrigger className="w-auto min-w-[130px]" data-testid={testId}><SelectValue placeholder={placeholder} /></SelectTrigger>
    <SelectContent>{items.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}</SelectContent>
  </Select>
);

export const progressOf = (c) => (c.notes_done >= c.slots ? "complete" : c.notes_done > 0 ? "in_progress" : "not_started");

export default function Clients() {
  const api = useApi();
  const { me } = useMe();
  const [clients, setClients] = useState(null);
  const [q, setQ] = useState("");
  const [f, setF] = useState({ agency: "all", age: "all", progress: "all", summary: "all" });
  useEffect(() => { api.get("/clients").then((r) => setClients(r.data)); }, [api]);
  const agencies = Object.fromEntries(me.agencies.map((a) => [a.id, a.name]));
  const shown = useMemo(() => (clients || []).filter((c) =>
    `${c.first_name} ${c.last_name}`.toLowerCase().includes(q.toLowerCase()) &&
    (f.agency === "all" || c.agency_id === f.agency) && (f.age === "all" || c.age_group === f.age) &&
    (f.progress === "all" || progressOf(c) === f.progress) && (f.summary === "all" || c.summary_status === f.summary)), [clients, q, f]);
  return (
    <div>
      <PageHead title="Clients" actions={<Link to="/clients/new" data-testid="add-client-btn" className="inline-flex items-center gap-1 rounded-xl bg-primary text-primary-foreground px-4 py-2 text-sm font-medium"><Plus className="h-4 w-4" />Add client</Link>} />
      <div className="flex flex-wrap gap-2 mb-6">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} data-testid="clients-search-input" />
        </div>
        <F testId="filter-agency" value={f.agency} onChange={(v) => setF({ ...f, agency: v })} items={[["all", "All agencies"], ...me.agencies.map((a) => [a.id, a.name])]} />
        <F testId="filter-age" value={f.age} onChange={(v) => setF({ ...f, age: v })} items={[["all", "Adult & minor"], ["adult", "Adult"], ["minor", "Minor"]]} />
        <F testId="filter-progress" value={f.progress} onChange={(v) => setF({ ...f, progress: v })} items={[["all", "Any progress"], ["not_started", "Not started"], ["in_progress", "In progress"], ["complete", "Complete"]]} />
        <F testId="filter-summary" value={f.summary} onChange={(v) => setF({ ...f, summary: v })} items={[["all", "Any summary"], ["not_started", "Not started"], ["draft", "Draft"], ["approved", "Approved"]]} />
      </div>
      {clients === null ? null : shown.length === 0 ? <Empty testId="clients-empty">{clients.length ? "No matches." : "Add your first client."}</Empty> : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {shown.map((c) => (
            <Link key={c.id} to={`/clients/${c.id}`} data-testid={`client-card-${c.id}`} className="rounded-2xl border bg-card p-5 hover:border-primary/40 transition-colors">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-3">
                  <span className="h-10 w-10 rounded-full bg-accent text-accent-foreground grid place-items-center text-sm font-semibold">{c.first_name[0]}{c.last_name[0]}</span>
                  <div>
                    <p className="font-medium">{c.first_name} {c.last_name}</p>
                    <p className="text-xs text-muted-foreground">{agencies[c.agency_id]} · {c.age_group === "adult" ? "Adult" : "Minor"}</p>
                  </div>
                </div>
              </div>
              <div className="mt-5 flex items-center justify-between">
                <div className="flex-1 mr-4">
                  <div className="h-1.5 rounded-full bg-secondary overflow-hidden"><div className="h-full bg-primary" style={{ width: `${Math.min(100, (100 * c.notes_done) / c.slots)}%` }} /></div>
                  <p className="text-xs text-muted-foreground mt-1.5" data-testid={`client-progress-${c.id}`}>{c.notes_done}/{c.slots} notes this month</p>
                </div>
                <StatusBadge status={c.summary_status} />
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
