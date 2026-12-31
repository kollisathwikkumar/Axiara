"use client";

import { Fingerprint, Lock, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { usePathname, useRouter } from "next/navigation";
import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";
import { SignInPage, type AuthHighlight, type AuthMode } from "@/components/ui/sign-in";
import { useSession } from "@/lib/session";
import { apiFetch } from "@/lib/api";
import { PasswordResetRequest } from "@/components/PasswordResetRequest";

const AXIARA_HIGHLIGHTS: AuthHighlight[] = [
  {
    icon: <ShieldCheck className="h-4 w-4" aria-hidden="true" />,
    title: "Axiara Verify",
    label: "Formal checks",
    text: "Deterministic single-variable algebra checks with exact counterexample witnesses.",
  },
  {
    icon: <Fingerprint className="h-4 w-4" aria-hidden="true" />,
    title: "Axiara Trace",
    label: "Evidence hashes",
    text: "Every run records immutable hashes and reproducible check results in your workspace.",
  },
  {
    icon: <Lock className="h-4 w-4" aria-hidden="true" />,
    title: "Axiara Shield",
    label: "Private by default",
    text: "Zero outbound model calls unless explicitly enabled by workspace policy.",
  },
];

export function AuthGate({ children }: { children: React.ReactNode }) {
  const { ready, token, signIn } = useSession();
  const pathname = usePathname();
  const router = useRouter();
  const [mode, setMode] = useState<AuthMode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [rememberMe, setRememberMe] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [config, setConfig] = useState<{ google: boolean; passwordReset: boolean } | null>(null);
  const [resetRequested, setResetRequested] = useState(false);

  useEffect(() => {
    if (process.env.NEXT_PUBLIC_AXIARA_AUTH_MODE !== "better-auth") return;
    let active = true;
    void apiFetch<{ google: boolean; passwordReset: boolean }>("/api/auth/config")
      .then(value => { if (active) setConfig(value); }).catch(() => {});
    const url = new URL(window.location.href);
    const authError = url.searchParams.get("auth_error");
    if (authError === "google" || authError === "verification") {
      setError(authError === "google" ? "Google sign-in could not be completed. Try again or use your email and password." : "This verification link is invalid or expired. Request another email.");
      url.searchParams.delete("auth_error");
      window.history.replaceState(null, "", url);
    }
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (process.env.NEXT_PUBLIC_AXIARA_AUTH_MODE === "better-auth" && ready && token &&
        (pathname === "/login" || pathname === "/login/")) router.replace("/");
  }, [ready, token, pathname, router]);

  if (process.env.NEXT_PUBLIC_AXIARA_AUTH_MODE !== "better-auth") return children;
  if (
    pathname === "/" ||
    pathname === "/reset-password" ||
    pathname === "/reset-password/" ||
    pathname === "/legal" ||
    pathname.startsWith("/legal/")
  ) {
    return children;
  }
  if (!ready) {
    return (
      <main className="flex flex-1 flex-col items-center justify-center gap-3 bg-[var(--bg)] p-10 text-sm text-[var(--ink-secondary)]">
        <BrandMark size={28} />
        <p>Loading workspace…</p>
      </main>
    );
  }
  if (token && (pathname === "/login" || pathname === "/login/"))
    return <main className="p-8">Returning to Axiara…</main>;
  if (token) return children;
  if (resetRequested) return <PasswordResetRequest initialEmail={email} onBack={() => setResetRequested(false)} />;

  const switchMode = (next: AuthMode) => {
    setMode(next);
    setError("");
    setNotice("");
    setPassword("");
  };

  const handleSignIn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await signIn(email.trim(), password, rememberMe);
      setPassword("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const handleRegister = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiFetch("/api/auth/sign-up/email", { method: "POST", body: { email: email.trim(), name: name.trim(), password } });
      setPassword(""); setName(""); setMode("signin");
      setNotice("Check your email for a verification link, then sign in.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Account creation failed. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const handleGoogleSignIn = async () => {
    if (!config?.google) {
      setError("Google sign-in is not configured yet. Use email and password for now.");
      return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await apiFetch<{ url?: string }>("/api/auth/sign-in/social", { method: "POST", body: {} });
      if (!result.url) throw new Error("Google sign-in did not return an authorization URL.");
      const url = new URL(result.url);
      if (url.origin !== "https://accounts.google.com") throw new Error("Invalid Google authorization URL.");
      window.location.assign(url.toString());
    } catch {
      setError("Google sign-in could not be started. Please try again or use your password.");
      setBusy(false);
    }
  };

  const resendVerification = async () => {
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError("Enter your email address first."); return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      await apiFetch("/api/auth/send-verification-email", { method: "POST", body: { email: email.trim() } });
      setNotice("If this account needs verification, an email will be sent.");
    } catch { setError("Could not request verification. Please try again later."); }
    finally { setBusy(false); }
  };

  const handleResetPassword = () => {
    setError(""); setNotice(""); setPassword(""); setResetRequested(true);
  };

  return (
    <SignInPage
      fullViewport={false}
      brand={
        <div className="inline-flex items-center gap-2.5">
          <BrandMark size={28} />
          <span className="text-[15px] font-semibold tracking-tight text-foreground">Axiara</span>
        </div>
      }
      title="Sign in to your workspace"
      description="Sign in with your email and password, or create an Axiara account."
      registerTitle="Create your account"
      registerDescription="Enter your name, email and a password to get started."
      heroImageSrc="/axiara-hero.jpg"
      heroImageAlt="Painterly cloud sky and sunlit terracotta meadow over deep crimson grass with the Axiara wordmark"
      highlights={AXIARA_HIGHLIGHTS}
      mode={mode}
      onModeChange={switchMode}
      showModeToggle
      email={email}
      onEmailChange={setEmail}
      password={password}
      onPasswordChange={setPassword}
      name={name}
      onNameChange={setName}
      rememberMe={rememberMe}
      onRememberMeChange={setRememberMe}
      busy={busy}
      error={error}
      notice={notice}
      onSignIn={handleSignIn}
      onRegister={handleRegister}
      onGoogleSignIn={handleGoogleSignIn}
      googleButtonLabel="Continue with Google"
      onResetPassword={config?.passwordReset ? handleResetPassword : undefined}
      onCreateAccount={() => switchMode("register")}
      newUserButtonLabel="Create an account"
      footer={
        <div className="space-y-2">
          {mode === "signin" && <button type="button" disabled={busy} onClick={resendVerification}
            className="font-medium text-[var(--accent)] hover:underline">Resend verification email</button>}
          <p className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
            <Link href="/" className="font-medium text-[var(--accent)] hover:underline">Back to website</Link>
            <span aria-hidden="true">·</span>
            <Link href="/legal/privacy" className="hover:text-foreground hover:underline">Privacy Policy</Link>
            <span aria-hidden="true">·</span>
            <Link href="/legal/terms" className="hover:text-foreground hover:underline">Terms</Link>
          </p>
        </div>
      }
    />
  );
}
