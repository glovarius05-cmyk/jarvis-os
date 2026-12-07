import { useUiLabels } from "../i18n/ui";
import { Fragment, useState } from "react";
import { Check, Copy, Download } from "lucide-react";

function safeHref(raw: string): string | null {
  const value = raw.trim();
  if (!value || /[\s\u0000-\u001f\u007f\\]/u.test(value)) return null;
  if (value.startsWith("/api/brain/raw?")) return value;
  if (!/^https?:\/\//i.test(value)) return null;
  try {
    const url = new URL(value);
    return url.hostname && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

const inlineTokens = /(\x60[^\x60]+\x60|\*\*[^*]+\*\*|\[[^\[\]]+\]\((?:<[^<>\s]+>|[^\s()]+(?:\([^\s()]*\)[^\s()]*)*)\)|<(?:https?:\/\/|\/api\/brain\/raw\?)[^<>\s]+>|(?:https?:\/\/|\/api\/brain\/raw\?)[^\s<>"'\x60()\[\]{}*]+)/gi;

function renderInline(line: string): import("react").ReactNode[] {
  const link = (href: string, label: string) => (
    <a href={href} target={href.startsWith("/") ? undefined : "_blank"}
       rel={href.startsWith("/") ? undefined : "noopener noreferrer"}
       className="break-all text-sky-300 underline underline-offset-2 hover:text-sky-200">{label}</a>
  );
  return line.split(inlineTokens).map((part, idx) => {
    if (part.charCodeAt(0) === 96 && part.charCodeAt(part.length - 1) === 96 && part.length > 2) {
      const body = part.slice(1, -1);
      const href = safeHref(body);
      return <code key={idx} className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[0.85em] text-amber-300">{href ? link(href, body) : body}</code>;
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx} className="font-semibold text-zinc-50">{renderInline(part.slice(2, -2))}</strong>;
    }
    const explicit = /^\[([^\[\]]+)\]\((.*)\)$/u.exec(part);
    if (explicit) {
      const href = safeHref(explicit[2].replace(/^<(.*)>$/u, "$1"));
      return <Fragment key={idx}>{href ? link(href, explicit[1]) : part}</Fragment>;
    }
    const angled = part.startsWith("<") && part.endsWith(">");
    const raw = angled ? part.slice(1, -1) : part.replace(/[.,;:!?]+$/u, "");
    const href = safeHref(raw);
    return <Fragment key={idx}>{href ? <>{link(href, raw)}{!angled && part.slice(raw.length)}</> : part}</Fragment>;
  });
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const ui = useUiLabels();
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    void navigator.clipboard?.writeText(code);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  const handleDownload = () => {
    const raw = (lang || "").toLowerCase().trim();
    const extMap: Record<string, string> = {
      python: "py",
      py: "py",
      javascript: "js",
      js: "js",
      typescript: "ts",
      ts: "ts",
      json: "json",
      markdown: "md",
      md: "md",
      shell: "sh",
      bash: "sh",
      sh: "sh",
      zsh: "sh",
      html: "html",
      css: "css",
      sql: "sql",
      yaml: "yaml",
      yml: "yaml",
      text: "txt",
      txt: "txt",
    };
    const ext = extMap[raw] || (raw.length <= 4 && /^[a-z0-9]+$/.test(raw) ? raw : "txt");
    const filename = `jarvis_file_${Date.now()}.${ext}`;
    const blob = new Blob([code], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="my-2 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-950">
      <div className="flex items-center justify-between border-b border-zinc-800 px-3 py-1 text-xs text-zinc-400">
        <span className="font-mono">{lang || "code"}</span>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleDownload}
            className="flex items-center gap-1 text-zinc-400 hover:text-sky-300 transition"
            title={ui("Скачать файл на компьютер")}
          >
            <Download className="h-3.5 w-3.5" />
            <span>{ui("Скачать")}</span>
          </button>
          <button
            type="button"
            onClick={handleCopy}
            className="flex items-center gap-1 text-zinc-400 hover:text-zinc-200 transition"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
        </div>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-xs leading-relaxed text-zinc-200">
        <code>{code}</code>
      </pre>
    </div>
  );
}

export function MarkdownText({ content, document = false }: { content: string; document?: boolean }) {
  const segments = content.split(/(```[\s\S]*?```)/g);

  return (
    <div className={document ? "space-y-4 break-words text-[15px] leading-7 text-j-text" : "space-y-2 text-sm leading-relaxed text-zinc-200"}>
      {segments.map((seg, i) => {
        if (seg.startsWith("```") && seg.endsWith("```")) {
          const inner = seg.slice(3, -3);
          const firstNewline = inner.indexOf("\n");
          const lang = firstNewline >= 0 ? inner.slice(0, firstNewline).trim() : "";
          const code = firstNewline >= 0 ? inner.slice(firstNewline + 1) : inner;
          return <CodeBlock key={i} lang={lang} code={code} />;
        }

        const lines = (document ? seg.replace(/<!--[^]*?(?:-->|$)/g, "") : seg).split("\n");
        return (
          <div key={i} className="space-y-1.5">
            {lines.map((line, j) => {
              if (!line.trim()) return <div key={j} className="h-1" />;
              if (document && line.startsWith("# ")) {
                return <h2 key={j} className="mb-4 mt-2 text-2xl font-semibold leading-tight tracking-tight text-j-text sm:text-3xl">{renderInline(line.slice(2))}</h2>;
              }
              if (line.startsWith("### ")) {
                return (
                  <h4 key={j} className={document ? "pt-3 text-base font-semibold text-j-text" : "pt-1 text-sm font-semibold text-zinc-50"}>
                    {renderInline(line.slice(4))}
                  </h4>
                );
              }
              if (line.startsWith("## ")) {
                return (
                  <h3 key={j} className={document ? "pt-4 text-xl font-semibold text-j-text" : "pt-1 text-base font-semibold text-zinc-50"}>
                    {renderInline(line.slice(3))}
                  </h3>
                );
              }
              if (line.startsWith("- ") || line.startsWith("* ")) {
                return (
                  <div key={j} className="flex gap-2 pl-2">
                    <span className="text-amber-400">•</span>
                    <span className="flex-1">{renderInline(line.slice(2))}</span>
                  </div>
                );
              }
              return <p key={j}>{renderInline(line)}</p>;
            })}
          </div>
        );
      })}
    </div>
  );
}
