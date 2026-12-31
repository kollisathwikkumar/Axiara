import * as React from "react";

import { cn } from "@/lib/utils";

export type TextareaProps = React.TextareaHTMLAttributes<HTMLTextAreaElement>;

export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(({ className, ...props }, ref) => {
  const hasPlaceholderColor = typeof className === "string" && className.includes("placeholder:text-");
  const hasTextSize = typeof className === "string" && className.split(/\s+/).some((token) =>
    /^(?:[^ ]+:)?text-(?:xs|sm|base|lg|xl|\d+xl)(?:\/[^ ]+)?$/.test(token) ||
    /^(?:[^ ]+:)?text-\[(?:length:|(?:\d*\.?\d+)(?:px|rem|em|vw|vh|%))/.test(token),
  );
  return (
    <textarea
      ref={ref}
      className={cn(
        "flex w-full rounded-md bg-transparent outline-none disabled:cursor-not-allowed disabled:opacity-50",
        !hasTextSize && "text-sm",
        !hasPlaceholderColor && "placeholder:text-[var(--ink-muted)]",
        className,
      )}
      {...props}
    />
  );
});
Textarea.displayName = "Textarea";
