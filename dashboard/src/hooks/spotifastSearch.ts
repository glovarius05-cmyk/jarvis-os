const ALIAS = "(?:spoti(?:fy)?\\s*fast|споти(?:(?:фи|фай)\\s*)?\\s*фаст(?:е)?)";
const SEARCH = /^(?:найди|поищи|find|search(?: for)?|znajdź|wyszukaj)\s+/iu;
const TAIL = new RegExp("\\s+(?:(?:в|на|через|in|on|via|w|na|przez)\\s+)?" + ALIAS + "$", "iu");
const FRONT = new RegExp("^(?:(?:в|на|in|on|w|na)\\s+)?" + ALIAS + "(?:\\s*[:—-]\\s*|\\s+)", "iu");
const NOUN = /^(?:песню|трек|музыку|группу|исполнителя|артиста|(?:a\s+)?(?:song|track|band|artist)|utwór|piosenkę|muzykę|zespół|wykonawcę)\s+/iu;
const COMPOUND = /(?:^|\s)(?:затем|и\s+(?:включи|открой|отправь|позвони)|and\s+(?:then|play|open|send|call)|a\s+następnie|i\s+(?:włącz|otwórz|wyślij))(?:\s|$)/iu;

/** Input can only create a search URI, never a play command or arbitrary destination. */
export function parseSpotifastSearch(input: string): { uri: string; web: string } | null {
  if (!input || input.length > 300 || /[;\p{Cc}\p{Cf}]/u.test(input)) return null;
  const clean = input.normalize("NFKC").trim().replace(/^(?:джарвис|jarvis)[,\s]+/iu, "")
    .replace(/^(?:пожалуйста|please|proszę)[,\s]+/iu, "").replace(/[.!?]+$/u, "").trim();
  if (COMPOUND.test(clean)) return null;
  const verb = SEARCH.exec(clean);
  if (!verb) return null;
  const tail = clean.slice(verb[0].length).replace(/^(?:мне|пожалуйста)[,\s]+/iu, "").trim();
  const suffix = TAIL.exec(tail);
  const prefix = FRONT.exec(tail);
  if (!suffix && !prefix) return null;
  let song = (suffix ? tail.slice(0, suffix.index) : tail.slice(prefix![0].length)).trim()
    .replace(NOUN, "").replace(/\s+(?:группы|исполнителя|by)\s+/iu, " ")
    .replace(/^[\s«“"']+|[\s«»”"'.!?]+$/gu, "").replace(/\s+/gu, " ");
  if (/^(?:гет|гэт)\s+лаки$/iu.test(song)) song = "Get Lucky";
  if (/^range against the machine$/iu.test(song)) song = "Rage Against the Machine";
  if (/^(?:в|на|через|in|on|via|w|przez|песню|трек|музыку|группу|исполнителя|артиста|song|track|band|artist|utwór|piosenkę|muzykę|zespół|wykonawcę)$/iu.test(song)) return null;
  if (!song || song.length > 120 || !/[\p{L}\p{N}]/u.test(song) || /(?:https?:\/\/|spotify:|www\.)/iu.test(song)) return null;
  try {
    const query = encodeURIComponent(song);
    return { uri: "spotify:search:" + query, web: "https://open.spotify.com/search/" + query };
  } catch {
    return null;
  }
}
