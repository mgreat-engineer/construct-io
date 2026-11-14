import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useApi } from "@/lib/api";

const Ctx = createContext(null);

export function MeProvider({ children }) {
  const api = useApi();
  const [me, setMe] = useState(null);
  const reload = useCallback(async () => {
    const { data } = await api.get("/me");
    setMe(data);
    if (data.theme) document.documentElement.classList.toggle("dark", data.theme === "dark");
    return data;
  }, [api]);
  useEffect(() => { reload().catch(() => setMe({ error: true })); }, [reload]);
  return <Ctx.Provider value={{ me, reload }}>{children}</Ctx.Provider>;
}

export const useMe = () => useContext(Ctx);
