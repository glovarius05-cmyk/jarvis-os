import { useEffect, useId, useRef, useState } from "react";

import { approvedNoteRows, assembleNoteDraft, MAX_REVIEW_ROW_LENGTH, NOTE_REVIEW_PAGE_SIZE, noteReviewRows, type ReviewRow } from "./noteDraft";
const btn = "rounded-lg border border-j-border px-3 py-2 text-sm text-j-text disabled:opacity-50";
const input = "w-full rounded-lg border border-j-border bg-j-background p-2 text-j-text";

export function NoteDraftReview({ note, filename, onClose }: { note: string; filename: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const hintId = useId();
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const [rows, setRows] = useState(() => noteReviewRows(note));
  const [visibleRows, setVisibleRows] = useState(NOTE_REVIEW_PAGE_SIZE);
  const [draft, setDraft] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => { if (draft) resultHeading.current?.focus(); }, [draft]);
  const approved = approvedNoteRows(rows);
  const revise = (index: number, change: Partial<ReviewRow>) => {
    setRows((prev) => prev.map((row, i) => i === index ? { ...row, ...change } : row));
    setDraft("");
    setStatus("");
  };
  const assemble = () => {
    setStatus("");
    setDraft(assembleNoteDraft(filename, rows));
  };

  return <dialog ref={dialog} onClose={onClose} aria-labelledby={titleId}
    className="m-auto max-h-[90vh] w-[min(44rem,94vw)] overflow-auto rounded-xl border border-j-border bg-j-card p-5 text-j-text backdrop:bg-black/60">
    <header className="flex justify-between gap-3">
      <h2 id={titleId} className="text-lg font-semibold">Черновик из заметки</h2>
      <button className={btn} type="button" onClick={onClose}>Закрыть</button>
    </header>
    <p className="my-3 text-sm text-j-secondary">Проверь, кто, что и к какому сроку обещал. Если срока нет или он не согласован, не добавляй его. В письмо попадут только отмеченные строки. Отправки нет.</p>
    {!rows.length && <p role="status">В этой заметке нет строк для проверки.</p>}
    <div className="space-y-3">
      {rows.slice(0, visibleRows).map((row, index) => <fieldset key={index} className="space-y-2 rounded-lg border border-j-border/55 p-3">
        <legend className="px-1 text-xs">Пункт {index + 1}</legend>
        <div className="whitespace-pre-wrap break-words text-xs text-j-secondary">В заметке: {row.source}</div>
        <textarea aria-label={`Текст пункта ${index + 1}`} rows={2} maxLength={MAX_REVIEW_ROW_LENGTH} className={input}
          value={row.text} onChange={(event) => revise(index, { text: event.currentTarget.value, approved: false })} />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={row.approved} disabled={!row.text.trim() || row.text.length > MAX_REVIEW_ROW_LENGTH}
            onChange={(event) => revise(index, { approved: event.currentTarget.checked })} />
          Подтверждаю пункт {index + 1}
        </label>
        {row.text.length > MAX_REVIEW_ROW_LENGTH && <p className="text-sm text-j-secondary">Сократи пункт до {MAX_REVIEW_ROW_LENGTH} символов, чтобы подтвердить.</p>}
      </fieldset>)}
    </div>
    {rows.length > visibleRows && <div className="mt-3 flex flex-wrap items-center gap-3">
      <p className="text-sm text-j-secondary">Показано {visibleRows} из {rows.length} пунктов. Остальные пока не просмотрены.</p>
      <button type="button" className={btn} onClick={() => setVisibleRows((count) => count + NOTE_REVIEW_PAGE_SIZE)}>Показать ещё</button>
    </div>}
    <div className="my-4 flex flex-wrap items-center gap-3">
      <button type="button" aria-describedby={hintId} disabled={!approved.length} onClick={assemble}
        className="min-h-11 rounded-lg bg-amber-400 px-4 py-2 text-sm font-semibold text-zinc-950 shadow-sm transition hover:bg-amber-300 active:scale-[0.97] active:bg-amber-500 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 disabled:cursor-not-allowed disabled:bg-zinc-700 disabled:text-zinc-300 disabled:shadow-none">
        Собрать черновик
      </button>
      <p id={hintId} className="text-sm text-j-secondary" role="status">{approved.length ? `Отмечено: ${approved.length} из ${rows.length}` : "Отметь хотя бы один пункт."}</p>
    </div>
    {draft && <section className="space-y-2 rounded-xl border border-emerald-500/50 p-3">
      <h3 ref={resultHeading} tabIndex={-1} className="font-semibold text-emerald-600 dark:text-emerald-300">✓ Черновик готов</h3>
      <textarea aria-label="Готовый черновик" className={input} readOnly value={draft} rows={8} />
      <button type="button" className={btn} onClick={async () => {
        try { await navigator.clipboard.writeText(draft); setStatus("Черновик скопирован."); }
        catch { setStatus("Не удалось скопировать автоматически. Выдели текст и скопируй вручную."); }
      }}>Скопировать</button>
      <p role="status" className="text-sm">{status}</p>
    </section>}
  </dialog>;
}
