import { translate } from "../utils/uiLanguage";
import type { AppLanguage } from "../utils/appLanguage";
import { Ionicons } from "@expo/vector-icons";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import type { JarvisApiClient } from "../api/client";
import { ObsidianConflictReview } from "./ObsidianConflictReview";
import { PersonalNotesFeed } from "./PersonalNotesFeed";
import { COLORS } from "../constants/theme";
import type { BrainGraphNode, BrainItem, BrainSearchHit, ObsidianSyncConfig, PersonalNoteFilters } from "../types/api";

interface Props {
  language: AppLanguage;
  client: JarvisApiClient;
  activeBrain: string;
  brains: BrainItem[];
  onChangeBrain: (brainName: string) => Promise<void>;
  onRefreshBrains: () => Promise<void>;
  syncConfig: ObsidianSyncConfig | null;
  syncingVault: boolean;
  syncFeedback: "success" | "partial" | "error" | null;
  onPickSyncFolder: () => Promise<void>;
  onToggleAutoSync: () => Promise<void>;
  onSyncNow: () => Promise<void>;
  onClearSyncFolder: () => Promise<void>;
}

export function VaultScreen({
  client,
  language,
  activeBrain,
  brains,
  onChangeBrain,
  onRefreshBrains,
  syncConfig,
  syncingVault,
  syncFeedback,
  onPickSyncFolder,
  onToggleAutoSync,
  onSyncNow,
  onClearSyncFolder,
}: Props) {
  const t = useCallback((label: string) => translate(language, label), [language]);
  const [vaultView, setVaultView] = useState<"feed" | "library">("feed");
  const [feedRevision, setFeedRevision] = useState(0);
  const [nodes, setNodes] = useState<BrainGraphNode[]>([]);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [searchHits, setSearchHits] = useState<BrainSearchHit[] | null>(null);
  const [searching, setSearching] = useState(false);

  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [noteContent, setNoteContent] = useState("");
  const [editing, setEditing] = useState(false);
  const [savingNote, setSavingNote] = useState(false);
  const [deletingNote, setDeletingNote] = useState(false);
  const busyDelete = useRef(false);
  const noteSequence = useRef(0);
  const statusBusy = useRef(false);
  const [changingStatus, setChangingStatus] = useState(false);
  const [showConflicts, setShowConflicts] = useState(false);
  const hasConflicts = !!syncConfig?.lastSyncConflicts?.length && syncConfig.brain === activeBrain;
  useEffect(() => { setShowConflicts(false); }, [activeBrain, syncConfig?.folderUri, syncingVault]);
  const [noteVersion, setNoteVersion] = useState<{ brain: string; path: string; sha256: string; canDelete: boolean; status?: PersonalNoteFilters["view"] | null } | null>(null);

  const closeNote = () => {
    if (busyDelete.current || savingNote || statusBusy.current) return;
    noteSequence.current += 1;
    setSelectedPath(null);
    setNoteVersion(null);
  };

  useEffect(() => {
    noteSequence.current += 1;
    const id = setTimeout(() => {
      setSelectedPath(null);
      setNoteVersion(null);
    }, 0);
    return () => clearTimeout(id);
  }, [activeBrain]);

  const [newNoteModal, setNewNoteModal] = useState(false);
  const [newNotePath, setNewNotePath] = useState("");
  const [newNoteBody, setNewNoteBody] = useState("");

  const [newBrainModal, setNewBrainModal] = useState(false);
  const [newBrainName, setNewBrainName] = useState("");

  const loadGraph = useCallback(async () => {
    if (vaultView !== "library") return;
    setLoading(true);
    try {
      const res = await client.getBrainGraph(activeBrain);
      setNodes(res.nodes || []);
    } catch (e) {
      Alert.alert(t("Ошибка Vault"), e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [activeBrain, client, t, vaultView]);

  useEffect(() => {
    const id = setTimeout(() => {
      setSearchHits(null);
      setQuery("");
      void loadGraph();
    }, 0);
    return () => clearTimeout(id);
  }, [loadGraph]);

  const handleSearch = async () => {
    const q = query.trim();
    if (!q) {
      setSearchHits(null);
      return;
    }
    setSearching(true);
    try {
      const res = await client.searchBrain(q, activeBrain, 30);
      setSearchHits(res.hits || []);
    } catch (e) {
      Alert.alert(t("Ошибка поиска"), e instanceof Error ? e.message : String(e));
    } finally {
      setSearching(false);
    }
  };

  const openNote = async (path: string) => {
    if (busyDelete.current) return;
    const seq = ++noteSequence.current;
    setNoteVersion(null);
    setSelectedPath(path);
    setEditing(false);
    setNoteContent(t("Загрузка..."));
    try {
      const res = await client.readBrainFile(path, activeBrain);
      if (seq !== noteSequence.current) return;
      setNoteContent(res.content);
      if (res.sha256) setNoteVersion({ brain: activeBrain, path, sha256: res.sha256, canDelete: res.can_delete === true, status: res.note_status });
    } catch (e) {
      if (seq === noteSequence.current)
        setNoteContent(`${t("Не удалось прочитать заметку:")} ${e instanceof Error ? e.message : String(e)}`);
    }
  };

  const handleSaveNote = async () => {
    if (!selectedPath || savingNote || busyDelete.current || !noteVersion || noteVersion.brain !== activeBrain || noteVersion.path !== selectedPath) return;
    const seq = noteSequence.current;
    setSavingNote(true);
    try {
      const res = await client.writeBrainFile(selectedPath, noteContent, activeBrain, noteVersion.sha256);
      if (seq === noteSequence.current) {
        setEditing(false);
        setNoteVersion((v) => v && res.sha256 ? { ...v, sha256: res.sha256 } : v);
      }
      setFeedRevision(value => value + 1);
      await loadGraph();
    } catch (e) {
      Alert.alert(t("Ошибка сохранения"), e instanceof Error ? e.message : String(e));
    } finally {
      setSavingNote(false);
    }
  };

  const changeNoteStatus = async (status: PersonalNoteFilters["view"]) => {
    const v = noteVersion;
    if (!v?.status || !status || v.brain !== activeBrain || v.path !== selectedPath
      || editing || savingNote || busyDelete.current || statusBusy.current || syncingVault) return;
    const seq = noteSequence.current;
    statusBusy.current = true;
    setChangingStatus(true);
    try {
      await client.updatePersonalNoteStatus(v.path, v.brain, status, v.sha256);
      setFeedRevision(value => value + 1);
      if (seq === noteSequence.current) await openNote(v.path);
    } catch (error) {
      if (seq !== noteSequence.current) return;
      const stale = typeof error === "object" && !!error && "status" in error && error.status === 409;
      Alert.alert(t(stale ? "Заметка изменилась. Откройте её заново." : "Не удалось изменить статус заметки."));
      if (stale) await openNote(v.path);
    } finally {
      statusBusy.current = false;
      setChangingStatus(false);
    }
  };

  const confirmDeleteNote = () => {
    const v = noteVersion;
    if (!v?.canDelete || v.brain !== activeBrain || v.path !== selectedPath || savingNote || busyDelete.current || statusBusy.current) return;
    const seq = noteSequence.current;
    Alert.alert(t("Переместить заметку в корзину?"), v.path + (editing ? "\n" + t("Несохранённые изменения будут потеряны.") : ""), [
      { text: t("Отмена"), style: "cancel" },
      {
        text: t("Удалить"), style: "destructive",
        onPress: async () => {
          if (busyDelete.current || statusBusy.current || seq !== noteSequence.current) return;
          busyDelete.current = true;
          setDeletingNote(true);
          try {
            await client.deleteBrainNote(v.path, v.brain, v.sha256);
            if (seq === noteSequence.current) {
              noteSequence.current += 1;
              setSelectedPath(null);
              setNoteVersion(null);
              setNoteContent("");
              setSearchHits(null);
            }
            setFeedRevision(value => value + 1);
            await loadGraph();
            void onRefreshBrains().catch(() => {});
          } catch (e) {
            Alert.alert(t("Не удалось переместить заметку в корзину."), e instanceof Error ? e.message : String(e));
          } finally {
            busyDelete.current = false;
            setDeletingNote(false);
          }
        },
      },
    ]);
  };

  const handleCreateNote = async () => {
    const title = newNotePath.trim();
    if (!title) {
      Alert.alert(t("Укажите название заметки"));
      return;
    }
    setSavingNote(true);
    try {
      const { path } = await client.createBrainNote(title, newNoteBody, activeBrain);
      setNewNoteModal(false);
      setNewNotePath("");
      setNewNoteBody("");
      setFeedRevision(value => value + 1);
      await loadGraph();
      await openNote(path);
    } catch (e) {
      Alert.alert(t("Ошибка создания"), e instanceof Error ? e.message : String(e));
    } finally {
      setSavingNote(false);
    }
  };

  const handleCreateBrain = async () => {
    const name = newBrainName.trim();
    if (!name) return;
    try {
      await client.createBrain(name, true);
      setNewBrainName("");
      setNewBrainModal(false);
      await onRefreshBrains();
    } catch (e) {
      Alert.alert(t("Ошибка"), e instanceof Error ? e.message : String(e));
    }
  };

  const filteredNodes = nodes.filter((n) => {
    if (!query.trim()) return true;
    const label = `${n.path || n.id} ${n.title || n.label || ""}`.toLowerCase();
    return label.includes(query.trim().toLowerCase());
  }).sort((a, b) => {
    const first = (a.path || a.id).startsWith("wiki/notes/");
    const second = (b.path || b.id).startsWith("wiki/notes/");
    if (first && second) return (b.created_at ?? 0) - (a.created_at ?? 0);
    return Number(second) - Number(first);
  });

  return (
    <View style={styles.container}>
      {/* Top Brain Strip */}
      <View style={styles.header}>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.brainScroll}>
          {brains.map((b) => (
            <Pressable
              key={b.name}
              onPress={() => onChangeBrain(b.name)}
              style={[styles.brainChip, b.name === activeBrain && styles.brainChipActive]}
            >
              <Ionicons
                name="library-outline"
                size={14}
                color={b.name === activeBrain ? "#09090b" : COLORS.textSecondary}
              />
              <Text
                style={[
                  styles.brainChipText,
                  b.name === activeBrain && styles.brainChipTextActive,
                ]}
              >
                {b.name} ({b.note_count})
              </Text>
            </Pressable>
          ))}
          <Pressable onPress={() => setNewBrainModal(true)} style={styles.addChip}>
            <Ionicons name="add" size={16} color={COLORS.amber} />
            <Text style={styles.addChipText}>{t("Мозг")}</Text>
          </Pressable>
        </ScrollView>

        <View style={styles.searchRow}>
          {([["feed", "Лента"], ["library", "Библиотека"]] as const).map(([id, label]) => (
            <Pressable key={id} accessibilityRole="button" accessibilityState={{ selected: vaultView === id }}
              onPress={() => setVaultView(id)} style={[styles.brainChip, vaultView === id && styles.brainChipActive]}>
              <Text style={[styles.brainChipText, vaultView === id && styles.brainChipTextActive]}>{t(label)}</Text>
            </Pressable>
          ))}
          {vaultView === "feed" && <Pressable onPress={() => setNewNoteModal(true)} style={styles.newNoteBtn}
            accessibilityRole="button" accessibilityLabel={t("Новая заметка")}>
            <Ionicons name="add" size={20} color="#09090b" />
          </Pressable>}
        </View>
        {vaultView === "library" && <View style={styles.searchRow}>
          <View style={styles.searchBox}>
            <Ionicons name="search" size={16} color={COLORS.textMuted} />
            <TextInput
              value={query}
              onChangeText={(txt) => {
                setQuery(txt);
                if (!txt.trim()) setSearchHits(null);
              }}
              onSubmitEditing={handleSearch}
              returnKeyType="search"
              placeholder={t("Поиск по Vault (гибридный)...")}
              placeholderTextColor={COLORS.textMuted}
              style={styles.searchInput}
            />
            {!!query && (
              <Pressable
                onPress={() => {
                  setQuery("");
                  setSearchHits(null);
                }}
              >
                <Ionicons name="close-circle" size={18} color={COLORS.textMuted} />
              </Pressable>
            )}
          </View>

          <Pressable onPress={handleSearch} style={styles.iconBtn}>
            {searching ? (
              <ActivityIndicator size="small" color={COLORS.amber} />
            ) : (
              <Ionicons name="arrow-forward" size={18} color={COLORS.amber} />
            )}
          </Pressable>

          <Pressable onPress={() => setNewNoteModal(true)} style={styles.newNoteBtn}>
            <Ionicons name="add" size={20} color="#09090b" />
          </Pressable>
        </View>}

        {/* Android Local Obsidian Auto-Sync Bar */}
        <View style={styles.syncBar}>
          <Pressable disabled={syncingVault} onPress={onPickSyncFolder} style={styles.syncFolderBtn}>
            <Ionicons name="folder-open-outline" size={15} color={COLORS.amber} />
            <View style={{ flex: 1 }}>
              <Text numberOfLines={1} style={styles.syncFolderTitle}>
                {syncConfig?.folderUri ? `Obsidian: ${syncConfig.folderName}` : t("Подключить папку Obsidian")}
              </Text>
              <Text accessibilityLiveRegion="polite" style={styles.syncFolderSub}>
                {!syncConfig?.folderUri ? t("Выберите локальный Vault на телефоне для авто-синхронизации")
                  : syncingVault ? t("Синхронизация…")
                  : syncFeedback === "error" ? t("Ошибка синхронизации")
                  : syncConfig.lastSyncConflicts?.length ? t("Есть конфликты: версии не перезаписаны")
                  : syncFeedback === "partial" || syncConfig.lastSyncErrors ? t("Синхронизация с ошибками")
                  : syncConfig.lastSyncAt ? `${t("Синхронизировано")} · ${new Date(syncConfig.lastSyncAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
                  : t("Готово к синхронизации")}
                {!syncingVault && syncFeedback !== "error" && syncConfig?.lastSummary ? ` · ${syncConfig.lastSummary}` : ""}
              </Text>
            </View>
          </Pressable>

          {hasConflicts && !syncingVault && (
            <Pressable accessibilityRole="button" style={styles.syncNowBtn} onPress={() => setShowConflicts(true)}>
              <Text style={styles.editPillText}>{t("Сравнить версии")}</Text>
            </Pressable>
          )}
          {syncConfig?.folderUri && (
            <View style={styles.syncActions}>
              <Pressable
                onPress={onToggleAutoSync}
                disabled={syncingVault}
                style={[styles.autoPill, syncConfig.autoSync && styles.autoPillActive]}
              >
                <Text style={[styles.autoPillText, syncConfig.autoSync && { color: COLORS.emerald }]}>
                  {syncConfig.autoSync ? t("Авто ВКЛ") : t("Авто ВЫКЛ")}
                </Text>
              </Pressable>

              <Pressable
                onPress={async () => {
                  await onSyncNow();
                  setFeedRevision(value => value + 1);
                  await loadGraph();
                }}
                disabled={syncingVault}
                accessibilityRole="button"
                accessibilityLabel={t("Синхронизация Obsidian")}
                style={styles.syncNowBtn}
              >
                {syncingVault ? (
                  <ActivityIndicator size="small" color={COLORS.amber} />
                ) : (
                  <Ionicons name="sync" size={16} color={COLORS.amber} />
                )}
              </Pressable>

              <Pressable
                onPress={() =>
                  Alert.alert(t("Отключить папку?"), `${t("Отключить автосинхронизацию папки?")}\n${syncConfig.folderName}`, [
                    { text: t("Отмена"), style: "cancel" },
                    { text: t("Отвязать"), style: "destructive", onPress: () => void onClearSyncFolder() },
                  ])
                }
                disabled={syncingVault}
                style={{ padding: 4 }}
              >
                <Ionicons name="close-circle-outline" size={16} color={COLORS.textMuted} />
              </Pressable>
            </View>
          )}
        </View>
      </View>

      {/* Search Results OR Note List */}
      {vaultView === "feed" ? (
        <PersonalNotesFeed key={activeBrain} brain={activeBrain} client={client} language={language}
          revision={feedRevision + (syncConfig?.lastSyncAt ?? 0)} onOpen={(path) => void openNote(path)}
          onLibrary={() => setVaultView("library")} />
      ) : searchHits ? (
        <FlatList
          data={searchHits}
          keyExtractor={(item, idx) => `${item.path}_${idx}`}
          contentContainerStyle={styles.listContent}
          ListEmptyComponent={<Text style={styles.emptyText}>{t("Ничего не найдено по запросу")}</Text>}
          renderItem={({ item }) => (
            <Pressable onPress={() => openNote(item.path)} style={styles.noteCard}>
              <View style={styles.noteTop}>
                <Ionicons name="document-text-outline" size={16} color={COLORS.amber} />
                <Text numberOfLines={1} style={styles.noteTitle}>
                  {item.title || item.path}
                </Text>
              </View>
              <Text numberOfLines={1} style={styles.notePath}>
                {item.path}
              </Text>
              {!!item.snippet && (
                <Text numberOfLines={3} style={styles.noteSnippet}>
                  {item.snippet}
                </Text>
              )}
            </Pressable>
          )}
        />
      ) : (
        <FlatList
          data={filteredNodes}
          keyExtractor={(item) => item.id}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={loadGraph} tintColor={COLORS.amber} />}
          contentContainerStyle={styles.listContent}
          ListEmptyComponent={
            <Text style={styles.emptyText}>
              {loading ? t("Загрузка заметок...") : t("Заметок пока нет. Нажмите + чтобы создать первую.")}
            </Text>
          }
          renderItem={({ item }) => {
            const notePath = item.path || item.id;
            return (
              <Pressable onPress={() => openNote(notePath)} style={styles.noteCard}>
                <View style={styles.noteTop}>
                  <Ionicons name="document-text-outline" size={16} color={COLORS.sky} />
                  <Text numberOfLines={1} style={styles.noteTitle}>
                    {item.title || item.label || notePath}
                  </Text>
                </View>
                <Text numberOfLines={1} style={styles.notePath}>
                  {notePath}
                </Text>
                {Array.isArray(item.tags) && item.tags.length > 0 && (
                  <View style={styles.tagRow}>
                    {item.tags.slice(0, 4).map((t) => (
                      <View key={t} style={styles.tagBadge}>
                        <Text style={styles.tagText}>#{t}</Text>
                      </View>
                    ))}
                  </View>
                )}
              </Pressable>
            );
          }}
        />
      )}

      {showConflicts && hasConflicts && syncConfig && !syncingVault && (
        <ObsidianConflictReview client={client} config={syncConfig} language={language}
          onClose={() => setShowConflicts(false)} />
      )}

      {/* Note Viewer / Editor Modal */}
      <Modal visible={selectedPath !== null} animationType="slide" onRequestClose={closeNote}>
        <View style={styles.modalContainer}>
          <View style={styles.modalHeader}>
            <Pressable onPress={closeNote} disabled={deletingNote || savingNote || changingStatus} style={styles.modalBtn}>
              <Ionicons name="chevron-down" size={22} color={COLORS.text} />
            </Pressable>
            <Text numberOfLines={1} style={styles.modalTitle}>
              {selectedPath}
            </Text>
            {noteVersion?.canDelete && noteVersion.brain === activeBrain && noteVersion.path === selectedPath && (
              <Pressable onPress={confirmDeleteNote} disabled={savingNote || deletingNote || changingStatus}
                accessibilityRole="button" accessibilityLabel={t("Удалить заметку")} hitSlop={8} style={styles.modalBtn}>
                {deletingNote ? <ActivityIndicator size="small" color={COLORS.rose} /> :
                  <Ionicons name="trash-outline" size={20} color={COLORS.rose} />}
              </Pressable>
            )}
            {editing ? (
              <Pressable onPress={handleSaveNote} disabled={savingNote || deletingNote || changingStatus} style={styles.savePill}>
                {savingNote ? (
                  <ActivityIndicator size="small" color="#09090b" />
                ) : (
                  <Text style={styles.savePillText}>{t("Сохранить")}</Text>
                )}
              </Pressable>
            ) : (
              <Pressable onPress={() => setEditing(true)} disabled={deletingNote || changingStatus || !noteVersion} style={styles.editPill}>
                <Ionicons name="create-outline" size={16} color={COLORS.amber} />
                <Text style={styles.editPillText}>{t("Править")}</Text>
              </Pressable>
            )}
          </View>

          {!editing && noteVersion?.status && noteVersion.brain === activeBrain && noteVersion.path === selectedPath && (
            <View style={[styles.syncActions, { padding: 12, flexWrap: "wrap" }]}>
              {changingStatus ? <ActivityIndicator accessibilityLabel={t("Сохранение…")} /> :
                (noteVersion.status === "archived"
                  ? ([["active", "Вернуть из архива"]] as const)
                  : ([[noteVersion.status === "pinned" ? "active" : "pinned",
                       noteVersion.status === "pinned" ? "Открепить" : "Закрепить"], ["archived", "В архив"]] as const)
                ).map(([status, label]) => (
                  <Pressable key={status} accessibilityRole="button" style={styles.editPill}
                    disabled={deletingNote || savingNote || syncingVault} onPress={() => void changeNoteStatus(status)}>
                    <Text style={styles.editPillText}>{t(label)}</Text>
                  </Pressable>
                ))}
            </View>
          )}
          {editing ? (
            <TextInput
              value={noteContent}
              editable={!deletingNote}
              onChangeText={setNoteContent}
              multiline
              textAlignVertical="top"
              style={styles.editorInput}
            />
          ) : (
            <ScrollView style={styles.readerScroll} contentContainerStyle={styles.readerContent}>
              <Text selectable style={styles.readerText}>
                {noteContent}
              </Text>
            </ScrollView>
          )}
        </View>
      </Modal>

      {/* New Note Modal */}
      <Modal visible={newNoteModal} transparent animationType="fade" onRequestClose={() => setNewNoteModal(false)}>
        <View style={styles.overlay}>
          <View style={styles.dialog}>
            <Text style={styles.dialogTitle}>{t("Новая заметка в")} {activeBrain}</Text>
            <TextInput
              value={newNotePath}
              onChangeText={setNewNotePath}
              placeholder={t("Название заметки (папка «Заметки»)")}
              placeholderTextColor={COLORS.textMuted}
              autoCapitalize="none"
              style={styles.dialogInput}
            />
            <TextInput
              value={newNoteBody}
              onChangeText={setNewNoteBody}
              placeholder={t("Текст заметки (Markdown)...")}
              placeholderTextColor={COLORS.textMuted}
              multiline
              textAlignVertical="top"
              style={[styles.dialogInput, { height: 140 }]}
            />
            <View style={styles.dialogActions}>
              <Pressable onPress={() => setNewNoteModal(false)} style={styles.dialogCancel}>
                <Text style={styles.dialogCancelText}>{t("Отмена")}</Text>
              </Pressable>
              <Pressable onPress={handleCreateNote} disabled={savingNote} style={styles.dialogConfirm}>
                <Text style={styles.dialogConfirmText}>{t("Создать")}</Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>

      {/* New Brain Modal */}
      <Modal visible={newBrainModal} transparent animationType="fade" onRequestClose={() => setNewBrainModal(false)}>
        <View style={styles.overlay}>
          <View style={styles.dialog}>
            <Text style={styles.dialogTitle}>{t("Создать новый Brain Vault")}</Text>
            <TextInput
              value={newBrainName}
              onChangeText={setNewBrainName}
              placeholder={t("Например: Work Brain")}
              placeholderTextColor={COLORS.textMuted}
              style={styles.dialogInput}
            />
            <View style={styles.dialogActions}>
              <Pressable onPress={() => setNewBrainModal(false)} style={styles.dialogCancel}>
                <Text style={styles.dialogCancelText}>{t("Отмена")}</Text>
              </Pressable>
              <Pressable onPress={handleCreateBrain} style={styles.dialogConfirm}>
                <Text style={styles.dialogConfirmText}>{t("Создать")}</Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.bg },
  header: {
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
    backgroundColor: COLORS.surface,
    paddingBottom: 10,
  },
  brainScroll: { paddingHorizontal: 12, paddingTop: 10, paddingBottom: 8, gap: 8 },
  brainChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  brainChipActive: { backgroundColor: COLORS.amber, borderColor: COLORS.amber },
  brainChipText: { color: COLORS.textSecondary, fontSize: 13, fontWeight: "600" },
  brainChipTextActive: { color: "#09090b" },
  addChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    backgroundColor: COLORS.amberSoft,
  },
  addChipText: { color: COLORS.amber, fontSize: 13, fontWeight: "600" },
  searchRow: { flexDirection: "row", alignItems: "center", paddingHorizontal: 12, gap: 8 },
  syncBar: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    marginHorizontal: 12,
    marginTop: 8,
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 11,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  syncFolderBtn: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  syncFolderTitle: { color: COLORS.text, fontSize: 12, fontWeight: "700" },
  syncFolderSub: { color: COLORS.textMuted, fontSize: 11 },
  syncActions: { flexDirection: "row", alignItems: "center", gap: 6 },
  autoPill: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    backgroundColor: COLORS.bg,
  },
  autoPillActive: {
    borderColor: "rgba(16, 185, 129, 0.45)",
    backgroundColor: COLORS.emeraldSoft,
  },
  autoPillText: { color: COLORS.textSecondary, fontSize: 10, fontWeight: "700" },
  syncNowBtn: {
    width: 30,
    height: 30,
    borderRadius: 8,
    backgroundColor: COLORS.amberSoft,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    alignItems: "center",
    justifyContent: "center",
  },
  searchBox: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    backgroundColor: COLORS.bg,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: COLORS.border,
    paddingHorizontal: 12,
    height: 40,
  },
  searchInput: { flex: 1, color: COLORS.text, fontSize: 14 },
  iconBtn: {
    width: 40,
    height: 40,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: COLORS.border,
    backgroundColor: COLORS.card,
    alignItems: "center",
    justifyContent: "center",
  },
  newNoteBtn: {
    width: 40,
    height: 40,
    borderRadius: 12,
    backgroundColor: COLORS.amber,
    alignItems: "center",
    justifyContent: "center",
  },
  listContent: { padding: 12, gap: 10, paddingBottom: 32 },
  emptyText: { color: COLORS.textMuted, textAlign: "center", marginTop: 40, fontSize: 14 },
  noteCard: {
    backgroundColor: COLORS.card,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: COLORS.border,
    padding: 12,
    gap: 4,
  },
  noteTop: { flexDirection: "row", alignItems: "center", gap: 8 },
  noteTitle: { flex: 1, color: COLORS.text, fontSize: 15, fontWeight: "600" },
  notePath: { color: COLORS.textMuted, fontSize: 12, fontFamily: "monospace" },
  noteSnippet: { color: COLORS.textSecondary, fontSize: 13, marginTop: 4, lineHeight: 18 },
  tagRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 6 },
  tagBadge: {
    backgroundColor: COLORS.cardAlt,
    borderRadius: 6,
    paddingHorizontal: 7,
    paddingVertical: 2,
  },
  tagText: { color: COLORS.textSecondary, fontSize: 11 },
  modalContainer: { flex: 1, backgroundColor: COLORS.bg, paddingTop: 48 },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingHorizontal: 14,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
    backgroundColor: COLORS.surface,
  },
  modalBtn: { padding: 4 },
  modalTitle: { flex: 1, color: COLORS.text, fontSize: 14, fontWeight: "600" },
  editPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    backgroundColor: COLORS.amberSoft,
  },
  editPillText: { color: COLORS.amber, fontSize: 13, fontWeight: "600" },
  savePill: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: COLORS.amber,
  },
  savePillText: { color: "#09090b", fontSize: 13, fontWeight: "700" },
  editorInput: {
    flex: 1,
    padding: 16,
    color: COLORS.text,
    fontSize: 14,
    lineHeight: 21,
  },
  readerScroll: { flex: 1 },
  readerContent: { padding: 16, paddingBottom: 48 },
  readerText: { color: COLORS.text, fontSize: 15, lineHeight: 22 },
  overlay: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.72)",
    justifyContent: "center",
    padding: 20,
  },
  dialog: {
    backgroundColor: COLORS.card,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    padding: 16,
    gap: 10,
  },
  dialogTitle: { color: COLORS.text, fontSize: 16, fontWeight: "700" },
  dialogInput: {
    backgroundColor: COLORS.bg,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 10,
    color: COLORS.text,
    fontSize: 14,
  },
  dialogActions: { flexDirection: "row", justifyContent: "flex-end", gap: 10, marginTop: 4 },
  dialogCancel: { paddingHorizontal: 14, paddingVertical: 10 },
  dialogCancelText: { color: COLORS.textSecondary, fontSize: 14 },
  dialogConfirm: {
    backgroundColor: COLORS.amber,
    borderRadius: 10,
    paddingHorizontal: 16,
    paddingVertical: 10,
  },
  dialogConfirmText: { color: "#09090b", fontWeight: "700", fontSize: 14 },
});
