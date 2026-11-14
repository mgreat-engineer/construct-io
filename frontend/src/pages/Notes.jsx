import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi, fmtDate } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { PageHead, Empty } from "@/pages/_parts";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";

const TABS = [["all", "All"], ["draft", "Drafts"], ["approved", "Approved"], ["entered", "In EMR"], ["attention", "Needs attention"]];

export const NoteRow = ({ n }) => (
  <Link to={`/notes/${n.id}`} data-testid={`note-row-${n.id}`} className="flex items-center justify-between gap-3 rounded-2xl border bg-card px-5 py-4 hover:border-primary/40">
    <div className="min-w-0">
      <p className="font-medium truncate">{n.client ? `${n.client.first_name} ${n.client.last_name}` : ""}<span className="text-muted-foreground font-normal"> · {n.kind === "summary" ? "Monthly summary" : "Note"}</span></p>
      <p className="text-sm text-muted-foreground">{n.kind === "summary" ? fmtDate(`${n.month}-01`, { month: "long", year: "numeric" }) : fmtDate(n.service_date)}</p>
    </div>
    <div className="flex gap-1.5 shrink-0">
      <StatusBadge status={n.status} />
      {n.entry_status && n.entry_status !== "ready" && <StatusBadge status={n.entry_status} />}
    </div>
  </Link>
);

export default function Notes() {
  const api = useApi();
  const [q, setQ] = useSearchParams();
  const status = q.get("status") || "all";
  const [notes, setNotes] = useState(null);
  useEffect(() => {
    setNotes(null);
    api.get(`/notes${status !== "all" ? `?status=${status}` : ""}`).then((r) => setNotes(r.data.filter((n) => n.text || n.status === "approved")));
  }, [api, status]);
  return (
    <div>
      <PageHead title="Notes" />
      <Tabs value={status} onValueChange={(v) => setQ(v === "all" ? {} : { status: v })} className="mb-6">
        <TabsList className="flex-wrap h-auto">{TABS.map(([k, l]) => <TabsTrigger key={k} value={k} data-testid={`notes-tab-${k}`}>{l}</TabsTrigger>)}</TabsList>
      </Tabs>
      {notes === null ? null : notes.length === 0 ? <Empty testId="notes-empty">Nothing here.</Empty> : (
        <div className="space-y-2">{notes.map((n) => <NoteRow key={n.id} n={n} />)}</div>
      )}
    </div>
  );
}
