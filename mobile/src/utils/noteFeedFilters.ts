import type { PersonalNoteFilters } from "../types/api";

export function noteDayRange(value: string): { from: number; before: number } | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
  if (!match) return null;
  const [year, month, day] = match.slice(1).map(Number);
  if (year < 1970 || year >= 9999) return null;
  const start = new Date(year, month - 1, day);
  if (start.getFullYear() !== year || start.getMonth() !== month - 1 || start.getDate() !== day || start.getTime() < 0) return null;
  return { from: start.getTime() / 1000, before: new Date(year, month - 1, day + 1).getTime() / 1000 };
}

export function noteFeedQuery(brain: string, filters: PersonalNoteFilters, offset: number): string {
  const day = filters.day ? noteDayRange(filters.day) : undefined;
  if (filters.day && !day) throw new Error("Invalid note date");
  return new URLSearchParams({
    brain, q: filters.q.trim(), tag: filters.tag.trim(), view: filters.view, offset: String(offset), open_tasks: String(filters.open_tasks),
    ...(day ? { created_from: String(day.from), created_before: String(day.before) } : {}),
  }).toString();
}
