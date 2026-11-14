import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ChevronLeft, ChevronRight, Plus, Pencil, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SessionDialog } from "@/components/SessionDialog";
import { StatusBadge } from "@/components/StatusBadge";
import { PageHead } from "@/pages/_parts";
import { useApi, errMsg, fmt12, fmtDate, localISO } from "@/lib/api";

const weekStart = (d) => { const x = new Date(d); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };

export default function Schedule() {
  const api = useApi();
  const nav = useNavigate();
  const [start, setStart] = useState(weekStart(new Date()));
  const [items, setItems] = useState([]);
  const [dlg, setDlg] = useState({ open: false });
  const days = Array.from({ length: 7 }, (_, i) => localISO(new Date(start.getTime() + i * 864e5)));
  const load = useCallback(() => api.get(`/sessions?start=${days[0]}&end=${days[6]}`).then((r) => setItems(r.data)), [api, start]); // eslint-disable-line
  useEffect(() => { load(); }, [load]);
  const shift = (n) => setStart(new Date(start.getTime() + n * 7 * 864e5));
  const open = async (s) => {
    if (s.kind === "summary_prep") {
      const { data } = await api.post("/notes/open", { kind: "summary", client_id: s.client_id, month: s.month });
      return nav(`/notes/${data.id}`);
    }
    const { data } = await api.post("/notes/open", { session_id: s.id });
    nav(`/notes/${data.id}`);
  };
  const remove = async (s) => { try { await api.delete(`/sessions/${s.id}`); load(); } catch (e) { toast.error(errMsg(e)); } };
  const today = localISO();
  return (
    <div>
      <PageHead title="Schedule" actions={<>
        <Button variant="outline" size="icon" onClick={() => shift(-1)} data-testid="schedule-prev-week-btn"><ChevronLeft className="h-4 w-4" /></Button>
        <Button variant="outline" onClick={() => setStart(weekStart(new Date()))} data-testid="schedule-today-btn">Today</Button>
        <Button variant="outline" size="icon" onClick={() => shift(1)} data-testid="schedule-next-week-btn"><ChevronRight className="h-4 w-4" /></Button>
        <Button onClick={() => setDlg({ open: true })} data-testid="schedule-add-session-btn"><Plus className="h-4 w-4 mr-1" />Session</Button>
      </>} sub={`${fmtDate(days[0], { month: "short", day: "numeric" })} – ${fmtDate(days[6], { month: "short", day: "numeric", year: "numeric" })}`} />
      <div className="space-y-6">
        {days.map((d) => {
          const list = items.filter((s) => s.date === d);
          return (
            <div key={d} data-testid={`schedule-day-${d}`}>
              <p className={`text-sm mb-2 ${d === today ? "text-primary font-medium" : "text-muted-foreground"}`}>{fmtDate(d, { weekday: "long", month: "short", day: "numeric" })}</p>
              {list.length === 0 ? <div className="h-px bg-border" /> : (
                <div className="space-y-2">
                  {list.map((s) => (
                    <div key={s.id} className="flex items-center gap-3 rounded-2xl border bg-card px-4 py-3" data-testid={`schedule-session-${s.id}`}>
                      <div className="w-24 shrink-0 text-sm"><p className="font-medium">{fmt12(s.start)}</p><p className="text-muted-foreground text-xs">{fmt12(s.end)}</p></div>
                      <button className="flex-1 text-left min-w-0" onClick={() => open(s)} data-testid={`schedule-open-${s.id}`}>
                        <p className="font-medium truncate">{s.client?.first_name} {s.client?.last_name}</p>
                        <p className="text-xs text-muted-foreground">{s.kind === "summary_prep" ? "Monthly summary prep" : `${s.duration} min`}</p>
                      </button>
                      {s.note_status && <StatusBadge status={s.entry_status && s.entry_status !== "ready" ? s.entry_status : s.note_status} />}
                      <Button size="icon" variant="ghost" onClick={() => setDlg({ open: true, session: s })} data-testid={`schedule-edit-${s.id}`}><Pencil className="h-4 w-4" /></Button>
                      <Button size="icon" variant="ghost" onClick={() => remove(s)} data-testid={`schedule-delete-${s.id}`}><Trash2 className="h-4 w-4" /></Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <SessionDialog open={dlg.open} session={dlg.session} onOpenChange={(o) => setDlg({ open: o })} onSaved={load} />
    </div>
  );
}
