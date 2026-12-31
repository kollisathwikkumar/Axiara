"use client";

import { ArrowLeft, LogOut, Plus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { BrandMark } from "@/components/BrandMark";
import { TopNav } from "@/components/TopNav";
import { useSession } from "@/lib/session";

const SUB_TABS = [
  { href: "/privacy", label: "Privacy & activity" },
  { href: "/sources", label: "Data sources" },
  { href: "/new", label: "Check an answer" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { token, workspaceId, workspaces, selectWorkspace, createWorkspace, signInDev, signOut, signOutError, clearSignOutError, ready } =
    useSession();

  const [devUser, setDevUser] = useState("analyst_demo");
  const [authError, setAuthError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);

  const [showNewWs, setShowNewWs] = useState(false);
  const [wsName, setWsName] = useState("Personal Workspace");
  const [wsSlug, setWsSlug] = useState("personal-workspace");
  const [wsError, setWsError] = useState<string | null>(null);
  const [creatingWs, setCreatingWs] = useState(false);

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    setSigningIn(true);
    try {
      await signInDev(devUser, `${devUser.trim()}@axiara.local`);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setSigningIn(false);
    }
  };

  const handleCreateWs = async (e: React.FormEvent) => {
    e.preventDefault();
    setWsError(null);
    setCreatingWs(true);
    try {
      await createWorkspace(wsSlug.trim().toLowerCase(), wsName.trim());
      setShowNewWs(false);
    } catch (err) {
      setWsError(err instanceof Error ? err.message : "Failed to create workspace");
    } finally {
      setCreatingWs(false);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">
      <TopNav wide />

      {/* Quiet contextual sub-bar for secondary pages only */}
      <div className="border-b border-[var(--line)] bg-[var(--surface)]/60">
        <div className="mx-auto flex w-full flex-wrap items-center justify-between gap-3 px-5 py-2.5">
          <div className="flex flex-wrap items-center gap-4 text-xs">
            <Link
              href="/ask"
              className="inline-flex items-center gap-1 text-[var(--ink-muted)] hover:text-[var(--ink)]"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Back to Ask
            </Link>
            <span className="h-3.5 w-px bg-[var(--line)]" aria-hidden="true" />
            <div className="flex flex-wrap items-center gap-3">
              {SUB_TABS.map((tab) => {
                const active = pathname === tab.href;
                return (
                  <Link
                    key={tab.href}
                    href={tab.href}
                    className={
                      active
                        ? "font-medium text-[var(--ink)]"
                        : "text-[var(--ink-muted)] hover:text-[var(--ink)]"
                    }
                  >
                    {tab.label}
                  </Link>
                );
              })}
            </div>
          </div>

          {token && (
            <div className="flex items-center gap-2">
              {workspaces.length > 0 && (
                <div className="flex items-center gap-1">
                  <select
                    aria-label="Active workspace"
                    value={workspaceId || ""}
                    onChange={(e) => selectWorkspace(e.target.value)}
                    className="h-7 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 text-xs text-[var(--ink-secondary)]"
                  >
                    {workspaces.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => setShowNewWs(true)}
                    title="New workspace"
                    aria-label="New workspace"
                    className="btn-press inline-flex h-7 w-7 items-center justify-center rounded-md border border-[var(--line)] bg-[var(--surface)] text-[var(--ink-muted)] hover:text-[var(--ink)]"
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              )}
              <button
                type="button"
                onClick={signOut}
                aria-label="Sign out"
                className="btn-press inline-flex h-7 items-center gap-1 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink)]"
              >
                <span className="hidden sm:inline">Sign out</span>
                <LogOut className="h-3 w-3" aria-hidden="true" />
              </button>
            </div>
          )}
        </div>
      </div>

      {showNewWs && (
        <dialog
          ref={(dialog) => { if (dialog && !dialog.open) dialog.showModal(); }}
          onClose={() => setShowNewWs(false)}
          aria-labelledby="new-workspace-title"
          className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-6 text-[var(--ink)] shadow-lg backdrop:bg-black/35"
        >
            <h2 id="new-workspace-title" className="text-lg font-semibold">New workspace</h2>
            <p className="mt-1 text-sm text-[var(--ink-secondary)]">
              Workspaces isolate your verification history, files, and privacy settings.
            </p>
            <form onSubmit={handleCreateWs} className="mt-4 space-y-3">
              <div>
                <label htmlFor="new-workspace-name" className="block text-xs font-medium text-[var(--ink-secondary)]">Name</label>
                <input
                  id="new-workspace-name"
                  required
                  value={wsName}
                  onChange={(e) => setWsName(e.target.value)}
                  className="mt-1 h-10 w-full rounded-lg border border-[var(--line)] px-3 text-sm"
                />
              </div>
              <div>
                <label htmlFor="new-workspace-slug" className="block text-xs font-medium text-[var(--ink-secondary)]">Slug</label>
                <input
                  id="new-workspace-slug"
                  title="Use 3–64 lowercase letters, numbers, or hyphens; start and end with a letter or number."
                  required
                  pattern="^[a-z0-9][a-z0-9\-]{1,62}[a-z0-9]$"
                  value={wsSlug}
                  onChange={(e) => setWsSlug(e.target.value)}
                  className="mt-1 h-10 w-full rounded-lg border border-[var(--line)] px-3 font-mono text-sm"
                />
              </div>
              {wsError && <p role="alert" className="text-xs text-[var(--disproved)]">{wsError}</p>}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewWs(false)}
                  className="btn-press h-9 rounded-lg border border-[var(--line)] px-3 text-sm"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creatingWs}
                  className="btn-press h-9 rounded-lg bg-[var(--accent)] px-4 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-60"
                >
                  {creatingWs ? "Creating…" : "Create"}
                </button>
              </div>
            </form>
        </dialog>
      )}

      <main className="mx-auto w-full px-5 py-10 sm:px-8">
        {signOutError && (
          <div
            role="alert"
            className="mb-5 flex items-center justify-between gap-3 rounded-lg border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-4 py-2.5 text-xs text-[var(--disproved)]"
          >
            <span>{signOutError}</span>
            <button type="button" onClick={clearSignOutError} className="font-medium underline">
              Dismiss
            </button>
          </div>
        )}
        {!ready ? (
          <div role="status" className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-10 text-center text-sm text-[var(--ink-muted)]">
            Loading…
          </div>
        ) : !token ? (
          <div className="mx-auto max-w-md rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-8">
            <div className="flex items-center gap-2.5">
              <BrandMark size={24} />
              <h1 className="text-lg font-semibold">Continue to Axiara</h1>
            </div>
            <p className="body-pretty mt-3 text-sm text-[var(--ink-secondary)]">
              Enter your local identifier to access your saved verification history and settings.
            </p>
            <form onSubmit={handleSignIn} className="mt-5 space-y-3">
              <input
                aria-label="User ID"
                required
                value={devUser}
                onChange={(e) => setDevUser(e.target.value)}
                className="h-10 w-full rounded-lg border border-[var(--line)] px-3 font-mono text-sm"
                placeholder="analyst_demo"
              />
              {authError && <p role="alert" className="text-xs text-[var(--disproved)]">{authError}</p>}
              <button
                type="submit"
                disabled={signingIn}
                className="btn-press h-10 w-full rounded-lg bg-[var(--ink)] text-sm font-medium text-white hover:bg-[var(--ink-hover)] disabled:opacity-60"
              >
                {signingIn ? "Opening…" : "Continue"}
              </button>
            </form>
          </div>
        ) : !workspaceId ? (
          <div className="mx-auto max-w-md rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-8">
            <h1 className="text-lg font-semibold">Create your workspace</h1>
            <p className="body-pretty mt-2 text-sm text-[var(--ink-secondary)]">
              Your verification history and privacy settings are isolated inside this workspace.
            </p>
            <form onSubmit={handleCreateWs} className="mt-5 space-y-3">
              <input
                aria-label="Workspace name"
                required
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                className="h-10 w-full rounded-lg border border-[var(--line)] px-3 text-sm"
              />
              <input
                aria-label="Workspace slug"
                required
                pattern="^[a-z0-9][a-z0-9\-]{1,62}[a-z0-9]$"
                value={wsSlug}
                onChange={(e) => setWsSlug(e.target.value)}
                className="h-10 w-full rounded-lg border border-[var(--line)] px-3 font-mono text-sm"
              />
              {wsError && <p role="alert" className="text-xs text-[var(--disproved)]">{wsError}</p>}
              <button
                type="submit"
                disabled={creatingWs}
                className="btn-press h-10 w-full rounded-lg bg-[var(--accent)] text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-60"
              >
                {creatingWs ? "Creating…" : "Create Workspace"}
              </button>
            </form>
          </div>
        ) : (
          children
        )}
      </main>
    </div>
  );
}
