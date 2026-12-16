import { useEffect, useId, useRef, useState } from "react";

import { api } from "../../api/client";
import { PersonalNoteForm } from "../PersonalNoteForm";
import { dictationNoteSaveError, draftNoteFromDictation, type PersonalNoteDraft } from "../personalNoteDraft";
import { estimateApi, knowledgeApi, PersonalRequestError, type EstimateInput, type EstimatePreview, type Knowledge, type ReceiptFields, type ReceiptPreview } from "../../api/personal";
import { rowCurrencies } from "../voiceRow";
import { button, field, Field, imageBase64, LocalDictation, panel, primary, Reference, saveDownload, Status, usePanelJob, type PanelProps } from "./workbenchUi";

const emptyItem = { name: "", quantity: "", price: "" };
const blankEstimate = { client: "", currency: "", items: [emptyItem] };
const receiptLabels: Record<keyof ReceiptFields, string> = {
  merchant: "Продавец", date: "Дата чека", amount: "Сумма чека", currency: "Валюта чека",
};

function issues(messages: string[]) {
  return messages.length > 0 && <ul className="list-inside list-disc text-j-warning" role="status">
    {messages.map((message, index) => <li key={index}>{message}</li>)}
  </ul>;
}

export function EstimatePanel({ source, setBusy, setDirty, openSource }: PanelProps) {
  const [text, setText] = useState(() => !source.note && source.text.length <= 4000 ? source.text : "");
  const [appliedDescription, setAppliedDescription] = useState("");
  const [noteDraft, setNoteDraft] = useState<PersonalNoteDraft | null>(null);
  const [savedNotePath, setSavedNotePath] = useState("");
  const noteEntry = useRef<HTMLButtonElement>(null);
  const [draft, setDraft] = useState<EstimateInput>(blankEstimate);
  const [checked, setChecked] = useState<EstimatePreview | null>(null);
  const [mic, setMic] = useState(false);
  const [comparison, setComparison] = useState<Pick<Knowledge, "lessons" | "warnings"> | null>(null);
  const [notice, setNotice] = useState("");
  const [action, setAction] = useState<"parse" | "check" | "pdf" | "compare" | null>(null);
  const feedbackId = useId();
  const positions = useRef<HTMLFieldSetElement>(null);
  const revision = useRef(0);
  const job = usePanelJob(setBusy);
  const noteJob = usePanelJob(setBusy);
  const blocked = mic || job.busy || Boolean(noteDraft);
  const description = text.trim();
  const descriptionPending = description !== appliedDescription;
  const firstInvalid = checked?.items.findIndex((item) => !item.total) ?? -1;
  const hasCurrency = rowCurrencies.some(({ code }) => code === draft.currency);
  const priceConflicts = checked?.price_conflicts ?? [];
  const ready = !descriptionPending && !priceConflicts.length && Boolean(checked?.items.length && checked.total && !checked.issues.length && hasCurrency);
  useEffect(() => () => { revision.current += 1; }, []);

  function focusPosition(index: number) {
    const item = draft.items[index];
    if (!item) return;
    const key = (["name", "quantity", "price"] as const).find((name) => !item[name].trim()) ?? "quantity";
    const input = positions.current?.querySelector<HTMLInputElement>('[data-estimate-input="' + index + ':' + key + '"]');
    input?.focus();
    input?.select();
  }

  function clearFeedback() {
    setChecked(null); setComparison(null); setNotice(""); setAction(null);
    job.setError("");
    setDirty(true);
  }

  function revise(next: EstimateInput) {
    if (blocked || descriptionPending) return;
    revision.current += 1;
    setDraft(next);
    clearFeedback();
  }

  function choosePosition(group: number[], selected: number) {
    if (blocked || descriptionPending) return;
    revise({ ...draft, items: draft.items.filter((_, i) => i === selected || !group.includes(i)) });
    setNotice("Выбранная позиция осталась в смете. Проверь остальные строки и нажми «Проверить смету».");
  }

  function reviseDescription(next: string) {
    revision.current += 1;
    setText(next);
    setSavedNotePath("");
    clearFeedback();
  }

  function openNoteDraft() {
    if (blocked || !description || !source.brain) return;
    setSavedNotePath("");
    noteJob.setError("");
    setNoteDraft(draftNoteFromDictation(text));
    setDirty(true);
  }

  function closeNoteDraft() {
    setNoteDraft(null);
    noteJob.setError("");
    window.requestAnimationFrame(() => noteEntry.current?.focus());
  }

  function confirmNote() {
    if (!noteDraft?.title.trim() || !noteDraft.body.trim() || !source.brain || mic || job.busy) return;
    void noteJob.run(
      () => api.createBrainNote(noteDraft.title.trim(), noteDraft.body, source.brain),
      ({ path }) => {
        setSavedNotePath(path);
        closeNoteDraft();
      },
      (error) => noteJob.setError(dictationNoteSaveError(error)),
    );
  }

  function startManualEstimate() {
    if (blocked || description || !descriptionPending) return;
    revision.current += 1;
    setAppliedDescription("");
    setDraft(blankEstimate);
    clearFeedback();
  }

  function preview(input: EstimateInput | { text: string }, trigger: "parse" | "check") {
    if (blocked) return;
    const requestedAt = revision.current;
    clearFeedback();
    setAction(trigger);
    void job.run(() => estimateApi.preview(input), (result) => {
      if (requestedAt !== revision.current) return;
      if ("text" in input) setAppliedDescription(input.text);
      setChecked(result);
      // A failed manual check should not replace what the owner typed.
      if ("text" in input || !result.issues.length) {
        setDraft({ client: result.client, currency: result.currency, items: result.items.length
          ? result.items.map(({ name, quantity, price }) => ({ name, quantity, price })) : [emptyItem] });
      }
    });
  }

  function checkEstimate() {
    if (!descriptionPending) preview(draft, "check");
    else if (description) preview({ text: description }, "check");
  }

  function download() {
    if (!ready || blocked) return;
    setAction("pdf");
    setNotice("");
    void job.run(() => estimateApi.pdf(draft), (file) => {
      saveDownload(file, "Смета.pdf");
      setNotice("PDF подготовлен. Он не отправлен клиенту.");
      setDirty(false);
    });
  }

  return <div className="space-y-4">
    <section className={panel}>
      <h3 className="font-semibold">Из замера в смету</h3>
      <p className="text-j-secondary">Можно диктовать без знаков препинания: «Клиент Север монтаж 12 метров по 20 белорусских рублей выезд 1 по 30 белорусских рублей».</p>
      <p className="text-xs text-j-secondary">Для фиксированной цены говори «по 30». Слова «от 30» означают нижнюю границу, а не точную цену.</p>
      <LocalDictation disabled={job.busy || Boolean(noteDraft)} onBusy={(value) => { setMic(value); setBusy(value); }} onText={reviseDescription} />
      <Field label="Описание сметы">
        <textarea className={field} rows={3} maxLength={4000} autoComplete="off" spellCheck={false} value={text} disabled={blocked}
          onChange={(event) => reviseDescription(event.currentTarget.value)} />
      </Field>
      {source.note && <p className="text-xs text-j-secondary">Заметка связана со сметой, но её текст не переносится в позиции. Продиктуй замеры, вставь нужный фрагмент или заполни позиции вручную.</p>}
      {!source.note && source.text.length > 4000 && <p className="text-xs text-j-secondary">Описание длиннее поля. Вставь только фрагмент с замерами.</p>}
      <div className="flex flex-wrap gap-2">
        <button type="button" className={button} disabled={blocked || !description || !descriptionPending}
          onClick={() => preview({ text: description }, "parse")}>
          {job.busy && action === "parse" ? "Разбираю смету…" : "Разобрать смету"}
        </button>
        <button ref={noteEntry} type="button" className={button} aria-expanded={Boolean(noteDraft)}
          disabled={blocked || !description || !source.brain} onClick={openNoteDraft}>
          Сохранить как заметку
        </button>
      </div>
      {noteDraft && <section className={panel} aria-label="Черновик заметки">
        <h4 className="font-semibold">Черновик заметки</h4>
        <p className="text-xs text-j-secondary">Проверь название и текст. Заметка появится в «Личных заметках» только после сохранения.</p>
        <PersonalNoteForm value={noteDraft} onChange={(value) => { setNoteDraft(value); noteJob.setError(""); }}
          onSave={confirmNote} onCancel={closeNoteDraft} busy={noteJob.busy} fieldClass={field}
          actionClass={button} saveClass={primary} saveLabel={noteJob.busy ? "Сохраняю заметку…" : "Сохранить заметку"}
          cancelLabel="Отменить сохранение" requireText showLabels />
        <Status error>{noteJob.error}</Status>
      </section>}
      {savedNotePath && <Status>Сохранено в «Личных заметках»: {savedNotePath.split("/").at(-1)}. Расшифровка осталась в смете.</Status>}
      {action === "parse" && <Status error>{job.error}</Status>}
    </section>
    <fieldset ref={positions} className={panel} disabled={blocked}>
      <legend className="px-1 font-semibold">Позиции сметы</legend>
      {descriptionPending ? <div className="space-y-1 rounded-lg border border-j-warning p-3" role="status">
        <p className="font-semibold">{appliedDescription ? "Описание изменилось. Старые позиции скрыты." : "Описание ещё не разобрано."}</p>
        {description ? <p>Нажми «Проверить смету», чтобы разобрать новый текст.</p>
          : <p>Введи новое описание или начни смету вручную.</p>}
      </div> : <>
      <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(13rem,18rem)]">
        <Field label="Клиент сметы"><input className={field} maxLength={120} value={draft.client} onChange={(event) => revise({ ...draft, client: event.currentTarget.value })} /></Field>
        <Field label="Валюта сметы" invalid={Boolean(checked && !hasCurrency)}>
          <select className={field} aria-invalid={Boolean(checked && !hasCurrency)} value={hasCurrency ? draft.currency : ""}
            onChange={(event) => revise({ ...draft, currency: event.currentTarget.value })}>
            <option value="">Выбери валюту</option>
            {rowCurrencies.map(({ code, label }) => <option key={code} value={code}>{code} · {label}</option>)}
          </select>
        </Field>
      </div>
      {checked && priceConflicts.map((group) => <div key={group.join(",")} role="alert" className="space-y-2 rounded-lg border border-j-warning p-3">
        <p className="font-semibold">Разные цены: «{draft.items[group[0]].name}»</p>
        <p>Выбери одну позицию. Остальные из этого списка будут убраны. Чтобы сохранить разные работы, уточни их названия ниже.</p>
        <div className="flex flex-wrap gap-2">
          {group.map((i) => {
            const row = checked.items[i];
            return <button key={i} type="button" className={button} onClick={() => choosePosition(group, i)}>
              Оставить только №{i + 1}: {row.quantity} × {row.price} {checked.currency}
            </button>;
          })}
        </div>
      </div>)}
      {draft.items.map((item, index) => {
        const itemField = (key: keyof typeof emptyItem, value: string) => revise({
          ...draft, items: draft.items.map((row, rowIndex) => (rowIndex === index ? { ...row, [key]: value } : row)),
        });
        const priceConflict = priceConflicts.some((group) => group.includes(index));
        const invalid = checked?.items[index]?.total === "";
        return <div key={index} className={"grid grid-cols-2 items-end gap-2 border-t pt-2 sm:grid-cols-[1fr_6rem_7rem_auto]" +
          (invalid || priceConflict ? " rounded-lg border border-j-warning p-2" : " border-j-border")}>
          <div className="col-span-2 sm:col-span-1">
            <Field label={"Работа " + (index + 1)} invalid={invalid && !item.name.trim()}>
              <input className={field} maxLength={120} data-estimate-input={index + ":name"} aria-invalid={invalid && !item.name.trim()}
                value={item.name} onChange={(event) => itemField("name", event.currentTarget.value)} />
            </Field>
          </div>
          <Field label={"Количество " + (index + 1)} invalid={invalid && !item.quantity.trim()}>
            <input className={field} inputMode="decimal" maxLength={16} data-estimate-input={index + ":quantity"} aria-invalid={invalid && !item.quantity.trim()}
              value={item.quantity} onChange={(event) => itemField("quantity", event.currentTarget.value)} />
          </Field>
          <Field label={"Цена " + (index + 1)} invalid={priceConflict || (invalid && !item.price.trim())}>
            <input className={field} inputMode="decimal" maxLength={16} data-estimate-input={index + ":price"} aria-invalid={priceConflict || (invalid && !item.price.trim())}
              value={item.price} onChange={(event) => itemField("price", event.currentTarget.value)} />
          </Field>
          <button type="button" className={button} aria-label={"Убрать позицию " + (index + 1)} disabled={draft.items.length < 2}
            onClick={() => revise({ ...draft, items: draft.items.filter((_, rowIndex) => rowIndex !== index) })}>Убрать</button>
          {invalid && <p className="col-span-full text-xs text-j-warning">Позиция {index + 1} требует исправления.</p>}
          {checked?.items[index]?.total && <div className="col-span-full text-xs text-j-secondary">По позиции: {checked.items[index].total} {checked.currency}</div>}
        </div>;
      })}
      </>}
      <div className="flex flex-wrap gap-2">
        {!descriptionPending && <button type="button" className={button} disabled={draft.items.length >= 50}
          onClick={() => revise({ ...draft, items: [...draft.items, { ...emptyItem }] })}>Добавить позицию</button>}
        {descriptionPending && !description && <button type="button" className={button} onClick={startManualEstimate}>
          Начать смету вручную
        </button>}
        <button type="button" className={ready ? button : primary} aria-describedby={feedbackId} disabled={descriptionPending && !description}
          onClick={checkEstimate}>{job.busy && action === "check" ? "Проверяю смету…" : "Проверить смету"}</button>
        {ready && <button type="button" className={primary} aria-describedby={feedbackId} onClick={download}>Скачать PDF сметы</button>}
      </div>
      <div id={feedbackId} className="space-y-1">
        <Status>{mic ? "Дождись завершения диктовки, чтобы проверить смету."
          : job.busy && action === "check" ? (descriptionPending ? "Разбираю новое описание и проверяю смету."
            : "Проверяю позиции и пересчитываю итог.")
          : job.busy && action === "parse" ? "Разбираю описание сметы."
          : job.busy && action === "pdf" ? "Готовлю PDF…"
          : notice}</Status>
        {(action === "check" || action === "pdf") && <Status error>{job.error}</Status>}
        {checked?.issues.length ? <div className="space-y-1 rounded-lg border border-j-warning p-3">
          <p className="font-semibold">Смета не прошла проверку. Исправь указанные ошибки и нажми «Проверить смету» ещё раз.</p>
          {issues(checked.issues)}
          {firstInvalid >= 0 && <button type="button" className={button} onClick={() => focusPosition(firstInvalid)}>
            Исправить позицию {firstInvalid + 1}
          </button>}
        </div> : null}
        {ready && checked && <div role="status" className="space-y-1">
          <p className="font-semibold">Итого: {checked.total} {checked.currency}</p>
          <p className="text-j-secondary">Смета проверена. Можно скачать PDF.</p>
          <p className="text-xs text-j-secondary">Сверь клиента, количество, цену и валюту с исходным текстом.</p>
        </div>}
      </div>
    </fieldset>
    <section className={panel}>
      <h3 className="font-semibold">Сравнение с прошлыми работами</h3>
      {source.note ? <>
        <p className="text-j-secondary">Для поиска нужны поля «Работа:» и «Дата:» в связанной заметке. Расчёт сметы не изменится.</p>
        {!ready && <p className="text-xs text-j-secondary">Сверка станет доступна после успешной проверки текущей сметы.</p>}
        <button type="button" className={button} disabled={blocked || !ready} onClick={() => {
          const note = source.note;
          if (!note || !checked || !ready || blocked) return;
          setAction("compare");
          void job.run(() => knowledgeApi.analyze({ ...note, costs: checked.items.map((item) => item.name) }),
            ({ lessons, warnings }) => setComparison({ lessons, warnings }));
        }}>Сверить расходы с прошлыми работами</button>
        {action === "compare" && <><Status>{job.busy ? "Сравниваю расходы…" : ""}</Status><Status error>{job.error}</Status></>}
        {comparison?.lessons.length === 0 && !comparison.warnings.length && <Status>Дополнительные расходы для этой работы не найдены.</Status>}
        {comparison?.warnings.length ? issues(comparison.warnings) : null}
        {comparison?.lessons.map((item, index) => <div key={index}>
          <p>{item.cost} · {item.work}</p><Reference item={item.source} onOpen={blocked ? undefined : openSource} />
        </div>)}
      </> : <Status>Открой смету из сохранённой личной заметки, чтобы сравнить расходы с прежними работами.</Status>}
    </section>
  </div>;
}

function receiptRecognitionProblem(error: unknown, readingPhoto: boolean): string {
  if (readingPhoto) return "Браузер не смог прочитать фото. Если оно в iCloud, сначала скачай его на Mac, затем выбери файл заново.";
  if (error instanceof PersonalRequestError) {
    switch (error.status) {
      case 401:
      case 403: return "Доступ к Jarvis не подтверждён. Проверь вход в соседней вкладке, затем повтори распознавание.";
      case 404:
      case 405: return "В открытой версии нет локального распознавания чеков. Открой актуальный Jarvis на Mac.";
      case 413: return "Фото не прошло по размеру. Выбери JPG или PNG до 8 МБ.";
      case 422: return "Распознаватель не принял фото. Попробуй экспортировать чек заново в JPG или PNG, до 8 МБ и 24 мегапикселей.";
      case 429: return "Локальный распознаватель занят. Дождись завершения других операций и попробуй ещё раз.";
      case 503:
        return error.message === "Локальная обработка недоступна. Нужен Mac с инструментами Swift. Данные не отправлены."
          ? "Локальный распознаватель недоступен. Проверь, что Jarvis запущен на Mac и доступны инструменты Swift."
          : "Локальное распознавание недоступно. Проверь, что Jarvis работает на Mac, и попробуй ещё раз.";
      case 504: return "Локальное распознавание не успело закончиться. Повтори попытку или выбери фото меньшего размера.";
    }
  }
  if (error instanceof Error && (error.name === "TimeoutError" || error.name === "AbortError")) {
    return "Локальное распознавание не успело закончиться. Повтори попытку или выбери фото меньшего размера.";
  }
  if (error instanceof TypeError) return "Нет связи с локальным Jarvis. Проверь, что он запущен на Mac, затем нажми «Распознать чек» снова.";
  if (error instanceof SyntaxError) return "Локальный Jarvis вернул неожиданный ответ. Проверь, что открыта актуальная версия на Mac.";
  return "Не удалось распознать чек. Проверь, что открыт локальный Jarvis на Mac, и попробуй ещё раз.";
}

export function ReceiptPanel({ setBusy, setDirty }: PanelProps) {
  const fileRef = useRef<File | null>(null);
  const confirmStarted = useRef(false);
  const [photo, setPhoto] = useState("");
  const [filename, setFilename] = useState("");
  const [draft, setDraft] = useState<ReceiptPreview | null>(null);
  const [reviewed, setReviewed] = useState<Set<string>>(new Set());
  const [result, setResult] = useState("");
  const [locked, setLocked] = useState(false);
  const [expenses, setExpenses] = useState<(ReceiptFields & { expense_id: string })[] | null>(null);
  const [receiptAction, setReceiptAction] = useState<"ocr" | "confirm" | "journal" | null>(null);
  const [recognitionError, setRecognitionError] = useState("");
  const job = usePanelJob(setBusy);
  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo); }, [photo]);

  function choose(file: File | undefined) {
    fileRef.current = null;
    setPhoto(""); setFilename(""); setDraft(null); setReviewed(new Set()); setResult(""); setLocked(false);
    setReceiptAction(null); setRecognitionError(""); job.setError("");
    confirmStarted.current = false;
    if (!file) return;
    if (!file.size || file.size > 8 * 1024 * 1024 || !["image/png", "image/jpeg"].includes(file.type)) {
      setRecognitionError("Выбери JPG или PNG до 8 МБ.");
      return;
    }
    fileRef.current = file;
    setPhoto(URL.createObjectURL(file));
    setFilename(file.name);
    setDirty(true);
  }

  function recognize() {
    const file = fileRef.current;
    if (!file || locked || job.busy) return;
    setReceiptAction("ocr");
    setRecognitionError("");
    let readingPhoto = true;
    void job.run(async () => {
      const image = await imageBase64(file);
      readingPhoto = false;
      return estimateApi.receiptDraft(image);
    }, (result) => {
      setDraft(result); setReviewed(new Set()); setDirty(true); setResult("");
    }, (error) => setRecognitionError(receiptRecognitionProblem(error, readingPhoto)));
  }

  function confirm() {
    if (!draft || draft.duplicate || locked || job.busy || confirmStarted.current) return;
    confirmStarted.current = true;
    setReceiptAction("confirm");
    setRecognitionError("");
    const { receipt_id, merchant, date, amount, currency } = draft;
    void job.run(() => estimateApi.receiptConfirm({ merchant, date, amount, currency }, receipt_id), (response) => {
      if (!response.saved) throw new Error("Write not confirmed");
      setLocked(true);
      setResult(response.duplicate ? "Похожий чек уже есть в журнале, новую запись не добавили." : "Внесено в локальный журнал расходов.");
      setDirty(false);
    }, (err) => {
      if (err instanceof PersonalRequestError && [400, 422].includes(err.status)) {
        confirmStarted.current = false;
        return;
      }
      setLocked(true);
      setResult("Не удалось подтвердить результат записи. Сверь журнал расходов. Автоповтора не будет.");
    });
  }

  return <div className="space-y-4">
    <section className={panel}>
      <h3 className="font-semibold">Фото чека → расход</h3>
      <p className="text-j-secondary">Распознавание локальное. Перед записью сверяй продавца, сумму, дату и валюту с фото.</p>
      <Field label="Фото чека" description={filename || "JPG или PNG, до 8 МБ"}>
        <input type="file" accept="image/jpeg,image/png" className={field} disabled={job.busy || locked} onChange={(event) => choose(event.currentTarget.files?.[0])} />
      </Field>
      {photo && <img src={photo} alt="Выбранный чек" className="max-h-60 max-w-full rounded border border-j-border object-contain" />}
      <button type="button" className={button} disabled={!photo || job.busy || locked} onClick={recognize}>
        {receiptAction === "ocr" && job.busy ? "Распознаю чек…" : "Распознать чек"}
      </button>
      {receiptAction === "ocr" && job.busy && <Status>Обрабатываю фото на этом Mac. Первый запуск может занять пару минут.</Status>}
      {recognitionError && <Status error>{recognitionError}{photo && " Фото осталось в форме. Расход не записан."}</Status>}
    </section>
    {draft && <fieldset className={panel} disabled={job.busy || locked || draft.duplicate}>
      <legend className="px-1 font-semibold">Черновик расхода</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {(Object.keys(receiptLabels) as (keyof ReceiptFields)[]).map((key) => {
          const uncertain = draft.uncertain.includes(key) && !reviewed.has(key);
          return <div key={key} className="space-y-1">
            <Field label={receiptLabels[key]} invalid={uncertain} description={uncertain ? "Сверь с фотографией" : undefined}>
              <input className={field} value={draft[key]} type={key === "date" ? "date" : "text"} aria-invalid={uncertain}
                inputMode={key === "amount" ? "decimal" : "text"} maxLength={key === "currency" ? 3 : key === "merchant" ? 120 : 24}
                onChange={(event) => { setDraft({ ...draft, [key]: key === "currency" ? event.currentTarget.value.toUpperCase() : event.currentTarget.value }); if (draft.uncertain.includes(key)) setReviewed((previous) => { const next = new Set(previous); next.delete(key); return next; }); setDirty(true); }} />
            </Field>
            {draft.uncertain.includes(key) && <label className="flex gap-2 text-xs text-j-secondary">
              <input type="checkbox" checked={reviewed.has(key)} onChange={(event) => {
                const next = new Set(reviewed);
                if (event.currentTarget.checked) next.add(key); else next.delete(key);
                setReviewed(next);
              }} />
              {"Сверено: " + receiptLabels[key]}
            </label>}
          </div>;
        })}
      </div>
      {issues(draft.issues)}
      {draft.duplicate ? <Status error>Возможный дубликат уже в журнале. Новый расход не будет записан.</Status>
        : !locked && <button type="button" className={primary}
          disabled={(Object.keys(receiptLabels) as (keyof ReceiptFields)[]).some((key) => !draft[key].trim()) ||
            draft.uncertain.some((key) => !reviewed.has(key))}
          onClick={confirm}>Подтвердить расход</button>}
    </fieldset>}
    {receiptAction === "confirm" && job.error && !locked && <Status error>Проверь данные чека и попробуй ещё раз. Расход не записан.</Status>}
    <Status>{job.busy && receiptAction === "confirm" ? "Записываю подтверждённый расход…" : result}</Status>
    <section className={panel}>
      <button type="button" className={button} disabled={job.busy}
        onClick={() => {
          setReceiptAction("journal");
          void job.run(estimateApi.expenses, ({ items }) => setExpenses(items));
        }}>Показать журнал расходов</button>
      {receiptAction === "journal" && job.error && <Status error>Не удалось открыть локальный журнал. Проверь, что Jarvis запущен, и попробуй ещё раз.</Status>}
      {expenses?.length === 0 && <Status>В журнале пока нет расходов.</Status>}
      {expenses && expenses.length > 0 && <div className="overflow-auto">
        <table className="w-full border-collapse text-left text-sm">
          <thead><tr><th>Дата</th><th>Продавец</th><th>Сумма</th></tr></thead>
          <tbody>{expenses.map((item) => <tr key={item.expense_id} className="border-t border-j-border">
            <td className="py-1 pr-2">{item.date}</td><td className="py-1 pr-2">{item.merchant}</td><td>{item.amount} {item.currency}</td>
          </tr>)}</tbody>
        </table>
      </div>}
    </section>
  </div>;
}
