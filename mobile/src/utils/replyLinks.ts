export type ReplySegment = { text: string; url?: string };

const RAW_FILE = "/api/brain/raw?";
const DESTINATION = /^(?:https?:\/\/|\/api\/brain\/raw\?)/i;
const AUTHORITY = /^https?:\/\/([^/?#]+)/i;
const UNSAFE = /[\s\\\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u;

function safeHttpUrl(value: string): boolean {
  const authority = AUTHORITY.exec(value)?.[1];
  if (!authority || /[@%]/.test(authority) || UNSAFE.test(value)) return false;
  try {
    const parsed = new URL(value);
    return (parsed.protocol === "https:" || parsed.protocol === "http:") && Boolean(parsed.hostname);
  } catch {
    return false;
  }
}

function resolveReplyUrl(value: string, baseUrl: string): string | undefined {
  if (safeHttpUrl(value)) return value;
  if (!value.startsWith(RAW_FILE) || UNSAFE.test(value) || value.includes("#")) return;
  // Allow only the internal file endpoint, never arbitrary relative paths or browser schemes.
  const origin = AUTHORITY.exec(baseUrl)?.[0];
  if (origin && safeHttpUrl(origin)) return origin + value;
}

function trimBareUrl(value: string): string {
  let balance = 0;
  for (const c of value) {
    if (c === "(") balance++;
    if (c === ")") balance--;
  }
  let end = value.length;
  while (end > 0) {
    const tail = value[end - 1];
    if (/[.,;:!?\]}»”’*]/.test(tail)) end--;
    else if (tail === ")" && balance < 0) {
      end--;
      balance++;
    } else break;
  }
  return value.slice(0, end);
}

// Match complete Markdown links before bare URLs, including invalid Markdown
// destinations so their contents aren't independently turned into links.
const INLINE = /(`+[^`\n]*`+|!?\[[^\]\n]+\]\((?:[^\s()]|\([^\s()]*\))*\)|<[^\s<>]*>|(?:https?:\/\/|\/api\/brain\/raw\?)[^\s<>"'`]+)/gi;
const MARKDOWN = /^\[([^\]\n]+)\]\(([^\n]*)\)$/;

function inlineSegments(content: string, baseUrl: string): ReplySegment[] {
  const segments: ReplySegment[] = [];
  let cursor = 0;
  for (const match of content.matchAll(INLINE)) {
    const raw = match[0];
    const index = match.index!;
    if (cursor < index) segments.push({ text: content.slice(cursor, index) });
    cursor = index + raw.length;

    const markdown = MARKDOWN.exec(raw);
    const autolink = raw.startsWith("<") && raw.endsWith(">") ? raw.slice(1, -1) : undefined;
    const bare = DESTINATION.test(raw) && (index === 0 || /[\s(\[{*:«“]/u.test(content[index - 1]))
      ? trimBareUrl(raw)
      : undefined;
    const markdownUrl = markdown?.[2];
    const target = markdownUrl?.startsWith("<") && markdownUrl.endsWith(">")
      ? markdownUrl.slice(1, -1)
      : markdownUrl ?? autolink ?? bare;
    const escaped = index > 0 && content[index - 1] === "\\";
    const url = target && !escaped ? resolveReplyUrl(target, baseUrl) : undefined;
    if (!url) {
      segments.push({ text: raw });
      continue;
    }
    segments.push({ text: markdown?.[1] ?? target!, url });
    if (bare && bare.length < raw.length) segments.push({ text: raw.slice(bare.length) });
  }
  if (cursor < content.length) segments.push({ text: content.slice(cursor) });
  return segments;
}

export function splitReplyLinks(content: string, baseUrl: string): ReplySegment[] {
  // Leave URLs in both complete and in-progress code fences as inert text.
  return content.split(/(```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$))/g)
    .flatMap(block => block.startsWith("```") || block.startsWith("~~~")
      ? [{ text: block }]
      : inlineSegments(block, baseUrl));
}
