import { useId } from "react";

import { useUiLabels } from "../i18n/ui";
import type { PersonalNoteDraft } from "./personalNoteDraft";

export function PersonalNoteForm({
  value, onChange, onSave, onCancel, busy, fieldClass, actionClass,
  saveClass = actionClass, saveLabel, cancelLabel, requireText = false, showLabels = false,
}: {
  value: PersonalNoteDraft;
  onChange: (value: PersonalNoteDraft) => void;
  onSave: () => void;
  onCancel: () => void;
  busy: boolean;
  fieldClass: string;
  actionClass: string;
  saveClass?: string;
  saveLabel?: string;
  cancelLabel?: string;
  requireText?: boolean;
  showLabels?: boolean;
}) {
  const ui = useUiLabels();
  const id = useId();
  const titleLabel = ui("Personal note title");
  const textLabel = ui("Personal note text");
  const canSave = !busy && Boolean(value.title.trim() && (!requireText || value.body.trim()));

  return <form className="grid gap-2" onSubmit={(event) => {
    event.preventDefault();
    if (canSave) onSave();
  }}>
    {showLabels && <label htmlFor={id + "-title"} className="font-medium">{titleLabel}</label>}
    <input id={id + "-title"} className={fieldClass} required maxLength={200} value={value.title} autoFocus
      aria-label={titleLabel} placeholder={titleLabel} disabled={busy}
      onChange={(event) => onChange({ ...value, title: event.currentTarget.value })} />
    {showLabels && <label htmlFor={id + "-body"} className="font-medium">{textLabel}</label>}
    <textarea id={id + "-body"} className={fieldClass} rows={4} value={value.body}
      aria-label={textLabel} placeholder={textLabel} disabled={busy} required={requireText}
      onChange={(event) => onChange({ ...value, body: event.currentTarget.value })} />
    <div className="flex flex-wrap gap-2">
      <button type="submit" disabled={!canSave} className={saveClass}>{saveLabel ?? ui("Saved note action")}</button>
      <button type="button" disabled={busy} className={actionClass} onClick={onCancel}>{cancelLabel ?? ui("Close")}</button>
    </div>
  </form>;
}
