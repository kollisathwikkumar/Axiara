"use client";

import { Suspense, useState, type FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { BrandMark } from "@/components/BrandMark";
import { apiFetch } from "@/lib/api";

function ResetForm() {
  const params = useSearchParams();
  const token = params.get("token");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token) return;
    if (password !== confirm) { setError("Passwords do not match."); return; }
    setBusy(true); setError("");
    try {
      await apiFetch("/api/auth/reset-password", { method: "POST", body: { token, newPassword: password } });
      setDone(true); setPassword(""); setConfirm("");
      window.history.replaceState(null, "", "/reset-password");
    } catch { setError("This link may have expired or already been used. Request a new reset link."); }
    finally { setBusy(false); }
  }
  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-6">
      <section className="w-full max-w-md space-y-5 rounded-3xl border border-border bg-card p-8 text-foreground">
        <BrandMark size={28} />
        <h1 className="text-2xl font-semibold">Set a new password</h1>
        {done ? <p role="status" className="text-sm">Password updated. Sign in with your new password.</p> :
          !token ? <p role="alert" className="text-sm">This reset link is invalid or expired. Return to sign in to request a new link.</p> :
          <form onSubmit={submit} className="space-y-4">
            {(["New password", "Confirm password"] as const).map((label, i) => (
              <label key={label} className="block space-y-2 text-sm">{label}
                <input type="password" autoComplete="new-password" minLength={12} maxLength={128} required
                  className="block w-full rounded-xl border border-border bg-background p-3"
                  value={i ? confirm : password} onChange={e => i ? setConfirm(e.target.value) : setPassword(e.target.value)} />
              </label>
            ))}
            <p className="text-xs text-muted-foreground">Use at least 12 characters.</p>
            {error && <p role="alert" className="text-sm text-[var(--disproved)]">{error}</p>}
            <button disabled={busy} className="w-full rounded-xl bg-primary p-3 text-primary-foreground disabled:opacity-60">{busy ? "Updating…" : "Update password"}</button>
          </form>}
        <Link href="/ask" className="text-sm font-medium text-[var(--accent)]">Back to sign in</Link>
      </section>
    </main>
  );
}
export default function ResetPasswordPage() {
  return <Suspense fallback={<main>Loading…</main>}><ResetForm /></Suspense>;
}
