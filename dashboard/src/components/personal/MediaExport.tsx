import { useRef, useState, type MouseEvent } from "react";

import { mediaApi, PersonalRequestError, type ExportFragment, type ExportPreview, type PhotoMarker } from "../../api/personal";
import { button, field, Field, LocalDictation, panel, primary, saveDownload, Status, usePanelJob, type PanelProps } from "./workbenchUi";
import { pngPhoto, sameUtf8 } from "./mediaHelpers";

type Position = { x: number; y: number };
function Photo({ image, position, label, mark }: { image: string; position: Position | null; label: string; mark?: (position: Position) => void }) {
  function onClick(event: MouseEvent<HTMLImageElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width || !box.height) return;
    mark?.({ x: Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)),
      y: Math.min(1, Math.max(0, (event.clientY - box.top) / box.height)) });
  }
  if (!/^data:image\/png;base64,[a-zA-Z0-9+/=]+$/u.test(image)) return null;
  return <figure className="max-w-full">
    <div className="relative inline-block max-w-full align-top">
      <img src={image} alt={label || "Фото для отметки"} className={"block max-h-96 max-w-full rounded-lg" + (mark ? " cursor-crosshair" : "")} onClick={mark ? onClick : undefined} />
      {position && <span aria-hidden="true" className="pointer-events-none absolute h-5 w-5 translate-x-[-50%] translate-y-[-50%] rounded-full border-2 border-white bg-rose-600 shadow"
        style={{ left: (position.x * 100) + "%", top: (position.y * 100) + "%" }} />}
    </div>
    {label && <figcaption className="mt-1 text-sm text-j-secondary">{label}</figcaption>}
  </figure>;
}

export function PhotoPanel({ source, setBusy, setDirty, openSource }: PanelProps) {
  const [image, setImage] = useState("");
  const [position, setPosition] = useState<Position | null>(null);
  const [label, setLabel] = useState("");
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<PhotoMarker[] | null>(null);
  const [shown, setShown] = useState<Awaited<ReturnType<typeof mediaApi.photo>> | null>(null);
  const [mic, setMic] = useState(false);
  const [notice, setNotice] = useState("");
  const [locked, setLocked] = useState(false);
  const claim = useRef(false);
  const job = usePanelJob(setBusy);
  const busy = job.busy || mic;
  const note = source.note;

  function file(file: File | undefined) {
    if (!file) return;
    setNotice("");
    void job.run(() => pngPhoto(file), (result) => {
      setImage(result); setPosition(null); setDirty(true);
    });
  }

  function save() {
    if (!note || !image || !position || !label.trim() || claim.current || job.busy || locked) return;
    claim.current = true;
    void job.run(() => mediaApi.addMarker({ source: note, image, label: label.trim(), ...position }), () => {
      setNotice("Метка сохранена вместе со ссылкой на заметку.");
      setQuery(label.trim());
      setImage(""); setPosition(null); setLabel("");
      setDirty(false); claim.current = false;
    }, (err) => {
      if (err instanceof PersonalRequestError && [400, 422].includes(err.status)) { claim.current = false; return; }
      setLocked(true);
      setNotice("Сохранение не подтверждено. Найди метку по подписи; повторной отправки не будет.");
    });
  }

  function search(value: string) {
    if (!value.trim()) return;
    setShown(null); setMatches(null);
    void job.run(async () => {
      const response = await mediaApi.search(source.brain, value.trim());
      return { matches: response.matches, photo: response.matches.length === 1
        ? await mediaApi.photo(source.brain, response.matches[0].id) : null };
    }, (result) => { setMatches(result.matches); setShown(result.photo); });
  }

  return <div className="space-y-4">
    <section className={panel}>
      <h3 className="font-semibold">Найти отметку на фото</h3>
      <p className="text-j-secondary">Введи подпись или произнеси: «Покажи на фото, где установить щит». Поиск идёт только по меткам этой папки памяти.</p>
      <LocalDictation disabled={job.busy} onBusy={(value) => { setMic(value); setBusy(value); }}
        onText={(value) => { setQuery(value); setMatches(null); setShown(null); }} />
      <Field label="Подпись для поиска"><input className={field} maxLength={160} value={query} disabled={busy}
        onChange={(event) => { setQuery(event.currentTarget.value); setMatches(null); setShown(null); }} /></Field>
      <button type="button" className={button} disabled={!query.trim() || busy} onClick={() => search(query)}>Найти фото</button>
      {matches?.length === 0 && <Status>Подходящих меток нет. Попробуй точную подпись.</Status>}
      {matches && matches.length > 1 && <div className="space-y-2">
        <p className="text-j-warning">Несколько совпадений. Выбери нужное:</p>
        {matches.map((item) => <button type="button" key={item.id} disabled={busy} className={button + " mr-2 break-words text-left"}
          onClick={() => void job.run(() => mediaApi.photo(source.brain, item.id), setShown)}>
          {item.label} · {item.source.path.split("/").at(-1)}
        </button>)}
      </div>}
      {shown && <>
        <Photo image={shown.image} position={shown.marker} label={shown.marker.label} />
        <p className="text-xs text-j-secondary">Источник: {shown.marker.source.path}</p>
        {shown.source_status === "changed" && <Status>Фото сохранено, но заметка с момента отметки изменилась.</Status>}
        {shown.source_status === "missing" && <Status>Исходная заметка недоступна.</Status>}
        {shown.source_status === "current" && openSource && <button type="button" className={button} disabled={busy}
          onClick={() => openSource(shown.marker.source)}>Открыть исходную заметку</button>}
      </>}
    </section>

    {note ? <fieldset className={panel} disabled={busy || locked}>
      <legend className="px-1 font-semibold">Новая метка для заметки</legend>
      <Field label="Фото для отметки" description="JPG или PNG, до 8 МБ. Метаданные фотографии не сохраняются.">
        <input type="file" accept="image/jpeg,image/png" className={field} onChange={(event) => file(event.currentTarget.files?.[0])} />
      </Field>
      {image && <>
        <Photo image={image} position={position} label="Нажми на нужную точку снимка" mark={(value) => { setPosition(value); setDirty(true); }} />
        <div className="grid grid-cols-2 gap-2">
          {(["x", "y"] as const).map((axis) => <Field key={axis} label={axis.toUpperCase() + " (%)"}>
            <input className={field} type="number" min={0} max={100} step={0.1}
              value={position ? Math.round(position[axis] * 1000) / 10 : ""}
              onChange={(event) => {
                const value = event.currentTarget.valueAsNumber;
                if (Number.isFinite(value) && value >= 0 && value <= 100) {
                  setPosition({ ...(position ?? { x: .5, y: .5 }), [axis]: value / 100 }); setDirty(true);
                }
              }} />
          </Field>)}
        </div>
        <Field label="Подпись"><input className={field} maxLength={160} value={label} onChange={(event) => { setLabel(event.currentTarget.value); setDirty(true); }} /></Field>
        <button type="button" className={primary} disabled={!position || !label.trim()} onClick={save}>Сохранить метку</button>
      </>}
    </fieldset> : <Status>Чтобы сохранить новую отметку, открой сохранённую личную заметку и выбери «Метка на фото».</Status>}
    <Status error>{job.error}</Status>
    <Status>{job.busy ? "Обрабатываю…" : notice}</Status>
  </div>;
}

export function ExportPanel({ source, setBusy }: PanelProps) {
  const [fragments, setFragments] = useState<ExportFragment[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<ExportPreview & { ids: string[] } | null>(null);
  const [notice, setNotice] = useState("");
  const job = usePanelJob(setBusy);
  const note = source.note;

  if (!note) return <Status>Открой сохранённую личную заметку. Только явным образом выбранные фрагменты попадут в файл.</Status>;

  function choose(id: string, checked: boolean) {
    const next = new Set(selected);
    if (checked) next.add(id); else next.delete(id);
    setSelected(next); setPreview(null); setNotice(""); job.setError("");
  }

  return <section className={panel}>
    <h3 className="font-semibold">Клиентский экспорт</h3>
    <p className="text-j-secondary">Отметь только то, что можно отдать клиенту. Технические строки и ссылки исключены; проверь, нет ли в тексте личных сведений. Перед скачиванием покажу точный текст.</p>
    <button type="button" className={button} disabled={job.busy} onClick={() => {
      setFragments(null); setSelected(new Set()); setNotice(""); setPreview(null);
      void job.run(() => mediaApi.fragments(note), ({ fragments }) => setFragments(fragments));
    }}>Загрузить фрагменты</button>
    {fragments?.length === 0 && <Status>Нет фрагментов, подходящих для клиентского экспорта.</Status>}
    {fragments && fragments.length > 0 && <fieldset className="max-h-72 space-y-2 overflow-auto" disabled={job.busy}>
      <legend className="mb-1 font-medium">Фрагменты заметки</legend>
      {fragments.map((item, index) => <label key={item.id} className="flex items-start gap-2 rounded-lg border border-j-border p-2">
        <input type="checkbox" className="mt-1" checked={selected.has(item.id)} aria-label={"Выбрать фрагмент " + (index + 1)}
          onChange={(event) => choose(item.id, event.currentTarget.checked)} />
        <span className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{item.text}</span>
      </label>)}
    </fieldset>}
    <button type="button" className={button} disabled={job.busy || !selected.size || Boolean(preview)} onClick={() => {
      const ids = fragments?.filter((item) => selected.has(item.id)).map((item) => item.id) ?? [];
      setNotice("");
      void job.run(() => mediaApi.preview(note, ids), (result) => setPreview({ ...result, ids }));
    }}>Предпросмотр экспорта</button>
    {preview && <div className={panel}>
      <Field label="Точный текст клиентского файла">
        <textarea className={field} readOnly spellCheck={false} rows={Math.min(12, Math.max(3, preview.text.split("\n").length))} value={preview.text} />
      </Field>
      <button type="button" className={primary} disabled={job.busy || !preview.text} onClick={() => {
        void job.run(async () => {
          const blob = await mediaApi.export(note, preview.ids, preview.sha256);
          if (!sameUtf8(preview.text, new Uint8Array(await blob.arrayBuffer()))) {
            throw new PersonalRequestError("Файл отличается от предпросмотра. Скачивание остановлено.", 409);
          }
          return blob;
        }, (file) => { saveDownload(file, "client.txt"); setNotice("Скачан только текст предпросмотра."); }, () => setPreview(null));
      }}>Скачать клиентский текст</button>
    </div>}
    <Status error>{job.error}</Status>
    <Status>{job.busy ? "Проверяю…" : notice}</Status>
  </section>;
}
