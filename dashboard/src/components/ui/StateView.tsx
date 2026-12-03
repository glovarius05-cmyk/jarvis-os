import { AlertTriangle, CheckCircle2, Clock, Inbox, Loader2, Lock, WifiOff } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";

export type ViewStateKind =
  | "loading"
  | "empty"
  | "error"
  | "disabled"
  | "pending"
  | "offline"
  | "success";

export interface StateViewProps {
  kind: ViewStateKind;
  title: string;
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
  children?: ReactNode;
  className?: string;
}

const ICON_MAP: Record<ViewStateKind, ReactNode> = {
  loading: <Loader2 className="w-5 h-5 animate-spin text-j-accent" aria-hidden="true" />,
  empty: <Inbox className="w-5 h-5 text-j-muted" aria-hidden="true" />,
  error: <AlertTriangle className="w-5 h-5 text-j-danger" aria-hidden="true" />,
  disabled: <Lock className="w-5 h-5 text-j-muted" aria-hidden="true" />,
  pending: <Clock className="w-5 h-5 text-j-warning" aria-hidden="true" />,
  offline: <WifiOff className="w-5 h-5 text-j-warning" aria-hidden="true" />,
  success: <CheckCircle2 className="w-5 h-5 text-j-success" aria-hidden="true" />,
};

export function StateView({
  kind,
  title,
  description,
  actionLabel,
  onAction,
  children,
  className = "",
}: StateViewProps) {
  const isAlert = kind === "error" || kind === "offline";
  return (
    <div
      role={isAlert ? "alert" : "status"}
      aria-live={isAlert ? "assertive" : "polite"}
      className={`rounded-xl border border-j-border bg-j-surface/70 p-4 flex items-start gap-3 ${className}`}
    >
      <div className="mt-0.5 shrink-0">{ICON_MAP[kind]}</div>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-sm font-medium text-j-text">{title}</p>
        {description && <p className="text-xs text-j-muted leading-relaxed">{description}</p>}
        {children}
        {actionLabel && onAction && (
          <div className="pt-1">
            <Button size="sm" variant="secondary" onClick={onAction}>
              {actionLabel}
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
