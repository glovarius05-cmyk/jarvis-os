import { translate } from "../utils/uiLanguage";
import type { AppLanguage } from "../utils/appLanguage";
import { useEffect, useRef, useState } from "react";
import { Linking, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { COLORS } from "../constants/theme";
import { actionForContact, type AndroidContactNumber } from "../utils/androidContactMatches";
import type { AppPhoneAction, PhoneCommandResult } from "../utils/androidPhoneCommand";
import { findAndroidContactNumbers, openConfirmedPhoneAction, type ContactSearchResult } from "../utils/androidPhoneLauncher";

type Props = { command: NonNullable<PhoneCommandResult>; onClose(): void; language: AppLanguage };
const errors = {
  denied: "Доступ к контактам не предоставлен. Можно повторить поиск или продиктовать номер.",
  blocked: "Доступ к контактам выключен. Разреши его в настройках Android или продиктуй номер.",
  unsupported: "Поиск контактов доступен в новой сборке Jarvis для Android.",
  failed: "Не удалось прочитать контакты. Можно повторить поиск или указать номер.",
} as const;

export function PhoneActionSheet({ command, onClose, language }: Props) {
  const t = (label: string) => translate(language, label);
  const [query, setQuery] = useState(() => "contact" in command ? command.contact.name : "");
  const [search, setSearch] = useState<ContactSearchResult | null>(null);
  const [selected, setSelected] = useState<AndroidContactNumber | null>(null);
  const [busy, setBusy] = useState(false);
  const [launchError, setLaunchError] = useState(false);
  const mounted = useRef(true);
  const locked = useRef(false);
  const lookedUpOnShow = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const contact = "contact" in command ? command.contact : null;
  const action = "action" in command ? command.action
    : contact && selected ? actionForContact(contact, selected) : null;
  const hint = "clarification" in command ? t(command.clarification)
    : contact ? t(contact.kind === "sms" ? "Найти получателя SMS:" : "Найти контакт:") + " " + contact.name
    : action?.kind === "dial" ? t("Открыть звонилку") + ": " + action.phone
    : action?.kind === "sms" ? t("Черновик SMS для") + " " + action.phone + ":\n" + action.message
    : action?.kind === "camera" ? t("Открыть камеру")
    : action?.kind === "wifi" ? t("Открыть настройки Wi-Fi")
    : action?.kind === "alarm" ? t("Будильник на") + " " + String(action.hours).padStart(2, "0") + ":" + String(action.minutes).padStart(2, "0")
    : t("Открыть");

  async function find() {
    if (!contact || query.trim().length < 2 || locked.current) return;
    locked.current = true;
    setBusy(true);
    try {
      const result = await findAndroidContactNumbers(query.trim());
      if (mounted.current) setSearch(result);
    } finally {
      locked.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  async function open(actionToOpen: AppPhoneAction) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setLaunchError(false);
    try {
      const opened = await openConfirmedPhoneAction(actionToOpen);
      if (!mounted.current) return;
      if (opened) onClose();
      else if (mounted.current) setLaunchError(true);
    } catch {
      if (mounted.current) setLaunchError(true);
    } finally {
      locked.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  const actionLabel = action?.kind === "sms" ? t("Открыть черновик SMS")
    : action?.kind === "dial" ? t("Открыть звонилку") : t("Открыть");

  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose}
      onShow={() => {
        if (contact && !lookedUpOnShow.current) {
          lookedUpOnShow.current = true;
          void find();
        }
      }}>
      <View style={styles.overlay} accessibilityViewIsModal>
        <View style={styles.panel}>
          <View style={styles.heading}>
            <Text accessibilityRole="header" style={styles.title}>{t("Команда телефона")}</Text>
            <Pressable accessibilityRole="button" onPress={onClose} style={styles.button}>
              <Text style={styles.action}>{t("Закрыть")}</Text>
            </Pressable>
          </View>
          <ScrollView contentContainerStyle={styles.content}>
            <Text style={styles.text}>{hint}</Text>
            {contact && !selected && (
              <>
                <Text style={styles.hint}>{t("Поиск выполняется только в адресной книге телефона.")}</Text>
                <TextInput accessibilityLabel={t("Имя контакта")} value={query}
                  onChangeText={text => { setQuery(text); setSearch(null); setSelected(null); }}
                  editable={!busy} maxLength={75} placeholder={t("Имя в контактах")}
                  placeholderTextColor={COLORS.textMuted} style={styles.query}
                  returnKeyType="search" onSubmitEditing={() => { void find(); }} />
                {search && search.status !== "ok" && <Text style={styles.hint}>{t(errors[search.status])}</Text>}
                {search?.status === "ok" && search.entries.length === 0 && (
                  <Text style={styles.hint}>{t("Совпадений нет. Попробуй полное имя или номер.")}</Text>
                )}
                <Pressable accessibilityRole="button" onPress={() => { void find(); }}
                  disabled={busy || query.trim().length < 2} style={styles.button}>
                  <Text style={styles.action}>{busy ? t("Ищу…") : t("Найти в контактах")}</Text>
                </Pressable>
                {search?.status === "blocked" && (
                  <Pressable accessibilityRole="button" onPress={() => { void Linking.openSettings().catch(() => undefined); }} style={styles.button}>
                    <Text style={styles.action}>{t("Настройки Android")}</Text>
                  </Pressable>
                )}
                {search?.status === "ok" && search.entries.map((entry) => (
                  <Pressable accessibilityRole="button" key={entry.contactId + ":" + entry.phone}
                    onPress={() => { setLaunchError(false); setSelected(entry); }} style={styles.button}>
                    <Text style={styles.text}>{entry.name}</Text>
                    <Text style={styles.hint}>{entry.phone}{entry.label ? " · " + entry.label : ""}</Text>
                  </Pressable>
                ))}
              </>
            )}
            {selected && (
              <>
                <Text style={styles.text}>{selected.name} · {selected.phone}</Text>
                {contact?.kind === "sms" && <Text selectable style={styles.text}>{contact.message}</Text>}
                <Pressable accessibilityRole="button" disabled={busy} onPress={() => { setLaunchError(false); setSelected(null); }} style={styles.button}>
                  <Text style={styles.action}>{t("Выбрать другой номер")}</Text>
                </Pressable>
              </>
            )}
            {action && (
              <>
                {action.kind === "dial" && <Text style={styles.hint}>{t("Звонок не начнётся, пока ты не нажмёшь кнопку вызова.")}</Text>}
                {action.kind === "sms" && <Text style={styles.hint}>{t("Сообщение не будет отправлено автоматически.")}</Text>}
                {launchError && <Text style={styles.hint}>{t("Не удалось открыть приложение Android. Попробуй снова.")}</Text>}
                <Pressable accessibilityRole="button" disabled={busy} onPress={() => { void open(action); }} style={styles.button}>
                  <Text style={styles.action}>{busy ? t("Открываю…") : actionLabel}</Text>
                </Pressable>
              </>
            )}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: "rgba(0,0,0,0.65)", justifyContent: "flex-end" },
  panel: { backgroundColor: "#18181b", maxHeight: "80%", padding: 18, paddingBottom: 32, borderTopLeftRadius: 18, borderTopRightRadius: 18 },
  heading: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: 8 },
  content: { gap: 10, paddingTop: 10 },
  title: { color: COLORS.text, fontWeight: "700", fontSize: 18 },
  query: { color: COLORS.text, backgroundColor: "#27272a", borderRadius: 10, padding: 12 },
  text: { color: COLORS.text, fontSize: 16 },
  hint: { color: COLORS.textMuted, fontSize: 14 },
  button: { padding: 12, borderRadius: 10, backgroundColor: "#27272a" },
  action: { color: COLORS.amber, fontSize: 15, fontWeight: "600" },
});
