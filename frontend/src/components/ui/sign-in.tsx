"use client";

import React, { useState } from "react";
import { ArrowLeft, Eye, EyeOff, Mail, User, UserPlus } from "lucide-react";

import { cn } from "@/lib/utils";

// --- HELPER COMPONENTS (ICONS) ---

const GoogleIcon = () => (
  <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 shrink-0" viewBox="0 0 48 48" aria-hidden="true">
    <path
      fill="#FFC107"
      d="M43.611 20.083H42V20H24v8h11.303c-1.649 4.657-6.08 8-11.303 8-6.627 0-12-5.373-12-12s12-5.373 12-12c3.059 0 5.842 1.154 7.961 3.039l5.657-5.657C34.046 6.053 29.268 4 24 4 12.955 4 4 12.955 4 24s8.955 20 20 20 20-8.955 20-20c0-2.641-.21-5.236-.611-7.743z"
    />
    <path
      fill="#FF3D00"
      d="M6.306 14.691l6.571 4.819C14.655 15.108 18.961 12 24 12c3.059 0 5.842 1.154 7.961 3.039l5.657-5.657C34.046 6.053 29.268 4 24 4 16.318 4 9.656 8.337 6.306 14.691z"
    />
    <path
      fill="#4CAF50"
      d="M24 44c5.166 0 9.86-1.977 13.409-5.192l-6.19-5.238C29.211 35.091 26.715 36 24 36c-5.202 0-9.619-3.317-11.283-7.946l-6.522 5.025C9.505 39.556 16.227 44 24 44z"
    />
    <path
      fill="#1976D2"
      d="M43.611 20.083H42V20H24v8h11.303c-.792 2.237-2.231 4.166-4.087 5.571l6.19 5.238C42.022 35.026 44 30.038 44 24c0-2.641-.21-5.236-.611-7.743z"
    />
  </svg>
);

// --- TYPE DEFINITIONS ---

export interface Testimonial {
  avatarSrc: string;
  name: string;
  handle: string;
  text: string;
}

export interface AuthHighlight {
  icon: React.ReactNode;
  title: string;
  label: string;
  text: string;
}

export type AuthMode = "signin" | "register";

export interface SignInPageProps {
  title?: React.ReactNode;
  description?: React.ReactNode;
  registerTitle?: React.ReactNode;
  registerDescription?: React.ReactNode;
  brand?: React.ReactNode;
  heroImageSrc?: string;
  heroImageAlt?: string;
  testimonials?: Testimonial[];
  highlights?: AuthHighlight[];
  mode?: AuthMode;
  onModeChange?: (mode: AuthMode) => void;
  showModeToggle?: boolean;
  onSignIn?: (event: React.FormEvent<HTMLFormElement>) => void;
  onRegister?: (event: React.FormEvent<HTMLFormElement>) => void;
  onGoogleSignIn?: () => void;
  googleButtonLabel?: string;
  googleBadge?: string;
  onResetPassword?: () => void;
  onCreateAccount?: () => void;
  newUserButtonLabel?: string;
  footer?: React.ReactNode;
  busy?: boolean;
  error?: string;
  notice?: string;
  email?: string;
  onEmailChange?: (value: string) => void;
  password?: string;
  onPasswordChange?: (value: string) => void;
  name?: string;
  onNameChange?: (value: string) => void;
  inviteCode?: string;
  onInviteCodeChange?: (value: string) => void;
  rememberMe?: boolean;
  onRememberMeChange?: (checked: boolean) => void;
  fullViewport?: boolean;
  className?: string;
}

// --- SUB-COMPONENTS ---

const GlassInputWrapper = ({ children }: { children: React.ReactNode }) => (
  <div className="rounded-2xl border border-border bg-card/85 backdrop-blur-sm transition-all duration-150 focus-within:border-[var(--accent)]/60 focus-within:bg-card focus-within:ring-4 focus-within:ring-[var(--accent)]/10">
    {children}
  </div>
);

const TestimonialCard = ({ testimonial, delay }: { testimonial: Testimonial; delay: string }) => (
  <div
    className={cn(
      "animate-testimonial flex w-64 items-start gap-3 rounded-3xl border border-white/15 bg-[#281110]/55 p-5 text-[#fcf9f9] shadow-[0_18px_48px_rgba(18,5,6,0.34)] backdrop-blur-xl",
      delay,
    )}
  >
    {/* eslint-disable-next-line @next/next/no-img-element -- external or local avatar supplied via props */}
    <img src={testimonial.avatarSrc} className="h-10 w-10 rounded-2xl object-cover" alt={`${testimonial.name} avatar`} />
    <div className="text-sm leading-snug">
      <p className="flex items-center gap-1 font-medium text-[#fcf9f9]">{testimonial.name}</p>
      <p className="text-[#f2ddd7]/75">{testimonial.handle}</p>
      <p className="mt-1 text-[#f8eded]/90">{testimonial.text}</p>
    </div>
  </div>
);

const HighlightCard = ({ highlight, delay }: { highlight: AuthHighlight; delay: string }) => (
  <div
    className={cn(
      "animate-testimonial flex min-w-0 flex-1 max-w-[17rem] items-start gap-3 rounded-2xl border border-white/20 bg-[#281110]/64 p-4 text-[#fcf9f9] shadow-[0_18px_44px_rgba(18,5,6,0.38)] backdrop-blur-xl",
      delay,
    )}
  >
    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-white/15 bg-white/12 text-[#f7d5c8]">
      {highlight.icon}
    </div>
    <div className="min-w-0 text-xs leading-snug">
      <p className="font-medium text-[#fcf9f9]">{highlight.title}</p>
      <p className="text-[11px] font-medium text-[#f5e3dc]/85">{highlight.label}</p>
      <p className="mt-1.5 leading-relaxed text-[#fcf5f3]/92">{highlight.text}</p>
    </div>
  </div>
);

// --- MAIN COMPONENT ---

export const SignInPage: React.FC<SignInPageProps> = ({
  title = <span className="font-medium tracking-tight text-foreground">Welcome back</span>,
  description = "Access your account and continue your journey with us",
  registerTitle = <span className="font-medium tracking-tight text-foreground">Activate account</span>,
  registerDescription = "Use your one-time invitation code to create a password.",
  brand,
  heroImageSrc,
  heroImageAlt = "Workspace landscape backdrop",
  testimonials = [],
  highlights = [],
  mode: controlledMode,
  onModeChange,
  showModeToggle = false,
  onSignIn,
  onRegister,
  onGoogleSignIn,
  googleButtonLabel = "Continue with Google",
  googleBadge,
  onResetPassword,
  onCreateAccount,
  newUserButtonLabel = "Create account",
  footer,
  busy = false,
  error,
  notice,
  email,
  onEmailChange,
  password,
  onPasswordChange,
  name,
  onNameChange,
  rememberMe,
  onRememberMeChange,
  fullViewport = true,
  className,
}) => {
  const [showPassword, setShowPassword] = useState(false);
  const [uncontrolledMode, setUncontrolledMode] = useState<AuthMode>("signin");
  const activeMode = controlledMode ?? uncontrolledMode;
  const isRegister = activeMode === "register";

  const switchMode = (next: AuthMode) => {
    setShowPassword(false);
    if (onModeChange) onModeChange(next);
    else setUncontrolledMode(next);
  };

  const handleCreateAccountClick = () => {
    if (onCreateAccount) onCreateAccount();
    else switchMode("register");
  };

  const inputClass =
    "w-full bg-transparent text-sm text-foreground placeholder:text-muted-foreground/75 px-4 py-3.5 rounded-2xl focus-visible:outline-none";

  return (
    <div
      className={cn(
        "flex w-full flex-col bg-background text-foreground md:flex-row",
        fullViewport ? "min-h-[100dvh]" : "min-h-0 flex-1",
        className,
      )}
    >
      {/* Left column: sign-in / new-user activation form */}
      <section className="flex flex-1 items-center justify-center px-6 py-6 sm:px-10 sm:py-10 md:px-12">
        <div className="w-full max-w-[27rem]">
          <div className="flex flex-col gap-4 sm:gap-5">
            {brand && <div className="animate-element animate-delay-100">{brand}</div>}

            <div className="space-y-1.5">
              <h1 className="animate-element animate-delay-100 heading-balance text-3xl font-semibold leading-tight tracking-[-0.03em] sm:text-4xl">
                {isRegister ? registerTitle : title}
              </h1>
              <p className="animate-element animate-delay-200 body-pretty text-sm leading-relaxed text-muted-foreground">
                {isRegister ? registerDescription : description}
              </p>
            </div>

            {showModeToggle && (
              <div
                role="group"
                aria-label="Account access mode"
                className="animate-element animate-delay-200 grid grid-cols-2 rounded-2xl border border-border bg-secondary/75 p-1"
              >
                <button
                  type="button"
                  aria-pressed={!isRegister}
                  onClick={() => switchMode("signin")}
                  className={cn(
                    "btn-press rounded-xl px-3 py-2 text-xs font-medium transition-all",
                    !isRegister
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  Sign in
                </button>
                <button
                  type="button"
                  aria-pressed={isRegister}
                  onClick={() => switchMode("register")}
                  className={cn(
                    "btn-press rounded-xl px-3 py-2 text-xs font-medium transition-all",
                    isRegister
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  Sign up
                </button>
              </div>
            )}

            {isRegister ? (
              <form className="space-y-4" onSubmit={onRegister}>
                <div className="animate-element animate-delay-300 space-y-1.5">
                  <label htmlFor="auth-name" className="text-xs font-medium text-[var(--ink-secondary)]">
                    Full name
                  </label>
                  <GlassInputWrapper>
                    <div className="relative">
                      <User className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground/75" aria-hidden="true" />
                      <input
                        id="auth-name"
                        name="name"
                        type="text"
                        placeholder="Enter your name"
                        required
                        maxLength={100}
                        autoComplete="name"
                        value={name}
                        onChange={onNameChange ? (e) => onNameChange(e.target.value) : undefined}
                        className={cn(inputClass, "pl-10")}
                      />
                    </div>
                  </GlassInputWrapper>
                </div>

                <div className="animate-element animate-delay-400 space-y-1.5">
                  <label htmlFor="auth-register-email" className="text-xs font-medium text-[var(--ink-secondary)]">Email address</label>
                  <GlassInputWrapper>
                    <div className="relative">
                      <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground/75" aria-hidden="true" />
                      <input id="auth-register-email" name="email" type="email" placeholder="Enter your email address"
                        required maxLength={254} autoComplete="email" value={email}
                        onChange={onEmailChange ? e => onEmailChange(e.target.value) : undefined}
                        className={cn(inputClass, "pl-10")} />
                    </div>
                  </GlassInputWrapper>
                </div>

                <div className="animate-element animate-delay-500 space-y-1.5">
                  <label htmlFor="auth-new-password" className="text-xs font-medium text-[var(--ink-secondary)]">
                    Create password
                  </label>
                  <GlassInputWrapper>
                    <div className="relative">
                      <input
                        id="auth-new-password"
                        name="password"
                        type={showPassword ? "text" : "password"}
                        placeholder="At least 12 characters"
                        required
                        minLength={12}
                        maxLength={128}
                        autoComplete="new-password"
                        value={password}
                        onChange={onPasswordChange ? (e) => onPasswordChange(e.target.value) : undefined}
                        className={cn(inputClass, "pr-12")}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword(!showPassword)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        className="absolute inset-y-0 right-3.5 flex items-center text-muted-foreground transition-colors hover:text-foreground"
                      >
                        {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                  </GlassInputWrapper>
                  <p className="text-[11px] text-muted-foreground">Use at least 12 characters.</p>
                </div>

                {error && (
                  <p
                    role="alert"
                    className="rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3.5 py-2.5 text-xs text-[var(--disproved)]"
                  >
                    {error}
                  </p>
                )}

                {notice && (
                  <p
                    role="status"
                    className="rounded-xl border border-[var(--line-strong)] bg-secondary/70 px-3.5 py-2.5 text-xs text-[var(--ink-secondary)]"
                  >
                    {notice}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={busy}
                  className="animate-element animate-delay-600 btn-press w-full rounded-2xl bg-primary py-3.5 text-sm font-medium text-primary-foreground shadow-sm transition-colors hover:bg-[var(--ink-hover)] disabled:pointer-events-none disabled:opacity-60"
                >
                  {busy ? "Creating account…" : "Create account"}
                </button>
              </form>
            ) : (
              <form className="space-y-4" onSubmit={onSignIn}>
                <div className="animate-element animate-delay-300 space-y-1.5">
                  <label htmlFor="auth-email" className="text-xs font-medium text-[var(--ink-secondary)]">
                    Email address
                  </label>
                  <GlassInputWrapper>
                    <div className="relative">
                      <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground/75" aria-hidden="true" />
                      <input
                        id="auth-email"
                        name="email"
                        type="email"
                        placeholder="Enter your email address"
                        required
                        autoComplete="email"
                        value={email}
                        onChange={onEmailChange ? (e) => onEmailChange(e.target.value) : undefined}
                        className={cn(inputClass, "pl-10")}
                      />
                    </div>
                  </GlassInputWrapper>
                </div>

                <div className="animate-element animate-delay-400 space-y-1.5">
                  <label htmlFor="auth-password" className="text-xs font-medium text-[var(--ink-secondary)]">
                    Password
                  </label>
                  <GlassInputWrapper>
                    <div className="relative">
                      <input
                        id="auth-password"
                        name="password"
                        type={showPassword ? "text" : "password"}
                        placeholder="Enter your password"
                        required
                        maxLength={128}
                        autoComplete="current-password"
                        value={password}
                        onChange={onPasswordChange ? (e) => onPasswordChange(e.target.value) : undefined}
                        className={cn(inputClass, "pr-12")}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword(!showPassword)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        className="absolute inset-y-0 right-3.5 flex items-center text-muted-foreground transition-colors hover:text-foreground"
                      >
                        {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                  </GlassInputWrapper>
                </div>

                <div className="animate-element animate-delay-500 flex items-center justify-between text-xs">
                  <label className="flex cursor-pointer items-center gap-2.5 select-none">
                    <input
                      type="checkbox"
                      name="rememberMe"
                      className="custom-checkbox"
                      checked={rememberMe}
                      onChange={onRememberMeChange ? (e) => onRememberMeChange(e.target.checked) : undefined}
                    />
                    <span className="text-[var(--ink-secondary)]">Keep me signed in</span>
                  </label>
                  {onResetPassword && (
                    <button
                      type="button"
                      onClick={onResetPassword}
                      className="font-medium text-[var(--accent)] transition-colors hover:text-[var(--accent-hover)] hover:underline"
                    >
                      Reset password
                    </button>
                  )}
                </div>

                {error && (
                  <p
                    role="alert"
                    className="rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3.5 py-2.5 text-xs text-[var(--disproved)]"
                  >
                    {error}
                  </p>
                )}

                {notice && (
                  <p
                    role="status"
                    className="rounded-xl border border-[var(--line-strong)] bg-secondary/70 px-3.5 py-2.5 text-xs text-[var(--ink-secondary)]"
                  >
                    {notice}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={busy}
                  className="animate-element animate-delay-600 btn-press w-full rounded-2xl bg-primary py-3.5 text-sm font-medium text-primary-foreground shadow-sm transition-colors hover:bg-[var(--ink-hover)] disabled:pointer-events-none disabled:opacity-60"
                >
                  {busy ? "Signing in…" : "Sign in"}
                </button>
              </form>
            )}

            <div className="animate-element animate-delay-700 relative flex items-center justify-center py-0.5">
              <span className="w-full border-t border-border" />
              <span className="absolute bg-background px-3 text-xs text-muted-foreground">
                {isRegister ? "Already have access?" : "Or continue with"}
              </span>
            </div>

            <div className="animate-element animate-delay-800 flex flex-col gap-2.5">
              {onGoogleSignIn && (
                <button
                  type="button"
                  onClick={onGoogleSignIn}
                  disabled={busy}
                  className="btn-press flex w-full items-center justify-center gap-2.5 rounded-2xl border border-border bg-card/80 px-4 py-3 text-sm font-medium text-foreground transition-colors hover:border-[var(--line-strong)] hover:bg-secondary/75 disabled:pointer-events-none disabled:opacity-60"
                >
                  <GoogleIcon />
                  <span>{googleButtonLabel}</span>
                  {googleBadge && (
                    <span className="ml-1 rounded-full border border-border bg-secondary px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
                      {googleBadge}
                    </span>
                  )}
                </button>
              )}

              {isRegister ? (
                <button
                  type="button"
                  onClick={() => switchMode("signin")}
                  className="btn-press flex w-full items-center justify-center gap-2 rounded-2xl border border-border bg-card/80 px-4 py-3 text-sm font-medium text-foreground transition-colors hover:border-[var(--line-strong)] hover:bg-secondary/75"
                >
                  <ArrowLeft className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                  <span>Back to sign in</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleCreateAccountClick}
                  className="btn-press flex w-full items-center justify-center gap-2 rounded-2xl border border-[var(--accent)]/35 bg-[var(--accent-soft)]/70 px-4 py-3 text-sm font-medium text-[var(--accent-hover)] transition-colors hover:border-[var(--accent)]/55 hover:bg-[var(--accent-soft)]"
                >
                  <UserPlus className="h-4 w-4" aria-hidden="true" />
                  <span>{newUserButtonLabel}</span>
                </button>
              )}
            </div>

            {footer ? (
              <div className="animate-element animate-delay-900 text-center text-xs text-muted-foreground">
                {footer}
              </div>
            ) : (
              !isRegister && (
                <p className="animate-element animate-delay-900 text-center text-xs text-muted-foreground">
                  New to our platform?{" "}
                  <button
                    type="button"
                    onClick={handleCreateAccountClick}
                    className="font-medium text-[var(--accent)] transition-colors hover:text-[var(--accent-hover)] hover:underline"
                  >
                    Create account
                  </button>
                </p>
              )
            )}
          </div>
        </div>
      </section>

      {/* Right column: hero artwork + glass highlights or testimonials */}
      {heroImageSrc && (
        <section className="relative hidden flex-1 p-4 md:flex" aria-label="About Axiara">
          <div
            className="animate-slide-right animate-delay-300 relative flex-1 min-h-[34rem] w-full overflow-hidden rounded-3xl border border-border/80 bg-cover bg-center shadow-[0_24px_64px_rgba(40,17,16,0.14)]"
            style={{ backgroundImage: `url(${heroImageSrc})` }}
            role="img"
            aria-label={heroImageAlt}
          >
            {/* Subtle oxblood bottom gradient keeps floating glass cards crisp without obscuring the artwork */}
            <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(180deg,rgba(40,17,16,0.02)_0%,rgba(40,17,16,0.04)_52%,rgba(32,12,13,0.72)_100%)]" />

            {highlights.length > 0 && (
              <div className="absolute inset-x-5 bottom-5 flex justify-center gap-3.5 px-1">
                <HighlightCard highlight={highlights[0]} delay="animate-delay-700" />
                {highlights[1] && (
                  <div className="hidden xl:flex">
                    <HighlightCard highlight={highlights[1]} delay="animate-delay-900" />
                  </div>
                )}
                {highlights[2] && (
                  <div className="hidden 2xl:flex">
                    <HighlightCard highlight={highlights[2]} delay="animate-delay-1000" />
                  </div>
                )}
              </div>
            )}

            {highlights.length === 0 && testimonials.length > 0 && (
              <div className="absolute bottom-8 left-1/2 flex w-full -translate-x-1/2 justify-center gap-4 px-8">
                <TestimonialCard testimonial={testimonials[0]} delay="animate-delay-1000" />
                {testimonials[1] && (
                  <div className="hidden xl:flex">
                    <TestimonialCard testimonial={testimonials[1]} delay="animate-delay-1200" />
                  </div>
                )}
                {testimonials[2] && (
                  <div className="hidden 2xl:flex">
                    <TestimonialCard testimonial={testimonials[2]} delay="animate-delay-1400" />
                  </div>
                )}
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
};
