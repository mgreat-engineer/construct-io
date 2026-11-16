import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { Show, SignIn, SignUp } from "@clerk/react";
import { Toaster } from "@/components/ui/sonner";
import ClerkAuthProvider from "@/components/auth/ClerkAuthProvider";
import Desktop from "@/pages/Desktop";
import AppShell from "@/components/layout/AppShell";
import { IdleGuard, ClearIdle } from "@/components/IdleGuard";
import { MeProvider, useMe } from "@/lib/me";
import Landing from "@/pages/Landing";
import Onboarding from "@/pages/Onboarding";
import PaymentResult from "@/pages/PaymentResult";
import Home from "@/pages/Home";
import WriteNote from "@/pages/WriteNote";
import Clients from "@/pages/Clients";
import AddClient from "@/pages/AddClient";
import ClientProfile from "@/pages/ClientProfile";
import Schedule from "@/pages/Schedule";
import Notes from "@/pages/Notes";
import NotePage from "@/pages/NotePage";
import BatchNotes from "@/pages/BatchNotes";
import Workspace from "@/pages/Workspace";
import BrowserPage from "@/pages/BrowserPage";
import SkillStudio from "@/pages/SkillStudio";
import Admin from "@/pages/Admin";

const Loading = () => <div className="min-h-screen grid place-items-center text-sm text-muted-foreground" data-testid="app-loading">Loading…</div>;

function Gate({ children, bare }) {
  const { me } = useMe();
  const loc = useLocation();
  if (!me) return <Loading />;
  if (me.error) return <div className="p-8 text-sm" data-testid="app-error">Couldn't load your account. Refresh to try again.</div>;
  const needsSetup = me.role !== "admin" && (me.plan_status !== "active" || !me.onboarded);
  if (needsSetup && !loc.pathname.startsWith("/onboarding") && !loc.pathname.startsWith("/payment")) return <Navigate to="/onboarding" replace />;
  if (!window.notabhDesktop && window.matchMedia("(max-width: 899px)").matches) return <ComputerOnly />;
  return bare ? <><IdleGuard />{children}</> : <AppShell><IdleGuard />{children}</AppShell>;
}

const Private = ({ children, bare }) => (
  <>
    <Show when="signed-in"><MeProvider><Gate bare={bare}>{children}</Gate></MeProvider></Show>
    <Show when="signed-out"><Navigate to="/sign-in" replace /></Show>
  </>
);

const AuthPage = ({ children }) => (
  <div className="min-h-screen flex">
    <ClearIdle />
    <div className="hidden lg:flex w-[44%] bg-[#5758E8] text-white p-14 flex-col justify-between">
      <span className="text-xl font-semibold">notaBH.</span>
      <div>
        <p className="text-4xl font-semibold leading-tight tracking-tight">Less paperwork.<br />More time with clients.</p>
        <p className="mt-4 text-white/75">Individual notes and monthly summaries from a few words.</p>
      </div>
      <span className="text-xs text-white/60">Phase 1 · fictional data only</span>
    </div>
    <div className="flex-1 flex items-center justify-center p-4">{children}</div>
  </div>
);

const DesktopLock = () => {
  const loc = useLocation();
  const d = window.notabhDesktop;
  if (!d) return null;
  const free = ["/desktop", "/sign-in", "/sign-up", "/onboarding", "/payment"].some((p) => loc.pathname.startsWith(p));
  if (d.role === "panel") return free ? null : <Navigate to="/desktop" replace />;
  return loc.pathname === "/desktop" ? <Navigate to="/" replace /> : null;
};

const ComputerOnly = () => (
  <div className="min-h-screen grid place-items-center p-8 text-center" data-testid="computer-only">
    <div className="max-w-sm space-y-3">
      <p className="text-lg font-semibold tracking-tight">notaBH<span className="text-primary">.</span></p>
      <p className="text-xl font-semibold tracking-tight">notaBH runs on your computer</p>
      <p className="text-sm text-muted-foreground">Download notaBH for Windows or Mac at notabh.com on your computer and sign in there. It is not available on phones.</p>
    </div>
  </div>
);

const P = (el) => <Private>{el}</Private>;

function App() {
  return (
    <BrowserRouter>
      <ClerkAuthProvider>
        <DesktopLock />
        <Routes>
          <Route path="/sign-in/*" element={<AuthPage><SignIn routing="path" path="/sign-in" signUpUrl="/sign-up" withSignUp /></AuthPage>} />
          <Route path="/sign-up/*" element={<AuthPage><SignUp routing="path" path="/sign-up" signInUrl="/sign-in" /></AuthPage>} />
          <Route path="/" element={<><Show when="signed-out"><Landing /></Show><Show when="signed-in"><MeProvider><Gate><Home /></Gate></MeProvider></Show></>} />
          <Route path="/desktop" element={<Private bare><Desktop /></Private>} />
          <Route path="/onboarding" element={<Private bare><Onboarding /></Private>} />
          <Route path="/payment/:result" element={<Private bare><PaymentResult /></Private>} />
          <Route path="/write" element={P(<WriteNote />)} />
          <Route path="/batch" element={P(<BatchNotes />)} />
          <Route path="/clients" element={P(<Clients />)} />
          <Route path="/clients/new" element={P(<AddClient />)} />
          <Route path="/clients/:id" element={P(<ClientProfile />)} />
          <Route path="/schedule" element={P(<Schedule />)} />
          <Route path="/notes" element={P(<Notes />)} />
          <Route path="/notes/:id" element={P(<NotePage />)} />
          <Route path="/settings" element={P(<Workspace />)} />
          <Route path="/workspace" element={<Navigate to="/settings" replace />} />
          <Route path="/browser" element={P(<BrowserPage />)} />
          <Route path="/skills" element={P(<SkillStudio />)} />
          <Route path="/admin" element={P(<Admin />)} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        <Toaster position="top-center" richColors />
      </ClerkAuthProvider>
    </BrowserRouter>
  );
}

export default App;
