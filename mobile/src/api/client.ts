import { noteFeedQuery } from "../utils/noteFeedFilters";
import type { MediaCommandResult, MediaDevice, MediaPreferences, SharedMediaService } from "../utils/mediaCommands";
import type { AppLanguage } from "../utils/appLanguage";
import { Platform } from "react-native";
import type {
  AuthCredentialsPayload,
  AuthLoginResponse,
  AuthStatusResponse,
  BrainGraphResponse,
  BrainSearchHit,
  BrainsResponse,
  FileUploadResult,
  KanbanTask,
  MessageItem,
  MobileNoteCollection,
  MobileNotesPage,
  PersonalNoteFilters,
  ProvidersResponse,
  ReminderItem,
  RunMode,
  SessionItem,
  SystemStatus,
  VoiceLiveStatus,
} from "../types/api";

export function isLocalHostUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return ["http:", "https:"].includes(parsed.protocol) &&
      !parsed.username && !parsed.password &&
      ["localhost", "127.0.0.1", "10.0.2.2"].includes(parsed.hostname);
  } catch {
    return false;
  }
}

export function isCleartextRemoteUrl(url: string): boolean {
  const clean = url.trim().toLowerCase();
  return clean.startsWith("http://") && !isLocalHostUrl(clean);
}

export function normalizeBaseUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  // Default loopback/emulator hosts to http, everything else to https
  if (/^(localhost|127\.0\.0\.1|10\.0\.2\.2)(:\d+)?$/i.test(trimmed)) {
    return `http://${trimmed}`;
  }
  return `https://${trimmed}`;
}

export class JarvisApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export class JarvisApiClient {
  private baseUrl: string;
  private token: string;
  private onUnauthorized?: () => void;

  constructor(baseUrl: string, token = "", onUnauthorized?: () => void) {
    this.baseUrl = normalizeBaseUrl(baseUrl);
    this.token = token;
    this.onUnauthorized = onUnauthorized;
  }

  setOnUnauthorized(cb?: () => void): void {
    this.onUnauthorized = cb;
  }

  getBaseUrl(): string {
    return this.baseUrl;
  }

  getToken(): string {
    return this.token;
  }

  setCredentials(baseUrl: string, token: string): void {
    this.baseUrl = normalizeBaseUrl(baseUrl);
    this.token = token;
  }

  buildWsUrl(path: string, params?: Record<string, string>): string {
    const wsBase = this.baseUrl.replace(/^http:\/\//i, "ws://").replace(/^https:\/\//i, "wss://");
    const qsEntries = Object.entries(params ?? {}).filter(([k, v]) => k.toLowerCase() !== "token" && Boolean(v));
    const qs = qsEntries.map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");
    return `${wsBase}${path}${qs ? `?${qs}` : ""}`;
  }

  openSocket(path: string, params?: Record<string, string>): WebSocket {
    const url = this.buildWsUrl(path, params);
    // Browsers use the server's session cookie; React Native accepts handshake headers.
    if (Platform.OS === "web") return new WebSocket(url);
    const NativeWebSocket = WebSocket as unknown as new (
      uri: string, protocols: string[], options: { headers: Record<string, string> },
    ) => WebSocket;
    return new NativeWebSocket(url, [], { headers: this.authHeaders() });
  }

  resolveAssetUrl(relativePath: string): string {
    if (/^https?:\/\//i.test(relativePath)) return relativePath;
    const prefix = relativePath.startsWith("/") ? "" : "/";
    return `${this.baseUrl}${prefix}${relativePath}`;
  }

  authHeaders(extra?: Record<string, string>): Record<string, string> {
    const hdrs: Record<string, string> = { ...(extra ?? {}) };
    if (this.token) hdrs.Authorization = `Bearer ${this.token}`;
    return hdrs;
  }

  private async requestJson<T>(path: string, init?: RequestInit, timeoutMs = 15000): Promise<T> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const headers = this.authHeaders({
        "Content-Type": "application/json",
        ...((init?.headers as Record<string, string>) ?? {}),
      });
      const res = await fetch(`${this.baseUrl}${path}`, {
        ...init,
        headers,
        signal: init?.signal ?? controller.signal,
      });
      if (!res.ok) {
        let msg = `HTTP ${res.status}`;
        try {
          const txt = await res.text();
          if (txt) {
            try {
              const parsed = JSON.parse(txt);
              msg = parsed.detail || parsed.message || txt;
            } catch {
              msg = txt;
            }
          }
        } catch {}
        if (res.status === 401 && this.onUnauthorized) {
          this.onUnauthorized();
        }
        throw new JarvisApiError(res.status, msg);
      }
      return (await res.json()) as T;
    } finally {
      clearTimeout(timer);
    }
  }

  // ---- Auth & System ----
  health = () => this.requestJson<{ status: string; version: string }>("/api/health");
  getAuthStatus = () => this.requestJson<AuthStatusResponse>("/api/auth/status");

  login = (payload: AuthCredentialsPayload) =>
    this.requestJson<AuthLoginResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    });

  setupAdmin = (payload: AuthCredentialsPayload) =>
    this.requestJson<AuthLoginResponse>("/api/auth/setup", {
      method: "POST",
      body: JSON.stringify(payload),
    });

  logout = () => this.requestJson<{ ok: boolean }>("/api/auth/logout", { method: "POST" });

  getSystemStatus = () => this.requestJson<SystemStatus>("/api/system/status");
  getProviders = () => this.requestJson<ProvidersResponse>("/api/models/providers");
  getSettings = () => this.requestJson<Record<string, unknown>>("/api/settings");
  patchSettings = (updates: Record<string, unknown>) =>
    this.requestJson<Record<string, unknown>>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ updates }),
    });

  // ---- Brains & Vault ----
  listBrains = () => this.requestJson<BrainsResponse>("/api/brains");
  createBrain = (name: string, activate = true) =>
    this.requestJson<{ name: string; active: boolean }>("/api/brains", {
      method: "POST",
      body: JSON.stringify({ name, activate }),
    });

  searchBrain = (query: string, brain?: string, limit = 20) => {
    const params = new URLSearchParams({ query, limit: String(limit) });
    if (brain) params.set("brain", brain);
    return this.requestJson<{ brain: string; hits: BrainSearchHit[]; total: number }>(
      `/api/brains/search?${params.toString()}`
    );
  };

  listPersonalNotes = (brain: string, filters: PersonalNoteFilters, offset = 0) =>
    this.requestJson<MobileNotesPage>(`/api/brain/notes?${noteFeedQuery(brain, filters, offset)}`, { cache: "no-store" });

  listNoteCollections = (brain: string) =>
    this.requestJson<{ brain: string; collections: MobileNoteCollection[] }>(
      `/api/brain/notes/collections?brain=${encodeURIComponent(brain)}`, { cache: "no-store" },
    );

  getBrainGraph = (brain?: string) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<BrainGraphResponse>(`/api/brain/graph${qs}`);
  };

  updatePersonalNoteStatus = (path: string, brain: string, status: PersonalNoteFilters["view"], expectedSha256: string) =>
    this.requestJson<{ ok: boolean }>(`/api/brain/notes/status?brain=${encodeURIComponent(brain)}`, {
      method: "PATCH",
      body: JSON.stringify({ path, status, expected_sha256: expectedSha256 }),
    });

  readBrainFile = (path: string, brain?: string) => {
    const params = new URLSearchParams({ path });
    if (brain) params.set("brain", brain);
    return this.requestJson<{ brain: string; path: string; content: string; sha256?: string; can_delete?: boolean; note_status?: PersonalNoteFilters["view"] | null }>(
      `/api/brain/file?${params.toString()}`, { cache: "no-store" }
    );
  };

  writeBrainFile = (path: string, content: string, brain?: string, expectedSha256?: string, expectedMissing?: boolean) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<{ ok: boolean; path: string; sha256?: string; mtime?: number }>(
      `/api/brain/file${qs}`,
      {
        method: "PUT",
        body: JSON.stringify({ path, content, expected_sha256: expectedSha256, expected_missing: expectedMissing }),
      }
    );
  };

  createBrainNote = (title: string, content: string, brain: string) =>
    this.requestJson<{ ok: boolean; brain: string; path: string }>(
      `/api/brain/notes?brain=${encodeURIComponent(brain)}`,
      { method: "POST", body: JSON.stringify({ title, content }) },
    );

  deleteBrainNote = (path: string, brain: string, expectedSha256: string) => {
    const params = new URLSearchParams({ path, brain, expected_sha256: expectedSha256 });
    return this.requestJson<{ ok: boolean }>(`/api/brain/file?${params.toString()}`, { method: "DELETE" });
  };

  getBrainManifest = (brain?: string) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<{ brain: string; files: import("../types/api").BrainManifestItem[]; truncated?: boolean; write_create_only?: boolean }>(
      `/api/brain/manifest${qs}`
    );
  };

  // ---- Sessions & Chat ----
  listSessions = (brain?: string, limit = 50) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (brain) params.set("brain", brain);
    return this.requestJson<{ sessions: SessionItem[] }>(`/api/sessions?${params.toString()}`);
  };

  searchSessions = (q: string, brain?: string) => {
    const params = new URLSearchParams({ q });
    if (brain) params.set("brain", brain);
    return this.requestJson<{ hits: Array<{ session_id: string; session_title: string; snippet: string }> }>(
      `/api/sessions/search?${params.toString()}`
    );
  };

  createSession = (payload: {
    brain?: string;
    title?: string;
    channel?: string;
    pinned_provider?: string;
    pinned_model?: string;
  }) =>
    this.requestJson<SessionItem>("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ channel: "mobile", ...payload }),
    });

  getSession = (sessionId: string) =>
    this.requestJson<{ session: SessionItem; messages: MessageItem[] }>(`/api/sessions/${sessionId}`);

  updateSession = (sessionId: string, payload: { title?: string; pinned_provider?: string; pinned_model?: string }) =>
    this.requestJson<SessionItem>(`/api/sessions/${sessionId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });

  deleteSession = (sessionId: string) =>
    this.requestJson<{ ok: boolean }>(`/api/sessions/${sessionId}`, { method: "DELETE" });

  sendChat = (payload: {
    session_id?: string;
    content: string;
    provider?: string;
    model?: string;
    mode?: RunMode;
    public_text_only?: boolean;
  }) =>
    this.requestJson<{ ok: boolean; session_id: string }>("/api/chat/send", {
      method: "POST",
      body: JSON.stringify(payload),
    });

  stopChat = (sessionId: string) =>
    this.requestJson<{ ok: boolean; stopped: boolean }>(`/api/chat/stop/${sessionId}`, { method: "POST" });

  listPendingApprovals = (sessionId?: string) => {
    const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
    return this.requestJson<{ ok: boolean; pending: import("../types/api").PendingApprovalItem[] }>(
      `/api/hub/approvals/pending${qs}`
    );
  };

  listApprovalHistory = (sessionId?: string, limit = 50) => {
    const params = new URLSearchParams();
    if (sessionId) params.set("session_id", sessionId);
    params.set("limit", String(limit));
    return this.requestJson<{ ok: boolean; history: import("../types/api").PendingApprovalItem[] }>(
      `/api/hub/approvals/history?${params.toString()}`
    );
  };

  resolveApproval = (approvalId: string, decision: "approve" | "deny") =>
    this.requestJson<{ ok: boolean; approval: import("../types/api").PendingApprovalItem }>(
      `/api/hub/approvals/${encodeURIComponent(approvalId)}/resolve`,
      {
        method: "POST",
        body: JSON.stringify({ decision }),
      }
    );

  cancelApproval = (approvalId: string) =>
    this.requestJson<{ ok: boolean; approval: import("../types/api").PendingApprovalItem }>(
      `/api/hub/approvals/${encodeURIComponent(approvalId)}/cancel`,
      { method: "POST" }
    );

  uploadBase64 = (payload: {
    filename: string;
    content_base64: string;
    content_type?: string;
    brain?: string;
  }) =>
    this.requestJson<FileUploadResult>("/api/chat/upload-base64", {
      method: "POST",
      body: JSON.stringify(payload),
    });

  // ---- Voice ----
  getVoiceLiveStatus = () => this.requestJson<VoiceLiveStatus>("/api/voice/live/status");

  runMediaCommand = (text: string, language: AppLanguage) =>
    this.requestJson<MediaCommandResult>("/api/media/command", { method: "POST", body: JSON.stringify({ text, language }) });

  getMediaPreferences = () => this.requestJson<MediaPreferences>("/api/media/preferences");

  updateMediaPreferences = (settings: Partial<MediaPreferences>) =>
    this.requestJson<MediaPreferences>("/api/media/preferences", { method: "PATCH", body: JSON.stringify(settings) });

  getMediaDevices = (service: SharedMediaService) =>
    this.requestJson<{ devices: MediaDevice[] }>(`/api/media/${encodeURIComponent(service)}/devices`);

  requestSpotifySearch = (query: string) =>
    this.requestJson<unknown>("/api/integrations/media/spotify/search", {
      method: "POST",
      body: JSON.stringify({ query }),
    });

  requestYoutubeSearch = (payload: {
    arguments: { query: string; max_results: number };
    brain?: string;
    session_id?: string;
  }) => this.requestJson<unknown>("/api/integrations/tools/execute", {
    method: "POST",
    body: JSON.stringify({ ...payload, action_id: "youtube_search_videos" }),
  });

  voiceTurn = (payload: { transcript: string; brain?: string; session_id?: string; language?: AppLanguage; voice_model?: "luna" }) =>
    this.requestJson<{ reply: string; provider?: string; model?: string }>("/api/voice/turn", {
      method: "POST",
      body: JSON.stringify(payload),
    }, payload.voice_model === "luna" ? 60000 : undefined);

  synthesizeTtsBytes = async (
    text: string,
    voice?: string,
    language: AppLanguage = "ru",
  ): Promise<{ bytes?: Uint8Array; fallback?: string; spoken_text?: string }> => {
    const res = await fetch(`${this.baseUrl}/api/voice/tts`, {
      method: "POST",
      headers: this.authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ text, voice, language }),
    });
    if (!res.ok) {
      throw new JarvisApiError(res.status, `TTS HTTP ${res.status}`);
    }
    const ct = (res.headers.get("content-type") || "").toLowerCase();
    if (ct.includes("audio/")) {
      const buf = await res.arrayBuffer();
      return { bytes: new Uint8Array(buf) };
    }
    return (await res.json()) as { fallback?: string; spoken_text?: string };
  };

  transcribeAudioFile = async (uri: string, filename = "voice.m4a", mimeType = "audio/mp4", language: AppLanguage = "ru"): Promise<string> => {
    try {
      const { File } = await import("expo-file-system");
      const file = new File(uri);
      const b64 = await file.base64();
      if (b64) {
        const res64 = await fetch(`${this.baseUrl}/api/voice/stt-base64`, {
          method: "POST",
          headers: this.authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ audio_base64: b64, filename, language }),
        });
        if (res64.ok) {
          const data64 = (await res64.json()) as { text?: string };
          return data64.text || "";
        }
        if (res64.status !== 404 && res64.status !== 405) {
          const txt = await res64.text();
          throw new JarvisApiError(res64.status, txt || `STT HTTP ${res64.status}`);
        }
      }
    } catch (e) {
      if (e instanceof JarvisApiError) throw e;
    }

    if (language !== "ru") {
      throw new Error(language === "pl" ? "Nie udało się przesłać nagrania do Jarvis." : "Could not send the recording to Jarvis.");
    }
    const form = new FormData();
    form.append("file", {
      uri,
      name: filename,
      type: mimeType,
    } as unknown as Blob);
    const res = await fetch(`${this.baseUrl}/api/voice/stt`, {
      method: "POST",
      headers: this.authHeaders(),
      body: form,
    });
    if (!res.ok) {
      const txt = await res.text();
      throw new JarvisApiError(res.status, txt || `STT HTTP ${res.status}`);
    }
    const data = (await res.json()) as { text?: string };
    return data.text || "";
  };

  // ---- Work: Kanban & Reminders ----
  listTasks = (brain?: string) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<{ brain: string; auto_enabled: boolean; tasks: KanbanTask[] }>(
      `/api/work/tasks${qs}`
    );
  };

  createTask = (
    payload: { title: string; description?: string; mode?: RunMode; route?: string },
    brain?: string
  ) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<KanbanTask>(`/api/work/tasks${qs}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  };

  toggleKanbanAuto = (enabled: boolean, brain?: string) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<{ brain: string; auto_enabled: boolean }>(`/api/work/tasks/auto${qs}`, {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
  };

  runTask = (taskId: string) =>
    this.requestJson<KanbanTask>(`/api/work/tasks/${taskId}/run`, { method: "POST" });

  answerTask = (taskId: string, answer: string) =>
    this.requestJson<KanbanTask>(`/api/work/tasks/${taskId}/answer`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    });

  acceptTask = (taskId: string) =>
    this.requestJson<KanbanTask>(`/api/work/tasks/${taskId}/accept`, { method: "POST" });

  cancelTask = (taskId: string) =>
    this.requestJson<KanbanTask>(`/api/work/tasks/${taskId}/cancel`, { method: "POST" });

  listReminders = (brain?: string) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<{ brain: string; reminders: ReminderItem[] }>(`/api/work/reminders${qs}`);
  };

  createReminder = (
    payload: {
      name: string;
      prompt: string;
      cron?: string;
      run_at_ts?: number;
      notify_only?: boolean;
      mode?: RunMode;
    },
    brain?: string
  ) => {
    const qs = brain ? `?brain=${encodeURIComponent(brain)}` : "";
    return this.requestJson<ReminderItem>(`/api/work/reminders${qs}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  };

  runReminder = (reminderId: string) =>
    this.requestJson<{ ok: boolean }>(`/api/work/reminders/${reminderId}/run`, { method: "POST" });

  deleteReminder = (reminderId: string) =>
    this.requestJson<{ ok: boolean }>(`/api/work/reminders/${reminderId}`, { method: "DELETE" });
}
