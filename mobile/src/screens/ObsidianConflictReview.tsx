import React, { useRef, useState } from "react";
import { ActivityIndicator, Modal, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import type { JarvisApiClient } from "../api/client";
import { COLORS } from "../constants/theme";
import type { ObsidianSyncConfig } from "../types/api";
import type { AppLanguage } from "../utils/appLanguage";
import { readObsidianConflict } from "../utils/obsidianSync";
import { translate } from "../utils/uiLanguage";

export function ObsidianConflictReview({ client, config, language, onClose }: {
  client: JarvisApiClient; config: ObsidianSyncConfig; language: AppLanguage; onClose: () => void;
}) {
  const t = (label: string) => translate(language, label);
  const sequence = useRef(0);
  const [path, setPath] = useState<string | null>(null);
  const [result, setResult] = useState<{ local: string | null; server: string | null } | null>(null);
  const [failed, setFailed] = useState(false);
  const open = async (note: string) => {
    const seq = ++sequence.current;
    setPath(note); setResult(null); setFailed(false);
    try {
      const versions = await readObsidianConflict(client, config, note);
      if (seq === sequence.current) setResult(versions);
    } catch {
      if (seq === sequence.current) setFailed(true);
    }
  };
  const back = () => {
    ++sequence.current;
    setPath(null); setResult(null); setFailed(false);
  };
  const close = () => { ++sequence.current; onClose(); };
  return (
    <Modal visible animationType="slide" onRequestClose={path ? back : close}>
      <View style={styles.root}>
        <View style={styles.header}>
          <Pressable accessibilityRole="button" onPress={path ? back : close}>
            <Text style={styles.action}>{t(path ? "Назад" : "Закрыть")}</Text>
          </Pressable>
          <Text style={styles.title}>{t("Конфликты синхронизации")}</Text>
        </View>
        <ScrollView key={path ?? ""} contentContainerStyle={styles.content}>
          <Text style={styles.text}>{t("Просмотр не изменяет файлы.")}</Text>
          {path === null ? (
            (config.lastSyncConflicts ?? []).map(note => (
              <Pressable key={note} accessibilityRole="button" onPress={() => void open(note)} style={styles.card}>
                <Text style={styles.action}>{note}</Text>
              </Pressable>
            ))
          ) : (
            <>
              <Text style={styles.title}>{path}</Text>
              {result ? (
                ([["На телефоне", result.local], ["На сервере", result.server]] as const).map(([label, value]) => (
                  <View key={label} style={styles.card}>
                    <Text style={styles.title}>{t(label)}</Text>
                    <Text selectable style={styles.text}>{value === null ? t("Файл отсутствует") : value || t("Пустая заметка")}</Text>
                  </View>
                ))
              ) : failed ? (
                <Pressable accessibilityRole="button" onPress={() => void open(path)}>
                  <Text style={styles.action}>{t("Не удалось прочитать версии. Повторить")}</Text>
                </Pressable>
              ) : <ActivityIndicator accessibilityLabel={t("Загрузка...")} />}
            </>
          )}
        </ScrollView>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: COLORS.bg, paddingTop: 44 },
  header: { flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 16, padding: 16 },
  content: { padding: 16, gap: 12 },
  title: { color: COLORS.text, fontSize: 17, fontWeight: "600" },
  action: { color: COLORS.sky, fontSize: 15 },
  text: { color: COLORS.text, fontSize: 15 },
  card: { borderWidth: 1, borderColor: COLORS.textMuted, borderRadius: 10, padding: 12, gap: 8 },
});
