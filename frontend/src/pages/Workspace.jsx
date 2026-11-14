import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Plus, ExternalLink, ShieldCheck } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AgencyForm, EmrLoginForm, SignatureSaver } from "@/pages/Onboarding";
import { PLAN_CARDS } from "@/pages/Landing";
import { Card, PageHead } from "@/pages/_parts";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/lib/me";
import { ThemeToggle } from "@/components/layout/AppShell";

const Billing = () => {
  const api = useApi();
  const { me, reload } = useMe();
  const [q] = useSearchParams();
  const [info, setInfo] = useState(null);
  useEffect(() => { api.post("/billing/sync").then((r) => { setInfo(r.data); if (q.get("sync")) reload(); }).catch(() => {}); }, []); // eslint-disable-line
  const portal = async () => {
    try { const { data } = await api.post("/billing/portal", { origin_url: window.location.origin }); window.location.href = data.url; }
    catch (e) { toast.error(errMsg(e)); }
  };
  const plan = PLAN_CARDS.find((p) => p.id === (info?.plan || me.plan));
  return (
    <Card className="max-w-lg space-y-4" data-testid="billing-card">
      {me.role === "admin" && !me.plan ? <p className="text-sm">Administrator access — no plan needed.</p> : (
        <>
          <div className="flex items-end justify-between">
            <div><p className="text-sm text-muted-foreground">Current plan</p><p className="text-xl font-semibold" data-testid="billing-plan-name">{plan?.name || "None"}</p></div>
            {plan && <p className="text-sm"><span className="font-semibold">${plan.price}</span> / month</p>}
          </div>
          {info?.cancel_at_period_end && <p className="text-sm text-amber-600" data-testid="billing-cancel-note">Ends {new Date(info.period_end).toLocaleDateString()}. Your records stay.</p>}
          {info?.plan_status === "inactive" && <p className="text-sm text-rose-600">No active plan. Records are kept.</p>}
          <p className="text-sm text-muted-foreground">{me.notes_used} of {me.note_limit} AI notes used this month.</p>
          <Button onClick={portal} data-testid="billing-portal-btn"><ExternalLink className="h-4 w-4 mr-1.5" />Upgrade, downgrade or cancel</Button>
          <p className="text-xs text-muted-foreground">Pro+ is coming soon.</p>
        </>
      )}
    </Card>
  );
};

export default function Workspace() {
  const { me, reload } = useMe();
  const [q] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const [emrFor, setEmrFor] = useState(null);
  const [editing, setEditing] = useState(null);
  return (
    <div>
      <PageHead title="Workspace" />
      <Tabs defaultValue={q.get("tab") || "agencies"}>
        <TabsList className="mb-6 flex-wrap h-auto">
          {[["agencies", "Agencies"], ["signature", "Signature"], ["billing", "Billing"], ["settings", "Settings"]].map(([k, l]) => <TabsTrigger key={k} value={k} data-testid={`workspace-tab-${k}`}>{l}</TabsTrigger>)}
        </TabsList>
        <TabsContent value="agencies" className="space-y-3">
          {me.agencies.map((a) => (
            <Card key={a.id} className="flex flex-wrap items-center justify-between gap-3" data-testid={`agency-row-${a.id}`}>
              <div>
                <p className="font-medium">{a.name}</p>
                <p className="text-sm text-muted-foreground">{a.program_type} · {a.emr_name || a.emr_url}</p>
                <p className="text-xs mt-1 flex items-center gap-1.5">
                  {a.verified ? <span className="text-emerald-600 flex items-center gap-1"><ShieldCheck className="h-3.5 w-3.5" />Skill ready</span> : <span className="text-muted-foreground">AI agent, no skill yet</span>}
                  {me.is_pro && <span className="text-muted-foreground">· {a.emr_connected ? "EMR login saved" : "EMR login not saved"}</span>}
                </p>
              </div>
              <div className="flex gap-2">
                <Button variant="ghost" size="sm" onClick={() => setEditing(a)} data-testid={`agency-edit-${a.id}`}>Edit</Button>
                {me.is_pro && <Button variant="outline" size="sm" onClick={() => setEmrFor(a)} data-testid={`agency-emr-login-${a.id}`}>EMR login</Button>}
              </div>
            </Card>
          ))}
          {(!me.is_pro || me.agencies.length < 3) && <Button variant="outline" onClick={() => setAdding(true)} data-testid="add-agency-btn"><Plus className="h-4 w-4 mr-1" />Add agency</Button>}
          {me.is_pro && me.agencies.length >= 3 && <p className="text-xs text-muted-foreground">Pro includes up to 3 agency workspaces.</p>}
          {me.is_pro && <div className="flex gap-4 pt-4 text-sm"><Link className="text-primary" to="/browser" data-testid="workspace-browser-link">Cloud browser & queue</Link><Link className="text-primary" to="/skills" data-testid="workspace-skills-link">My skills</Link></div>}
        </TabsContent>
        <TabsContent value="signature"><Card className="max-w-lg"><p className="text-sm text-muted-foreground mb-4">{me.has_signature ? "A signature is saved. Draw a new one to replace it." : "Draw or upload your signature."}</p><SignatureSaver onSaved={reload} /></Card></TabsContent>
        <TabsContent value="billing"><Billing /></TabsContent>
        <TabsContent value="settings"><Card className="max-w-lg flex items-center justify-between"><span className="text-sm">Light / dark</span><ThemeToggle /></Card></TabsContent>
      </Tabs>
      <Dialog open={adding || !!editing} onOpenChange={(o) => { if (!o) { setAdding(false); setEditing(null); } }}>
        <DialogContent className="max-w-md"><DialogHeader><DialogTitle>{editing ? "Edit agency" : "Add agency"}</DialogTitle></DialogHeader>
          <AgencyForm key={editing?.id || "new"} initial={editing} onSaved={() => { setAdding(false); setEditing(null); reload(); }} />
        </DialogContent>
      </Dialog>
      <Dialog open={!!emrFor} onOpenChange={(o) => !o && setEmrFor(null)}>
        <DialogContent className="max-w-md"><DialogHeader><DialogTitle>EMR login · {emrFor?.name}</DialogTitle></DialogHeader>
          {emrFor && <EmrLoginForm agency={emrFor} onSaved={() => { setEmrFor(null); reload(); }} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}
