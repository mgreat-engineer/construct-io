import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Send, Lightbulb, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useApi, errMsg } from "@/lib/api";
import { cn } from "@/lib/utils";

const SID_KEY = "notabh_assistant_session";
const sessionId = () => {
  let s = sessionStorage.getItem(SID_KEY);
  if (!s) { s = crypto.randomUUID(); sessionStorage.setItem(SID_KEY, s); }
  return s;
};
const STARTERS = ["What is on this page?", "Where do I start a new note here?", "What should I do next?"];

export const BrowserAssistant = () => {
  const api = useApi();
  const [msgs, setMsgs] = useState([]);
  const [facts, setFacts] = useState([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [showFacts, setShowFacts] = useState(false);
  const end = useRef(null);
  const loadFacts = useCallback(() => api.get("/browser/knowledge").then((r) => setFacts(r.data)).catch(() => {}), [api]);
  useEffect(() => {
    api.get(`/browser/chat?session_id=${sessionId()}`).then((r) => setMsgs(r.data)).catch(() => {});
    loadFacts();
  }, [api, loadFacts]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [msgs, busy]);
  const ask = async (text) => {
    const question = (text ?? q).trim();
    if (!question || busy) return;
    setQ("");
    setMsgs((m) => [...m, { role: "worker", text: question }]);
    setBusy(true);
    try {
      const { data } = await api.post("/browser/ask", { question, session_id: sessionId() });
      setMsgs((m) => [...m, { role: "assistant", text: data.answer, learned: data.learned?.text }]);
      if (data.learned) loadFacts();
    } catch (e) { toast.error(errMsg(e)); setMsgs((m) => m.slice(0, -1)); setQ(question); } finally { setBusy(false); }
  };
  const forget = async (id) => { await api.delete(`/browser/knowledge/${id}`).catch(() => {}); loadFacts(); };
  return (
    <div className="flex flex-col h-full min-h-0" data-testid="browser-assistant">
      <div className="flex-1 min-h-0 overflow-y-auto space-y-3 pr-1" data-testid="assistant-messages">
        {msgs.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">Ask about the page in the browser or about your work. Tell me how your EMR works and I'll remember it.</p>
            {STARTERS.map((s) => <button key={s} onClick={() => ask(s)} className="block w-full text-left text-sm rounded-xl border px-3 py-2 hover:bg-secondary" data-testid="assistant-starter">{s}</button>)}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={cn("text-sm rounded-2xl px-3 py-2 whitespace-pre-wrap", m.role === "worker" ? "bg-primary text-primary-foreground ml-6" : "bg-secondary mr-6")} data-testid={`assistant-msg-${m.role}`}>
            {m.text}
            {m.learned && <p className="mt-2 flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-300" data-testid="assistant-learned"><Lightbulb className="h-3.5 w-3.5 mt-0.5 shrink-0" />Remembered: {m.learned}</p>}
          </div>
        ))}
        {busy && <p className="text-sm text-muted-foreground" data-testid="assistant-thinking">Reading the page…</p>}
        <div ref={end} />
      </div>
      {facts.length > 0 && (
        <div className="mt-3 border-t pt-2">
          <button className="text-xs text-muted-foreground flex items-center gap-1.5" onClick={() => setShowFacts(!showFacts)} data-testid="assistant-facts-toggle"><Lightbulb className="h-3.5 w-3.5" />{facts.length} learned {facts.length === 1 ? "tip" : "tips"}</button>
          {showFacts && (
            <ul className="mt-2 space-y-1 max-h-32 overflow-y-auto" data-testid="assistant-facts">
              {facts.map((f) => (
                <li key={f.id} className="text-xs flex items-start justify-between gap-2"><span>{f.text}</span>
                  <button onClick={() => forget(f.id)} className="text-muted-foreground shrink-0" aria-label="Forget" data-testid={`assistant-forget-${f.id}`}><X className="h-3 w-3" /></button></li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="mt-3 flex items-end gap-2">
        <Textarea rows={2} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about this page or your work" className="resize-none text-sm"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} data-testid="assistant-input" />
        <Button size="icon" onClick={() => ask()} disabled={busy || !q.trim()} data-testid="assistant-send-btn"><Send className="h-4 w-4" /></Button>
      </div>
    </div>
  );
};
