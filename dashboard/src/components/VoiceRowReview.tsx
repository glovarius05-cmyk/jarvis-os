import { useEffect, useId, useRef, useState } from "react";
import { Check, FileSpreadsheet, Mic, Square } from "lucide-react";

import { api, type IntegrationAccount, type RowDraft, type RowField, type RowPreview, type RowResult } from "../api/client";
import { browserCalendarDay, commaGroupedAmount, fieldOrder, inspectRow, labels, rangeLikeAmount, rowCurrencies, rowPayload, spokenDateReview, spokenDeadlineSuggestion, swapColumn, type CalendarDay } from "./voiceRow";

const input = "mt-1 w-full min-w-0 rounded-lg border border-j-border bg-j-background p-2 text-j-text disabled:opacity-80";
const button = "min-h-10 rounded-lg border border-j-border px-3 py-2 text-sm font-medium transition active:scale-[.97] disabled:cursor-not-allowed disabled:opacity-50";
const primary = button + " border-transparent bg-j-brand text-j-on-brand";
const missingField = { client: "Укажи клиента", date: "Укажи дату", amount: "Укажи сумму" };
type Stage = "idle" | "starting" | "recording" | "transcribing" | "checking" | "saving";
type Checked = { draft: RowDraft; preview: RowPreview };

function inspectRecordedRow(text: string, day: CalendarDay) {
  const result = inspectRow(text, day);
  // Recognition can produce a valid but wrong value even when the label was exact.
  const deadline = spokenDeadlineSuggestion(text);
  if (deadline && result.fields.client && deadline.client.startsWith(result.fields.client + " ")) {
    result.fields.client = deadline.client;
  }
  const sensitive: RowField[] = ["client", "date"];
  return {
    ...result,
    approximate: [...new Set([...result.approximate, ...sensitive.filter((key) => result.fields[key])])],
  };
}

export function VoiceRowReview({ source, onClose }: { source: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const recording = useRef<MediaRecorder | null>(null);
  const alive = useRef(false);
  const writeStarted = useRef(false);
  const [id] = useState(() => crypto.randomUUID());
  const [parsed, setParsed] = useState(() => inspectRow(source));
  const { fields, approximate } = parsed;
  const [transcript, setTranscript] = useState("");
  const [appliedTranscript, setAppliedTranscript] = useState<string | null>(null);
  const [spokenOn, setSpokenOn] = useState<CalendarDay | null>(null);
  const [reviewedDate, setReviewedDate] = useState<string | null>(null);
  const [dateSelection, setDateSelection] = useState<{ original: string; chosen: string } | null>(null);
  const transcriptId = useId();
  const amountWarning = useId();
  const amountInput = useRef<HTMLInputElement>(null);
  const [kind, setKind] = useState<"calc" | "sheets">("calc");
  const [accountId, setAccountId] = useState("");
  const [spreadsheet, setSpreadsheet] = useState("");
  const [sheet, setSheet] = useState("");
  const [accounts, setAccounts] = useState<IntegrationAccount[] | null>(null);
  const [schema, setSchema] = useState<RowField[] | null>(null);
  const [mapping, setMapping] = useState(fieldOrder);
  const [stage, setStage] = useState<Stage>("idle");
  const [checked, setChecked] = useState<Checked | null>(null);
  const [result, setResult] = useState<RowResult | null>(null);
  const [error, setError] = useState("");
  const [discard, setDiscard] = useState(false);
  const fixed = kind === "calc" && Boolean(schema?.length);
  const columns = fixed ? schema! : mapping;
  const locked = stage !== "idle" || Boolean(result);
  const saved = result?.status === "saved" || result?.status === "duplicate";
  const transcriptEdited = appliedTranscript !== null && transcript !== appliedTranscript;
  const dateReview = spokenOn && !parsed.relativeDate && reviewedDate !== fields.date ? spokenDateReview(fields.date, spokenOn) : null;
  const needsDateReview = dateReview?.requiresChoice ?? false;
  const deadlineSuggestion = spokenOn && !fields.date && !transcriptEdited ? spokenDeadlineSuggestion(transcript) : null;

  const amountIsRange = rangeLikeAmount(fields.amount);
  // A comma from transcription may group thousands. Require explicit confirmation.
  const groupedAmount = fields.amount.trim();
  const proposedAmount = commaGroupedAmount(groupedAmount);
  const needsAmountReview = amountIsRange || Boolean(proposedAmount);
  const missing = fieldOrder.filter((key) => !fields[key].trim());
  const errors = checked?.preview.errors ?? {};
  const valid = checked && checked.preview.token && !Object.keys(errors).length;
  const account = accounts?.find((item) => item.id === accountId);

  useEffect(() => {
    dialog.current?.showModal();
    alive.current = true;
    return () => {
      alive.current = false;
      recording.current?.stream.getTracks().forEach((track) => track.stop());
      recording.current = null;
    };
  }, []);

  useEffect(() => {
    let current = true;
    const failed = () => { if (current) setError("Не удалось загрузить настройки таблицы. Записи не было."); };
    if (kind === "calc") {
      setSchema(null);
      api.calcRowSchema().then(({ columns }) => {
        if (!current) return;
        if (columns.length && (columns.length !== 4 || !fieldOrder.every((field) => columns.includes(field)))) return failed();
        setSchema(columns);
      }).catch(failed);
    } else {
      setAccounts(null);
      api.listIntegrationAccounts("google_sheets").then(({ accounts }) => {
        if (current) setAccounts(accounts.filter((item) => item.provider_id === "google_sheets" && item.status === "connected"));
      }).catch(failed);
    }
    return () => { current = false; };
  }, [kind]);

  useEffect(() => {
    if (stage !== "idle" || !checked) return;
    // Keep feedback visible in the scrolling dialog, including on small screens.
    const section = dialog.current?.querySelector(result ? "footer" : valid ? "[data-row-preview]" : '[role="alert"]');
    section?.scrollIntoView({ block: "nearest" });
  }, [checked, result, stage, valid]);

  function invalidate() {
    setChecked(null);
    setError("");
  }

  function cancel() {
    if (writeStarted.current && !result) return;
    if (result && !saved && !discard) {
      setDiscard(true);
      return;
    }
    onClose();
  }

  async function dictate() {
    if (locked || recording.current) return;
    invalidate();
    setStage("starting");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!alive.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const recorder = new MediaRecorder(stream);
      recording.current = recorder;
      const chunks: Blob[] = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      recorder.onerror = () => {
        recorder.stream.getTracks().forEach((track) => track.stop());
        recording.current = null;
        setError("Запись прервалась. Поля оставлены без изменений.");
        setStage("idle");
      };
      const calendar = browserCalendarDay();
      recorder.onstop = async () => {
        window.clearTimeout(stopTimer);
        recorder.stream.getTracks().forEach((track) => track.stop());
        if (recording.current !== recorder) return;
        recording.current = null;
        setStage("transcribing");
        try {
          const mime = recorder.mimeType || chunks[0]?.type || "audio/webm";
          const extension = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
          const { text } = await api.transcribeAudio(new Blob(chunks, { type: mime }), "row." + extension, "ru", true, "spreadsheet_row");
          if (!alive.current) return;
          if (!text.trim()) throw new Error();
          const recognized = text.trim();
          setTranscript(recognized);
          applyTranscript(recognized, calendar);
        } catch {
          if (alive.current) setError("Не удалось распознать речь локально. Заполни поля вручную. В облако запись не отправлялась.");
        } finally {
          if (alive.current) setStage("idle");
        }
      };
      recorder.start();
      const stopTimer = window.setTimeout(() => {
        if (recording.current === recorder && recorder.state === "recording") recorder.stop();
      }, 60000);
      setStage("recording");
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      recording.current = null;
      setError("Нет доступа к микрофону. Разреши его в браузере или заполни поля вручную.");
      setStage("idle");
    }
  }

  function updateField(field: RowField, value: string) {
    invalidate();
    if (field === "date") { setReviewedDate(null); setDateSelection(null); }
    setParsed((current) => ({
      ...current, fields: { ...current.fields, [field]: value },
      approximate: current.approximate.filter((key) => key !== field),
      relativeDate: field === "date" ? undefined : current.relativeDate,
    }));
  }

  function applyTranscript(text: string, date: CalendarDay) {
    setAppliedTranscript(text);
    setSpokenOn(date);
    setReviewedDate(null);
    setDateSelection(null);
    setParsed(inspectRecordedRow(text, date));
    invalidate();
  }

  function chooseDate(chosen: string) {
    if (locked || transcriptEdited || !dateReview || writeStarted.current) return;
    invalidate();
    setReviewedDate(chosen);
    setDateSelection({ original: dateReview.original, chosen: chosen === fields.date ? dateReview.original : chosen });
    setParsed((current) => ({
      ...current, fields: { ...current.fields, date: chosen }, approximate: current.approximate.filter((key) => key !== "date"),
    }));
  }

  async function check() {
    if (locked || writeStarted.current || transcriptEdited || needsDateReview || needsAmountReview) return;
    invalidate();
    const draft = rowPayload(id, kind === "calc" ? { kind } : {
      kind, account_id: accountId, spreadsheet_id: spreadsheet, sheet,
    }, columns, fields);
    if (draft.target.kind === "sheets" && (!account || !draft.target.spreadsheet_id || !draft.target.sheet)) {
      setError("Выбери аккаунт, укажи ссылку или ID таблицы Google и название листа.");
      return;
    }
    setStage("checking");
    try {
      const preview = await api.previewRow(draft);
      if (!Object.keys(preview.errors).length && (!preview.token || !preview.destination || preview.values.length !== 4)) throw new Error();
      setChecked({ draft, preview });
    } catch {
      setError("Не удалось проверить строку. Черновик сохранён в окне. Записи не было.");
    } finally {
      setStage("idle");
    }
  }

  async function confirm() {
    if (!checked || !valid || locked || writeStarted.current || needsDateReview || needsAmountReview) return;
    writeStarted.current = true;
    setStage("saving");
    try {
      const response = await api.confirmRow(checked.draft, checked.preview.token);
      if (!["saved", "duplicate", "uncertain", "failed"].includes(response.status)) throw new Error();
      setResult(response);
    } catch {
      setResult({ status: "uncertain", message: "Нет подтверждения от сервера. Строка могла записаться." });
    } finally {
      setStage("idle");
    }
  }

  return <dialog ref={dialog} aria-labelledby={title} onCancel={(event) => { event.preventDefault(); if (!discard) cancel(); }}
    onClose={() => {
      // A second native Escape may be non-cancellable. Never lose an unresolved write.
      if (writeStarted.current && !saved && dialog.current && !dialog.current.open) dialog.current.showModal();
    }}
    onKeyDown={(event) => {
      event.stopPropagation();
      if (event.key === "Escape") {
        event.preventDefault();
        if (!discard) cancel();
      }
    }}
    className="m-auto max-h-[92vh] w-[min(43rem,94vw)] overflow-auto rounded-2xl border border-j-border bg-j-card p-4 text-sm text-j-text shadow-xl backdrop:bg-black/65 sm:p-6">
    <header className="flex items-center justify-between gap-2">
      <h2 id={title} className="flex items-center gap-2 text-lg font-semibold"><FileSpreadsheet className="h-5 w-5 text-j-accent" />Строка из заметки</h2>
      <button className={button} type="button" disabled={stage === "saving" || discard} onClick={cancel}>{result ? "Закрыть" : "Отмена"}</button>
    </header>

    {!result && <div className="my-4 rounded-xl border border-j-border p-3">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className={button + (stage === "recording" ? " border-j-danger text-j-danger" : " text-j-accent")}
          disabled={locked && stage !== "recording"}
          onClick={() => stage === "recording" ? recording.current?.stop() : void dictate()}>
          {stage === "recording" ? <><Square className="mr-1 inline h-4 w-4" />Остановить запись</>
            : <><Mic className="mr-1 inline h-4 w-4" />{stage === "starting" ? "Доступ к микрофону…" : stage === "transcribing" ? "Распознаю…" : "Диктовать строку"}</>}
        </button>
        <span className="text-xs text-j-secondary">Локально · до 60 секунд · новая диктовка заменит поля</span>
      </div>
      {appliedTranscript !== null ? <div className="mt-2 space-y-2">
        <label htmlFor={transcriptId} className="font-medium">Распознанный текст</label>
        <textarea id={transcriptId} className={input} rows={2} value={transcript} disabled={locked} spellCheck={false} autoComplete="off"
          onChange={(event) => { setTranscript(event.currentTarget.value); invalidate(); }} />
        <p className="text-xs text-j-secondary">Сверь имя, год и сумму с тем, что ты сказал. «Сегодня», «вчера» и «этого года» считаются по календарю устройства на момент записи.</p>
        {transcriptEdited && <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={button} disabled={locked || !transcript.trim()} onClick={() => {
            if (spokenOn) applyTranscript(transcript, spokenOn);
          }}>Обновить поля из текста</button>
          <button type="button" className={button} disabled={locked} onClick={() => setTranscript(appliedTranscript)}>Отменить правки текста</button>
          <p role="status" className="text-xs text-j-warning">Текст изменён. Обновление заменит значения ниже.</p>
        </div>}
      </div> : <p className="mt-2 text-j-secondary">Пример: «Клиент Север, дата сегодня, сумма сто двадцать пять, валюта евро».</p>}
    </div>}

    <fieldset disabled={locked} className="my-4 grid min-w-0 gap-3 sm:grid-cols-2">
      <legend className="mb-2 font-semibold">Куда записать</legend>
      <label className="min-w-0">Таблица
        <select className={input} value={kind} onChange={(e) => { invalidate(); setKind(e.currentTarget.value === "sheets" ? "sheets" : "calc"); }}>
          <option value="calc">LibreOffice Calc · тестовый .ods</option>
          <option value="sheets">Google Sheets</option>
        </select>
      </label>
      {kind === "calc" ? <p className="self-end text-j-secondary">{fixed ? "Порядок колонок задан первой строкой файла." :
        "Отдельный тестовый файл. Порядок колонок закрепится после первой записи."}</p> : <>
        <label className="min-w-0">Аккаунт Google
          <select className={input} value={accountId} onChange={(e) => { invalidate(); setAccountId(e.currentTarget.value); setSpreadsheet(""); setSheet(""); }}>
            <option value="">Выбери аккаунт</option>
            {accounts?.map((item) => <option key={item.id} value={item.id}>{item.account_identifier || item.account_name}</option>)}
          </select>
        </label>
        {accounts?.length === 0 && <p className="text-j-danger sm:col-span-2" role="alert">Нет подключённого Google Sheets. Добавь тестовый аккаунт в «Подключениях» или выбери Calc.</p>}
        <label className="min-w-0">Ссылка или ID таблицы
          <input className={input} value={spreadsheet} autoComplete="off" spellCheck={false}
            onChange={(e) => { invalidate(); setSpreadsheet(e.currentTarget.value); }} />
        </label>
        <label className="min-w-0">Название листа
          <input className={input} value={sheet} autoComplete="off" spellCheck={false} placeholder="Лист1"
            onChange={(e) => { invalidate(); setSheet(e.currentTarget.value); }} />
        </label>
      </>}
      {errors.target && <p className="text-j-danger sm:col-span-2" role="alert">{errors.target}</p>}
    </fieldset>

    {!result && (approximate.length > 0 || missing.length > 0) && <div className="my-3 space-y-1 rounded-lg border border-j-warning px-3 py-2 text-j-text" role="status">
      {approximate.length > 0 && <p>Проверь распознанные поля: {approximate.map((key) => labels[key]).join(", ")}. Распознавание может ошибиться в имени или годе.</p>}
      {missing.length > 0 && <p>Не заполнено: {missing.map((key) => labels[key]).join(", ")}.</p>}
    </div>}
    {!result && !transcriptEdited && dateReview && <section aria-label="Сверка года" className="my-3 space-y-2 rounded-lg border border-j-warning p-3">
      <p><strong>В поле «Дата»: {dateReview.original}.</strong> Год отличается от текущего.</p>
      <p role="status" className="text-sm text-j-secondary">
        {needsDateReview ? "Перед проверкой строки укажи, какую дату оставить, или исправь поле «Дата»."
          : "Оставь дату как есть, выбери текущий год или исправь поле «Дата»."}
        {!dateReview.thisYear && " Такого дня в текущем году нет."}
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={button} disabled={locked} onClick={() => chooseDate(fields.date)}>Оставить {dateReview.original}</button>
        {dateReview.thisYear && <button type="button" className={button} disabled={locked} onClick={() => chooseDate(dateReview.thisYear!)}>Поставить {dateReview.thisYear}</button>}
      </div>
    </section>}
    {!result && dateSelection && <p role="status" className="my-2 text-sm text-j-secondary">Ты выбрал дату {dateSelection.chosen}{dateSelection.original !== dateSelection.chosen && " вместо " + dateSelection.original}.</p>}
    {deadlineSuggestion && !result && <section className="my-2 rounded-lg border border-j-warning/60 p-3" aria-label="Дата из срока">
      <p className="text-sm">В диктовке прозвучало «до {deadlineSuggestion.date}». Использовать эту дату в строке?</p>
      <button type="button" className={button + " mt-2"} disabled={locked} onClick={() => {
        updateField("date", deadlineSuggestion.date);
        setReviewedDate(deadlineSuggestion.date);
      }}>Поставить {deadlineSuggestion.date}</button>
    </section>}
    <fieldset disabled={locked || transcriptEdited} className="grid min-w-0 grid-cols-2 gap-3 sm:grid-cols-4">
      <legend className="mb-2 font-semibold">Колонки и значения · все поля обязательны</legend>
      {columns.map((field, index) => <div key={index} className="min-w-0">
        <label className="text-xs text-j-secondary">Колонка {"ABCD"[index]}
          <select className={input + " text-sm"} disabled={fixed} value={field}
            onChange={(e) => { invalidate(); setMapping(swapColumn(columns, index, e.currentTarget.value as RowField)); }}>
            {fieldOrder.map((key) => <option key={key} value={key}>{labels[key]}</option>)}
          </select>
        </label>
        {field === "currency" ? <>
          <select className={input + (errors[field] ? " border-j-danger" : "")} aria-label={labels[field]}
            required aria-invalid={Boolean(errors[field])} value={fields.currency}
            onChange={(event) => updateField(field, event.currentTarget.value)}>
            <option value="">Выбери валюту</option>
            {rowCurrencies.map(({ code, label }) => <option key={code} value={code}>{code} · {label}</option>)}
          </select>
          {!fields.currency && parsed.currencyPhrase && <p className="mt-1 text-xs text-j-warning">Не выбрана однозначная валюта: «{parsed.currencyPhrase}».</p>}
        </> : <input ref={field === "amount" ? amountInput : undefined} className={input + (errors[field] || field === "amount" && needsAmountReview ? " border-j-danger" : "")} aria-label={labels[field]} required
          aria-invalid={Boolean(errors[field]) || field === "amount" && needsAmountReview} spellCheck={false} autoComplete="off" inputMode={field === "amount" ? "decimal" : "text"}
          aria-describedby={field === "amount" && needsAmountReview ? amountWarning : undefined}
          value={fields[field]} placeholder={missingField[field]} onChange={(event) => updateField(field, event.currentTarget.value)} />}
        {field === "amount" && needsAmountReview && <>
          <p id={amountWarning} role="alert" className="mt-1 text-xs text-j-danger">
            {proposedAmount
              ? `В сумме «${groupedAmount}» запятая может разделять тысячи. Это ${Number(proposedAmount).toLocaleString("ru-RU")}?`
              : "Похоже на диапазон. Укажи одну точную сумму цифрами."}
          </p>
          {proposedAmount && <button type="button" className="mt-1 mr-1 min-h-8 rounded-md border border-j-border px-2 text-xs text-j-accent"
            onClick={() => updateField("amount", proposedAmount)}>Да, {Number(proposedAmount).toLocaleString("ru-RU")}</button>}
          <button type="button" className="mt-1 min-h-8 rounded-md border border-j-border px-2 text-xs text-j-accent"
            onClick={() => { amountInput.current?.focus(); amountInput.current?.select(); }}>Исправить сумму</button>
        </>}
        {errors[field] && <p className="mt-1 text-xs text-j-danger" role="alert">{errors[field]}</p>}
      </div>)}
    </fieldset>
    {errors.columns && <p className="mt-2 text-j-danger" role="alert">{errors.columns}</p>}
    {!result && <p className="mt-2 text-xs text-j-secondary">Дата: ДД.ММ.ГГГГ или ГГГГ-ММ-ДД. Сумма больше нуля, до двух знаков после запятой. Валюта: BYN, RUB, USD, EUR или PLN.</p>}

    {valid && <section data-row-preview className="mt-4 space-y-2 rounded-xl border border-j-brand/60 p-3" aria-live="polite">
      <h3 className="font-semibold text-j-accent">{saved ? "Запись подтверждена" : "Что попадёт в таблицу"}</h3>
      {!result && <p className="text-xs text-j-secondary">Сверь эти значения. Запись начнётся только после подтверждения.</p>}
      <div className="break-all">{checked.preview.destination}</div>
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead><tr>{columns.map((field, index) => <th key={field} className="px-2 py-1 text-xs font-medium text-j-secondary">{"ABCD"[index]} · {labels[field]}</th>)}</tr></thead>
          <tbody><tr>{checked.preview.values.map((value, index) => <td key={index} className="break-words border-t border-j-border px-2 py-2">{value}</td>)}</tr></tbody>
        </table>
      </div>
    </section>}
    <footer className="mt-4 space-y-3">
      {error && <p className="text-j-danger" role="alert">{error}</p>}
      {result ? <>
        <p role="status" className={saved ? "text-j-success" : "text-j-danger"}>{result.message}</p>
        {!saved && <>
          <p role="alert">Черновик остался в этом окне. Сначала проверь таблицу. Повторная запись заблокирована.</p>
          <textarea aria-label="Черновик для копирования" readOnly rows={4} className={input}
            value={columns.map((key) => labels[key] + ": " + fields[key]).join("\n")} />
        </>}
        {kind === "calc" && (saved || result.status === "uncertain") && <a download href={api.calcRowUrl} className={primary + " inline-flex items-center"}>Скачать .ods</a>}
        {discard && <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={button} onClick={() => setDiscard(false)}>Оставить черновик</button>
          <button type="button" className={button + " text-j-danger"} onClick={onClose}>Закрыть и сбросить черновик</button>
        </div>}
      </> : <>
        <p className="text-xs text-j-secondary">{kind === "calc" ? "Исходная заметка не изменится. В файл попадут только значения строки." :
          "После подтверждения Jarvis сначала сверит A1:D1 с названиями и порядком колонок выше. Только при совпадении добавит четыре значения без текста заметки."}</p>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button type="button" className={valid ? button : primary} disabled={locked || transcriptEdited || needsDateReview || needsAmountReview || Boolean(valid) || (kind === "calc" ? !schema : !account)} onClick={() => void check()}>
            {stage === "checking" ? "Проверяю…" : "Проверить строку"}
          </button>
          {valid && <button type="button" className={primary} disabled={locked}
            onClick={(event) => { if (event.detail < 2) void confirm(); }}>
            <Check className="mr-1 inline h-4 w-4" />{stage === "saving" ? "Записываю…" : "Подтвердить запись"}
          </button>}
        </div>
      </>}
    </footer>
  </dialog>;
}
