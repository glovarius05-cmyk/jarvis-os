export interface YoutubeVideo {
  id: string;
  title: string;
  channel: string;
}

export const YOUTUBE_RESULTS_LIMIT = 3;
const MAX_QUERY_LENGTH = 120;
const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const CONTROL = /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u;

/** Match final user input only, never assistant replies or partial live captions. */
export function parseYoutubeCommand(text: string): string | null {
  const service = "(?:you\\s*tube|ют(?:ь)?юб(?:е)?|ютуб(?:е)?|ю\\s*туб(?:е)?)";
  const kind = "(?:видео|ролик|музыку|песню|трек|клип)";
  const verb = "(?:найди|поищи|покажи|включи|открой)";
  const match = new RegExp("^" + verb + "(?:\\s+" + kind + ")?\\s+(?:(?:на|в)\\s+)?" +
    service + "(?:\\s*[:—-]\\s*|\\s+)(.+)$", "iu").exec(text.trim());
  if (match) return match[1].trim();
  const reversed = new RegExp("^" + verb + "(?:\\s+" + kind + ")?\\s+(.+?)\\s+(?:на|в)\\s+" + service + "$", "iu")
    .exec(text.trim());
  return reversed ? reversed[1].trim() : null;
}

export function isOpenYoutubeCommand(text: string): boolean {
  return /^(?:открой|запусти|включи|покажи)\s+(?:приложение\s+)?(?:you\s*tube|ют(?:ь)?юб|ютуб|ю\s*туб)$/iu.test(text.trim());
}

export function buildYoutubeSearchPayload(query: string, brain: string, sessionId: string) {
  const clean = query.trim();
  if (!clean || clean.length > MAX_QUERY_LENGTH || CONTROL.test(clean)) {
    throw new Error("Укажи запрос до 120 символов, без переноса строк.");
  }
  return {
    action_id: "youtube_search_videos",
    arguments: { query: clean, max_results: YOUTUBE_RESULTS_LIMIT },
    ...(brain ? { brain } : {}),
    ...(sessionId ? { session_id: sessionId } : {}),
  };
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" ? value as Record<string, unknown> : null;
}

function cleanLabel(value: unknown, max: number): string {
  return typeof value === "string" ? value
    .replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/gu, " ")
    .trim().slice(0, max) : "";
}

export function decodeYoutubeResults(response: unknown): YoutubeVideo[] {
  const envelope = asRecord(response);
  if (envelope?.ok !== true || envelope.status !== "success") {
    throw new Error("YouTube не вернул результаты. Проверь подключение в Jarvis.");
  }
  const videos = asRecord(envelope.result)?.videos;
  if (!Array.isArray(videos)) throw new Error("Не удалось прочитать результаты YouTube.");
  const cards: YoutubeVideo[] = [];
  const seen = new Set<string>();
  for (const entry of videos) {
    const item = asRecord(entry);
    const id = item?.video_id;
    if (typeof id !== "string" || !VIDEO_ID.test(id) || seen.has(id)) continue;
    seen.add(id);
    cards.push({
      id,
      title: cleanLabel(item?.title, 160) || "Видео YouTube",
      channel: cleanLabel(item?.channel_title, 100),
    });
    if (cards.length === YOUTUBE_RESULTS_LIMIT) break;
  }
  return cards;
}

/** Only open the official HTTPS watch page; ignore any provider-supplied URL. */
export function youtubeWatchUrl(id: string): string | null {
  return VIDEO_ID.test(id) ? "https://www.youtube.com/watch?v=" + id : null;
}

export function youtubeSearchUrl(query: string): string | null {
  const clean = query.trim();
  return clean && clean.length <= MAX_QUERY_LENGTH && !CONTROL.test(clean)
    ? "https://www.youtube.com/results?search_query=" + encodeURIComponent(clean) : null;
}

export function youtubeSearchError(status: number, serverMessage: string): string {
  if (status === 401) return "Войди в Jarvis ещё раз.";
  if (status === 404) return "Этот сервер Jarvis не поддерживает поиск YouTube.";
  if (status === 400 && /не подключ[её]н|повторная авторизация/i.test(serverMessage)) {
    return "Подключи или повторно авторизуй YouTube в настройках Jarvis.";
  }
  if (status === 429) return "Лимит поиска YouTube исчерпан. Попробуй позже.";
  return "Не удалось выполнить поиск YouTube. Проверь подключение и попробуй снова.";
}

type YoutubeTransport = {
  requestYoutubeSearch(payload: ReturnType<typeof buildYoutubeSearchPayload>): Promise<unknown>;
};

export async function searchYoutube(client: YoutubeTransport, query: string, brain: string, sessionId: string) {
  const payload = buildYoutubeSearchPayload(query, brain, sessionId);
  let response: unknown;
  try {
    response = await client.requestYoutubeSearch(payload);
  } catch (error) {
    const failure = asRecord(error);
    if (typeof failure?.status === "number") {
      throw new Error(youtubeSearchError(failure.status, typeof failure.message === "string" ? failure.message : ""));
    }
    if (failure?.name === "AbortError" || failure?.name === "TimeoutError") {
      throw new Error("YouTube не ответил вовремя. Попробуй ещё раз.");
    }
    if (failure?.name === "TypeError") {
      throw new Error("Не удалось связаться с Jarvis. Проверь подключение к сети.");
    }
    throw new Error("Не удалось прочитать ответ Jarvis.");
  }
  return decodeYoutubeResults(response);
}
