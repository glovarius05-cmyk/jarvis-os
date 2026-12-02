import React from "react";

export type BackendStatus =
  | "queued"
  | "running"
  | "blocked"
  | "waiting_approval"
  | "review"
  | "done"
  | "cancelled"
  | "failed"
  | "unknown";

const STATUS_STYLE: Record<BackendStatus, { label: string; classes: string }> = {
  queued: { label: "Queued", classes: "bg-j-elevated text-j-secondary border-j-border" },
  running: { label: "Running", classes: "bg-j-info/15 text-j-info border-j-info/30" },
  blocked: { label: "Blocked", classes: "bg-j-warning/15 text-j-warning border-j-warning/30" },
  waiting_approval: { label: "Approval", classes: "bg-j-brand/15 text-j-accent border-j-brand/40" },
  review: { label: "Review", classes: "bg-j-info/15 text-j-info border-j-info/30" },
  done: { label: "Done", classes: "bg-j-success/15 text-j-success border-j-success/30" },
  cancelled: { label: "Cancelled", classes: "bg-j-elevated text-j-muted border-j-border" },
  failed: { label: "Failed", classes: "bg-j-danger/15 text-j-danger border-j-danger/30" },
  unknown: { label: "Unknown", classes: "bg-j-elevated text-j-muted border-j-border" },
};

export function StatusBadge({
  status,
  label,
  className = "",
}: {
  status: BackendStatus | string;
  label?: string;
  className?: string;
}) {
  const normalized = (status in STATUS_STYLE ? status : "unknown") as BackendStatus;
  const cfg = STATUS_STYLE[normalized];
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${cfg.classes} ${className}`}
    >
      {label ?? cfg.label}
    </span>
  );
}
