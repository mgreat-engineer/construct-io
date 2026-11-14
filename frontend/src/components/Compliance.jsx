import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Check, Download, CircleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Card, Field } from "@/pages/_parts";
import { useApi, errMsg } from "@/lib/api";

const SETTINGS = [["idle_minutes", "Sign out after idle (minutes)"], ["archived_client_days", "Delete archived clients after (days, 0 = never)"], ["access_log_days", "Keep access trail (days)"]];

const save = (data, name, type) => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data], { type }));
  a.download = name;
  a.click();
};

export const Compliance = () => {
  const api = useApi();
  const [d, setD] = useState(null);
  const [st, setSt] = useState(null);
  const [rows, setRows] = useState([]);
  const [cid, setCid] = useState("");
  const load = useCallback(() => api.get("/admin/compliance").then((r) => { setD(r.data); setSt(r.data.settings); }), [api]);
  const loadLog = useCallback((c = "") => api.get(`/admin/compliance/access-log?client_id=${encodeURIComponent(c)}`).then((r) => setRows(r.data)), [api]);
  useEffect(() => { load(); loadLog(); }, [load, loadLog]);
  const wrap = (fn, ok) => async () => { try { await fn(); if (ok) toast.success(ok); load(); } catch (e) { toast.error(errMsg(e)); } };
  const saveSettings = wrap(() => api.put("/admin/compliance/settings", Object.fromEntries(SETTINGS.map(([k]) => [k, Number(st[k])]))), "Saved");
  const runNow = wrap(() => api.post("/admin/compliance/retention/run"), "Retention run finished");
  const check = (c, patch) => wrap(() => api.put(`/admin/compliance/checklist/${c.key}`, { done: c.done, note: c.note, ...patch }))();
  const exp = async (what, name, type) => {
    try {
      const r = await api.get(`/admin/compliance/export/${what}`, { responseType: "text", transformResponse: (x) => x });
      save(r.data, name, type);
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  return (
    <div className="space-y-6" data-testid="compliance-page">
      <p className="text-sm text-muted-foreground max-w-3xl" data-testid="compliance-disclaimer">These safeguards are built into notaBH. They support HIPAA and SOC 2 work but are not a certification. Use fictional data until the items under "Outside the app" are done.</p>
      <div className="grid lg:grid-cols-2 gap-6 items-start">
        <Card className="space-y-3">
          <p className="font-medium">Built-in safeguards</p>
          {d.safeguards.map((s) => (
            <div key={s.key} className="flex gap-3" data-testid={`safeguard-${s.key}`}>
              {s.ok ? <Check className="h-4 w-4 text-emerald-600 mt-0.5 shrink-0" /> : <CircleAlert className="h-4 w-4 text-rose-600 mt-0.5 shrink-0" />}
              <div><p className="text-sm font-medium">{s.label}</p><p className="text-xs text-muted-foreground">{s.detail}</p></div>
            </div>
          ))}
        </Card>
        <div className="space-y-6">
          <Card className="space-y-3">
            <p className="font-medium">Settings</p>
            {SETTINGS.map(([k, l]) => <Field key={k} label={l}><Input type="number" value={st[k]} onChange={(e) => setSt({ ...st, [k]: e.target.value })} data-testid={`compliance-setting-${k}`} /></Field>)}
            <div className="flex flex-wrap gap-2">
              <Button onClick={saveSettings} data-testid="compliance-settings-save-btn">Save</Button>
              <Button variant="outline" onClick={runNow} data-testid="retention-run-btn">Run retention now</Button>
            </div>
            <p className="text-xs text-muted-foreground" data-testid="retention-last-run">{d.retention_runs[0] ? `Last run ${new Date(d.retention_runs[0].at).toLocaleString()}: ${d.retention_runs[0].clients_purged} clients and ${d.retention_runs[0].access_logs_removed} access records removed` : "Runs every day. No run yet."}</p>
          </Card>
          <Card className="space-y-3">
            <p className="font-medium">Evidence</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" onClick={() => exp("evidence", "notabh-evidence.json", "application/json")} data-testid="export-evidence-btn"><Download className="h-4 w-4 mr-1" />Evidence summary</Button>
              <Button variant="outline" size="sm" onClick={() => exp("access", "notabh-access-trail.csv", "text/csv")} data-testid="export-access-btn"><Download className="h-4 w-4 mr-1" />Access trail</Button>
              <Button variant="outline" size="sm" onClick={() => exp("audit", "notabh-audit-log.csv", "text/csv")} data-testid="export-audit-btn"><Download className="h-4 w-4 mr-1" />Audit log</Button>
            </div>
          </Card>
        </div>
      </div>
      <Card className="space-y-3">
        <p className="font-medium">Outside the app</p>
        <p className="text-xs text-muted-foreground">Code can't do these. Tick each one when it is done and note where the proof is kept.</p>
        {d.checklist.map((c) => (
          <div key={c.key} className="grid sm:grid-cols-[1fr_260px] gap-2 items-center" data-testid={`checklist-${c.key}`}>
            <label className="flex items-start gap-2 text-sm"><Checkbox checked={c.done} onCheckedChange={(v) => check(c, { done: !!v })} data-testid={`checklist-check-${c.key}`} className="mt-0.5" />{c.label}</label>
            <Input className="h-9" defaultValue={c.note} placeholder="Where the proof is kept" onBlur={(e) => e.target.value !== c.note && check(c, { note: e.target.value })} data-testid={`checklist-note-${c.key}`} />
          </div>
        ))}
      </Card>
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-medium">Access trail</p>
          <div className="flex gap-2"><Input className="h-9 w-64" placeholder="Client ID" value={cid} onChange={(e) => setCid(e.target.value)} data-testid="access-log-client-input" />
            <Button size="sm" variant="outline" onClick={() => loadLog(cid.trim())} data-testid="access-log-filter-btn">Filter</Button></div>
        </div>
        <div className="divide-y max-h-[420px] overflow-y-auto" data-testid="access-log-list">
          {rows.length === 0 && <p className="text-sm text-muted-foreground py-3">Nothing recorded.</p>}
          {rows.map((r) => (
            <div key={r.id} className="py-2 text-sm flex flex-wrap gap-x-4" data-testid="access-log-row">
              <span className="text-muted-foreground w-40">{new Date(r.at).toLocaleString()}</span>
              <span className="w-52 truncate">{r.email}</span>
              <span className="font-medium w-16">{r.action}</span>
              <span className="text-muted-foreground truncate flex-1">{r.resource}{r.resource_id ? ` · ${r.resource_id}` : ""}{r.sub ? ` · ${r.sub}` : ""}</span>
              <span className={r.status >= 400 ? "text-rose-600" : "text-muted-foreground"}>{r.status}</span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
};
