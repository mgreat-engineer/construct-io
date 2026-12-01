import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { PenLine, Layers, ArrowRight } from "lucide-react";
import { useUser } from "@clerk/react";
import { useApi, fmt12, localISO } from "@/lib/api";
import { useMe } from "@/lib/me";
import { StatusBadge } from "@/components/StatusBadge";
import { Card } from "@/pages/_parts";
import { UsageMeter } from "@/components/UsageMeter";

const Stat = ({ label, value, to, testId, tone }) => (
  <Link to={to} data-testid={testId} className="rounded-2xl border bg-card p-5 hover:border-primary/40 transition-colors">
    <p className={`text-3xl font-semibold tracking-tight ${tone || ""}`}>{value ?? "–"}</p>
    <p className="mt-1 text-sm text-muted-foreground">{label}</p>
  </Link>
);

export default function Home() {
  const api = useApi();
  const { me, reload } = useMe();
  const { user } = useUser();
  const nav = useNavigate();
  const [c, setC] = useState(null);
  const [today, setToday] = useState([]);
  useEffect(() => {
    api.get("/home").then((r) => setC(r.data));
    reload().catch(() => {});
    const d = localISO();
    api.get(`/sessions?start=${d}&end=${d}`).then((r) => setToday(r.data));
  }, [api, reload]);
  const openSession = async (s) => {
    const { data } = await api.post("/notes/open", { session_id: s.id });
    nav(`/notes/${data.id}`);
  };
  return (
    <div className="space-y-10">
      <div>
        <p className="text-sm text-muted-foreground">{new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}</p>
        <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight mt-1" data-testid="home-greeting">Hi{user?.firstName ? `, ${user.firstName}` : me.name ? `, ${me.name.split(" ")[0]}` : ""}</h1>
      </div>
      <div className="grid sm:grid-cols-2 gap-4">
        <Link to="/write" data-testid="home-write-note-btn" className="group rounded-2xl bg-primary text-primary-foreground p-6 sm:p-8 flex flex-col justify-between min-h-[150px] hover:opacity-95 transition-opacity">
          <PenLine className="h-6 w-6" />
          <div className="flex items-end justify-between"><p className="text-xl font-semibold">Write a Note</p><ArrowRight className="h-5 w-5 group-hover:translate-x-1 transition-transform" /></div>
        </Link>
        <Link to="/batch" data-testid="home-write-multiple-btn" className="group rounded-2xl border bg-card p-6 sm:p-8 flex flex-col justify-between min-h-[150px] hover:border-primary/40 transition-colors">
          <Layers className="h-6 w-6 text-primary" />
          <div className="flex items-end justify-between"><p className="text-xl font-semibold">Write Multiple Notes</p><ArrowRight className="h-5 w-5 text-muted-foreground group-hover:translate-x-1 transition-transform" /></div>
        </Link>
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Drafts" value={c?.drafts} to="/notes?status=draft" testId="home-count-drafts" />
        <Stat label={me.is_pro ? "Approved, waiting" : "Approved"} value={c?.approved} to="/notes?status=approved" testId="home-count-approved" />
        <Stat label="Entered in EMR" value={c?.entered} to="/notes?status=entered" testId="home-count-entered" />
        <Stat label="Needs attention" value={c?.attention} to="/notes?status=attention" testId="home-count-attention" tone={c?.attention ? "text-rose-600" : ""} />
      </div>
      {(me.plan || me.notes_used > 0) && <UsageMeter className="max-w-md rounded-2xl border bg-card p-5" />}
      <div>
        <div className="flex items-center justify-between mb-3">
          <p className="font-medium">Today</p>
          <Link to="/schedule" className="text-sm text-primary" data-testid="home-schedule-link">Schedule</Link>
        </div>
        {today.length === 0 ? (
          <Card className="text-sm text-muted-foreground" data-testid="home-today-empty">No sessions today.</Card>
        ) : (
          <div className="space-y-2">
            {today.map((s) => (
              <button key={s.id} onClick={() => openSession(s)} data-testid={`home-today-session-${s.id}`}
                className="w-full flex items-center justify-between rounded-2xl border bg-card px-5 py-4 hover:border-primary/40 text-left">
                <div>
                  <p className="font-medium">{s.client?.first_name} {s.client?.last_name}</p>
                  <p className="text-sm text-muted-foreground">{fmt12(s.start)} – {fmt12(s.end)}{s.kind === "summary_prep" && " · Summary prep"}</p>
                </div>
                {s.note_status ? <StatusBadge status={s.entry_status && s.entry_status !== "ready" ? s.entry_status : s.note_status} /> : <span className="text-sm text-primary">Write</span>}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
