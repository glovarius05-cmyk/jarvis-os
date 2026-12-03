export type BackendStatus =
  | "queued"
  | "running"
  | "blocked"
  | "waiting_approval"
  | "review"
  | "done"
  | "cancelled"
  | "failed"
  | "pending"
  | "approved"
  | "rejected"
  | "denied"
  | "expired"
  | "consumed"
  | "reconciliation_required"
  | "offline"
  | "degraded"
  | "ready"
  | "success"
  | "disabled"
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
  pending: { label: "Pending", classes: "bg-j-brand/15 text-j-accent border-j-brand/40" },
  approved: { label: "Approved", classes: "bg-j-success/15 text-j-success border-j-success/30" },
  rejected: { label: "Rejected", classes: "bg-j-danger/15 text-j-danger border-j-danger/30" },
  denied: { label: "Denied", classes: "bg-j-danger/15 text-j-danger border-j-danger/30" },
  expired: { label: "Expired", classes: "bg-j-elevated text-j-muted border-j-border" },
  consumed: { label: "Consumed", classes: "bg-j-success/15 text-j-success border-j-success/30" },
  reconciliation_required: { label: "Reconcile", classes: "bg-j-warning/15 text-j-warning border-j-warning/30" },
  offline: { label: "Offline", classes: "bg-j-warning/15 text-j-warning border-j-warning/30" },
  degraded: { label: "Degraded", classes: "bg-j-warning/15 text-j-warning border-j-warning/30" },
  ready: { label: "Ready", classes: "bg-j-success/15 text-j-success border-j-success/30" },
  success: { label: "Success", classes: "bg-j-success/15 text-j-success border-j-success/30" },
  disabled: { label: "Disabled", classes: "bg-j-elevated text-j-muted border-j-border" },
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
