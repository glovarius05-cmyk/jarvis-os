export const MUSIC_PROVIDERS = ["spotify", "youtube-music", "yandex-music", "apple-music", "deezer"] as const;
export type MusicProvider = (typeof MUSIC_PROVIDERS)[number];
export type MediaProvider = MusicProvider | "youtube";
export type MediaSearch = { provider: MediaProvider; query: string };

export const MEDIA_PROVIDER_NAMES: Record<MediaProvider, string> = {
  spotify: "Spotify",
  "youtube-music": "YouTube Music",
  "yandex-music": "Yandex Music",
  "apple-music": "Apple Music",
  deezer: "Deezer",
  youtube: "YouTube",
};

const HOME: Record<MediaProvider, string> = {
  spotify: "https://open.spotify.com/",
  "youtube-music": "https://music.youtube.com/",
  "yandex-music": "https://music.yandex.ru/",
  "apple-music": "https://music.apple.com/",
  deezer: "https://www.deezer.com/",
  youtube: "https://www.youtube.com/",
};

const STORAGE_KEY = "jarvis_music_provider";
export function isMusicProvider(value: unknown): value is MusicProvider {
  return typeof value === "string" && (MUSIC_PROVIDERS as readonly string[]).includes(value);
}
export function readMusicProvider(): MusicProvider {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (isMusicProvider(saved)) return saved;
  } catch { /* Local preferences may be disabled. */ }
  return "spotify";
}
export function saveMusicProvider(provider: MusicProvider): void {
  if (isMusicProvider(provider)) {
    try { localStorage.setItem(STORAGE_KEY, provider); } catch { /* Keep in-memory choice. */ }
  }
}

const ALIASES: Record<MediaProvider, string> = {
  "youtube-music": "youtube music|ютуб мьюзик|ютуб музыка|ютуб музыке|ютьюб мьюзик",
  "yandex-music": "yandex music|яндекс[ .-]?музыка|яндекс[ .-]?музыке|яндекс[ .-]?музыку",
  "apple-music": "apple music|эппл мьюзик|эпл мьюзик|эппл музыке",
  deezer: "deezer(?:ze|a)?|дизер(?:е|а)?",
  spotify: "spotify|спотифай|спотифае",
  youtube: "youtub(?:e|ie|a)|ютуб(?:е)?|ютьюб(?:е)?",
};
const PROVIDERS = Object.keys(ALIASES) as MediaProvider[];
const SEARCH = /^(?:найди|поищи|отыщи|search(?:\s+for)?|find|wyszukaj|znajdź|poszukaj)\s+(.+)$/iu;
const OPEN = /^(?:открой|запусти|open|launch|otwórz|uruchom)\s+(.+)$/iu;
const PLAY = /^(?:включи|поставь|проиграй|play|put on|włącz|odtwórz|puść)\s+(.+)$/iu;
const MUSIC_NOUN = /^(?:музыку|музыка|песню|песня|трек|альбом|плейлист|music|a song|song|a track|track|album|playlist|muzykę|muzyka|piosenkę|utwór|album|playlistę)(?:\s+(.+))?$/iu;
const COMPOUND = /(?:\s|[,;])(?:and then|and (?:send|open|play|find|add|delete|create|stop|call)|then (?:send|open|play|find|add|delete|create|stop|call)|и затем|а затем|затем|и (?:отправь|открой|включи|найди|добавь|удали|создай|останови|позвони)|potem|a następnie|i (?:wyślij|otwórz|włącz|znajdź|dodaj|usuń|utwórz|zatrzymaj|zadzwoń))(?:\s|[,;]|$)/iu;
const NON_SEARCH = /^(?:как|почему|что такое|объясни|информацию|ссылку|how|why|what|information|a link|the link|jak|dlaczego|co to|informacje|link)(?:\s|$)/iu;
const scoped = (provider: MediaProvider) => new RegExp(`^(?:${ALIASES[provider]})$`, "iu");
const providerAtEnd = (provider: MediaProvider) =>
  new RegExp(`^(.+?)\\s+(?:на|в|через|on|in|via|using|w|we|na|przez)\\s+(?:${ALIASES[provider]})$`, "iu");
const providerAtStart = (provider: MediaProvider) =>
  new RegExp(`^(?:на|в|через|on|in|via|using|w|we|na|przez)\\s+(?:${ALIASES[provider]})(?:\\s+(.+))?$`, "iu");

function cleanQuery(input: string): string {
  return input.replace(/[\p{Cc}\uD800-\uDFFF]/gu, " ").replace(/\s+/g, " ").trim().slice(0, 200).trim().replace(/[\uD800-\uDFFF]/gu, "");
}

export function parseMediaSearch(input: string, preferred: MusicProvider): MediaSearch | null {
  if (input.length > 240 || /[\r\n;]/u.test(input) || COMPOUND.test(input)) return null;
  const text = input.trim()
    .replace(/^(?:джарвис|jarvis)[,\s]+/iu, "")
    .replace(/^(?:пожалуйста|please|proszę)[,\s]+/iu, "")
    .replace(/[.!?]+$/u, "")
    .trim();
  if (!text || text.includes("?")) return null;
  const open = OPEN.exec(text);
  if (open) {
    const provider = PROVIDERS.find((candidate) => scoped(candidate).test(open[1] ?? ""));
    return provider ? { provider, query: "" } : null;
  }
  const search = SEARCH.exec(text);
  const play = PLAY.exec(text);
  let term = (search?.[1] || play?.[1] || "").trim();
  if (!term || NON_SEARCH.test(term)) return null;
  // Stop, next, volumes, devices, and richer multi-step Spotify requests belong to Jarvis tools.
  if (play && /\b(?:device|speaker|volume|bluetooth|connect|discovery)\b|(?:^|\s)(?:устройств\p{L}*|колонк\p{L}*|громкост\p{L}*|głośnik\p{L}*|urządzeni\p{L}*)(?:\s|$)/iu.test(term)) return null;
  for (const provider of PROVIDERS) {
    const named = providerAtEnd(provider).exec(term) || providerAtStart(provider).exec(term);
    if (!named) continue;
    if (provider === "spotify" && play) return null;
    term = (named[1] || "").trim();
    if (!term || NON_SEARCH.test(term)) return null;
    const noun = MUSIC_NOUN.exec(term);
    return { provider, query: cleanQuery(noun?.[1] || term) };
  }
  const noun = MUSIC_NOUN.exec(term);
  if (!noun) return null;
  if (!noun[1] && !(play && /^(?:музыку|music|muzykę)$/iu.test(term))) return null;
  return { provider: isMusicProvider(preferred) ? preferred : "spotify", query: cleanQuery(noun[1] || "") };
}

export function mediaSearchDestination({ provider, query }: MediaSearch): { href: string; kind: "search" | "home" } {
  const text = encodeURIComponent(cleanQuery(query));
  if (!text || provider === "deezer") return { href: HOME[provider], kind: "home" };
  const href = ({
    spotify: `https://open.spotify.com/search/${text}`,
    youtube: `https://www.youtube.com/results?search_query=${text}`,
    "youtube-music": `https://music.youtube.com/search?q=${text}`,
    "yandex-music": `https://music.yandex.ru/search?text=${text}`,
    "apple-music": `https://music.apple.com/us/search?term=${text}`,
  })[provider];
  return { href, kind: "search" };
}
