import React from "react";
import { Loader2 } from "lucide-react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "destructive";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-j-brand text-j-on-brand hover:bg-j-accent border border-transparent font-semibold",
  secondary:
    "bg-j-elevated text-j-text hover:bg-j-card border border-j-border font-medium",
  ghost:
    "bg-transparent text-j-secondary hover:text-j-text hover:bg-j-elevated border border-transparent font-medium",
  destructive:
    "bg-j-danger/15 text-j-danger hover:bg-j-danger/25 border border-j-danger/40 font-semibold",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-8 px-3 text-xs rounded-[var(--j-radius-sm)]",
  md: "min-h-[40px] px-4 py-2 text-sm rounded-[var(--j-radius-md)]",
  lg: "min-h-[44px] px-5 py-2.5 text-base rounded-[var(--j-radius-md)]",
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ variant = "primary", size = "md", loading = false, disabled, className = "", children, ...props }, ref) => {
    const isDisabled = disabled || loading;
    return (
      <button
        ref={ref}
        disabled={isDisabled}
        aria-busy={loading || undefined}
        className={`inline-flex items-center justify-center gap-2 transition-colors duration-[var(--j-fast)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-j-focus disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
        {...props}
      >
        {loading && <Loader2 className="w-4 h-4 animate-spin shrink-0" aria-hidden="true" />}
        {children}
      </button>
    );
  }
);
Button.displayName = "Button";
