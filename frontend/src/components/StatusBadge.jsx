import { cn } from "@/lib/utils";

const MAP = {
  draft: ["Draft", "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800"],
  approved: ["Approved", "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800"],
  ready: ["Ready", "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800"],
  queued: ["Queued", "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700"],
  running: ["Entering", "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800"],
  paused: ["Paused", "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700"],
  needs_input: ["Needs your code", "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800"],
  entered: ["Entered", "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800"],
  signed: ["Signed", "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800"],
  verified: ["Verified", "bg-emerald-600/15 text-emerald-800 dark:text-emerald-200 border-emerald-300 dark:border-emerald-700"],
  failed: ["Failed", "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800"],
  needs_attention: ["Needs attention", "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800"],
  no_skill: ["EMR not verified", "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700"],
  not_connected: ["EMR not connected", "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700"],
  cancelled: ["Cancelled", "bg-slate-500/10 text-slate-500 border-slate-200 dark:border-slate-700"],
  not_started: ["Not started", "bg-slate-500/10 text-slate-500 border-slate-200 dark:border-slate-700"],
  published: ["Published", "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800"],
  live: ["Live", "bg-emerald-600/15 text-emerald-800 dark:text-emerald-200 border-emerald-300 dark:border-emerald-700"],
  passed: ["Passed", "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800"],
  not_run: ["Not run", "bg-slate-500/10 text-slate-500 border-slate-200 dark:border-slate-700"],
  tested: ["Tested", "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800"],
  active: ["Active", "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800"],
};

export const StatusBadge = ({ status, className, testId }) => {
  const [label, cls] = MAP[status] || [status, MAP.queued[1]];
  return (
    <span data-testid={testId} className={cn("inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", cls, className)}>
      {label}
    </span>
  );
};
