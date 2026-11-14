import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Field } from "@/pages/_parts";
import { useApi, errMsg, fmt12, localISO } from "@/lib/api";

const addMin = (t, m) => {
  if (!t) return "";
  const [h, mm] = t.split(":").map(Number);
  const tot = h * 60 + mm + Number(m || 0);
  return tot >= 1440 ? "" : `${String(Math.floor(tot / 60)).padStart(2, "0")}:${String(tot % 60).padStart(2, "0")}`;
};

export const SessionDialog = ({ open, onOpenChange, clientId, session, defaultDate, defaultKind = "session", onSaved }) => {
  const api = useApi();
  const [clients, setClients] = useState([]);
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setF(session ? { client_id: session.client_id, date: session.date, start: session.start, duration: session.duration, kind: session.kind }
      : { client_id: clientId || "", date: defaultDate || localISO(), start: "10:00", duration: defaultKind === "summary_prep" ? 30 : 60, kind: defaultKind });
    if (!clientId) api.get("/clients").then((r) => setClients(r.data));
  }, [open]); // eslint-disable-line
  const end = addMin(f.start, f.duration);
  const save = async () => {
    if (!f.client_id) return toast.error("Choose a client");
    setBusy(true);
    try {
      const body = { ...f, duration: Number(f.duration) };
      const { data } = session ? await api.put(`/sessions/${session.id}`, body) : await api.post("/sessions", body);
      onSaved?.(data);
      onOpenChange(false);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader><DialogTitle>{session ? "Edit session" : f.kind === "summary_prep" ? "Summary prep" : "New session"}</DialogTitle></DialogHeader>
        <div className="space-y-4">
          {!clientId && !session && (
            <Field label="Client">
              <Select value={f.client_id} onValueChange={(v) => setF({ ...f, client_id: v })}>
                <SelectTrigger data-testid="session-client-select"><SelectValue placeholder="Choose client" /></SelectTrigger>
                <SelectContent>{clients.map((c) => <SelectItem key={c.id} value={c.id}>{c.first_name} {c.last_name}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
          )}
          {!session && (
            <Field label="Type">
              <Select value={f.kind} onValueChange={(v) => setF({ ...f, kind: v, duration: v === "summary_prep" ? 30 : 60 })}>
                <SelectTrigger data-testid="session-kind-select"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="session">Session</SelectItem><SelectItem value="summary_prep">Monthly summary prep</SelectItem></SelectContent>
              </Select>
            </Field>
          )}
          <Field label="Date"><Input type="date" value={f.date || ""} onChange={(e) => setF({ ...f, date: e.target.value })} data-testid="session-date-input" /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Start"><Input type="time" value={f.start || ""} onChange={(e) => setF({ ...f, start: e.target.value })} data-testid="session-start-input" /></Field>
            <Field label="Minutes"><Input type="number" min={5} step={5} value={f.duration || ""} onChange={(e) => setF({ ...f, duration: e.target.value })} data-testid="session-duration-input" /></Field>
          </div>
          <p className="text-sm text-muted-foreground" data-testid="session-end-time">Ends {end ? fmt12(end) : "—"}</p>
          <Button className="w-full" onClick={save} disabled={busy} data-testid="session-save-btn">{busy ? "Saving…" : "Save"}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};
