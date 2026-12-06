export interface AndroidContactNumber {
  contactId: string;
  name: string;
  phone: string;
  label: string;
}

const PHONE = /^\+?\d{7,15}$/;
const MAX_RESULTS = 30;

export function contactNameTokens(input: string): string[] {
  return input.normalize("NFC").toLowerCase().replace(/ё/g, "е").match(/\p{L}+/gu) || [];
}

// Fold common Russian grammatical endings and keep a small explicit nickname set.
function nameStem(token: string): string {
  return /^[а-я]{4,}$/u.test(token) ? token.replace(/(?:ого|ему|ому|ой|ую|[аеёиуыюяйь])$/u, "") : token;
}
const ALIASES = [
  ["александр", "саш", "сан", "шур"],
  ["алексей", "алексе", "леш"],
  ["владимир", "владзимир", "вов", "волод"],
  ["дмитрий", "дмитри", "дим"],
  ["михаил", "миш"],
  ["николай", "никола", "кол"],
  ["сергей", "серге", "сереж"],
  ["евгений", "евгени", "жен"],
  ["екатерин", "кат"],
  ["елена", "елен", "лен"],
  ["олег", "олеж"],
  ["лев", "льв"],
];

function aliasesFor(token: string): string[] {
  const stem = nameStem(token);
  return ALIASES.find(group => group.includes(token) || group.includes(stem)) || [];
}

export function contactLookupFilters(name: string): string[] {
  const tokens = contactNameTokens(name).filter(t => t.length >= 2).slice(0, 4);
  const cores = tokens.flatMap(token => [token, nameStem(token)]);
  const aliases = tokens.flatMap(aliasesFor);
  return [...new Set([...cores, ...aliases])].filter(part => part.length >= 2 && part.length <= 75).slice(0, 8);
}

function tokenScore(query: string, name: string): number {
  if (name === query) return 6;
  const q = nameStem(query), n = nameStem(name);
  if (q.length >= 3 && n === q) return 5;
  if (aliasesFor(query).some(alias => aliasesFor(name).includes(alias))) return 3;
  if (query.length >= 3 && name.startsWith(query)) return 2;
  return 0;
}

function label(value: unknown, max: number): string {
  return typeof value === "string" ? value.replace(/[\p{Cc}\u202a-\u202e\u2066-\u2069]/gu, "").trim().slice(0, max) : "";
}

export function rankContactNumbers(name: string, raw: unknown): AndroidContactNumber[] {
  const query = contactNameTokens(name);
  if (query.length === 0 || !Array.isArray(raw)) return [];
  const matches: Array<{ score: number; entry: AndroidContactNumber }> = [];
  const seen = new Set<string>();
  for (const row of raw.slice(0, 240)) {
    if (!row || typeof row !== "object") continue;
    const phone = typeof row.phone === "string" ? row.phone : "";
    const contactId = typeof row.contactId === "string" ? row.contactId : "";
    const displayName = label(row.name, 100);
    if (!PHONE.test(phone) || !/^\d{1,20}$/.test(contactId) || !displayName) continue;
    const key = contactId + ":" + phone;
    if (seen.has(key)) continue;
    const tokens = contactNameTokens(displayName);
    const scores = query.map(q => Math.max(0, ...tokens.map(token => tokenScore(q, token))));
    if (scores.some((score) => score === 0)) continue;
    seen.add(key);
    matches.push({ score: scores.reduce((sum, score) => sum + score, 0),
      entry: { contactId, name: displayName, phone, label: label(row.label, 64) } });
  }
  return matches.sort((a, b) => b.score - a.score || a.entry.name.localeCompare(b.entry.name, "ru"))
    .slice(0, MAX_RESULTS).map(({ entry }) => entry);
}

export type ContactLookup =
  | { kind: "dial"; name: string }
  | { kind: "sms"; name: string; message: string };

export function actionForContact(lookup: ContactLookup, selected: AndroidContactNumber) {
  if (!PHONE.test(selected.phone)) return null;
  return lookup.kind === "dial"
    ? { kind: "dial" as const, phone: selected.phone }
    : { kind: "sms" as const, phone: selected.phone, message: lookup.message };
}
