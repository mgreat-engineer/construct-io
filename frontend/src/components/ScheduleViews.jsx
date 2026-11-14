import { Pencil, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/StatusBadge";
import { fmt12, fmtDate, localISO } from "@/lib/api";
import { cn } from "@/lib/utils";

const DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const name = (s) => `${s.client?.first_name || ""} ${s.client?.last_name || ""}`.trim();
const statusOf = (s) => (s.entry_status && s.entry_status !== "ready" ? s.entry_status : s.note_status);
const hrs = (list) => { const h = Math.round(list.reduce((n, s) => n + s.duration, 0) / 6) / 10; return `${h} ${h === 1 ? "hour" : "hours"}`; };
const kindLabel = (s) => (s.kind === "summary_prep" ? "Monthly summary prep" : `${s.duration} min`);

const Row = ({ s, on }) => (
  <div className="flex items-center gap-3 rounded-2xl border bg-card px-4 py-3" data-testid={`schedule-session-${s.id}`}>
    <div className="w-24 shrink-0 text-sm"><p className="font-medium">{fmt12(s.start)}</p><p className="text-muted-foreground text-xs">{fmt12(s.end)}</p></div>
    <button className="flex-1 text-left min-w-0" onClick={() => on.open(s)} data-testid={`schedule-open-${s.id}`}>
      <p className="font-medium truncate">{name(s)}</p>
      <p className="text-xs text-muted-foreground">{kindLabel(s)}</p>
    </button>
    {s.note_status && <StatusBadge status={statusOf(s)} />}
    <Button size="icon" variant="ghost" onClick={() => on.edit(s)} data-testid={`schedule-edit-${s.id}`}><Pencil className="h-4 w-4" /></Button>
    <Button size="icon" variant="ghost" onClick={() => on.remove(s)} data-testid={`schedule-delete-${s.id}`}><Trash2 className="h-4 w-4" /></Button>
  </div>
);

export const DayGrid = ({ day, items, on }) => (
  <div className="space-y-2" data-testid={`schedule-day-${day}`}>
    {items.length === 0 && <p className="text-sm text-muted-foreground py-8 text-center rounded-2xl border border-dashed" data-testid="schedule-empty">Nothing scheduled this day.</p>}
    {items.map((s) => <Row key={s.id} s={s} on={on} />)}
  </div>
);

export const WeekGrid = ({ days, items, on }) => {
  const today = localISO();
  return (
    <div className="grid grid-cols-1 md:grid-cols-7 gap-2" data-testid="schedule-week-grid">
      {days.map((d) => (
        <div key={d} className={cn("rounded-2xl border bg-card p-2 min-h-[140px] md:min-h-[420px] flex flex-col gap-2", d === today && "border-primary")} data-testid={`schedule-day-${d}`}>
          <div className="flex items-center justify-between px-1">
            <button className={cn("text-xs", d === today ? "text-primary font-medium" : "text-muted-foreground")} onClick={() => on.day(d)} data-testid={`schedule-goto-${d}`}>{fmtDate(d, { weekday: "short", day: "numeric" })}</button>
            <button className="text-muted-foreground hover:text-foreground" onClick={() => on.add(d)} data-testid={`schedule-add-${d}`} aria-label="Add session"><Plus className="h-3.5 w-3.5" /></button>
          </div>
          {items.filter((s) => s.date === d).map((s) => (
            <div key={s.id} className="group rounded-xl bg-secondary/60 px-2 py-1.5 text-xs" data-testid={`schedule-session-${s.id}`}>
              <button className="block w-full text-left" onClick={() => on.open(s)} data-testid={`schedule-open-${s.id}`}>
                <p className="font-medium">{fmt12(s.start)}</p>
                <p className="truncate">{name(s)}</p>
                <p className="text-muted-foreground truncate">{kindLabel(s)}</p>
              </button>
              <div className="flex gap-2 mt-1 text-muted-foreground">
                <button onClick={() => on.edit(s)} data-testid={`schedule-edit-${s.id}`} aria-label="Edit"><Pencil className="h-3 w-3" /></button>
                <button onClick={() => on.remove(s)} data-testid={`schedule-delete-${s.id}`} aria-label="Delete"><Trash2 className="h-3 w-3" /></button>
              </div>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
};

export const MonthGrid = ({ days, month, items, on }) => {
  const today = localISO();
  return (
    <div data-testid="schedule-month-grid">
      <div className="grid grid-cols-7 gap-1 mb-1">{DOW.map((d) => <p key={d} className="text-xs text-muted-foreground px-2">{d}</p>)}</div>
      <div className="grid grid-cols-7 gap-1">
        {days.map((d) => {
          const list = items.filter((s) => s.date === d);
          return (
            <div key={d} className={cn("rounded-xl border bg-card p-1.5 min-h-[104px] flex flex-col gap-1", d.slice(0, 7) !== month && "opacity-40", d === today && "border-primary")} data-testid={`schedule-day-${d}`}>
              <div className="flex items-center justify-between">
                <button className={cn("text-xs px-1", d === today ? "text-primary font-medium" : "text-muted-foreground")} onClick={() => on.day(d)} data-testid={`schedule-goto-${d}`}>{Number(d.slice(8))}</button>
                <button className="text-muted-foreground hover:text-foreground" onClick={() => on.add(d)} data-testid={`schedule-add-${d}`} aria-label="Add session"><Plus className="h-3 w-3" /></button>
              </div>
              {list.slice(0, 3).map((s) => (
                <button key={s.id} className="rounded-md bg-secondary/70 px-1.5 py-0.5 text-[11px] text-left truncate" onClick={() => on.open(s)} title={`${fmt12(s.start)} ${name(s)}`} data-testid={`schedule-open-${s.id}`}>
                  <span className="font-medium">{fmt12(s.start).replace(":00", "")}</span> {name(s)}
                </button>
              ))}
              {list.length > 3 && <button className="text-[11px] text-muted-foreground text-left px-1" onClick={() => on.day(d)} data-testid={`schedule-more-${d}`}>+{list.length - 3} more</button>}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const ClientView = ({ items, on }) => {
  const groups = {};
  items.forEach((s) => { (groups[s.client_id] = groups[s.client_id] || []).push(s); });
  const rows = Object.values(groups).sort((a, b) => (a[0].client?.last_name || "").localeCompare(b[0].client?.last_name || ""));
  if (!rows.length) return <p className="text-sm text-muted-foreground py-8 text-center rounded-2xl border border-dashed" data-testid="schedule-empty">No clients scheduled in this period.</p>;
  return (
    <div className="space-y-3" data-testid="schedule-client-view">
      {rows.map((list) => (
        <div key={list[0].client_id} className="rounded-2xl border bg-card p-4" data-testid={`schedule-client-${list[0].client_id}`}>
          <div className="flex items-baseline justify-between gap-3 mb-3">
            <p className="font-medium">{name(list[0])}</p>
            <p className="text-xs text-muted-foreground" data-testid={`schedule-client-count-${list[0].client_id}`}>{list.length} {list.length === 1 ? "time" : "times"} · {hrs(list)}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {list.map((s) => (
              <div key={s.id} className="rounded-xl bg-secondary/60 px-3 py-2 text-xs flex items-center gap-2" data-testid={`schedule-session-${s.id}`}>
                <button className="text-left" onClick={() => on.open(s)} data-testid={`schedule-open-${s.id}`}>
                  <p className="font-medium">{fmtDate(s.date, { weekday: "short", month: "short", day: "numeric" })}</p>
                  <p className="text-muted-foreground">{fmt12(s.start)} – {fmt12(s.end)}{s.kind === "summary_prep" ? " · summary prep" : ""}</p>
                </button>
                {s.note_status && <StatusBadge status={statusOf(s)} />}
                <button className="text-muted-foreground" onClick={() => on.edit(s)} data-testid={`schedule-edit-${s.id}`} aria-label="Edit"><Pencil className="h-3 w-3" /></button>
                <button className="text-muted-foreground" onClick={() => on.remove(s)} data-testid={`schedule-delete-${s.id}`} aria-label="Delete"><Trash2 className="h-3 w-3" /></button>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
};
