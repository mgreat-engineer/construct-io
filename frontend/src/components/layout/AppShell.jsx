import { NavLink, Link, useLocation, useNavigate } from "react-router-dom";
import { UserButton } from "@clerk/react";
import { useState } from "react";
import { Home, Users, CalendarDays, FileText, Briefcase, PenLine, Settings, Sparkles, Shield, Moon, Sun, PanelLeftClose, PanelLeft } from "lucide-react";
import { useMe } from "@/lib/me";
import { useApi } from "@/lib/api";
import { cn } from "@/lib/utils";

const MAIN = [
  { to: "/", label: "Home", icon: Home, end: true },
  { to: "/clients", label: "Clients", icon: Users },
  { to: "/schedule", label: "Schedule", icon: CalendarDays },
  { to: "/notes", label: "Notes", icon: FileText },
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
  const navigate = useNavigate();
  // The workspace (assistant + EMR browser) lives in the desktop app and opens only to submit notes.
  const openWorkspace = () => (window.notabhDesktop ? window.notabhDesktop.workspace(true) : navigate("/desktop"));
  const extra = [
    ...(me?.role === "admin" ? [{ to: "/skills", label: "Skills", icon: Sparkles }] : []),
    { to: "/settings", label: "Settings", icon: Settings },
    ...(me?.role === "admin" ? [{ to: "/admin", label: "Admin", icon: Shield }] : []),
  ];
  return (
    <div className="min-h-screen flex">
      <aside className={cn("flex shrink-0 flex-col border-r bg-card/60 sticky top-0 h-screen transition-[width] duration-200", collapsed ? "w-[72px]" : "w-60")} data-testid="desktop-sidebar">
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
          {MAIN.map((i) => <SideLink key={i.to} item={i} collapsed={collapsed} />)}
          <button onClick={openWorkspace} data-testid="sidebar-link-workspace" className="w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground">
            <Briefcase className="h-[18px] w-[18px] shrink-0" />{!collapsed && <span>Workspace</span>}
          </button>
          {extra.map((i) => <SideLink key={i.to} item={i} collapsed={collapsed} />)}
        </nav>
        <div className={cn("flex items-center gap-2 p-4 border-t", collapsed && "flex-col")}>
          <UserButton />
          {!collapsed && <span className="text-xs text-muted-foreground truncate flex-1" data-testid="sidebar-plan">{me?.role === "admin" ? "Administrator" : me?.plan === "pro" ? "Pro" : "Starter"}</span>}
          <ThemeToggle />
        </div>
      </aside>

      <div className="flex-1 min-w-0">
        <main key={loc.pathname} className={cn(loc.pathname === "/browser" ? "max-w-none" : "max-w-6xl", "mx-auto px-6 lg:px-10 py-8 lg:py-10", loc.pathname !== "/browser" && "fade-up")}>{children}</main>
      </div>
    </div>
  );
}
