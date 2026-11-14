import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Plus, Download, Trash2, FileUp, PenLine } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { MemoryEditor, GoalsEditor } from "@/components/ClientKnowledge";
import { SessionDialog } from "@/components/SessionDialog";
import { StatusBadge } from "@/components/StatusBadge";
import { NoteComposer } from "@/components/NoteComposer";
import { NoteRow } from "@/pages/Notes";
import { Card, Empty, Field } from "@/pages/_parts";
import { useApi, errMsg, fmt12, fmtDate, thisMonth, GENDERS } from "@/lib/api";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export const MonthPlan = ({ clientId, month, onOpenNote, refreshKey }) => {
  const api = useApi();
  const [plan, setPlan] = useState(null);
  const [dlg, setDlg] = useState(null);
  const load = useCallback(() => api.get(`/clients/${clientId}/month?month=${month}`).then((r) => setPlan(r.data)), [api, clientId, month]);
  useEffect(() => { load(); }, [load, refreshKey]);
  if (!plan) return null;
  const empty = Math.max(0, plan.slots - plan.sessions.length);
  return (
    <div className="space-y-2" data-testid={`month-plan-${clientId}`}>
      {plan.sessions.map((s) => (
        <button key={s.id} onClick={() => onOpenNote({ session_id: s.id })} data-testid={`plan-session-${s.id}`}
          className="w-full flex items-center justify-between rounded-xl border bg-card px-4 py-3 hover:border-primary/40 text-left">
          <span className="text-sm"><span className="font-medium">{fmtDate(s.date, { weekday: "short", month: "short", day: "numeric" })}</span> <span className="text-muted-foreground">· {fmt12(s.start)}–{fmt12(s.end)}</span></span>
          <StatusBadge status={s.entry_status && s.entry_status !== "ready" ? s.entry_status : s.note_status || "not_started"} />
        </button>
      ))}
      {Array.from({ length: empty }).map((_, i) => (
        <button key={i} onClick={() => setDlg("session")} data-testid={`plan-empty-slot-${i}`} className="w-full rounded-xl border border-dashed px-4 py-3 text-sm text-muted-foreground text-left hover:bg-secondary/50">
          Slot {plan.sessions.length + i + 1} · add date
        </button>
      ))}
      <button onClick={() => onOpenNote({ kind: "summary", client_id: clientId, month })} data-testid={`plan-summary-${clientId}`}
        className="w-full flex items-center justify-between rounded-xl border bg-accent/40 px-4 py-3 hover:border-primary/40 text-left">
        <span className="text-sm font-medium">Monthly summary{plan.prep && <span className="text-muted-foreground font-normal"> · prep {fmtDate(plan.prep.date, { month: "short", day: "numeric" })} {fmt12(plan.prep.start)}</span>}</span>
        <StatusBadge status={plan.summary ? (plan.summary.entry_status && plan.summary.entry_status !== "ready" ? plan.summary.entry_status : plan.summary.status) : "not_started"} />
      </button>
      <div className="flex gap-2 pt-1">
        <Button variant="ghost" size="sm" onClick={() => setDlg("session")} data-testid={`plan-add-day-${clientId}`}><Plus className="h-4 w-4 mr-1" />Extra service day</Button>
        {!plan.prep && <Button variant="ghost" size="sm" onClick={() => setDlg("summary_prep")} data-testid={`plan-add-prep-${clientId}`}><Plus className="h-4 w-4 mr-1" />Summary prep</Button>}
      </div>
      <SessionDialog open={!!dlg} onOpenChange={(o) => !o && setDlg(null)} clientId={clientId} defaultKind={dlg || "session"} onSaved={load} />
    </div>
  );
};

export default function ClientProfile() {
  const { id } = useParams();
  const api = useApi();
  const nav = useNavigate();
  const [c, setC] = useState(null);
  const [docs, setDocs] = useState([]);
  const [notes, setNotes] = useState([]);
  const [month, setMonth] = useState(thisMonth());
  const [summaryId, setSummaryId] = useState(null);
  const [edit, setEdit] = useState(null);
  const load = useCallback(async () => {
    const [a, b, n] = await Promise.all([api.get(`/clients/${id}`), api.get(`/clients/${id}/documents`), api.get(`/notes?client_id=${id}`)]);
    setC(a.data); setDocs(b.data); setNotes(n.data.filter((x) => x.text || x.status === "approved"));
  }, [api, id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    setSummaryId(null);
    api.post("/notes/open", { kind: "summary", client_id: id, month }).then((r) => setSummaryId(r.data.id));
  }, [api, id, month]);

  const openNote = async (body) => {
    const { data } = await api.post("/notes/open", body.kind ? body : { session_id: body.session_id });
    nav(`/notes/${data.id}`);
  };
  const saveMem = async () => { try { await api.put(`/clients/${id}/memory`, c.memory); toast.success("Saved"); } catch (e) { toast.error(errMsg(e)); } };
  const saveGoals = async () => { try { await api.put(`/clients/${id}/goals`, { goals: c.goals }); toast.success("Saved"); load(); } catch (e) { toast.error(errMsg(e)); } };
  const saveProfile = async () => { try { await api.put(`/clients/${id}`, edit); setEdit(null); load(); } catch (e) { toast.error(errMsg(e)); } };
  const upload = async (e) => {
    for (const f of e.target.files) {
      const fd = new FormData(); fd.append("file", f);
      try { await api.post(`/clients/${id}/documents`, fd); } catch (x) { toast.error(errMsg(x)); }
    }
    load();
  };
  const download = async (d) => {
    const r = await api.get(`/documents/${d.id}/download`, { responseType: "blob" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(r.data); a.download = d.filename; a.click();
  };
  const exportAll = async () => {
    try {
      const { data } = await api.get(`/clients/${id}/export`);
      const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })); a.download = `client-${id}.json`; a.click();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const purge = async () => { try { await api.delete(`/clients/${id}/purge`); toast.success("Client deleted permanently"); nav("/clients"); } catch (e) { toast.error(errMsg(e)); } };
  const learnFrom = async (d) => {
    try {
      const { data } = await api.post(`/clients/${id}/intake`, { text: "", document_ids: [d.id] });
      setC({ ...c, memory: { summary: data.summary || c.memory.summary, items: [...c.memory.items, ...data.items] }, goals: [...c.goals, ...data.goals] });
      toast.success("Added to Memory and Goals — review and save");
    } catch (e) { toast.error(errMsg(e)); }
  };

  if (!c) return null;
  return (
    <div>
      <div className="flex items-center gap-4 mb-8">
        <span className="h-14 w-14 rounded-full bg-accent text-accent-foreground grid place-items-center text-lg font-semibold">{c.first_name[0]}{c.last_name[0]}</span>
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight" data-testid="client-name">{c.first_name} {c.last_name}</h1>
          <p className="text-sm text-muted-foreground">{c.agency?.name} · {c.program} · {c.age_group === "adult" ? "Adult" : "Minor"}</p>
        </div>
      </div>
      <Tabs defaultValue="overview">
        <div className="overflow-x-auto -mx-4 px-4 mb-6">
          <TabsList>{["overview", "memory", "goals", "documents", "schedule", "notes", "summary"].map((t) => <TabsTrigger key={t} value={t} className="capitalize" data-testid={`client-tab-${t}`}>{t}</TabsTrigger>)}</TabsList>
        </div>
        <TabsContent value="overview" className="space-y-4">
          <Card>
            {edit ? (
              <div className="grid sm:grid-cols-2 gap-3">
                {[["first_name", "First name"], ["last_name", "Last name"], ["dob", "Date of birth", "date"], ["emr_id", "EMR ID number"], ["program", "Program"], ["address", "Default service address"]].map(([k, l, t]) => (
                  <Field key={k} label={l}><Input type={t || "text"} value={edit[k] || ""} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} data-testid={`client-edit-${k}`} /></Field>
                ))}
                <Field label="Gender">
                  <Select value={edit.gender || ""} onValueChange={(v) => setEdit({ ...edit, gender: v })}>
                    <SelectTrigger data-testid="client-edit-gender"><SelectValue placeholder="Select gender" /></SelectTrigger>
                    <SelectContent>{GENDERS.map((g) => <SelectItem key={g} value={g}>{g}</SelectItem>)}</SelectContent>
                  </Select>
                </Field>
                <div className="sm:col-span-2 flex gap-2"><Button onClick={saveProfile} data-testid="client-edit-save-btn">Save</Button><Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button></div>
              </div>
            ) : (
              <div className="grid sm:grid-cols-5 gap-4 text-sm">
                <div><p className="text-muted-foreground">Date of birth</p><p>{fmtDate(c.dob)}</p></div>
                <div><p className="text-muted-foreground">Gender</p><p data-testid="client-gender">{c.gender || "Not added"}</p></div>
                <div><p className="text-muted-foreground">EMR ID number</p><p data-testid="client-emr-id">{c.emr_id || "Not added"}</p></div>
                <div><p className="text-muted-foreground">Address</p><p>{c.address || "—"}</p></div>
                <div className="flex sm:justify-end items-start"><Button variant="outline" size="sm" onClick={() => setEdit({ first_name: c.first_name, last_name: c.last_name, dob: c.dob, agency_id: c.agency_id, program: c.program, address: c.address, emr_id: c.emr_id || "", gender: c.gender || "" })} data-testid="client-edit-btn">Edit</Button></div>
              </div>
            )}
          </Card>
          {c.memory?.summary && <Card><p className="text-sm leading-relaxed">{c.memory.summary}</p></Card>}
          <div><p className="font-medium mb-3">This month</p><MonthPlan clientId={id} month={thisMonth()} onOpenNote={openNote} /></div>
          <Card className="flex flex-wrap items-center justify-between gap-3">
            <div><p className="text-sm font-medium">Client records</p><p className="text-xs text-muted-foreground">Download everything held for this client, or delete it for good.</p></div>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={exportAll} data-testid="client-export-btn"><Download className="h-4 w-4 mr-1" />Export</Button>
              <AlertDialog>
                <AlertDialogTrigger asChild><Button variant="outline" size="sm" className="text-rose-600" data-testid="client-purge-btn"><Trash2 className="h-4 w-4 mr-1" />Delete permanently</Button></AlertDialogTrigger>
                <AlertDialogContent>
                  <AlertDialogHeader><AlertDialogTitle>Delete {c.first_name} {c.last_name} permanently?</AlertDialogTitle>
                    <AlertDialogDescription>This removes the profile, memory, goals, notes, schedule and documents from notaBH. It can't be undone. Notes already in the EMR stay there.</AlertDialogDescription></AlertDialogHeader>
                  <AlertDialogFooter><AlertDialogCancel data-testid="client-purge-cancel-btn">Cancel</AlertDialogCancel><AlertDialogAction onClick={purge} data-testid="client-purge-confirm-btn">Delete permanently</AlertDialogAction></AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
            </div>
          </Card>
        </TabsContent>
        <TabsContent value="memory"><MemoryEditor value={c.memory || { summary: "", items: [] }} onChange={(m) => setC({ ...c, memory: m })} /><Button className="mt-4" onClick={saveMem} data-testid="memory-save-btn">Save memory</Button></TabsContent>
        <TabsContent value="goals"><GoalsEditor goals={c.goals || []} onChange={(g) => setC({ ...c, goals: g })} /><Button className="mt-4" onClick={saveGoals} data-testid="goals-save-btn">Save goals</Button></TabsContent>
        <TabsContent value="documents" className="space-y-2">
          {docs.map((d) => (
            <div key={d.id} className="flex items-center justify-between rounded-xl border bg-card px-4 py-3" data-testid={`doc-row-${d.id}`}>
              <span className="text-sm truncate">{d.filename}</span>
              <div className="flex gap-1">
                <Button size="sm" variant="ghost" onClick={() => learnFrom(d)} data-testid={`doc-learn-${d.id}`}>Learn</Button>
                <Button size="icon" variant="ghost" onClick={() => download(d)} data-testid={`doc-download-${d.id}`}><Download className="h-4 w-4" /></Button>
                <Button size="icon" variant="ghost" onClick={async () => { await api.delete(`/documents/${d.id}`); load(); }} data-testid={`doc-delete-${d.id}`}><Trash2 className="h-4 w-4" /></Button>
              </div>
            </div>
          ))}
          <label className="flex items-center justify-center gap-2 rounded-xl border border-dashed py-6 text-sm text-muted-foreground cursor-pointer hover:bg-secondary/50" data-testid="doc-upload-label">
            <FileUp className="h-4 w-4" />Upload PDF, DOCX or TXT
            <input type="file" multiple accept=".pdf,.docx,.txt,.md" className="hidden" onChange={upload} data-testid="doc-upload-input" />
          </label>
        </TabsContent>
        <TabsContent value="schedule">
          <Input type="month" value={month} onChange={(e) => setMonth(e.target.value)} className="w-auto mb-4" data-testid="client-month-input" />
          <MonthPlan clientId={id} month={month} onOpenNote={openNote} />
        </TabsContent>
        <TabsContent value="notes" className="space-y-2">
          {notes.length ? notes.map((n) => <NoteRow key={n.id} n={{ ...n, client: c }} />) : <Empty testId="client-notes-empty"><PenLine className="h-4 w-4 inline mr-1" />No notes yet.</Empty>}
        </TabsContent>
        <TabsContent value="summary">
          <Input type="month" value={month} onChange={(e) => setMonth(e.target.value)} className="w-auto mb-4" data-testid="client-summary-month-input" />
          {summaryId && <NoteComposer key={summaryId} noteId={summaryId} onOpenSession={() => {}} />}
        </TabsContent>
      </Tabs>
    </div>
  );
}
