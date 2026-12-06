import ru from "./ru.json";
import en from "./en.json";
import pl from "./pl.json";

export const UI_LANGUAGES = [
  { id: "ru", label: "Русский", speechLocale: "ru-RU" },
  { id: "en", label: "English", speechLocale: "en-US" },
  { id: "pl", label: "Polski", speechLocale: "pl-PL" },
] as const;

export type UiLang = (typeof UI_LANGUAGES)[number]["id"];
export const UI_LANG_STORAGE_KEY = "jarvis_ui_language";

export function isUiLang(value: unknown): value is UiLang {
  return UI_LANGUAGES.some(({ id }) => id === value);
}

export function speechLocale(lang: UiLang): string {
  return UI_LANGUAGES.find(({ id }) => id === lang)!.speechLocale;
}

const DICTS: Record<UiLang, Record<string, string>> = { ru, en, pl };

export function translate(lang: UiLang, key: string): string {
  return DICTS[lang]?.[key] ?? DICTS.en[key] ?? key;
}
