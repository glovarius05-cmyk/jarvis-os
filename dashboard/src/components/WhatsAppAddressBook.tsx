import { useEffect, useState, type FormEvent } from "react";
import { api, type WhatsAppContact } from "../api/client";

export function WhatsAppAddressBook() {
  const [show, setShow] = useState(false);
  const [items, setItems] = useState<WhatsAppContact[] | null>(null);
  const [editing, setEditing] = useState<string>();
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!show) return;
    let active = true;
    setError("");
    void api.whatsappContacts().then(({ contacts }) => { if (active) setItems(contacts); })
      .catch((err) => {
        if (active) setError(err instanceof Error && err.message.includes("Authentication required")
          ? "Войди как администратор Jarvis, чтобы открыть контакты." : "Не удалось загрузить контакты.");
      });
    return () => { active = false; };
  }, [show]);

  function clear() { setEditing(undefined); setName(""); setPhone(""); }

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const saved = await api.saveWhatsAppContact({ name, phone }, editing);
      setItems((old) => [...(old || []).filter((item) => item.id !== saved.id), saved]
        .sort((a, b) => a.name.localeCompare(b.name)));
      clear();
    } catch {
      setError("Не удалось сохранить контакт. Проверь имя и номер с кодом страны.");
    } finally { setBusy(false); }
  }

  async function remove(contact: WhatsAppContact) {
    if (!window.confirm("Удалить контакт «" + contact.name + "» из адресной книги Jarvis?")) return;
    setBusy(true);
    setError("");
    try {
      await api.deleteWhatsAppContact(contact.id);
      setItems((old) => (old || []).filter((c) => c.id !== contact.id));
      if (editing === contact.id) clear();
    } catch { setError("Не удалось удалить контакт."); }
    finally { setBusy(false); }
  }

  return (
    <section className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
      <button type="button" aria-expanded={show} disabled={busy} onClick={() => setShow(!show)}
        className="text-sm font-semibold text-zinc-100">Адресная книга WhatsApp {show ? "▴" : "▾"}</button>
      {show && <>
        <p className="text-xs text-zinc-400">Добавь контакт вручную, затем попроси Jarvis написать ему по имени.
          Контакты из WhatsApp не импортируются. Отправка текста требует подтверждения.</p>
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => void save(e)}>
          <label className="grid gap-1 text-xs text-zinc-300">Имя
            <input required maxLength={100} value={name} disabled={busy} onChange={(e) => setName(e.target.value)}
              className="rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5" />
          </label>
          <label className="grid gap-1 text-xs text-zinc-300">Телефон с кодом страны
            <input required maxLength={28} type="tel" placeholder="+375…" value={phone} disabled={busy}
              onChange={(e) => setPhone(e.target.value)} className="rounded border border-zinc-700 bg-zinc-950 px-2 py-1.5" />
          </label>
          <button disabled={busy || items === null} type="submit" className="rounded border border-zinc-700 px-2 py-1.5 text-xs disabled:opacity-50">
            {editing ? "Сохранить" : "Добавить контакт"}
          </button>
          {editing && <button type="button" onClick={clear} disabled={busy} className="px-2 py-1.5 text-xs text-zinc-400">Отмена</button>}
        </form>
        {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
        {!error && items === null && <p className="text-xs text-zinc-400">Загрузка контактов…</p>}
        {items?.length === 0 && <p className="text-xs text-zinc-400">Контактов пока нет.</p>}
        {items && items.length > 0 && <ul className="space-y-1">
          {items.map((item) => <li key={item.id} className="flex flex-wrap items-center gap-2 border-b border-zinc-800 py-1.5 text-xs">
            <span className="text-zinc-200">{item.name}</span><span className="text-zinc-500">…{item.phone.slice(-4)}</span>
            {/^[1-9][0-9]{7,14}$/.test(item.phone) && <a
              className="text-emerald-300 underline" href={`https://wa.me/${item.phone}`}
              target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer"
              title="Открывает чат; сообщение не отправляется">Открыть WhatsApp</a>}
            <button type="button" disabled={busy} className="text-emerald-300"
              onClick={() => { setEditing(item.id); setName(item.name); setPhone("+" + item.phone); }}>Изменить</button>
            <button type="button" disabled={busy} className="text-rose-300" onClick={() => void remove(item)}>Удалить</button>
          </li>)}
        </ul>}
      </>}
    </section>
  );
}
