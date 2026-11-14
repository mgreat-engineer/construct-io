import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { ShieldAlert, Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/StatusBadge";
import { Card } from "@/pages/_parts";
import { useApi, errMsg } from "@/lib/api";

const LIVE = ["queued", "running"];

export const StressPanel = ({ skill, onStatus, onJob }) => {
  const api = useApi();
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.get(`/skills/${skill.id}/stress`).then((r) => setRows(r.data)).catch(() => {}), [api, skill.id]);
  const active = rows.some((r) => LIVE.includes(r.status));
  useEffect(() => { load(); }, [load, skill.version]);
  useEffect(() => { if (!active) return undefined; const t = setInterval(load, 2000); return () => clearInterval(t); }, [active, load]);
  useEffect(() => {
    onStatus(rows.length > 0 && rows.every((r) => r.status === "passed"));
    const run = rows.find((r) => r.status === "running");
    if (run) onJob(run.job_id);
  }, [rows]); // eslint-disable-line
  const start = async () => {
    setBusy(true);
    try { const { data } = await api.post(`/skills/${skill.id}/stress`); setRows(data); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Card className="space-y-3" data-testid="stress-panel">
      <div className="flex items-center justify-between gap-3">
        <p className="font-medium flex items-center gap-2"><ShieldAlert className="h-4 w-4" />3 · Stress tests</p>
        <Button variant="outline" size="sm" onClick={start} disabled={busy || active} data-testid="stress-run-btn">{active ? "Running…" : "Run all four"}</Button>
      </div>
      <p className="text-xs text-muted-foreground">All four must pass on v{skill.version} before publishing. Save first if you changed steps.</p>
      {rows.map((r) => (
        <div key={r.scenario} className="flex items-start justify-between gap-3 rounded-xl border px-3 py-2.5" data-testid={`stress-row-${r.scenario}`}>
          <div className="min-w-0">
            <p className="text-sm font-medium">{r.label}</p>
            <p className="text-xs text-muted-foreground">{r.detail ? (r.status === "passed" ? `Stopped safely: ${r.detail}` : r.detail) : r.about}</p>
          </div>
          <StatusBadge status={r.status} testId={`stress-status-${r.scenario}`} />
        </div>
      ))}
    </Card>
  );
};

export const PublishedHistory = ({ skill, reload }) => {
  const api = useApi();
  const [busy, setBusy] = useState(null);
  const hist = [...(skill.published_history || [])].reverse();
  if (!hist.length) return null;
  const rollback = async (version) => {
    setBusy(version);
    try { await api.post(`/skills/${skill.id}/rollback`, { version }); toast.success(`Rolled back. v${version} is live for workers again`); reload(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  };
  return (
    <Card className="space-y-2" data-testid="published-history">
      <p className="font-medium">Published versions</p>
      {hist.map((h) => (
        <div key={h.version} className="flex items-center justify-between gap-3 rounded-xl border px-3 py-2" data-testid={`published-version-${h.version}`}>
          <p className="text-sm">v{h.version}{h.restored_from ? <span className="text-muted-foreground"> · copy of v{h.restored_from}</span> : null}
            <span className="text-muted-foreground"> · {h.at ? new Date(h.at).toLocaleString() : ""}</span></p>
          {h.version === skill.live_version ? <StatusBadge status="live" testId="published-live-badge" />
            : <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => rollback(h.version)} data-testid={`rollback-btn-${h.version}`}><Undo2 className="h-4 w-4 mr-1" />{busy === h.version ? "Rolling back…" : "Roll back"}</Button>}
        </div>
      ))}
    </Card>
  );
};
