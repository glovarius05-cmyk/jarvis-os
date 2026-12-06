import { translate } from "../utils/uiLanguage";
import { APP_LANGUAGES, LANGUAGE_LABELS, type AppLanguage } from "../utils/appLanguage";
import { Ionicons } from "@expo/vector-icons";
import React, { useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { JarvisApiClient, normalizeBaseUrl } from "../api/client";
import { COLORS } from "../constants/theme";
import type { AuthStatusResponse, ServerConfig } from "../types/api";

interface Props {
  language: AppLanguage;
  onSelectLanguage: (code: AppLanguage) => void;
  initialUrl?: string;
  onAuthenticated: (cfg: ServerConfig) => void;
  onCancel?: () => void;
}

const PRESET_URLS = [
  "https://jarvis.local",
  "http://127.0.0.1:7777",
];

export function ServerSetupScreen({ initialUrl = "", onAuthenticated, onCancel, language, onSelectLanguage }: Props) {
  const t = (label: string) => translate(language, label);
  const [urlInput, setUrlInput] = useState(initialUrl || PRESET_URLS[0]);
  const [checking, setChecking] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [authStatus, setAuthStatus] = useState<AuthStatusResponse | null>(null);
  const [probedUrl, setProbedUrl] = useState("");

  const [username, setUsername] = useState("owner");
  const [password, setPassword] = useState("");
  const [totpCode, setTotpCode] = useState("");

  const handleCheckServer = async () => {
    const clean = normalizeBaseUrl(urlInput);
    if (!clean) {
      setError(t("Укажите адрес сервера Jarvis OS"));
      return;
    }
    setError("");
    setChecking(true);
    try {
      const client = new JarvisApiClient(clean);
      await client.health();
      const st = await client.getAuthStatus();
      setProbedUrl(clean);
      setAuthStatus(st);
      if (!st.login_required || st.authenticated) {
        onAuthenticated({
          baseUrl: clean,
          token: "",
          username: st.username || "local",
        });
      }
    } catch (e) {
      setAuthStatus(null);
      setError(
        `${t("Не удалось подключиться к")} ${clean}: ${e instanceof Error ? e.message : String(e)}`
      );
    } finally {
      setChecking(false);
    }
  };

  const handleAuthSubmit = async () => {
    if (!probedUrl || !authStatus) return;
    if (!username.trim() || password.length < 8) {
      setError(t("Введите логин и пароль (минимум 8 символов)"));
      return;
    }
    setError("");
    setSubmitting(true);
    try {
      const client = new JarvisApiClient(probedUrl);
      const res = authStatus.has_admin
        ? await client.login({
            username: username.trim(),
            password,
            totp_code: totpCode.trim(),
          })
        : await client.setupAdmin({
            username: username.trim(),
            password,
          });
      onAuthenticated({
        baseUrl: probedUrl,
        token: res.token || "",
        username: res.username || username.trim(),
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : t("Ошибка входа"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <KeyboardAvoidingView
      style={styles.flex}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
    >
      <ScrollView
        style={styles.container}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.hero}>
          <View style={styles.logoBadge}>
            <Ionicons name="sparkles" size={28} color={COLORS.amber} />
          </View>
          <Text style={styles.title}>Jarvis OS Mobile</Text>
          <View style={styles.setupLanguageRow}>
            {APP_LANGUAGES.map(code => (
              <Pressable key={code} accessibilityRole="button"
                accessibilityState={{ selected: language === code }}
                style={[styles.setupLanguage, language === code && styles.setupLanguageSelected]}
                onPress={() => onSelectLanguage(code)}>
                <Text style={styles.setupLanguageText}>{LANGUAGE_LABELS[code]}</Text>
              </Pressable>
            ))}
          </View>
          <Text style={styles.subtitle}>{t("Подключите свой VPS или локальный сервер для чата, голоса Gemini Live, Obsidian Vault и задач")}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.label}>{t("Адрес сервера")}</Text>
          <TextInput
            value={urlInput}
            onChangeText={(v) => {
              setUrlInput(v);
              setAuthStatus(null);
              setError("");
            }}
            placeholder="https://assasin-jarvis.duckdns.org"
            placeholderTextColor={COLORS.textMuted}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="url"
            style={styles.input}
          />

          <View style={styles.presetRow}>
            {PRESET_URLS.map((preset) => (
              <Pressable
                key={preset}
                onPress={() => {
                  setUrlInput(preset);
                  setAuthStatus(null);
                  setError("");
                }}
                style={[
                  styles.presetChip,
                  urlInput.trim() === preset && styles.presetChipActive,
                ]}
              >
                <Text
                  numberOfLines={1}
                  style={[
                    styles.presetText,
                    urlInput.trim() === preset && styles.presetTextActive,
                  ]}
                >
                  {preset.replace(/^https?:\/\//, "")}
                </Text>
              </Pressable>
            ))}
          </View>

          <Pressable
            onPress={handleCheckServer}
            disabled={checking}
            style={({ pressed }) => [
              styles.primaryBtn,
              pressed && styles.pressed,
              checking && styles.disabledBtn,
            ]}
          >
            {checking ? (
              <ActivityIndicator color="#09090b" />
            ) : (
              <>
                <Ionicons name="link-outline" size={18} color="#09090b" />
                <Text style={styles.primaryBtnText}>
                  {authStatus ? t("Перепроверить сервер") : t("Подключиться к серверу")}
                </Text>
              </>
            )}
          </Pressable>
        </View>

        {authStatus && authStatus.login_required && !authStatus.authenticated && (
          <View style={styles.card}>
            <Text style={styles.cardTitle}>
              {authStatus.has_admin ? t("Вход в аккаунт") : t("Создание владельца (Admin)")}
            </Text>
            <Text style={styles.hint}>{t("Сервер требует авторизацию. Сессия сохранится безопасно в хранилище устройства.")}</Text>

            <Text style={styles.label}>{t("Логин")}</Text>
            <TextInput
              value={username}
              onChangeText={setUsername}
              autoCapitalize="none"
              autoCorrect={false}
              placeholder="owner"
              placeholderTextColor={COLORS.textMuted}
              style={styles.input}
            />

            <Text style={styles.label}>{t("Пароль")}</Text>
            <TextInput
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              placeholder={t("Минимум 8 символов")}
              placeholderTextColor={COLORS.textMuted}
              style={styles.input}
            />

            {authStatus.totp_enabled && (
              <>
                <Text style={styles.label}>{t("Код 2FA (TOTP)")}</Text>
                <TextInput
                  value={totpCode}
                  onChangeText={setTotpCode}
                  keyboardType="number-pad"
                  maxLength={8}
                  placeholder={t("6-значный код")}
                  placeholderTextColor={COLORS.textMuted}
                  style={styles.input}
                />
              </>
            )}

            <Pressable
              onPress={handleAuthSubmit}
              disabled={submitting}
              style={({ pressed }) => [
                styles.primaryBtn,
                pressed && styles.pressed,
                submitting && styles.disabledBtn,
              ]}
            >
              {submitting ? (
                <ActivityIndicator color="#09090b" />
              ) : (
                <Text style={styles.primaryBtnText}>
                  {authStatus.has_admin ? t("Войти") : t("Создать и войти")}
                </Text>
              )}
            </Pressable>
          </View>
        )}

        {!!error && (
          <View style={styles.errorBox}>
            <Ionicons name="alert-circle" size={18} color={COLORS.rose} />
            <Text style={styles.errorText}>{error}</Text>
          </View>
        )}

        {onCancel && (
          <Pressable onPress={onCancel} style={styles.cancelBtn}>
            <Text style={styles.cancelBtnText}>{t("Отмена")}</Text>
          </Pressable>
        )}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  setupLanguageRow: { flexDirection: "row", justifyContent: "center", gap: 8, marginVertical: 8 },
  setupLanguage: { borderRadius: 12, borderWidth: 1, borderColor: COLORS.border, paddingHorizontal: 10, paddingVertical: 6 },
  setupLanguageSelected: { borderColor: COLORS.amber, backgroundColor: COLORS.cardAlt },
  setupLanguageText: { color: COLORS.text, fontSize: 13 },
  flex: { flex: 1, backgroundColor: COLORS.bg },
  container: { flex: 1, backgroundColor: COLORS.bg },
  content: { padding: 20, paddingTop: 48, gap: 16, paddingBottom: 40 },
  hero: { alignItems: "center", gap: 10, marginBottom: 8 },
  logoBadge: {
    width: 60,
    height: 60,
    borderRadius: 18,
    backgroundColor: COLORS.amberSoft,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    alignItems: "center",
    justifyContent: "center",
  },
  title: { fontSize: 24, fontWeight: "700", color: COLORS.text },
  subtitle: { fontSize: 14, color: COLORS.textSecondary, textAlign: "center", lineHeight: 20 },
  card: {
    backgroundColor: COLORS.card,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: COLORS.border,
    padding: 16,
    gap: 10,
  },
  cardTitle: { fontSize: 16, fontWeight: "600", color: COLORS.text },
  hint: { fontSize: 13, color: COLORS.textSecondary, lineHeight: 18 },
  label: { fontSize: 12, fontWeight: "600", color: COLORS.textSecondary, marginTop: 4 },
  input: {
    backgroundColor: COLORS.bg,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 12,
    color: COLORS.text,
    fontSize: 15,
  },
  presetRow: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 2 },
  presetChip: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    backgroundColor: COLORS.cardAlt,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
  },
  presetChipActive: {
    backgroundColor: COLORS.amberSoft,
    borderColor: COLORS.amberBorder,
  },
  presetText: { fontSize: 12, color: COLORS.textSecondary },
  presetTextActive: { color: COLORS.amber, fontWeight: "600" },
  primaryBtn: {
    marginTop: 8,
    backgroundColor: COLORS.amber,
    borderRadius: 12,
    paddingVertical: 13,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
  },
  primaryBtnText: { color: "#09090b", fontWeight: "700", fontSize: 15 },
  pressed: { opacity: 0.85 },
  disabledBtn: { opacity: 0.6 },
  errorBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    padding: 12,
    borderRadius: 12,
    backgroundColor: COLORS.roseSoft,
    borderWidth: 1,
    borderColor: "rgba(244, 63, 94, 0.4)",
  },
  errorText: { flex: 1, color: "#fda4af", fontSize: 13 },
  cancelBtn: { alignItems: "center", paddingVertical: 12 },
  cancelBtnText: { color: COLORS.textSecondary, fontSize: 14 },
});
