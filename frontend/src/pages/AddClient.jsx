import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { FileUp, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { MemoryEditor, GoalsEditor } from "@/components/ClientKnowledge";
import { MicButton } from "@/components/NoteComposer";
import { Field, PageHead } from "@/pages/_parts";
import { useApi, errMsg, GENDERS } from "@/lib/api";
import { useMe } from "@/lib/me";

export default function AddClient() {
  const api = useApi();
  const nav = useNavigate();
  const { me } = useMe();
  const [step, setStep] = useState(0);
  const [client, setClient] = useState(null);
  const [p, setP] = useState({ first_name: "", last_name: "", dob: "", agency_id: me.agencies[0]?.id || "", program: me.agencies[0]?.program_type || "PRP", address: "", emr_id: "", gender: "" });
  const [text, setText] = useState("");
  const [docs, setDocs] = useState([]);
  const [busy, setBusy] = useState(false);
  const [mem, setMem] = useState({ summary: "", items: [] });
  const [goals, setGoals] = useState([]);

  const saveProfile = async () => {
    if (!p.first_name || !p.last_name || !p.dob || !p.agency_id) return toast.error("Name, date of birth and agency are required");
    setBusy(true);
    try {
      const { data } = client ? await api.put(`/clients/${client.id}`, p) : await api.post("/clients", p);
      setClient(data);
      setStep(1);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const upload = async (e) => {
    for (const file of e.target.files) {
      const fd = new FormData();
      fd.append("file", file);
      try { const { data } = await api.post(`/clients/${client.id}/documents`, fd); setDocs((d) => [...d, data]); }
      catch (x) { toast.error(errMsg(x)); }
    }
    e.target.value = "";
  };
  const understand = async () => {
    setBusy(true);
    try {
      const { data } = await api.post(`/clients/${client.id}/intake`, { text, document_ids: docs.map((d) => d.id) });
      setMem({ summary: data.summary, items: data.items });
      setGoals(data.goals);
      setStep(2);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const finish = async () => {
    setBusy(true);
    try {
      await api.put(`/clients/${client.id}/memory`, mem);
      await api.put(`/clients/${client.id}/goals`, { goals });
      nav(`/clients/${client.id}`);
    } catch (e) { toast.error(errMsg(e)); setBusy(false); }
  };

  return (
    <div className="max-w-2xl">
      <PageHead title="Add client" sub={["Basic profile", "Tell notaBH about the client", "Quick review"][step]} />
      {step === 0 && (
        <div className="space-y-4 fade-up">
          <div className="grid sm:grid-cols-2 gap-4">
            <Field label="First name"><Input value={p.first_name} onChange={(e) => setP({ ...p, first_name: e.target.value })} data-testid="client-first-name-input" /></Field>
            <Field label="Last name"><Input value={p.last_name} onChange={(e) => setP({ ...p, last_name: e.target.value })} data-testid="client-last-name-input" /></Field>
            <Field label="Date of birth"><Input type="date" value={p.dob} onChange={(e) => setP({ ...p, dob: e.target.value })} data-testid="client-dob-input" /></Field>
            <Field label="Gender">
              <Select value={p.gender} onValueChange={(v) => setP({ ...p, gender: v })}>
                <SelectTrigger data-testid="client-gender-select"><SelectValue placeholder="Select gender" /></SelectTrigger>
                <SelectContent>{GENDERS.map((g) => <SelectItem key={g} value={g} data-testid={`client-gender-option-${g.toLowerCase().replace(/[^a-z]+/g, "-")}`}>{g}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
            <Field label="Agency">
              <Select value={p.agency_id} onValueChange={(v) => setP({ ...p, agency_id: v })}>
                <SelectTrigger data-testid="client-agency-select"><SelectValue placeholder="Agency" /></SelectTrigger>
                <SelectContent>{me.agencies.map((a) => <SelectItem key={a.id} value={a.id}>{a.name}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
            <Field label="EMR ID number"><Input value={p.emr_id} placeholder="Client's ID in the EMR" onChange={(e) => setP({ ...p, emr_id: e.target.value })} data-testid="client-emr-id-input" /></Field>
            <Field label="Program"><Input value={p.program} onChange={(e) => setP({ ...p, program: e.target.value })} data-testid="client-program-input" /></Field>
            <Field label="Default service address"><Input value={p.address} onChange={(e) => setP({ ...p, address: e.target.value })} data-testid="client-address-input" /></Field>
          </div>
          <Button onClick={saveProfile} disabled={busy} data-testid="client-profile-next-btn">{busy ? "Saving…" : "Next"}</Button>
        </div>
      )}
      {step === 1 && (
        <div className="space-y-5 fade-up">
          <div className="flex items-start gap-2">
            <Textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} data-testid="client-intake-text" placeholder="What you know about the client and their goals" />
            <MicButton onText={(t) => setText((x) => `${x}${x ? " " : ""}${t}`)} testId="client-intake-mic-btn" />
          </div>
          <div className="space-y-2">
            {docs.map((d) => (
              <div key={d.id} className="flex items-center justify-between rounded-xl border px-3 py-2 text-sm"><span className="truncate">{d.filename}</span>
                <button onClick={() => setDocs(docs.filter((x) => x.id !== d.id))} className="text-muted-foreground"><X className="h-4 w-4" /></button></div>
            ))}
            <label className="flex items-center justify-center gap-2 rounded-xl border border-dashed py-5 text-sm text-muted-foreground cursor-pointer hover:bg-secondary/50" data-testid="client-doc-upload-label">
              <FileUp className="h-4 w-4" />Assessment, IRP or old notes (optional)
              <input type="file" multiple accept=".pdf,.docx,.txt,.md" className="hidden" onChange={upload} data-testid="client-doc-upload-input" />
            </label>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setStep(0)} data-testid="client-intake-back-btn">Back</Button>
            <Button onClick={understand} disabled={busy || (!text.trim() && !docs.length)} data-testid="client-intake-next-btn">{busy ? "Reading…" : "Next"}</Button>
            <Button variant="ghost" onClick={() => nav(`/clients/${client.id}`)} data-testid="client-intake-skip-btn">Skip</Button>
          </div>
        </div>
      )}
      {step === 2 && (
        <div className="space-y-8 fade-up">
          <div><p className="font-medium mb-3">What notaBH understood</p><MemoryEditor value={mem} onChange={setMem} /></div>
          <div><p className="font-medium mb-3">Goals</p><GoalsEditor goals={goals} onChange={setGoals} /></div>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setStep(1)}>Back</Button>
            <Button onClick={finish} disabled={busy} data-testid="client-review-save-btn">{busy ? "Saving…" : "Save client"}</Button>
          </div>
        </div>
      )}
    </div>
  );
}
