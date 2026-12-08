import type { UiLang as AppLanguage } from "../i18n";

export type MediaTrack = { id: string; title: string; artist?: string };
export type MediaCommandResult = { handled: boolean; message?: string; tracks?: MediaTrack[]; accepted?: boolean; open_url?: string };
export type MediaCommandClient = { runMediaCommand(text: string, language: AppLanguage): Promise<MediaCommandResult> };

const WAKE = /^(?:джарвис|jarvis)[,\s]+/iu;
const POLITE = /^(?:пожалуйста|please|proszę)[,\s]+/iu;
const SERVICE = /(?:^|\s)(?:spotify|спотифа[йея]|спотифи|youtube\s+music|ютуб\s+музык[аеу]|apple\s+music|эппл\s+мьюзик|music\s+assistant|музыкальный\s+ассистент)(?:\s|$)/iu;
const MUSIC = /^(?:музыку|музыка|песню|песня|трек|радио|альбом|плейлист|music|song|track|radio|album|playlist|muzykę|muzyka|piosenkę|utwór|radio|album|playlistę)(?:\s|$)/iu;
const COMMAND = /^(?:найди|поищи|покажи|отыщи|включи|поставь|проиграй|запусти|воспроизведи|переключи|передай|find|search(?:\s+for)?|show|play|put on|transfer|znajdź|wyszukaj|pokaż|włącz|odtwórz|przenieś)(?:\s+(.+))?$/iu;
const TRANSPORT = /^(?:пауза|продолжи(?:\s+воспроизведение)?|поставь\s+на\s+паузу|(?:следующий|предыдущий)\s+трек|(?:установи\s+)?громкость\s+(?:на\s+)?\d{1,3}\s*%?|pause(?:\s+music)?|resume(?:\s+playback)?|next\s+track|previous\s+track|(?:set\s+)?volume\s+(?:to\s+)?\d{1,3}\s*%?|pauza|wznów(?:\s+odtwarzanie)?|(?:następny|poprzedni)\s+utwór|(?:ustaw\s+)?głośność\s+(?:na\s+)?\d{1,3}\s*%?)(?:\s+(?:(?:в|на|через|on|in|via|w|przez)\s+)?(?:spotify|спотифай|music\s+assistant|apple\s+music|youtube\s+music))?(?:\s+(?:на|on|w)\s+.+)?$/iu;
const COMPOUND = /(?:^|\s)(?:и затем|а затем|затем|and then|then (?:send|open|play|find|add|delete|create|stop|call)|и (?:отправь|открой|включи|найди|удали|создай|позвони)|a następnie|potem)(?:\s|$)/iu;

export function isLikelyMediaCommand(input: string): boolean {
  if (!input || input.length > 240 || /[\r\n;?\p{Cc}]/u.test(input)) return false;
  const text = input.trim().replace(WAKE, "").replace(POLITE, "").trim().replace(/[.!]+$/u, "");
  if (!text || COMPOUND.test(text)) return false;
  if (TRANSPORT.test(text)) return true;
  const tail = COMMAND.exec(text)?.[1];
  return !!tail && (SERVICE.test(tail) || MUSIC.test(tail));
}

export function explicitlyNamesMediaService(input: string): boolean {
  return SERVICE.test(input.trim().replace(/[.!?]+$/u, ""));
}

const SPOTIFY = /(?:^|\s)(?:spotify|спотифа[йея]|спотифи)(?:\s|$)/iu;
const spotifyVoiceUnavailable = {
  ru: "Эта голосовая команда Spotify не запускает музыку. Открой поиск в Spotify или воспользуйся панелью «Медиа».",
  en: "This Spotify voice command does not start playback. Open Spotify search or use the Media panel.",
  pl: "To polecenie głosowe Spotify nie uruchamia odtwarzania. Otwórz wyszukiwanie Spotify lub użyj panelu Multimedia.",
};

function spotifyLocalFallback(input: string, language: AppLanguage): MediaCommandResult | null {
  const text = input.trim().replace(WAKE, "").replace(POLITE, "").trim().replace(/[.!]+$/u, "");
  if (!SPOTIFY.test(text)) return null;
  const rest = COMMAND.exec(text)?.[1];
  const tail = rest?.match(/^(.+?)\s+(?:в|на|через|on|in|via|w|przez)\s+(?:spotify|спотифа[йея]|спотифи)(?:\s+(?:на|on|w)\s+.+)?$/iu);
  const front = rest?.match(/^(?:(?:в|на|через|on|in|via|w|przez)\s+)?(?:spotify|спотифа[йея]|спотифи)\s+(.+)$/iu);
  const query = (tail?.[1] || front?.[1] || "").trim();
  let open_url: string | undefined;
  try {
    if (query) open_url = safeSpotifySearchLink("https://open.spotify.com/search/" + encodeURIComponent(query)) || undefined;
  } catch { /* An invalid query must never launch another action. */ }
  return {handled: true, accepted: false, message: spotifyVoiceUnavailable[language], open_url};
}

const unavailable = {
  ru: "Jarvis не смог подтвердить результат медиа-команды. Проверь плеер перед повтором.",
  en: "Jarvis could not confirm the media command. Check the player before retrying.",
  pl: "Jarvis nie mógł potwierdzić polecenia multimedialnego. Przed ponowieniem sprawdź odtwarzacz.",
};
export async function dispatchMediaCommand(
  client: MediaCommandClient, text: string, language: AppLanguage,
): Promise<MediaCommandResult | null> {
  if (!isLikelyMediaCommand(text)) return null;
  try {
    const result = await client.runMediaCommand(text, language);
    if (result?.handled === false) return spotifyLocalFallback(text, language);
    if (result?.handled === true) return result;
  } catch (error) {
    // Only a missing route is safe to hand to the pre-existing command flow.
    if (typeof error === "object" && error && "status" in error && error.status === 404) return spotifyLocalFallback(text, language);
  }
  return { handled: true, message: unavailable[language], accepted: false };
}

export function safeSpotifySearchLink(value: unknown): string | null {
  if (typeof value !== "string" || value.length > 1024 || !value.startsWith("https://open.spotify.com/search/")) return null;
  try {
    const url = new URL(value);
    return url.origin === "https://open.spotify.com" && !url.username && !url.password &&
      url.pathname.startsWith("/search/") && url.pathname.length > "/search/".length && !url.search && !url.hash
      ? url.href : null;
  } catch { return null; }
}

export function formatMediaResult(result: MediaCommandResult): string {
  const tracks = Array.isArray(result.tracks) ? result.tracks.slice(0, 3).flatMap((track) =>
    track && typeof track.title === "string" ? [track.title + (typeof track.artist === "string" && track.artist ? " · " + track.artist : "")] : [],
  ) : [];
  return [typeof result.message === "string" ? result.message : "", ...tracks].filter(Boolean).join("\n");
}

export const webMediaCommandClient: MediaCommandClient = {
  async runMediaCommand(text, language) {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15_000);
    try {
      const res = await fetch("/api/media/command", {
        method: "POST", credentials: "same-origin", signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, language }),
      });
      if (!res.ok) throw { status: res.status };
      return await res.json() as MediaCommandResult;
    } finally {
      window.clearTimeout(timeout);
    }
  },
};
