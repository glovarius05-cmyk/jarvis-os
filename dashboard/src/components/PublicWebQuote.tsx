type WebQuote = { text: string; source: string };

export function readPublicWebQuote(value: unknown): WebQuote | null {
  if (!value || typeof value !== "object") return null;
  const { text, source } = value as Record<string, unknown>;
  if (typeof text !== "string" || !text.trim() || text.length > 640 ||
      typeof source !== "string" || !/^https?:\/\//i.test(source) || /[\s\\<>\u0000-\u001f\u007f]/u.test(source)) return null;
  try {
    const url = new URL(source);
    if (!url.hostname || url.username || url.password || url.search || url.hash) return null;
    return { text, source: url.href };
  } catch {
    return null;
  }
}

export function PublicWebQuote({ quote }: { quote: WebQuote }) {
  return (
    <div className="space-y-2 break-words text-sm leading-relaxed text-zinc-200">
      <p>Выдержка по запросу:</p>
      <blockquote className="whitespace-pre-wrap border-l-2 border-sky-800 pl-3">{quote.text}</blockquote>
      <p>Источник: <a href={quote.source} target="_blank" rel="noopener noreferrer"
        className="break-all text-sky-300 underline underline-offset-2">{quote.source}</a></p>
    </div>
  );
}
