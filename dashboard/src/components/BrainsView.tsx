import { UiLocale, useUiLabels } from "../i18n/ui";
import { createPortal } from "react-dom";
import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  Brain,
  ChevronDown,
  ChevronRight,
  Cloud,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  Folder,
  FolderDown,
  GitBranch,
  LibraryBig,
  Paperclip,
  Plus,
  Settings2,
  MessageSquare,
  Minus,
  Network,
  Pencil,
  Radio,
  RefreshCw,
  Save,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { api, type BrainItem, type BrainSearchHit, type BrainSyncStatus, type GitRemoteStatus, type GraphResponse } from "../api/client";
import { MarkdownText } from "./MarkdownText";
import { PersonalNotesFeed } from "./PersonalNotesFeed";
import { NoteDraftReview } from "./NoteDraftReview";
import { VoiceRowReview } from "./VoiceRowReview";
import { PersonalWorkbench } from "./personal/PersonalWorkbench";
import type { Citation } from "../api/personal";
import { fileExtension, fileKind, formatFileSize, librarySection, splitLibrary, PERSONAL_NOTES_FOLDER, type LibraryFile, type LibrarySection } from "./brainLibrary";

const NOTE_INDEX = "memory/MEMORY.md";
const BUTTON = "inline-flex min-h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-j-border/60 bg-j-card px-3 py-1.5 text-xs font-medium text-j-text transition hover:border-j-brand focus-visible:outline-2 focus-visible:outline-j-focus disabled:opacity-50";
const FIELD = "min-h-9 rounded-lg border border-j-border/70 bg-j-background px-3 text-sm text-j-text outline-none focus:border-j-focus";
const QUICK_FILES = [
  ["memory/MEMORY.md", "Memory index"],
  ["memory/CORE_MEMORY.md", "Core memory"],
  ["memory/CHARACTER.md", "Persona"],
] as const;
const TEMPLATES = [["default", "Default"], ["architect", "Architect"], ["researcher", "Researcher"], ["writer", "Writer"], ["executive", "Executive"]] as const;

interface BrainsViewProps {
  activeBrain: string;
  brains: BrainItem[];
  onUpdated: () => Promise<void>;
  onDiscussInChat?: (path: string, content: string) => void;
  t: (key: string) => string;
}

const GROUP_COLORS: Record<string, string> = {
  memory: "#f59e0b",
  wiki: "#38bdf8",
  sources: "#a78bfa",
  agents: "#34d399",
  workflows: "#fb7185",
  skills: "#facc15",
  javis: "#94a3b8",
  unresolved: "#52525b",
  root: "#e4e4e7",
};

export function BrainsView({ activeBrain, brains, onUpdated, onDiscussInChat, t }: BrainsViewProps) {
  const ui = useUiLabels();
  const lang = useContext(UiLocale);
  const [newBrain, setNewBrain] = useState("");
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [leftMode, setLeftMode] = useState<"tree" | "graph" | "feed">("tree");
  const [graphDocument, setGraphDocument] = useState(false);
  const wideGraph = leftMode === "graph" && !graphDocument;
  const [listing, setListing] = useState<{ brain: string; files: LibraryFile[] } | null>(null);
  const [listingError, setListingError] = useState(false);
  const listingSequence = useRef(0);
  const [feedRevision, setFeedRevision] = useState(0);
  const [section, setSection] = useState<LibrarySection>("notes");
  const [showCreate, setShowCreate] = useState(false);
  const [newNote, setNewNote] = useState<{ brain: string; title: string; body: string } | null>(null);
  const [creatingNote, setCreatingNote] = useState(false);
  const [draftSource, setDraftSource] = useState<{ kind: "letter" | "row" | "workbench"; brain: string; path: string; content: string; sha256?: string } | null>(null);
  const [citation, setCitation] = useState<Citation | null>(null);
  const citationRef = useRef<HTMLElement>(null);
  const [shownPerFolder, setShownPerFolder] = useState<Record<string, number>>({});
  const [hoveredNode, setHoveredNode] = useState<string>("");
  const [graphZoom, setGraphZoom] = useState(100);
  const graphZoomValue = useRef(100);
  const graphViewport = useRef<HTMLDivElement | null>(null);
  const [graphLabel, setGraphLabel] = useState<{ text: string; left: number; top: number } | null>(null);
  const readerRef = useRef<HTMLElement | null>(null);
  const readSequence = useRef(0);
  const [collapsedFolders, setCollapsedFolders] = useState<Record<string, boolean>>({});
  const [editorMode, setEditorMode] = useState<"edit" | "preview">("preview");
  const [selectedPath, setSelectedPath] = useState(NOTE_INDEX);
  const [fileBrain, setFileBrain] = useState("");
  const [reading, setReading] = useState(true);
  const [fileError, setFileError] = useState(false);
  const [savedContent, setSavedContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const deleteLock = useRef(false);
  const [fileVersion, setFileVersion] = useState<{ sha256: string; canDelete: boolean } | null>(null);
  const [editorContent, setEditorContent] = useState<string>("");
  const [savedNotice, setSavedNotice] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<BrainSearchHit[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchFailed, setSearchFailed] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [reindexStatus, setReindexStatus] = useState<string | null>(null);
  const [syncStatus, setSyncStatus] = useState<BrainSyncStatus | null>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const syncLock = useRef(false);
  const [manualSyncStatus, setManualSyncStatus] = useState<{ brain: string; state: "running" | "success" | "error" | "timeout"; timestamp?: string } | null>(null);
  const [gitRemote, setGitRemote] = useState<GitRemoteStatus | null>(null);
  const [showRemoteModal, setShowRemoteModal] = useState(false);
  const [remoteUrlInput, setRemoteUrlInput] = useState("");
  const [isGitSyncing, setIsGitSyncing] = useState(false);
  const [gitSyncMsg, setGitSyncMsg] = useState<string | null>(null);

  const loadGitRemote = useCallback(async () => {
    try {
      const s = await api.getGitRemoteStatus();
      setGitRemote(s);
      if (s.remote_url) setRemoteUrlInput(s.remote_url);
    } catch {
      // ignore
    }
  }, []);

  const handleSaveRemoteUrl = async () => {
    try {
      const s = await api.configureGitRemote(remoteUrlInput);
      setGitRemote(s);
      setGitSyncMsg(ui("Saved"));
      window.setTimeout(() => setGitSyncMsg(null), 2500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to configure remote");
    }
  };

  const handleGitSync = async (action: "all" | "pull" | "push" = "all") => {
    setIsGitSyncing(true);
    setGitSyncMsg(`Syncing (${action})...`);
    try {
      const res = await api.syncGitRemote(action);
      if (res.ok) {
        setGitSyncMsg(res.message || "Synced successfully");
        setGitRemote(res.status);
      } else {
        setGitSyncMsg(res.error || "Git sync error");
      }
      window.setTimeout(() => setGitSyncMsg(null), 4000);
      void loadGraph();
    } catch (err) {
      setGitSyncMsg(err instanceof Error ? err.message : "Sync failed");
      window.setTimeout(() => setGitSyncMsg(null), 4000);
    } finally {
      setIsGitSyncing(false);
    }
  };

  const loadSyncStatus = useCallback(async () => {
    try {
      const s = await api.getSyncStatus();
      setSyncStatus(s);
    } catch {
      // ignore
    }
  }, []);

  const handleTriggerSync = async () => {
    if (syncLock.current) return;
    const brain = activeBrain;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 90_000);
    syncLock.current = true;
    setIsSyncing(true);
    setManualSyncStatus({ brain, state: "running" });
    try {
      const res = await api.triggerSync(false, brain, controller.signal);
      if (!res.ok || !res.brains_synced.includes(brain) || !Number.isFinite(Date.parse(res.timestamp))) {
        throw new Error("Unexpected sync result");
      }
      setManualSyncStatus({ brain, state: "success", timestamp: res.timestamp });
      void loadSyncStatus();
      void loadGraph();
    } catch {
      setManualSyncStatus({ brain, state: controller.signal.aborted ? "timeout" : "error" });
    } finally {
      window.clearTimeout(timer);
      syncLock.current = false;
      setIsSyncing(false);
    }
  };

  useEffect(() => {
    const query = searchQuery.trim();
    setSearchResults([]);
    setSearchFailed(false);
    setIsSearching(Boolean(query));
    if (!query) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.searchBrain(query, 8);
        if (!cancelled) setSearchResults(res.hits || []);
      } catch {
        if (!cancelled) setSearchFailed(true);
      } finally {
        if (!cancelled) setIsSearching(false);
      }
    }, 250);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [searchQuery, activeBrain]);

  const handleReindex = async () => {
    setReindexStatus(ui("Indexing…"));
    try {
      const res = await api.reindexBrain(true);
      setReindexStatus(`${ui("Index updated")}: ${res.indexed_files}`);
      window.setTimeout(() => setReindexStatus(null), 3000);
      void loadGraph();
    } catch {
      setReindexStatus(ui("Reindex failed"));
    }
  };

  const handleApplyTemplate = async (templateId: string) => {
    if (!canLeave()) return;
    try {
      const res = await api.applyCharacterTemplate(templateId);
      if (currentDocument.current !== `${activeBrain}/memory/CHARACTER.md`) return;
      setEditorContent(res.character.raw_markdown);
      setSavedContent(res.character.raw_markdown);
      setSavedNotice(true);
      window.setTimeout(() => setSavedNotice(false), 1500);
      void loadGraph();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to apply character template");
    }
  };

  const loadGraph = useCallback(async () => {
    const seq = ++listingSequence.current;
    const [g, cf] = await Promise.allSettled([api.getBrainGraph(), api.listCloudFiles()]);
    if (seq !== listingSequence.current) return;
    if (g.status === "fulfilled") setGraph(g.value);
    if (cf.status === "fulfilled") setListing(cf.value);
    setListingError(cf.status === "rejected");
  }, []);

  const visibleGraph = graph?.brain === activeBrain ? graph : null;
  const files = useMemo(() => listing?.brain === activeBrain ? listing.files : [], [listing, activeBrain]);
  const library = useMemo(() => splitLibrary(files, lang), [files, lang]);

  const handleCreatePersonalNote = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!newNote?.title.trim() || newNote.brain !== activeBrain || creatingNote) return;
    setCreatingNote(true);
    setError(null);
    try {
      await api.createBrainNote(newNote.title, newNote.body, newNote.brain);
      setNewNote(null);
      setSection("notes");
      setLeftMode("tree");
      setCollapsedFolders((previous) => ({...previous, [PERSONAL_NOTES_FOLDER]: false}));
      await loadGraph();
    } catch (err) {
      setError(err instanceof Error ? err.message : ui("Failed to create note"));
    } finally {
      setCreatingNote(false);
    }
  };

  const kind = fileKind(selectedPath);
  const quickTitle = QUICK_FILES.find(([path]) => path === selectedPath)?.[1];
  const currentDocument = useRef("");
  currentDocument.current = `${fileBrain}/${selectedPath}`;
  const ready = !reading && !fileError && fileBrain === activeBrain;
  const dirty = ready && kind === "text" && editorContent !== savedContent;
  const readerMode = useRef(editorMode);
  readerMode.current = editorMode;
  const canLeave = () => !saving && !deleteLock.current && (!dirty || window.confirm(ui("Discard unsaved changes?")));
  const listSections: { id: LibrarySection; label: string; icon: typeof Folder }[] = [
    {id: "notes", label: ui("Notes"), icon: FileText},
    {id: "attachments", label: ui("Attachments"), icon: Paperclip},
    {id: "system", label: ui("System files"), icon: Settings2},
  ];

  const readFile = useCallback(async (path: string, brain: string) => {
    if (path.startsWith("unresolved:")) return;
    const seq = ++readSequence.current;
    setFileBrain(brain);
    setSelectedPath(path);
    setEditorMode("preview");
    setEditorContent("");
    setSavedContent("");
    setFileVersion(null);
    setFileError(false);
    setSavedNotice(false);
    setReading(fileKind(path) === "text");
    if (fileKind(path) !== "text") return;
    try {
      const res = await api.readBrainFile(path, brain);
      if (seq !== readSequence.current) return;
      setEditorContent(res.content);
      setSavedContent(res.content);
      setFileVersion(res.sha256 ? { sha256: res.sha256, canDelete: res.can_delete === true } : null);
    } catch {
      if (seq === readSequence.current) setFileError(true);
    } finally {
      if (seq === readSequence.current) setReading(false);
    }
  }, []);

  const openFile = (path: string, reference: Citation | null = null) => {
    if (path.startsWith("unresolved:") || !canLeave()) return;
    if (leftMode === "graph") setGraphDocument(true);
    setCitation(reference);
    setSearchOpen(false);
    setSearchQuery("");
    setSection(librarySection(path));
    const folder = path.split("/").slice(0, -1).join("/");
    setCollapsedFolders((prev) => ({...prev, [folder]: false}));
    void readFile(path, activeBrain);
    if (window.matchMedia("(max-width: 1023px)").matches) {
      readerRef.current?.scrollIntoView({block: "start"});
    }
  };

  useEffect(() => {
    if (leftMode === "graph" && graphDocument && window.matchMedia("(max-width: 1023px)").matches) {
      readerRef.current?.scrollIntoView({ block: "start" });
    }
  }, [leftMode, graphDocument]);

  useEffect(() => {
    setGraphDocument(false);
    setCitation(null);
    setSection("notes");
    setCollapsedFolders({});
    setShownPerFolder({});
    setSearchQuery("");
    setSearchOpen(false);
    void loadGraph();
    void readFile(NOTE_INDEX, activeBrain);
    void loadSyncStatus();
    void loadGitRemote();
    return () => { readSequence.current += 1; };
  }, [activeBrain, loadGraph, readFile, loadSyncStatus, loadGitRemote]);

  useEffect(() => {
    if (citation && citation.path === selectedPath && ready) citationRef.current?.focus();
  }, [citation, selectedPath, ready]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newBrain.trim() || !canLeave()) return;
    try {
      await api.createBrain(newBrain.trim(), true);
      setNewBrain("");
      setShowCreate(false);
      setError(null);
      await onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : ui("Unable to create workspace"));
    }
  };

  const handleSwitch = async (name: string) => {
    if (name === activeBrain || !canLeave()) return;
    try {
      await api.patchSettings({ active_brain: name });
      await onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : ui("Unable to switch workspace"));
    }
  };

  const handleSaveFile = async () => {
    if (!dirty || saving || deleteLock.current) return;
    const path = selectedPath;
    const content = editorContent;
    setSaving(true);
    try {
      const res = await api.writeBrainFile(path, content, activeBrain, fileVersion?.sha256);
      if (currentDocument.current === `${activeBrain}/${path}`) {
        setSavedContent(content);
        setFileVersion((v) => v && res.sha256 ? { ...v, sha256: res.sha256 } : v);
        setSavedNotice(true);
        window.setTimeout(() => setSavedNotice(false), 1500);
      }
      setFeedRevision((revision) => revision + 1);
      await loadGraph();
    } catch (err) {
      setError(err instanceof Error ? err.message : ui("Unable to save file"));
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteNote = async () => {
    if (!ready || saving || deleteLock.current || !fileVersion?.canDelete) return;
    const path = selectedPath;
    const brain = fileBrain;
    const warning = dirty ? "\n" + ui("Unsaved changes will be discarded.") : "";
    if (!window.confirm(ui("Move this note to trash?") + "\n" + path + warning)) return;
    deleteLock.current = true;
    setDeleting(true);
    setError(null);
    try {
      await api.deleteBrainNote(path, brain, fileVersion.sha256);
      setSearchResults((items) => items.filter((item) => item.path !== path));
      setListing((current) => current?.brain === brain
        ? { ...current, files: current.files.filter((file) => file.path !== path) }
        : current);
      setFeedRevision((revision) => revision + 1);
      const refreshing = loadGraph();
      if (currentDocument.current === `${brain}/${path}`) {
        if (leftMode === "graph") setGraphDocument(false);
        await readFile(NOTE_INDEX, brain);
      }
      await refreshing;
      void onUpdated().catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : ui("Could not move note to trash."));
    } finally {
      deleteLock.current = false;
      setDeleting(false);
    }
  };

  const hideGraphLabel = useCallback(() => { setHoveredNode(""); setGraphLabel(null); }, []);
  const showGraphLabel = (node: SVGGElement, id: string, text: string) => {
    const rect = node.getBoundingClientRect();
    setHoveredNode(id);
    const width = Math.min(240, window.innerWidth - 16);
    setGraphLabel({ text, left: Math.max(8, Math.min(rect.right + 8, window.innerWidth - width - 8)),
      top: Math.max(8, Math.min(rect.top, window.innerHeight - 62)) });
  };
  const changeGraphZoom = useCallback((next: number, cursor?: { x: number; y: number }) => {
    const zoom = Math.max(50, Math.min(250, next));
    if (graphZoomValue.current === zoom) return;
    const pane = graphViewport.current;
    const rect = pane?.getBoundingClientRect();
    const dx = cursor && rect ? cursor.x - rect.left : (pane?.clientWidth ?? 0) / 2;
    const dy = cursor && rect ? cursor.y - rect.top : (pane?.clientHeight ?? 0) / 2;
    const x = pane ? (pane.scrollLeft + dx) / pane.scrollWidth : .5;
    const y = pane ? (pane.scrollTop + dy) / pane.scrollHeight : .5;
    graphZoomValue.current = zoom;
    setGraphZoom(zoom);
    hideGraphLabel();
    window.requestAnimationFrame(() => {
      if (pane?.isConnected && graphZoomValue.current === zoom) {
        pane.scrollLeft = pane.scrollWidth * x - dx;
        pane.scrollTop = pane.scrollHeight * y - dy;
      }
    });
  }, [hideGraphLabel]);

  useEffect(() => {
    const pane = graphViewport.current;
    if (leftMode !== "graph" || !pane) return;
    const onWheel = (event: WheelEvent) => {
      // Horizontal scrolling remains available for panning; leave browser zoom shortcuts alone.
      if (event.shiftKey || event.ctrlKey || event.metaKey || !event.deltaY || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return;
      event.preventDefault();
      const units = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16 :
        event.deltaMode === WheelEvent.DOM_DELTA_PAGE ? pane.clientHeight : 1;
      const step = Math.min(25, Math.max(1, Math.round(Math.abs(event.deltaY) * units / 4)));
      changeGraphZoom(graphZoomValue.current - Math.sign(event.deltaY) * step, { x: event.clientX, y: event.clientY });
    };
    pane.addEventListener("wheel", onWheel, { passive: false });
    return () => pane.removeEventListener("wheel", onWheel);
  }, [leftMode, changeGraphZoom]);

  // Deterministic circular/radial layout for lightweight offline SVG Knowledge Graph
  const layout = useMemo(() => {
    const nodes = visibleGraph?.nodes ?? [];
    const cx = 260;
    const cy = 180;
    const positions: Record<string, { x: number; y: number }> = {};
    nodes.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(1, nodes.length);
      const ring = n.degree > 0 ? 115 : 148;
      positions[n.id] = {
        x: cx + ring * Math.cos(angle),
        y: cy + ring * Math.sin(angle),
      };
    });
    return positions;
  }, [visibleGraph]);

  return (
    <div className="mx-auto w-full max-w-[1580px] space-y-5 px-4 py-5 sm:px-6 lg:px-8 lg:py-7">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-j-border/45 pb-5">
        <div className="min-w-0">
          <div className="mb-1.5 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[.19em] text-j-accent">
            <Brain className="h-3.5 w-3.5" /> {ui("Knowledge workspace")}
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-j-text sm:text-3xl">{t("nav.brains")}</h1>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="brain-switcher">{ui("Workspace")}</label>
          <select id="brain-switcher" value={activeBrain} onChange={(e) => { void handleSwitch(e.target.value); }}
            className={`${FIELD} max-w-[min(68vw,240px)] truncate`}>
            {!brains.some((b) => b.name === activeBrain) && <option value={activeBrain}>{activeBrain}</option>}
            {brains.map((b) => <option key={b.name} value={b.name}>{b.name}</option>)}
          </select>
          <button type="button" onClick={() => setShowCreate(!showCreate)} aria-expanded={showCreate} className={BUTTON}>
            <Plus className="h-4 w-4 text-j-accent" /> {ui("New workspace")}
          </button>
          <details className="relative">
            <summary className={`${BUTTON} cursor-pointer list-none [&::-webkit-details-marker]:hidden`}>
              <Settings2 className="h-4 w-4 text-j-secondary" /> {ui("Workspace tools")} <ChevronDown className="h-3 w-3" />
            </summary>
            <div className="absolute right-0 z-20 mt-2 grid w-60 gap-1 rounded-xl border border-j-border/70 bg-j-card p-2 shadow-xl">
              <button type="button" onClick={() => setShowRemoteModal(true)} className={`${BUTTON} justify-start border-transparent hover:bg-j-elevated`}>
                <Cloud className={`h-4 w-4 ${gitRemote?.configured ? "text-j-info" : "text-j-secondary"}`} /> {ui("Git synchronization")}
              </button>
              <button type="button" onClick={() => void handleTriggerSync()} disabled={isSyncing} className={`${BUTTON} justify-start border-transparent hover:bg-j-elevated`}>
                <Radio className="h-4 w-4 text-j-success" /> {ui(isSyncing ? "Syncing…" : "Sync Obsidian")}
              </button>
              <button type="button" onClick={() => void handleReindex()} className={`${BUTTON} justify-start border-transparent hover:bg-j-elevated`}>
                <RefreshCw className="h-4 w-4 text-j-secondary" /> {ui("Rebuild search index")}
              </button>
              <a href={api.getBrainZipUrl(activeBrain)} download={`jarvis_brain_${activeBrain.replace(/\s+/g, "_")}.zip`}
                className={`${BUTTON} justify-start border-transparent hover:bg-j-elevated`}>
                <FolderDown className="h-4 w-4 text-j-accent" /> {ui("Скачать всё (ZIP)")}
              </a>
            </div>
          </details>
        </div>
      </header>

      {showCreate && (
        <form onSubmit={handleCreate} className="flex flex-wrap gap-2 rounded-xl border border-j-border/50 bg-j-surface p-3">
          <label htmlFor="brain-new" className="sr-only">{ui("Workspace name")}</label>
          <input id="brain-new" autoFocus value={newBrain} onChange={(e) => setNewBrain(e.target.value)}
            placeholder={t("brain.createPlaceholder")} className={`${FIELD} min-w-0 flex-1`} />
          <button type="submit" className={`${BUTTON} border-transparent bg-j-brand! text-j-on-brand`}>{t("brain.createButton")}</button>
        </form>
      )}

      {manualSyncStatus?.brain === activeBrain && (
        <div role="status" className="rounded-lg border border-j-border/60 px-3 py-2 text-sm text-j-secondary">
          {manualSyncStatus.state === "running" ? ui("Syncing…")
            : manualSyncStatus.state === "timeout" ? ui("Sync not confirmed. The server may still be working.")
            : manualSyncStatus.state === "error" ? ui("Obsidian sync failed.")
            : <>{ui("Obsidian synchronized on the server.")}{" · "}{new Date(manualSyncStatus.timestamp!).toLocaleTimeString(lang, {hour: "2-digit", minute: "2-digit"})}</>}
        </div>
      )}

      {(error || reindexStatus) && (
        <div role="status" className={`flex items-center justify-between rounded-lg border px-3 py-2 text-sm ${error ? "border-j-danger/40 text-j-danger" : "border-j-border/60 text-j-secondary"}`}>
          <span>{error || reindexStatus}</span>
          {error && <button type="button" onClick={() => setError(null)} aria-label={ui("Close")}><X className="h-4 w-4" /></button>}
        </div>
      )}

      <div className={`grid gap-4 ${wideGraph ? "grid-cols-1" : leftMode === "graph"
        ? "lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]"
        : "lg:grid-cols-[minmax(250px,0.75fr)_minmax(0,1.75fr)] xl:grid-cols-[330px_minmax(0,1fr)]"}`}>
        <aside aria-label={ui("Library")} className="min-w-0 self-start overflow-visible rounded-2xl border border-j-border/55 bg-j-surface">
          <div className="space-y-3 border-b border-j-border/45 p-3.5 sm:p-4">
            <div role="group" aria-label={ui("Second Brain views")} className="flex flex-wrap gap-2">
              {([
                ["tree", "Library", LibraryBig],
                ["graph", "Граф", Network],
                ["feed", "Notes feed", FileText],
              ] as const).map(([mode, label, Icon]) => (
                <button type="button" key={mode} onClick={() => {
                  if (mode !== leftMode) {
                    if (mode === "graph") { setGraphDocument(false); graphZoomValue.current = 100; setGraphZoom(100); }
                    hideGraphLabel();
                    setLeftMode(mode);
                  }
                }} aria-pressed={leftMode === mode}
                  className={`${BUTTON} ${leftMode === mode ? "border-j-brand bg-j-brand/10 text-j-accent" : ""}`}>
                  <Icon aria-hidden="true" className="h-3.5 w-3.5" />{ui(label)}
                </button>
              ))}
            </div>
            {leftMode !== "feed" && <button type="button" className={BUTTON}
              onClick={() => setNewNote({brain: activeBrain, title: "", body: ""})}
              disabled={creatingNote || newNote?.brain === activeBrain}>
              <Plus className="h-3.5 w-3.5" />{ui("Create personal note")}
            </button>}
            {leftMode !== "feed" && newNote?.brain === activeBrain && (
              <form onSubmit={handleCreatePersonalNote} className="grid gap-2">
                <input className={FIELD} required maxLength={200} value={newNote.title} autoFocus
                  aria-label={ui("Personal note title")} placeholder={ui("Personal note title")}
                  disabled={creatingNote} onChange={(e) => setNewNote({...newNote, title: e.target.value})}/>
                <textarea className={FIELD} rows={4} value={newNote.body}
                  aria-label={ui("Personal note text")} placeholder={ui("Personal note text")}
                  disabled={creatingNote} onChange={(e) => setNewNote({...newNote, body: e.target.value})}/>
                <div className="flex gap-2">
                  <button type="submit" disabled={creatingNote || !newNote.title.trim()} className={BUTTON}>{ui("Saved note action")}</button>
                  <button type="button" disabled={creatingNote} className={BUTTON} onClick={() => setNewNote(null)}>{ui("Close")}</button>
                </div>
              </form>
            )}
            {leftMode !== "feed" && <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-j-muted" />
              <input type="search" aria-label={ui("Search notes")} placeholder={ui("Search notes")}
                value={searchQuery} onFocus={() => setSearchOpen(true)}
                onChange={(e) => { setSearchQuery(e.target.value); setSearchOpen(true); }}
                onKeyDown={(e) => { if (e.key === "Escape") setSearchOpen(false); }}
                className={`${FIELD} w-full py-2 pl-9`} />
            </div>}
            {leftMode !== "feed" && searchOpen && searchQuery.trim() && (
              <div className="max-h-64 overflow-y-auto rounded-lg border border-j-border/55 bg-j-card p-1" aria-label={ui("Search results")}>
                {isSearching || searchFailed || searchResults.length === 0 ? (
                  <p role="status" className="px-2.5 py-2 text-xs text-j-secondary">
                    {ui(isSearching ? "Searching..." : searchFailed ? "Search unavailable" : "No matching notes")}
                  </p>
                ) : searchResults.map((h, i) => (
                  <button type="button" key={`${h.path}:${i}`} onClick={() => openFile(h.path)}
                    className="block w-full rounded-md px-2.5 py-2 text-left hover:bg-j-elevated focus-visible:outline-2 focus-visible:outline-j-focus">
                    <span className="block truncate text-sm font-medium text-j-text" title={h.path}>{h.heading || h.path.split("/").pop()}</span>
                    <span className="block truncate text-[11px] text-j-accent">{h.path}</span>
                    {h.snippet && <span className="mt-1 block line-clamp-2 text-xs text-j-secondary">{h.snippet}</span>}
                  </button>
                ))}
              </div>
            )}
            {leftMode === "tree" && (
              <div aria-label={ui("Library sections")} className="grid grid-cols-3 gap-1 rounded-lg border border-j-border/45 bg-j-background p-1">
                {listSections.map(({id, label, icon: Icon}) => (
                  <button type="button" key={id} aria-pressed={section === id} title={label}
                    onClick={() => setSection(id)}
                    className={`flex min-h-11 min-w-0 flex-col items-center justify-center gap-0.5 rounded-md px-1 text-[10px] sm:text-[11px] ${section === id ? "bg-j-brand/15 font-semibold text-j-accent" : "text-j-secondary hover:bg-j-card hover:text-j-text"}`}>
                    <span className="flex items-center gap-1"><Icon className="h-3 w-3" />{library.counts[id]}</span>
                    <span className="max-w-full truncate">{label}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
          {leftMode === "feed" ? (
            <PersonalNotesFeed key={activeBrain} brain={activeBrain} vaultRevision={feedRevision} openFile={openFile} onCreated={loadGraph}
              lockedPath={editorMode === "edit" || dirty || saving || deleting ? selectedPath : undefined}
              onStatusChanged={(path) => {
                if (currentDocument.current === `${activeBrain}/${path}` && readerMode.current === "preview") void readFile(path, activeBrain);
              }} />
          ) : leftMode === "tree" ? (
            <div className="max-h-[min(52vh,38rem)] min-h-44 overflow-y-auto px-2 py-2.5 lg:max-h-[min(65vh,43rem)] sm:px-2.5">
              {section === "notes" && (
                <div className="mb-2.5 border-b border-j-border/40 px-1 pb-2.5">
                  <h3 className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-[.13em] text-j-muted">{ui("Memory shortcuts")}</h3>
                  {QUICK_FILES.map(([path, label]) => (
                    <button type="button" key={path} onClick={() => openFile(path)} aria-current={selectedPath === path ? "true" : undefined}
                      className={`flex min-h-8 w-full items-center gap-2 rounded-md px-2 text-left text-xs ${selectedPath === path ? "bg-j-brand/12 font-semibold text-j-accent" : "text-j-secondary hover:bg-j-elevated hover:text-j-text"}`}>
                      <Brain className="h-3.5 w-3.5 shrink-0" /> <span className="truncate">{ui(label)}</span>
                    </button>
                  ))}
                </div>
              )}
              {library.groups[section].length === 0 && (
                <div className="px-3 py-6 text-center text-xs text-j-muted">
                  <p>{ui(listingError ? "Library unavailable" : listing?.brain === activeBrain ? "Файлов пока нет" : "Loading library…")}</p>
                  {listingError && <button type="button" className={`${BUTTON} mt-2`} onClick={() => void loadGraph()}>{ui("Retry")}</button>}
                </div>
              )}
              {library.groups[section].map(([folder, children]) => {
                const expanded = collapsedFolders[folder] === false ||
                  (collapsedFolders[folder] === undefined && (!folder || section === "notes" && folder === "memory"));
                const shown = shownPerFolder[folder] || 80;
                return (
                  <div key={folder} className="mb-1.5">
                    <button type="button" onClick={() => setCollapsedFolders((prev) => ({...prev, [folder]: expanded}))}
                      aria-expanded={expanded} title={folder || ui("Root folder")}
                      className="flex min-h-9 w-full min-w-0 items-center gap-2 rounded-md px-2 text-left text-xs font-medium text-j-text hover:bg-j-card focus-visible:outline-2 focus-visible:outline-j-focus">
                      {expanded ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-j-muted" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-j-muted" />}
                      <Folder className="h-4 w-4 shrink-0 text-j-accent" />
                      <span className="min-w-0 flex-1 truncate">{folder === PERSONAL_NOTES_FOLDER ? ui("Personal notes folder") : folder || ui("Root folder")}</span>
                      <span className="rounded bg-j-elevated px-1.5 py-0.5 tabular-nums text-[10px] text-j-secondary">{children.length}</span>
                    </button>
                    {expanded && (
                      <div className="ml-4 border-l border-j-border/55 pl-1.5">
                        {children.slice(0, shown).map((file) => {
                          const active = selectedPath === file.path;
                          const Icon = section === "attachments" ? Paperclip : FileText;
                          return (
                            <button type="button" key={file.path} onClick={() => openFile(file.path)}
                              title={file.path} aria-current={active ? "true" : undefined}
                              className={`flex min-h-8 w-full items-center gap-1.5 rounded-md px-2 text-left text-xs transition ${active ? "bg-j-brand/12 font-medium text-j-accent" : "text-j-secondary hover:bg-j-elevated hover:text-j-text"}`}>
                              <Icon className="h-3.5 w-3.5 shrink-0" />
                              <span className="min-w-0 flex-1 truncate">{file.name}</span>
                              {section === "attachments" && <span className="shrink-0 text-[10px] tabular-nums text-j-muted">{formatFileSize(file.size, lang)}</span>}
                            </button>
                          );
                        })}
                        {children.length > shown && (
                          <button type="button" onClick={() => setShownPerFolder((prev) => ({...prev, [folder]: shown + 80}))}
                            className="px-2 py-2 text-xs font-medium text-j-accent hover:underline">{ui("Show more files")} ({children.length - shown})</button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="p-2.5">
              <div role="group" aria-label={ui("Graph zoom")} className="mb-2 flex items-center gap-1.5">
                <button type="button" className={BUTTON} aria-label={ui("Zoom graph out")}
                  disabled={graphZoom <= 50} onClick={() => changeGraphZoom(graphZoom - 25)}>
                  <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button type="button" className={BUTTON} title={ui("Reset graph zoom")}
                  aria-label={ui("Reset graph zoom") + " (" + graphZoom + "%)"}
                  onClick={() => changeGraphZoom(100)}>{graphZoom}%</button>
                <button type="button" className={BUTTON} aria-label={ui("Zoom graph in")}
                  disabled={graphZoom >= 250} onClick={() => changeGraphZoom(graphZoom + 25)}>
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
              <div ref={graphViewport} tabIndex={0} onScroll={hideGraphLabel}
                className={`overflow-auto rounded-lg border border-j-border/40 bg-j-background ${wideGraph ? "h-[clamp(22rem,70vh,56rem)]" : "h-72"}`}
                aria-label={ui("Knowledge graph")}>
                <div className="flex items-center justify-center"
                  style={{width: `${Math.max(100, graphZoom)}%`, height: `${Math.max(100, graphZoom)}%`}}>
                  <svg viewBox="0 0 520 360" className="block shrink-0" style={{
                    width: `${Math.min(100, graphZoom)}%`, height: `${Math.min(100, graphZoom)}%`,
                  }} aria-label={ui("Knowledge graph")}>
                {(visibleGraph?.edges ?? []).map((e, i) => {
                  const a = layout[e.source], b = layout[e.target];
                  return a && b ? <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="var(--j-border)" strokeWidth={1.15} /> : null;
                })}
                {(visibleGraph?.nodes ?? []).map((n) => {
                  const pt = layout[n.id];
                  if (!pt) return null;
                  const selected = graphDocument && n.id === selectedPath;
                  return (
                    <g key={n.id} tabIndex={0} role={n.exists ? "button" : "img"} aria-label={n.label}
                      onFocus={(e) => showGraphLabel(e.currentTarget, n.id, n.label)} onBlur={hideGraphLabel}
                      onMouseEnter={(e) => showGraphLabel(e.currentTarget, n.id, n.label)} onMouseLeave={hideGraphLabel}
                      onClick={() => { hideGraphLabel(); if (n.exists) openFile(n.id); }}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") hideGraphLabel();
                        if (n.exists && (e.key === "Enter" || e.key === " ")) {
                          e.preventDefault(); hideGraphLabel(); openFile(n.id);
                        }
                      }}
                      className={n.exists ? "cursor-pointer" : ""}>
                      <circle cx={pt.x} cy={pt.y} r={9} fill="transparent" />
                      <circle cx={pt.x} cy={pt.y} r={selected ? 9 : Math.min(8, 4.5 + n.degree)}
                        fill={GROUP_COLORS[n.group] ?? "var(--j-accent)"} stroke={selected ? "var(--j-text)" : "var(--j-background)"} strokeWidth={selected ? 2 : 1} />
                    </g>
                  );
                })}
                {!visibleGraph?.nodes.length && <text x="260" y="180" textAnchor="middle" fill="var(--j-muted)" fontSize="16">{ui("No notes in graph")}</text>}
                  </svg>
                </div>
              </div>
              {graphLabel && createPortal(
                <span role="tooltip" className="pointer-events-none fixed z-50 max-w-[min(240px,calc(100vw_-_16px))] break-words rounded-md border border-j-border bg-j-card px-2.5 py-1.5 text-xs font-medium text-j-text shadow-lg"
                  style={{ left: graphLabel.left, top: graphLabel.top }}>{graphLabel.text}</span>,
                document.body,
              )}
              <p className="min-h-8 truncate px-1 pt-2 text-xs text-j-secondary">
                {visibleGraph?.nodes.find((n) => n.id === (hoveredNode || (graphDocument ? selectedPath : "")))?.label || ui("Select a node to open its note")}
              </p>
            </div>
          )}
          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-j-border/45 px-3.5 py-2.5 text-[11px] text-j-muted">
            <span className="flex items-center gap-1.5"><GitBranch className="h-3 w-3" /> {visibleGraph?.stats.total_edges ?? 0} {ui("links between notes")}</span>
            {syncStatus && <span className="flex items-center gap-1.5"><span className={`h-1.5 w-1.5 rounded-full ${syncStatus.running ? "bg-j-success" : "bg-j-muted"}`} /> Obsidian</span>}
          </footer>
        </aside>

        {!wideGraph && <section ref={readerRef} aria-label={ui("Document viewer")} className="min-w-0 self-start overflow-hidden rounded-2xl border border-j-border/55 bg-j-surface scroll-mt-4">
          <div className="space-y-3 border-b border-j-border/45 p-4 sm:p-5">
            <div className="flex min-w-0 items-center gap-1.5 text-[11px] text-j-muted">
              {leftMode === "graph" && (
                <button type="button" className={`${BUTTON} ml-auto order-last`} onClick={() => {
                  if (!canLeave()) return;
                  if (dirty) setEditorContent(savedContent);
                  setGraphDocument(false);
                  hideGraphLabel();
                }}>
                  <X className="h-3.5 w-3.5" aria-hidden="true" />{ui("Expand graph")}
                </button>
              )}
              <Folder className="h-3.5 w-3.5 shrink-0 text-j-accent" />
              <span className="truncate" title={selectedPath}>{[activeBrain, ...selectedPath.split("/").slice(0, -1)].join(" / ")}</span>
            </div>
            <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
              <h2 className="min-w-0 break-all text-xl font-semibold leading-tight text-j-text">
                {quickTitle ? ui(quickTitle) : selectedPath.split("/").pop()}
              </h2>
              {fileExtension(selectedPath) && <span className="rounded border border-j-border/55 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-j-secondary">{fileExtension(selectedPath)}</span>}
              {dirty && <span className="text-xs text-j-warning">{ui("Unsaved changes")}</span>}
            </div>
            {citation && citation.path === selectedPath && ready && (
              <aside ref={citationRef} tabIndex={-1} className="rounded-lg border border-j-brand/50 p-3 text-sm">
                {fileVersion?.sha256 === citation.sha256 ? <>
                  <strong>Источник · строка {citation.line}</strong>
                  <p className="whitespace-pre-wrap break-words text-j-secondary">{savedContent.split(/\r?\n/)[citation.line - 1] ?? citation.quote}</p>
                </> : <p role="status">Заметка изменилась после анализа. Открой «Работа с заметкой» и проанализируй актуальную версию.</p>}
              </aside>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1">
                {kind === "text" && ready && (
                  <div className="flex gap-0.5 rounded-lg border border-j-border/45 bg-j-background p-0.5">
                    {([["preview", Eye, "Превью"], ["edit", Pencil, "Редактор"]] as const).map(([mode, Icon, label]) => (
                      <button type="button" key={mode} onClick={() => setEditorMode(mode)} aria-pressed={editorMode === mode}
                        className={`inline-flex min-h-8 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs ${editorMode === mode ? "bg-j-brand/12 font-semibold text-j-accent" : "text-j-secondary hover:text-j-text"}`}>
                        <Icon className="h-3.5 w-3.5" />{ui(label)}
                      </button>
                    ))}
                  </div>
                )}
                {selectedPath === "memory/CHARACTER.md" && ready && (
                  <label className="sr-only" htmlFor="brain-template">{ui("Templates:")}</label>
                )}
                {selectedPath === "memory/CHARACTER.md" && ready && (
                  <select id="brain-template" defaultValue="" disabled={saving}
                    onChange={(e) => { const value = e.currentTarget.value; e.currentTarget.value = ""; if (value) void handleApplyTemplate(value); }}
                    className={`${FIELD} max-w-40 text-xs`}>
                    <option value="" disabled>{ui("Templates:")}</option>
                    {TEMPLATES.map(([value, label]) => <option key={value} value={value}>{ui(label)}</option>)}
                  </select>
                )}
              </div>
              {fileBrain === activeBrain && !fileError && (
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  {kind === "text" && ready && onDiscussInChat && (
                    <button type="button" onClick={() => onDiscussInChat(selectedPath, editorContent)} className={BUTTON}>
                      <MessageSquare className="h-3.5 w-3.5 text-j-secondary" /> {ui("В чат")}
                    </button>
                  )}
                  {lang === "ru" && ready && !dirty && /^wiki\/notes\/.+\.(md|markdown)$/i.test(selectedPath) && savedContent.trim() && (
                    <>
                      <button type="button" className={BUTTON} onClick={() => setDraftSource({kind: "letter", brain: activeBrain, path: selectedPath, content: savedContent})}>
                        <FileText className="h-3.5 w-3.5" /> Черновик из заметки
                      </button>
                      <button type="button" className={BUTTON} onClick={() => setDraftSource({kind: "row", brain: activeBrain, path: selectedPath, content: savedContent})}>
                        <FileSpreadsheet className="h-3.5 w-3.5" /> В таблицу
                      </button>
                    </>
                  )}
                  {lang === "ru" && ready && !dirty && fileVersion?.sha256 && /^wiki\/notes\/[^/]+\.(md|markdown)$/i.test(selectedPath) && (
                    <button type="button" className={BUTTON} onClick={() => setDraftSource({
                      kind: "workbench", brain: activeBrain, path: selectedPath, content: savedContent, sha256: fileVersion.sha256,
                    })}>
                      <FileText className="h-3.5 w-3.5" /> Работа с заметкой
                    </button>
                  )}
                  <a href={api.getBrainRawUrl(selectedPath, true, activeBrain)} download={selectedPath.split("/").pop()} className={BUTTON}>
                    <Download className="h-3.5 w-3.5 text-j-secondary" /> {ui("Скачать")}
                  </a>
                  {ready && fileVersion?.canDelete && (
                    <button type="button" onClick={() => void handleDeleteNote()} disabled={saving || deleting}
                      className={`${BUTTON} text-j-danger`}>
                      <Trash2 className="h-3.5 w-3.5" />{ui(deleting ? "Moving to trash…" : "Delete note")}
                    </button>
                  )}
                  {kind === "text" && ready && (editorMode === "edit" || dirty) && (
                    <button type="button" onClick={() => void handleSaveFile()} disabled={!dirty || saving || deleting}
                      className={`${BUTTON} border-transparent bg-j-brand! text-j-on-brand`}>
                      <Save className="h-3.5 w-3.5" />{ui(saving ? "Saving…" : savedNotice ? "Saved" : "Save")}
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>

          {reading || fileBrain !== activeBrain ? (
            <p role="status" className="px-5 py-12 text-center text-sm text-j-muted">{ui("Opening file…")}</p>
          ) : fileError ? (
            <div className="p-6 text-center text-sm text-j-muted">
              <p>{ui("Unable to open file")}</p>
              <button type="button" onClick={() => void readFile(selectedPath, activeBrain)} className={`${BUTTON} mt-3`}>{ui("Retry")}</button>
            </div>
          ) : kind === "image" ? (
            <div className="flex min-h-56 justify-center bg-j-card p-4">
              <img src={api.getBrainRawUrl(selectedPath, false, activeBrain)} alt={selectedPath.split("/").pop()}
                className="max-h-[65vh] max-w-full self-center rounded-lg object-contain" />
            </div>
          ) : kind !== "text" ? (
            <div className="flex min-h-56 flex-col items-center justify-center gap-3 bg-j-card px-4 py-8 text-center">
              <Paperclip className="h-6 w-6 text-j-accent" />
              <p className="text-sm text-j-muted">{ui(kind === "pdf" ? "Open the PDF in a separate tab or download it." : "Download this attachment to view it.")}</p>
              {kind === "pdf" && (
                <a href={api.getBrainRawUrl(selectedPath, false, activeBrain)} target="_blank" rel="noopener noreferrer" className={BUTTON}><Eye className="h-3.5 w-3.5" /> {ui("Open PDF")}</a>
              )}
            </div>
          ) : editorMode === "edit" ? (
            <textarea disabled={deleting} aria-label={ui("Редактор")} value={editorContent} onChange={(e) => setEditorContent(e.target.value)}
              className="block min-h-[25rem] w-full resize-y bg-j-card px-4 py-5 font-mono text-sm leading-6 text-j-text outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-j-focus sm:px-7" />
          ) : (
            <article className="min-h-[25rem] bg-j-card px-4 py-6 sm:px-7 lg:px-9">
              <div className="mx-auto min-w-0 max-w-[70ch]">
                {editorContent.trim() ? (
                  ["md", "markdown"].includes(fileExtension(selectedPath)) ? <MarkdownText content={editorContent} document />
                    : <pre className="max-h-[65vh] overflow-auto whitespace-pre-wrap break-words font-mono text-sm leading-6 text-j-text">{editorContent}</pre>
                ) : <p className="text-sm text-j-muted">{ui("Empty file")}</p>}
              </div>
            </article>
          )}
        </section>}
      </div>

      {draftSource && draftSource.brain === activeBrain && draftSource.path === selectedPath && draftSource.content === savedContent && (
        draftSource.kind === "row"
          ? <VoiceRowReview source={draftSource.content} onClose={() => setDraftSource(null)} />
          : draftSource.kind === "workbench" && draftSource.sha256
            ? <PersonalWorkbench source={{ text: draftSource.content, brain: draftSource.brain, note: {
                brain: draftSource.brain, path: draftSource.path, sha256: draftSource.sha256,
              } }}
              onClose={() => setDraftSource(null)}
              onOpenSource={(reference) => {
                if (!/^wiki\/notes\/[^/]+\.(md|markdown)$/i.test(reference.path)) return;
                if ("line" in reference) {
                  if (!Number.isSafeInteger(reference.line) || reference.line < 1) return;
                  setDraftSource(null);
                  openFile(reference.path, reference);
                } else if (reference.brain === activeBrain) {
                  setDraftSource(null);
                  openFile(reference.path);
                }
              }} />
            : <NoteDraftReview note={draftSource.content} filename={draftSource.path.split("/").pop() ?? "Заметка"} onClose={() => setDraftSource(null)} />
      )}
      {showRemoteModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          onKeyDown={(e) => { if (e.key === "Escape") setShowRemoteModal(false); }}>
          <div role="dialog" aria-modal="true" aria-label={ui("Git synchronization")} className="max-h-full w-full max-w-md overflow-y-auto rounded-2xl border border-j-border bg-j-card p-4 shadow-2xl sm:p-6">
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <div className="flex items-center gap-2">
                <Cloud className="h-5 w-5 text-sky-400" />
                <h3 className="font-semibold text-zinc-100">{ui("Second Brain Cloud Git Sync")}</h3>
              </div>
              <button
                onClick={() => setShowRemoteModal(false)} aria-label={ui("Close")}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-zinc-300">
                  {ui("Remote Git Origin URL (GitHub / GitLab)")}</label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    autoFocus
                    aria-label={ui("Remote Git Origin URL (GitHub / GitLab)")}
                    value={remoteUrlInput}
                    onChange={(e) => setRemoteUrlInput(e.target.value)}
                    placeholder="git@github.com:username/notes.git"
                    className="min-w-0 flex-1 rounded-lg border border-j-border bg-j-background px-3 py-1.5 text-xs text-j-text outline-none focus:border-j-focus"
                  />
                  <button
                    onClick={() => void handleSaveRemoteUrl()}
                    className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:border-sky-500"
                  >
                    {ui("Save")}</button>
                </div>
              </div>

              {gitRemote && (
                <div className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-3 text-xs space-y-1.5 text-zinc-400">
                  <div className="flex justify-between">
                    <span>{ui("Active Brain:")}</span>
                    <span className="font-medium text-zinc-200">{activeBrain}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>{ui("Branch:")}</span>
                    <span className="font-mono text-zinc-300">{gitRemote.branch || "main"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>{ui("Status:")}</span>
                    <span className={gitRemote.clean ? "text-emerald-400" : "text-amber-400"}>
                      {ui(gitRemote.clean ? "Working tree clean" : "Uncommitted local notes")}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span>{ui("Sync State:")}</span>
                    <span className="text-zinc-300 font-mono">
                      {ui("Ahead:")} {gitRemote.ahead} | {ui("Behind:")} {gitRemote.behind}
                    </span>
                  </div>
                </div>
              )}

              {gitSyncMsg && (
                <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-2.5 text-xs text-sky-200">
                  {gitSyncMsg}
                </div>
              )}

              <div className="flex flex-wrap gap-2 pt-2">
                <button
                  type="button"
                  disabled={!gitRemote?.configured || isGitSyncing}
                  onClick={() => void handleGitSync("pull")}
                  className="flex-1 rounded-lg border border-zinc-700 bg-zinc-800 py-2 text-xs font-medium text-zinc-200 hover:border-sky-500 disabled:opacity-40"
                >
                  {ui("Pull (Rebase)")}</button>
                <button
                  type="button"
                  disabled={!gitRemote?.configured || isGitSyncing}
                  onClick={() => void handleGitSync("push")}
                  className="flex-1 rounded-lg border border-zinc-700 bg-zinc-800 py-2 text-xs font-medium text-zinc-200 hover:border-sky-500 disabled:opacity-40"
                >
                  {ui("Push")}</button>
                <button
                  type="button"
                  disabled={!gitRemote?.configured || isGitSyncing}
                  onClick={() => void handleGitSync("all")}
                  className="w-full rounded-lg bg-sky-500 py-2 text-xs font-semibold text-zinc-950 hover:bg-sky-400 disabled:opacity-40"
                >
                  {ui(isGitSyncing ? "Syncing…" : "Full Sync (Pull + Push)")}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
