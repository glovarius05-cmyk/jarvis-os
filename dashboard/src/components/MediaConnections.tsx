import { useCallback, useContext, useEffect, useState } from "react";
import { Activity, ExternalLink, Headphones, KeyRound, Music2, Pause, Play, Radio, RefreshCw, Search, SkipBack, SkipForward, Volume2 } from "lucide-react";
import { api } from "../api/client";
import { UiLocale } from "../i18n/ui";
import { connectionBadge, musicAssistantUrl, playbackTrack } from "./mediaConnectionModel";

const services = ["spotify", "youtube_music", "apple_music", "music_assistant"] as const;
type Service = (typeof services)[number];
type ServiceStatus = { connected: boolean; configured: boolean; redirect_uri?: string; account_id?: string; message?: string; ui_url?: string };
type Preferences = { service: Service; device_id: string; device_name: string };
type Device = { id: string; name: string; type?: string; platform?: string; is_active?: boolean; supports_volume?: boolean; volume_percent?: number };
type Track = { id: string; title: string; artist?: string };
type Operation = "play" | "pause" | "next" | "previous" | "transfer" | "volume";

const name: Record<Service, string> = {
  spotify: "Spotify", youtube_music: "YouTube Music", apple_music: "Apple Music", music_assistant: "Music Assistant",
};
const labels = {
  title: ["Медиа", "Media", "Multimedia"],
  subtitle: ["Музыкальные подключения и управление устройствами.", "Music connections and playback devices.", "Połączenia muzyczne i urządzenia odtwarzające."],
  defaults: ["Настройки по умолчанию", "Default preferences", "Ustawienia domyślne"],
  synchronized: ["Общие настройки этого сервера для веб-версии и Android.", "Shared server preferences for web and Android.", "Wspólne ustawienia serwera dla przeglądarki i Androida."],
  service: ["Сервис", "Service", "Usługa"],
  device: ["Устройство", "Device", "Urządzenie"],
  noDevice: ["Не выбрано", "Not selected", "Nie wybrano"],
  devices: ["Обновить устройства", "Refresh devices", "Odśwież urządzenia"],
  unavailableDevice: ["Сохранённое устройство сейчас недоступно", "Saved device is currently unavailable", "Zapisane urządzenie jest teraz niedostępne"],
  activeDevice: ["активно", "active", "aktywne"],
  loading: ["Проверяем…", "Checking…", "Sprawdzanie…"],
  connected: ["Подключено", "Connected", "Połączono"],
  notConnected: ["Не подключено", "Not connected", "Nie połączono"],
  needsSetup: ["Нужна настройка", "Setup required", "Wymagana konfiguracja"],
  unknown: ["Статус неизвестен", "Status unknown", "Stan nieznany"],
  check: ["Проверить", "Check", "Sprawdź"],
  checkError: ["Не удалось проверить подключение.", "Could not check the connection.", "Nie udało się sprawdzić połączenia."],
  connect: ["Подключить", "Connect", "Połącz"],
  disconnect: ["Отключить", "Disconnect", "Odłącz"],
  settings: ["Настройки авторизации", "Authorization settings", "Ustawienia autoryzacji"],
  save: ["Сохранить", "Save", "Zapisz"],
  saved: ["Сохранено", "Saved", "Zapisano"],
  copy: ["Копировать", "Copy", "Kopiuj"],
  copied: ["Скопировано", "Copied", "Skopiowano"],
  failure: ["Не удалось выполнить действие. Проверьте подключение и доступность устройства.", "The action failed. Check the connection and device availability.", "Nie udało się wykonać działania. Sprawdź połączenie i dostępność urządzenia."],
  reauth: ["Для выбора устройств может потребоваться повторная авторизация Spotify.", "Device selection may require reconnecting Spotify.", "Wybór urządzenia może wymagać ponownej autoryzacji Spotify."],
  none: ["Нет доступных устройств. Откройте приложение сервиса на устройстве и обновите список.", "No devices available. Open the service app on your device and refresh.", "Brak dostępnych urządzeń. Otwórz aplikację usługi na urządzeniu i odśwież listę."],
  spotify: ["Прямое управление через Spotify Connect. Требуется Premium.", "Direct playback via Spotify Connect. Premium required.", "Sterowanie przez Spotify Connect. Wymagany plan Premium."],
  youtube_music: ["Поиск и воспроизведение через источник YouTube Music в Music Assistant.", "Search and play via the YouTube Music source in Music Assistant.", "Wyszukiwanie i odtwarzanie przez źródło YouTube Music w Music Assistant."],
  apple_music: ["Поиск и воспроизведение через источник Apple Music в Music Assistant.", "Search and play via the Apple Music source in Music Assistant.", "Wyszukiwanie i odtwarzanie przez źródło Apple Music w Music Assistant."],
  music_assistant: ["Существующий MCP-коннектор. Музыка, радио и диагностика сервера.", "Existing MCP connector. Music, radio, and server diagnostics.", "Istniejący konektor MCP. Muzyka, radio i diagnostyka serwera."],
  spotifyDashboard: ["Добавьте Redirect URI в Spotify Developer Dashboard.", "Add the redirect URI in Spotify Developer Dashboard.", "Dodaj adres przekierowania w Spotify Developer Dashboard."],
  missingRedirect: ["Redirect URI не настроен на сервере.", "The server has no configured redirect URI.", "Adres przekierowania nie jest skonfigurowany na serwerze."],
  optionalSecret: ["Client Secret (необязательно для OAuth; нужен для каталога)", "Client Secret (optional for OAuth; used for catalog search)", "Client Secret (opcjonalny dla OAuth; używany do wyszukiwania katalogu)"],
  secretSaved: ["Секрет сохранён; пустое поле его не заменяет.", "A secret is saved; leaving the field empty preserves it.", "Sekret jest zapisany; puste pole go nie zastąpi."],
  popup: ["Разрешите всплывающие окна для подключения Spotify.", "Allow pop-ups to connect Spotify.", "Zezwól na wyskakujące okna, aby połączyć Spotify."],
  disconnectSpotify: ["Отключить аккаунт Spotify от Jarvis OS?", "Disconnect Spotify from Jarvis OS?", "Odłączyć konto Spotify od Jarvis OS?"],
  maManage: ["Открыть Music Assistant", "Open Music Assistant", "Otwórz Music Assistant"],
  maConnect: ["Подключить в Music Assistant", "Connect in Music Assistant", "Połącz w Music Assistant"],
  maDisconnect: ["Отключить в Music Assistant", "Disconnect in Music Assistant", "Odłącz w Music Assistant"],
  maLocal: ["Локальная панель на Mac (нужен SSH-туннель).", "Local Mac panel (requires the SSH tunnel).", "Panel lokalny na Macu (wymaga tunelu SSH)."],
  maSetup: ["Настройки подключения MCP", "MCP connection settings", "Ustawienia połączenia MCP"],
  maCredentials: ["Подключайте и отключайте источник в Music Assistant → Настройки → Музыкальные источники. Jarvis не принимает пароли или cookie этих сервисов.", "Connect or disconnect the source under Music Assistant → Settings → Music Sources. Jarvis does not accept these services’ passwords or cookies.", "Podłącz lub odłącz źródło w Music Assistant → Ustawienia → Źródła muzyki. Jarvis nie przyjmuje haseł ani plików cookie tych usług."],
  maHub: ["Для подключения или отключения используйте существующую запись Music Assistant в MCP Hub.", "Use the existing Music Assistant entry in MCP Hub to connect or disconnect it.", "Aby połączyć lub odłączyć, użyj istniejącego wpisu Music Assistant w MCP Hub."],
  docs: ["Инструкция", "Setup guide", "Instrukcja"],
  tracks: ["Треки", "Tracks", "Utwory"],
  radio: ["Радио", "Radio", "Radio"],
  search: ["Поиск", "Search", "Szukaj"],
  searchLabel: ["Название или исполнитель", "Title or artist", "Tytuł lub wykonawca"],
  searchRadio: ["Название станции (необязательно)", "Station name (optional)", "Nazwa stacji (opcjonalna)"],
  noTracks: ["Ничего не найдено.", "No results.", "Brak wyników."],
  spotifySearch: ["Открыть поиск в Spotify", "Open search in Spotify", "Otwórz wyszukiwanie w Spotify"],
  play: ["Включить", "Play", "Odtwórz"],
  pause: ["Пауза", "Pause", "Wstrzymaj"],
  next: ["Следующий", "Next", "Następny"],
  previous: ["Предыдущий", "Previous", "Poprzedni"],
  transfer: ["Передать воспроизведение", "Transfer playback", "Przenieś odtwarzanie"],
  volume: ["Громкость", "Volume", "Głośność"],
  accepted: ["Команда принята сервисом.", "The service accepted the command.", "Usługa przyjęła polecenie."],
} as const;
type Label = keyof typeof labels;
const setupGuide: Partial<Record<Service, string>> = {
  apple_music: "https://www.music-assistant.io/music-providers/apple-music/",
  youtube_music: "https://www.music-assistant.io/music-providers/youtube-music/",
};

const controlClass = "inline-flex items-center justify-center gap-1.5 rounded-lg border border-j-border bg-j-background px-3 py-1.5 text-xs font-medium text-j-text transition hover:border-amber-500/60 disabled:cursor-not-allowed disabled:opacity-40";
const primaryClass = controlClass + " border-amber-500/40 text-amber-300";
const inputClass = "min-w-0 w-full rounded-lg border border-j-border bg-j-background px-2.5 py-1.5 text-sm text-j-text focus:border-amber-500 focus:outline-none";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch("/api/media" + path, {
    ...init,
    credentials: "same-origin",
    headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}) },
  });
  if (!response.ok) throw new Error("Media service request failed");
  return response.json() as Promise<T>;
}

function logo(service: Service) {
  if (service === "spotify") return <svg aria-hidden="true" viewBox="0 0 24 24" className="h-6 w-6"><circle cx="12" cy="12" r="12" fill="#1ED760"/><path d="M5 9c5-1.6 10.2-.8 14.1 1.4M6 12.5c4-1.2 8.8-.4 11.7 1.4M7 16c3.2-1 6.8-.4 9.2 1" fill="none" stroke="#101010" strokeWidth="1.7" strokeLinecap="round"/></svg>;
  if (service === "youtube_music") return <svg aria-hidden="true" viewBox="0 0 24 24" className="h-6 w-6"><circle cx="12" cy="12" r="12" fill="#f03"/><circle cx="12" cy="12" r="7.4" fill="none" stroke="white"/><path d="M10 8.5v7l5.5-3.5z" fill="white"/></svg>;
  if (service === "apple_music") return <div aria-hidden="true" className="grid h-6 w-6 place-items-center rounded-md bg-gradient-to-b from-rose-400 to-rose-600"><Music2 className="h-4 w-4 text-white"/></div>;
  return <svg aria-hidden="true" viewBox="0 0 24 24" className="h-6 w-6"><path d="M12 1 23 11v11H1V11z" fill="#03a9f4"/><path d="M5 19v-6m3 6V9m4 10V6m4 13V9m3 10v-6" stroke="#fff" strokeWidth="1.5" strokeLinecap="round"/></svg>;
}

export function MediaConnections({ openMcp }: { openMcp: () => void }) {
  const language = useContext(UiLocale);
  const t = (key: Label) => labels[key][language === "en" ? 1 : language === "pl" ? 2 : 0];
  const [status, setStatus] = useState<Partial<Record<Service, ServiceStatus>>>({});
  const [loading, setLoading] = useState(true);
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [lists, setLists] = useState<Partial<Record<Service, Device[]>>>({});
  const [busy, setBusy] = useState<Service | "prefs" | null>(null);
  const [message, setMessage] = useState<{ label: Label; error?: true } | null>(null);
  const [settings, setSettings] = useState<Service | null>(null);
  const [keys, setKeys] = useState<{ id: string; secret: string; hasSecret: boolean }>({ id: "", secret: "", hasSecret: false });

  const refresh = useCallback(async (signal?: AbortSignal) => {
    const [connections, shared] = await Promise.allSettled([
      request<Record<Service, ServiceStatus>>("/status", { signal }),
      request<Preferences>("/preferences", { signal }),
    ]);
    if (signal?.aborted) return;
    setLoading(false);
    if (connections.status === "fulfilled") setStatus(connections.value);
    else setMessage({ label: "checkError", error: true });
    if (shared.status === "fulfilled") setPreferences(shared.value);
  }, []);
  useEffect(() => {
    const abort = new AbortController();
    void refresh(abort.signal);
    const update = (event: MessageEvent) => {
      if (event.origin === window.location.origin && event.data?.type === "integration_connected" && event.data?.provider_id === "spotify") void refresh(abort.signal);
    };
    window.addEventListener("message", update);
    return () => { abort.abort(); window.removeEventListener("message", update); };
  }, [refresh]);

  async function run(owner: typeof busy, action: () => Promise<void>) {
    setBusy(owner);
    setMessage(null);
    try { await action(); }
    catch { setMessage({ label: "failure", error: true }); }
    finally { setBusy(null); }
  }
  async function fetchDevices(service: Service) {
    const data = await request<{ devices: Device[] }>(`/${service}/devices`);
    setLists((previous) => ({ ...previous, [service]: data.devices }));
  }
  async function patchPreferences(patch: Partial<Preferences>) {
    setPreferences(await request<Preferences>("/preferences", { method: "PATCH", body: JSON.stringify(patch) }));
    setMessage({ label: "saved" });
  }
  const maUrl = musicAssistantUrl(status.music_assistant?.ui_url, window.location.origin);
  const spotify = status.spotify;
  return (
    <section className="space-y-4" aria-label={t("title")}>
      <div className="rounded-2xl border border-amber-500/25 bg-j-surface p-4 sm:p-5">
        <div className="mb-3 flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-xl border border-amber-500/30 bg-amber-500/10 text-amber-300"><Headphones className="h-5 w-5" /></span>
          <div><h2 className="text-lg font-semibold text-j-text">{t("title")}</h2><p className="text-xs text-j-secondary">{t("subtitle")}</p></div>
        </div>
        {preferences && (
          <div className="space-y-2 rounded-xl border border-j-border bg-j-background p-3">
            <p className="text-sm font-semibold text-j-text">{t("defaults")}</p>
            <p className="text-xs text-j-secondary">{t("synchronized")}</p>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="space-y-1 text-xs text-j-secondary">{t("service")}
                <select aria-label={t("service")} className={inputClass} value={preferences.service} disabled={busy !== null}
                  onChange={(event) => { const service = event.target.value as Service; void run("prefs", () => patchPreferences({ service, device_id: "", device_name: "" })); }}>
                  {services.map((service) => <option key={service} value={service}>{name[service]}</option>)}
                </select>
              </label>
              <label className="space-y-1 text-xs text-j-secondary">{t("device")}
                <select aria-label={t("device")} className={inputClass} value={preferences.device_id} disabled={busy !== null}
                  onChange={(event) => { const id = event.target.value; const device = lists[preferences.service]?.find((candidate) => candidate.id === id); void run("prefs", () => patchPreferences({ device_id: id, device_name: device?.name ?? "" })); }}>
                  <option value="">{t("noDevice")}</option>
                  {preferences.device_id && !lists[preferences.service]?.some(({ id }) => id === preferences.device_id) &&
                    <option value={preferences.device_id}>{preferences.device_name || t("unavailableDevice")}</option>}
                  {lists[preferences.service]?.map((device) => <option key={device.id} value={device.id}>{device.name}</option>)}
                </select>
              </label>
            </div>
            <button type="button" className={controlClass} disabled={busy !== null || !status[preferences.service]?.connected}
              onClick={() => void run("prefs", () => fetchDevices(preferences.service))}><RefreshCw className="h-3.5 w-3.5" />{t("devices")}</button>
          </div>
        )}
      </div>
      {message && <p role={message.error ? "alert" : "status"} className={message.error ? "text-sm text-rose-300" : "text-sm text-emerald-300"}>{t(message.label)}</p>}
      <div className="grid gap-3 lg:grid-cols-2">
        {services.map((service) => {
          const connection = status[service];
          const badge = connectionBadge(connection, loading);
          const isSpotify = service === "spotify";
          return (
            <article key={service} className="min-w-0 space-y-3 rounded-2xl border border-j-border bg-j-surface p-4">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-j-border bg-j-background">{logo(service)}</span>
                <h3 className="min-w-0 flex-1 font-semibold text-j-text">{name[service]}</h3>
                <span className={`rounded-full border px-2.5 py-0.5 text-[11px] ${connection?.connected ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300" : "border-amber-500/25 bg-amber-500/10 text-amber-300"}`}>{t(badge)}</span>
              </div>
              <p className="text-sm text-j-secondary">{t(service)}</p>
              {connection?.message && <p role="status" className="break-words text-xs text-j-secondary">{connection.message}</p>}
              <div className="flex flex-wrap gap-2">
                <button type="button" className={controlClass} disabled={busy !== null} onClick={() => void run(service, async () => {
                  try {
                    const result = await request<ServiceStatus>(`/${service}/check`, { method: "POST" });
                    setStatus((previous) => ({ ...previous, [service]: { ...previous[service], ...result } }));
                  } catch {
                    setStatus((previous) => ({ ...previous, [service]: undefined }));
                    setMessage({ label: "checkError", error: true });
                  }
                })}><Activity className="h-3.5 w-3.5" />{t("check")}</button>
                <button type="button" className={primaryClass} disabled={busy !== null} onClick={() => {
                  setSettings(settings === service ? null : service);
                  if (isSpotify && settings !== service) void run(service, async () => {
                    const config = await api.getProviderConfig("spotify");
                    setKeys({ id: config.client_id, secret: "", hasSecret: config.has_secret });
                  });
                }}><KeyRound className="h-3.5 w-3.5" />{isSpotify && !connection?.connected ? t("connect") : t("settings")}</button>
                {!isSpotify && service !== "music_assistant" && maUrl && (
                  <a className={controlClass} href={maUrl} target="_blank" rel="noreferrer" title={t("maLocal")}>
                    <ExternalLink className="h-3.5 w-3.5" />{t(connection?.connected ? "maDisconnect" : "maConnect")}
                  </a>
                )}
                {isSpotify && connection?.account_id && <button type="button" className={controlClass} disabled={busy !== null}
                  onClick={() => { const accountId = connection.account_id; if (accountId && window.confirm(t("disconnectSpotify"))) void run(service, async () => { await api.disconnectIntegrationAccount(accountId); await refresh(); }); }}>{t("disconnect")}</button>}
              </div>
              {settings === service && (isSpotify ? (
                <div className="space-y-2 rounded-xl border border-amber-500/20 bg-j-background p-3">
                  <p className="text-xs text-j-secondary">{t("reauth")}</p>
                  {spotify?.redirect_uri ? (
                    <>
                      <label className="block space-y-1 text-xs text-j-secondary">Redirect URI
                        <input aria-label="Redirect URI" readOnly value={spotify.redirect_uri} className={inputClass} />
                      </label>
                      <div className="flex flex-wrap items-center gap-2">
                        <button type="button" className={controlClass} onClick={() => void run(service, async () => {
                          await navigator.clipboard.writeText(spotify.redirect_uri ?? "");
                          setMessage({ label: "copied" });
                        })}>{t("copy")}</button>
                        <a href="https://developer.spotify.com/dashboard" target="_blank" rel="noreferrer" className="text-xs text-amber-300 underline">{t("spotifyDashboard")}</a>
                      </div>
                    </>
                  ) : <p className="text-xs text-amber-300">{t("missingRedirect")}</p>}
                  <label className="block space-y-1 text-xs text-j-secondary">Client ID
                    <input className={inputClass} autoComplete="off" value={keys.id} onChange={(event) => setKeys({ ...keys, id: event.target.value })} />
                  </label>
                  <label className="block space-y-1 text-xs text-j-secondary">{t("optionalSecret")}
                    <input type="password" className={inputClass} autoComplete="new-password" value={keys.secret} onChange={(event) => setKeys({ ...keys, secret: event.target.value })} />
                  </label>
                  {keys.hasSecret && <p className="text-xs text-j-secondary">{t("secretSaved")}</p>}
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className={controlClass} disabled={!keys.id.trim() || busy !== null} onClick={() => void run(service, async () => {
                      await api.saveProviderConfig("spotify", { client_id: keys.id.trim(), client_secret: keys.secret.trim() || undefined });
                      setKeys((previous) => ({ ...previous, hasSecret: previous.hasSecret || Boolean(previous.secret), secret: "" }));
                      await refresh();
                      setMessage({ label: "saved" });
                    })}>{t("save")}</button>
                    <button type="button" className={primaryClass} disabled={!spotify?.configured || !spotify.redirect_uri || busy !== null} onClick={() => {
                      const redirectUri = spotify?.redirect_uri;
                      if (!redirectUri) return;
                      // Open synchronously before awaiting the server to avoid pop-up blockers.
                      const popup = window.open("about:blank", "jarvis_spotify_oauth", "popup,width=600,height=750");
                      if (!popup) { setMessage({ label: "popup", error: true }); return; }
                      void run(service, async () => {
                        try {
                          const result = await api.connectIntegrationAccount({ provider_id: "spotify", redirect_uri: redirectUri });
                          const destination = new URL(result.auth_url);
                          if (destination.origin !== "https://accounts.spotify.com" || destination.pathname !== "/authorize") throw new Error("Unexpected authorization host");
                          popup.location.replace(destination.href);
                        } catch (error) { popup.close(); throw error; }
                      });
                    }}><ExternalLink className="h-3.5 w-3.5" />{t("connect")}</button>
                  </div>
                </div>
              ) : (
                <div className="space-y-2 rounded-xl border border-amber-500/20 bg-j-background p-3">
                  <p className="text-xs text-j-secondary">{t(service === "music_assistant" ? "maHub" : "maCredentials")}</p>
                  <div className="flex flex-wrap gap-2">
                    {maUrl && <a className={primaryClass} href={maUrl} target="_blank" rel="noreferrer" title={t("maLocal")}><ExternalLink className="h-3.5 w-3.5" />{t("maManage")}</a>}
                    {service === "music_assistant" || !maUrl ? <button type="button" className={controlClass} onClick={openMcp}>{t("maSetup")}</button> : null}
                    {setupGuide[service] && <a className={controlClass} target="_blank" rel="noreferrer" href={setupGuide[service]}>{t("docs")}</a>}
                  </div>
                </div>
              ))}
              {connection?.connected && <Playback service={service} prefs={preferences} t={t} devices={lists[service]}
                fetchDevices={() => fetchDevices(service)} />}
            </article>
          );
        })}
      </div>
    </section>
  );
}

function Playback({ service, prefs, t, devices, fetchDevices }: {
  service: Service; prefs: Preferences | null; t: (label: Label) => string; devices?: Device[]; fetchDevices: () => Promise<void>;
}) {
  const [selection, setSelection] = useState<string | undefined>(undefined);
  const [query, setQuery] = useState("");
  const [radio, setRadio] = useState(false);
  const [tracks, setTracks] = useState<Track[] | null>(null);
  const [externalQuery, setExternalQuery] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ label: Label; error?: true } | null>(null);
  const [volume, setVolume] = useState<number | undefined>(undefined);
  const deviceId = selection ?? (prefs?.service === service ? prefs.device_id : "");
  const device = devices?.find(({ id }) => id === deviceId);
  const isSpotify = service === "spotify";
  const canUseDevice = Boolean(device) && !busy;
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setNotice(null);
    try { await action(); }
    catch { setNotice({ label: "failure", error: true }); }
    finally { setBusy(false); }
  }
  async function control(operation: Operation, track?: Track) {
    if (!deviceId) return;
    const result = await request<{ accepted?: boolean }>(`/${service}/control`, {
      method: "POST",
      body: JSON.stringify({
        operation, device_id: deviceId,
        ...(track ? { track: playbackTrack(service, track.id), ...(radio ? { media_type: "radio" } : {}) } : {}),
        ...(operation === "volume" ? { volume_percent: volume ?? device?.volume_percent ?? 50 } : {}),
      }),
    });
    if (result.accepted !== true) throw new Error("Provider did not acknowledge action");
    setNotice({ label: "accepted" });
  }
  return (
    <div className="space-y-2 border-t border-j-border pt-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-36 flex-1 space-y-1 text-xs text-j-secondary">{t("device")}
          <select className={inputClass} value={deviceId} disabled={busy}
            onChange={(event) => { setSelection(event.target.value); setVolume(undefined); }}>
            <option value="">{t("noDevice")}</option>
            {deviceId && !device && <option value={deviceId} disabled>{t("unavailableDevice")}</option>}
            {devices?.map((candidate) => <option key={candidate.id} value={candidate.id}>
              {candidate.name}{candidate.is_active ? ` (${t("activeDevice")})` : ""}
            </option>)}
          </select>
        </label>
        <button type="button" className={controlClass} disabled={busy} onClick={() => void run(fetchDevices)}><RefreshCw className="h-3.5 w-3.5" />{t("devices")}</button>
      </div>
      {devices?.length === 0 && <p className="text-xs text-j-secondary">{t("none")}</p>}
      {isSpotify && (
        <div className="flex flex-wrap gap-1.5">
          {([["previous", SkipBack], ["play", Play], ["pause", Pause], ["next", SkipForward]] as const).map(([operation, Icon]) =>
            <button type="button" key={operation} className={controlClass} disabled={!canUseDevice} aria-label={t(operation)} title={t(operation)}
              onClick={() => void run(() => control(operation))}><Icon className="h-4 w-4" /></button>)}
          <button type="button" className={controlClass} disabled={!canUseDevice} onClick={() => void run(() => control("transfer"))}>{t("transfer")}</button>
        </div>
      )}
      {isSpotify && device?.supports_volume && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs text-j-secondary"><Volume2 className="h-4 w-4" />{t("volume")}
            <input type="range" min="0" max="100" value={volume ?? device.volume_percent ?? 50} onChange={(event) => setVolume(event.target.valueAsNumber)} />
          </label>
          <button type="button" className={controlClass} disabled={!canUseDevice} onClick={() => void run(() => control("volume"))}>{t("save")}</button>
        </div>
      )}
      <form className="space-y-2" onSubmit={(event) => {
        event.preventDefault();
        const value = query.trim();
        if ((!value && !radio) || busy) return;
        setTracks(null);
        setExternalQuery(null);
        void run(async () => {
          try {
            const result = await request<{ tracks: Track[]; search_in_spotify?: boolean }>(`/${service}/search`, {
              method: "POST", body: JSON.stringify({ query: value, ...(radio ? { media_type: "radio" } : {}) }),
            });
            if (isSpotify && result.search_in_spotify) setExternalQuery(value);
            else setTracks(result.tracks);
          } catch (error) {
            if (isSpotify) setExternalQuery(value);
            else throw error;
          }
        });
      }}>
        {service === "music_assistant" && <label className="flex w-fit items-center gap-1.5 text-xs text-j-secondary">
          <input type="checkbox" checked={radio} disabled={busy} onChange={(event) => { setRadio(event.target.checked); setTracks(null); setQuery(""); }} />
          <Radio className="h-3.5 w-3.5" />{t("radio")}
        </label>}
        <div className="flex gap-2">
          <input type="search" className={inputClass} value={query} maxLength={120} onChange={(event) => setQuery(event.target.value)} aria-label={t(radio ? "searchRadio" : "searchLabel")} placeholder={t(radio ? "searchRadio" : "searchLabel")} />
          <button type="submit" className={controlClass} disabled={busy || (!radio && !query.trim())}><Search className="h-3.5 w-3.5" />{t("search")}</button>
        </div>
      </form>
      {externalQuery !== null && <a className={controlClass} target="_blank" rel="noreferrer" href={"https://open.spotify.com/search/" + encodeURIComponent(externalQuery)}>{t("spotifySearch")}</a>}
      {tracks?.length === 0 && <p className="text-xs text-j-secondary">{t("noTracks")}</p>}
      {tracks && tracks.length > 0 && <ul aria-label={t(radio ? "radio" : "tracks")} className="divide-y divide-j-border">
        {tracks.map((track) => <li key={track.id} className="flex items-center justify-between gap-2 py-1.5">
          <div className="min-w-0"><p className="break-words text-sm text-j-text">{track.title}</p>{track.artist && <p className="text-xs text-j-secondary">{track.artist}</p>}</div>
          <button type="button" className={controlClass} disabled={!canUseDevice} onClick={() => void run(() => control("play", track))}><Play className="h-3.5 w-3.5" />{t("play")}</button>
        </li>)}
      </ul>}
      {notice && <p role={notice.error ? "alert" : "status"} className={notice.error ? "text-xs text-rose-300" : "text-xs text-emerald-300"}>{t(notice.label)}</p>}
    </div>
  );
}
