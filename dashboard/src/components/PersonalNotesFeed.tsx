import { useContext, useEffect, useRef, useState, type FormEvent } from "react";
import { api, type SavedNoteCollection } from "../api/client";
import { SavedNoteCollections } from "./SavedNoteCollections";
import { NoteCalendar, localDayRange } from "./NoteCalendar";
import { UiLocale, useUiLabels } from "../i18n/ui";

const PAGE_SIZE = 20;
type Feed = Awaited<ReturnType<typeof api.listPersonalNotes>>;
type Note = Feed["notes"][number];
type NoteStatus = Note["status"];
const button = "rounded-md border border-j-border px-2 py-1 text-xs text-j-text focus-visible:outline-j-focus disabled:opacity-50";

export function PersonalNotesFeed({ brain, vaultRevision, openFile, onCreated, onStatusChanged, lockedPath }: {
  brain: string;
  vaultRevision: number;
  openFile: (path: string) => void;
  onCreated: () => Promise<void>;
  onStatusChanged: (path: string) => void;
  lockedPath?: string;
}) {
  const ui = useUiLabels();
  const locale = useContext(UiLocale);
  const [body, setBody] = useState("");
  const [offset, setOffset] = useState(0);
  const [searchText, setSearchText] = useState("");
  const [tagText, setTagText] = useState("");
  const [filters, setFilters] = useState({ q: "", tag: "" });
  const [createdDay, setCreatedDay] = useState<Date | null>(null);
  const [revision, setRevision] = useState(0);
  const [onlyOpenTasks, setOnlyOpenTasks] = useState(false);
  const [selectedCollection, setSelectedCollection] = useState<string | null>(null);
  const [view, setView] = useState<NoteStatus>("active");
  const [feed, setFeed] = useState<Feed | null>(null);
  const [pinned, setPinned] = useState<Feed | null>(null);
  const [updating, setUpdating] = useState(false);
  const statusLock = useRef(false);
  const [updateMessage, setUpdateMessage] = useState<"ok" | "error" | null>(null);
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<"saved" | "error" | null>(null);
  const requestId = useRef<string | null>(null);
  const lock = useRef(false);

  useEffect(() => {
    let current = true;
    setFeed(null);
    setFailed(false);
    setPinned(null);
    const day = createdDay ? localDayRange(createdDay) : undefined;
    if (view === "active") {
      void api.listPersonalNotes(brain, 0, filters.q, filters.tag, day, "pinned", onlyOpenTasks).then(
        (result) => { if (current && result.brain === brain) setPinned(result); },
        () => { /* The dedicated pinned view reports loading errors. */ },
      );
    }
    void api.listPersonalNotes(brain, offset, filters.q, filters.tag, day, view, onlyOpenTasks).then(
      (result) => {
        if (!current || result.brain !== brain) return;
        if (!result.notes.length && offset > 0) setOffset(Math.max(0, offset - PAGE_SIZE));
        else setFeed(result);
      },
      () => { if (current) setFailed(true); },
    );
    return () => { current = false; };
  }, [brain, offset, revision, vaultRevision, filters, createdDay, view, onlyOpenTasks]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (lock.current || !body.trim()) return;
    lock.current = true;
    setSaving(true);
    setNotice(null);
    try {
      requestId.current ??= window.crypto.randomUUID();
      await api.createQuickNote(brain, body, requestId.current);
      requestId.current = null;
      setBody("");
      setNotice("saved");
      setView("active");
      setSelectedCollection(null);
      setOffset(0);
      setRevision((value) => value + 1);
      void onCreated();
    } catch {
      setNotice("error");
    } finally {
      lock.current = false;
      setSaving(false);
    }
  }

  async function updateStatus(note: Note, status: NoteStatus) {
    if (!note.sha256 || statusLock.current || lockedPath === note.path) return;
    statusLock.current = true;
    setUpdating(true);
    setUpdateMessage(null);
    try {
      await api.changePersonalNoteStatus(brain, note.path, status, note.sha256);
      setUpdateMessage("ok");
      onStatusChanged(note.path);
    } catch {
      setUpdateMessage("error");
    } finally {
      statusLock.current = false;
      setUpdating(false);
      setRevision((value) => value + 1);
    }
  }

  function applyCollection(item: SavedNoteCollection) {
    setSelectedCollection(item.id);
    setOffset(0);
    setFilters({ q: item.q, tag: item.tag });
    setSearchText(item.q);
    setTagText(item.tag);
    setView(item.view);
    setOnlyOpenTasks(item.open_tasks);
    setCreatedDay(item.day ? new Date(item.day + "T00:00:00") : null);
  }

  const collectionDay = createdDay
    ? [createdDay.getFullYear(), createdDay.getMonth() + 1, createdDay.getDate()]
      .map((part, i) => String(part).padStart(i === 0 ? 4 : 2, "0")).join("-")
    : null;

  function renderCard(note: Note) {
    return (
      <li key={note.path} className="rounded-lg border border-j-border/60 bg-j-card">
        <button type="button" onClick={() => openFile(note.path)}
          className="block w-full min-w-0 rounded-lg p-2 text-left hover:bg-j-elevated focus-visible:outline-j-focus">
          <span className="block truncate text-sm font-semibold text-j-text">{note.title}</span>
          <span className="block text-xs text-j-muted">{note.created_at > 0 && new Date(note.created_at * 1000).toLocaleString(locale)}</span>
          {note.preview && <span className="mt-1 block line-clamp-2 break-words text-xs text-j-secondary">{note.preview}</span>}
        </button>
        {!!note.tags?.length && <div className="flex flex-wrap gap-1 px-2 py-1">
          {note.tags.map((tag) => <button key={tag} type="button" className={`${button} max-w-full truncate`}
            onClick={() => { setSelectedCollection(null); setTagText(tag); setOffset(0); setFilters({ ...filters, tag }); }}>
            #{tag}
          </button>)}
        </div>}
        <div className="flex flex-wrap gap-1 px-2 pb-2">
          {note.status !== "archived" && <button type="button" className={button}
            disabled={updating || !note.sha256 || lockedPath === note.path}
            onClick={() => void updateStatus(note, note.status === "pinned" ? "active" : "pinned")}>
            {ui(note.status === "pinned" ? "Unpin note" : "Pin note")}
          </button>}
          <button type="button" className={button} disabled={updating || !note.sha256 || lockedPath === note.path}
            onClick={() => void updateStatus(note, note.status === "archived" ? "active" : "archived")}>
            {ui(note.status === "archived" ? "Restore note to feed" : "Archive note")}
          </button>
        </div>
      </li>
    );
  }

  return (
    <section className="space-y-3 p-3" aria-label={ui("Notes feed")}>
      <form onSubmit={save} className="space-y-2">
        <label htmlFor="brain-quick-note" className="text-sm font-semibold text-j-text">{ui("Quick note")}</label>
        <textarea id="brain-quick-note" rows={3} maxLength={20000}
          className="w-full rounded-md border border-j-border bg-j-background p-2 text-sm text-j-text"
          placeholder={ui("Quick note hint")} value={body} disabled={saving}
          onChange={(event) => { setBody(event.target.value); setNotice(null); requestId.current = null; }} />
        <button type="submit" disabled={saving || !body.trim()} className={button}>{ui(saving ? "Saving..." : "Saved note action")}</button>
        {notice && <p role="status" className="text-xs text-j-secondary">{ui(notice === "saved" ? "Saved to personal notes" : "Failed to create note")}</p>}
      </form>
      <SavedNoteCollections brain={brain} selectedId={selectedCollection} onApply={applyCollection}
        onForget={(id) => { if (id === selectedCollection) setSelectedCollection(null); }}
        filters={{ ...filters, day: collectionDay, view, open_tasks: onlyOpenTasks }}
        hasUnappliedSearch={searchText.trim() !== filters.q || tagText.trim() !== filters.tag} />
      <form className="grid gap-2" role="search" onSubmit={(event) => {
        event.preventDefault(); setSelectedCollection(null); setOffset(0); setFilters({ q: searchText.trim(), tag: tagText.trim() });
      }}>
        <input type="search" aria-label={ui("Search personal note text")} placeholder={ui("Search personal note text")}
          maxLength={200} value={searchText} onChange={(event) => setSearchText(event.target.value)}
          className="min-w-0 rounded-md border border-j-border bg-j-background p-2 text-sm text-j-text" />
        <input type="text" aria-label={ui("Filter by tag")} placeholder={ui("Filter by tag")}
          maxLength={128} value={tagText} onChange={(event) => setTagText(event.target.value)}
          className="min-w-0 rounded-md border border-j-border bg-j-background p-2 text-sm text-j-text" />
        <div className="flex flex-wrap gap-2">
          <button type="submit" className={button}>{ui("Find in feed")}</button>
          <button type="button" className={button} onClick={() => {
            setSearchText(""); setTagText(""); setOffset(0); setFilters({ q: "", tag: "" }); setCreatedDay(null);
            setOnlyOpenTasks(false); setSelectedCollection(null); setView("active");
          }}>{ui("Reset feed filters")}</button>
        </div>
      </form>
      <NoteCalendar selected={createdDay} onSelect={(day) => { setSelectedCollection(null); setOffset(0); setCreatedDay(day); }} />
      <label className="flex items-center gap-2 text-xs text-j-text">
        <input type="checkbox" checked={onlyOpenTasks} onChange={(event) => {
          setSelectedCollection(null); setOffset(0); setOnlyOpenTasks(event.target.checked);
        }} />
        {ui("Only open checklists")}
      </label>
      <button className={button} type="button" onClick={() => { setOffset(0); setRevision((value) => value + 1); }}>{ui("Обновить")}</button>
      <div role="group" aria-label={ui("Note collections")} className="flex flex-wrap gap-1">
        {([["active", "Active notes"], ["pinned", "Pinned notes"], ["archived", "Archived notes"]] as const)
          .map(([id, label]) => <button key={id} type="button" aria-pressed={view === id}
            className={`${button} ${view === id ? "bg-j-brand/15 text-j-accent" : ""}`}
            onClick={() => { setView(id); setSelectedCollection(null); setOffset(0); setUpdateMessage(null); }}>{ui(label)}</button>)}
      </div>
      {updateMessage && <p role="status" className="text-xs text-j-secondary">
        {ui(updateMessage === "ok" ? "Note status updated" : "Note status not changed")}
      </p>}
      {view === "active" && !!pinned?.notes.length && <section aria-label={ui("Pinned notes")} className="space-y-1.5">
        <h3 className="text-xs font-semibold text-j-text">{ui("Pinned notes")}</h3>
        <ul className="max-h-60 space-y-2 overflow-auto">{pinned.notes.slice(0, 4).map(renderCard)}</ul>
      </section>}
      {failed ? (
        <p role="status" className="text-xs text-j-secondary">{ui("Notes feed unavailable")}</p>
      ) : !feed ? (
        <p role="status" className="text-xs text-j-secondary">{ui("Loading notes")}</p>
      ) : (
        <>
          {!feed.notes.length && !pinned?.notes.length && <p className="text-xs text-j-secondary">{ui(filters.q || filters.tag || createdDay || onlyOpenTasks || view !== "active" ? "No matching notes" : "No personal notes yet")}</p>}
          <ul className="max-h-[52vh] space-y-2 overflow-auto">{feed.notes.map(renderCard)}</ul>
          {feed.limited && <p role="status" className="text-xs text-j-secondary">{ui("Large notes scanned partially")}</p>}
          <div className="flex gap-2">
            {offset > 0 && <button type="button" className={button} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>{ui("Previous notes")}</button>}
            {feed.next_offset !== null && <button type="button" className={button} onClick={() => setOffset(feed.next_offset!)}>{ui("Older notes")}</button>}
          </div>
        </>
      )}
    </section>
  );
}
