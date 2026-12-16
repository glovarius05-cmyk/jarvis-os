import type { IntegrationProviderMeta } from "../api/client";

const labels: Record<string, string> = {
  read: "Только чтение",
  send: "Чтение и отправка",
  compose: "Чтение, черновики и отправка",
  events: "Чтение и изменение событий",
};

export function needsGoogleConsent(id: string) {
  return id === "gmail" || id === "google_calendar";
}

// Scope values come from the server's own allowlist, never from a text input.
export function googleChoices(provider: IntegrationProviderMeta) {
  if (!needsGoogleConsent(provider.id)) return [];
  const keys = provider.id === "gmail" ? ["read", "send", "compose"] : ["read", "events"];
  return keys.flatMap(key => {
    const scopes = provider.oauth_scope_presets?.[key];
    return scopes?.length ? [{ key, label: labels[key], scopes }] : [];
  });
}

export function connectionAccess(provider: IntegrationProviderMeta, scopes: string[]) {
  const granted = new Set(scopes);
  // Previously authorized profiles can include modify, or both compose and send.
  const matches = googleChoices(provider).filter(({ scopes }) => scopes.every(s => granted.has(s)));
  const mostSpecific = matches.at(-1);
  if (!mostSpecific || scopes.some(s => s !== "openid" && !matches.some(m => m.scopes.includes(s)))) {
    return "Особый набор прав: проверьте доступ в Google";
  }
  return mostSpecific.label;
}
