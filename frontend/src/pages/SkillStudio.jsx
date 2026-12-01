import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, Trash2, Circle, Square, Wand2, FlaskConical, Upload, ArrowUp, ArrowDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { CloudBrowser } from "@/components/CloudBrowser";
import { StressPanel, PublishedHistory } from "@/components/SkillExtras";
import { StatusBadge } from "@/components/StatusBadge";
import { StepShot } from "@/components/StepShot";
import { AgentPanel } from "@/pages/BrowserPage";
import { Card, Empty, Field, PageHead } from "@/pages/_parts";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/lib/me";

const ACTIONS = ["goto", "login", "fill", "click", "select", "check", "upload_signature", "wait_text", "find_client", "check_duplicate", "verify_field", "verify_saved", "see_click", "see_type", "see_key"];
const KIND = { entry: "Note entry", format: "Note format", summary: "Monthly summary" };

const StepsEditor = ({ steps, onChange, readonly, sid }) => {
  const set = (i, patch) => onChange(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const move = (i, d) => { const a = [...steps]; [a[i], a[i + d]] = [a[i + d], a[i]]; onChange(a); };
  return (
    <div className="space-y-2" data-testid="steps-editor">
      {steps.map((s, i) => (
        <div key={i} className="rounded-xl border p-3 grid grid-cols-[28px_1fr] gap-2 items-start" data-testid={`step-row-${i}`}>
          <span className="text-xs text-muted-foreground pt-2">{i + 1}</span>
          <div className="space-y-2 min-w-0">
            <div className="flex gap-2">
              <Select value={s.action} onValueChange={(v) => set(i, { action: v })} disabled={readonly}>
                <SelectTrigger className="w-44 h-9" data-testid={`step-action-${i}`}><SelectValue /></SelectTrigger>
                <SelectContent>{ACTIONS.map((a) => <SelectItem key={a} value={a}>{a}</SelectItem>)}</SelectContent>
              </Select>
              <Input className="h-9" value={s.note || ""} placeholder="Description" onChange={(e) => set(i, { note: e.target.value })} readOnly={readonly} data-testid={`step-note-${i}`} />
              {!readonly && <>
                <Button size="icon" variant="ghost" className="h-9 w-9" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></Button>
                <Button size="icon" variant="ghost" className="h-9 w-9" disabled={i === steps.length - 1} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></Button>
                <Button size="icon" variant="ghost" className="h-9 w-9" onClick={() => onChange(steps.filter((_, j) => j !== i))} data-testid={`step-remove-${i}`}><Trash2 className="h-4 w-4" /></Button>
              </>}
            </div>
            {!["login", "find_client", "check_duplicate", "verify_saved"].includes(s.action) && (
              <div className="grid sm:grid-cols-2 gap-2">
                {!["goto", "wait_text", "see_type", "see_key"].includes(s.action) && <Input className="h-9" placeholder="Target label / button" value={s.target || ""} onChange={(e) => set(i, { target: e.target.value })} readOnly={readonly} data-testid={`step-target-${i}`} />}
                {["goto", "fill", "select", "wait_text", "verify_field", "see_type", "see_key"].includes(s.action) && <Input className="h-9" placeholder="Value or {{template}}" value={s.value || ""} onChange={(e) => set(i, { value: e.target.value })} readOnly={readonly} data-testid={`step-value-${i}`} />}
              </div>
            )}
            {s.shot && sid && <StepShot sid={sid} shot={s.shot} label={s.note} />}
            {(s.why !== undefined || s.where) && (
              <div className="space-y-1">
                <Input className="h-9" placeholder="Why this step is needed" value={s.why || ""} onChange={(e) => set(i, { why: e.target.value })} readOnly={readonly} data-testid={`step-why-${i}`} />
                {s.where?.at && <p className="text-xs text-muted-foreground" data-testid={`step-where-${i}`}>Where: {s.where.at} of the screen{s.where.page ? `, page “${s.where.page}”` : ""}</p>}
              </div>
            )}
          </div>
        </div>
      ))}
      {!readonly && <Button variant="outline" size="sm" onClick={() => onChange([...steps, { action: "click", target: "", note: "" }])} data-testid="step-add-btn"><Plus className="h-4 w-4 mr-1" />Step</Button>}
    </div>
  );
};

const SkillEditor = ({ skill, reload }) => {
  const api = useApi();
  const { me } = useMe();
  const [s, setS] = useState(skill);
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState("");
  const [rec, setRec] = useState(false);
  const [testJob, setTestJob] = useState(null);
  const [sample, setSample] = useState("");
  const [stressOk, setStressOk] = useState(false);
  useEffect(() => setS(skill), [skill]);
  const isAdminSkill = me.role === "admin" && skill.owner === "admin";
  const canStress = skill.kind === "entry" && skill.emr_key === "nota-demo";
  const ro = !!skill.readonly;
  const isEntry = s.kind === "entry";
  const real = isEntry && skill.emr_key !== "nota-demo";
  const wrap = (k, fn) => async () => { setBusy(k); try { await fn(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(""); } };
  const save = wrap("save", async () => { await api.put(`/skills/${s.id}`, { name: s.name, kind: s.kind, description: s.description, steps: s.steps, instructions: s.instructions, program: s.program }); toast.success("Saved as new version"); reload(); });
  const teach = wrap("teach", async () => {
    const { data } = await api.post(`/skills/${s.id}/teach`, { description: desc, use_screen: isEntry });
    setS({ ...s, ...(data.steps ? { steps: data.steps } : { instructions: data.instructions }), description: desc || s.description });
    toast.success("Review, then save");
  });
  const recStart = wrap("rec", async () => { await api.post("/browser/record/start"); setRec(true); });
  const recStop = wrap("rec", async () => { const { data } = await api.post("/browser/record/stop"); setRec(false); setS({ ...s, steps: [...data.steps] }); toast.success(`${data.steps.length} steps recorded`); });
  const test = wrap("test", async () => {
    const { data } = await api.post(`/skills/${s.id}/test`, { runs: 1 });
    if (data.sample) { setSample(data.sample); reload(); } else setTestJob(data.job_ids[0]);
  });
  const publish = wrap("pub", async () => { await api.post(`/skills/${s.id}/publish`); toast.success("Published to every worker on this EMR"); reload(); });
  const activate = wrap("pub", async () => { await api.post(`/skills/${s.id}/activate`); toast.success("Active for your notes"); reload(); });
  const remove = wrap("del", async () => { await api.delete(`/skills/${s.id}`); toast.success("Deleted"); reload(true); });
  const last = (skill.test_runs || []).slice(-1)[0];

  return (
    <div className="space-y-6" data-testid="skill-editor">
      {real && isAdminSkill && (
        <div className="rounded-xl border p-4 text-sm space-y-1" data-testid="skill-supervised">
          <p className="font-medium">Supervised runs on the real EMR: <span data-testid="skill-supervised-count">{Math.min(skill.supervised_ok || 0, 3)} of 3</span>{skill.program ? ` · ${skill.program} only` : " · all roles"}</p>
          <p className="text-muted-foreground">To run one, approve one of your own notes for an agency on this EMR and open the Workspace. The agent asks before every Save and Sign. A failed check starts the count again; so does editing the skill. After 3 clean runs you can publish.</p>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3 justify-between">
        <div className="flex items-center gap-2"><StatusBadge status={skill.status} testId="skill-status" /><span className="text-xs text-muted-foreground" data-testid="skill-version-label">v{skill.version} · {skill.emr_key === "nota-demo" ? "notaBH Demo EMR" : skill.emr_key}{skill.live_version ? ` · live v${skill.live_version}` : ""}</span></div>
        {!ro && <div className="flex gap-2">
          {!skill.published_snapshot && !skill.seed && <Button variant="ghost" onClick={remove} disabled={!!busy} data-testid="skill-delete-btn"><Trash2 className="h-4 w-4" /></Button>}
          <Button variant="outline" onClick={save} disabled={!!busy} data-testid="skill-save-btn">{busy === "save" ? "Saving…" : "Save"}</Button>
          <Button variant="outline" onClick={test} disabled={!!busy} data-testid="skill-test-btn"><FlaskConical className="h-4 w-4 mr-1" />{busy === "test" ? "Testing…" : "Test"}</Button>
          {isAdminSkill ? <Button onClick={publish} disabled={!!busy || (real ? (skill.supervised_ok || 0) < 3 : !skill.last_test_passed || (isEntry && !stressOk))} title={real ? "Needs 3 clean supervised runs on the real EMR" : isEntry && !stressOk ? "Pass the test and all four stress tests first" : ""} data-testid="skill-publish-btn"><Upload className="h-4 w-4 mr-1" />Publish</Button>
            : <Button onClick={activate} disabled={!!busy} data-testid="skill-activate-btn">Activate</Button>}
        </div>}
      </div>
      {last && <p className="text-xs text-muted-foreground" data-testid="skill-last-test">Last test: {last.passed ? "passed" : "failed"} · v{last.version} · {new Date(last.at).toLocaleString()}</p>}
      {!ro && <Field label="Name"><Input value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} data-testid="skill-name-input" /></Field>}
      {!ro && (
        <Card className="space-y-3">
          <p className="font-medium">1 · Teach</p>
          <Textarea rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} placeholder={isEntry ? "Describe the steps in plain words" : "Describe the format"} data-testid="skill-teach-input" />
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={teach} disabled={!!busy || !desc.trim()} data-testid="skill-teach-btn"><Wand2 className="h-4 w-4 mr-1" />{busy === "teach" ? "Working…" : isEntry ? "Turn into steps" : "Turn into format"}</Button>
            {isEntry && (rec ? <Button variant="destructive" onClick={recStop} data-testid="skill-record-stop-btn"><Square className="h-4 w-4 mr-1" />Stop recording</Button>
              : <Button variant="outline" onClick={recStart} data-testid="skill-record-start-btn"><Circle className="h-4 w-4 mr-1 text-rose-500" />Record in browser</Button>)}
          </div>
        </Card>
      )}
      {isEntry ? (
        <div className={`grid gap-6 ${!ro ? "xl:grid-cols-2" : ""}`}>
          <StepsEditor steps={s.steps || []} onChange={(steps) => setS({ ...s, steps })} readonly={ro} sid={s.id} />
          {!ro && <div className="space-y-4"><CloudBrowser compact />{testJob && <Card><p className="font-medium mb-3">2 · Test run</p><AgentPanel jobId={testJob} /></Card>}
            {canStress && <StressPanel skill={skill} onStatus={setStressOk} onJob={setTestJob} />}</div>}
        </div>
      ) : (
        <Textarea rows={10} value={s.instructions || ""} readOnly={ro} onChange={(e) => setS({ ...s, instructions: e.target.value })} data-testid="skill-instructions-input" />
      )}
      {sample && <Card><p className="font-medium mb-2">Sample</p><p className="text-sm whitespace-pre-wrap" data-testid="skill-sample-output">{sample}</p></Card>}
      {isAdminSkill && <PublishedHistory skill={skill} reload={reload} />}
      {(skill.versions || []).length > 0 && <p className="text-xs text-muted-foreground">History: {skill.versions.map((v) => `v${v.version}`).join(", ")}</p>}
    </div>
  );
};

export default function SkillStudio({ filter, embedded, agentTest }) {
  const api = useApi();
  const { me } = useMe();
  const [skills, setSkills] = useState([]);
  const [sel, setSel] = useState(null);
  const [agentJob, setAgentJob] = useState(null);
  const tryAgent = async () => {
    try { const { data } = await api.post("/skills/agent-test"); setSel(null); setAgentJob(data.job_id); } catch (e) { toast.error(errMsg(e)); }
  };
  const [creating, setCreating] = useState(false);
  const [nf, setNf] = useState({ name: "", kind: "entry", emr_key: "" });
  const load = useCallback((clear) => api.get("/skills").then((r) => { setSkills(r.data); setSel((x) => (clear === true ? null : x && r.data.find((k) => k.id === x.id))); }), [api]);
  useEffect(() => { load(); }, [load]);
  const shown = skills.filter(filter || (() => true));
  const [emrs, setEmrs] = useState([]);
  const [waiting, setWaiting] = useState([]);
  useEffect(() => {
    api.get("/emrs").then((r) => setEmrs(r.data)).catch(() => {});
    api.get("/skills/waiting").then((r) => setWaiting(r.data)).catch(() => {});
  }, [api]);
  const create = async () => {
    try {
      const { data } = await api.post("/skills", { ...nf, emr_key: nf.emr_key || undefined });
      setCreating(false); await load(); setSel(data);
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div>
      {!embedded && <PageHead title="Skills" sub="One submission skill per EMR, used by every worker on it" />}
      {waiting.length > 0 && (
        <div className="mb-6 rounded-xl border border-amber-300 bg-amber-500/10 p-4 text-sm" data-testid="skills-waiting">
          <p className="font-medium">Workers' notes are waiting for a skill</p>
          {waiting.map((w) => <p key={w.emr_key + w.program} className="text-muted-foreground">{w.emr_name} ({w.program || "any role"}): {w.count} {w.count === 1 ? "note" : "notes"}, last on {new Date(w.last_at).toLocaleDateString()}</p>)}
        </div>
      )}
      <div className="grid lg:grid-cols-[280px_1fr] gap-6">
        <div className="space-y-2">
          <Button className="w-full" variant="outline" onClick={() => setCreating(true)} data-testid="skill-new-btn"><Plus className="h-4 w-4 mr-1" />New skill</Button>
          {agentTest && <Button className="w-full" variant="ghost" onClick={tryAgent} data-testid="agent-test-btn"><Wand2 className="h-4 w-4 mr-1" />Try AI agent, no skill</Button>}
          {shown.map((k) => (
            <button key={k.id} onClick={() => { setAgentJob(null); setSel(k); }} data-testid={`skill-item-${k.id}`}
              className={`w-full text-left rounded-xl border px-4 py-3 ${sel?.id === k.id ? "border-primary bg-accent/40" : "bg-card hover:border-primary/40"}`}>
              <p className="text-sm font-medium">{k.name}</p>
              <div className="flex items-center gap-2 mt-1"><span className="text-xs text-muted-foreground">{KIND[k.kind]}</span><StatusBadge status={k.readonly ? "published" : k.status} /></div>
            </button>
          ))}
        </div>
        <div>{sel ? <SkillEditor key={sel.id} skill={sel} reload={load} /> : agentJob ? (
          <div className="grid xl:grid-cols-2 gap-6" data-testid="agent-test-view"><CloudBrowser compact /><Card><p className="font-medium mb-3">AI agent on the Demo EMR, no skill</p><AgentPanel jobId={agentJob} /></Card></div>
        ) : <Empty testId="skill-none-selected">Choose a skill.</Empty>}</div>
      </div>
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="max-w-md"><DialogHeader><DialogTitle>New skill</DialogTitle></DialogHeader>
          <div className="space-y-4">
            <Field label="Name"><Input value={nf.name} onChange={(e) => setNf({ ...nf, name: e.target.value })} data-testid="new-skill-name-input" /></Field>
            <Field label="EMR">
              <Select value={nf.emr_key} onValueChange={(v) => setNf({ ...nf, emr_key: v })}>
                <SelectTrigger data-testid="new-skill-emr-select"><SelectValue placeholder="Choose the EMR" /></SelectTrigger>
                <SelectContent>
                  {emrs.map((e) => <SelectItem key={e.emr_key} value={e.emr_key}>{e.name}</SelectItem>)}
                  <SelectItem value="nota-demo">Practice EMR (admin tests only)</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            <Field label="Worker role this version is for">
              <Select value={nf.program || "all"} onValueChange={(v) => setNf({ ...nf, program: v === "all" ? null : v })}>
                <SelectTrigger data-testid="new-skill-role-select"><SelectValue /></SelectTrigger>
                <SelectContent>{["all", "PRP", "Case Management", "Therapy", "Clinical Support"].map((r) => <SelectItem key={r} value={r}>{r === "all" ? "All roles" : r}</SelectItem>)}</SelectContent>
              </Select>
            </Field>
            <Button className="w-full" onClick={create} disabled={!nf.name.trim() || !nf.emr_key} data-testid="new-skill-create-btn">Create</Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
