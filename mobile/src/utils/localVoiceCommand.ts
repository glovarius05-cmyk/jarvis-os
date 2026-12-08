import type { AppLanguage } from "./appLanguage";
import { DEFAULT_MUSIC_PROVIDER, MUSIC_HOME, parseMusicCommand, type MusicProvider, type MusicService } from "./musicProviders";
import { parsePhoneCommand, type PhoneCommandResult } from "./androidPhoneCommand";
import { mobileVoiceInput } from "./mobileVoiceInput";
import { parseSpotifyCommand } from "./spotifySearch";
import { isOpenYoutubeCommand, parseYoutubeCommand } from "./youtubeSearch";

export type MediaService = "YouTube" | MusicService;
export const MEDIA_HOME: Record<MediaService, string> = {
  YouTube: "https://www.youtube.com/",
  ...MUSIC_HOME,
};
export type LocalVoiceCommand =
  | { kind: "square" }
  | { kind: "phone"; command: NonNullable<PhoneCommandResult> }
  | { kind: "open"; service: MediaService }
  | { kind: "search"; service: MediaService; query: string };

/** Explicit YouTube launches use the same OS link in dictation and Gemini Live. */
export async function openLocalMediaHome(
  service: MediaService,
  source: "local" | "live",
  open: (url: string) => Promise<unknown>,
): Promise<"opened" | "show_button" | "failed"> {
  if (source === "live" && service !== "YouTube") return "show_button";
  try {
    await open(MEDIA_HOME[service]);
    return "opened";
  } catch {
    return source === "live" ? "show_button" : "failed";
  }
}

// Map only explicit, selected-language command heads; the existing Android parser
// still validates the full action, number/name and draft. Never touch dictated content.
function canonicalCommand(text: string, language: AppLanguage): string {
  if (language === "ru") return text;
  const match = language === "pl"
    ? /^(otwórz|uruchom|znajdź|wyszukaj|zadzwoń\s+do|zadzwoń\s+pod\s+numer)\s+(.+)$/iu.exec(text)
    : /^(open|launch|find|search(?:\s+for)?|call|dial)\s+(.+)$/iu.exec(text);
  if (!match) return text;
  const head = match[1].toLowerCase();
  const rest = match[2];
  if (/^(?:call|dial|zadzwoń)/u.test(head)) {
    if (/\b(?:and then|then|or|a następnie|a potem|lub)\b/iu.test(rest)) return text;
    return "позвони " + rest;
  }
  if (/^(?:open|launch|otwórz|uruchom)$/u.test(head)) {
    if (/^(?:youtube|spotify)$/iu.test(rest)) return "открой " + rest;
    if (/^(?:camera|aparat)$/iu.test(rest)) return "открой камеру";
    if (/^(?:wi-fi(?:\s+settings)?|ustawienia\s+wi-fi)$/iu.test(rest)) return "открой Wi-Fi";
    return text;
  }
  const direct = /^(?:(?:on|in|na|w)\s+)?(youtube|spotify)\s*[:—-]?\s+(.+)$/iu.exec(rest);
  const reversed = /^(.+?)\s+(?:on|in|na|w)\s+(youtube|spotify)$/iu.exec(rest);
  if (direct) return "найди в " + direct[1] + " " + direct[2];
  if (reversed) return "найди в " + reversed[2] + " " + reversed[1];
  return text;
}

export function classifyLocalVoiceCommand(
  text: string, isAndroid: boolean, language: AppLanguage = "ru", musicProvider: MusicProvider = DEFAULT_MUSIC_PROVIDER,
): LocalVoiceCommand | null {
  const normalized = mobileVoiceInput(text);
  const input = canonicalCommand(normalized, language);
  if (!input || /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(input)) return null;
  if (isAndroid && /^(?:(?:открой|запусти)\s+(?:плеер|square|скв[эе]й?р)|(?:open|launch)\s+(?:(?:the\s+)?player|square)|(?:otwórz|uruchom)\s+(?:odtwarzacz|square))$/iu.test(normalized)) {
    return { kind: "square" };
  }
  const phone = isAndroid ? parsePhoneCommand(input) : null;
  if (phone) return { kind: "phone", command: phone };
  const explicitMusic = parseMusicCommand(normalized, language, musicProvider, true);
  if (explicitMusic) return explicitMusic;
  if (isOpenYoutubeCommand(input)) return { kind: "open", service: "YouTube" };
  if (/^(?:открой|запусти|включи|покажи)\s+(?:приложение\s+)?(?:spotify|спотифай|спотифи)$/iu.test(input)) {
    return { kind: "open", service: "Spotify" };
  }
  const spotify = parseSpotifyCommand(input);
  if (spotify !== null) return { kind: "search", service: "Spotify", query: spotify };
  const youtube = parseYoutubeCommand(input);
  if (youtube !== null) return { kind: "search", service: "YouTube", query: youtube };
  return parseMusicCommand(normalized, language, musicProvider);
}
