import { Ionicons } from "@expo/vector-icons";
import { StatusBar } from "expo-status-bar";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Alert, AppState, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { JarvisApiClient, JarvisApiError } from "./src/api/client";
import { COLORS } from "./src/constants/theme";
import { ChatScreen } from "./src/screens/ChatScreen";
import { ServerSetupScreen } from "./src/screens/ServerSetupScreen";
import { TasksScreen } from "./src/screens/TasksScreen";
import { VaultScreen } from "./src/screens/VaultScreen";
import { VoiceScreen } from "./src/screens/VoiceScreen";
import {
  clearServerToken,
  loadObsidianSyncConfig,
  loadSavedVoice,
  loadServerConfig,
  saveObsidianSyncConfig,
  saveServerConfig,
  saveVoice,
} from "./src/storage/credentials";
import type { BrainItem, ObsidianSyncConfig, ProviderStatus, ServerConfig, SystemStatus } from "./src/types/api";
import { pickObsidianVaultFolder, syncObsidianVault } from "./src/utils/obsidianSync";

type TabId = "chat" | "voice" | "vault" | "tasks";

export default function App() {
  const [booting, setBooting] = useState(true);
  const [serverConfig, setServerConfig] = useState<ServerConfig | null>(null);
  const [showSetup, setShowSetup] = useState(false);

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
        const [savedCfg, savedVoice, savedSync] = await Promise.all([
          loadServerConfig(),
          loadSavedVoice(),
          loadObsidianSyncConfig(),
        ]);
        setSelectedVoice(savedVoice);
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
            "Синхронизация Obsidian",
            `Загружено на сервер: ${res.uploaded}\nСкачано на телефон: ${res.downloaded}\nБез изменений: ${res.unchanged}${res.errors.length ? `\nОшибки (${res.errors.length}): ${res.errors[0]}` : ""}`
          );
        }
      } catch (e) {
        if (!silent) {
          Alert.alert("Ошибка синхронизации", e instanceof Error ? e.message : String(e));
        }
      } finally {
        syncInFlightRef.current = false;
        setSyncingVault(false);
      }
    },
    [activeBrain, client, syncConfig]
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
      Alert.alert("Папка Obsidian", e instanceof Error ? e.message : String(e));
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
          <Text style={styles.bootText}>Подключаюсь к Jarvis OS...</Text>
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
              onSelectVoice={handleSelectVoice}
            />
          )}
          {tab === "vault" && (
            <VaultScreen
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
          {tab === "tasks" && <TasksScreen client={client} activeBrain={activeBrain} />}
        </View>

        <View style={styles.tabBar}>
          {(
            [
              { id: "chat", label: "Чат", icon: "chatbubbles" },
              { id: "voice", label: "Общение", icon: "headset" },
              { id: "vault", label: "Заметки", icon: "library" },
              { id: "tasks", label: "Задачи", icon: "checkbox" },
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
});
