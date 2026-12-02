import React from "react";

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
  hint?: string;
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ label, error, hint, id, className = "", ...props }, ref) => {
    const inputId = id || React.useId();
    return (
      <div className="flex flex-col gap-1.5">
        {label && (
          <label htmlFor={inputId} className="text-xs font-medium text-j-secondary">
            {label}
          </label>
        )}
        <input
          ref={ref}
          id={inputId}
          aria-invalid={error ? true : undefined}
          className={`min-h-[40px] w-full rounded-[var(--j-radius-md)] bg-j-surface px-3 py-2 text-sm text-j-text placeholder:text-j-muted border ${
            error ? "border-j-danger" : "border-j-border"
          } focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-j-focus disabled:opacity-50 ${className}`}
          {...props}
        />
        {error && <span className="text-xs text-j-danger">{error}</span>}
        {!error && hint && <span className="text-xs text-j-muted">{hint}</span>}
      </div>
    );
  }
);
Input.displayName = "Input";

export interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
  error?: string;
}

export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  ({ label, error, id, className = "", ...props }, ref) => {
    const inputId = id || React.useId();
    return (
      <div className="flex flex-col gap-1.5">
        {label && (
          <label htmlFor={inputId} className="text-xs font-medium text-j-secondary">
            {label}
          </label>
        )}
        <textarea
          ref={ref}
          id={inputId}
          aria-invalid={error ? true : undefined}
          className={`w-full rounded-[var(--j-radius-md)] bg-j-surface px-3 py-2 text-sm text-j-text placeholder:text-j-muted border ${
            error ? "border-j-danger" : "border-j-border"
          } focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-j-focus disabled:opacity-50 ${className}`}
          {...props}
        />
        {error && <span className="text-xs text-j-danger">{error}</span>}
      </div>
    );
  }
);
Textarea.displayName = "Textarea";
