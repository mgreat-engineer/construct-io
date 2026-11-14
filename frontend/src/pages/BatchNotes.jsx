import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ChevronDown, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { NoteComposer } from "@/components/NoteComposer";
import { MonthPlan } from "@/pages/ClientProfile";
import { PageHead, Empty } from "@/pages/_parts";
import { useApi, thisMonth } from "@/lib/api";
import { useMe } from "@/lib/me";

export default function BatchNotes() {
  const api = useApi();
  const { me } = useMe();
  const [clients, setClients] = useState([]);
  const [picked, setPicked] = useState(me.batch_clients || []);
  const [picking, setPicking] = useState(!(me.batch_clients || []).length);
  const [openClient, setOpenClient] = useState(null);
  const [noteId, setNoteId] = useState(null);
  const [tick, setTick] = useState(0);
  const month = thisMonth();
  useEffect(() => { api.get("/clients").then((r) => setClients(r.data)); }, [api]);
  const savePick = async () => {
    if (!picked.length) return toast.error("Pick at least one client");
    await api.patch("/me", { batch_clients: picked });
    setPicking(false);
  };
  const openNote = async (body) => {
    const { data } = await api.post("/notes/open", body.kind ? body : { session_id: body.session_id });
    setNoteId(data.id);
  };
  const list = clients.filter((c) => picked.includes(c.id));

  if (picking) return (
    <div className="max-w-2xl">
      <PageHead title="Write multiple notes" sub="Pick clients" />
      {clients.length === 0 ? <Empty>Add clients first.</Empty> : (
        <div className="space-y-2">
          {clients.map((c) => (
            <label key={c.id} className="flex items-center gap-3 rounded-2xl border bg-card px-5 py-4 cursor-pointer" data-testid={`batch-pick-${c.id}`}>
              <Checkbox checked={picked.includes(c.id)} onCheckedChange={(v) => setPicked(v ? [...picked, c.id] : picked.filter((x) => x !== c.id))} data-testid={`batch-pick-checkbox-${c.id}`} />
              <span className="flex-1 font-medium">{c.first_name} {c.last_name}</span>
              <span className="text-xs text-muted-foreground">{c.notes_done}/{c.slots}</span>
            </label>
          ))}
          <Button className="mt-4" onClick={savePick} data-testid="batch-start-btn">Start</Button>
        </div>
      )}
    </div>
  );

  return (
    <div>
      <PageHead title="Write multiple notes" actions={<Button variant="outline" onClick={() => setPicking(true)} data-testid="batch-change-clients-btn">Change clients</Button>} />
      <div className="grid lg:grid-cols-[360px_1fr] gap-6">
        <div className="space-y-3">
          {list.map((c) => (
            <div key={c.id} className="rounded-2xl border bg-card" data-testid={`batch-client-${c.id}`}>
              <button className="w-full flex items-center justify-between px-5 py-4" onClick={() => setOpenClient(openClient === c.id ? null : c.id)} data-testid={`batch-client-toggle-${c.id}`}>
                <span className="font-medium">{c.first_name} {c.last_name}</span>
                <ChevronDown className={`h-4 w-4 transition-transform ${openClient === c.id ? "rotate-180" : ""}`} />
              </button>
              {openClient === c.id && <div className="px-3 pb-3"><MonthPlan clientId={c.id} month={month} onOpenNote={openNote} refreshKey={tick} /></div>}
            </div>
          ))}
        </div>
        <div className={noteId ? "fixed inset-0 z-50 bg-background overflow-y-auto p-4 lg:static lg:p-0 lg:bg-transparent lg:z-auto" : "hidden lg:block"}>
          {noteId ? (
            <>
              <button className="lg:hidden mb-4 text-sm flex items-center gap-1 text-muted-foreground" onClick={() => { setNoteId(null); setTick(tick + 1); }} data-testid="batch-close-note-btn"><X className="h-4 w-4" />Close</button>
              <NoteComposer key={noteId} noteId={noteId} onOpenSession={(sid) => openNote({ session_id: sid })} onChanged={() => setTick((t) => t + 1)} />
            </>
          ) : <Empty testId="batch-empty-editor">Open a client and choose a date.</Empty>}
        </div>
      </div>
    </div>
  );
}
