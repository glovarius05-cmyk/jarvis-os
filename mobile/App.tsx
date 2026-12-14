import { translate } from "./src/utils/uiLanguage";
import { Ionicons } from "@expo/vector-icons";
import { StatusBar } from "expo-status-bar";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Alert, AppState, Image, Modal, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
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
import { SHARED_MEDIA_SERVICES, type MediaDevice, type MediaPreferences, type SharedMediaService } from "./src/utils/mediaCommands";
import type { BrainItem, ObsidianSyncConfig, ProviderStatus, ServerConfig, SystemStatus } from "./src/types/api";
import { pickObsidianVaultFolder, syncObsidianVault } from "./src/utils/obsidianSync";

type TabId = "chat" | "voice" | "vault" | "tasks";
const isLegacyMusic = (provider: MusicProvider) => provider === "yandex_music" || provider === "deezer";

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
  const [sharedMedia, setSharedMedia] = useState<MediaPreferences | null>(null);
  const [mediaDevices, setMediaDevices] = useState<MediaDevice[]>([]);
  const [deviceStatus, setDeviceStatus] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const mediaPreferenceGeneration = useRef(0);
  const mediaService = !isLegacyMusic(musicProvider) && sharedMedia?.service === "music_assistant" ? "music_assistant" : musicProvider;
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
  const syncConfigRef = useRef<ObsidianSyncConfig | null>(null);
  const [syncFeedback, setSyncFeedback] = useState<"success" | "partial" | "error" | null>(null);
  const updateSyncConfig = useCallback((cfg: ObsidianSyncConfig | null) => {
    syncConfigRef.current = cfg;
    setSyncConfig(cfg);
  }, []);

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
        if (savedSync) updateSyncConfig(savedSync);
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
  }, [loadWorkspace, updateSyncConfig]);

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

  useEffect(() => {
    if (!client) return;
    let live = true;
    let generation = 0;
    const refresh = () => {
      const current = ++generation;
      const preferenceGeneration = mediaPreferenceGeneration.current;
      void client.getMediaPreferences().then((prefs) => {
        if (!live || current !== generation || preferenceGeneration !== mediaPreferenceGeneration.current || !SHARED_MEDIA_SERVICES.includes(prefs?.service)) return;
        setSharedMedia(prefs);
        const service = prefs.service;
        if (service !== "music_assistant") setMusicProvider((provider) => isLegacyMusic(provider) ? provider : service);
      }).catch(() => { /* Known legacy servers keep local preferences. */ });
    };
    refresh();
    const sub = AppState.addEventListener("change", (state) => { if (state === "active") refresh(); });
    return () => { live = false; sub.remove(); };
  }, [client, settingsOpen]);

  useEffect(() => {
    setMediaDevices([]);
    setDeviceStatus("idle");
    if (!client || !sharedMedia || !settingsOpen || sharedMedia.service !== mediaService) return;
    let live = true;
    setDeviceStatus("loading");
    void client.getMediaDevices(sharedMedia.service).then((data) => {
      if (!live) return;
      setMediaDevices(Array.isArray(data.devices) ? data.devices.filter((device) =>
        device && typeof device.id === "string" && typeof device.name === "string" && !device.is_restricted) : []);
      setDeviceStatus("ready");
    }).catch(() => { if (live) setDeviceStatus("error"); });
    return () => { live = false; };
  }, [client, sharedMedia?.service, mediaService, settingsOpen]);

  const handleSelectMusicProvider = (provider: MusicProvider | "music_assistant") => {
    ++mediaPreferenceGeneration.current;
    const usesSharedService = (SHARED_MEDIA_SERVICES as readonly string[]).includes(provider);
    if (provider !== "music_assistant") {
      setMusicProvider(provider);
      saveMusicProviderRef.current = saveMusicProviderRef.current.then(() => saveMusicProvider(provider)).catch(() => {});
    }
    if (!usesSharedService) return;
    if (!client) return;
    const service = provider as SharedMediaService;
    saveMusicProviderRef.current = saveMusicProviderRef.current.then(async () => {
      const prefs = await client.updateMediaPreferences({service});
      setSharedMedia(prefs);
      setMusicProvider(prefs.service === "music_assistant" ? DEFAULT_MUSIC_PROVIDER : prefs.service);
    }).catch(() => {
      if (provider === "music_assistant" || sharedMedia) Alert.alert(t("Медиа"), t("Не удалось сохранить настройки на сервере"));
    });
  };

  const handleSelectMediaDevice = (device: MediaDevice | null) => {
    if (!client || !sharedMedia || sharedMedia.service !== mediaService) return;
    ++mediaPreferenceGeneration.current;
    saveMusicProviderRef.current = saveMusicProviderRef.current.then(async () => {
      const prefs = await client.updateMediaPreferences({
        service: sharedMedia.service, device_id: device?.id ?? "", device_name: device?.name ?? "",
      });
      setSharedMedia(prefs);
    }).catch(() => Alert.alert(t("Медиа"), t("Не удалось сохранить настройки на сервере")));
  };

  const handleSelectVoice = async (voiceId: string) => {
    setSelectedVoice(voiceId);
    await saveVoice(voiceId);
    if (client) {
      await client.patchSettings({ voice: { tts_voice: voiceId } }).catch(() => {});
    }
  };

  const runObsidianSync = useCallback(
    async (silent: boolean) => {
      const cfg = syncConfigRef.current;
      if (!client || !cfg?.folderUri || syncInFlightRef.current) return;
      syncInFlightRef.current = true;
      setSyncingVault(true);
      try {
        const res = await syncObsidianVault(client, { ...cfg, brain: cfg.brain || activeBrain });
        await saveObsidianSyncConfig(res.nextConfig);
        updateSyncConfig(res.nextConfig);
        setSyncFeedback(res.errors.length || res.conflicts.length ? "partial" : "success");
        if (!silent && res.conflicts.length) {
          Alert.alert(translate(lang, "Конфликт синхронизации"), [
            translate(lang, "Ни одна сторона не перезаписана. Сравните версии на телефоне и сервере, сохраните одинаковый текст и повторите."),
            res.conflicts.slice(0, 5).join("\n"),
            res.conflicts.length > 5 ? `+${res.conflicts.length - 5}` : "",
          ].filter(Boolean).join("\n\n"));
        } else if (!silent && res.errors.length) {
          Alert.alert(translate(lang, "Синхронизация с ошибками"), res.errors[0]);
        }
      } catch (e) {
        setSyncFeedback("error");
        if (!silent) {
          Alert.alert(translate(lang, "Ошибка синхронизации"), e instanceof Error ? e.message : String(e));
        }
      } finally {
        syncInFlightRef.current = false;
        setSyncingVault(false);
      }
    },
    [activeBrain, client, lang, updateSyncConfig]
  );

  const handlePickSyncFolder = async () => {
    if (syncInFlightRef.current) return;
    try {
      const folder = await pickObsidianVaultFolder();
      if (!folder || syncInFlightRef.current) return;
      const previous = syncConfigRef.current;
      const nextCfg: ObsidianSyncConfig = {
        folderUri: folder.uri,
        folderName: folder.name,
        brain: activeBrain,
        autoSync: true,
        intervalSec: 60,
        lastSyncAt: 0,
        knownHashes: previous?.folderUri === folder.uri && previous.brain === activeBrain ? previous.knownHashes : {},
      };
      await saveObsidianSyncConfig(nextCfg);
      updateSyncConfig(nextCfg);
      setSyncFeedback(null);
      await runObsidianSync(false);
    } catch (e) {
      Alert.alert(t("Папка Obsidian"), e instanceof Error ? e.message : String(e));
    }
  };

  const handleToggleAutoSync = async () => {
    const cfg = syncConfigRef.current;
    if (!cfg || syncInFlightRef.current) return;
    const nextCfg = { ...cfg, autoSync: !cfg.autoSync };
    updateSyncConfig(nextCfg);
    await saveObsidianSyncConfig(nextCfg);
    if (nextCfg.autoSync) void runObsidianSync(true);
  };

  const handleClearSyncFolder = async () => {
    if (syncInFlightRef.current) return;
    updateSyncConfig(null);
    setSyncFeedback(null);
    await saveObsidianSyncConfig(null);
  };

  const syncFolder = syncConfig?.folderUri;
  const autoSync = syncConfig?.autoSync;
  const syncIntervalSec = syncConfig?.intervalSec;
  useEffect(() => {
    if (!client || !syncFolder || !autoSync) return;
    // The timer must not depend on the result (lastSyncAt, summary or known hashes).
    const intervalMs = Math.max(60, syncIntervalSec || 60) * 1000;
    const timer = setInterval(() => {
      if (AppState.currentState === "active") void runObsidianSync(true);
    }, intervalMs);
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "active") void runObsidianSync(true);
    });
    return () => {
      clearInterval(timer);
      sub.remove();
    };
  }, [client, runObsidianSync, autoSync, syncFolder, syncIntervalSec]);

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
                {[...MUSIC_PROVIDERS, ...(sharedMedia ? ["music_assistant" as const] : [])].map(provider => (
                  <Pressable key={provider} accessibilityRole="button"
                    accessibilityState={{ selected: mediaService === provider }}
                    onPress={() => handleSelectMusicProvider(provider)}
                    style={[styles.langPill, styles.musicProviderPill, mediaService === provider && styles.langPillActive]}>
                    <Text style={[styles.langPillText, mediaService === provider && styles.langPillTextActive]}>
                      {provider === "music_assistant" ? "Music Assistant" : MUSIC_PROVIDER_NAMES[provider]}
                    </Text>
                  </Pressable>
                ))}
              </View>

              {sharedMedia?.service === mediaService && (
                <>
                  <Text style={styles.dropdownSection}>{t("Устройство по умолчанию")}</Text>
                  {deviceStatus === "loading" && <ActivityIndicator size="small" color={COLORS.amber} />}
                  {deviceStatus === "error" && <Text style={styles.langPillText}>{t("Не удалось получить устройства")}</Text>}
                  {deviceStatus === "ready" && !mediaDevices.length && <Text style={styles.langPillText}>{t("Нет доступных устройств")}</Text>}
                  <ScrollView style={{ maxHeight: 92 }} nestedScrollEnabled>
                    <Pressable accessibilityRole="button" accessibilityState={{ selected: !sharedMedia.device_id }}
                      onPress={() => handleSelectMediaDevice(null)} style={[styles.langPill, !sharedMedia.device_id && styles.langPillActive]}>
                      <Text style={styles.langPillText}>{t("Без устройства по умолчанию")}</Text>
                    </Pressable>
                    {mediaDevices.map((device) => (
                      <Pressable key={device.id} accessibilityRole="button" accessibilityState={{ selected: sharedMedia.device_id === device.id }}
                        onPress={() => handleSelectMediaDevice(device)} style={[styles.langPill, sharedMedia.device_id === device.id && styles.langPillActive]}>
                        <Text style={styles.langPillText}>{device.name}</Text>
                      </Pressable>
                    ))}
                  </ScrollView>
                </>
              )}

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
                  setTab("vault");
                  if (syncConfig?.folderUri) void runObsidianSync(false);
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
              syncFeedback={syncFeedback}
              onSyncNow={() => runObsidianSync(false)}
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
