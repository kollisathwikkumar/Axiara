"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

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
  signOut: () => void;
  selectWorkspace: (id: string) => void;
  refreshWorkspaces: (overrideToken?: string) => Promise<WorkspaceItem[]>;
  createWorkspace: (slug: string, name: string) => Promise<WorkspaceItem>;
}

const STORAGE_KEY = "axiara.session.v1";

const SessionContext = createContext<SessionState | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [userId, setUserId] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [workspaces, setWorkspaces] = useState<WorkspaceItem[]>([]);
  const [ready, setReady] = useState(false);

  const persist = (next: { token: string | null; userId: string | null; email: string | null; workspaceId: string | null }) => {
    try {
      if (next.token) {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } else {
        sessionStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      // ignore storage errors
    }
  };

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
  }, []);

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
    [token, userId, workspaceId],
  );

  const signOut = useCallback(() => {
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
