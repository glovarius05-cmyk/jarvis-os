import React, { useCallback, useEffect, useState } from "react";
import { FlatList, Pressable, RefreshControl, StyleSheet, Text, TextInput, View } from "react-native";
import { JarvisApiError, type JarvisApiClient } from "../api/client";
import { COLORS } from "../constants/theme";
import type { MobileFeedNote, MobileNoteCollection, MobileNotesPage, PersonalNoteFilters } from "../types/api";
import type { AppLanguage } from "../utils/appLanguage";
import { noteDayRange } from "../utils/noteFeedFilters";
import { translate } from "../utils/uiLanguage";

const defaults: PersonalNoteFilters = { q: "", tag: "", day: null, view: "active", open_tasks: false };

export function PersonalNotesFeed({ brain, client, language, revision, onOpen, onLibrary }: {
  brain: string; client: JarvisApiClient; language: AppLanguage; revision: number;
  onOpen: (path: string) => void; onLibrary: () => void;
}) {
  const t = useCallback((label: string) => translate(language, label), [language]);
  const [draft, setDraft] = useState(defaults);
  const [applied, setApplied] = useState(defaults);
  const [data, setData] = useState<MobileNotesPage | null>(null);
  const [pinned, setPinned] = useState<MobileFeedNote[]>([]);
  const [collections, setCollections] = useState<MobileNoteCollection[]>([]);
  const [offset, setOffset] = useState(0);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const [error, setError] = useState("");
  const [formError, setFormError] = useState("");

  useEffect(() => {
    let current = true;
    void client.listNoteCollections(brain).then(r => {
      if (current && r.brain === brain) setCollections(r.collections);
    }, () => {});
    return () => { current = false; };
  }, [brain, client, retry]);

  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => {
      setBusy(true);
      setError("");
      setUnavailable(false);
      setData(null);
      setPinned([]);
      if (applied.view === "active") {
        void client.listPersonalNotes(brain, { ...applied, view: "pinned" }).then(r => {
          if (current && r.brain === brain) setPinned(r.notes.slice(0, 4));
        }, () => {});
      }
      void client.listPersonalNotes(brain, applied, offset).then(r => {
        if (!current || r.brain !== brain) return;
        if (!r.notes.length && offset > 0) setOffset(Math.max(0, offset - 20));
        else setData(r);
      }, e => {
        if (!current) return;
        setUnavailable(e instanceof JarvisApiError && (e.status === 404 || e.status === 405));
        setError(t("Не удалось загрузить ленту"));
      }).finally(() => { if (current) setBusy(false); });
    }, 0);
    return () => { current = false; clearTimeout(timer); };
  }, [brain, client, applied, offset, retry, revision, t]);

  function apply(next: PersonalNoteFilters) {
    const normalized = { ...next, q: next.q.trim(), tag: next.tag.trim(), day: next.day?.trim() || null };
    if (normalized.day && !noteDayRange(normalized.day)) {
      setFormError(t("Введите корректную дату ГГГГ-ММ-ДД"));
      return;
    }
    setFormError("");
    setDraft(normalized);
    setOffset(0);
    setApplied(normalized);
  }

  function card(item: MobileFeedNote) {
    return (
      <View key={item.path} style={styles.card}>
        <Pressable accessibilityRole="button" accessibilityLabel={item.title} onPress={() => onOpen(item.path)}>
          <Text style={styles.title}>{item.title}</Text>
          {!!item.created_at && <Text style={styles.secondary}>{new Date(item.created_at * 1000).toLocaleDateString(language)}</Text>}
          {!!item.preview && <Text style={styles.preview} numberOfLines={3}>{item.preview}</Text>}
        </Pressable>
        <View style={styles.row}>
          {item.tags.slice(0, 8).map(tag => <Pressable key={tag} accessibilityRole="button" style={styles.button}
            onPress={() => apply({ ...applied, tag })}><Text style={styles.secondary}>#{tag}</Text></Pressable>)}
        </View>
      </View>
    );
  }

  const header = (
    <View style={styles.header}>
      <View style={styles.row}>
        {([["active", "Обычные"], ["pinned", "Закреплённые"], ["archived", "Архив"]] as const).map(([view, label]) => (
          <Pressable key={view} accessibilityRole="button" accessibilityState={{ selected: applied.view === view }}
            style={[styles.button, applied.view === view && styles.selected]}
            onPress={() => apply({ ...applied, view })}><Text style={styles.text}>{t(label)}</Text></Pressable>
        ))}
      </View>
      {!!collections.length && <View style={styles.row}>
        <Text style={styles.secondary}>{t("Подборки")}</Text>
        {collections.map(item => <Pressable key={item.id} style={styles.button} accessibilityRole="button"
          onPress={() => apply(item)}><Text style={styles.text}>{item.name}</Text></Pressable>)}
      </View>}
      <TextInput style={styles.input} accessibilityLabel={t("Текст заметки")} placeholder={t("Текст заметки")}
        placeholderTextColor={COLORS.textMuted} value={draft.q} maxLength={200}
        returnKeyType="search" onSubmitEditing={() => apply(draft)} onChangeText={q => setDraft({ ...draft, q })} />
      <View style={styles.row}>
        <TextInput style={[styles.input, styles.field]} autoCapitalize="none" accessibilityLabel={t("Тег заметки")}
          placeholder="#тег" placeholderTextColor={COLORS.textMuted} value={draft.tag} maxLength={128}
          onChangeText={tag => setDraft({ ...draft, tag })} onSubmitEditing={() => apply(draft)} />
        <TextInput style={[styles.input, styles.field]} accessibilityLabel={t("Дата создания")}
          placeholder="YYYY-MM-DD" placeholderTextColor={COLORS.textMuted} value={draft.day ?? ""} maxLength={10}
          onChangeText={day => setDraft({ ...draft, day })} onSubmitEditing={() => apply(draft)} />
      </View>
      <Pressable style={styles.button} accessibilityRole="checkbox" accessibilityState={{ checked: draft.open_tasks }}
        onPress={() => setDraft({ ...draft, open_tasks: !draft.open_tasks })}>
        <Text style={styles.text}>{draft.open_tasks ? "☑ " : "☐ "}{t("Только незакрытые чек-листы")}</Text>
      </Pressable>
      <View style={styles.row}>
        <Pressable style={styles.button} accessibilityRole="button" onPress={() => apply(draft)}><Text style={styles.text}>{t("Найти")}</Text></Pressable>
        <Pressable style={styles.button} accessibilityRole="button" onPress={() => apply(defaults)}><Text style={styles.text}>{t("Сбросить")}</Text></Pressable>
      </View>
      {!!formError && <Text accessibilityLiveRegion="polite" style={styles.secondary}>{formError}</Text>}
      {!!pinned.length && <View style={styles.header}><Text style={styles.title}>{t("Закреплённые")}</Text>{pinned.map(card)}</View>}
    </View>
  );

  return <FlatList style={styles.list} data={data?.notes ?? []} keyExtractor={item => item.path}
    ListHeaderComponent={header} renderItem={({ item }) => card(item)} keyboardShouldPersistTaps="handled"
    refreshControl={<RefreshControl refreshing={busy} onRefresh={() => { setOffset(0); setRetry(x => x + 1); }} tintColor={COLORS.amber} />}
    ListEmptyComponent={!pinned.length ? <View style={styles.header}>
      <Text accessibilityLiveRegion="polite" style={styles.secondary}>
        {unavailable ? t("Лента требует обновления сервера. Библиотека доступна.") : error || t(busy ? "Загрузка заметок..." : "Нет подходящих заметок")}
      </Text>
      {unavailable && <Pressable style={styles.button} accessibilityRole="button" onPress={onLibrary}><Text style={styles.text}>{t("Библиотека")}</Text></Pressable>}
    </View> : undefined}
    ListFooterComponent={<View style={styles.header}>
      {!!data?.limited && <Text style={styles.secondary}>{t("В больших заметках просмотрен только начальный фрагмент")}</Text>}
      <View style={styles.row}>
        {!busy && offset > 0 && <Pressable style={styles.button} accessibilityRole="button"
          onPress={() => setOffset(Math.max(0, offset - 20))}><Text style={styles.text}>{t("Новее")}</Text></Pressable>}
        {!busy && data?.next_offset != null && <Pressable style={styles.button} accessibilityRole="button"
          onPress={() => setOffset(data.next_offset!)}><Text style={styles.text}>{t("Старее")}</Text></Pressable>}
      </View>
    </View>}
  />;
}

const styles = StyleSheet.create({
  list: { flex: 1, paddingHorizontal: 12 },
  header: { gap: 8, paddingVertical: 8 },
  row: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 7 },
  input: { minHeight: 42, borderWidth: 1, borderColor: COLORS.border, borderRadius: 8, paddingHorizontal: 10, color: COLORS.text },
  field: { flex: 1, minWidth: 120 },
  button: { borderWidth: 1, borderColor: COLORS.border, borderRadius: 8, minHeight: 42, paddingHorizontal: 9, justifyContent: "center" },
  selected: { borderColor: COLORS.amber },
  card: { borderWidth: 1, borderColor: COLORS.border, borderRadius: 10, marginBottom: 8, padding: 11, gap: 6 },
  title: { color: COLORS.text, fontWeight: "600", fontSize: 15 },
  text: { color: COLORS.text, fontSize: 13 },
  secondary: { color: COLORS.textSecondary, fontSize: 12 },
  preview: { color: COLORS.text, fontSize: 13, marginTop: 3 },
});
