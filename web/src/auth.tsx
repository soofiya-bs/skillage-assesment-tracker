import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, setUnauthorizedHandler } from "./lib/api";
import { canAskRole, isHeadRole, isOpsRole, isSalesRole, isStaffRole, Meta, PublicConfig, User } from "./lib/types";

type AuthState = {
  user: User | null | undefined; // undefined while checking the session
  meta: Meta | undefined;
  metaError: unknown;
  config: PublicConfig;
  tempPassword: string; // the password just typed at sign-in, pre-filled on the forced change screen
  signedIn: (u: User, password?: string) => Promise<void>;
  reboot: () => Promise<void>;
  logout: () => void;
  refreshMeta: () => Promise<void>;
  institute: string; // the institute's name from Settings
  isStaff: boolean;
  isHead: boolean;
  isSales: boolean; // sales head: leads only
  isOps: boolean; // Department of Operations: every department, view only
  canAsk: boolean;
};

const Ctx = createContext<AuthState>(null as unknown as AuthState);
export const useAuth = () => useContext(Ctx);
// for screens that only render inside the signed-in shell
export function useSession() {
  const a = useContext(Ctx);
  return { ...a, user: a.user as User, meta: a.meta as Meta };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [tempPassword, setTemp] = useState("");
  const [config, setConfig] = useState<PublicConfig>({});

  const ready = !!user && !user.must_change_password;
  const metaQ = useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta"), enabled: ready, staleTime: Infinity });

  // demo logins, password reset and the institute name, as the server allows them
  const loadConfig = useCallback(() => {
    fetch("/api/config")
      .then((r) => r.json())
      .then(setConfig)
      .catch(() => {});
  }, []);

  const signOutLocal = useCallback(() => {
    setUser(null);
    setTemp("");
    qc.clear();
    loadConfig(); // the name may have changed while signed in
  }, [qc, loadConfig]);

  useEffect(() => {
    setUnauthorizedHandler(signOutLocal);
  }, [signOutLocal]);

  const reboot = useCallback(async () => {
    try {
      setUser(await api<User>("/api/me", { quiet401: true }));
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    try {
      localStorage.removeItem("sk_token"); // older versions kept the login token here
    } catch {
      /* storage blocked */
    }
    reboot();
    loadConfig();
  }, [reboot, loadConfig]);

  const value = useMemo<AuthState>(
    () => ({
      user,
      meta: ready ? metaQ.data : undefined,
      metaError: metaQ.error,
      config,
      tempPassword,
      signedIn: async (u, password = "") => {
        qc.clear();
        setTemp(u.must_change_password ? password : "");
        setUser(u);
      },
      reboot,
      logout: () => {
        post("/api/logout").catch(() => {});
        signOutLocal();
      },
      refreshMeta: async () => {
        await qc.refetchQueries({ queryKey: ["meta"] });
      },
      institute: String((ready && metaQ.data?.settings.institute_name) || config.institute_name || "Skillage").trim() || "Skillage",
      isStaff: isStaffRole(user?.role),
      isHead: isHeadRole(user?.role),
      isSales: isSalesRole(user?.role),
      isOps: isOpsRole(user?.role),
      canAsk: canAskRole(user?.role),
    }),
    [user, ready, metaQ.data, metaQ.error, config, tempPassword, qc, reboot, signOutLocal],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

// after any change: reload shared lists (batches, staff, departments) and every page's data
export function useChanged() {
  const qc = useQueryClient();
  return useCallback(
    async (alsoMeta = false) => {
      if (alsoMeta) await qc.refetchQueries({ queryKey: ["meta"] });
      await qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "meta" });
    },
    [qc],
  );
}
