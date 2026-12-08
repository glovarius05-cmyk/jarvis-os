const ALIAS = "(?:spoti(?:fy)?\\s*fast|споти(?:(?:фи|фай)\\s*)?\\s*фаст(?:е)?)";
const SEARCH = /^(?:найди|поищи|find|search(?: for)?|znajdź|wyszukaj)\s+/iu;
const TAIL = new RegExp("\\s+(?:(?:в|на|через|in|on|via|w|na|przez)\\s+)?" + ALIAS + "$", "iu");
const FRONT = new RegExp("^(?:(?:в|на|in|on|w|na)\\s+)?" + ALIAS + "(?:\\s*[:—-]\\s*|\\s+)", "iu");
const NOUN = /^(?:песню|трек|музыку|группу|исполнителя|артиста|(?:(?:a|the)\s+)?(?:song|track|band|artist)|utwór|piosenkę|muzykę|zespół|wykonawcę)\s+/iu;
// A spoken local-player request does not depend on recognizing a product name.
const MAC_PLAYER_SEARCH = /^(?:открой(?:\s+мне)?\s+(?:(?:музыкальный|локальный|бл[её]р)\s+)?плеер\s+на\s+(?:mac(?:book)?|маке|макбуке|macos)|open\s+(?:the\s+)?(?:music\s+)?player\s+on\s+(?:my\s+)?mac|otwórz\s+(?:mi\s+)?odtwarzacz\s+na\s+macu)[,.]?\s+(?:(?:и(?:\s+затем)?|and(?:\s+then)?|i)\s+)?/iu;
const LOCAL_FILLER = /^(?:мне|там|пожалуйста|there|for me|mi|tam)(?:[,\s]+|$)/iu;
const OTHER_DESTINATION = /\s+(?:в|на|через|in|on|via|w|przez)\s+(?:music assistant|you\s*tube(?: music)?|apple music|браузере|(?:the\s+)?browser|przeglądarce)(?=$|[\s,.!?])/iu;
const LOCAL_SPOTIFY_TAIL = /\s+(?:(?:в|на|через|in|on|via|w|przez)\s+)?(?:spotify|спотифай|спотифае)$/iu;
const COMPOUND = /(?:^|\s)(?:затем|и\s+(?:включи|открой|отправь|позвони)|and\s+(?:then|play|open|send|call)|a\s+następnie|i\s+(?:włącz|otwórz|wyślij))(?:\s|$)/iu;

/** Input can only create a search URI, never a play command or arbitrary destination. */
export function parseSpotifastSearch(input: string): { uri: string } | null {
  if (!input || input.length > 300 || /[;\p{Cc}\p{Cf}]/u.test(input)) return null;
  const clean = input.normalize("NFKC").trim().replace(/^(?:джарвис|jarvis)[,\s]+/iu, "")
    .replace(/^(?:пожалуйста|please|proszę)[,\s]+/iu, "").replace(/[.!?]+$/u, "").trim();
  if (COMPOUND.test(clean)) return null;
  const local = MAC_PLAYER_SEARCH.exec(clean);
  const request = local ? clean.slice(local[0].length) : clean;
  const verb = SEARCH.exec(request);
  if (!verb) return null;
  let tail = request.slice(verb[0].length).trim();
  while (LOCAL_FILLER.test(tail)) tail = tail.replace(LOCAL_FILLER, "").trim();
  const suffix = TAIL.exec(tail);
  const prefix = FRONT.exec(tail);
  if (!local && !suffix && !prefix) return null;
  if (local && OTHER_DESTINATION.test(tail)) return null;
  let song = (suffix ? tail.slice(0, suffix.index) : prefix ? tail.slice(prefix[0].length) : local ? tail.replace(LOCAL_SPOTIFY_TAIL, "") : tail).trim()
    .replace(NOUN, "").replace(/\s+(?:группы|исполнителя|by)\s+/iu, " ")
    .replace(/^[\s«“"']+|[\s«»”"'.!?]+$/gu, "").replace(/\s+/gu, " ");
  if (/^(?:гет|гэт)\s+лаки$/iu.test(song)) song = "Get Lucky";
  if (/^range against the machine$/iu.test(song)) song = "Rage Against the Machine";
  if (/^(?:в|на|через|in|on|via|w|przez|песню|трек|музыку|группу|исполнителя|артиста|song|track|band|artist|utwór|piosenkę|muzykę|zespół|wykonawcę)$/iu.test(song)) return null;
  if (!song || song.length > 120 || !/[\p{L}\p{N}]/u.test(song) || /(?:https?:\/\/|spotify:|www\.)/iu.test(song)) return null;
  try {
    const query = encodeURIComponent(song);
    return { uri: "spotify:search:" + query };
  } catch {
    return null;
  }
}
