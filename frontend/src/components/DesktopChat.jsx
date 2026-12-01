import { useEffect, useRef, useState } from "react";
import { ArrowUp, Square, Check, AlertCircle, Loader2, Lightbulb, MousePointer2, Play, ExternalLink, RefreshCw, Eye, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { StepShot } from "@/components/StepShot";
import { useDesktopAgent } from "@/lib/desktopAgent";
import { useMe } from "@/lib/me";
import { cn } from "@/lib/utils";

const STARTERS = ["Submit my next approved note", "Sign in to my EMR", "What is on this page?"];

const Line = ({ item, live }) => {
  if (item.role === "worker") return <div className="ml-10 rounded-2xl rounded-br-md bg-primary text-primary-foreground px-3.5 py-2 text-sm whitespace-pre-wrap" data-testid="chat-msg-worker">{item.text}</div>;
  if (item.role === "assistant") {
    return (
      <div className="text-sm leading-relaxed whitespace-pre-wrap" data-testid="chat-msg-assistant">
        {item.text}
        {item.learned && <p className="mt-1.5 flex items-start gap-1.5 text-xs text-amber-700" data-testid="chat-learned"><Lightbulb className="h-3.5 w-3.5 mt-0.5 shrink-0" />Remembered: {item.learned}</p>}
      </div>
    );
  }
  if (item.role === "skill") {
    return (
      <div className="rounded-xl border p-3 space-y-2" data-testid="chat-skill-card">
        <p className="text-sm font-medium flex items-center gap-1.5"><Sparkles className="h-4 w-4 text-primary" />{item.text}</p>
        <p className="text-xs text-muted-foreground">{item.steps.length} steps {item.how}. It is a draft: review and test it before it is used.</p>
        <ol className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
          {item.steps.map((s, i) => (
            <li key={i} className="text-xs" data-testid="chat-skill-step">
              <span className="font-medium">{i + 1}. {s.note || s.action}</span>
              {s.where?.at && <span className="text-muted-foreground"> · {s.where.at}{s.where.page ? `, ${s.where.page}` : ""}</span>}
              {s.why && <span className="block text-muted-foreground">Why: {s.why}</span>}
              {s.shot && <span className="mt-1 block"><StepShot sid={item.id} shot={s.shot} label={s.note} /></span>}
            </li>
          ))}
        </ol>
        <Button size="sm" variant="outline" onClick={() => window.notabhDesktop.openApp("/skills")} data-testid="chat-skill-open-btn">Review in Skills</Button>
      </div>
    );
  }
  const icon = item.role === "error" ? <AlertCircle className="h-3.5 w-3.5 text-rose-600" />
    : item.role === "ok" ? <Check className="h-3.5 w-3.5 text-emerald-600" />
      : item.role === "step" ? (live ? <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" /> : <MousePointer2 className="h-3.5 w-3.5 text-muted-foreground" />) : null;
  return (
    <p className={cn("flex items-start gap-2 text-xs", item.role === "error" ? "text-rose-700" : item.role === "ok" ? "text-emerald-700" : "text-muted-foreground")} data-testid={`chat-line-${item.role}`}>
      <span className="mt-0.5 w-3.5 shrink-0">{icon}</span><span>{item.text}</span>
    </p>
  );
};

export const DesktopChat = () => {
  const { me } = useMe();
  const { update, items, busy, job, waiting, ask, reply, stop, send, test, watching, watch, stopWatch, saveable, saveRun } = useDesktopAgent();
  const [q, setQ] = useState("");
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [items, busy, ask]);
  const submit = (text) => { if (send(text ?? q)) setQ(""); };
  const agencies = (me?.agencies || []).filter((a) => a.emr_login_url?.startsWith("https://"));

  return (
    <div className="h-screen flex flex-col bg-background" data-testid="desktop-runner">
      <header className="flex items-center justify-between px-4 h-12 border-b shrink-0">
        <p className="text-base font-semibold tracking-tight">notaBH<span className="text-primary">.</span></p>
        <div className="flex items-center gap-2">
          {waiting > 0 && <span className="text-xs text-muted-foreground whitespace-nowrap" data-testid="desktop-waiting">{waiting} waiting</span>}
          {me?.role !== "admin" ? null : watching ? <Button size="sm" variant="destructive" className="h-7 text-xs" onClick={stopWatch} data-testid="watch-stop-btn"><Square className="h-3 w-3 mr-1" />Stop ({watching.count})</Button>
            : <Button size="sm" variant="outline" className="h-7 text-xs" disabled={busy} onClick={watch} data-testid="watch-me-btn"><Eye className="h-3.5 w-3.5 mr-1" />Watch me</Button>}
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button size="sm" variant="outline" className="h-7 text-xs" data-testid="desktop-menu-btn">EMR</Button></DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {agencies.map((a) => <DropdownMenuItem key={a.id} onClick={() => window.notabhDesktop.openEmr(a.emr_login_url)} data-testid={`desktop-open-emr-${a.id}`}><ExternalLink className="h-3.5 w-3.5 mr-2" />Open {a.emr_name || a.name}</DropdownMenuItem>)}
              {me?.role === "admin" && <DropdownMenuItem disabled={busy || !!watching} onClick={test} data-testid="desktop-test-btn"><Play className="h-3.5 w-3.5 mr-2" />Run a skill self-test (admin)</DropdownMenuItem>}
              <DropdownMenuItem onClick={update} data-testid="desktop-update-btn"><RefreshCw className="h-3.5 w-3.5 mr-2" />Check for updates</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3" data-testid="chat-thread">
        {items.length === 0 && (
          <div className="pt-6 space-y-3" data-testid="chat-empty">
            <p className="text-xl font-semibold tracking-tight">What should I do in your EMR?</p>
            <p className="text-sm text-muted-foreground">Approved notes are entered here on their own. You can also tell me what to do, or ask about the page on the right.</p>
            {STARTERS.map((s) => <button key={s} onClick={() => submit(s)} className="block w-full text-left text-sm rounded-xl border px-3 py-2 transition-colors hover:bg-secondary" data-testid="chat-starter">{s}</button>)}
          </div>
        )}
        {items.map((it, i) => <Line key={i} item={it} live={busy && !ask && i === items.length - 1} />)}
        {busy && !ask && items[items.length - 1]?.role !== "step" && <p className="flex items-center gap-2 text-xs text-muted-foreground" data-testid="chat-thinking"><Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />Looking at the page…</p>}
        {ask && (
          <div className="rounded-xl border border-amber-300 bg-amber-500/10 p-3 space-y-2 text-sm" data-testid="chat-ask">
            <p>{ask.text}</p>
            <div className="flex gap-2">
              <Button size="sm" onClick={() => reply(true)} data-testid="chat-ask-yes">{ask.kind === "confirm" ? "Yes" : "Continue"}</Button>
              <Button size="sm" variant="outline" onClick={() => reply(false)} data-testid="chat-ask-no">{ask.kind === "confirm" ? "No, stop" : "Stop"}</Button>
            </div>
          </div>
        )}
        {saveable && !busy && me?.role === "admin" && <Button size="sm" variant="outline" onClick={saveRun} data-testid="save-as-skill-btn"><Sparkles className="h-3.5 w-3.5 mr-1.5" />Save as skill</Button>}
        {watching && <p className="flex items-center gap-2 text-xs text-rose-600" data-testid="watching-banner"><span className="h-2 w-2 rounded-full bg-rose-600 animate-pulse" />Watching your clicks. Sign-in boxes are skipped; on picture screens sign in before pressing Watch me.</p>}
        <div ref={end} />
      </div>

      <div className="p-3 shrink-0">
        {job && <p className="mb-2 text-xs text-muted-foreground" data-testid="desktop-status">Entering note for {job.client.first_name} {job.client.last_name}</p>}
        <div className="rounded-2xl border bg-card p-2 shadow-sm focus-within:border-primary transition-colors">
          <textarea rows={2} value={q} onChange={(e) => setQ(e.target.value)} disabled={busy} placeholder={watching ? "Explain what you're doing (optional)" : busy ? "Working… press stop to interrupt" : "Tell me what to do in your EMR"}
            className="w-full resize-none bg-transparent px-2 py-1 text-sm outline-none placeholder:text-muted-foreground disabled:opacity-60"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }} data-testid="chat-input" />
          <div className="flex justify-end">
            {busy ? <Button size="icon" variant="destructive" className="h-8 w-8 rounded-full" onClick={stop} aria-label="Stop" data-testid="chat-stop-btn"><Square className="h-3.5 w-3.5" /></Button>
              : <Button size="icon" className="h-8 w-8 rounded-full" onClick={() => submit()} disabled={!q.trim()} aria-label="Send" data-testid="chat-send-btn"><ArrowUp className="h-4 w-4" /></Button>}
          </div>
        </div>
      </div>
    </div>
  );
};
