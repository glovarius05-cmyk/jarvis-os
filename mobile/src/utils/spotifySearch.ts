export interface SpotifyTrack { id: string; title: string; artist: string }
const TRACK_ID = /^[A-Za-z0-9]{22}$/;
const CONTROL = /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u;
const MAX_QUERY_LENGTH = 120;

export function parseSpotifyCommand(text: string): string | null {
  const match = /^(?:найди|поищи|включи|покажи)(?:\s+(?:песню|трек|музыку))?\s+(?:(?:в|на)\s+)?(?:spotify|спотифай|спотифи)(?:\s*[:—-]\s*|\s+)(.+)$/iu.exec(text.trim());
  return match ? match[1].trim() : null;
}

export function spotifyQuery(query: string): string {
  const normalized = query.trim();
  if (!normalized || normalized.length > MAX_QUERY_LENGTH || CONTROL.test(normalized)) {
    throw new Error("Укажи название трека или исполнителя до 120 символов в одной строке.");
  }
  return normalized;
}

export function spotifyTrackUrl(id: string): string | null {
  return TRACK_ID.test(id) ? "https://open.spotify.com/track/" + id : null;
}

export function spotifySearchUrl(query: string): string | null {
  try {
    return "https://open.spotify.com/search/" + encodeURIComponent(spotifyQuery(query));
  } catch {
    return null;
  }
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" ? value as Record<string, unknown> : null;
}

function label(value: unknown, limit: number): string {
  return typeof value === "string" ? value.replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/gu, " ")
    .trim().slice(0, limit) : "";
}

export function decodeSpotifyTracks(response: unknown): SpotifyTrack[] {
  const raw = asRecord(response)?.tracks;
  if (!Array.isArray(raw)) throw new Error("Не удалось прочитать список треков.");
  const tracks: SpotifyTrack[] = [];
  const seen = new Set<string>();
  for (const item of raw.slice(0, 30)) {
    const row = asRecord(item);
    const id = row?.id;
    const title = label(row?.title, 160);
    if (typeof id !== "string" || !TRACK_ID.test(id) || !title || seen.has(id)) continue;
    seen.add(id);
    tracks.push({ id, title, artist: label(row?.artist, 200) });
    if (tracks.length === 3) break;
  }
  return tracks;
}

type SpotifyTransport = { requestSpotifySearch(query: string): Promise<unknown> };

export async function searchSpotify(client: SpotifyTransport, query: string) {
  let response: unknown;
  const cleaned = spotifyQuery(query);
  try {
    response = await client.requestSpotifySearch(cleaned);
  } catch (error) {
    const failure = asRecord(error);
    if (failure?.status === 401) throw new Error("Войди в Jarvis ещё раз, чтобы искать треки здесь.");
    if (failure?.status === 429) throw new Error("Spotify временно ограничил поиск. Можно открыть запрос в Spotify.");
    if (failure?.status === 404 || (failure?.status === 503 && failure.message === "not_configured")) {
      throw new Error("Каталог Spotify ещё не подключён к Jarvis. Можно открыть поиск в Spotify.");
    }
    throw new Error("Jarvis не получил ответ Spotify. Можно открыть поиск в Spotify.");
  }
  return decodeSpotifyTracks(response);
}
