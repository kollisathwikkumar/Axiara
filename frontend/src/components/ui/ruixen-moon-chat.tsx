"use client";

import {
  ArrowUpIcon,
  FileUp,
  Lock,
  Paperclip,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

interface AutoResizeProps {
  minHeight: number;
  maxHeight?: number;
}

function useAutoResizeTextarea({ minHeight, maxHeight }: AutoResizeProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const adjustHeight = useCallback(
    (reset?: boolean) => {
      const textarea = textareaRef.current;
      if (!textarea) return;

      if (reset) {
        textarea.style.height = `${minHeight}px`;
        return;
      }

      textarea.style.height = `${minHeight}px`;
      const newHeight = Math.max(minHeight, Math.min(textarea.scrollHeight, maxHeight ?? Infinity));
      textarea.style.height = `${newHeight}px`;
    },
    [minHeight, maxHeight],
  );

  useEffect(() => {
    if (textareaRef.current) textareaRef.current.style.height = `${minHeight}px`;
  }, [minHeight]);

  return { textareaRef, adjustHeight };
}

export interface MoonChatQuickAction {
  label: string;
  icon: ReactNode;
  onClick?: () => void;
  href?: string;
}

export interface FrostedComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onAttachClick?: () => void;
  attachmentName?: string | null;
  onClearAttachment?: () => void;
  privateMode?: boolean;
  onTogglePrivate?: () => void;
  submitting?: boolean;
  placeholder?: string;
  error?: string | null;
  quickActions?: MoonChatQuickAction[];
  className?: string;
}

/**
 * Frosted oxblood composer floating directly over the permanent meadow artwork.
 * Identical appearance before and after sending a message.
 */
export function FrostedComposer({
  value,
  onChange,
  onSubmit,
  onAttachClick,
  attachmentName,
  onClearAttachment,
  privateMode = true,
  onTogglePrivate,
  submitting = false,
  placeholder = "Ask a question, paste an answer, or attach a CSV dataset...",
  error,
  quickActions = [],
  className,
}: FrostedComposerProps) {
  const { textareaRef, adjustHeight } = useAutoResizeTextarea({
    minHeight: 50,
    maxHeight: 168,
  });

  const canSend = (value.trim().length > 0 || !!attachmentName) && !submitting;

  useEffect(() => {
    if (!value) adjustHeight(true);
  }, [value, adjustHeight]);

  return (
    <div className={cn("w-full", className)}>
      <div className="rounded-2xl border border-[#F8EDED]/18 bg-[#281110]/78 shadow-[0_20px_56px_rgba(20,7,8,0.40)] backdrop-blur-xl transition-colors focus-within:border-[#E2A187]/55">
        {attachmentName && (
          <div className="flex items-center justify-between gap-2 border-b border-[#F8EDED]/12 px-4 py-2 text-xs text-[#F8EDED]/85">
            <span className="inline-flex items-center gap-2 truncate">
              <FileUp className="h-3.5 w-3.5 shrink-0 text-[#E2A187]" aria-hidden="true" />
              <span className="truncate font-mono">{attachmentName}</span>
            </span>
            {onClearAttachment && (
              <button
                type="button"
                onClick={onClearAttachment}
                aria-label="Remove attachment"
                className="rounded p-0.5 text-[#F8EDED]/60 hover:bg-[#F8EDED]/10 hover:text-[#F8EDED]"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            )}
          </div>
        )}

        <Textarea
          ref={textareaRef}
          value={value}
          disabled={submitting}
          onChange={(e) => {
            onChange(e.target.value);
            adjustHeight();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (canSend) onSubmit();
            }
          }}
          placeholder={placeholder}
          className={cn(
            "min-h-[50px] w-full resize-none border-none bg-transparent px-4 py-3 text-[15px] leading-relaxed text-[#F8EDED]",
            "placeholder:text-[#F8EDED]/50 focus-visible:ring-0 focus-visible:ring-offset-0",
          )}
          style={{ overflow: "hidden" }}
        />

        <div className="flex items-center justify-between gap-2 px-3 pb-3 pt-1">
          <div className="flex items-center gap-1.5">
            {onAttachClick && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onAttachClick}
                disabled={submitting}
                className="gap-1.5 rounded-full px-2.5 text-[#F8EDED]/80 hover:bg-[#F8EDED]/10 hover:text-[#F8EDED]"
              >
                <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Attach</span>
              </Button>
            )}

            {onTogglePrivate && (
              <button
                type="button"
                onClick={onTogglePrivate}
                disabled={submitting}
                title={
                  privateMode
                    ? "Private mode on — nothing leaves this device"
                    : "External proposals allowed through Axiara Shield"
                }
                className={cn(
                  "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
                  privateMode
                    ? "border-[#E2A187]/35 bg-[#F8EDED]/10 text-[#F8EDED]"
                    : "border-[#F8EDED]/18 bg-transparent text-[#F8EDED]/68 hover:text-[#F8EDED]",
                )}
              >
                <Lock className="h-3 w-3" aria-hidden="true" />
                {privateMode ? "Private" : "Shielded"}
              </button>
            )}
          </div>

          <button
            type="button"
            disabled={!canSend}
            onClick={onSubmit}
            aria-label="Verify"
            className={cn(
              "inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#E2A187]",
              canSend
                ? "bg-[var(--accent)] text-white hover:bg-[var(--accent-hover)]"
                : "cursor-not-allowed border border-[#F8EDED]/18 bg-[#F8EDED]/14 text-[#F8EDED]/70",
            )}
          >
            <ArrowUpIcon className="h-4 w-4" aria-hidden="true" />
            <span className="sr-only">Send</span>
          </button>
        </div>
      </div>

      {error && (
        <p className="mt-2.5 text-center text-xs font-medium text-[#FCE6E7] drop-shadow-sm" role="alert">
          {error}
        </p>
      )}

      {quickActions.length > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          {quickActions.map((action) =>
            action.href ? (
              <Link
                key={action.label}
                href={action.href}
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[#F8EDED]/18 bg-[#281110]/64 px-3 text-xs font-medium text-[#F8EDED]/88 backdrop-blur-md transition-colors hover:border-[#F8EDED]/38 hover:bg-[#281110]/84 hover:text-[#F8EDED]"
              >
                {action.icon}
                <span>{action.label}</span>
              </Link>
            ) : (
              <button
                key={action.label}
                type="button"
                onClick={action.onClick}
                className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[#F8EDED]/18 bg-[#281110]/64 px-3 text-xs font-medium text-[#F8EDED]/88 backdrop-blur-md transition-colors hover:border-[#F8EDED]/38 hover:bg-[#281110]/84 hover:text-[#F8EDED]"
              >
                {action.icon}
                <span>{action.label}</span>
              </button>
            ),
          )}
        </div>
      )}
    </div>
  );
}

/** Backwards-compatible wrapper rendering the full-bleed plain meadow chat stage. */
export default function RuixenMoonChat(
  props: FrostedComposerProps & { backgroundImage?: string; subtitle?: string },
) {
  const {
    backgroundImage = "/axiara-ask-bg.jpg",
    subtitle = "Ask in plain English — isolated engines verify the answer.",
    ...composerProps
  } = props;

  return (
    <div
      className="relative flex min-h-screen w-full flex-col items-center justify-end bg-cover bg-center bg-no-repeat px-4 pb-[9vh] pt-24 sm:px-6"
      style={{ backgroundImage: `url('${backgroundImage}')` }}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[linear-gradient(180deg,rgba(247,243,242,0.04)_0%,transparent_48%,rgba(32,12,13,0.42)_74%,rgba(32,12,13,0.82)_100%)]"
      />
      <div className="relative z-10 w-full max-w-3xl">
        <div className="mb-5 text-center">
          <h1 className="text-[clamp(1.65rem,3vw,2.25rem)] font-semibold tracking-[-0.03em] text-[#281110]">
            What would you like to verify?
          </h1>
          <p className="mt-1.5 text-sm font-medium text-[#4D292A]">{subtitle}</p>
        </div>
        <FrostedComposer {...composerProps} />
      </div>
    </div>
  );
}
