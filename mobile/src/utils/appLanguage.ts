export const APP_LANGUAGES = ["ru", "en", "pl"] as const;
export type AppLanguage = (typeof APP_LANGUAGES)[number];

export const LANGUAGE_LABELS: Record<AppLanguage, string> = {
  ru: "Русский",
  en: "English",
  pl: "Polski",
};

export function normalizeAppLanguage(value: unknown): AppLanguage {
  return value === "en" || value === "pl" ? value : "ru";
}

export const SPEECH_LOCALES: Readonly<Record<AppLanguage, string>> = { ru: "ru-RU", en: "en-US", pl: "pl-PL" };
