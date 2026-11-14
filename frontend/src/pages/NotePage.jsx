import { useNavigate, useParams } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { NoteComposer } from "@/components/NoteComposer";
import { useApi } from "@/lib/api";

export default function NotePage() {
  const { id } = useParams();
  const api = useApi();
  const nav = useNavigate();
  const openSession = async (sid) => {
    const { data } = await api.post("/notes/open", { session_id: sid });
    nav(`/notes/${data.id}`, { replace: true });
  };
  return (
    <div className="max-w-3xl">
      <button onClick={() => nav(-1)} className="mb-6 text-sm text-muted-foreground flex items-center gap-1 hover:text-foreground" data-testid="note-back-btn"><ArrowLeft className="h-4 w-4" />Back</button>
      <NoteComposer key={id} noteId={id} onOpenSession={openSession} />
    </div>
  );
}
