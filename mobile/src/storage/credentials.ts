import { File, Paths } from "expo-file-system";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";
import type { ObsidianSyncConfig, ServerConfig } from "../types/api";

import { normalizeAppLanguage, type AppLanguage } from "../utils/appLanguage";

import { normalizeMusicProvider, type MusicProvider } from "../utils/musicProviders";

const KEYS = {
  musicProvider: "jarvis_mobile_music_provider",
  language: "jarvis_mobile_language",
  baseUrl: "jarvis_mobile_base_url",
  token: "jarvis_mobile_session_token",
  username: "jarvis_mobile_username",
  voice: "jarvis_mobile_voice",
  sessionId: "jarvis_mobile_last_session",
} as const;

async function setItem(key: string, value: string): Promise<void> {
  if (Platform.OS === "web") {
    try {
      globalThis.localStorage?.setItem(key, value);
    } catch {}
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function getItem(key: string): Promise<string> {
  if (Platform.OS === "web") {
    try {
      return globalThis.localStorage?.getItem(key) || "";
    } catch {
      return "";
    }
  }
  return (await SecureStore.getItemAsync(key)) || "";
}

async function deleteItem(key: string): Promise<void> {
  if (Platform.OS === "web") {
    try {
      globalThis.localStorage?.removeItem(key);
    } catch {}
    return;
  }
  await SecureStore.deleteItemAsync(key);
}

export async function loadServerConfig(): Promise<ServerConfig | null> {
  const baseUrl = (await getItem(KEYS.baseUrl)).trim();
  if (!baseUrl) return null;
  const token = (await getItem(KEYS.token)).trim();
  const username = (await getItem(KEYS.username)).trim();
  return { baseUrl, token, username };
}

export async function saveServerConfig(cfg: ServerConfig): Promise<void> {
  await setItem(KEYS.baseUrl, cfg.baseUrl.trim());
  if (cfg.token) await setItem(KEYS.token, cfg.token);
  else await deleteItem(KEYS.token);
  if (cfg.username) await setItem(KEYS.username, cfg.username);
  else await deleteItem(KEYS.username);
}

export async function clearServerToken(): Promise<void> {
  await deleteItem(KEYS.token);
  await deleteItem(KEYS.username);
}

export async function loadAppLanguage(): Promise<AppLanguage> {
  return normalizeAppLanguage(await getItem(KEYS.language).catch(() => ""));
}

export async function saveAppLanguage(language: AppLanguage): Promise<void> {
  await setItem(KEYS.language, language);
}

export async function loadMusicProvider(): Promise<MusicProvider> {
  return normalizeMusicProvider(await getItem(KEYS.musicProvider).catch(() => ""));
}

export async function saveMusicProvider(provider: MusicProvider): Promise<void> {
  await setItem(KEYS.musicProvider, normalizeMusicProvider(provider));
}

export async function loadSavedVoice(): Promise<string> {
  return (await getItem(KEYS.voice)) || "Charon";
}

export async function saveVoice(voiceId: string): Promise<void> {
  await setItem(KEYS.voice, voiceId);
}

export async function loadLastSessionId(): Promise<string> {
  return await getItem(KEYS.sessionId);
}

export async function saveLastSessionId(sessionId: string): Promise<void> {
  if (sessionId) await setItem(KEYS.sessionId, sessionId);
  else await deleteItem(KEYS.sessionId);
}

const SYNC_FILE_NAME = "obsidian_sync_config.json";

export async function loadObsidianSyncConfig(): Promise<ObsidianSyncConfig | null> {
  try {
    if (Platform.OS === "web") {
      const raw = globalThis.localStorage?.getItem(SYNC_FILE_NAME);
      return raw ? (JSON.parse(raw) as ObsidianSyncConfig) : null;
    }
    const f = new File(Paths.document, SYNC_FILE_NAME);
    if (!f.exists) return null;
    const raw = await f.text();
    return raw ? (JSON.parse(raw) as ObsidianSyncConfig) : null;
  } catch {
    return null;
  }
}

export async function saveObsidianSyncConfig(cfg: ObsidianSyncConfig | null): Promise<void> {
  try {
    if (Platform.OS === "web") {
      if (cfg) globalThis.localStorage?.setItem(SYNC_FILE_NAME, JSON.stringify(cfg));
      else globalThis.localStorage?.removeItem(SYNC_FILE_NAME);
      return;
    }
    const f = new File(Paths.document, SYNC_FILE_NAME);
    if (!cfg) {
      if (f.exists) f.delete();
      return;
    }
    if (!f.exists) f.create();
    f.write(JSON.stringify(cfg));
  } catch {}
}
