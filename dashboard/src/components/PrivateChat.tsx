import { useEffect, useRef, useState } from "react";
import { LockKeyhole } from "lucide-react";
import { api } from "../api/client";

export function PrivateChat({ t }: { t: (key: string) => string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const active = useRef<AbortController | null>(null);
  const [text, setText] = useState("");
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => () => {
    active.current?.abort();
    active.current = null;
  }, []);

  function clear() {
    active.current?.abort();
    active.current = null;
    setBusy(false);
    setText("");
    setAnswer("");
    setError("");
  }

  async function send() {
    if (!text.trim() || active.current) return;
    const request = new AbortController();
    active.current = request;
    setBusy(true);
    setError("");
    setAnswer("");
    try {
      const result = await api.privateChat(text, request.signal);
      if (active.current === request) {
        setAnswer(result.answer);
        setText("");
      }
    } catch {
      if (active.current === request) setError(t("chat.private.failure"));
    } finally {
      if (active.current === request) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <div className="border-b border-zinc-800 px-3 py-1 md:px-5">
      <button type="button" onClick={() => dialog.current?.showModal()} className="flex min-h-9 w-full items-center justify-center gap-1.5 rounded-md border border-emerald-600/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400">
        <LockKeyhole className="h-4 w-4" />{t("chat.private.title")}
      </button>
      <dialog ref={dialog} aria-labelledby="private-chat-title" onClose={clear} className="m-auto max-h-[85vh] w-[min(92vw,36rem)] rounded-xl border border-emerald-800 bg-zinc-950 p-5 text-zinc-100 backdrop:bg-black/70">
        <div className="flex justify-between gap-4">
          <h2 id="private-chat-title" className="font-semibold">{t("chat.private.title")}</h2>
          <button type="button" onClick={() => { clear(); dialog.current?.close(); }} className="text-sm text-zinc-400">{t("chat.private.close")}</button>
        </div>
        <p className="my-2 text-sm text-zinc-400">{t("chat.private.help")}</p>
        <form onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <textarea aria-label={t("chat.private.input")} disabled={busy} value={text} onChange={(e) => setText(e.target.value)} maxLength={12000} autoComplete="off" spellCheck={false} className="min-h-28 w-full rounded border border-zinc-700 bg-zinc-900 p-2" />
          <button type="submit" disabled={busy || !text.trim()} className="mt-2 rounded bg-emerald-700 px-3 py-2 text-sm disabled:opacity-50">
            {busy ? t("chat.private.busy") : t("chat.private.send")}
          </button>
        </form>
        {error && <p role="alert" className="mt-3 text-sm text-red-300">{error}</p>}
        {answer && <pre aria-live="polite" className="mt-3 whitespace-pre-wrap break-words font-sans text-sm">{answer}</pre>}
      </dialog>
    </div>
  );
}
