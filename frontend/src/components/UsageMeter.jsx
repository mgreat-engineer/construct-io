import { Progress } from "@/components/ui/progress";
import { useMe } from "@/lib/me";
import { cn } from "@/lib/utils";

export const UsageMeter = ({ className }) => {
  const { me } = useMe();
  const used = me.notes_used || 0, limit = me.note_limit || 0;
  if (!limit) return null;
  const pct = Math.min(100, Math.round((100 * used) / limit));
  const left = Math.max(0, limit - used);
  const d = new Date();
  const resets = new Date(d.getFullYear(), d.getMonth() + 1, 1).toLocaleDateString(undefined, { month: "long", day: "numeric" });
  const tone = left === 0 ? "text-rose-600" : pct >= 80 ? "text-amber-600" : "text-muted-foreground";
  return (
    <div className={cn("space-y-2", className)} data-testid="usage-meter">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-sm font-medium">AI notes this month</p>
        <p className="text-sm" data-testid="usage-meter-count"><span className="font-semibold">{used}</span> of {limit}</p>
      </div>
      <Progress value={pct} className={cn("h-2", left === 0 ? "[&>div]:bg-rose-600" : pct >= 80 && "[&>div]:bg-amber-500")} data-testid="usage-meter-bar" />
      <p className={cn("text-xs", tone)} data-testid="usage-meter-note">
        {left === 0 ? `You've reached this month's limit. New AI notes start again on ${resets}.` : `${left} left. Resets on ${resets}.`}
      </p>
    </div>
  );
};

export const LimitWarning = () => {
  const { me } = useMe();
  const limit = me.note_limit || 0, left = Math.max(0, limit - (me.notes_used || 0));
  if (!limit || left >= 25) return null;
  const d = new Date();
  const resets = new Date(d.getFullYear(), d.getMonth() + 1, 1).toLocaleDateString(undefined, { month: "long", day: "numeric" });
  return (
    <p className={cn("rounded-xl border px-4 py-3 text-sm", left === 0 ? "border-rose-300 bg-rose-500/10 text-rose-700" : "border-amber-300 bg-amber-500/10 text-amber-800")} data-testid="limit-warning">
      {left === 0 ? `You've used all ${limit} AI notes for this month. You can still type and approve notes yourself. AI writing starts again on ${resets}.`
        : `${left} AI ${left === 1 ? "note" : "notes"} left this month. The count resets on ${resets}.`}
    </p>
  );
};
