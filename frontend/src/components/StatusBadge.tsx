import {
  AlertTriangle,
  CheckCircle2,
  CircleSlash,
  Clock,
  FlaskConical,
  HelpCircle,
  Loader2,
  XCircle,
} from "lucide-react";

import type { RunState, VerificationStatus } from "@/lib/api";

export function VerificationBadge({ status }: { status: VerificationStatus | string }) {
  switch (status) {
    case "PROVED_SCOPED":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--proved-border)] bg-[var(--proved-bg)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--proved)]">
          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
          PROVED_SCOPED
        </span>
      );
    case "TESTED_SNAPSHOT":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--tested-border)] bg-[var(--tested-bg)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--tested)]">
          <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
          TESTED_SNAPSHOT
        </span>
      );
    case "DISPROVED":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--disproved)]">
          <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
          DISPROVED
        </span>
      );
    case "REJECTED":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--disproved)]">
          <CircleSlash className="h-3.5 w-3.5" aria-hidden="true" />
          REJECTED
        </span>
      );
    case "PENDING":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--line-strong)] bg-[var(--surface-muted)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--ink-secondary)]">
          <Clock className="h-3.5 w-3.5" aria-hidden="true" />
          PENDING
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--unknown-border)] bg-[var(--unknown-bg)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--unknown)]">
          <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />
          UNKNOWN
        </span>
      );
  }
}

export function RunStateBadge({ state }: { state: RunState | string }) {
  const isActive = state === "QUEUED" || state === "VALIDATING" || state === "RUNNING" || state === "VERIFYING";
  const isWarn = state === "NEEDS_REVIEW";
  const isErr = state === "FAILED" || state === "REJECTED" || state === "CANCELLED";

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] font-medium ${
        isWarn
          ? "border-[var(--tested-border)] bg-[var(--tested-bg)] text-[var(--tested)]"
          : isErr
            ? "border-[var(--disproved-border)] bg-[var(--disproved-bg)] text-[var(--disproved)]"
            : "border-[var(--line)] bg-[var(--surface-muted)] text-[var(--ink-secondary)]"
      }`}
    >
      {isActive && <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />}
      {isWarn && <AlertTriangle className="h-3 w-3" aria-hidden="true" />}
      {state}
    </span>
  );
}
