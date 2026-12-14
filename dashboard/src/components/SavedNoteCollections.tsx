import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, type NoteCollectionFilters, type SavedNoteCollection } from "../api/client";
import { useUiLabels } from "../i18n/ui";

const button = "rounded-md border border-j-border px-2 py-1 text-xs text-j-text hover:border-j-accent focus-visible:outline-j-focus disabled:opacity-50";

export function SavedNoteCollections({ brain, selectedId, onApply, onForget, filters, hasUnappliedSearch }: {
  brain: string;
  selectedId: string | null;
  onApply: (item: SavedNoteCollection) => void;
  onForget: (id: string) => void;
  filters: NoteCollectionFilters;
  hasUnappliedSearch: boolean;
}) {
  const ui = useUiLabels();
  const [items, setItems] = useState<SavedNoteCollection[] | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [error, setError] = useState<"load" | "write" | null>(null);

  useEffect(() => {
    let current = true;
    void api.listNoteCollections(brain).then(
      (r) => { if (current && r.brain === brain) setItems(r.collections); },
      () => { if (current) setError("load"); },
    );
    return () => { current = false; };
  }, [brain]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (lock.current || !name.trim() || hasUnappliedSearch) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    try {
      const item = await api.saveNoteCollection(brain, name, filters);
      setItems((old) => [...(old ?? []), item].sort((a, b) => a.name.localeCompare(b.name)));
      setName("");
      onApply(item);
    } catch { setError("write"); }
    finally { lock.current = false; setBusy(false); }
  }

  async function remove(item: SavedNoteCollection) {
    if (lock.current || !window.confirm(ui("Delete note collection confirmation"))) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    try {
      await api.removeNoteCollection(brain, item.id);
      setItems((old) => old?.filter((other) => other.id !== item.id) ?? []);
      onForget(item.id);
    } catch { setError("write"); }
    finally { lock.current = false; setBusy(false); }
  }

  return <details className="rounded-lg border border-j-border/60 px-2 py-1.5">
    <summary className="cursor-pointer text-xs font-semibold text-j-text">{ui("Saved note collections")}</summary>
    <section aria-label={ui("Saved note collections")} className="space-y-2 pt-2">
      {error && <p role="status" className="text-xs text-j-secondary">{ui(error === "load" ? "Cannot load note collections" : "Note collection failed")}</p>}
      {items?.length === 0 && <p className="text-xs text-j-muted">{ui("No saved note collections")}</p>}
      <ul className="max-h-40 space-y-1 overflow-auto">
        {items?.map((item) => <li key={item.id} className="flex items-center gap-1">
          <button type="button" aria-pressed={selectedId === item.id} disabled={busy}
            className={`${button} min-w-0 flex-1 truncate text-left ${selectedId === item.id ? "bg-j-brand/15 text-j-accent" : ""}`}
            onClick={() => onApply(item)}>{item.name}</button>
          <button type="button" className={button} disabled={busy}
            aria-label={`${ui("Delete note collection")}: ${item.name}`} title={ui("Delete note collection")}
            onClick={() => void remove(item)}>×</button>
        </li>)}
      </ul>
      <form onSubmit={save} className="grid gap-1">
        <input value={name} onChange={(event) => setName(event.target.value)} maxLength={60}
          aria-label={ui("Note collection name")} placeholder={ui("Note collection name")}
          className="min-w-0 rounded-md border border-j-border bg-j-background p-2 text-xs text-j-text" />
        <button type="submit" className={button} disabled={busy || !items || !name.trim() || hasUnappliedSearch}>{ui("Save note collection")}</button>
        {hasUnappliedSearch && <p className="text-xs text-j-muted">{ui("Apply filters before saving")}</p>}
      </form>
    </section>
  </details>;
}
