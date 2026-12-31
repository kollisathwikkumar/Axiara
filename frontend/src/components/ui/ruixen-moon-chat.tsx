"use client";

import {
  ArrowUpIcon,
  FileUp,
  Paperclip,
  Plus,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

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

      // Match the responsive CSS minimum so desktop keeps its original size.
      const responsiveMin = Number.parseFloat(getComputedStyle(textarea).minHeight) || minHeight;
      if (reset) {
        textarea.style.height = `${responsiveMin}px`;
        textarea.style.overflowY = "hidden";
        return;
      }

      textarea.style.height = `${responsiveMin}px`;
      const cap = maxHeight ?? Infinity;
      const nextHeight = Math.max(responsiveMin, Math.min(textarea.scrollHeight, cap));
      textarea.style.height = `${nextHeight}px`;
      textarea.style.overflowY = textarea.scrollHeight > cap ? "auto" : "hidden";
    },
    [minHeight, maxHeight],
  );

  useEffect(() => {
    const onResize = () => adjustHeight(!textareaRef.current?.value);
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [adjustHeight]);

  return { textareaRef, adjustHeight };
}

export interface MoonChatQuickAction {
  label: string;
  icon?: ReactNode;
  onClick?: () => void;
  href?: string;
}

export interface MoonChatMenuItem {
  label: string;
  description?: string;
  icon?: ReactNode;
  onClick?: () => void;
  href?: string;
  dividerBefore?: boolean;
}

export interface FrostedComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onAttachClick?: () => void;
  attachmentName?: string | null;
  onClearAttachment?: () => void;
  modelLabel?: string | null;
  menuItems?: MoonChatMenuItem[];
  menuPlacement?: "up" | "down";
  submitting?: boolean;
  placeholder?: string;
  error?: string | null;
  quickActions?: MoonChatQuickAction[];
  sectionLinks?: MoonChatQuickAction[];
  focusSignal?: number;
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
  modelLabel,
  menuItems = [],
  menuPlacement = "up",
  submitting = false,
  placeholder = "Ask a question, paste an answer, or attach a CSV dataset...",
  error,
  quickActions = [],
  sectionLinks = [],
  focusSignal = 0,
  className,
}: FrostedComposerProps) {
  const { textareaRef, adjustHeight } = useAutoResizeTextarea({
    minHeight: 76,
    maxHeight: 280,
  });
  const [menuOpen, setMenuOpen] = useState(false);
  const [isMobile, setIsMobile] = useState(false);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 639px)");
    const update = () => setIsMobile(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const menuContainerRef = useRef<HTMLDivElement>(null);

  const canSend = (value.trim().length > 0 || !!attachmentName) && !submitting;

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (e: PointerEvent) => {
      if (menuContainerRef.current && !menuContainerRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  useEffect(() => {
    adjustHeight(!value);
  }, [value, adjustHeight]);

  useEffect(() => {
    if (focusSignal > 0 && textareaRef.current) {
      const el = textareaRef.current;
      el.focus({ preventScroll: true });
      const end = el.value.length;
      el.setSelectionRange(end, end);
    }
  }, [focusSignal, textareaRef]);

  return (
    <div className={cn("w-full", className)}>
      <div ref={menuContainerRef} className="relative">
        {menuOpen && menuItems.length > 0 && (
          <div
            role="menu"
            aria-label="Workspace actions and sections"
            className={cn(
              "fixed left-4 top-20 z-40 max-h-[calc(100svh-6rem)] w-[calc(100vw-2rem)] overflow-y-auto rounded-[20px] sm:absolute sm:left-0 sm:top-auto sm:max-h-[min(60svh,28rem)] sm:w-[min(310px,calc(100vw-32px))] border border-[#FFF4F2]/26 bg-[#2A1112]/90 p-1.5 backdrop-blur-2xl",
              "shadow-[inset_0_1px_0_rgba(255,248,246,0.34),0_20px_56px_rgba(18,5,6,0.52)]",
              menuPlacement === "down" ? "sm:top-full sm:mt-2.5" : "sm:bottom-full sm:mb-2.5",
            )}
          >
            {menuItems.map((item) => {
              const inner = (
                <>
                  {item.icon && (
                    <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center text-[#F8EDED]/82">
                      {item.icon}
                    </span>
                  )}
                  <span className="min-w-0 flex-1 text-left">
                    <span className="block text-[13.5px] font-medium leading-tight text-[#FFF8F7]">
                      {item.label}
                    </span>
                    {item.description && (
                      <span className="mt-0.5 block truncate text-[11.5px] text-[#F8EDED]/60">
                        {item.description}
                      </span>
                    )}
                  </span>
                </>
              );
              return (
                <div key={item.label}>
                  {item.dividerBefore && (
                    <div className="my-1.5 border-t border-[#FFF4F2]/12" role="separator" />
                  )}
                  {item.href ? (
                    <Link
                      href={item.href}
                      role="menuitem"
                      onClick={() => setMenuOpen(false)}
                      className="flex w-full items-start gap-3 rounded-[13px] px-3 py-2.5 transition-colors hover:bg-[#FFF4F2]/12 focus-visible:bg-[#FFF4F2]/14 focus-visible:outline-none"
                    >
                      {inner}
                    </Link>
                  ) : (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setMenuOpen(false);
                        item.onClick?.();
                      }}
                      className="flex w-full items-start gap-3 rounded-[13px] px-3 py-2.5 transition-colors hover:bg-[#FFF4F2]/12 focus-visible:bg-[#FFF4F2]/14 focus-visible:outline-none"
                    >
                      {inner}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}

        <div className="liquid-glass-dark overflow-hidden rounded-[20px] sm:rounded-[26px]">
        {/* Subtle curved optical sheen along the top glass edge */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-6 top-0 h-px bg-gradient-to-r from-transparent via-[#FFF7F5]/60 to-transparent"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-0 h-14 bg-gradient-to-b from-[#FFF7F5]/10 to-transparent"
        />

        {attachmentName && (
          <div className="relative z-10 flex items-center justify-between gap-2 border-b border-[#F8EDED]/14 px-5 py-2.5 text-xs text-[#F8EDED]/90">
            <span className="inline-flex items-center gap-2 truncate">
              <FileUp className="h-3.5 w-3.5 shrink-0 text-[#E2A187]" aria-hidden="true" />
              <span className="truncate font-mono">{attachmentName}</span>
            </span>
            {onClearAttachment && (
              <button
                type="button"
                onClick={onClearAttachment}
                aria-label="Remove attachment"
                className="rounded-full p-1 text-[#F8EDED]/65 transition-colors hover:bg-[#F8EDED]/12 hover:text-[#F8EDED]"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            )}
          </div>
        )}

        <Textarea
          ref={textareaRef}
          value={value}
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
          placeholder={isMobile ? "Message Axiara" : placeholder}
          aria-label={placeholder}
          className={cn(
            "axiara-composer-input relative z-10 min-h-[44px] w-full resize-none border-none bg-transparent px-4 pt-3 pb-1 text-[14px] leading-5 text-[#FFF9F8] sm:min-h-[76px] sm:px-5 sm:pt-4 sm:pb-2 sm:text-[15.5px] sm:leading-relaxed",
            "placeholder:text-[#FFF5F4]/76 focus:outline-none focus-visible:outline-none focus-visible:ring-0 focus-visible:ring-offset-0",
          )}
        />

        <div className="relative z-10 flex items-center justify-between gap-2 px-3 pb-2 pt-0 sm:px-4 sm:pb-3.5 sm:pt-1.5">
          <div className="flex min-w-0 items-center gap-1 sm:gap-1.5">
            {menuItems.length > 0 && (
              <button
                type="button"
                aria-label="Open actions and sections"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                disabled={submitting}
                onClick={() => setMenuOpen((prev) => !prev)}
                className={cn(
                  "relative inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full border-0 transition-[color,background-color,border-color,box-shadow,transform] before:absolute before:inset-1 before:rounded-full before:border before:border-current before:opacity-30 sm:h-8 sm:w-8 sm:before:inset-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#E2A187] disabled:opacity-50",
                  menuOpen
                    ? "text-[#FFFFFF] before:bg-[#F8EDED]/18"
                    : "text-[#F8EDED]/90 before:bg-[#F8EDED]/8 hover:before:bg-[#F8EDED]/14 hover:text-[#FFFFFF]",
                )}
              >
                <Plus
                  className={cn("h-4 w-4 transition-transform duration-150", menuOpen && "rotate-45")}
                  aria-hidden="true"
                />
              </button>
            )}
            {onAttachClick && (
              <Button
                type="button"
                aria-label="Attach file"
                variant="ghost"
                size="sm"
                onClick={onAttachClick}
                disabled={submitting}
                className="h-11 w-11 shrink-0 gap-1.5 rounded-full border border-transparent px-0 sm:w-auto sm:px-2 text-[#F8EDED]/88 sm:h-9 sm:px-3 hover:border-[#F8EDED]/22 hover:bg-[#F8EDED]/12 hover:text-[#FFFFFF]"
              >
                <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="sr-only sm:not-sr-only sm:text-sm">Attach</span>
              </Button>
            )}
            {modelLabel && (
              <span className="min-w-0 select-none truncate px-1 text-[11px] font-medium text-[#F8EDED]/80 sm:px-1.5 sm:text-xs sm:text-[#F8EDED]/68" title={modelLabel}>
                {modelLabel}
              </span>
            )}
          </div>

          <button
            type="button"
            disabled={!canSend}
            onClick={onSubmit}
            aria-label="Verify"
            className={cn(
              "relative inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full transition-[color,background-color,border-color,box-shadow,transform] sm:h-10 sm:w-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#E2A187]",
              canSend
                ? "text-white before:absolute before:inset-1 before:rounded-full before:border before:border-[#F8EDED]/35 before:bg-[var(--accent)] sm:before:inset-0"
                : "cursor-not-allowed text-[#F8EDED]/72 before:absolute before:inset-1 before:rounded-full before:border before:border-[#F8EDED]/26 before:bg-[#F8EDED]/14 sm:before:inset-0",
            )}
          >
            <ArrowUpIcon className="relative h-4 w-4" aria-hidden="true" />
            <span className="sr-only">Send</span>
          </button>
        </div>
      </div>
      </div>

      {error && (
        <p className="mt-2.5 text-center text-xs font-medium text-[#FCE6E7] drop-shadow-sm" role="alert">
          {error}
        </p>
      )}

      {quickActions.length > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5">
          {quickActions.map((action) =>
            action.href ? (
              <Link
                key={action.label}
                href={action.href}
                className="liquid-glass-chip-dark inline-flex h-8.5 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[#F8EDED]/92 hover:text-[#FFFFFF]"
              >
                {action.icon}
                <span>{action.label}</span>
              </Link>
            ) : (
              <button
                key={action.label}
                type="button"
                onClick={action.onClick}
                className="liquid-glass-chip-dark inline-flex h-8.5 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[#F8EDED]/92 hover:text-[#FFFFFF]"
              >
                {action.icon}
                <span>{action.label}</span>
              </button>
            ),
          )}
        </div>
      )}

      {sectionLinks.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center justify-center gap-2.5">
          {sectionLinks.map((action) =>
            action.href ? (
              <Link
                key={action.label}
                href={action.href}
                className="liquid-glass-chip-dark inline-flex h-8.5 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[#F8EDED]/90 hover:text-[#FFFFFF]"
              >
                {action.icon}
                <span>{action.label}</span>
              </Link>
            ) : (
              <button
                key={action.label}
                type="button"
                onClick={action.onClick}
                className="liquid-glass-chip-dark inline-flex h-8.5 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[#F8EDED]/90 hover:text-[#FFFFFF]"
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
      <div className="relative z-10 w-full max-w-4xl">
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
