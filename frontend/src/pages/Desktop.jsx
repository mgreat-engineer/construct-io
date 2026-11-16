import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Download, MonitorDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { DesktopChat } from "@/components/DesktopChat";
import { useApi, errMsg } from "@/lib/api";
import { useMe } from "@/lib/me";

const bridge = () => window.notabhDesktop;

export const DownloadButtons = ({ links }) => (
  <div className="flex flex-wrap gap-3" data-testid="desktop-downloads">
    {links.win && <a href={links.win} className="inline-flex items-center gap-2 rounded-xl bg-primary text-primary-foreground px-5 py-3 text-sm font-medium hover:opacity-95" data-testid="download-windows-btn"><Download className="h-4 w-4" />Download for Windows</a>}
    {links.mac && <a href={links.mac} className="inline-flex items-center gap-2 rounded-xl border px-5 py-3 text-sm font-medium hover:bg-secondary" data-testid="download-mac-btn"><Download className="h-4 w-4" />Download for Mac</a>}
  </div>
);

const GetDesktop = () => {
  const api = useApi();
  const { me } = useMe();
  const [links, setLinks] = useState({ win: "", mac: "" });
  useEffect(() => { api.get("/desktop/downloads").then((r) => setLinks(r.data)).catch(() => {}); }, [api]);
  const save = async () => { try { await api.put("/desktop/downloads", links); toast.success("Saved"); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <div className="max-w-xl mx-auto px-6 py-16 space-y-6" data-testid="desktop-get-page">
      <MonitorDown className="h-8 w-8 text-primary" />
      <h1 className="text-3xl font-semibold tracking-tight">notaBH Desktop</h1>
      <p className="text-sm text-muted-foreground">Write and approve notes anywhere. To send them to your EMR, open notaBH Desktop on your Windows or Mac computer and sign in. It enters each note in your EMR on your own computer while you watch.</p>
      {links.win || links.mac ? <DownloadButtons links={links} /> : <p className="text-sm" data-testid="desktop-not-ready">The download isn't published yet.</p>}
      {me?.role === "admin" && (
        <div className="rounded-2xl border p-4 space-y-3" data-testid="desktop-admin-links">
          <p className="text-sm font-medium">Download addresses (admin)</p>
          <Input placeholder="https://… Windows installer (.exe)" value={links.win} onChange={(e) => setLinks({ ...links, win: e.target.value })} data-testid="desktop-win-url-input" />
          <Input placeholder="https://… Mac installer (.dmg)" value={links.mac} onChange={(e) => setLinks({ ...links, mac: e.target.value })} data-testid="desktop-mac-url-input" />
          <Button size="sm" onClick={save} data-testid="desktop-links-save-btn">Save</Button>
        </div>
      )}
    </div>
  );
};

export default function Desktop() {
  return bridge() ? <DesktopChat /> : <GetDesktop />;
}
