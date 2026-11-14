import { useState } from "react";
import { Moon, Sun } from "lucide-react";
import { cn } from "@/lib/utils";

export const ThemeToggleStatic = () => {
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"));
  return (
    <button data-testid="landing-theme-toggle" className="p-2 rounded-lg hover:bg-secondary text-muted-foreground"
      onClick={() => { document.documentElement.classList.toggle("dark", !dark); setDark(!dark); }}>
      {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </button>
  );
};

export const PageHead = ({ title, sub, actions }) => (
  <div className="flex flex-wrap items-end justify-between gap-4 mb-8">
    <div>
      <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight" data-testid="page-title">{title}</h1>
      {sub && <p className="mt-1 text-sm text-muted-foreground">{sub}</p>}
    </div>
    {actions && <div className="flex gap-2 flex-wrap">{actions}</div>}
  </div>
);

export const Card = ({ className, children, ...p }) => (
  <div className={cn("rounded-2xl border bg-card p-5", className)} {...p}>{children}</div>
);

export const Empty = ({ children, testId }) => (
  <div data-testid={testId} className="rounded-2xl border border-dashed p-10 text-center text-sm text-muted-foreground">{children}</div>
);

export const Field = ({ label, children, className }) => (
  <label className={cn("block space-y-1.5", className)}>
    <span className="text-sm font-medium">{label}</span>
    {children}
  </label>
);
