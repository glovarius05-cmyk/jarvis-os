import { translate } from "./src/utils/uiLanguage";
import { Ionicons } from "@expo/vector-icons";
import { StatusBar } from "expo-status-bar";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Alert, AppState, Image, Modal, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { JarvisApiClient, JarvisApiError } from "./src/api/client";
import { COLORS } from "./src/constants/theme";
import { APP_LANGUAGES, LANGUAGE_LABELS, type AppLanguage } from "./src/utils/appLanguage";
import { ChatScreen } from "./src/screens/ChatScreen";
import { ServerSetupScreen } from "./src/screens/ServerSetupScreen";
import { TasksScreen } from "./src/screens/TasksScreen";
import { VaultScreen } from "./src/screens/VaultScreen";
import { VoiceScreen } from "./src/screens/VoiceScreen";
import {
  clearServerToken,
  loadAppLanguage,
  loadObsidianSyncConfig,
  loadSavedVoice,
  loadServerConfig,
  saveAppLanguage,
  loadMusicProvider,
  saveMusicProvider,
  saveObsidianSyncConfig,
  saveServerConfig,
  saveVoice,
} from "./src/storage/credentials";
import { DEFAULT_MUSIC_PROVIDER, MUSIC_PROVIDERS, MUSIC_PROVIDER_NAMES, type MusicProvider } from "./src/utils/musicProviders";
import type { BrainItem, ObsidianSyncConfig, ProviderStatus, ServerConfig, SystemStatus } from "./src/types/api";
import { pickObsidianVaultFolder, syncObsidianVault } from "./src/utils/obsidianSync";

type TabId = "chat" | "voice" | "vault" | "tasks";

export default function App() {
  const [booting, setBooting] = useState(true);
  const [serverConfig, setServerConfig] = useState<ServerConfig | null>(null);
  const [showSetup, setShowSetup] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [lang, setLang] = useState<AppLanguage>("ru");
  const t = (label: string) => translate(lang, label);
  const saveLanguageRef = useRef(Promise.resolve());
  const [musicProvider, setMusicProvider] = useState<MusicProvider>(DEFAULT_MUSIC_PROVIDER);
  const saveMusicProviderRef = useRef(Promise.resolve());
  const [tab, setTab] = useState<TabId>("chat");
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [brains, setBrains] = useState<BrainItem[]>([]);
  const [providers, setProviders] = useState<ProviderStatus[]>([]);
  const [activeBrain, setActiveBrain] = useState("Brain Default");
  const [activeSessionId, setActiveSessionId] = useState("");
  const [selectedVoice, setSelectedVoice] = useState("Charon");
  const [syncConfig, setSyncConfig] = useState<ObsidianSyncConfig | null>(null);
  const [syncingVault, setSyncingVault] = useState(false);
  const syncInFlightRef = useRef(false);

  const client = useMemo(
    () => (serverConfig ? new JarvisApiClient(serverConfig.baseUrl, serverConfig.token) : null),
    [serverConfig]
  );

  const loadWorkspace = useCallback(async (c: JarvisApiClient) => {
    try {
      const auth = await c.getAuthStatus();
      if (auth.login_required && !auth.authenticated) {
        await clearServerToken();
        setShowSetup(true);
        return;
      }
      const [sys, br, prov] = await Promise.all([
        c.getSystemStatus(),
        c.listBrains(),
        c.getProviders(),
      ]);
      setStatus(sys);
      setBrains(br.brains || []);
      setActiveBrain(br.active_brain || sys.active_brain || "Brain Default");
      setProviders(prov.providers || []);
      setShowSetup(false);
    } catch (e) {
      if (e instanceof JarvisApiError && e.status === 401) {
        await clearServerToken();
      }
      setShowSetup(true);
    }
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const [savedCfg, savedVoice, savedSync, savedLang, savedMusicProvider] = await Promise.all([
          loadServerConfig(),
          loadSavedVoice(),
          loadObsidianSyncConfig(),
          loadAppLanguage(),
          loadMusicProvider(),
        ]);
        setSelectedVoice(savedVoice);
        setLang(savedLang);
        setMusicProvider(savedMusicProvider);
        if (savedSync) setSyncConfig(savedSync);
        if (savedCfg) {
          setServerConfig(savedCfg);
          await loadWorkspace(new JarvisApiClient(savedCfg.baseUrl, savedCfg.token));
        } else {
          setShowSetup(true);
        }
      } finally {
        setBooting(false);
      }
    })();
  }, [loadWorkspace]);

  const handleAuthenticated = async (cfg: ServerConfig) => {
    await saveServerConfig(cfg);
    setServerConfig(cfg);
    setShowSetup(false);
    await loadWorkspace(new JarvisApiClient(cfg.baseUrl, cfg.token));
  };

  const handleChangeBrain = async (brainName: string) => {
    if (!client) return;
    setActiveBrain(brainName);
    await client.patchSettings({ active_brain: brainName });
    const br = await client.listBrains();
    setBrains(br.brains || []);
  };

  const handleRefreshBrains = async () => {
    if (!client) return;
    const br = await client.listBrains();
    setBrains(br.brains || []);
    setActiveBrain(br.active_brain);
  };

  const handleSelectLanguage = (code: AppLanguage) => {
    setLang(code);
    saveLanguageRef.current = saveLanguageRef.current.then(() => saveAppLanguage(code)).catch(() => {});
  };

  const handleSelectMusicProvider = (provider: MusicProvider) => {
    setMusicProvider(provider);
    saveMusicProviderRef.current = saveMusicProviderRef.current
      .then(() => saveMusicProvider(provider)).catch(() => {});
  };

  const handleSelectVoice = async (voiceId: string) => {
    setSelectedVoice(voiceId);
    await saveVoice(voiceId);
    if (client) {
      await client.patchSettings({ voice: { tts_voice: voiceId } }).catch(() => {});
    }
  };

  const runObsidianSync = useCallback(
    async (overrideCfg?: ObsidianSyncConfig | null, silent = true) => {
      const cfg = overrideCfg ?? syncConfig;
      if (!client || !cfg?.folderUri || syncInFlightRef.current) return;
      syncInFlightRef.current = true;
      setSyncingVault(true);
      try {
        const targetCfg: ObsidianSyncConfig = { ...cfg, brain: cfg.brain || activeBrain };
        const res = await syncObsidianVault(client, targetCfg);
        setSyncConfig(res.nextConfig);
        await saveObsidianSyncConfig(res.nextConfig);
        if (res.uploaded > 0 || res.downloaded > 0) {
          const br = await client.listBrains().catch(() => null);
          if (br?.brains) setBrains(br.brains);
        }
        if (!silent) {
          Alert.alert(
            t("Синхронизация Obsidian"),
            `${t("Загружено на сервер")}: ${res.uploaded}\n${t("Скачано на телефон")}: ${res.downloaded}\n${t("Без изменений")}: ${res.unchanged}${res.errors.length ? `\n${t("Ошибки")} (${res.errors.length}): ${res.errors[0]}` : ""}`
          );
        }
      } catch (e) {
        if (!silent) {
          Alert.alert(t("Ошибка синхронизации"), e instanceof Error ? e.message : String(e));
        }
      } finally {
        syncInFlightRef.current = false;
        setSyncingVault(false);
      }
    },
    [activeBrain, client, syncConfig, lang]
  );

  const handlePickSyncFolder = async () => {
    try {
      const folder = await pickObsidianVaultFolder();
      if (!folder) return;
      const nextCfg: ObsidianSyncConfig = {
        folderUri: folder.uri,
        folderName: folder.name,
        brain: activeBrain,
        autoSync: true,
        intervalSec: 60,
        lastSyncAt: 0,
        knownHashes: syncConfig?.folderUri === folder.uri ? syncConfig.knownHashes : {},
      };
      setSyncConfig(nextCfg);
      await saveObsidianSyncConfig(nextCfg);
      await runObsidianSync(nextCfg, false);
    } catch (e) {
      Alert.alert(t("Папка Obsidian"), e instanceof Error ? e.message : String(e));
    }
  };

  const handleToggleAutoSync = async () => {
    if (!syncConfig) return;
    const nextCfg = { ...syncConfig, autoSync: !syncConfig.autoSync, brain: activeBrain };
    setSyncConfig(nextCfg);
    await saveObsidianSyncConfig(nextCfg);
    if (nextCfg.autoSync) {
      runObsidianSync(nextCfg, true);
    }
  };

  const handleClearSyncFolder = async () => {
    setSyncConfig(null);
    await saveObsidianSyncConfig(null);
  };

  useEffect(() => {
    if (!client || !syncConfig?.folderUri || !syncConfig.autoSync) return;
    runObsidianSync(syncConfig, true);
    const intervalMs = Math.max(20, syncConfig.intervalSec || 60) * 1000;
    const timer = setInterval(() => {
      runObsidianSync(undefined, true);
    }, intervalMs);
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "active") {
        runObsidianSync(undefined, true);
      }
    });
    return () => {
      clearInterval(timer);
      sub.remove();
    };
  }, [client, runObsidianSync, syncConfig?.autoSync, syncConfig?.folderUri, syncConfig?.intervalSec]);

  if (booting) {
    return (
      <SafeAreaProvider>
        <View style={styles.center}>
          <StatusBar style="light" />
          <ActivityIndicator size="large" color={COLORS.amber} />
          <Text style={styles.bootText}>{t("Подключаюсь к Jarvis OS...")}</Text>
        </View>
      </SafeAreaProvider>
    );
  }

  if (showSetup || !client) {
    return (
      <SafeAreaProvider>
        <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
          <StatusBar style="light" />
          <ServerSetupScreen
            language={lang}
            onSelectLanguage={handleSelectLanguage}
            initialUrl={serverConfig?.baseUrl}
            onAuthenticated={handleAuthenticated}
            onCancel={serverConfig ? () => setShowSetup(false) : undefined}
          />
        </SafeAreaView>
      </SafeAreaProvider>
    );
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
        <StatusBar style="light" />
        <View style={styles.topBar}>
          <Pressable
            onPress={() => setSettingsOpen(true)}
            style={styles.settingsBtn}
            accessibilityLabel={t("Настройки")}
          >
            <Image source={require("./assets/icon.png")} style={styles.logoImg} />
            <Ionicons name="settings-outline" size={16} color={COLORS.textSecondary} />
          </Pressable>
          <Text style={styles.topBrainText} numberOfLines={1}>
            {activeBrain}
          </Text>
        </View>

        <Modal
          visible={settingsOpen}
          transparent
          animationType="fade"
          onRequestClose={() => setSettingsOpen(false)}
        >
          <Pressable style={styles.modalBackdrop} onPress={() => setSettingsOpen(false)}>
            <Pressable style={styles.dropdownCard} onPress={(e) => e.stopPropagation()}>
              <Text style={styles.dropdownTitle}>
                {t("Настройки")}
              </Text>

              <Text style={styles.dropdownSection}>
                {t("Язык интерфейса, диктовки и ответов")}
              </Text>
              <View style={styles.langRow}>
                {APP_LANGUAGES.map((code) => (
                  <Pressable
                    key={code}
                    onPress={() => handleSelectLanguage(code)}
                    accessibilityRole="button"
                    accessibilityState={{ selected: lang === code }}
                    style={[styles.langPill, lang === code && styles.langPillActive]}
                  >
                    <Text style={[styles.langPillText, lang === code && styles.langPillTextActive]}>
                      {LANGUAGE_LABELS[code]}
                    </Text>
                  </Pressable>
                ))}
              </View>

              <Text style={styles.dropdownSection}>{t("Музыка по умолчанию")}</Text>
              <View style={styles.musicProviderRow}>
                {MUSIC_PROVIDERS.map(provider => (
                  <Pressable key={provider} accessibilityRole="button"
                    accessibilityState={{ selected: musicProvider === provider }}
                    onPress={() => handleSelectMusicProvider(provider)}
                    style={[styles.langPill, styles.musicProviderPill, musicProvider === provider && styles.langPillActive]}>
                    <Text style={[styles.langPillText, musicProvider === provider && styles.langPillTextActive]}>
                      {MUSIC_PROVIDER_NAMES[provider]}
                    </Text>
                  </Pressable>
                ))}
              </View>

              <Pressable
                style={styles.menuItem}
                onPress={() => {
                  setSettingsOpen(false);
                  setShowSetup(true);
                }}
              >
                <Ionicons name="server-outline" size={18} color={COLORS.amber} />
                <Text style={styles.menuItemText}>
                  {t("Сервер и токен")}
                </Text>
              </Pressable>

              <Pressable
                style={styles.menuItem}
                onPress={() => {
                  setSettingsOpen(false);
                  if (syncConfig?.folderUri) {
                    runObsidianSync();
                  } else {
                    setTab("vault");
                  }
                }}
              >
                <Ionicons name="sync-outline" size={18} color={COLORS.amber} />
                <Text style={styles.menuItemText}>
                  {t("Синхронизация Obsidian")}
                </Text>
              </Pressable>
            </Pressable>
          </Pressable>
        </Modal>

        <View style={styles.body}>
          {tab === "chat" && (
            <ChatScreen
              client={client}
              activeBrain={activeBrain}
              brains={brains}
              providers={providers}
              defaultProvider={status?.model?.main_provider || "openrouter"}
              defaultModel={status?.model?.main_model || "openrouter/auto"}
              selectedVoice={selectedVoice}
              dictationLanguage={lang}
              onChangeBrain={handleChangeBrain}
              onOpenServerSettings={() => setShowSetup(true)}
              onActiveSessionChange={setActiveSessionId}
            />
          )}
          {tab === "voice" && (
            <VoiceScreen
              client={client}
              activeBrain={activeBrain}
              sessionId={activeSessionId}
              selectedVoice={selectedVoice}
              dictationLanguage={lang}
              musicProvider={musicProvider}
              onSelectVoice={handleSelectVoice}
            />
          )}
          {tab === "vault" && (
            <VaultScreen
              language={lang}
              client={client}
              activeBrain={activeBrain}
              brains={brains}
              onChangeBrain={handleChangeBrain}
              onRefreshBrains={handleRefreshBrains}
              syncConfig={syncConfig}
              syncingVault={syncingVault}
              onPickSyncFolder={handlePickSyncFolder}
              onToggleAutoSync={handleToggleAutoSync}
              onSyncNow={() => runObsidianSync(undefined, false)}
              onClearSyncFolder={handleClearSyncFolder}
            />
          )}
          {tab === "tasks" && <TasksScreen language={lang} client={client} activeBrain={activeBrain} />}
        </View>

        <View style={styles.tabBar}>
          {(
            [
              { id: "chat", label: t("Чат"), icon: "chatbubbles" },
              { id: "voice", label: t("Общение"), icon: "headset" },
              { id: "vault", label: t("Заметки"), icon: "library" },
              { id: "tasks", label: t("Задачи"), icon: "checkbox" },
            ] as const
          ).map((item) => {
            const active = tab === item.id;
            return (
              <Pressable key={item.id} onPress={() => setTab(item.id)} style={styles.tabItem}>
                <Ionicons
                  name={active ? item.icon : (`${item.icon}-outline` as keyof typeof Ionicons.glyphMap)}
                  size={22}
                  color={active ? COLORS.amber : COLORS.textMuted}
                />
                <Text style={[styles.tabLabel, active && styles.tabLabelActive]}>{item.label}</Text>
              </Pressable>
            );
          })}
        </View>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: COLORS.bg },
  body: { flex: 1 },
  center: {
    flex: 1,
    backgroundColor: COLORS.bg,
    alignItems: "center",
    justifyContent: "center",
    gap: 12,
  },
  bootText: { color: COLORS.textSecondary, fontSize: 14 },
  tabBar: {
    flexDirection: "row",
    backgroundColor: COLORS.surface,
    borderTopWidth: 1,
    borderTopColor: COLORS.border,
    paddingTop: 6,
    paddingBottom: 6,
  },
  tabItem: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: 3,
    paddingVertical: 4,
  },
  tabLabel: { fontSize: 11, color: COLORS.textMuted, fontWeight: "600" },
  tabLabelActive: { color: COLORS.amber },
  topBar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 14,
    paddingVertical: 8,
    backgroundColor: COLORS.surface,
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
  },
  settingsBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingVertical: 4,
    paddingHorizontal: 8,
    borderRadius: 10,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
  },
  logoImg: { width: 22, height: 22, borderRadius: 4 },
  settingsBtnText: { fontSize: 13, fontWeight: "600", color: COLORS.text },
  topBrainText: { fontSize: 12, color: COLORS.textSecondary, maxWidth: "45%" },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.55)",
    justifyContent: "flex-start",
    paddingTop: 58,
    paddingHorizontal: 14,
  },
  dropdownCard: {
    width: 260,
    backgroundColor: COLORS.card,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    padding: 14,
    gap: 10,
  },
  dropdownTitle: { fontSize: 15, fontWeight: "700", color: COLORS.text },
  dropdownSection: { fontSize: 11, fontWeight: "600", color: COLORS.textMuted, textTransform: "uppercase" },
  langRow: { flexDirection: "row", gap: 8 },
  musicProviderRow: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  musicProviderPill: { flex: 0, paddingHorizontal: 8 },
  langPill: {
    flex: 1,
    alignItems: "center",
    paddingVertical: 6,
    borderRadius: 8,
    backgroundColor: COLORS.surface,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  langPillActive: { backgroundColor: COLORS.amberSoft, borderColor: COLORS.amberBorder },
  langPillText: { fontSize: 12, fontWeight: "600", color: COLORS.textSecondary },
  langPillTextActive: { color: COLORS.amber },
  menuItem: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingVertical: 8,
    borderTopWidth: 1,
    borderTopColor: COLORS.border,
  },
  menuItemText: { fontSize: 14, color: COLORS.text, fontWeight: "500" },
});
