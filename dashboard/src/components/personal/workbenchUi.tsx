import { cloneElement, useEffect, useId, useRef, useState, type ReactElement, type ReactNode } from "react";
import { Mic, Square } from "lucide-react";

import { api } from "../../api/client";
import { PersonalRequestError, type Citation, type NoteRef } from "../../api/personal";

export const field = "block w-full min-w-0 rounded-lg border border-j-border bg-j-background px-3 py-2 text-sm text-j-text disabled:opacity-80";
export const button = "inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-j-border px-3 py-2 font-medium outline-offset-2 transition active:scale-[.98] focus-visible:outline-2 focus-visible:outline-j-focus disabled:cursor-not-allowed disabled:opacity-50";
export const primary = button + " border-transparent bg-j-brand text-j-on-brand";
export const panel = "space-y-3 rounded-xl border border-j-border p-3 sm:p-4";
export type WorkbenchSource = { text: string; brain: string; note?: NoteRef };
export type WorkbenchLink = Citation | NoteRef;
export type PanelProps = { source: WorkbenchSource; setBusy: (value: boolean) => void; setDirty: (value: boolean) => void; openSource?: (source: WorkbenchLink) => void };

export function Status({ error, children }: { error?: boolean; children: ReactNode }) {
  return children ? <p role={error ? "alert" : "status"} className={error ? "text-j-danger" : "text-j-secondary"}>{children}</p> : null;
}

export function Field({ label, description, invalid = false, children }: {
  label: string; description?: string; invalid?: boolean; children: ReactElement<{ id?: string; "aria-describedby"?: string }>;
}) {
  const id = useId();
  const descriptionId = id + "-help";
  return <div className="min-w-0 space-y-1">
    <label htmlFor={id} className={invalid ? "font-medium text-j-warning" : "font-medium"}>{label}</label>
    {cloneElement(children, { id, ...(description && { "aria-describedby": descriptionId }) })}
    {description && <small id={descriptionId} className={invalid ? "text-j-warning" : "text-j-secondary"}>{description}</small>}
  </div>;
}

export function usePanelJob(setBusy: PanelProps["setBusy"]) {
  const running = useRef(false);
  const [busy, setLocalBusy] = useState(false);
  const [error, setError] = useState("");
  async function run<T>(job: () => Promise<T>, success: (result: T) => void,
    onError?: (error: unknown) => void): Promise<void> {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setLocalBusy(true);
    setError("");
    try { success(await job()); }
    catch (err) {
      setError(err instanceof PersonalRequestError && err.message ? err.message : "Не удалось завершить действие. Данные в форме сохранены.");
      onError?.(err);
    } finally {
      running.current = false;
      setBusy(false);
      setLocalBusy(false);
    }
  }
  return { run, busy, error, setError };
}

export function LocalDictation({ disabled, onText, onBusy }: { disabled?: boolean; onText: (text: string) => void; onBusy: (value: boolean) => void }) {
  const active = useRef<MediaRecorder | null>(null);
  const inFlight = useRef(false);
  const live = useRef(false);
  const timer = useRef<number | null>(null);
  const [state, setState] = useState<"idle" | "starting" | "recording" | "recognizing">("idle");
  const [error, setError] = useState("");
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      if (timer.current !== null) window.clearTimeout(timer.current);
      active.current?.stream.getTracks().forEach((track) => track.stop());
      active.current = null;
    };
  }, []);

  function finish(message = "") {
    inFlight.current = false;
    if (!live.current) return;
    setError(message);
    setState("idle");
    onBusy(false);
  }

  async function dictate() {
    if (active.current?.state === "recording") {
      active.current.stop();
      return;
    }
    if (disabled || inFlight.current) return;
    inFlight.current = true;
    onBusy(true);
    setState("starting");
    setError("");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!live.current) { stream.getTracks().forEach((track) => track.stop()); return; }
      const media = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      active.current = media;
      media.ondataavailable = ({ data }) => { if (data.size) chunks.push(data); };
      media.onerror = () => {
        media.stream.getTracks().forEach((track) => track.stop());
        active.current = null;
        finish("Запись прервалась. Продолжи вручную.");
      };
      media.onstop = async () => {
        if (timer.current !== null) window.clearTimeout(timer.current);
        media.stream.getTracks().forEach((track) => track.stop());
        if (active.current !== media || !live.current) return;
        active.current = null;
        setState("recognizing");
        try {
          const mime = media.mimeType || chunks[0]?.type || "audio/webm";
          const ext = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
          const result = await api.transcribeAudio(new Blob(chunks, { type: mime }), "workbench." + ext, "ru", true);
          if (!result.text.trim()) throw new Error("No speech");
          if (live.current) onText(result.text.trim());
          finish();
        } catch { finish("Речь не распознана локально. Можно ввести текст вручную."); }
      };
      media.start();
      timer.current = window.setTimeout(() => { if (media.state === "recording") media.stop(); }, 60_000);
      setState("recording");
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      active.current = null;
      finish("Микрофон недоступен. Разреши его в браузере или введи текст.");
    }
  }

  return <div className="flex flex-wrap items-center gap-2">
    <button type="button" className={button + (state === "recording" ? " text-j-danger" : " text-j-accent")}
      aria-pressed={state === "recording"} disabled={state === "starting" || state === "recognizing" || (disabled && state !== "recording")}
      onClick={() => void dictate()}>
      {state === "recording" ? <Square size={15} /> : <Mic size={15} />}
      {state === "starting" ? "Подключаю микрофон…" : state === "recording" ? "Остановить запись" : state === "recognizing" ? "Распознаю…" : "Диктовать"}
    </button>
    <span className="text-xs text-j-secondary">Локально, до 60 секунд</span>
    <Status error>{error}</Status>
  </div>;
}

export async function imageBase64(file: File, maxBytes = 8 * 1024 * 1024): Promise<string> {
  if (!file.size || file.size > maxBytes || !["image/jpeg", "image/png"].includes(file.type)) {
    throw new PersonalRequestError("Выбери JPG или PNG до " + maxBytes / (1024 * 1024) + " МБ.", 400);
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  const parts: string[] = [];
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    parts.push(String.fromCharCode(...bytes.subarray(offset, offset + 0x8000)));
  }
  return btoa(parts.join(""));
}

export function saveDownload(value: Blob, filename: string) {
  const url = URL.createObjectURL(value);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export function Reference({ item, onOpen }: { item: Citation; onOpen?: (item: Citation) => void }) {
  const label = item.path.split("/").at(-1) + " · строка " + item.line;
  return <figure className="my-1 border-l-2 border-j-border pl-2 text-xs text-j-secondary">
    <blockquote className="break-words">{item.quote}</blockquote>
    <figcaption>{onOpen
      ? <button type="button" className="text-left text-j-accent underline underline-offset-2" title={item.path} onClick={() => onOpen(item)}>{label}</button>
      : label}</figcaption>
  </figure>;
}
