import { useEffect, useId, useRef, useState } from "react";
import { Camera, ClipboardList, FileText, LockKeyhole, Receipt, Scissors } from "lucide-react";

import { EstimatePanel, ReceiptPanel } from "./EstimateReceipt";
import { KnowledgePanel } from "./Knowledge";
import { ExportPanel, PhotoPanel } from "./MediaExport";
import { button, primary, type PanelProps, type WorkbenchLink, type WorkbenchSource } from "./workbenchUi";

const tabs = [
  { id: "estimate", label: "Смета", Icon: ClipboardList },
  { id: "receipt", label: "Чек", Icon: Receipt },
  { id: "knowledge", label: "Досье и задачи", Icon: FileText },
  { id: "photo", label: "Метка на фото", Icon: Camera },
  { id: "export", label: "Клиентский экспорт", Icon: Scissors },
] as const;
type Page = (typeof tabs)[number]["id"];

export function PersonalWorkbench({ source, onClose, onOpenSource }: {
  source: WorkbenchSource; onClose: () => void; onOpenSource?: (source: WorkbenchLink) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const busyRef = useRef(false);
  const dirtyRef = useRef(false);
  const [active, setActive] = useState<Page>("estimate");
  const [busy, setBusy] = useState(false);
  const [discard, setDiscard] = useState<(() => void) | null>(null);
  const alive = useRef(false);

  useEffect(() => {
    alive.current = true;
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
    return () => { alive.current = false; };
  }, []);

  function navigate(action: () => void) {
    if (busyRef.current || discard) return;
    if (dirtyRef.current) { setDiscard(() => action); return; }
    action();
  }

  const panelProps: PanelProps = {
    source,
    setBusy: (value) => { busyRef.current = value; setBusy(value); },
    setDirty: (value) => { dirtyRef.current = value; },
    openSource: onOpenSource ? (citation) => navigate(() => onOpenSource(citation)) : undefined,
  };

  function cancel() { navigate(onClose); }

  return <dialog aria-labelledby={titleId} ref={dialog} onCancel={(event) => { event.preventDefault(); cancel(); }}
    onClose={() => { if (alive.current && dialog.current?.isConnected && !dialog.current.open) dialog.current.showModal(); }}
    onKeyDown={(event) => { event.stopPropagation(); if (event.key === "Escape") { event.preventDefault(); cancel(); } }}
    className="m-auto max-h-[92vh] w-[min(50rem,94vw)] overflow-auto rounded-2xl border border-j-border bg-j-card p-4 text-sm text-j-text shadow-xl backdrop:bg-black/65 sm:p-6">
    <header className="flex items-start justify-between gap-2">
      <div>
        <h2 id={titleId} className="text-lg font-semibold">Работа с заметкой</h2>
        <p className="mt-1 flex gap-1 text-xs text-j-secondary"><LockKeyhole size={14} /> Локальная обработка. Действия выполняются только по кнопке.</p>
        {source.note && <p className="mt-1 text-xs text-j-secondary">Источник: {source.note.path}</p>}
      </div>
      <button className={button} type="button" disabled={busy || Boolean(discard)} onClick={cancel}>Закрыть</button>
    </header>
    <nav className="my-4 flex flex-wrap gap-2" aria-label="Действия с заметкой">
      {tabs.map(({ id, label, Icon }) => <button key={id} type="button" className={button + (active === id ? " bg-j-brand/15 text-j-accent" : "")}
        aria-pressed={active === id} disabled={busy || Boolean(discard)}
        onClick={() => { if (active !== id) navigate(() => setActive(id)); }}><Icon size={15} />{label}</button>)}
    </nav>
    {discard && <section className="my-3 rounded-lg border border-j-warning p-3" role="alert">
      <p>В этом разделе есть несохранённый черновик. При выходе он закроется.</p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={primary} onClick={() => setDiscard(null)}>Остаться</button>
        <button type="button" className={button} onClick={() => {
          dirtyRef.current = false; setDiscard(null); discard();
        }}>Выйти без сохранения</button>
      </div>
    </section>}
    <div inert={Boolean(discard)}>
      {active === "estimate" && <EstimatePanel {...panelProps} />}
      {active === "receipt" && <ReceiptPanel {...panelProps} />}
      {active === "knowledge" && <KnowledgePanel {...panelProps} />}
      {active === "photo" && <PhotoPanel {...panelProps} />}
      {active === "export" && <ExportPanel {...panelProps} />}
    </div>
  </dialog>;
}
