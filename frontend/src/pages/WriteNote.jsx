import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApi, fmt12, fmtDate, localISO } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { SessionDialog } from "@/components/SessionDialog";
import { PageHead, Empty } from "@/pages/_parts";

export default function WriteNote() {
  const api = useApi();
  const nav = useNavigate();
  const [sessions, setSessions] = useState(null);
  const [dlg, setDlg] = useState(false);
  const load = () => {
    const d = new Date();
    const start = localISO(new Date(d.getTime() - 21 * 864e5));
    api.get(`/sessions?start=${start}&end=${localISO()}`).then((r) =>
      setSessions(r.data.filter((s) => s.kind === "session" && s.note_status !== "approved").reverse()));
  };
  useEffect(load, [api]); // eslint-disable-line
  const open = async (sid) => {
    const { data } = await api.post("/notes/open", { session_id: sid });
    nav(`/notes/${data.id}`);
  };
  return (
    <div>
      <PageHead title="Write a note" actions={<Button onClick={() => setDlg(true)} data-testid="write-new-session-btn"><Plus className="h-4 w-4 mr-1" />New session</Button>} />
      {sessions === null ? null : sessions.length === 0 ? (
        <Empty testId="write-empty">No sessions waiting for a note. Add one to start.</Empty>
      ) : (
        <div className="space-y-2">
          {sessions.map((s) => (
            <button key={s.id} onClick={() => open(s.id)} data-testid={`write-session-${s.id}`}
              className="w-full flex items-center justify-between rounded-2xl border bg-card px-5 py-4 hover:border-primary/40 text-left">
              <div>
                <p className="font-medium">{s.client?.first_name} {s.client?.last_name}</p>
                <p className="text-sm text-muted-foreground">{fmtDate(s.date, { weekday: "short", month: "short", day: "numeric" })} · {fmt12(s.start)}</p>
              </div>
              <StatusBadge status={s.note_status || "not_started"} />
            </button>
          ))}
        </div>
      )}
      <SessionDialog open={dlg} onOpenChange={setDlg} onSaved={(s) => open(s.id)} />
    </div>
  );
}
