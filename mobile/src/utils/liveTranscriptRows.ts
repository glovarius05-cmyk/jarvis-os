export type TranscriptRole = "user" | "assistant" | "tool" | "system";
export type TranscriptLine = { id: string; role: TranscriptRole; text: string };
const ROW_LIMIT = 41;
const ROW_CHARS = 12000;

/** The provider owns word boundaries. Keep raw deltas, including whitespace. */
export function pushLiveTranscript(
  rows: readonly TranscriptLine[], turn: number, role: "user" | "assistant", delta: string,
): TranscriptLine[] {
  const id = "live:" + turn + ":" + role;
  const i = rows.findIndex(row => row.id === id);
  if (i < 0) return [...rows.slice(1 - ROW_LIMIT), { id, role, text: delta.slice(0, ROW_CHARS) }];
  return rows.map((row, index) => index === i
    ? { ...row, text: (row.text + delta).slice(0, ROW_CHARS) }
    : row);
}
