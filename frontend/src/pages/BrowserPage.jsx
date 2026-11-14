import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Pause, Play, X, RotateCcw, Check, AlertCircle, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CloudBrowser } from "@/components/CloudBrowser";
import { StatusBadge } from "@/components/StatusBadge";
import { Empty } from "@/pages/_parts";
import { useApi, errMsg, fmtDate, fmt12 } from "@/lib/api";

const ACTIVE = ["running", "needs_input", "paused"];

export const useJobs = () => {
  const api = useApi();
  const [data, setData] = useState({ jobs: [], paused: false });
  const load = useCallback(() => api.get("/jobs").then((r) => setData(r.data)).catch(() => {}), [api]);
  useEffect(() => { load(); const t = setInterval(load, 2000); return () => clearInterval(t); }, [load]);
  return { ...data, load };
};

export const AgentPanel = ({ jobId }) => {
  const api = useApi();
  const [j, setJ] = useState(null);
  const [code, setCode] = useState("");
  useEffect(() => {
    if (!jobId) return setJ(null);
    const load = () => api.get(`/jobs/${jobId}`).then((r) => setJ(r.data)).catch(() => {});
    load();
    const t = setInterval(load, 1200);
    return () => clearInterval(t);
  }, [api, jobId]);
  const act = async (a, body) => { try { await api.post(`/jobs/${jobId}/${a}`, body); } catch (e) { toast.error(errMsg(e)); } };
  if (!j) return <Empty testId="agent-idle">Agent is idle.</Empty>;
  const pct = j.total_steps ? Math.round((100 * ((j.current_step ?? -1) + 1)) / j.total_steps) : 0;
  return (
    <div className="space-y-4" data-testid="agent-panel">
      <div className="flex items-center justify-between">
        <div><p className="font-medium">{j.test ? "Skill test" : j.kind === "summary" ? "Monthly summary" : "Note entry"}</p><p className="text-xs text-muted-foreground" data-testid="agent-step-count">{j.total_steps ? `Step ${(j.current_step ?? 0) + 1} of ${j.total_steps}` : `AI agent · step ${j.current_step ?? 0}`}</p></div>
        <StatusBadge status={j.status} testId="agent-job-status" />
      </div>
      <div className="h-1.5 rounded-full bg-secondary overflow-hidden"><div className="h-full bg-primary transition-[width]" style={{ width: `${pct}%` }} /></div>
      {j.status === "needs_input" && (
        <div className="rounded-xl border border-rose-200 dark:border-rose-800 p-3 space-y-2" data-testid="agent-needs-input">
          <p className="text-sm">{j.needs_input?.prompt}</p>
          <div className="flex gap-2"><Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="Code" data-testid="agent-code-input" />
            <Button onClick={() => { act("input", { value: code }); setCode(""); }} data-testid="agent-code-submit-btn">Send</Button></div>
        </div>
      )}
      {ACTIVE.includes(j.status) && (
        <div className="flex gap-2">
          {j.status === "paused" || j.paused ? <Button variant="outline" size="sm" onClick={() => act("resume")} data-testid="agent-resume-btn"><Play className="h-4 w-4 mr-1" />Resume</Button>
            : <Button variant="outline" size="sm" onClick={() => act("pause")} data-testid="agent-pause-btn"><Pause className="h-4 w-4 mr-1" />Pause & take over</Button>}
          <Button variant="ghost" size="sm" onClick={() => act("cancel")} data-testid="agent-cancel-btn"><X className="h-4 w-4 mr-1" />Cancel</Button>
        </div>
      )}
      <ol className="space-y-1.5 max-h-[420px] overflow-y-auto pr-1" data-testid="agent-log">
        {j.steps_log.map((l, i) => (
          <li key={i} className="flex gap-2 text-sm">
            {l.level === "error" ? <AlertCircle className="h-4 w-4 text-rose-600 mt-0.5 shrink-0" /> : l.level === "ok" ? <Check className="h-4 w-4 text-emerald-600 mt-0.5 shrink-0" />
              : i === j.steps_log.length - 1 && j.status === "running" ? <Loader2 className="h-4 w-4 text-primary animate-spin mt-0.5 shrink-0" /> : <Check className="h-4 w-4 text-muted-foreground mt-0.5 shrink-0" />}
            <span className={l.level === "info" ? "text-muted-foreground" : l.level === "error" ? "text-rose-600" : l.level === "heal" ? "text-amber-700 dark:text-amber-300" : ""}>{l.msg}</span>
          </li>
        ))}
      </ol>
    </div>
  );
};

export const QueuePanel = ({ jobs, paused, reload }) => {
  const api = useApi();
  const act = async (url) => { try { await api.post(url); reload(); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <div className="space-y-3" data-testid="queue-panel">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">{jobs.filter((j) => j.status === "queued").length} waiting</p>
        {paused ? <Button size="sm" variant="outline" onClick={() => act("/queue/resume")} data-testid="queue-resume-btn"><Play className="h-4 w-4 mr-1" />Resume queue</Button>
          : <Button size="sm" variant="outline" onClick={() => act("/queue/pause")} data-testid="queue-pause-btn"><Pause className="h-4 w-4 mr-1" />Pause queue</Button>}
      </div>
      {jobs.length === 0 ? <Empty testId="queue-empty">Approved notes appear here.</Empty> : jobs.map((j) => (
        <div key={j.id} className="flex items-center justify-between gap-2 rounded-xl border bg-card px-3 py-2.5" data-testid={`emr-queue-item-${j.id}`}>
          <div className="min-w-0">
            <p className="text-sm font-medium truncate">{j.test ? "Skill test" : `${j.client?.first_name || ""} ${j.client?.last_name || ""}`}</p>
            <p className="text-xs text-muted-foreground">{j.kind === "summary" ? "Summary" : j.test ? "Demo EMR" : `${fmtDate(j.service_date)}${j.start ? ` · ${fmt12(j.start)}` : ""}`}{j.error ? ` · ${j.error}` : ""}</p>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <StatusBadge status={j.status} />
            {j.status === "queued" && <Button size="icon" variant="ghost" onClick={() => act(`/jobs/${j.id}/cancel`)} data-testid={`queue-cancel-${j.id}`}><X className="h-4 w-4" /></Button>}
            {["failed", "needs_attention"].includes(j.status) && !j.test && <Button size="icon" variant="ghost" onClick={() => act(`/jobs/${j.id}/retry`)} title="Send again after checking the EMR" data-testid={`queue-retry-${j.id}`}><RotateCcw className="h-4 w-4" /></Button>}
          </div>
        </div>
      ))}
    </div>
  );
};

export default function BrowserPage() {
  const { jobs, paused, load } = useJobs();
  const active = jobs.find((j) => ACTIVE.includes(j.status)) || null;
  const recent = active || jobs.find((j) => j.status !== "queued") || null;
  return (
    <div className="max-w-none">
      <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight mb-6" data-testid="page-title">Cloud browser</h1>
      <div className="hidden lg:grid grid-cols-[1fr_360px] gap-6 items-start">
        <CloudBrowser />
        <div className="space-y-6">
          <div className="rounded-2xl border bg-card p-5"><p className="font-medium mb-4">Agent</p><AgentPanel jobId={recent?.id} /></div>
          <div className="rounded-2xl border bg-card p-5"><p className="font-medium mb-4">Queue</p><QueuePanel jobs={jobs} paused={paused} reload={load} /></div>
        </div>
      </div>
      <Tabs defaultValue="browser" className="lg:hidden">
        <TabsList className="w-full grid grid-cols-3 mb-4">
          <TabsTrigger value="browser" data-testid="mobile-tab-browser">Browser</TabsTrigger>
          <TabsTrigger value="agent" data-testid="mobile-tab-agent">Agent</TabsTrigger>
          <TabsTrigger value="queue" data-testid="mobile-tab-queue">Queue</TabsTrigger>
        </TabsList>
        <TabsContent value="browser" forceMount className="data-[state=inactive]:hidden"><CloudBrowser /></TabsContent>
        <TabsContent value="agent"><AgentPanel jobId={recent?.id} /></TabsContent>
        <TabsContent value="queue"><QueuePanel jobs={jobs} paused={paused} reload={load} /></TabsContent>
      </Tabs>
    </div>
  );
}
