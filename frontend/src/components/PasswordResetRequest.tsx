"use client";

import { useState, type FormEvent } from "react";
import { BrandMark } from "@/components/BrandMark";
import { apiFetch } from "@/lib/api";

export function PasswordResetRequest({ initialEmail, onBack }: { initialEmail: string; onBack: () => void }) {
  const [email, setEmail] = useState(initialEmail);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await apiFetch("/api/auth/request-password-reset", { method: "POST", body: { email: email.trim() } });
      setSent(true);
    } catch { setError("The reset request could not be completed. Please try again later."); }
    finally { setBusy(false); }
  }
  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-6">
      <section className="w-full max-w-md space-y-5 rounded-3xl border border-border bg-card p-8 text-foreground">
        <BrandMark size={28} />
        <h1 className="text-2xl font-semibold">Reset your password</h1>
        {sent ? <p role="status" className="text-sm text-muted-foreground">If an account exists for that email, a reset link will be sent. Check your inbox and spam folder.</p> :
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm text-muted-foreground">Enter your Axiara email to request a reset link.</p>
            <label className="block space-y-2 text-sm">Email address
              <input className="block w-full rounded-xl border border-border bg-background p-3" type="email" autoComplete="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} />
            </label>
            {error && <p role="alert" className="text-sm text-[var(--disproved)]">{error}</p>}
            <button disabled={busy} className="w-full rounded-xl bg-primary p-3 text-primary-foreground disabled:opacity-60">{busy ? "Sending…" : "Send reset link"}</button>
          </form>}
        <button type="button" onClick={onBack} className="text-sm font-medium text-[var(--accent)]">Back to sign in</button>
      </section>
    </main>
  );
}
