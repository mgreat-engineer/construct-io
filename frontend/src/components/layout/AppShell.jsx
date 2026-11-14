import { NavLink, Link, useLocation } from "react-router-dom";
import { UserButton } from "@clerk/react";
import { useState } from "react";
import { Home, Users, CalendarDays, FileText, Briefcase, PenLine, MonitorPlay, Sparkles, Shield, Moon, Sun, PanelLeftClose, PanelLeft } from "lucide-react";
import { useMe } from "@/lib/me";
import { useApi } from "@/lib/api";
import { cn } from "@/lib/utils";

const MAIN = [
  { to: "/", label: "Home", icon: Home, end: true },
  { to: "/clients", label: "Clients", icon: Users },
  { to: "/schedule", label: "Schedule", icon: CalendarDays },
  { to: "/notes", label: "Notes", icon: FileText },
  { to: "/workspace", label: "Workspace", icon: Briefcase },
];

export const ThemeToggle = ({ className }) => {
  const api = useApi();
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"));
  const toggle = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    setDark(next);
    api.patch("/me", { theme: next ? "dark" : "light" }).catch(() => {});
  };
  return (
    <button onClick={toggle} data-testid="theme-toggle-btn" className={cn("p-2 rounded-lg hover:bg-secondary text-muted-foreground", className)} aria-label="Toggle theme">
      {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </button>
  );
};

const SideLink = ({ item, collapsed }) => (
  <NavLink
    to={item.to} end={item.end} data-testid={`sidebar-link-${item.label.toLowerCase().replace(/\s/g, "-")}`}
    className={({ isActive }) => cn("flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
      isActive ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-secondary hover:text-foreground")}
  >
    <item.icon className="h-[18px] w-[18px] shrink-0" />
    {!collapsed && <span>{item.label}</span>}
  </NavLink>
);

export default function AppShell({ children }) {
  const { me } = useMe();
  const [collapsed, setCollapsed] = useState(false);
  const loc = useLocation();
  const extra = [
    ...(me?.is_pro ? [{ to: "/browser", label: "Cloud Browser", icon: MonitorPlay }, { to: "/skills", label: "Skills", icon: Sparkles }] : []),
    ...(me?.role === "admin" ? [{ to: "/admin", label: "Admin", icon: Shield }] : []),
  ];
  return (
    <div className="min-h-screen flex">
      <aside className={cn("hidden lg:flex flex-col border-r bg-card/60 sticky top-0 h-screen transition-[width] duration-200", collapsed ? "w-[72px]" : "w-60")} data-testid="desktop-sidebar">
        <div className="flex items-center justify-between px-4 h-16">
          {!collapsed && <Link to="/" className="text-lg font-semibold tracking-tight" data-testid="brand-link">notaBH<span className="text-primary">.</span></Link>}
          <button onClick={() => setCollapsed(!collapsed)} className="p-2 rounded-lg hover:bg-secondary text-muted-foreground" data-testid="sidebar-collapse-btn">
            {collapsed ? <PanelLeft className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        </div>
        <div className="px-3">
          <Link to="/write" data-testid="sidebar-write-note-btn" className="flex items-center justify-center gap-2 rounded-xl bg-primary text-primary-foreground py-2.5 text-sm font-medium hover:opacity-95 active:scale-[.99] transition-transform">
            <PenLine className="h-4 w-4" />{!collapsed && "Write a note"}
          </Link>
        </div>
        <nav className="flex-1 px-3 py-4 space-y-1">
          {[...MAIN, ...extra].map((i) => <SideLink key={i.to} item={i} collapsed={collapsed} />)}
        </nav>
        <div className={cn("flex items-center gap-2 p-4 border-t", collapsed && "flex-col")}>
          <UserButton />
          {!collapsed && <span className="text-xs text-muted-foreground truncate flex-1" data-testid="sidebar-plan">{me?.role === "admin" ? "Administrator" : me?.plan === "pro" ? "Pro" : "Starter"}</span>}
          <ThemeToggle />
        </div>
      </aside>

      <div className="flex-1 min-w-0">
        <header className="lg:hidden flex items-center justify-between px-4 h-14 border-b bg-card/80 backdrop-blur sticky top-0 z-30">
          <Link to="/" className="text-lg font-semibold tracking-tight">notaBH<span className="text-primary">.</span></Link>
          <div className="flex items-center gap-1">
            {extra.map((i) => (
              <Link key={i.to} to={i.to} className="p-2 rounded-lg text-muted-foreground hover:bg-secondary" data-testid={`mobile-top-link-${i.label.toLowerCase().replace(/\s/g, "-")}`}><i.icon className="h-4 w-4" /></Link>
            ))}
            <ThemeToggle />
            <UserButton />
          </div>
        </header>
        <main key={loc.pathname} className={cn(loc.pathname === "/browser" ? "max-w-none" : "max-w-6xl", "mx-auto px-4 sm:px-6 lg:px-10 py-6 lg:py-10 pb-nav", loc.pathname !== "/browser" && "fade-up")}>{children}</main>
      </div>

      <nav className="lg:hidden fixed bottom-0 inset-x-0 z-40 bg-white/90 dark:bg-[#161920]/90 backdrop-blur-md border-t pb-[env(safe-area-inset-bottom)]" data-testid="mobile-bottom-nav">
        <div className="flex items-end h-16 px-1">
          {MAIN.slice(0, 2).map((i) => <BottomLink key={i.to} item={i} />)}
          <div className="flex justify-center px-1">
            <Link to="/write" data-testid="mobile-write-note-btn" aria-label="Write a note" className="-mt-5 flex items-center justify-center rounded-full bg-primary text-primary-foreground h-14 w-14 shadow-lg shadow-indigo-500/30">
              <PenLine className="h-5 w-5" />
            </Link>
          </div>
          {MAIN.slice(2).map((i) => <BottomLink key={i.to} item={i} />)}
        </div>
      </nav>
    </div>
  );
}

const BottomLink = ({ item }) => (
  <NavLink to={item.to} end={item.end} data-testid={`bottom-nav-${item.label.toLowerCase()}`}
    className={({ isActive }) => cn("flex-1 flex flex-col items-center justify-center gap-1 h-16 text-[10.5px]", isActive ? "text-primary" : "text-muted-foreground")}>
    <item.icon className="h-5 w-5" />{item.label}
  </NavLink>
);
