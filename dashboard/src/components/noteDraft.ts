export const NOTE_REVIEW_PAGE_SIZE = 20;
export const MAX_REVIEW_ROW_LENGTH = 600;

export type ReviewRow = { source: string; text: string; approved: boolean };

/** Prepare review candidates only. Nothing here infers a person, agreement, or deadline. */
export function noteReviewRows(note: string): ReviewRow[] {
  const body = note.replace(/^\uFEFF?---\r?\n[\s\S]*?^(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/m, (match, offset: number) => offset === 0 ? "" : match);
  return body.replace(/<!--[\s\S]*?-->/g, "").split("\n")
    .map((line) => line.trim())
    .filter((line) => line && !/^(?:#{1,6}(?:\s|$)|>)/.test(line) && !/^(?:---+|\*\*\*+|```.*)$/.test(line))
    .flatMap((line) => line.replace(/^(?:[-*+]\s+|\d+[.)]\s+)/, "").split(/(?<=[.!?])\s+(?=\p{Lu})/u))
    .filter(Boolean)
    .map((source) => ({ source, text: source, approved: false }));
}

export function approvedNoteRows(rows: ReviewRow[]): ReviewRow[] {
  return rows.filter((row) => row.approved && row.text.trim() && row.text.length <= MAX_REVIEW_ROW_LENGTH);
}

export function assembleNoteDraft(filename: string, rows: ReviewRow[]): string {
  const approved = approvedNoteRows(rows);
  if (!approved.length) return "";
  const title = filename.replace(/\.(?:md|markdown|txt)$/i, "").replace(/\s+/g, " ").trim().slice(0, 150) || "Заметка";
  return `Тема: Итоги встречи: ${title}\n\nДобрый день!\n\nПодтверждённые договорённости:\n${approved.map(({ text }) => "- " + text.trim().replace(/\s+/g, " ")).join("\n")}\n`;
}
