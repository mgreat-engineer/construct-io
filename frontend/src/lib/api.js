import { useMemo } from "react";
import axios from "axios";
import { useAuth } from "@clerk/react";

export const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

export function useApi() {
  const { getToken } = useAuth();
  return useMemo(() => {
    const inst = axios.create({ baseURL: API });
    inst.interceptors.request.use(async (c) => {
      const t = await getToken();
      if (t) c.headers.Authorization = `Bearer ${t}`;
      return c;
    });
    inst.interceptors.response.use(undefined, async (e) => {
      const c = e.config;
      if (e.response?.status !== 421 || !c || (c._tries || 0) >= 14) throw e;
      c._tries = (c._tries || 0) + 1;
      await new Promise((r) => setTimeout(r, 60));
      return inst(c);
    });
    return inst;
  }, [getToken]);
}

export const errMsg = (e) => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : e?.message || "Something went wrong";
};

export const fmt12 = (t) => {
  if (!t) return "";
  const [h, m] = t.split(":").map(Number);
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
};

export const fmtDate = (d, opts = { month: "short", day: "numeric", year: "numeric" }) =>
  d ? new Date(`${d}T12:00:00`).toLocaleDateString(undefined, opts) : "";

export const localISO = (dt = new Date()) => {
  const z = new Date(dt.getTime() - dt.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
};

export const thisMonth = () => localISO().slice(0, 7);

export const GENDERS = ["Female", "Male", "Non-binary", "Other", "Prefer not to say"];
