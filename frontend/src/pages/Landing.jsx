import { useEffect, useState } from "react";
import { DownloadButtons } from "@/pages/Desktop";
import { API } from "@/lib/api";
import { Link } from "react-router-dom";
import { Check, ArrowRight, PenLine, MonitorPlay, Brain } from "lucide-react";
import { ThemeToggleStatic } from "@/pages/_parts";

export const PLAN_CARDS = [
  { id: "starter", name: "Starter", price: "50.98", features: ["Clients and client memory", "Scheduling", "AI notes and monthly summaries", "Up to 500 AI notes / month"] },
  { id: "pro", name: "Pro", price: "99.88", featured: true, features: ["Everything in Starter", "Cloud browser", "EMR auto-entry and signing", "Build skills for your EMR", "Up to 3 agency workspaces"] },
  { id: "proplus", name: "Pro+", price: "150.88", soon: true, features: ["Everything in Pro", "Runmila™: find your clients if they are in the hospital, in jail, deceased or anywhere else, all across America"] },
];

export const PlanCard = ({ p, action }) => (
  <div data-testid={`plan-card-${p.id}`} className={`relative rounded-2xl border p-6 bg-card flex flex-col ${p.featured ? "border-primary shadow-lg shadow-indigo-500/10" : ""} ${p.soon ? "opacity-70" : ""}`}>
    {p.soon && <span className="absolute top-4 right-4 text-[11px] rounded-full bg-secondary px-2 py-0.5 text-muted-foreground">Coming soon</span>}
    <p className="font-semibold">{p.name}</p>
    <p className="mt-3"><span className="text-3xl font-semibold tracking-tight">${p.price}</span><span className="text-sm text-muted-foreground"> / month</span></p>
    <ul className="mt-5 space-y-2.5 text-sm flex-1">
      {p.features.map((f) => <li key={f} className="flex gap-2"><Check className="h-4 w-4 text-primary mt-0.5 shrink-0" />{f}</li>)}
    </ul>
    <div className="mt-6">{action}</div>
  </div>
);

const DesktopLinks = () => {
  const [links, setLinks] = useState(null);
  useEffect(() => { fetch(`${API}/desktop/downloads`).then((r) => r.json()).then(setLinks).catch(() => {}); }, []);
  return links && (links.win || links.mac) ? <div className="basis-full w-full order-last"><DownloadButtons links={links} /></div> : null;
};

export default function Landing() {
  return (
    <div className="min-h-screen">
      <header className="max-w-6xl mx-auto flex items-center justify-between px-5 h-16">
        <span className="text-xl font-semibold tracking-tight">notaBH<span className="text-primary">.</span></span>
        <div className="flex items-center gap-2">
          <ThemeToggleStatic />
          <Link to="/sign-in" className="text-sm px-3 py-2 rounded-lg hover:bg-secondary" data-testid="landing-sign-in-btn">Sign in</Link>
          <Link to="/sign-up" className="text-sm px-4 py-2 rounded-xl bg-primary text-primary-foreground" data-testid="landing-get-started-btn">Get started</Link>
        </div>
      </header>
      <section className="max-w-6xl mx-auto px-5 pt-16 pb-20 grid lg:grid-cols-[1.2fr_1fr] gap-12 items-center">
        <div className="fade-up">
          <p className="text-sm text-primary font-medium">For behavioral health workers</p>
          <h1 className="mt-4 text-4xl sm:text-5xl lg:text-6xl font-semibold tracking-tight leading-[1.05]">Notes that know your clients.</h1>
          <p className="mt-6 text-base sm:text-lg text-muted-foreground max-w-xl">Tap a word. notaBH writes the complete, individualized note, and on Pro, enters and submits it in your EMR.</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link to="/sign-up" className="inline-flex items-center gap-2 rounded-xl bg-primary text-primary-foreground px-5 py-3 text-sm font-medium hover:opacity-95" data-testid="hero-get-started-btn">Start in minutes <ArrowRight className="h-4 w-4" /></Link>
            <DesktopLinks />
            <a href="#pricing" className="inline-flex items-center rounded-xl border px-5 py-3 text-sm font-medium hover:bg-secondary" data-testid="hero-pricing-link">Pricing</a>
          </div>
        </div>
        <div className="rounded-2xl border bg-card p-6 shadow-sm space-y-4 fade-up" style={{ animationDelay: ".1s" }}>
          <p className="text-sm text-muted-foreground">What did you work on with Maya today?</p>
          <div className="flex flex-wrap gap-2">
            {["Budgeting", "Coping skills", "Housing search"].map((c, i) => (
              <span key={c} className={`rounded-full px-3 py-1.5 text-xs font-medium border ${i === 0 ? "bg-primary text-white border-primary" : "bg-accent text-accent-foreground border-indigo-100 dark:border-indigo-900"}`}>{c}</span>
            ))}
          </div>
          <div className="rounded-xl bg-secondary/60 p-4 text-sm leading-relaxed text-foreground/80">Writer met with Maya at her apartment to continue work on her IRP goal of maintaining stable housing. Writer and Maya reviewed this month's bills and practiced…</div>
          <div className="flex items-center gap-2 text-xs text-muted-foreground"><span className="h-2 w-2 rounded-full bg-emerald-500" />Verified in EMR</div>
        </div>
      </section>
      <section className="max-w-6xl mx-auto px-5 grid sm:grid-cols-3 gap-4 pb-20">
        {[[Brain, "Learns each client", "Every approved note makes the next one more personal."], [PenLine, "From one word", "Tap, type or speak. Get a complete note."], [MonitorPlay, "Enters it for you", "A cloud browser logs in, enters and signs. Pro."]].map(([I, t, d]) => (
          <div key={t} className="rounded-2xl border bg-card p-6"><I className="h-5 w-5 text-primary" /><p className="mt-4 font-medium">{t}</p><p className="mt-1 text-sm text-muted-foreground">{d}</p></div>
        ))}
      </section>
      <section id="pricing" className="max-w-6xl mx-auto px-5 pb-24">
        <h2 className="text-2xl font-semibold tracking-tight">Pricing</h2>
        <div className="mt-8 grid md:grid-cols-3 gap-4">
          {PLAN_CARDS.map((p) => (
            <PlanCard key={p.id} p={p} action={p.soon ? <button disabled className="w-full rounded-xl border py-2.5 text-sm text-muted-foreground">Coming soon</button> :
              <Link to="/sign-up" data-testid={`landing-plan-${p.id}-btn`} className={`block text-center w-full rounded-xl py-2.5 text-sm font-medium ${p.featured ? "bg-primary text-primary-foreground" : "border hover:bg-secondary"}`}>Choose {p.name}</Link>} />
          ))}
        </div>
        <p className="mt-6 text-xs text-muted-foreground">Security safeguards are built in. notaBH is not yet HIPAA or SOC 2 certified; this preview uses fictional data and a demo EMR.</p>
      </section>
    </div>
  );
}
