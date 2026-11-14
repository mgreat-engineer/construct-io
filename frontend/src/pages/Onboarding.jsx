import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { SignaturePad } from "@/components/SignaturePad";
import { CloudBrowser } from "@/components/CloudBrowser";
import { PLAN_CARDS, PlanCard } from "@/pages/Landing";
import { Field } from "@/pages/_parts";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/lib/me";
import { Check } from "lucide-react";

export const AgencyForm = ({ onSaved, initial }) => {
  const api = useApi();
  const [f, setF] = useState(initial || { name: "", program_type: "PRP", emr_system: "nota_demo", emr_url: "" });
  const [busy, setBusy] = useState(false);
  const [emrs, setEmrs] = useState([]);
  useEffect(() => { api.get("/emrs").then((r) => setEmrs(r.data)).catch(() => {}); }, [api]);
  const save = async () => {
    if (!f.name.trim()) return toast.error("Add the agency name");
    setBusy(true);
    try {
      const { data } = initial ? await api.put(`/agencies/${initial.id}`, f) : await api.post("/agencies", f);
      onSaved(data);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <Field label="Agency name"><Input data-testid="agency-name-input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Program type">
        <Select value={f.program_type} onValueChange={(v) => setF({ ...f, program_type: v })}>
          <SelectTrigger data-testid="agency-program-select"><SelectValue /></SelectTrigger>
          <SelectContent>{["PRP", "Case Management", "Therapy", "Clinical Support"].map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}</SelectContent>
        </Select>
      </Field>
      <Field label="EMR">
        <Select value={f.emr_system} onValueChange={(v) => setF({ ...f, emr_system: v })}>
          <SelectTrigger data-testid="agency-emr-select"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="nota_demo">notaBH Demo EMR</SelectItem>
            {emrs.map((e) => <SelectItem key={e.key} value={e.key} data-testid={`agency-emr-option-${e.key}`}>{e.name}</SelectItem>)}
            <SelectItem value="other">Other EMR (enter login address)</SelectItem>
          </SelectContent>
        </Select>
      </Field>
      {f.emr_system === "other" && (
        <Field label="EMR login address"><Input data-testid="agency-emr-url-input" placeholder="https://" value={f.emr_url || ""} onChange={(e) => setF({ ...f, emr_url: e.target.value })} /></Field>
      )}
      <Button onClick={save} disabled={busy} data-testid="agency-save-btn" className="w-full">{busy ? "Saving…" : "Save agency"}</Button>
    </div>
  );
};

export const EmrLoginForm = ({ agency, onSaved }) => {
  const api = useApi();
  const [u, setU] = useState(agency.emr_username || "");
  const [p, setP] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (!u || !p) return toast.error("Enter your EMR username and password");
    setBusy(true);
    try { await api.put(`/agencies/${agency.id}/emr-login`, { username: u, password: p }); toast.success("EMR login saved"); onSaved?.(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3">
      <Field label="EMR username"><Input data-testid="emr-username-input" value={u} onChange={(e) => setU(e.target.value)} autoComplete="off" /></Field>
      <Field label="EMR password"><Input data-testid="emr-password-input" type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="new-password" /></Field>
      <p className="text-xs text-muted-foreground">Saved encrypted. Used only by your cloud browser.</p>
      <Button onClick={save} disabled={busy} data-testid="emr-login-save-btn">{busy ? "Saving…" : "Save EMR login"}</Button>
    </div>
  );
};

export const SignatureSaver = ({ onSaved }) => {
  const api = useApi();
  const [sig, setSig] = useState(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await api.put("/me/signature", { data_url: sig }); toast.success("Signature saved"); onSaved?.(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <SignaturePad onChange={setSig} />
      <Button onClick={save} disabled={!sig || busy} data-testid="signature-save-btn">{busy ? "Saving…" : "Save signature"}</Button>
    </div>
  );
};

const Steps = ({ steps, current }) => (
  <div className="flex items-center gap-2 mb-10">
    {steps.map((s, i) => (
      <div key={s} className="flex items-center gap-2">
        <span className={`h-7 w-7 rounded-full grid place-items-center text-xs font-medium ${i < current ? "bg-primary text-white" : i === current ? "border-2 border-primary text-primary" : "border text-muted-foreground"}`}>
          {i < current ? <Check className="h-3.5 w-3.5" /> : i + 1}
        </span>
        <span className={`hidden sm:inline text-sm ${i === current ? "font-medium" : "text-muted-foreground"}`}>{s}</span>
        {i < steps.length - 1 && <span className="w-6 h-px bg-border" />}
      </div>
    ))}
  </div>
);

export default function Onboarding() {
  const { me, reload } = useMe();
  const api = useApi();
  const nav = useNavigate();
  const [busy, setBusy] = useState("");
  const paid = me.plan_status === "active" || me.role === "admin";
  const pro = me.is_pro;
  const agency = me.agencies[0];
  const steps = ["Plan", "Agency", "Signature", ...(pro ? ["EMR login"] : [])];
  const current = !paid ? 0 : !agency ? 1 : !me.has_signature ? 2 : pro && !agency.emr_connected ? 3 : steps.length;

  useEffect(() => {
    if (paid && current === steps.length && !me.onboarded) api.post("/me/onboarded").then(reload).then(() => nav("/"));
    if (me.onboarded && paid) nav("/");
  }, [current]); // eslint-disable-line

  const choose = async (plan) => {
    setBusy(plan);
    try {
      const { data } = await api.post("/billing/checkout", { plan, origin_url: window.location.origin });
      window.location.href = data.checkout_url;
    } catch (e) { toast.error(errMsg(e)); setBusy(""); }
  };

  return (
    <div className="min-h-screen max-w-3xl mx-auto px-5 py-10">
      <p className="text-xl font-semibold tracking-tight mb-8">notaBH<span className="text-primary">.</span></p>
      <Steps steps={steps} current={current} />
      {current === 0 && (
        <div className="fade-up">
          <h1 className="text-2xl font-semibold tracking-tight">Pick a plan</h1>
          <p className="text-sm text-muted-foreground mt-1">Test mode. Use card 4242 4242 4242 4242.</p>
          <div className="mt-6 grid md:grid-cols-3 gap-4">
            {PLAN_CARDS.map((p) => <PlanCard key={p.id} p={p} action={p.soon ? <Button disabled variant="outline" className="w-full">Coming soon</Button> :
              <Button data-testid={`choose-plan-${p.id}-btn`} className="w-full" variant={p.featured ? "default" : "outline"} disabled={!!busy} onClick={() => choose(p.id)}>{busy === p.id ? "Opening…" : `Choose ${p.name}`}</Button>} />)}
          </div>
        </div>
      )}
      {current === 1 && (
        <div className="fade-up max-w-md">
          <h1 className="text-2xl font-semibold tracking-tight mb-6">Add your agency</h1>
          <AgencyForm onSaved={reload} />
        </div>
      )}
      {current === 2 && (
        <div className="fade-up max-w-lg">
          <h1 className="text-2xl font-semibold tracking-tight">Your signature</h1>
          <p className="text-sm text-muted-foreground mt-1 mb-6">Saved once. Used when you approve a note.</p>
          <SignatureSaver onSaved={reload} />
        </div>
      )}
      {current === 3 && (
        <div className="fade-up">
          <h1 className="text-2xl font-semibold tracking-tight">Log into {agency.emr_name || "your EMR"}</h1>
          <p className="text-sm text-muted-foreground mt-1 mb-6">
            {agency.emr_system === "nota_demo" ? "Demo EMR: choose any username and password — the account is created on first sign-in." : "Save your login so notaBH can sign in by itself."}
          </p>
          <div className="grid lg:grid-cols-[320px_1fr] gap-6">
            <EmrLoginForm agency={agency} onSaved={reload} />
            <div className="hidden lg:block"><CloudBrowser compact /></div>
          </div>
        </div>
      )}
    </div>
  );
}
