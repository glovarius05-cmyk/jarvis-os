import type { AppLanguage } from "./appLanguage";

export const MUSIC_PROVIDERS = ["spotify", "youtube_music", "yandex_music", "apple_music", "deezer"] as const;
export type MusicProvider = (typeof MUSIC_PROVIDERS)[number];
export const MUSIC_PROVIDER_NAMES = {
  spotify: "Spotify",
  youtube_music: "YouTube Music",
  yandex_music: "Yandex Music",
  apple_music: "Apple Music",
  deezer: "Deezer",
} as const satisfies Record<MusicProvider, string>;
export type MusicService = (typeof MUSIC_PROVIDER_NAMES)[MusicProvider];

export const DEFAULT_MUSIC_PROVIDER: MusicProvider = "spotify";
export function normalizeMusicProvider(value: unknown): MusicProvider {
  return typeof value === "string" && MUSIC_PROVIDERS.includes(value as MusicProvider)
    ? value as MusicProvider : DEFAULT_MUSIC_PROVIDER;
}

export const MUSIC_HOME: Record<MusicService, string> = {
  Spotify: "https://open.spotify.com/",
  "YouTube Music": "https://music.youtube.com/",
  "Yandex Music": "https://music.yandex.ru/",
  "Apple Music": "https://music.apple.com/",
  Deezer: "https://www.deezer.com/",
};

const MAX_QUERY_LENGTH = 120;
const CONTROL = /[\p{Cc}\u202a-\u202e\u2066-\u2069]/u;
function cleanQuery(query: string): string | null {
  if (CONTROL.test(query)) return null;
  const trimmed = query.trim();
  return trimmed && trimmed.length <= MAX_QUERY_LENGTH ? trimmed : null;
}

export function musicProviderSearchUrl(service: MusicService, query: string): string | null {
  const cleaned = cleanQuery(query);
  if (cleaned === null) return null;
  try {
    const q = encodeURIComponent(cleaned);
    switch (service) {
      case "Spotify": return "https://open.spotify.com/search/" + q;
      case "YouTube Music": return "https://music.youtube.com/search?q=" + q;
      case "Yandex Music": return "https://music.yandex.ru/search?text=" + q;
      case "Apple Music": return "https://music.apple.com/us/search?term=" + q;
      case "Deezer": return "https://www.deezer.com/search/" + q;
      default: return null;
    }
  } catch { return null; } // Reject malformed UTF-16 rather than dispatching an invalid URL.
}

const ALIASES: ReadonlyArray<[MusicProvider, string]> = [
  ["youtube_music", String.raw`(?:you\s*tube|ютуб|ють?юб|ю\s*туб)\s+(?:music|музык[ауе]|мьюзик)`],
  ["yandex_music", String.raw`(?:yandex|яндекс)[\s.\-]+(?:music|музык[ауеи]|мьюзик)`],
  ["apple_music", String.raw`(?:apple|эпп?л|аппл)[\s.\-]+(?:music|музык[ауе]|мьюзик)`],
  ["spotify", String.raw`(?:spotify|спотифай|спотифи)`],
  ["deezer", String.raw`(?:deezer|дизер)`],
];
const VERBS = {
  ru: { open: "открой|запусти|включи|покажи|поставь", search: "найди|поищи|открой|включи|поставь|покажи", noun: "музыку|песню|трек|альбом|исполнителя|плейлист", preposition: "в|на", app: "приложение" },
  en: { open: "open|launch|play", search: "find|search(?:\\s+for)?|play|show", noun: "(?:some\\s+)?music|(?:a\\s+|the\\s+)?song|track|album|artist|playlist", preposition: "in|on", app: "the app|app" },
  pl: { open: "otwórz|uruchom|włącz|odtwórz", search: "znajdź|wyszukaj|włącz|odtwórz|pokaż", noun: "muzykę|piosenkę|utwór|album|wykonawcę|playlistę", preposition: "w|na", app: "aplikację" },
} satisfies Record<AppLanguage, { open: string; search: string; noun: string; preposition: string; app: string }>;
export type MusicCommand = { kind: "open"; service: MusicService } |
  { kind: "search"; service: MusicService; query: string };

export function parseMusicCommand(text: string, language: AppLanguage, defaultProvider: MusicProvider, explicitOnly = false): MusicCommand | null {
  if (CONTROL.test(text) || text.length > 600) return null;
  const l = VERBS[language];
  const search = (service: MusicService, candidate: string): MusicCommand | null => {
    const query = cleanQuery(candidate);
    if (query === null) return null;
    return { kind: "search", service, query };
  };
  for (const [provider, alias] of ALIASES) {
    const service = MUSIC_PROVIDER_NAMES[provider];
    if (new RegExp("^(?:" + l.open + ")\\s+(?:(?:" + l.app + ")\\s+)?(?:" + alias + ")$", "iu").test(text)) {
      return { kind: "open", service };
    }
    // If a native catalog exists the caller uses it; otherwise show the provider's external search link.
    const front = new RegExp("^(?:" + l.search + ")(?:\\s+(?:" + l.noun + "))?\\s+(?:(?:" + l.preposition + ")\\s+)?(?:" + alias + ")(?:\\s*[:—-]\\s*|\\s+)(.+)$", "iu").exec(text);
    if (front) return search(service, front[1]);
    const back = new RegExp("^(?:" + l.search + ")(?:\\s+(?:" + l.noun + "))?\\s+(.+?)\\s+(?:" + l.preposition + ")\\s+(?:" + alias + ")$", "iu").exec(text);
    if (back) return search(service, back[1]);
  }
  if (explicitOnly) return null;
  const service = MUSIC_PROVIDER_NAMES[normalizeMusicProvider(defaultProvider)];
  const generic = new RegExp("^(?:" + l.search + ")\\s+(?:" + l.noun + ")(?:\\s*[:—-]\\s*|\\s+)(.+)$", "iu").exec(text);
  if (generic) return search(service, generic[1]);
  if (new RegExp("^(?:" + l.open + ")\\s+(?:(?:some\\s+)?music|музыку|muzykę)$", "iu").test(text)) return { kind: "open", service };
  return null;
}
