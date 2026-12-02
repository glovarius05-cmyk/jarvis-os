import ru from "./ru.json";
import en from "./en.json";
import pl from "./pl.json";

export type UiLang = "ru" | "en" | "pl";

const DICTS: Record<UiLang, Record<string, string>> = { ru, en, pl };

export function translate(lang: UiLang, key: string): string {
  return DICTS[lang]?.[key] ?? DICTS.en[key] ?? key;
}
