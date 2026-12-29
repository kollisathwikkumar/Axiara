import * as React from "react";

import { cn } from "@/lib/utils";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "default" | "ghost" | "outline";
  size?: "default" | "icon" | "sm";
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "default", type = "button", ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex items-center justify-center whitespace-nowrap font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] disabled:pointer-events-none disabled:opacity-50",
          variant === "default" && "bg-[var(--ink)] text-white hover:bg-[var(--ink-hover)]",
          variant === "ghost" && "bg-transparent hover:bg-[var(--surface-subtle)]",
          variant === "outline" && "border border-[var(--line-strong)] bg-transparent hover:bg-[var(--surface-subtle)]",
          size === "default" && "h-9 rounded-lg px-4 text-sm",
          size === "sm" && "h-8 rounded-full px-3 text-xs",
          size === "icon" && "h-8 w-8 rounded-lg p-0",
          className,
        )}
        {...props}
      />
    );
  },
);
Button.displayName = "Button";
