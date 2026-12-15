import { useRef, useState } from "react";

import { knowledgeApi, PersonalRequestError, type Citation, type Knowledge, type Proposal } from "../../api/personal";
import { button, field, Field, panel, primary, Reference, Status, usePanelJob, type PanelProps } from "./workbenchUi";

export function KnowledgePanel({ source, setBusy, setDirty, openSource }: PanelProps) {
  const [customer, setCustomer] = useState("");
  const [work, setWork] = useState("");
  const [costs, setCosts] = useState("");
  const [analysis, setAnalysis] = useState<Knowledge | null>(null);
  const [selected, setSelected] = useState<Proposal | null>(null);
  const [edited, setEdited] = useState<Omit<Proposal, "source">>({ title: "", owner: "", due: "" });
  const [notice, setNotice] = useState("");
  const [commitLocked, setCommitLocked] = useState(false);
  const attempted = useRef(false);
  const job = usePanelJob(setBusy);
  const note = source.note;

  function invalidate() {
    setAnalysis(null); setSelected(null); setNotice(""); job.setError("");
  }

  function analyze() {
    if (!note) return;
    setNotice(""); setSelected(null);
    void job.run(() => knowledgeApi.analyze({
      ...note,
      ...(customer.trim() && { customer: customer.trim() }),
      ...(work.trim() && { work: work.trim() }),
      ...(costs.trim() && { costs: costs.split(/[,;\n]/).map((value) => value.trim()).filter(Boolean).slice(0, 30) }),
    }), setAnalysis);
  }

  function choose(proposal: Proposal) {
    if (commitLocked || job.busy) return;
    attempted.current = false;
    setSelected(proposal);
    const { title, owner, due } = proposal;
    setEdited({ title, owner, due });
    setNotice("");
    setDirty(true);
  }

  function confirm() {
    if (!note || !selected || commitLocked || attempted.current || job.busy || !edited.title.trim()) return;
    attempted.current = true;
    void job.run(() => knowledgeApi.task({
      ...note, line: selected.source.line, title: edited.title.trim(), owner: edited.owner.trim(), due: edited.due.trim(),
    }), (response) => {
      setSelected(null); setDirty(false);
      setNotice(response.duplicate ? "Эта задача уже создана. Дубликат не добавлен." : "Задача создана и доступна в разделе «Задачи».");
    }, (err) => {
      if (err instanceof PersonalRequestError && [400, 422].includes(err.status)) { attempted.current = false; return; }
      setCommitLocked(true);
      setNotice("Запись не подтверждена. Сверь список задач. Повторной отправки не будет.");
    });
  }

  if (!note) return <Status>Открой сохранённую личную заметку во «Втором мозге». Так события и задачи будут связаны с конкретными строками.</Status>;

  const ref = (source: Citation, key?: string) => <Reference key={key} item={source} onOpen={job.busy ? undefined : openSource} />;
  return <div className="space-y-3">
    <section className={panel}>
      <h3 className="font-semibold">Досье и задачи по заметке</h3>
      <p className="text-j-secondary">По умолчанию читаются явные поля «Клиент:», «Работа:», «Расход:», «Обещание:», «Ответственный:», «Срок:», «Дата:». Можно уточнить клиента и вид работ ниже. Анализ ничего не меняет.</p>
      <fieldset className="grid gap-2 sm:grid-cols-2" disabled={job.busy || commitLocked}>
        <Field label="Клиент для досье"><input className={field} maxLength={100} value={customer}
          onChange={(event) => { setCustomer(event.currentTarget.value); invalidate(); }} /></Field>
        <Field label="Вид работ"><input className={field} maxLength={100} value={work}
          onChange={(event) => { setWork(event.currentTarget.value); invalidate(); }} /></Field>
        <Field label="Расходы новой сметы" description="Через запятую, например: материалы, выезд.">
          <input className={field} maxLength={400} value={costs} onChange={(event) => { setCosts(event.currentTarget.value); invalidate(); }} />
        </Field>
      </fieldset>
      <button type="button" className={primary} disabled={job.busy || commitLocked} onClick={analyze}>Проанализировать заметку</button>
    </section>

    {analysis && <>
      <section className={panel}>
        <h3 className="font-semibold">Предложения задач</h3>
        {!analysis.proposals.length && <Status>Явных обещаний с пометкой «Обещание:» не найдено.</Status>}
        {analysis.proposals.map((proposal, index) => <div key={index} className="rounded-lg border border-j-border p-2">
          <p className="font-medium">{proposal.title}</p>
          <p className="text-j-secondary">{proposal.owner || "Ответственный не указан"} · {proposal.due || "Срок не указан"}</p>
          {ref(proposal.source)}
          {proposal.owner_source && ref(proposal.owner_source)}
          {proposal.due_source && ref(proposal.due_source)}
          <button type="button" className={button} disabled={job.busy || commitLocked} onClick={() => choose(proposal)}>Выбрать обещание</button>
        </div>)}
        {selected && <fieldset disabled={job.busy || commitLocked} className={panel}>
          <legend className="px-1 font-semibold">Черновик задачи</legend>
          <Field label="Название задачи"><input className={field} maxLength={160} value={edited.title} onChange={(event) => setEdited({ ...edited, title: event.currentTarget.value })} /></Field>
          <Field label="Ответственный"><input className={field} maxLength={120} value={edited.owner} onChange={(event) => setEdited({ ...edited, owner: event.currentTarget.value })} /></Field>
          <Field label="Срок задачи" description="ГГГГ-ММ-ДД; оставь пустым, если срок не согласован.">
            <input className={field} maxLength={10} value={edited.due} onChange={(event) => setEdited({ ...edited, due: event.currentTarget.value })} />
          </Field>
          <p className="text-xs text-j-secondary">Создаст карточку без автоматического запуска. Исходная заметка не изменится.</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={primary} disabled={!edited.title.trim()} onClick={confirm}>Подтвердить задачу</button>
            <button type="button" className={button} onClick={() => { setSelected(null); setDirty(false); }}>Отменить черновик задачи</button>
          </div>
        </fieldset>}
        <Status>{notice}</Status>
      </section>

      <section className={panel}>
        <h3 className="font-semibold">Досье{analysis.customer && " · " + analysis.customer}</h3>
        {!analysis.events.length && <Status>События по этому клиенту не найдены.</Status>}
        {analysis.events.map((item, index) => <div key={index}>
          <p><strong>{item.date || "Без подтверждённой даты"}</strong> · {item.text}</p>
          {ref(item.source)}
          {item.date_source && ref(item.date_source)}
        </div>)}
        {analysis.conflicts.length > 0 && <div className="rounded-lg border border-j-warning p-2">
          <h4 className="font-semibold text-j-warning">Несовпадающие даты</h4>
          {analysis.conflicts.map((item, index) => <div key={index}>
            <p>{item.topic}</p>
            <div className="grid gap-1 sm:grid-cols-2">{item.variants.map((variant, variantIndex) =>
              <div key={variantIndex} className="rounded border border-j-border p-2"><strong>{variant.date}</strong>{ref(variant.source)}</div>)}</div>
          </div>)}
        </div>}
      </section>

      <section className={panel}>
        <h3 className="font-semibold">История решений</h3>
        <p className="text-xs text-j-secondary">Храни в заметках «Решение:», «Причина:», затем «Изменение:». Анализ покажет источники и не будет переписывать историю.</p>
        {!analysis.decisions.length && <Status>Записанных решений не найдено.</Status>}
        {analysis.decisions.map((item, index) => <div key={index}>
          <p>{item.decision}{item.reason && " · Основание: " + item.reason}</p>
          {ref(item.source)}
          {item.reason_source && ref(item.reason_source)}
          {item.changes.map((change, changeIndex) => <div key={changeIndex} className="ml-3">
            <p className="text-j-secondary">Изменение: {change.text}{change.date && " · " + change.date}</p>{ref(change.source)}
          </div>)}
        </div>)}
      </section>

      <section className={panel}>
        <h3 className="font-semibold">Связанные заметки и задачи</h3>
        {!analysis.related_notes.length && !analysis.related_tasks.length && <Status>Подтверждённых связей нет.</Status>}
        {analysis.related_notes.map((item, index) => ref(item, String(index)))}
        {analysis.related_tasks.map((item) => <p key={item.id}>{item.title} · {item.status}</p>)}
      </section>

      <section className={panel}>
        <h3 className="font-semibold">Возможно, забытые расходы{analysis.work && " · " + analysis.work}</h3>
        {!analysis.lessons.length && <Status>По похожим работам новых подсказок нет.</Status>}
        {analysis.lessons.map((item, index) => <div key={index}>
          <p>{item.cost} · {item.work}</p>{ref(item.source)}
        </div>)}
      </section>
      {analysis.warnings.length > 0 && <ul className="list-inside list-disc text-j-warning">{analysis.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
    </>}
    <Status error>{job.error}</Status>
    <Status>{job.busy ? "Проверяю сохранённую версию…" : null}</Status>
  </div>;
}
