import { localizeUiLabel, UiLocale, useUiLabels } from "./i18n/ui";
import { useCallback, useEffect, useState } from "react";
import {
  Brain,
  Cpu,
  ListChecks,
  Menu,
  MessageSquare,
  Mic,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plug,
  Puzzle,
  Radio,
  Search,
  Settings,
  Sparkles,
  Sun,
  Sunset,
  Terminal,
  Users,
  X,
} from "lucide-react";
import { BrandMark } from "./components/BrandMark";
import { useTheme, type ThemeMode } from "./theme/ThemeProvider";
import { api, type BrainItem, type OnboardingStatus, type ProvidersResponse, type SystemStatus } from "./api/client";
import { LocalDictationView } from "./components/LocalDictationView";
import { BrainsView } from "./components/BrainsView";
import { ChannelsView } from "./components/ChannelsView";
import { ChatView } from "./components/ChatView";
import { CommandPalette } from "./components/CommandPalette";
import { ConnectionsView } from "./components/ConnectionsView";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LearnUsageView } from "./components/LearnUsageView";
import { ModelsView } from "./components/ModelsView";
import { OnboardingModal } from "./components/OnboardingModal";
import { StudioView } from "./components/StudioView";
import { TasksView } from "./components/TasksView";
import { TeamView, teamWorkspaceOrigin } from "./components/TeamView";
import { TerminalView } from "./components/TerminalView";
import { useChatSocket } from "./hooks/useChatSocket";
import { isUiLang, translate, UI_LANG_STORAGE_KEY, UI_LANGUAGES, type UiLang } from "./i18n";

import { isMusicProvider, MEDIA_PROVIDER_NAMES, MUSIC_PROVIDERS, readMusicProvider, saveMusicProvider } from "./mediaSearch";

type PageId = "chat" | "team" | "brains" | "dictation" | "studio" | "models" | "connections" | "tasks" | "learn" | "channels" | "terminal" | "settings";

export function App() {
  const [musicProvider, setMusicProvider] = useState(readMusicProvider);
  const [lang, setLang] = useState<UiLang>(() => {
    try {
      const saved = localStorage.getItem(UI_LANG_STORAGE_KEY);
      if (isUiLang(saved)) return saved;
    } catch {}
    return "ru";
  });
  useEffect(() => {
    document.documentElement.lang = lang;
    try {
      localStorage.setItem(UI_LANG_STORAGE_KEY, lang);
    } catch {}
  }, [lang]);
  const [page, setPage] = useState<PageId>("chat");
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [brains, setBrains] = useState<BrainItem[]>([]);
  const [providersData, setProvidersData] = useState<ProvidersResponse | null>(null);
  const [chatRefreshTick, setChatRefreshTick] = useState(0);
  const [bgRefreshTick, setBgRefreshTick] = useState(0);
  const [inboxUnread, setInboxUnread] = useState(0);
  const [onboardingStatus, setOnboardingStatus] = useState<OnboardingStatus | null>(null);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem("jarvis_sidebar_collapsed") === "true";
    } catch {
      return false;
    }
  });

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const toggleSidebar = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("jarvis_sidebar_collapsed", String(next));
      } catch {}
      return next;
    });
  };

  const t = (key: string) => translate(lang, key);
  const ui = localizeUiLabel(lang);

  const refreshAll = useCallback(async () => {
    try {
      const [st, br, pr, onb] = await Promise.all([
        api.getSystemStatus(),
        api.listBrains(),
        api.listProviders(),
        api.getOnboardingStatus().catch(() => null),
      ]);
      setStatus(st);
      setBrains(br.brains);
      setProvidersData(pr);
      if (onb && !onb.completed) {
        setOnboardingStatus(onb);
        setShowOnboarding(true);
      }
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    void api
      .listInbox()
      .then((res) => setInboxUnread(res.unread_count ?? 0))
      .catch(() => {});
  }, [bgRefreshTick]);

  const { connected, liveTurns, errors, pendingApprovals, resolveApproval, sendMessage, stopTurn } = useChatSocket({
    onFinal: () => setChatRefreshTick((n) => n + 1),
    onTurnStart: () => setChatRefreshTick((n) => n + 1),
    onBackgroundUpdate: () => setBgRefreshTick((n) => n + 1),
  });

  const teamOrigin = teamWorkspaceOrigin(status?.team?.workspace_url, window.location.hostname);
  const navItems: { id: PageId; label: string; icon: typeof MessageSquare }[] = [
    { id: "chat", label: t("nav.chat"), icon: MessageSquare },
    ...(teamOrigin ? [{ id: "team" as const, label: t("nav.team"), icon: Users }] : []),
    { id: "brains", label: t("nav.brains"), icon: Brain },
    { id: "dictation", label: t("nav.dictation"), icon: Mic },
    { id: "studio", label: t("nav.studio"), icon: Puzzle },
    { id: "models", label: t("nav.models"), icon: Cpu },
    { id: "connections", label: t("nav.connections"), icon: Plug },
    { id: "tasks", label: t("nav.tasks"), icon: ListChecks },
    { id: "learn", label: t("nav.learn"), icon: Sparkles },
    { id: "channels", label: t("nav.channels"), icon: Radio },
    { id: "terminal", label: t("nav.terminal"), icon: Terminal },
    { id: "settings", label: t("nav.settings"), icon: Settings },
  ];

  const activeBrain = status?.active_brain ?? "Brain Default";

  return (
    <UiLocale.Provider value={lang}>
    <div className="flex h-[100dvh] flex-col md:flex-row overflow-hidden bg-j-background text-j-text">
      {/* Mobile top bar */}
      <header className="flex items-center justify-between border-b border-j-border bg-j-surface/90 px-3 py-2.5 backdrop-blur-md md:hidden">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setMobileNavOpen(true)}
            aria-label={ui("Открыть меню")}
            className="rounded-lg border border-j-border bg-j-background/70 p-1.5 text-j-secondary hover:bg-j-elevated"
          >
            <Menu className="h-5 w-5" />
          </button>
          <div className="flex items-center gap-2">
            <BrandMark size={32} decorative />
            <span className="text-sm font-semibold tracking-tight">{t("app.title")}</span>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setCmdOpen(true)}
          aria-label={ui("Быстрый поиск")}
          className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-1.5 text-zinc-400 hover:text-amber-300"
        >
          <Search className="h-4 w-4" />
        </button>
      </header>

      {/* Mobile backdrop */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs md:hidden"
          onClick={() => setMobileNavOpen(false)}
        />
      )}

      <aside
        className={`${
          mobileNavOpen ? "fixed inset-y-0 left-0 z-50 flex w-64 p-4" : "hidden"
        } md:static md:z-auto md:flex shrink-0 flex-col border-r border-j-border bg-j-surface/95 md:bg-j-surface/80 backdrop-blur-md transition-all duration-200 ${
          sidebarCollapsed ? "md:w-16 md:p-2.5 md:items-center" : "md:w-60 md:p-4"
        }`}
      >
        <div className={`mb-4 flex items-center ${sidebarCollapsed ? "md:justify-center justify-between" : "justify-between gap-2"}`}>
          <div className="flex items-center gap-2.5 min-w-0">
            <BrandMark size={36} decorative />
            {(!sidebarCollapsed || mobileNavOpen) && (
              <div className="min-w-0">
                <h1 className="truncate text-sm font-semibold tracking-tight">{t("app.title")}</h1>
                <p className="text-[11px] text-zinc-400">v{status?.version ?? "0.1.0"}</p>
              </div>
            )}
          </div>
          {mobileNavOpen && (
            <button
              type="button"
              onClick={() => setMobileNavOpen(false)}
              className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 md:hidden"
            >
              <X className="h-4 w-4" />
            </button>
          )}
          {!sidebarCollapsed && (
            <button
              type="button"
              onClick={toggleSidebar}
              title={ui("Свернуть боковое меню")}
              className="hidden md:inline-flex rounded-lg p-1.5 text-zinc-500 hover:bg-zinc-800/80 hover:text-zinc-200 transition"
            >
              <PanelLeftClose className="h-4 w-4" />
            </button>
          )}
        </div>

        {sidebarCollapsed ? (
          <div className="mb-3 flex flex-col items-center gap-1.5">
            <button
              type="button"
              onClick={toggleSidebar}
              title={ui("Развернуть боковое меню")}
              className="flex h-9 w-9 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100 transition"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setCmdOpen(true)}
              title={ui("Быстрый поиск (Cmd+K)")}
              className="flex h-9 w-9 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-950/60 text-zinc-400 hover:border-amber-500/40 hover:text-amber-300 transition"
            >
              <Search className="h-4 w-4" />
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setCmdOpen(true)}
            className="mb-4 flex w-full items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-400 hover:border-amber-500/40 hover:text-zinc-200 transition"
          >
            <span className="flex items-center gap-2">
              <Search className="h-3.5 w-3.5 text-zinc-500" />
              <span>{ui("Быстрый поиск...")}</span>
            </span>
            <kbd className="rounded border border-zinc-700/80 bg-zinc-900 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
              ⌘K
            </kbd>
          </button>
        )}

        <nav className={`flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto ${sidebarCollapsed ? "w-full items-center" : ""}`}>
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = page === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  setPage(item.id);
                  setMobileNavOpen(false);
                }}
                aria-label={item.label}
                aria-current={active ? "page" : undefined}
                title={sidebarCollapsed ? item.label : undefined}
                className={`flex items-center rounded-xl transition ${
                  sidebarCollapsed
                    ? "h-10 w-10 justify-center"
                    : "gap-2.5 px-3 py-2 text-left text-sm"
                } ${
                  active
                    ? "bg-amber-500/15 font-medium text-amber-300 border border-amber-500/25"
                    : "text-zinc-400 border border-transparent hover:bg-zinc-800/70 hover:text-zinc-100"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!sidebarCollapsed && <span className="truncate flex-1">{item.label}</span>}
                {!sidebarCollapsed && item.id === "tasks" && inboxUnread > 0 && (
                  <span className="rounded-full bg-amber-500/25 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-300">
                    {inboxUnread}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div
          className={`mt-4 flex items-center border-t border-j-border pt-3 ${
            sidebarCollapsed ? "flex-col gap-2" : "justify-between"
          }`}
        >
          <span
            className="flex items-center gap-1.5 text-xs text-j-secondary"
            title={status ? t("status.online") : t("status.offline")}
          >
            <span className={`h-2 w-2 rounded-full ${status ? "bg-j-success" : "bg-j-danger"}`} />
            {!sidebarCollapsed && <span>{status ? t("status.online") : t("status.offline")}</span>}
          </span>
          <div className="flex items-center gap-1.5">
            <ThemeCycleButton />

          </div>
        </div>
      </aside>

      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto">
        {page === "chat" && (
          <ChatView
            lang={lang}
            musicProvider={musicProvider}
            activeBrain={activeBrain}
            providers={providersData?.providers ?? []}
            defaultProvider={status?.model.main_provider ?? "openrouter"}
            defaultModel={status?.model.main_model ?? "baidu/ernie-5.5-flash-preview:free"}
            wsConnected={connected}
            liveTurns={liveTurns}
            errors={errors}
            onSend={sendMessage}
            onStop={stopTurn}
            pendingApprovals={pendingApprovals}
            onResolveApproval={resolveApproval}
            onNavigate={(target) => {
              if (["chat", "brains", "studio", "models", "connections", "tasks", "learn", "channels"].includes(target)) {
                setPage(target as PageId);
              }
            }}
            refreshTrigger={chatRefreshTick}
            t={t}
          />
        )}
        {page === "team" && <TeamView origin={teamOrigin} t={t} />}
        {page === "dictation" && <LocalDictationView activeBrain={activeBrain} t={t} />}
        {page === "brains" && (
          <BrainsView
            activeBrain={activeBrain}
            brains={brains}
            onUpdated={refreshAll}
            onDiscussInChat={async (notePath, noteContent) => {
              const title = notePath.split("/").pop() || "Заметка";
              const created = await api.createSession({ brain: activeBrain, title });
              const prompt = `Изучи эту заметку из Второго мозга (${notePath}) и помоги с дальнейшими действиями:\n\n${noteContent.slice(0, 6000)}`;
              sendMessage(
                created.id,
                prompt,
                status?.model.main_provider ?? "openrouter",
                status?.model.main_model ?? "baidu/ernie-5.5-flash-preview:free",
                "full"
              );
              setChatRefreshTick((n) => n + 1);
              setPage("chat");
            }}
            t={t}
          />
        )}
        {page === "studio" && <StudioView />}
        {page === "models" && (
          <ModelsView data={providersData} onUpdated={refreshAll} t={t} />
        )}
        {page === "connections" && (
          <ErrorBoundary fallbackTitle="Ошибка в разделе подключений и MCP Hub">
            <ConnectionsView />
          </ErrorBoundary>
        )}
        {page === "tasks" && <TasksView refreshTrigger={bgRefreshTick} />}
        {page === "learn" && <LearnUsageView />}
        {page === "channels" && <ChannelsView />}
        {page === "terminal" && <TerminalView />}
        {page === "settings" && (
          <section className="mx-auto w-full max-w-3xl space-y-5 p-5 md:p-8">
            <h1 className="text-2xl font-semibold">{t("nav.settings")}</h1>
            <ThemeSettings />
            <div className="space-y-3 rounded-xl border border-j-border bg-j-surface p-4">
              <label className="block font-medium" htmlFor="jarvis-language">
                {t("settings.language")}
              </label>
              <p id="jarvis-language-help" className="text-sm text-j-secondary">
                {t("settings.languageHelp")}
              </p>
              <select
                id="jarvis-language"
                aria-describedby="jarvis-language-help"
                value={lang}
                onChange={(event) => {
                  const next = event.target.value;
                  if (isUiLang(next)) setLang(next);
                }}
                className="min-w-44 rounded-lg border border-j-border bg-j-background px-3 py-2 text-sm text-j-text"
              >
                {UI_LANGUAGES.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
              </select>
            </div>
            <div className="space-y-3 rounded-xl border border-j-border bg-j-surface p-4">
              <label className="block font-medium" htmlFor="jarvis-music-provider">{t("media.preference")}</label>
              <p id="jarvis-music-help" className="text-sm text-j-secondary">{t("media.preferenceHelp")}</p>
              <select
                id="jarvis-music-provider"
                aria-describedby="jarvis-music-help"
                value={musicProvider}
                onChange={(event) => {
                  const next = event.target.value;
                  if (!isMusicProvider(next)) return;
                  setMusicProvider(next);
                  saveMusicProvider(next);
                }}
                className="min-w-44 rounded-lg border border-j-border bg-j-background px-3 py-2 text-sm text-j-text"
              >
                {MUSIC_PROVIDERS.map((id) => <option key={id} value={id}>{MEDIA_PROVIDER_NAMES[id]}</option>)}
              </select>
            </div>
          </section>
        )}
      </main>

      {showOnboarding && onboardingStatus && (
        <OnboardingModal
          status={onboardingStatus}
          onCompleted={() => {
            setShowOnboarding(false);
            void refreshAll();
          }}
          onDismiss={() => setShowOnboarding(false)}
        />
      )}

      <CommandPalette
        open={cmdOpen}
        activeBrain={activeBrain}
        navItems={navItems.map((n) => ({ id: n.id, label: n.label }))}
        onSelectPage={(target) => setPage(target as PageId)}
        onClose={() => setCmdOpen(false)}
      />
    </div>
    </UiLocale.Provider>
  );
}

const THEME_OPTIONS = [
  { mode: "light", label: "Light" },
  { mode: "dark", label: "Dark" },
  { mode: "dusk", label: "Dusk" },
] as const satisfies ReadonlyArray<{ mode: ThemeMode; label: string }>;

function ThemeSettings() {
  const ui = useUiLabels();
  const { mode, setMode } = useTheme();
  return (
    <fieldset className="space-y-3 rounded-xl border border-j-border bg-j-surface p-4">
      <legend className="px-1 font-medium">{ui("Theme")}</legend>
      <div className="flex flex-wrap gap-2">
        {THEME_OPTIONS.map(({ mode: option, label }) => (
          <label
            key={option}
            className="flex cursor-pointer items-center gap-2 rounded-lg border border-j-border bg-j-background px-3 py-2 text-sm text-j-text has-checked:border-j-focus"
          >
            <input
              type="radio"
              name="jarvis-theme-mode"
              value={option}
              checked={mode === option}
              onChange={() => setMode(option)}
              className="accent-j-brand"
            />
            {ui(label)}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function ThemeCycleButton() {
  const ui = useUiLabels();
  const { mode, setMode } = useTheme();
  const next = mode === "dark" ? "light" : mode === "light" ? "dusk" : "dark";
  const Icon = mode === "dark" ? Moon : mode === "light" ? Sun : Sunset;
  return (
    <button
      type="button"
      onClick={() => setMode(next)}
      title={`${ui("Theme")}: ${ui(mode === "dark" ? "Dark" : mode === "light" ? "Light" : "Dusk")}. ${ui("Switch theme")}: ${ui(next === "dark" ? "Dark" : next === "light" ? "Light" : "Dusk")}`}
      aria-label={ui("Switch theme")}
      className="rounded border border-j-border p-1 text-j-secondary hover:text-j-text cursor-pointer"
    >
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
    </button>
  );
}
