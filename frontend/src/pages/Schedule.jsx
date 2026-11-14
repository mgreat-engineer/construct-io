import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SessionDialog } from "@/components/SessionDialog";
import { DayGrid, WeekGrid, MonthGrid, ClientView } from "@/components/ScheduleViews";
import { PageHead } from "@/pages/_parts";
import { useApi, errMsg, fmtDate, localISO } from "@/lib/api";
import { cn } from "@/lib/utils";

const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const weekStart = (d) => addDays(d, -((d.getDay() + 6) % 7));
const span = (from, n) => Array.from({ length: n }, (_, i) => localISO(addDays(from, i)));
const VIEWS = [["day", "Day"], ["week", "Week"], ["month", "Month"]];
const LAYOUTS = [["grid", "Grid"], ["client", "By client"]];

const Toggle = ({ options, value, onChange, prefix }) => (
  <div className="inline-flex rounded-xl border bg-card p-0.5">
    {options.map(([k, l]) => (
      <button key={k} onClick={() => onChange(k)} data-testid={`${prefix}-${k}`} aria-pressed={value === k}
        className={cn("px-3 h-8 rounded-lg text-sm transition-colors", value === k ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>{l}</button>
    ))}
  </div>
);

export default function Schedule() {
  const api = useApi();
  const nav = useNavigate();
  const [view, setView] = useState("week");
  const [layout, setLayout] = useState("grid");
  const [anchor, setAnchor] = useState(new Date());
  const [items, setItems] = useState([]);
  const [dlg, setDlg] = useState({ open: false });

  const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
  const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
  const month = localISO(first).slice(0, 7);
  const days = view === "day" ? [localISO(anchor)] : view === "week" ? span(weekStart(anchor), 7) : span(first, last.getDate());
  const cells = view === "month" ? span(weekStart(first), Math.ceil((((first.getDay() + 6) % 7) + last.getDate()) / 7) * 7) : days;
  const from = days[0], to = days[days.length - 1];

  const load = useCallback(() => api.get(`/sessions?start=${from}&end=${to}`).then((r) => setItems(r.data)), [api, from, to]);
  useEffect(() => { load(); }, [load]);

  const shift = (n) => setAnchor(view === "month" ? new Date(anchor.getFullYear(), anchor.getMonth() + n, 1) : addDays(anchor, n * (view === "week" ? 7 : 1)));
  const on = {
    open: async (s) => {
      try {
        const { data } = await api.post("/notes/open", s.kind === "summary_prep" ? { kind: "summary", client_id: s.client_id, month: s.month } : { session_id: s.id });
        nav(`/notes/${data.id}`);
      } catch (e) { toast.error(errMsg(e)); }
    },
    edit: (s) => setDlg({ open: true, session: s }),
    remove: async (s) => { try { await api.delete(`/sessions/${s.id}`); load(); } catch (e) { toast.error(errMsg(e)); } },
    add: (d) => setDlg({ open: true, date: d }),
    day: (d) => { setAnchor(new Date(`${d}T12:00:00`)); setView("day"); setLayout("grid"); },
  };
  const shown = items.filter((s) => s.date >= from && s.date <= to);
  const sub = view === "day" ? fmtDate(from, { weekday: "long", month: "long", day: "numeric", year: "numeric" })
    : view === "week" ? `${fmtDate(from, { month: "short", day: "numeric" })} – ${fmtDate(to, { month: "short", day: "numeric", year: "numeric" })}`
      : fmtDate(from, { month: "long", year: "numeric" });

  return (
    <div>
      <PageHead title="Schedule" sub={<span data-testid="schedule-range-label">{sub}</span>} actions={<>
        <Button variant="outline" size="icon" onClick={() => shift(-1)} data-testid="schedule-prev-btn"><ChevronLeft className="h-4 w-4" /></Button>
        <Button variant="outline" onClick={() => setAnchor(new Date())} data-testid="schedule-today-btn">Today</Button>
        <Button variant="outline" size="icon" onClick={() => shift(1)} data-testid="schedule-next-btn"><ChevronRight className="h-4 w-4" /></Button>
        <Button onClick={() => setDlg({ open: true, date: view === "day" ? from : undefined })} data-testid="schedule-add-session-btn"><Plus className="h-4 w-4 mr-1" />Session</Button>
      </>} />
      <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
        <Toggle options={VIEWS} value={view} onChange={setView} prefix="schedule-view" />
        <Toggle options={LAYOUTS} value={layout} onChange={setLayout} prefix="schedule-layout" />
      </div>
      {layout === "client" ? <ClientView items={shown} on={on} />
        : view === "day" ? <DayGrid day={from} items={shown} on={on} />
          : view === "week" ? <WeekGrid days={days} items={shown} on={on} />
            : <MonthGrid days={cells} month={month} items={shown} on={on} />}
      <SessionDialog open={dlg.open} session={dlg.session} defaultDate={dlg.date} onOpenChange={(o) => setDlg({ open: o })} onSaved={load} />
    </div>
  );
}
