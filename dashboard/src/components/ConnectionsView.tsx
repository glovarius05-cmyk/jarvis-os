import { useUiLabels } from "../i18n/ui";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Building2,
  Calendar,
  Camera,
  Check,
  CheckCircle2,
  CheckSquare,
  ChevronRight,
  Clock,
  Code2,
  Copy,
  CreditCard,
  Database,
  ExternalLink,
  Folder,
  Headphones,
  Key,
  Layers,
  Mail,
  MessageSquare,
  PhoneCall,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Search,
  Send,
  Share2,
  Shield,
  Sparkles,
  Table,
  Trash2,
  Users,
  Video,
  Wrench,
  X,
} from "lucide-react";
import {
  api,
  type AuditLogEntry,
  type HubToolInfo,
  type MCPConnectionInfo,
  type IntegrationProviderMeta,
  type IntegrationAccount,
  type IntegrationToolDef,
  type IntegrationExecutionRecord,
} from "../api/client";
import { connectionAccess, googleChoices, needsGoogleConsent } from "./googleConsent";
import { MediaConnections } from "./MediaConnections";
import { MarketplaceConnections } from "./MarketplaceConnections";
import { WhatsAppAddressBook } from "./WhatsAppAddressBook";

const SOCIAL_PLATFORMS: Array<{ id: string; name: string; desc: string; cat: "google" | "dev" | "comms" | "social" }> = [
  { id: "gmail", name: "Gmail", desc: "Read, search, draft, and send emails via Composio", cat: "google" },
  { id: "googlecalendar", name: "Google Calendar", desc: "View events, schedule meetings, and manage reminders", cat: "google" },
  { id: "github", name: "GitHub", desc: "Manage repos, issues, pull requests, and releases", cat: "dev" },
  { id: "googledocs", name: "Google Docs", desc: "Create, read, and edit documents", cat: "google" },
  { id: "googlesheets", name: "Google Sheets", desc: "Read, update, and analyze spreadsheets", cat: "google" },
  { id: "googledrive", name: "Google Drive", desc: "Search, upload, and organize files and folders", cat: "google" },
  { id: "googlephotos", name: "Google Photos", desc: "Browse albums, photos, and media library", cat: "google" },
  { id: "googleanalytics", name: "Google Analytics", desc: "Traffic reports, metrics, and property analytics", cat: "google" },
  { id: "zoom", name: "Zoom", desc: "Schedule meetings, list recordings, and manage calls", cat: "comms" },
  { id: "slack", name: "Slack", desc: "Send messages, read channels, and manage workspaces", cat: "comms" },
  { id: "whatsapp", name: "WhatsApp", desc: "Send and read WhatsApp messages and chats", cat: "comms" },
  { id: "airtable", name: "Airtable", desc: "Query bases, update records, and manage tables", cat: "dev" },
  { id: "notion", name: "Notion", desc: "Read and write pages, databases, and notes", cat: "dev" },
  { id: "stripe", name: "Stripe", desc: "Payments, customers, invoices, and subscriptions", cat: "dev" },
  { id: "cloudflare", name: "Cloudflare", desc: "DNS records, zones, Workers, and security rules", cat: "dev" },
  { id: "context7", name: "Context7", desc: "Up-to-date library docs and code context lookup", cat: "dev" },
  { id: "ebay", name: "eBay", desc: "Listings, orders, inventory, and marketplace search", cat: "social" },
  { id: "huggingface", name: "Hugging Face", desc: "Models, datasets, Spaces, and inference API", cat: "dev" },
  { id: "twitter", name: "Twitter / X", desc: "Short updates, threads, mentions (280 chars)", cat: "social" },
  { id: "linkedin", name: "LinkedIn", desc: "Professional articles, company updates (3k chars)", cat: "social" },
  { id: "instagram", name: "Instagram", desc: "Captions, media posts, analytics (2.2k chars)", cat: "social" },
  { id: "threads", name: "Threads", desc: "Micro-blogging updates (500 chars)", cat: "social" },
  { id: "facebook", name: "Facebook", desc: "Pages, feeds, audience engagement", cat: "social" },
  { id: "youtube", name: "YouTube", desc: "Video descriptions, community updates", cat: "social" },
  { id: "reddit", name: "Reddit", desc: "Subreddit posts, discussions", cat: "social" },
];

const normalizePlatformSlug = (slug: string) => {
  const s = (slug || "").toLowerCase().replace(/[-_\s]/g, "");
  if (s === "x" || s === "twitter") return "twitter";
  if (s === "calendar" || s === "gcal" || s === "googlecalendar") return "googlecalendar";
  if (s === "sheets" || s === "gsheets" || s === "googlesheets") return "googlesheets";
  if (s === "docs" || s === "gdocs" || s === "googledocs") return "googledocs";
  if (s === "drive" || s === "gdrive" || s === "googledrive") return "googledrive";
  if (s === "photos" || s === "gphotos" || s === "googlephotos") return "googlephotos";
  if (s === "analytics" || s === "ganalytics" || s === "googleanalytics") return "googleanalytics";
  if (s === "googlemail" || s === "gmail") return "gmail";
  return s;
};

function getProviderIcon(providerId: string, className = "h-5 w-5") {
  switch (providerId) {
    case "gmail":
      return <Mail className={`${className} text-rose-400`} />;
    case "google_calendar":
      return <Calendar className={`${className} text-blue-400`} />;
    case "google_drive":
      return <Folder className={`${className} text-emerald-400`} />;
    case "google_sheets":
      return <Table className={`${className} text-emerald-500`} />;
    case "slack":
      return <MessageSquare className={`${className} text-amber-400`} />;
    case "zoom":
      return <Video className={`${className} text-blue-500`} />;
    case "notion":
      return <Layers className={`${className} text-zinc-100`} />;
    case "telegram":
      return <Send className={`${className} text-sky-400`} />;
    case "discord":
      return <MessageSquare className={`${className} text-indigo-400`} />;
    case "twitter":
      return <Share2 className={`${className} text-sky-400`} />;
    case "youtube":
      return <Video className={`${className} text-rose-500`} />;
    case "instagram":
      return <Camera className={`${className} text-pink-400`} />;
    case "threads":
      return <MessageSquare className={`${className} text-zinc-200`} />;
    case "1c":
      return <Building2 className={`${className} text-amber-500`} />;
    case "clickup":
      return <CheckSquare className={`${className} text-purple-400`} />;
    case "hubspot":
      return <Users className={`${className} text-orange-400`} />;
    case "airtable":
      return <Database className={`${className} text-teal-400`} />;
    case "stripe":
      return <CreditCard className={`${className} text-indigo-400`} />;
    case "whatsapp":
      return <MessageSquare className={`${className} text-emerald-400`} />;
    case "viber":
      return <PhoneCall className={`${className} text-purple-400`} />;
    case "signal":
      return <Shield className={`${className} text-sky-400`} />;
    case "linkedin":
      return <Share2 className={`${className} text-blue-500`} />;
    case "facebook":
      return <Share2 className={`${className} text-blue-600`} />;
    case "reddit":
      return <MessageSquare className={`${className} text-orange-500`} />;
    default:
      return <Layers className={`${className} text-zinc-400`} />;
  }
}

function getRiskBadge(risk: string) {
  switch ((risk || "").toUpperCase()) {
    case "READ":
      return (
        <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-400 border border-sky-500/30">
          READ
        </span>
      );
    case "DRAFT":
      return (
        <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-400 border border-emerald-500/30">
          DRAFT
        </span>
      );
    case "WRITE":
      return (
        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-400 border border-amber-500/30">
          WRITE
        </span>
      );
    case "SENSITIVE":
      return (
        <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-rose-400 border border-rose-500/30">
          SENSITIVE
        </span>
      );
    default:
      return (
        <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-medium text-zinc-400">
          {risk || "READ"}
        </span>
      );
  }
}

function getAccountStatusBadge(status: string, ui: (label: string) => string) {
  switch (status) {
    case "connected":
      return (
        <span className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-400 border border-emerald-500/30">
          <CheckCircle2 className="h-3 w-3" /> {ui("Подключен")}</span>
      );
    case "expired":
      return (
        <span className="inline-flex items-center gap-1 rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-300 border border-amber-500/30">
          <Clock className="h-3 w-3" /> {ui("Токен истек")}</span>
      );
    case "reauth_required":
      return (
        <span className="inline-flex items-center gap-1 rounded bg-purple-500/20 px-2 py-0.5 text-[10px] font-semibold text-purple-300 border border-purple-500/30">
          <Key className="h-3 w-3" /> {ui("Нужен вход")}</span>
      );
    case "error":
      return (
        <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-2 py-0.5 text-[10px] font-semibold text-rose-400 border border-rose-500/30">
          <AlertTriangle className="h-3 w-3" /> {ui("Ошибка")}</span>
      );
    default:
      return (
        <span className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
          {status}
        </span>
      );
  }
}

export function ConnectionsView() {
  const ui = useUiLabels();
  // Top-level View Tab
  const [activeTab, setActiveTab] = useState<"engine" | "composio" | "mcp" | "media">("engine");

  // Integration Engine State
  const [engineSubTab, setEngineSubTab] = useState<"providers" | "tools" | "activity">("providers");
  const [providers, setProviders] = useState<IntegrationProviderMeta[]>([]);
  const [accounts, setAccounts] = useState<IntegrationAccount[]>([]);
  const [intTools, setIntTools] = useState<IntegrationToolDef[]>([]);
  const [executions, setExecutions] = useState<IntegrationExecutionRecord[]>([]);
  const [engineLoading, setEngineLoading] = useState(false);
  const [engineMsg, setEngineMsg] = useState<{ type: "success" | "error" | "info"; text: string } | null>(null);
  const [engineCategoryFilter, setEngineCategoryFilter] = useState<string>("all");
  const [engineSearch, setEngineSearch] = useState<string>("");

  // Connect Account Modal state
  const [connectModalProvider, setConnectModalProvider] = useState<IntegrationProviderMeta | null>(null);
  const [googlePreset, setGooglePreset] = useState("read");
  const [accountLabelInput, setAccountLabelInput] = useState("");
  const [connectingProviderId, setConnectingProviderId] = useState<string | null>(null);
  const [providerConfig, setProviderConfig] = useState<{
    client_id: string;
    has_secret: boolean;
    has_existing_token?: boolean;
    is_ready: boolean;
    group: string;
  } | null>(null);
  const [clientIdInput, setClientIdInput] = useState("");
  const [clientSecretInput, setClientSecretInput] = useState("");
  const [configIdInput, setConfigIdInput] = useState("");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [phoneNumberIdInput, setPhoneNumberIdInput] = useState("");
  const [bepaidShop, setBepaidShop] = useState("");
  const [bepaidPublicKey, setBepaidPublicKey] = useState("");
  const [bepaidErip, setBepaidErip] = useState("");
  const [apiKeyError, setApiKeyError] = useState<string | null>(null);
  const [savingKeys, setSavingKeys] = useState(false);
  const [keysSavedMsg, setKeysSavedMsg] = useState<string | null>(null);
  const [showKeysConfig, setShowKeysConfig] = useState(false);
  const [copiedCallback, setCopiedCallback] = useState(false);

  // Tool Explorer state
  const [toolSearch, setToolSearch] = useState("");
  const [toolProviderFilter, setToolProviderFilter] = useState<string>("all");
  const [selectedTool, setSelectedTool] = useState<IntegrationToolDef | null>(null);
  const [testToolArgs, setTestToolArgs] = useState<string>("{}");
  const [testToolAccountId, setTestToolAccountId] = useState<string>("");
  const [testingTool, setTestingTool] = useState(false);
  const [testToolResult, setTestToolResult] = useState<{ ok: boolean; result?: unknown; error?: string } | null>(null);

  // Execution detail modal
  const [selectedExecution, setSelectedExecution] = useState<IntegrationExecutionRecord | null>(null);

  // MCP Hub State
  const [connections, setConnections] = useState<MCPConnectionInfo[]>([]);
  const [tools, setTools] = useState<HubToolInfo[]>([]);
  const [audit, setAudit] = useState<AuditLogEntry[]>([]);
  const [catalog, setCatalog] = useState<Array<{
    id: string;
    name: string;
    description: string;
    transport: "http" | "stdio";
    default_url?: string;
    default_command?: string;
    default_args?: string[];
    default_perm: "readonly" | "safe" | "full";
    write_tools?: string[];
    requires_api_key?: boolean;
    header_name?: string;
    env_var?: string;
    api_key_placeholder?: string;
  }>>([]);
  const [previewMode, setPreviewMode] = useState<"suggest" | "auto" | "full">("full");

  const [connId, setConnId] = useState("");
  const [name, setName] = useState("");
  const [transport, setTransport] = useState<"http" | "stdio">("http");
  const [perm, setPerm] = useState<"readonly" | "safe" | "full">("readonly");
  const [url, setUrl] = useState("");
  const [command, setCommand] = useState("");
  const [argsText, setArgsText] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [headerName, setHeaderName] = useState("Authorization");
  const [envVar, setEnvVar] = useState("");
  const [isTesting, setIsTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; count?: number; error?: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Composio Social State
  const [composioKey, setComposioKey] = useState("");
  const [composioConfigured, setComposioConfigured] = useState(false);
  const [composioValid, setComposioValid] = useState(false);
  const [connectingApp, setConnectingApp] = useState<string | null>(null);
  const [composioAccounts, setComposioAccounts] = useState<Array<{ app: string; status: string; id: string; email?: string; alias?: string }>>([]);
  const [composioLoading, setComposioLoading] = useState(false);
  const [composioMaskedKey, setComposioMaskedKey] = useState<string | null>(null);
  const [composioMsg, setComposioMsg] = useState<string | null>(null);
  const [editingEmailApp, setEditingEmailApp] = useState<string | null>(null);
  const [emailInput, setEmailInput] = useState("");
  const [accountIdInput, setAccountIdInput] = useState("");
  const [savingEmail, setSavingEmail] = useState(false);

  // Agensi OAuth State
  const [agensiStatus, setAgensiStatus] = useState<{ connected: boolean; authenticated: boolean; tools_count: number } | null>(null);
  const [agensiConnecting, setAgensiConnecting] = useState(false);
  const [agensiCodeInput, setAgensiCodeInput] = useState("");
  const [agensiExchanging, setAgensiExchanging] = useState(false);
  const [agensiMsg, setAgensiMsg] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Stdio MCP Bridge State
  const [mcpConfig, setMcpConfig] = useState<{
    python_path: string;
    bridge_script: string;
    hub_url: string;
    has_token: boolean;
    cursor_config: { mcpServers: Record<string, unknown> };
    claude_desktop_config: { mcpServers: Record<string, unknown> };
  } | null>(null);
  const [copiedConfig, setCopiedConfig] = useState(false);
  const [configTarget, setConfigTarget] = useState<"cursor" | "claude">("cursor");
  const [platformSearch, setPlatformSearch] = useState("");
  const [platformFilter, setPlatformFilter] = useState<"all" | "connected" | "google" | "dev" | "comms" | "social">("all");

  const refreshEngine = useCallback(async () => {
    setEngineLoading(true);
    try {
      const [catRes, accRes, toolRes, execRes] = await Promise.all([
        api.getIntegrationCatalog().catch(() => ({ catalog: [], total: 0 })),
        api.listIntegrationAccounts().catch(() => ({ accounts: [], total: 0 })),
        api.listIntegrationTools().catch(() => ({ tools: [], total: 0 })),
        api.listIntegrationExecutions(50).catch(() => ({ executions: [], total: 0 })),
      ]);
      setProviders(catRes?.catalog || []);
      setAccounts(accRes?.accounts || []);
      setIntTools(toolRes?.tools || []);
      setExecutions(execRes?.executions || []);
    } catch (err) {
      console.error("Failed to load Integration Engine data:", err);
    } finally {
      setEngineLoading(false);
    }
  }, []);

  const refreshComposio = useCallback(async () => {
    setComposioLoading(true);
    setComposioMsg("Синхронизация статуса с Composio...");
    try {
      const st = await api.getComposioStatus();
      setComposioConfigured(st.configured);
      setComposioValid(Boolean(st.valid));
      setComposioMaskedKey(st.masked_key || null);
      setComposioAccounts(st.accounts || []);
      setComposioMsg(st.message);
    } catch (err) {
      setComposioMsg(err instanceof Error ? err.message : "Ошибка синхронизации с Composio");
    } finally {
      setComposioLoading(false);
    }
  }, []);

  const refreshAgensi = useCallback(async () => {
    try {
      const st = await api.getAgensiStatus();
      setAgensiStatus(st);
    } catch {
      // ignore
    }
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [cRes, tRes, aRes, catRes] = await Promise.all([
        api.listConnections().catch(() => ({ connections: [] })),
        api.listHubTools(previewMode).catch(() => ({ tools: [] })),
        api.listAudit(20).catch(() => ({ entries: [] })),
        api.getCatalog().catch(() => ({ connectors: [] })),
      ]);
      setConnections(cRes?.connections || []);
      setTools(tRes?.tools || []);
      setAudit(aRes?.entries || []);
      setCatalog(catRes?.connectors || []);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load MCP Hub");
    }
    void refreshComposio();
    void refreshAgensi();
    void api.getHubMcpConfig().then(setMcpConfig).catch(() => {});
  }, [previewMode, refreshComposio, refreshAgensi]);

  useEffect(() => {
    void refreshEngine();
    void refresh();
  }, [refreshEngine, refresh]);

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.data?.type === "integration_connected") {
        void refreshEngine();
        setEngineMsg({
          type: "success",
          text: `Аккаунт ${e.data.account_identifier || ""} (${e.data.provider_id || ""}) успешно авторизован в Jarvis OS!`,
        });
        setConnectModalProvider(null);
      }
      if (e.data?.type === "agensi_connected") {
        void refreshAgensi();
        void refresh();
        setAgensiMsg({ type: "success", text: "Agensi успешно авторизован через OAuth! Все инструменты активны." });
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [refreshEngine, refreshAgensi, refresh]);

  useEffect(() => {
    if (!connectModalProvider) {
      setGooglePreset("read");
      setProviderConfig(null);
      setClientIdInput("");
      setClientSecretInput("");
      setConfigIdInput("");
      setApiKeyInput("");
      setPhoneNumberIdInput("");
      setApiKeyError(null);
      setKeysSavedMsg(null);
      setShowKeysConfig(false);
      return;
    }
    setApiKeyInput("");
    setPhoneNumberIdInput("");
    setApiKeyError(null);
    void api.getProviderConfig(connectModalProvider.id)
      .then((cfg) => {
        setProviderConfig(cfg);
        setClientIdInput(cfg.client_id || "");
        setConfigIdInput(cfg.config_id || "");
        if (!cfg.is_ready) {
          setShowKeysConfig(true);
        }
      })
      .catch(() => {
        setProviderConfig({ client_id: "", has_secret: false, is_ready: false, group: "" });
        setShowKeysConfig(true);
      });
  }, [connectModalProvider]);

  const handleSaveProviderKeys = async (providerId: string) => {
    if (!clientIdInput.trim()) return;
    setSavingKeys(true);
    setKeysSavedMsg(null);
    try {
      const res = await api.saveProviderConfig(providerId, {
        client_id: clientIdInput.trim(),
        client_secret: clientSecretInput.trim() || undefined,
        config_id: configIdInput.trim() || undefined,
      });
      setKeysSavedMsg(res.message);
      const cfg = await api.getProviderConfig(providerId);
      setProviderConfig(cfg);
      setShowKeysConfig(false);
    } catch (err) {
      setEngineMsg({
        type: "error",
        text: err instanceof Error ? err.message : "Не удалось сохранить ключи",
      });
    } finally {
      setSavingKeys(false);
    }
  };

  const handleInitiateConnect = async (provider: IntegrationProviderMeta, label = "") => {
    setConnectingProviderId(provider.id);
    try {
      const redirectUri = `${window.location.origin}/api/integrations/oauth/callback/${provider.id}`;
      const customScopes = googleChoices(provider).find(option => option.key === googlePreset)?.scopes;
      if (needsGoogleConsent(provider.id) && !customScopes) {
        throw new Error(ui("Обновите сервер Jarvis для выбора прав Google."));
      }
      const res = await api.connectIntegrationAccount({
        provider_id: provider.id,
        custom_scopes: customScopes,
        account_name: label.trim() || undefined,
        redirect_uri: redirectUri,
      });
      if (res.auth_url) {
        const popup = window.open(res.auth_url, "jarvis_oauth", "width=600,height=750,left=250,top=100");
        if (!popup || popup.closed || typeof popup.closed === "undefined") {
          window.open(res.auth_url, "_blank");
        }
      }
    } catch (err) {
      setEngineMsg({
        type: "error",
        text: err instanceof Error ? err.message : "Не удалось начать авторизацию OAuth",
      });
      setShowKeysConfig(true);
    } finally {
      setConnectingProviderId(null);
    }
  };

  const handleConnectApiKey = async (provider: IntegrationProviderMeta, label = "") => {
    setConnectingProviderId(provider.id);
    setApiKeyError(null);
    try {
      const extra: Record<string, unknown> = {};
      if (provider.id === "whatsapp" && phoneNumberIdInput.trim()) {
        extra.phone_number_id = phoneNumberIdInput.trim();
      }
      if (provider.id === "bepaid") {
        if (!bepaidShop.trim() || !bepaidPublicKey.trim()) {
          setApiKeyError("Укажите Shop ID и публичный RSA-ключ bePaid.");
          return;
        }
        extra.shop_id = bepaidShop.trim();
        extra.public_key = bepaidPublicKey.trim();
        if (bepaidErip.trim()) extra.erip_service_no = bepaidErip.trim();
      }
      const res = await api.connectIntegrationApiKey({
        provider_id: provider.id,
        api_key: apiKeyInput.trim(),
        account_name: label.trim() || undefined,
        extra: Object.keys(extra).length > 0 ? extra : undefined,
      });
      setEngineMsg({
        type: "success",
        text: res.message || `Аккаунт ${provider.name} успешно подключен!`,
      });
      setConnectModalProvider(null);
      setApiKeyInput("");
      if (provider.id === "bepaid") {
        setBepaidShop("");
        setBepaidPublicKey("");
        setBepaidErip("");
      }
      await refreshEngine();
    } catch (err) {
      setApiKeyError(err instanceof Error ? err.message : "Не удалось подключить провайдер");
    } finally {
      setConnectingProviderId(null);
    }
  };

  const handleTestAccount = async (accountId: string) => {
    try {
      const res = await api.testIntegrationAccount(accountId);
      if (res.ok) {
        setEngineMsg({ type: "success", text: `✓ ${res.message}` });
      } else {
        setEngineMsg({ type: "error", text: `Ошибка проверки: ${res.message}` });
      }
      await refreshEngine();
    } catch (err) {
      setEngineMsg({ type: "error", text: err instanceof Error ? err.message : "Ошибка теста подключения" });
    }
  };

  const handleDisconnectAccount = async (accountId: string, name: string) => {
    if (!window.confirm(`Отключить аккаунт "${name}"? Токены доступа будут отозваны и удалены.`)) {
      return;
    }
    try {
      await api.disconnectIntegrationAccount(accountId);
      setEngineMsg({ type: "info", text: `Аккаунт "${name}" отключен.` });
      await refreshEngine();
    } catch (err) {
      setEngineMsg({ type: "error", text: err instanceof Error ? err.message : "Ошибка отключения" });
    }
  };

  const handleExecuteToolTest = async (tool: IntegrationToolDef) => {
    setTestingTool(true);
    setTestToolResult(null);
    let parsedArgs: Record<string, unknown> = {};
    try {
      parsedArgs = JSON.parse(testToolArgs || "{}");
    } catch {
      setTestToolResult({ ok: false, error: "Невалидный JSON в поле аргументов" });
      setTestingTool(false);
      return;
    }

    try {
      const res = await api.executeIntegrationTool({
        action_id: tool.id,
        arguments: parsedArgs,
        account_id: testToolAccountId || undefined,
      });
      setTestToolResult({ ok: true, result: res.result });
      void refreshEngine();
    } catch (err) {
      setTestToolResult({ ok: false, error: err instanceof Error ? err.message : "Ошибка выполнения" });
    } finally {
      setTestingTool(false);
    }
  };

  const handleConnectAgensi = async () => {
    setAgensiConnecting(true);
    setAgensiMsg(null);
    try {
      const res = await api.connectAgensi();
      if (res.auth_url) {
        const popup = window.open(res.auth_url, "agensi_oauth", "width=620,height=760,left=250,top=100");
        if (!popup || popup.closed || typeof popup.closed === "undefined") {
          window.open(res.auth_url, "_blank");
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to initiate Agensi OAuth sign-in");
    } finally {
      setAgensiConnecting(false);
    }
  };

  const handleExchangeAgensiCode = async () => {
    if (!agensiCodeInput.trim()) return;
    setAgensiExchanging(true);
    setAgensiMsg(null);
    try {
      const res = await api.exchangeAgensiCode(agensiCodeInput.trim());
      setAgensiMsg({ type: "success", text: res.message });
      setAgensiCodeInput("");
      await refreshAgensi();
      await refresh();
    } catch (err) {
      setAgensiMsg({ type: "error", text: err instanceof Error ? err.message : "Ошибка привязки кода Agensi" });
    } finally {
      setAgensiExchanging(false);
    }
  };

  const handleResetAgensi = async () => {
    try {
      await api.resetAgensi();
      setAgensiMsg({ type: "success", text: "Авторизация Agensi сброшена (включен публичный режим)" });
      await refreshAgensi();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset Agensi");
    }
  };

  const handleSelectPreset = (p: {
    id: string;
    name: string;
    transport: "http" | "stdio";
    default_url?: string;
    default_command?: string;
    default_args?: string[];
    default_perm: "readonly" | "safe" | "full";
    requires_api_key?: boolean;
    header_name?: string;
    env_var?: string;
    api_key_placeholder?: string;
  }) => {
    setConnId(p.id);
    setName(p.name);
    setTransport(p.transport);
    setPerm(p.default_perm);
    setUrl(p.default_url || "");
    setCommand(p.default_command || "npx");
    setArgsText((p.default_args || []).join(" "));
    if (p.header_name) setHeaderName(p.header_name);
    if (p.env_var) setEnvVar(p.env_var);
    setApiKey("");
    setTestResult(null);
  };

  const handleSaveComposioKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!composioKey.trim()) return;
    setComposioLoading(true);
    setComposioMsg("Сохранение ключа и проверка связи с Composio...");
    try {
      await api.patchSettings({ composio_api_key: composioKey.trim() });
      setComposioKey("");
      await refreshComposio();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save Composio key");
    } finally {
      setComposioLoading(false);
    }
  };

  const handleResetComposioKey = async () => {
    setComposioLoading(true);
    setComposioMsg("Сброс ключа...");
    try {
      await api.resetComposioKey();
      setComposioKey("");
      await refreshComposio();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset Composio key");
    } finally {
      setComposioLoading(false);
    }
  };

  const handleConnectPlatform = async (appId: string) => {
    setConnectingApp(appId);
    setComposioMsg(null);
    try {
      const res = await api.connectComposioApp(appId);
      if (res.auth_url) {
        const popup = window.open(res.auth_url, "_blank", "noopener,noreferrer");
        if (!popup || popup.closed || typeof popup.closed === "undefined") {
          window.location.href = res.auth_url;
        } else {
          setComposioMsg(`Окно подключения для ${appId} открыто. Если окно не появилось, перейдите по ссылке: ${res.auth_url}`);
        }
      } else {
        setComposioMsg(`Could not get authorization URL for ${appId}`);
      }
    } catch (err) {
      setComposioMsg(err instanceof Error ? err.message : `Failed to connect ${appId}`);
    } finally {
      setConnectingApp(null);
    }
  };

  const handleConfirmPlatform = async (appId: string, connected: boolean) => {
    try {
      await api.confirmComposioApp(appId, connected);
      await refreshComposio();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to update status for ${appId}`);
    }
  };

  const handleSaveAccountEmail = async (appId: string) => {
    setSavingEmail(true);
    try {
      await api.setComposioAccountEmail(appId, emailInput.trim(), accountIdInput.trim());
      setEditingEmailApp(null);
      await refreshComposio();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to save email/ID for ${appId}`);
    } finally {
      setSavingEmail(false);
    }
  };

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.upsertConnection({
        id: connId.trim().toLowerCase(),
        name: name.trim() || connId.trim(),
        transport,
        perm,
        enabled: true,
        url: transport === "http" ? url.trim() : "",
        command: transport === "stdio" ? command.trim() : "",
        args: transport === "stdio" ? argsText.split(" ").filter(Boolean) : [],
        api_key: apiKey.trim(),
        header_name: headerName.trim() || "Authorization",
        env_var: envVar.trim(),
      });
      setConnId("");
      setName("");
      setUrl("");
      setCommand("");
      setArgsText("");
      setApiKey("");
      setTestResult(null);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save connection");
    }
  };

  const handleTestConnection = async () => {
    if (!connId.trim() || (transport === "http" && !url.trim()) || (transport === "stdio" && !command.trim())) {
      setError("Please specify ID and URL / Command before testing.");
      return;
    }
    setIsTesting(true);
    setTestResult(null);
    try {
      const res = await api.testConnection({
        id: connId.trim().toLowerCase(),
        name: name.trim() || connId.trim(),
        transport,
        perm,
        enabled: true,
        url: transport === "http" ? url.trim() : "",
        command: transport === "stdio" ? command.trim() : "",
        args: transport === "stdio" ? argsText.split(" ").filter(Boolean) : [],
        api_key: apiKey.trim(),
        header_name: headerName.trim() || "Authorization",
        env_var: envVar.trim(),
      });
      setTestResult(res);
    } catch (err) {
      setTestResult({ success: false, error: err instanceof Error ? err.message : "Test connection failed" });
    } finally {
      setIsTesting(false);
    }
  };

  const handleDelete = async (id: string) => {
    await api.deleteConnection(id);
    await refresh();
  };

  const connectedAccountsCount = (accounts || []).filter((a) => a?.status === "connected").length;

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-8">
      {/* Top Header */}
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-zinc-800 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Shield className="h-6 w-6 text-amber-400" />
            <h2 className="text-2xl font-semibold tracking-tight">{ui("Интеграции и подключения")}</h2>
          </div>
          <p className="text-sm text-zinc-400 mt-1">
            {ui("Собственный шлюз интеграций Jarvis Integration Engine (OAuth 2.0 PKCE, Fernet AES) и MCP Hub")}</p>
        </div>
        <select
          value={previewMode}
          onChange={(e) => setPreviewMode(e.target.value as "suggest" | "auto" | "full")}
          className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-amber-300"
        >
          <option value="suggest">{ui("Preview mode: suggest (readonly)")}</option>
          <option value="auto">{ui("Preview mode: auto (safe)")}</option>
          <option value="full">{ui("Preview mode: full")}</option>
        </select>
      </header>

      {/* Global Alerts */}
      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {engineMsg && (
        <div
          className={`rounded-xl border p-3 text-xs flex items-center justify-between ${
            engineMsg.type === "success"
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
              : engineMsg.type === "error"
              ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
              : "border-sky-500/40 bg-sky-500/10 text-sky-300"
          }`}
        >
          <span>{engineMsg.text}</span>
          <button
            type="button"
            onClick={() => setEngineMsg(null)}
            className="text-zinc-400 hover:text-white ml-2"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Top-Level Navigation Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-zinc-800/80 pb-3">
        <button
          type="button"
          onClick={() => setActiveTab("engine")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
            activeTab === "engine"
              ? "bg-amber-500/15 text-amber-300 border border-amber-500/40 shadow-sm"
              : "text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900/60"
          }`}
        >
          <Shield className="h-4 w-4 text-amber-400" />
          <span>Jarvis Integration Engine (Self-Hosted)</span>
          {connectedAccountsCount > 0 && (
            <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] text-emerald-300 font-bold border border-emerald-500/30">
              {connectedAccountsCount}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("composio")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
            activeTab === "composio"
              ? "bg-sky-500/15 text-sky-300 border border-sky-500/40 shadow-sm"
              : "text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900/60"
          }`}
        >
          <Share2 className="h-4 w-4 text-sky-400" />
          <span>Composio Cloud</span>
          {composioAccounts.length > 0 && (
            <span className="rounded-full bg-sky-500/20 px-2 py-0.5 text-[10px] text-sky-300 font-bold border border-sky-500/30">
              {composioAccounts.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("media")}
          aria-pressed={activeTab === "media"}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
            activeTab === "media"
              ? "bg-amber-500/15 text-amber-300 border border-amber-500/40 shadow-sm"
              : "text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900/60"
          }`}
        >
          <Headphones className="h-4 w-4 text-amber-400" />
          <span>{ui("Медиа")}</span>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("mcp")}
          className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
            activeTab === "mcp"
              ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/40 shadow-sm"
              : "text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900/60"
          }`}
        >
          <Code2 className="h-4 w-4 text-emerald-400" />
          <span>MCP Hub & Stdio Bridge</span>
          <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
            {connections.length}
          </span>
        </button>
      </div>

      {(activeTab === "engine" || activeTab === "mcp") && <MarketplaceConnections />}
      {activeTab === "media" && <MediaConnections openMcp={() => setActiveTab("mcp")} />}
      {activeTab === "engine" && <WhatsAppAddressBook />}

      {/* TAB 1: JARVIS INTEGRATION ENGINE (SELF-HOSTED) */}
      {activeTab === "engine" && (
        <div className="space-y-6">
          {/* Sub-navigation */}
          <div className="flex flex-wrap items-center justify-between gap-3 bg-zinc-900/40 p-2 rounded-xl border border-zinc-800/60">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setEngineSubTab("providers")}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  engineSubTab === "providers"
                    ? "bg-amber-500 text-zinc-950 font-semibold"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {ui("Провайдеры и аккаунты (")}{providers.length})
              </button>
              <button
                type="button"
                onClick={() => setEngineSubTab("tools")}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  engineSubTab === "tools"
                    ? "bg-amber-500 text-zinc-950 font-semibold"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {ui("Инспектор инструментов (")}{intTools.length})
              </button>
              <button
                type="button"
                onClick={() => setEngineSubTab("activity")}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  engineSubTab === "activity"
                    ? "bg-amber-500 text-zinc-950 font-semibold"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {ui("Журнал операций (")}{executions.length})
              </button>
            </div>

            <button
              type="button"
              onClick={() => void refreshEngine()}
              disabled={engineLoading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800/80 px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-700 transition disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${engineLoading ? "animate-spin" : ""}`} />
              <span>{engineLoading ? ui("Обновление...") : ui("Обновить")}</span>
            </button>
          </div>

          {/* SUBTAB: PROVIDERS & ACCOUNTS */}
          {engineSubTab === "providers" && (
            <div className="space-y-4">
              {/* Category filters & search */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="relative flex-1 min-w-[220px]">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-zinc-500" />
                  <input
                    type="text"
                    value={engineSearch}
                    onChange={(e) => setEngineSearch(e.target.value)}
                    placeholder={ui("Поиск сервиса (Gmail, Calendar, Slack, Drive...)")}
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-amber-500 focus:outline-none"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  {[
                    { id: "all", label: "Все сервисы" },
                    { id: "connected", label: "Подключённые" },
                    { id: "business", label: "Бизнес и CRM" },
                    { id: "google", label: "Google" },
                    { id: "messaging", label: "Мессенджеры и видео" },
                    { id: "social", label: "Соцсети" },
                    { id: "productivity", label: "Заметки и документы" },
                    { id: "roadmap", label: "В разработке" },
                  ].map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setEngineCategoryFilter(f.id)}
                      className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
                        engineCategoryFilter === f.id
                          ? "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                          : "border border-zinc-800 bg-zinc-950/70 text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {ui(f.label)}
                    </button>
                  ))}
                </div>
              </div>

              {/* Providers Grid */}
              <div className="grid gap-4 sm:grid-cols-2">
                {providers
                  .filter((prov) => {
                    const q = engineSearch.trim().toLowerCase();
                    if (q && !prov.name.toLowerCase().includes(q) && !prov.description.toLowerCase().includes(q) && !prov.id.includes(q)) {
                      return false;
                    }
                    const provAccounts = accounts.filter((a) => a.provider_id === prov.id);
                    if (engineCategoryFilter === "connected") return provAccounts.some((a) => a.status === "connected");
                    if (engineCategoryFilter === "roadmap") return !prov.is_implemented;
                    if (engineCategoryFilter === "business") return ["1c", "clickup", "hubspot", "airtable", "stripe"].includes(prov.id) || prov.category === "crm";
                    if (engineCategoryFilter === "google") return prov.id.startsWith("google") || prov.id === "gmail" || prov.id === "youtube";
                    if (engineCategoryFilter === "messaging") return ["slack", "zoom", "telegram", "discord", "whatsapp", "viber", "signal"].includes(prov.id) || prov.category === "comms";
                    if (engineCategoryFilter === "social") return ["twitter", "instagram", "threads", "youtube", "linkedin", "facebook", "reddit"].includes(prov.id) || prov.category === "social";
                    if (engineCategoryFilter === "productivity") return ["notion", "google_sheets", "google_drive", "clickup", "airtable"].includes(prov.id) || prov.category === "productivity" || prov.category === "dev" || prov.category === "storage";
                    return true;
                  })
                  .map((prov) => {
                    const provAccounts = accounts.filter((a) => a.provider_id === prov.id);
                    const isConnected = provAccounts.some((a) => a.status === "connected");
                    return (
                      <div
                        key={prov.id}
                        className={`flex flex-col justify-between rounded-xl border p-4 transition ${
                          isConnected
                            ? "border-emerald-900/50 bg-emerald-950/10 shadow-sm"
                            : prov.is_implemented
                            ? "border-zinc-800 bg-zinc-900/40 hover:border-zinc-700"
                            : "border-zinc-800/50 bg-zinc-950/30 opacity-75"
                        }`}
                      >
                        <div>
                          {/* Card Header */}
                          <div className="flex items-start justify-between gap-2">
                            <div className="flex items-center gap-2.5">
                              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-950">
                                {getProviderIcon(prov.id)}
                              </div>
                              <div>
                                <h3 className="text-sm font-semibold text-zinc-100 flex items-center gap-1.5">
                                  {prov.name}
                                  {prov.is_implemented ? (
                                    <span className="rounded bg-amber-500/15 px-1.5 py-0.2 text-[9px] font-semibold text-amber-300 border border-amber-500/30">
                                      {prov.auth_type === "oauth2" ? "OAuth 2.0 PKCE" : "API Key / Token"}
                                    </span>
                                  ) : (
                                    <span className="rounded bg-zinc-800 px-1.5 py-0.2 text-[9px] text-zinc-500">
                                      {ui("Скоро")}</span>
                                  )}
                                </h3>
                                <p className="text-[11px] text-zinc-500 font-mono capitalize">{prov.category}</p>
                              </div>
                            </div>
                            {prov.is_implemented && (
                              isConnected ? (
                                <span className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-400 border border-emerald-500/30">
                                  <CheckCircle2 className="h-3 w-3" /> {provAccounts.length} {ui("акк.")}</span>
                              ) : (
                                <span className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
                                  {ui("Не подключен")}</span>
                              )
                            )}
                          </div>

                          <p className="mt-2.5 text-xs text-zinc-400 leading-relaxed">{prov.description}</p>

                          {/* Risk Levels pills */}
                          <div className="mt-3 flex flex-wrap items-center gap-1">
                            <span className="text-[10px] text-zinc-500 mr-1">{ui("Действия:")}</span>
                            {(prov.risk_levels || ["read", "write"]).map((r) => (
                              <span key={r}>{getRiskBadge(r)}</span>
                            ))}
                          </div>

                          {/* Connected Accounts Section */}
                          {provAccounts.length > 0 && (
                            <div className="mt-4 space-y-2 rounded-lg border border-zinc-800/80 bg-zinc-950/70 p-2.5">
                              <span className="text-[11px] font-medium text-zinc-300">{ui("Подключенные аккаунты:")}</span>
                              <div className="space-y-1.5">
                                {provAccounts.map((acc) => (
                                  <div
                                    key={acc.id}
                                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-zinc-800 bg-zinc-900/60 px-2.5 py-1.5"
                                  >
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-center gap-1.5">
                                        <span className="text-xs font-semibold text-zinc-200 truncate">
                                          {acc.account_name}
                                        </span>
                                        {getAccountStatusBadge(acc.status, ui)}
                                      </div>
                                      <p className="text-[11px] text-zinc-400 font-mono truncate" title={acc.account_identifier}>
                                        {acc.account_identifier}
                                      </p>
                                      {needsGoogleConsent(prov.id) && (
                                        <p className="mt-1 text-[11px] text-zinc-300">{ui(connectionAccess(prov, acc.scopes))}</p>
                                      )}
                                      {acc.last_error && (
                                        <p className="text-[10px] text-rose-400 truncate mt-0.5" title={acc.last_error}>
                                          {acc.last_error}
                                        </p>
                                      )}
                                    </div>
                                    <div className="flex items-center gap-1">
                                      <button
                                        type="button"
                                        onClick={() => void handleTestAccount(acc.id)}
                                        className="rounded border border-zinc-700 bg-zinc-850 px-2 py-0.5 text-[10px] text-zinc-300 hover:text-white hover:bg-zinc-750 transition"
                                        title={ui("Проверить реальное подключение к сервису")}
                                      >
                                        {ui("Тест")}</button>
                                      {prov.auth_type === "oauth2" ? (
                                        <button
                                          type="button"
                                          onClick={() => {
                                            if (needsGoogleConsent(prov.id)) {
                                              setGooglePreset("read");
                                              setConnectModalProvider(prov);
                                              setAccountLabelInput(acc.account_name);
                                            } else {
                                              void handleInitiateConnect(prov, acc.account_name);
                                            }
                                          }}
                                          className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300 hover:bg-amber-500/20 transition"
                                          title={ui("Обновить OAuth токены")}
                                        >
                                          {ui("Re-auth")}</button>
                                      ) : (
                                        <button
                                          type="button"
                                          onClick={() => {
                                            setConnectModalProvider(prov);
                                            setAccountLabelInput(acc.account_name || "Основной аккаунт");
                                          }}
                                          className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300 hover:bg-amber-500/20 transition"
                                          title={ui("Обновить API-ключ / токен")}
                                        >
                                          {ui("Токен")}</button>
                                      )}
                                      <button
                                        type="button"
                                        onClick={() => void handleDisconnectAccount(acc.id, acc.account_name)}
                                        className="rounded border border-zinc-800 p-1 text-zinc-500 hover:text-rose-400 hover:border-rose-500/40 transition"
                                        title={ui("Отключить аккаунт")}
                                      >
                                        <Trash2 className="h-3 w-3" />
                                      </button>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>

                        {/* Card Footer Button */}
                        <div className="mt-4 pt-3 border-t border-zinc-800/60">
                          {prov.is_implemented ? (
                            <button
                              type="button"
                              onClick={() => {
                                setConnectModalProvider(prov);
                                setAccountLabelInput(provAccounts.length === 0 ? "Основной аккаунт" : `Аккаунт #${provAccounts.length + 1}`);
                              }}
                              disabled={connectingProviderId === prov.id}
                              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/25 transition disabled:opacity-50"
                            >
                              <Plus className="h-3.5 w-3.5" />
                              <span>
                                {provAccounts.length > 0
                                  ? ui("Добавить еще один аккаунт")
                                  : prov.auth_type === "oauth2"
                                  ? ui("Подключить через OAuth 2.0")
                                  : prov.id === "telegram"
                                  ? ui("Подключить Telegram-бота")
                                  : ui("Подключить по API-ключу")}
                              </span>
                            </button>
                          ) : (
                            <div className="text-center py-1 text-xs text-zinc-500 font-medium">
                              {ui("Запланировано в дорожной карте Jarvis OS")}</div>
                          )}
                        </div>
                      </div>
                    );
                  })}
              </div>
            </div>
          )}

          {/* SUBTAB: TOOL EXPLORER */}
          {engineSubTab === "tools" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="relative flex-1 min-w-[220px]">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-zinc-500" />
                  <input
                    type="text"
                    value={toolSearch}
                    onChange={(e) => setToolSearch(e.target.value)}
                    placeholder={ui("Поиск инструментов (поиск писем, создание событий, отправка сообщений...)")}
                    className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-amber-500 focus:outline-none"
                  />
                </div>
                <select
                  value={toolProviderFilter}
                  onChange={(e) => setToolProviderFilter(e.target.value)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-300 focus:outline-none"
                >
                  <option value="all">{ui("Все провайдеры")}</option>
                  <option value="zoom">Zoom</option>
                  <option value="google_sheets">Google Sheets</option>
                  <option value="notion">Notion</option>
                  <option value="gmail">Gmail</option>
                  <option value="google_calendar">Google Calendar</option>
                  <option value="google_drive">Google Drive</option>
                  <option value="slack">Slack</option>
                  <option value="telegram">Telegram</option>
                  <option value="discord">Discord</option>
                  <option value="twitter">Twitter / X</option>
                  <option value="youtube">YouTube</option>
                  <option value="instagram">Instagram</option>
                  <option value="threads">Threads</option>
                </select>
              </div>

              {/* Tools List & Details View */}
              <div className="grid gap-4 lg:grid-cols-12">
                {/* Left: Tools List (7 cols) */}
                <div className="lg:col-span-7 space-y-2">
                  {intTools
                    .filter((t) => {
                      if (toolProviderFilter !== "all" && t.provider_id !== toolProviderFilter) return false;
                      const q = toolSearch.trim().toLowerCase();
                      if (q) {
                        const inName = t.id.toLowerCase().includes(q) || t.name.toLowerCase().includes(q);
                        const inDesc = t.description.toLowerCase().includes(q);
                        const inTags = (t.tags || []).some((tg) => tg.toLowerCase().includes(q));
                        if (!inName && !inDesc && !inTags) return false;
                      }
                      return true;
                    })
                    .map((tool) => {
                      const isSelected = selectedTool?.id === tool.id;
                      return (
                        <div
                          key={tool.id}
                          onClick={() => {
                            setSelectedTool(tool);
                            // Set initial arguments template
                            const props = tool.parameters_schema?.properties || {};
                            const sample: Record<string, unknown> = {};
                            Object.entries(props).forEach(([k, v]) => {
                              sample[k] = v.default !== undefined ? v.default : v.type === "number" ? 0 : v.type === "boolean" ? false : "";
                            });
                            setTestToolArgs(JSON.stringify(sample, null, 2));
                            setTestToolResult(null);
                          }}
                          className={`cursor-pointer rounded-xl border p-3 transition ${
                            isSelected
                              ? "border-amber-500/80 bg-amber-500/10 shadow-sm"
                              : "border-zinc-800 bg-zinc-900/40 hover:border-zinc-700 hover:bg-zinc-900/70"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              {getProviderIcon(tool.provider_id, "h-4 w-4")}
                              <span className="font-mono text-xs font-semibold text-zinc-100">{tool.id}</span>
                            </div>
                            <div className="flex items-center gap-1.5">
                              {getRiskBadge(tool.risk_level)}
                              <ChevronRight className="h-3.5 w-3.5 text-zinc-500" />
                            </div>
                          </div>
                          <p className="mt-1 text-xs text-zinc-400 line-clamp-2">{tool.description}</p>
                          {tool.tags && tool.tags.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-1">
                              {tool.tags.slice(0, 4).map((tg) => (
                                <span key={tg} className="rounded bg-zinc-800/80 px-1.5 py-0.2 text-[9px] text-zinc-400">
                                  #{tg}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })}
                </div>

                {/* Right: Selected Tool Interactive Inspector & Runner (5 cols) */}
                <div className="lg:col-span-5">
                  {selectedTool ? (
                    <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4 space-y-4 sticky top-6">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="flex items-center gap-2">
                            {getProviderIcon(selectedTool.provider_id, "h-4 w-4")}
                            <h4 className="text-sm font-semibold text-zinc-100">{selectedTool.name}</h4>
                          </div>
                          <p className="font-mono text-[11px] text-zinc-500">{selectedTool.id}</p>
                        </div>
                        {getRiskBadge(selectedTool.risk_level)}
                      </div>

                      <p className="text-xs text-zinc-300 leading-relaxed">{selectedTool.description}</p>

                      {/* Parameters Schema */}
                      <div className="space-y-1.5">
                        <span className="text-[11px] font-semibold text-zinc-300">{ui("Параметры вызова:")}</span>
                        <div className="overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950/80 text-[11px]">
                          {Object.keys(selectedTool.parameters_schema?.properties || {}).length === 0 ? (
                            <p className="p-2 text-zinc-500 italic">{ui("Действие не требует аргументов")}</p>
                          ) : (
                            <table className="w-full text-left">
                              <thead className="border-b border-zinc-800 bg-zinc-900/80 text-zinc-400">
                                <tr>
                                  <th className="px-2.5 py-1">{ui("Поле")}</th>
                                  <th className="px-2.5 py-1">{ui("Тип")}</th>
                                  <th className="px-2.5 py-1">{ui("Обязательное")}</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-zinc-800/60 font-mono">
                                {Object.entries(selectedTool.parameters_schema?.properties || {}).map(([paramName, schema]) => {
                                  const isRequired = (selectedTool.parameters_schema?.required || []).includes(paramName);
                                  return (
                                    <tr key={paramName}>
                                      <td className="px-2.5 py-1 text-zinc-200">{paramName}</td>
                                      <td className="px-2.5 py-1 text-amber-400/90">{schema.type}</td>
                                      <td className="px-2.5 py-1">
                                        {isRequired ? (
                                          <span className="text-rose-400 font-semibold">{ui("Да")}</span>
                                        ) : (
                                          <span className="text-zinc-500">{ui("Нет")}</span>
                                        )}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          )}
                        </div>
                      </div>

                      {/* Interactive Test Runner */}
                      <div className="space-y-2 pt-2 border-t border-zinc-800">
                        <span className="text-[11px] font-semibold text-zinc-300 flex items-center gap-1.5">
                          <Play className="h-3 w-3 text-amber-400" />
                          {ui("Тестовый запуск инструмента:")}</span>

                        {/* Select Account */}
                        <div>
                          <label className="block text-[10px] text-zinc-400 mb-1">{ui("От имени какого аккаунта запустить:")}</label>
                          <select
                            value={testToolAccountId}
                            onChange={(e) => setTestToolAccountId(e.target.value)}
                            className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200"
                          >
                            <option value="">{ui("Автоматический выбор аккаунта")}</option>
                            {accounts
                              .filter((a) => a.provider_id === selectedTool.provider_id)
                              .map((a) => (
                                <option key={a.id} value={a.id}>
                                  {a.account_name} ({a.account_identifier})
                                </option>
                              ))}
                          </select>
                        </div>

                        {/* Arguments JSON Editor */}
                        <div>
                          <label className="block text-[10px] text-zinc-400 mb-1">{ui("Аргументы (JSON):")}</label>
                          <textarea
                            rows={4}
                            value={testToolArgs}
                            onChange={(e) => setTestToolArgs(e.target.value)}
                            className="w-full rounded-lg border border-zinc-800 bg-zinc-950 p-2 font-mono text-[11px] text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                          />
                        </div>

                        <button
                          type="button"
                          onClick={() => void handleExecuteToolTest(selectedTool)}
                          disabled={testingTool}
                          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-500 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-50 transition"
                        >
                          <Play className={`h-3.5 w-3.5 ${testingTool ? "animate-pulse" : ""}`} />
                          <span>{testingTool ? ui("Выполнение запроса...") : ui("Выполнить действие")}</span>
                        </button>

                        {/* Result Output */}
                        {testToolResult && (
                          <div
                            className={`rounded-lg p-2.5 text-[11px] border ${
                              testToolResult.ok
                                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                                : "border-rose-500/40 bg-rose-500/10 text-rose-300"
                            }`}
                          >
                            <div className="font-semibold mb-1">
                              {testToolResult.ok ? ui("✓ Результат вызова:") : ui("⚠ Ошибка выполнения:")}
                            </div>
                            <pre className="max-h-48 overflow-auto font-mono text-[10px] leading-relaxed text-zinc-200 bg-zinc-950/80 p-2 rounded border border-zinc-800/80">
                              {testToolResult.ok
                                ? JSON.stringify(testToolResult.result, null, 2)
                                : testToolResult.error}
                            </pre>
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className="rounded-xl border border-dashed border-zinc-800 p-8 text-center text-xs text-zinc-500">
                      {ui("Выберите инструмент из списка слева для просмотра схемы параметров и тестирования.")}</div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* SUBTAB: ACTIVITY LOG */}
          {engineSubTab === "activity" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs text-zinc-400">
                  {ui("История выполненных операций через подсистему Jarvis Integration Engine:")}</span>
                <span className="text-xs font-medium text-zinc-300">
                  {ui("Всего записей:")} {executions.length}
                </span>
              </div>

              {executions.length === 0 ? (
                <div className="rounded-xl border border-zinc-800 bg-zinc-900/30 p-8 text-center text-xs text-zinc-500">
                  {ui("Записи в журнале отсутствуют. Выполните действие инструмента или обратитесь к ассистенту в чате.")}</div>
              ) : (
                <div className="overflow-hidden rounded-xl border border-zinc-800">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-zinc-800 bg-zinc-900/80 text-zinc-400">
                      <tr>
                        <th className="px-3 py-2">{ui("Время")}</th>
                        <th className="px-3 py-2">{ui("Инструмент")}</th>
                        <th className="px-3 py-2">{ui("Провайдер")}</th>
                        <th className="px-3 py-2">{ui("Уровень риска")}</th>
                        <th className="px-3 py-2">{ui("Статус")}</th>
                        <th className="px-3 py-2">{ui("Время (мс)")}</th>
                        <th className="px-3 py-2">{ui("Детали")}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-800/70 bg-zinc-950/60 font-mono text-[11px]">
                      {executions.map((rec) => (
                        <tr key={rec.id} className="hover:bg-zinc-900/50">
                          <td className="px-3 py-2 text-zinc-400">
                            {new Date(rec.created_at).toLocaleTimeString()}
                          </td>
                          <td className="px-3 py-2 font-semibold text-zinc-200">
                            {rec.action_id}
                          </td>
                          <td className="px-3 py-2 text-zinc-300">
                            {rec.provider_id}
                          </td>
                          <td className="px-3 py-2">
                            {getRiskBadge(rec.risk_level)}
                          </td>
                          <td className="px-3 py-2">
                            {rec.status === "success" && (
                              <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-400">
                                SUCCESS
                              </span>
                            )}
                            {rec.status === "error" && (
                              <span className="rounded bg-rose-500/20 px-2 py-0.5 text-[10px] font-semibold text-rose-400">
                                ERROR
                              </span>
                            )}
                            {rec.status === "denied" && (
                              <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
                                DENIED
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-zinc-400">
                            {(rec.duration_ms ?? 0).toFixed(0)} ms
                          </td>
                          <td className="px-3 py-2">
                            <button
                              type="button"
                              onClick={() => setSelectedExecution(rec)}
                              className="text-amber-400 hover:text-amber-300 hover:underline"
                            >
                              {ui("Смотреть")}</button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: COMPOSIO & SOCIAL APPS */}
      {activeTab === "composio" && (
        <section className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
              <Share2 className="h-4 w-4 text-sky-400" />
              <span>{ui("Cloud Apps & Integrations via Composio (Gmail, Calendar, GitHub, Socials)")}</span>
            </div>
            <div className="flex items-center gap-2">
              {composioConfigured ? (
                composioValid ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-400">
                    <CheckCircle2 className="h-3 w-3" /> {ui("Key Valid & Active")}</span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-xs font-medium text-rose-400">
                    <AlertTriangle className="h-3 w-3" /> {ui("Invalid API Key")}</span>
                )
              ) : (
                <span className="rounded-full bg-zinc-800 px-2.5 py-0.5 text-xs text-zinc-400">
                  {ui("API Key Not Configured")}</span>
              )}
              <button
                onClick={() => void refreshComposio()}
                disabled={composioLoading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-850 px-2.5 py-1 text-xs font-medium text-zinc-300 hover:bg-zinc-750 hover:text-white transition disabled:opacity-50"
                title={ui("Синхронизировать статус аккаунтов с Composio")}
              >
                <RefreshCw className={`h-3 w-3 ${composioLoading ? "animate-spin" : ""}`} />
                <span>{composioLoading ? ui("Синхронизация...") : ui("Синхронизировать")}</span>
              </button>
            </div>
          </div>

          <p className="text-xs text-zinc-400">
            {ui("Внешний шлюз Composio Cloud. Используется опционально для публикации в соцсетях и дополнительных сервисов.")}</p>

          {/* Composio Key Form */}
          <form onSubmit={handleSaveComposioKey} className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[240px]">
              <Key className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-zinc-500" />
              <input
                type="password"
                value={composioKey}
                onChange={(e) => setComposioKey(e.target.value)}
                placeholder={composioValid ? "Update Composio API key (ak_... or ck_...)" : "Enter Composio key (ak_... or ck_...)"}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-950 pl-8 pr-3 py-1.5 font-mono text-xs text-zinc-100"
              />
            </div>
            <button
              type="submit"
              disabled={composioLoading || !composioKey.trim()}
              className="rounded-lg bg-sky-500 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-sky-400 disabled:opacity-50"
            >
              {composioLoading ? ui("Saving...") : ui("Save Key")}
            </button>
            {composioConfigured && (
              <button
                type="button"
                onClick={() => void handleResetComposioKey()}
                disabled={composioLoading}
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20 disabled:opacity-50 transition"
                title={ui("Обнулить ключ Composio")}
              >
                {ui("Сбросить ключ")}</button>
            )}
          </form>

          {composioMaskedKey && (
            <div className="flex items-center gap-2 text-[11px] text-zinc-400">
              <span>{ui("Текущий ключ в системе:")}</span>
              <code className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-zinc-300">{composioMaskedKey}</code>
            </div>
          )}

          {composioMsg && (
            <div className={`rounded-lg p-2.5 text-xs ${composioValid ? "bg-zinc-950 text-zinc-400" : "border border-rose-500/30 bg-rose-500/10 text-rose-300"}`}>
              <p>{composioMsg}</p>
            </div>
          )}

          {/* Platform Search & Filters */}
          <div className="flex flex-wrap items-center justify-between gap-2.5 pt-1">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
              <input
                type="text"
                value={platformSearch}
                onChange={(e) => setPlatformSearch(e.target.value)}
                placeholder={ui("Поиск сервиса (Gmail, GitHub, Zoom, Stripe...)")}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div className="flex flex-wrap items-center gap-1">
              {[
                { id: "all", label: "Все" },
                { id: "connected", label: "Подключённые" },
                { id: "google", label: "Google" },
                { id: "dev", label: "Dev & Cloud" },
                { id: "comms", label: "Мессенджеры" },
                { id: "social", label: "Соцсети" },
              ].map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setPlatformFilter(f.id as typeof platformFilter)}
                  className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
                    platformFilter === f.id
                      ? "bg-sky-500/20 text-sky-300 border border-sky-500/40"
                      : "border border-zinc-800 bg-zinc-950/70 text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {ui(f.label)}
                </button>
              ))}
            </div>
          </div>

          {/* Platform Grid */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {SOCIAL_PLATFORMS.filter((platform) => {
              const matchingAcc = composioAccounts.find((acc) => {
                const accSlug = normalizePlatformSlug(acc.app);
                const targetSlug = normalizePlatformSlug(platform.id);
                const isActive = !acc.status || ["ACTIVE", "CONNECTED", "READY", "ENABLED"].includes(acc.status.toUpperCase());
                return accSlug === targetSlug && isActive;
              });
              const q = platformSearch.trim().toLowerCase();
              if (q && !platform.name.toLowerCase().includes(q) && !platform.desc.toLowerCase().includes(q) && !platform.id.includes(q)) {
                return false;
              }
              if (platformFilter === "connected") return Boolean(matchingAcc);
              if (platformFilter !== "all" && platform.cat !== platformFilter) return false;
              return true;
            }).map((platform) => {
              const matchingAcc = composioAccounts.find((acc) => {
                const accSlug = normalizePlatformSlug(acc.app);
                const targetSlug = normalizePlatformSlug(platform.id);
                const isActive = !acc.status || ["ACTIVE", "CONNECTED", "READY", "ENABLED"].includes(acc.status.toUpperCase());
                return accSlug === targetSlug && isActive;
              });
              const isConnected = !!matchingAcc;
              const accountDetail = matchingAcc?.email || matchingAcc?.alias;
              return (
                <div
                  key={platform.id}
                  className="flex flex-col justify-between rounded-lg border border-zinc-800/80 bg-zinc-950/50 p-3"
                >
                  <div>
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-medium text-zinc-200">{platform.name}</span>
                      {isConnected ? (
                        <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-400">
                          {ui("Connected")}</span>
                      ) : (
                        <span className="rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-500">
                          {ui("Disconnected")}</span>
                      )}
                    </div>
                    <p className="mt-1 text-[11px] text-zinc-400">{platform.desc}</p>
                    {(isConnected || editingEmailApp === platform.id) && (
                      <div className="mt-2 pt-2 border-t border-zinc-800/50">
                        {editingEmailApp === platform.id ? (
                          <div className="space-y-1.5 rounded bg-zinc-900/80 p-2 border border-zinc-700/60">
                            <div>
                              <label className="text-[9px] text-zinc-400 font-medium">{ui("Email или Username:")}</label>
                              <input
                                type="text"
                                value={emailInput}
                                onChange={(e) => setEmailInput(e.target.value)}
                                placeholder="your.email@gmail.com"
                                className="w-full rounded border border-zinc-700 bg-zinc-950 px-2 py-0.5 font-mono text-[11px] text-zinc-100"
                                autoFocus
                              />
                            </div>
                            <div className="flex items-center justify-end gap-1.5 pt-0.5">
                              <button
                                type="button"
                                onClick={() => setEditingEmailApp(null)}
                                className="rounded border border-zinc-700 px-2 py-0.5 text-[10px] text-zinc-400"
                              >
                                {ui("Отмена")}</button>
                              <button
                                type="button"
                                onClick={() => void handleSaveAccountEmail(platform.id)}
                                disabled={savingEmail}
                                className="rounded bg-sky-500 px-2.5 py-0.5 text-[10px] font-semibold text-zinc-950"
                              >
                                {savingEmail ? "..." : ui("Сохранить")}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="flex items-center justify-between gap-1 text-[11px]">
                            <span className="truncate font-mono text-emerald-400 font-medium">
                              {accountDetail ? `📧 ${accountDetail}` : ui("Email не указан")}
                            </span>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingEmailApp(platform.id);
                                setEmailInput(matchingAcc?.email || "");
                                setAccountIdInput(matchingAcc?.id || "");
                              }}
                              className="text-[10px] text-sky-400 hover:underline"
                            >
                              {ui("Изменить")}</button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                  <div className="mt-3 pt-2 border-t border-zinc-800/60 space-y-1.5">
                    <button
                      onClick={() => void handleConnectPlatform(platform.id)}
                      disabled={!composioConfigured || !composioValid || connectingApp === platform.id}
                      className="inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:opacity-40"
                    >
                      <span>{connectingApp === platform.id ? ui("Connecting...") : isConnected ? ui("Reconnect") : ui("Connect")}</span>
                      <ExternalLink className="h-3 w-3" />
                    </button>
                    {isConnected && (
                      <button
                        type="button"
                        onClick={() => void handleConfirmPlatform(platform.id, false)}
                        className="inline-flex w-full items-center justify-center gap-1 text-[10px] text-zinc-600 hover:text-rose-400 transition"
                      >
                        <span>{ui("Отключить")}</span>
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* TAB 3: MCP HUB & STDIO BRIDGE */}
      {activeTab === "mcp" && (
        <div className="space-y-6">
          {/* Stdio MCP Bridge for Cursor, VS Code & Claude Desktop */}
          <section className="space-y-4 rounded-xl border border-emerald-900/30 bg-zinc-900/60 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <Code2 className="h-4 w-4 text-emerald-400" />
                <span>{ui("Connect Jarvis OS to Cursor, VS Code & Claude Desktop (Stdio MCP)")}</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-400">
                  <CheckCircle2 className="h-3 w-3" /> {ui("Tools Live")}</span>
              </div>
            </div>

            <p className="text-xs text-zinc-400">
              Export all Jarvis OS tools directly into Cursor, VS Code (Cline/Roo-Code) or Claude Desktop using the lightweight stdio bridge.
            </p>

            {mcpConfig && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setConfigTarget("cursor")}
                      className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                        configTarget === "cursor"
                          ? "bg-zinc-800 text-amber-300 border border-zinc-700"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      Cursor (.cursor/mcp.json)
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfigTarget("claude")}
                      className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                        configTarget === "claude"
                          ? "bg-zinc-800 text-amber-300 border border-zinc-700"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      Claude Desktop (claude_desktop_config.json)
                    </button>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      const snippet = JSON.stringify(
                        configTarget === "cursor" ? mcpConfig.cursor_config : mcpConfig.claude_desktop_config,
                        null,
                        2
                      );
                      void navigator.clipboard.writeText(snippet);
                      setCopiedConfig(true);
                      setTimeout(() => setCopiedConfig(false), 2000);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1 text-xs font-medium text-zinc-200 transition hover:bg-zinc-700 hover:text-white"
                  >
                    {copiedConfig ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
                        <span className="text-emerald-400">{ui("Copied!")}</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        <span>{ui("Copy Config")}</span>
                      </>
                    )}
                  </button>
                </div>

                <pre className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-950 p-3.5 font-mono text-[11px] leading-relaxed text-zinc-300">
                  {JSON.stringify(
                    configTarget === "cursor" ? mcpConfig.cursor_config : mcpConfig.claude_desktop_config,
                    null,
                    2
                  )}
                </pre>
              </div>
            )}
          </section>

          {/* Recommended MCP Catalog Presets */}
          {catalog.length > 0 && (
            <section className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                  <Sparkles className="h-4 w-4 text-amber-400" />
                  <span>{ui("Recommended MCP Presets (")}{catalog.length})</span>
                </div>
                <span className="text-xs text-zinc-500">{ui("Click any preset to prefill form")}</span>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {catalog.map((cat) => {
                  const isAlreadyConnected = connections.some((c) => c.id === cat.id);
                  return (
                    <div
                      key={cat.id}
                      onClick={() => handleSelectPreset(cat)}
                      className={`cursor-pointer flex flex-col justify-between rounded-lg border p-3 transition-colors ${
                        connId === cat.id
                          ? "border-amber-500/80 bg-amber-500/10"
                          : "border-zinc-800 bg-zinc-950/40 hover:border-zinc-700 hover:bg-zinc-900/60"
                      }`}
                    >
                      <div>
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="text-xs font-medium text-zinc-200">{cat.name}</span>
                          <div className="flex items-center gap-1">
                            {cat.requires_api_key && (
                              <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[9px] font-medium text-amber-300">
                                {ui("Key")}</span>
                            )}
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[9px] font-mono text-zinc-400">
                              {cat.transport}
                            </span>
                            {isAlreadyConnected && (
                              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9px] font-semibold text-emerald-400">
                                {ui("Active")}</span>
                            )}
                          </div>
                        </div>
                        <p className="mt-1 line-clamp-2 text-[11px] text-zinc-400">{cat.description}</p>
                      </div>
                      <div className="mt-2.5 flex items-center justify-between pt-2 border-t border-zinc-800/50 text-[10px] text-zinc-500">
                        <span>Perm: <span className="text-amber-400/90">{cat.default_perm}</span></span>
                        <span className="text-amber-300 font-medium">{ui("Click to Fill")}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* Add external MCP connection */}
          <form onSubmit={handleAdd} className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Plug className="h-4 w-4 text-amber-400" />
              <span>{ui("Add External MCP Server")}</span>
            </div>
            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <label className="block text-[11px] text-zinc-400 mb-1">{ui("ID соединения")}</label>
                <input
                  value={connId}
                  onChange={(e) => setConnId(e.target.value.trim().toLowerCase())}
                  placeholder="id (e.g. github, agensi)"
                  required
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-zinc-400 mb-1">{ui("Display Name")}</label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder={ui("Display name")}
                  required
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-zinc-400 mb-1">{ui("Протокол")}</label>
                <select
                  value={transport}
                  onChange={(e) => setTransport(e.target.value as "http" | "stdio")}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
                >
                  <option value="http">HTTP JSON-RPC</option>
                  <option value="stdio">Stdio Subprocess</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-zinc-400 mb-1">{ui("Режим доступа")}</label>
                <select
                  value={perm}
                  onChange={(e) => setPerm(e.target.value as "readonly" | "safe" | "full")}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
                >
                  <option value="readonly">Perm: readonly</option>
                  <option value="safe">Perm: safe</option>
                  <option value="full">Perm: full</option>
                </select>
              </div>
            </div>

            {transport === "http" ? (
              <div className="space-y-3">
                <div>
                  <label className="block text-[11px] text-zinc-400 mb-1">{ui("URL адрес MCP-сервера")}</label>
                  <input
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="https://mcp.agensi.io/mcp or http://127.0.0.1:8080/mcp"
                    required
                    className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
                  />
                </div>
                <div className="grid gap-3 sm:grid-cols-3">
                  <div className="sm:col-span-1">
                    <label className="block text-[11px] text-zinc-400 mb-1">{ui("Header Type")}</label>
                    <select
                      value={headerName}
                      onChange={(e) => setHeaderName(e.target.value)}
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100"
                    >
                      <option value="Authorization">Authorization (Bearer)</option>
                      <option value="x-api-key">x-api-key</option>
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] text-zinc-400 mb-1">{ui("API Key / Token (Fernet-encrypted)")}</label>
                    <input
                      type="password"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder={ui("Enter API key or leave blank...")}
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
                    />
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <input
                    value={command}
                    onChange={(e) => setCommand(e.target.value)}
                    placeholder={ui("Command (e.g. npx)")}
                    required
                    className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
                  />
                  <input
                    value={argsText}
                    onChange={(e) => setArgsText(e.target.value)}
                    placeholder={ui("Space-separated args")}
                    className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100"
                  />
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-amber-400"
              >
                <Plus className="h-3.5 w-3.5" /> {ui("Save Connection")}</button>
              <button
                type="button"
                onClick={() => void handleTestConnection()}
                disabled={isTesting}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${isTesting ? "animate-spin" : ""}`} />
                {isTesting ? ui("Testing...") : ui("Test Connection")}
              </button>
              {connId === "agensi" && (
                <button
                  type="button"
                  onClick={() => void handleConnectAgensi()}
                  disabled={agensiConnecting}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/50 bg-amber-500/15 px-3.5 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/25 transition disabled:opacity-50"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  <span>{agensiConnecting ? ui("Connecting...") : (agensiStatus?.authenticated ? ui("Re-auth Agensi") : ui("Sign in via Agensi OAuth"))}</span>
                </button>
              )}
              {testResult && (
                testResult.success ? (
                  <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-400">
                    <CheckCircle2 className="h-3.5 w-3.5" /> {ui("Verified (")}{testResult.count} {ui("tools discovered)")}</span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-xs text-rose-400 max-w-md truncate" title={testResult.error}>
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" /> {testResult.error}
                  </span>
                )
              )}
            </div>

            {connId === "agensi" && (
              <div className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-amber-400" />
                    <span className="text-xs font-semibold text-amber-200">{ui("Авторизация Agensi (OAuth 2.0 PKCE)")}</span>
                  </div>
                  {agensiStatus?.authenticated ? (
                    <div className="flex items-center gap-2">
                      <span className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] font-medium text-emerald-400 border border-emerald-500/30">
                        <CheckCircle2 className="h-3 w-3" /> {ui("Авторизован (OAuth активен)")}</span>
                      <button
                        type="button"
                        onClick={() => void handleResetAgensi()}
                        className="rounded border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[11px] text-zinc-400 hover:text-zinc-200"
                      >
                        {ui("Сбросить")}</button>
                    </div>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-300 border border-amber-500/30">
                      <AlertTriangle className="h-3 w-3" /> {ui("Публичный каталог")}</span>
                  )}
                </div>

                <p className="text-[11px] text-zinc-400 leading-relaxed">
                  {ui("Agensi предоставляет бесплатный просмотр каталога (29 инструментов), но для выполнения навыков требует авторизацию в аккаунте Agensi.")}</p>

                <div className="grid gap-2.5 sm:grid-cols-2 pt-1">
                  <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 space-y-2">
                    <p className="text-[11px] font-medium text-zinc-200">{ui("Способ 1. Вход в Agensi")}</p>
                    <button
                      type="button"
                      onClick={() => void handleConnectAgensi()}
                      disabled={agensiConnecting}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/50 bg-amber-500/20 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/30 transition disabled:opacity-50"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      <span>{agensiConnecting ? ui("Подготовка...") : ui("Войти в Agensi (OAuth)")}</span>
                    </button>
                  </div>

                  <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3 space-y-2">
                    <p className="text-[11px] font-medium text-zinc-200">{ui("Способ 2. Подтверждение ссылки / кода")}</p>
                    <div className="flex gap-1.5">
                      <input
                        value={agensiCodeInput}
                        onChange={(e) => setAgensiCodeInput(e.target.value)}
                        placeholder={ui("Вставьте URL с code=... или сам код")}
                        className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-100 placeholder:text-zinc-600 font-mono"
                      />
                      <button
                        type="button"
                        onClick={() => void handleExchangeAgensiCode()}
                        disabled={agensiExchanging || !agensiCodeInput.trim()}
                        className="shrink-0 rounded-md bg-amber-500 px-2.5 py-1 text-xs font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
                      >
                        {agensiExchanging ? ui("Привязка...") : ui("Привязать")}
                      </button>
                    </div>
                  </div>
                </div>

                {agensiMsg && (
                  <div className={`text-xs rounded-md px-3 py-1.5 ${agensiMsg.type === "success" ? "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20" : "bg-rose-500/10 text-rose-400 border border-rose-500/20"}`}>
                    {agensiMsg.text}
                  </div>
                )}
              </div>
            )}
          </form>

          {/* Active Connections */}
          {connections.length > 0 && (
            <section className="space-y-2">
              <h3 className="text-sm font-semibold text-zinc-300">{ui("Connected MCP Servers (")}{connections.length})</h3>
              <div className="grid gap-2 sm:grid-cols-2">
                {connections.map((c) => (
                  <div
                    key={c.id}
                    className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-900/60 p-3.5"
                  >
                    <div>
                      <p className="text-sm font-medium text-zinc-100">
                        {c.name} <span className="font-mono text-xs text-zinc-500">({c.id})</span>
                      </p>
                      <p className="text-xs text-zinc-400">
                        {c.transport} · perm: <span className="text-amber-300">{c.perm}</span>
                      </p>
                    </div>
                    <button
                      onClick={() => void handleDelete(c.id)}
                      className="rounded p-1.5 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Discovered Tools Matrix */}
          <section className="space-y-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-zinc-300">
              <Wrench className="h-4 w-4 text-amber-400" />
              <span>{ui("Active Hub Tools (")}{tools.length})</span>
            </div>
            <div className="overflow-hidden rounded-xl border border-zinc-800">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-zinc-800 bg-zinc-900/80 text-zinc-400">
                  <tr>
                    <th className="px-3 py-2">{ui("Tool")}</th>
                    <th className="px-3 py-2">{ui("Source")}</th>
                    <th className="px-3 py-2">{ui("Requires")}</th>
                    <th className="px-3 py-2">{ui("In")} {previewMode}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/70 bg-zinc-950/60">
                  {tools.map((tool) => (
                    <tr key={tool.name}>
                      <td className="px-3 py-2 font-mono text-zinc-100">{tool.name}</td>
                      <td className="px-3 py-2 text-zinc-400">{tool.source}</td>
                      <td className="px-3 py-2 font-mono text-zinc-300">{tool.required_perm}</td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded-full px-2 py-0.5 font-medium ${
                            tool.allowed_in_mode
                              ? "bg-emerald-500/15 text-emerald-300"
                              : "bg-rose-500/15 text-rose-300"
                          }`}
                        >
                          {tool.allowed_in_mode ? "ALLOW" : "BLOCKED"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Audit Log */}
          <section className="space-y-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-zinc-300">
              <Shield className="h-4 w-4 text-emerald-400" />
              <span>{ui("Recent Audit Log (")}{audit.length})</span>
            </div>
            {audit.length === 0 ? (
              <p className="text-xs text-zinc-500">{ui("No tool calls recorded yet.")}</p>
            ) : (
              <div className="space-y-1 rounded-xl border border-zinc-800 bg-zinc-900/40 p-3 font-mono text-[11px]">
                {audit.map((a, idx) => (
                  <div key={idx} className="flex items-center justify-between gap-2 text-zinc-300">
                    <span>
                      <span className={a.allowed ? "text-emerald-400" : "text-rose-400"}>
                        {a.allowed ? "ALLOW" : "DENY "}
                      </span>{" "}
                      {a.tool} ({a.run_mode}) · {a.brain}
                    </span>
                    <span className="text-zinc-500">{((a.duration_ms ?? 0)).toFixed(0)}ms</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {/* MODAL 1: Connect Account Modal */}
      {connectModalProvider && (() => {
        const isOAuth = connectModalProvider.auth_type === "oauth2";
        const choices = googleChoices(connectModalProvider);
        const missingChoice = needsGoogleConsent(connectModalProvider.id) && !choices.some(c => c.key === googlePreset);
        const callbackUrl = `${window.location.origin}/api/integrations/oauth/callback/${connectModalProvider.id}`;
        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/80 backdrop-blur-sm p-4">
            <div className="max-h-[90vh] overflow-y-auto w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 space-y-4 shadow-xl">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-950">
                    {getProviderIcon(connectModalProvider.id)}
                  </div>
                  <div>
                    <h3 className="text-base font-semibold text-zinc-100">
                      {ui("Подключение")} {connectModalProvider.name}
                    </h3>
                    <p className="text-xs text-zinc-400">Jarvis Integration Engine (Self-Hosted)</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setConnectModalProvider(null)}
                  className="rounded-lg p-1 text-zinc-400 hover:text-white hover:bg-zinc-800 transition"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              {isOAuth ? (
                <>
                  <p className="text-xs text-zinc-300 leading-relaxed">
                    Авторизация выполняется напрямую между Jarvis OS и серверами {connectModalProvider.name} по протоколу OAuth 2.0 PKCE без сторонних облачных посредников.
                  </p>

                  {needsGoogleConsent(connectModalProvider.id) && (
                    <fieldset className="space-y-2 rounded-xl border border-zinc-700 p-3 text-xs text-zinc-200"
                      disabled={connectingProviderId === connectModalProvider.id}>
                      <legend className="px-1 font-medium">{ui("Права при подключении Google")}</legend>
                      {choices.map(choice => (
                        <label key={choice.key} className="flex items-center gap-2">
                          <input type="radio" name="googleAccess" value={choice.key}
                            checked={googlePreset === choice.key} onChange={() => setGooglePreset(choice.key)} />
                          {ui(choice.label)}
                        </label>
                      ))}
                      {missingChoice ? (
                        <p role="alert" className="text-rose-300">{ui("Обновите сервер Jarvis для выбора прав Google.")}</p>
                      ) : (
                        <p className="text-zinc-400">
                          {ui("При повторном входе выберите права заново. Адрес почты нужен для выбора аккаунта.")}
                          {connectModalProvider.id === "gmail" && googlePreset !== "read" &&
                            " " + ui("Перед отправкой каждого письма Jarvis запросит подтверждение.")}
                        </p>
                      )}
                    </fieldset>
                  )}

                  {/* OAuth Keys Status & Configuration */}
                  {providerConfig?.is_ready && !showKeysConfig ? (
                    <div className="flex items-center justify-between rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-300">
                      <span className="flex items-center gap-1.5">
                        <CheckCircle2 className="h-4 w-4" />
                        OAuth Client ID настроен ({providerConfig.group})
                      </span>
                      <button
                        type="button"
                        onClick={() => setShowKeysConfig(true)}
                        className="text-[11px] font-medium text-amber-400 hover:underline"
                      >
                        {ui("Изменить ключи")}</button>
                    </div>
                  ) : (
                    <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3.5 space-y-3">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <Key className="h-4 w-4 text-amber-400" />
                          <span className="text-xs font-semibold text-amber-200">
                            {ui("Настройка OAuth ключей (")}{connectModalProvider.name})
                          </span>
                        </div>
                        {providerConfig?.is_ready && (
                          <button
                            type="button"
                            onClick={() => setShowKeysConfig(false)}
                            className="text-[11px] text-zinc-400 hover:text-white"
                          >
                            {ui("Скрыть")}</button>
                        )}
                      </div>

                      {/* Callback redirect URI with copy button */}
                      <div className="space-y-1">
                        <label className="block text-[10px] text-zinc-400">
                          {ui("Разрешенный URI перенаправления (Redirect URI):")}</label>
                        <div className="flex items-center gap-1.5">
                          <code className="flex-1 rounded border border-zinc-800 bg-zinc-950 px-2 py-1 font-mono text-[11px] text-zinc-300 truncate">
                            {callbackUrl}
                          </code>
                          <button
                            type="button"
                            onClick={() => {
                              void navigator.clipboard.writeText(callbackUrl);
                              setCopiedCallback(true);
                              setTimeout(() => setCopiedCallback(false), 2000);
                            }}
                            className="inline-flex items-center gap-1 rounded border border-zinc-700 bg-zinc-800 px-2.5 py-1 text-[11px] text-zinc-200 hover:bg-zinc-700 shrink-0"
                            title={ui("Скопировать Redirect URI")}
                          >
                            {copiedCallback ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                            <span>{copiedCallback ? ui("Скопировано!") : ui("Копировать")}</span>
                          </button>
                        </div>
                        <p className="text-[10px] text-zinc-500">
                          {ui("Добавьте этот адрес в Google Cloud Console в раздел «Разрешенные URI перенаправления».")}</p>
                      </div>

                      {/* Client ID & Secret Inputs */}
                      <div className="space-y-2 pt-1">
                        <div>
                          <label className="block text-[10px] text-zinc-300 mb-0.5">Client ID:</label>
                          <input
                            type="text"
                            value={clientIdInput}
                            onChange={(e) => setClientIdInput(e.target.value)}
                            placeholder={ui("например: 761526501158-...apps.googleusercontent.com")}
                            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs font-mono text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                          />
                        </div>
                        <div>
                          <label className="block text-[10px] text-zinc-300 mb-0.5">
                            Client Secret {providerConfig?.has_secret ? ui("(сохранен, введите для обновления)") : ""}:
                          </label>
                          <input
                            type="password"
                            value={clientSecretInput}
                            onChange={(e) => setClientSecretInput(e.target.value)}
                            placeholder={providerConfig?.has_secret ? "••••••••••••••••" : ui("Введите Client Secret")}
                            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs font-mono text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                          />
                        </div>
                        {(connectModalProvider.id === "instagram" || connectModalProvider.id === "facebook") && (
                          <div>
                            <label className="block text-[10px] text-zinc-300 mb-0.5">
                              Configuration ID (config_id из Meta Unified Login, опционально):
                            </label>
                            <input
                              type="text"
                              value={configIdInput}
                              onChange={(e) => setConfigIdInput(e.target.value)}
                              placeholder={ui("например: 1467422418894430 или вставьте URL входа целиком")}
                              className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs font-mono text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                            />
                          </div>
                        )}
                        <div className="flex items-center justify-between pt-1">
                          {keysSavedMsg ? (
                            <span className="text-[11px] text-emerald-400 font-medium">{keysSavedMsg}</span>
                          ) : <span />}
                          <button
                            type="button"
                            onClick={() => void handleSaveProviderKeys(connectModalProvider.id)}
                            disabled={savingKeys || !clientIdInput.trim()}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/20 px-3 py-1 text-xs font-medium text-amber-300 hover:bg-amber-500/30 transition disabled:opacity-40"
                          >
                            <Key className="h-3 w-3" />
                            <span>{savingKeys ? ui("Сохранение...") : ui("Сохранить ключи")}</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="space-y-3">
                  <p className="text-xs text-zinc-300 leading-relaxed">
                    {connectModalProvider.id === "telegram"
                      ? ui("Укажите токен Telegram-бота (его можно создать или скопировать у @BotFather в Telegram). Токен шифруется через Fernet AES и хранится локально на вашем сервере.")
                      : `Укажите API-ключ или токен доступа для ${connectModalProvider.name}. Ключ шифруется и хранится локально в Jarvis OS.`}
                  </p>

                  {connectModalProvider.id === "telegram" && providerConfig?.has_existing_token && (
                    <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-300 flex items-center gap-2">
                      <CheckCircle2 className="h-4 w-4 shrink-0" />
                      <span>В Jarvis OS уже сохранен токен бота (из вкладки «Telegram и Голос»). Можете оставить поле ниже пустым, чтобы подключить его автоматически, или ввести новый токен.</span>
                    </div>
                  )}

                  <div className="rounded-xl border border-zinc-800 bg-zinc-950 p-3 space-y-2">
                    <label className="block text-xs font-medium text-zinc-300">
                      {connectModalProvider.id === "telegram" ? ui("Telegram Bot Token:") : ui("API Key / Токен доступа:")}
                    </label>
                    <input
                      type="password"
                      value={apiKeyInput}
                      onChange={(e) => setApiKeyInput(e.target.value)}
                      placeholder={
                        connectModalProvider.id === "telegram"
                          ? (providerConfig?.has_existing_token ? ui("Оставьте пустым для использования сохраненного токена") : "например: 7123456789:AAH...")
                          : ui("Введите API-ключ или Bearer токен...")
                      }
                      className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                    />
                    {connectModalProvider.id === "bepaid" && (
                      <div className="space-y-2">
                        <p className="text-xs text-amber-300">{ui("Только тестовые ссылки. В поле API Key укажите Secret Key магазина.")}</p>
                        <label className="block text-xs text-zinc-300">
                          Shop ID bePaid
                          <input className="block w-full rounded bg-zinc-900 p-2" inputMode="numeric" value={bepaidShop}
                            onChange={(e) => setBepaidShop(e.target.value)} />
                        </label>
                        <label className="block text-xs text-zinc-300">
                          {ui("Публичный RSA-ключ bePaid")}<textarea className="block w-full rounded bg-zinc-900 p-2 font-mono" rows={4}
                            value={bepaidPublicKey} onChange={(e) => setBepaidPublicKey(e.target.value)} />
                        </label>
                        <label className="block text-xs text-zinc-300">
                          {ui("Код услуги ЕРИП (для оплаты через ЕРИП)")}<input className="block w-full rounded bg-zinc-900 p-2" inputMode="numeric" value={bepaidErip}
                            onChange={(e) => setBepaidErip(e.target.value)} />
                        </label>
                      </div>
                    )}
                    {connectModalProvider.id === "whatsapp" && (
                      <div className="pt-1">
                        <label className="block text-xs font-medium text-zinc-300 mb-1">
                          Phone Number ID (из Meta WhatsApp API Setup):
                        </label>
                        <input
                          type="text"
                          value={phoneNumberIdInput}
                          onChange={(e) => setPhoneNumberIdInput(e.target.value)}
                          placeholder={ui("например: 109876543210987")}
                          className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                        />
                      </div>
                    )}
                  </div>

                  {apiKeyError && (
                    <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                      {apiKeyError}
                    </div>
                  )}
                </div>
              )}

              <div className="rounded-xl border border-zinc-800 bg-zinc-950 p-3 space-y-2">
                <label className="block text-xs font-medium text-zinc-300">
                  {ui("Название / Метка аккаунта (для удобства):")}</label>
                <input
                  type="text"
                  value={accountLabelInput}
                  onChange={(e) => setAccountLabelInput(e.target.value)}
                  placeholder={ui("например: Рабочий Gmail или Личный Slack")}
                  className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
                />
                <p className="text-[10px] text-zinc-500">
                  {ui("Вы можете подключить несколько аккаунтов одного провайдера (например, рабочий и личный).")}</p>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setConnectModalProvider(null)}
                  className="rounded-lg border border-zinc-700 bg-zinc-850 px-3.5 py-1.5 text-xs text-zinc-300 hover:text-white transition"
                >
                  {ui("Отмена")}</button>
                {isOAuth ? (
                  <button
                    type="button"
                    onClick={() => void handleInitiateConnect(connectModalProvider, accountLabelInput)}
                    disabled={missingChoice || connectingProviderId === connectModalProvider.id || (!providerConfig?.is_ready && !clientIdInput.trim())}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-4 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 transition disabled:opacity-50"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    <span>{connectingProviderId === connectModalProvider.id ? ui("Открытие...") : ui("Перейти к авторизации OAuth")}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => void handleConnectApiKey(connectModalProvider, accountLabelInput)}
                    disabled={
                      connectingProviderId === connectModalProvider.id ||
                      (!apiKeyInput.trim() && !(connectModalProvider.id === "telegram" && providerConfig?.has_existing_token))
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-4 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 transition disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    <span>{connectingProviderId === connectModalProvider.id ? ui("Проверка...") : ui("Проверить и подключить")}</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        );
      })()}

      {/* MODAL 2: Execution Record Detail */}
      {selectedExecution && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/80 backdrop-blur-sm p-4">
          <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 space-y-4 shadow-xl">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-zinc-100 flex items-center gap-2">
                  <span>{ui("Вызов:")} {selectedExecution.action_id}</span>
                  {getRiskBadge(selectedExecution.risk_level)}
                </h3>
                <p className="text-[11px] text-zinc-500 font-mono">ID: {selectedExecution.id}</p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedExecution(null)}
                className="rounded-lg p-1 text-zinc-400 hover:text-white hover:bg-zinc-800 transition"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2 text-zinc-300">
                <div>
                  <span className="text-zinc-500 text-[10px] block">{ui("Статус:")}</span>
                  <span className="font-semibold uppercase">{selectedExecution.status}</span>
                </div>
                <div>
                  <span className="text-zinc-500 text-[10px] block">{ui("Время выполнения:")}</span>
                  <span>{(selectedExecution.duration_ms ?? 0).toFixed(1)} мс</span>
                </div>
                <div>
                  <span className="text-zinc-500 text-[10px] block">{ui("Сессия:")}</span>
                  <span className="font-mono text-[11px] truncate">{selectedExecution.session_id}</span>
                </div>
                <div>
                  <span className="text-zinc-500 text-[10px] block">Second Brain:</span>
                  <span>{selectedExecution.brain}</span>
                </div>
              </div>

              <div>
                <span className="text-zinc-500 text-[10px] block mb-1">{ui("Очищенные аргументы (Safe Summary):")}</span>
                <pre className="max-h-36 overflow-auto rounded-lg border border-zinc-800 bg-zinc-950 p-2 font-mono text-[10px] text-zinc-200">
                  {JSON.stringify(selectedExecution.arguments_summary, null, 2)}
                </pre>
              </div>

              {selectedExecution.error ? (
                <div>
                  <span className="text-rose-400 text-[10px] block mb-1">{ui("Ошибка / Причина отказа:")}</span>
                  <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-[11px] text-rose-300">
                    {selectedExecution.error}
                  </div>
                </div>
              ) : (
                <div>
                  <span className="text-zinc-500 text-[10px] block mb-1">{ui("Результат:")}</span>
                  <pre className="max-h-36 overflow-auto rounded-lg border border-zinc-800 bg-zinc-950 p-2 font-mono text-[10px] text-zinc-200">
                    {JSON.stringify(selectedExecution.result_summary, null, 2)}
                  </pre>
                </div>
              )}
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="button"
                onClick={() => setSelectedExecution(null)}
                className="rounded-lg bg-zinc-800 px-4 py-1.5 text-xs text-zinc-200 hover:bg-zinc-700 transition"
              >
                {ui("Закрыть")}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}