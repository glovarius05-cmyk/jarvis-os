import { createContext, useContext } from "react";
import type { UiLang } from "./index";
import translations from "./ui-labels.json";

const labels: Record<string, Record<UiLang, string>> = translations;
export const UiLocale = createContext<UiLang>("ru");

export function localizeUiLabel(lang: UiLang) {
  return (label: string) => Object.hasOwn(labels, label) ? labels[label]?.[lang] || label : label;
}

export function useUiLabels() {
  return localizeUiLabel(useContext(UiLocale));
}
