"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { apiFetch, type WorkspaceItem } from "@/lib/api";

interface SessionState {
  token: string | null;
  userId: string | null;
  email: string | null;
  workspaceId: string | null;
  workspaces: WorkspaceItem[];
  ready: boolean;
  ensureSession: (forceRefresh?: boolean) => Promise<{ token: string; workspaceId: string }>;
  signInDev: (userId: string, email?: string) => Promise<void>;
  signIn: (email: string, password: string, rememberMe?: boolean) => Promise<void>;
  register: (code: string, name: string, password: string) => Promise<void>;
  signOutError: string | null;
  clearSignOutError: () => void;
  signOut: () => void;
  selectWorkspace: (id: string) => void;
  refreshWorkspaces: (overrideToken?: string) => Promise<WorkspaceItem[]>;
  createWorkspace: (slug: string, name: string) => Promise<WorkspaceItem>;
}

const STORAGE_KEY = "axiara.session.v1";

const SessionContext = createContext<SessionState | null>(null);

function persist(next: { token: string | null; userId: string | null; email: string | null; workspaceId: string | null }) {
  try {
    if (next.token) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch { /* Storage may be disabled. */ }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [userId, setUserId] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [workspaces, setWorkspaces] = useState<WorkspaceItem[]>([]);
  const [ready, setReady] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const accessBootstrap = useRef<Promise<{ token: string; workspaceId: string }> | null>(null);

  const bootstrapAccess = useCallback(() => {
    if (accessBootstrap.current) return accessBootstrap.current;
    const operation = (async () => {
      const me = await apiFetch<{ user_id: string; email: string | null }>("/v1/auth/me");
      const wsList = await apiFetch<{ workspaces: WorkspaceItem[] }>("/v1/workspaces");
      let list = wsList.workspaces;
      if (!list.length) {
        const created = await apiFetch<WorkspaceItem>("/v1/workspaces", {
          method: "POST",
          body: { slug: `axiara-${crypto.randomUUID().slice(0, 8)}`, name: "Personal Workspace" },
        });
        list = [created];
      }
      let selected: string | null = null;
      try { selected = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "{}").workspaceId ?? null; } catch { /* ignore */ }
      const activeWs = list.find((w) => w.id === selected)?.id ?? list[0].id;
      const accessToken = "better-auth"; // Marker only; the session is an HttpOnly cookie.
      setToken(accessToken); setUserId(me.user_id); setEmail(me.email);
      setWorkspaces(list); setWorkspaceId(activeWs);
      persist({ token: accessToken, userId: me.user_id, email: me.email, workspaceId: activeWs });
      return { token: accessToken, workspaceId: activeWs };
    })();
    accessBootstrap.current = operation;
    void operation.finally(() => { if (accessBootstrap.current === operation) accessBootstrap.current = null; }).catch(() => {});
    return operation;
  }, []);

  const refreshWorkspaces = useCallback(
    async (overrideToken?: string): Promise<WorkspaceItem[]> => {
      const tok = overrideToken ?? token;
      if (!tok) {
        setWorkspaces([]);
        return [];
      }
      const data = await apiFetch<{ workspaces: WorkspaceItem[] }>("/v1/workspaces", { token: tok });
      setWorkspaces(data.workspaces);
      return data.workspaces;
    },
    [token],
  );

  useEffect(() => {
    if (process.env.NEXT_PUBLIC_AXIARA_AUTH_MODE === "better-auth") {
      let active = true;
      void bootstrapAccess().catch(() => {
        if (active) { setToken(null); setUserId(null); setWorkspaceId(null); setWorkspaces([]); }
      }).finally(() => { if (active) setReady(true); });
      return () => { active = false; };
    }
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed.token && parsed.userId) {
          setToken(parsed.token);
          setUserId(parsed.userId);
          setEmail(parsed.email || null);
          setWorkspaceId(parsed.workspaceId || null);
          apiFetch<{ workspaces: WorkspaceItem[] }>("/v1/workspaces", { token: parsed.token })
            .then((data) => {
              setWorkspaces(data.workspaces);
              if (data.workspaces.length === 0) {
                setWorkspaceId(null);
                persist({ token: parsed.token, userId: parsed.userId, email: parsed.email || null, workspaceId: null });
              } else if (!data.workspaces.some((w) => w.id === parsed.workspaceId)) {
                const nextId = data.workspaces[0].id;
                setWorkspaceId(nextId);
                persist({ token: parsed.token, userId: parsed.userId, email: parsed.email || null, workspaceId: nextId });
              }
            })
            .catch(() => {
              setToken(null);
              setUserId(null);
              setWorkspaceId(null);
              sessionStorage.removeItem(STORAGE_KEY);
            });
        }
      }
    } catch {
      // ignore
    } finally {
      setReady(true);
    }
  }, [bootstrapAccess]);

  const signInDev = useCallback(
    async (nextUserId: string, nextEmail?: string) => {
      const cleanId = nextUserId.trim();
      const res = await apiFetch<{ access_token: string }>("/v1/auth/dev-token", {
        method: "POST",
        body: { user_id: cleanId, email: nextEmail?.trim() || undefined },
      });
      const wsList = await apiFetch<{ workspaces: WorkspaceItem[] }>("/v1/workspaces", {
        token: res.access_token,
      });
      const activeWs = wsList.workspaces[0]?.id ?? null;
      queryClient.clear();
      setToken(res.access_token);
      setUserId(cleanId);
      setEmail(nextEmail?.trim() || null);
      setWorkspaces(wsList.workspaces);
      setWorkspaceId(activeWs);
      persist({ token: res.access_token, userId: cleanId, email: nextEmail?.trim() || null, workspaceId: activeWs });
    },
    [queryClient],
  );

  // Zero-friction local workspace bootstrap for the clean Ask experience
  const ensureSession = useCallback(
    async (forceRefresh = false): Promise<{ token: string; workspaceId: string }> => {
      if (!forceRefresh && token && workspaceId) {
        return { token, workspaceId };
      }
      if (process.env.NEXT_PUBLIC_AXIARA_AUTH_MODE === "better-auth") {
        return bootstrapAccess();
      }
      let activeToken = forceRefresh ? null : token;
      const activeUser = userId || "analyst_demo";
      if (!activeToken) {
        const res = await apiFetch<{ access_token: string }>("/v1/auth/dev-token", {
          method: "POST",
          body: { user_id: activeUser, email: `${activeUser}@axiara.local` },
        });
        activeToken = res.access_token;
        setToken(activeToken);
        setUserId(activeUser);
        setEmail(`${activeUser}@axiara.local`);
      }
      const wsList = await apiFetch<{ workspaces: WorkspaceItem[] }>("/v1/workspaces", { token: activeToken });
      let activeWs = wsList.workspaces[0]?.id;
      let nextList = wsList.workspaces;
      if (!activeWs) {
        const slug = `axiara-${Math.random().toString(36).slice(2, 8)}`;
        const created = await apiFetch<WorkspaceItem>("/v1/workspaces", {
          method: "POST",
          token: activeToken,
          body: { slug, name: "Personal Workspace" },
        });
        activeWs = created.id;
        nextList = [created];
      }
      setWorkspaces(nextList);
      setWorkspaceId(activeWs);
      persist({ token: activeToken, userId: activeUser, email: `${activeUser}@axiara.local`, workspaceId: activeWs });
      return { token: activeToken, workspaceId: activeWs };
    },
    [token, userId, workspaceId, bootstrapAccess],
  );

  const signIn = useCallback(async (email: string, password: string, rememberMe = true) => {
    await apiFetch("/api/auth/sign-in/email", { method: "POST", body: { email, password, rememberMe } });
    queryClient.clear();
    await bootstrapAccess();
  }, [bootstrapAccess, queryClient]);

  const register = useCallback(async (code: string, name: string, password: string) => {
    await apiFetch("/api/auth/register-invite", { method: "POST", body: { code, name, password } });
    queryClient.clear();
    await bootstrapAccess();
  }, [bootstrapAccess, queryClient]);

  const signOut = useCallback(() => {
    setSignOutError(null);
    if (process.env.NEXT_PUBLIC_AXIARA_AUTH_MODE === "better-auth") {
      void apiFetch("/api/auth/sign-out", { method: "POST", body: {} }).then(() => {
        queryClient.clear(); setToken(null); setUserId(null); setEmail(null);
        setWorkspaceId(null); setWorkspaces([]);
        persist({ token: null, userId: null, email: null, workspaceId: null });
        window.location.assign("/");
      }).catch(() => setSignOutError("Sign out failed. Please try again."));
      return;
    }
    queryClient.clear();
    setToken(null);
    setUserId(null);
    setEmail(null);
    setWorkspaceId(null);
    setWorkspaces([]);
    persist({ token: null, userId: null, email: null, workspaceId: null });
  }, [queryClient]);

  const selectWorkspace = useCallback(
    (id: string) => {
      queryClient.clear();
      setWorkspaceId(id);
      persist({ token, userId, email, workspaceId: id });
    },
    [email, queryClient, token, userId],
  );

  const createWorkspace = useCallback(
    async (slug: string, name: string): Promise<WorkspaceItem> => {
      if (!token) throw new Error("Not authenticated");
      const created = await apiFetch<WorkspaceItem>("/v1/workspaces", {
        method: "POST",
        token,
        body: { slug, name },
      });
      const list = await refreshWorkspaces(token);
      setWorkspaces(list);
      setWorkspaceId(created.id);
      queryClient.clear();
      persist({ token, userId, email, workspaceId: created.id });
      return created;
    },
    [email, queryClient, refreshWorkspaces, token, userId],
  );

  return (
    <SessionContext.Provider
      value={{
        token,
        userId,
        email,
        workspaceId,
        workspaces,
        ready,
        ensureSession,
        signInDev,
        signIn,
        register,
        signOutError,
        clearSignOutError: () => setSignOutError(null),
        signOut,
        selectWorkspace,
        refreshWorkspaces,
        createWorkspace,
      }}
    >
      {children}
    </SessionContext.Provider>
  );
}

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside SessionProvider");
  return ctx;
}
