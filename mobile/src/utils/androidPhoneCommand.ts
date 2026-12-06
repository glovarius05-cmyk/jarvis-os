import type { ContactLookup } from "./androidContactMatches";

export type AppPhoneAction =
  | { kind: "camera" }
  | { kind: "wifi" }
  | { kind: "dial"; phone: string }
  | { kind: "sms"; phone: string; message: string }
  | { kind: "alarm"; hours: number; minutes: number };

export type PhoneCommandResult =
  | { action: AppPhoneAction; preview: string }
  | { contact: ContactLookup; preview: string }
  | { clarification: string }
  | null;

function parseNumber(input: string): string | null {
  if (!/^\+?[\d() -]+$/.test(input)) return null;
  const normalized = input.replace(/[() -]/g, "");
  return /^\+?\d{7,15}$/.test(normalized) ? normalized : null;
}

function parseName(input: string): string | null {
  const name = input.trim().normalize("NFC");
  return name.length >= 2 && name.length <= 75 &&
    /^\p{L}[\p{L} .’'-]*$/u.test(name) ? name : null;
}

/** Applies only to the user's explicit local command input; never to an LLM reply. */
export function parsePhoneCommand(input: string): PhoneCommandResult {
  const text = input.trim().normalize("NFC");
  if (!text || text.length > 600 || /[\x00-\x1F\x7F]/.test(text)) return null;
  if (/^открой камеру[.!]?$/iu.test(text)) {
    return { action: { kind: "camera" }, preview: "Открыть камеру" };
  }
  if (/^открой (?:настройки )?(?:wi[-‑ ]?fi|вай[-‑ ]?фай)[.!]?$/iu.test(text)) {
    return { action: { kind: "wifi" }, preview: "Открыть настройки Wi-Fi" };
  }
  const alarm = /^(?:поставь|установи) будильник на (\d{1,2})[:.](\d{2})[.!]?$/iu.exec(text);
  if (alarm) {
    const hours = Number(alarm[1]), minutes = Number(alarm[2]);
    if (hours > 23 || minutes > 59) return { clarification: "Укажи время в формате 07:30." };
    return { action: { kind: "alarm", hours, minutes },
      preview: "Будильник на " + String(hours).padStart(2,"0") + ":" + String(minutes).padStart(2,"0") };
  }
  const dial = /^(?:позвони|набери|можешь (?:позвонить|набрать))\s*[,!:—-]?\s+(?:на |по номеру )?(.+?)[.!]?$/iu.exec(text);
  if (dial) {
    const phone = parseNumber(dial[1]);
    if (phone) return { action: { kind: "dial", phone }, preview: "Открыть звонилку: " + phone };
    const name = parseName(dial[1]);
    return name ? { contact: { kind: "dial", name }, preview: "Найти контакт: " + name }
      : { clarification: "Укажи имя из адресной книги или обычный номер телефона." };
  }
  const sms = /^(?:напиши|подготовь) (?:sms|смс) (.+?)(?:\s*:\s*|\s*,?\s+текст(?=[\s:])\s*:?\s+)(.+)$/iu.exec(text);
  if (sms) {
    const recipient = sms[1].trim(), message = sms[2].trim();
    const phone = parseNumber(recipient), name = phone ? null : parseName(recipient);
    if ((!phone && !name) || !message || message.length > 500) {
      return { clarification: "Укажи имя или номер и текст до 500 символов: «Подготовь SMS Анне: текст»." };
    }
    if (phone) return { action: { kind: "sms", phone, message }, preview: "Черновик SMS для " + phone + ":\n" + message };
    return name ? { contact: { kind: "sms", name, message }, preview: "Найти получателя SMS: " + name } : null;
  }
  return null;
}
