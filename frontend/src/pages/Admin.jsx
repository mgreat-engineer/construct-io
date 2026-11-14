import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { toast } from "sonner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import SkillStudio from "@/pages/SkillStudio";
import { Compliance } from "@/components/Compliance";
import { Card, PageHead } from "@/pages/_parts";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/lib/me";

const Metric = ({ label, value, testId }) => (
  <Card><p className="text-2xl font-semibold tracking-tight" data-testid={testId}>{value ?? "–"}</p><p className="text-sm text-muted-foreground mt-1">{label}</p></Card>
);

const Subs = () => {
  const api = useApi();
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/admin/overview").then((r) => setD(r.data)); }, [api]);
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      <Metric label="Workers" value={d?.workers} testId="admin-workers" />
      <Metric label="Paying" value={d?.paying} testId="admin-paying" />
      <Metric label="Starter / Pro" value={d ? `${d.plan_mix.starter} / ${d.plan_mix.pro}` : null} testId="admin-plan-mix" />
      <Metric label="Monthly revenue (test)" value={d ? `$${d.mrr.toFixed(2)}` : null} testId="admin-mrr" />
    </div>
  );
};

const Health = () => {
  const api = useApi();
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/admin/automation").then((r) => setD(r.data)); }, [api]);
  if (!d) return null;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Metric label="Jobs (30 days)" value={d.total} testId="admin-jobs-total" />
        <Metric label="Verified rate" value={d.success_rate != null ? `${d.success_rate}%` : "–"} testId="admin-success-rate" />
        <Metric label="Avg. seconds" value={d.avg_seconds ?? "–"} />
        <Metric label="Needs attention" value={d.by_status.needs_attention || 0} />
      </div>
      <Card><p className="font-medium mb-3">Top issues</p>{d.top_issues.length ? d.top_issues.map((t) => <p key={t.reason} className="text-sm flex justify-between py-1"><span>{t.reason}</span><span className="text-muted-foreground">{t.count}</span></p>) : <p className="text-sm text-muted-foreground">None.</p>}</Card>
    </div>
  );
};

const Audit = () => {
  const api = useApi();
  const [rows, setRows] = useState([]);
  useEffect(() => { api.get("/admin/audit").then((r) => setRows(r.data)); }, [api]);
  return (
    <div className="rounded-2xl border bg-card divide-y" data-testid="admin-audit-log">
      {rows.map((r) => <div key={r.id} className="px-4 py-2.5 text-sm flex flex-wrap gap-x-4"><span className="text-muted-foreground w-40">{new Date(r.at).toLocaleString()}</span><span className="font-medium">{r.action}</span><span className="text-muted-foreground truncate">{r.actor_email}</span></div>)}
    </div>
  );
};

const Users = () => {
  const api = useApi();
  const [d, setD] = useState(null);
  const load = () => api.get("/admin/users").then((r) => setD(r.data));
  useEffect(() => { load(); }, []); // eslint-disable-line
  const setRole = async (id, role) => { try { await api.patch(`/admin/users/${id}/role`, { role }); load(); } catch (e) { toast.error(errMsg(e)); } };
  if (!d) return null;
  return (
    <div className="rounded-2xl border bg-card divide-y" data-testid="admin-users">
      {d.users.map((u) => (
        <div key={u.user_id} className="px-4 py-3 flex items-center justify-between gap-3">
          <div className="min-w-0"><p className="text-sm font-medium truncate">{u.email}</p><p className="text-xs text-muted-foreground">{u.plan_status === "active" ? u.plan : "no plan"}</p></div>
          <Select value={u.role} onValueChange={(v) => setRole(u.user_id, v)}>
            <SelectTrigger className="w-32" data-testid={`admin-role-${u.user_id}`}><SelectValue /></SelectTrigger>
            <SelectContent>{d.roles.map((r) => <SelectItem key={r} value={r}>{r === "member" ? "worker" : r}</SelectItem>)}</SelectContent>
          </Select>
        </div>
      ))}
    </div>
  );
};

export default function Admin() {
  const { me } = useMe();
  if (me.role !== "admin") return <Navigate to="/" replace />;
  const tabs = [["studio", "Skill Studio"], ["published", "Published"], ["formats", "Formats"], ["subs", "Subscriptions"], ["health", "Automation"], ["audit", "Audit log"], ["users", "Users"], ["compliance", "Compliance"]];
  return (
    <div>
      <PageHead title="Admin" />
      <Tabs defaultValue="studio">
        <div className="overflow-x-auto -mx-4 px-4 mb-6"><TabsList>{tabs.map(([k, l]) => <TabsTrigger key={k} value={k} data-testid={`admin-tab-${k}`}>{l}</TabsTrigger>)}</TabsList></div>
        <TabsContent value="studio"><SkillStudio embedded agentTest filter={(k) => k.kind === "entry"} /></TabsContent>
        <TabsContent value="published"><SkillStudio embedded filter={(k) => !!k.live_version} /></TabsContent>
        <TabsContent value="formats"><SkillStudio embedded filter={(k) => k.kind !== "entry"} /></TabsContent>
        <TabsContent value="subs"><Subs /></TabsContent>
        <TabsContent value="health"><Health /></TabsContent>
        <TabsContent value="audit"><Audit /></TabsContent>
        <TabsContent value="users"><Users /></TabsContent>
        <TabsContent value="compliance"><Compliance /></TabsContent>
      </Tabs>
    </div>
  );
}
