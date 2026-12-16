import { translate } from "../utils/uiLanguage";
import { dispatchMediaCommand, formatMediaResult, isLikelyMediaCommand, safeSpotifySearchLink } from "../utils/mediaCommands";
import { Ionicons } from "@expo/vector-icons";
import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
} from "expo-audio";
import * as DocumentPicker from "expo-document-picker";
import { File } from "expo-file-system";
import * as Haptics from "expo-haptics";
import * as ImagePicker from "expo-image-picker";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  AppState,
  Alert,
  FlatList,
  Keyboard,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import type { JarvisApiClient } from "../api/client";
import type { AppLanguage } from "../utils/appLanguage";
import { COLORS } from "../constants/theme";
import { QUICK_CHAT_CARDS } from "../utils/quickChatCards";
import { ReplyText } from "../components/ReplyText";
import { useChatSocket } from "../hooks/useChatSocket";
import { createVoicePressGate, startVoiceRecorder, waitForVoiceForeground } from "../utils/voiceStartup";
import { useVoicePlayer } from "../hooks/useVoicePlayer";
import { loadLastSessionId, saveLastSessionId } from "../storage/credentials";
import type {
  BrainItem,
  ChatWsEvent,
  FileUploadResult,
  MessageItem,
  PendingApprovalItem,
  ProviderStatus,
  RunMode,
  SessionItem,
} from "../types/api";
import {
  filterProvidersForPicker,
  formatRelativeTime,
  getVisibleModelsForProvider,
  isPublicTextProvider,
  OPENROUTER_QWEN_FLASH,
  shortProviderLabel,
} from "../utils/voiceHelpers";

interface Props {
  client: JarvisApiClient;
  activeBrain: string;
  brains: BrainItem[];
  providers: ProviderStatus[];
  defaultProvider: string;
  defaultModel: string;
  selectedVoice: string;
  dictationLanguage: AppLanguage;
  onChangeBrain: (name: string) => Promise<void>;
  onOpenServerSettings: () => void;
  onActiveSessionChange: (sid: string) => void;
}

export function ChatScreen({
  client,
  activeBrain,
  brains,
  providers,
  defaultProvider,
  defaultModel,
  selectedVoice,
  dictationLanguage,
  onChangeBrain,
  onOpenServerSettings,
  onActiveSessionChange,
}: Props) {
  const t = (label: string) => translate(dictationLanguage, label);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [sessionId, setSessionId] = useState<string>("");
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [streamingText, setStreamingText] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [pendingApprovals, setPendingApprovals] = useState<PendingApprovalItem[]>([]);
  const [resolvingApprovalId, setResolvingApprovalId] = useState<string | null>(null);

  const [provider, setProvider] = useState(defaultProvider || "openrouter");
  const [model, setModel] = useState(defaultModel || "openrouter/auto");
  const [runMode, setRunMode] = useState<RunMode>("suggest");
  const orchestratorMode = runMode === "orchestrator";
  const [autoSpeak, setAutoSpeak] = useState(false);

  const quickSendingRef = useRef(false);
  const [quickSending, setQuickSending] = useState(false);
  const [inputText, setInputText] = useState("");
  const mediaCommandBusy = useRef(false);
  const [attachments, setAttachments] = useState<FileUploadResult[]>([]);
  const [uploading, setUploading] = useState(false);

  const dictationPress = useRef(createVoicePressGate());
  const [preparingDictation, setPreparingDictation] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const [sessionsModal, setSessionsModal] = useState(false);
  const [sessionSearch, setSessionSearch] = useState("");
  const [modelModal, setModelModal] = useState(false);
  const [customModelInput, setCustomModelInput] = useState("");
  const [brainModal, setBrainModal] = useState(false);
  const [modeModal, setModeModal] = useState(false);
  const [androidKbPad, setAndroidKbPad] = useState(0);

  const listRef = useRef<FlatList<MessageItem> | null>(null);
  const baseHeightRef = useRef(0);
  const curHeightRef = useRef(0);
  const activeSessionRef = useRef(sessionId);
  const autoSpeakRef = useRef(autoSpeak);

  useEffect(() => {
    activeSessionRef.current = sessionId;
    autoSpeakRef.current = autoSpeak;
  }, [sessionId, autoSpeak]);

  const { speakingId, speakText, stop: stopTts } = useVoicePlayer(client, dictationLanguage);
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

  const selectableProviders = filterProvidersForPicker(providers);

  const loadSessionMessages = useCallback(
    async (sid: string) => {
      if (!sid) return;
      try {
        const res = await client.getSession(sid);
        setMessages(res.messages || []);
      } catch {}
      try {
        const pend = await client.listPendingApprovals(sid);
        setPendingApprovals(pend.pending || []);
      } catch {}
    },
    [client]
  );

  const loadSessions = useCallback(async () => {
    try {
      const res = await client.listSessions(activeBrain, 50);
      const items = res.sessions || [];
      setSessions(items);
      if (items.length > 0) {
        const saved = await loadLastSessionId();
        const target = items.find((s) => s.id === saved) || items[0];
        setSessionId(target.id);
        onActiveSessionChange(target.id);
        await saveLastSessionId(target.id);
        await loadSessionMessages(target.id);
      } else {
        const created = await client.createSession({ brain: activeBrain, title: "Mobile Chat" });
        setSessions([created]);
        setSessionId(created.id);
        onActiveSessionChange(created.id);
        await saveLastSessionId(created.id);
        setMessages([]);
      }
    } catch (e) {
      Alert.alert(t("Ошибка сессий"), e instanceof Error ? e.message : String(e));
    }
  }, [activeBrain, client, loadSessionMessages, onActiveSessionChange, dictationLanguage]);

  useEffect(() => {
    const id = setTimeout(() => {
      void loadSessions();
    }, 0);
    return () => clearTimeout(id);
  }, [loadSessions]);

  const handleWsEvent = useCallback(
    (ev: ChatWsEvent) => {
      const sid = activeSessionRef.current;
      if (ev.type === "hello") {
        const active = (ev.active_jobs || []).find((j) => j.session_id === sid);
        if (active) {
          setIsStreaming(true);
          setStreamingText(active.accumulated_text || "");
        }
        return;
      }
      if (ev.session_id && sid && ev.session_id !== sid) return;

      if (ev.type === "turn_start") {
        setIsStreaming(true);
        setStreamingText("");
      } else if (ev.type === "stream") {
        setIsStreaming(true);
        setStreamingText((prev) => prev + (ev.content || ""));
      } else if (ev.type === "approval_request" && ev.approval_id) {
        const item: PendingApprovalItem = {
          approval_id: ev.approval_id,
          session_id: ev.session_id || sid || "",
          brain: ev.brain || activeBrain,
          tool_name: ev.tool_name || "tool",
          args: ev.args || {},
          reason: ev.reason || t("Требуется подтверждение действия"),
          channel: ev.channel || "web",
          status: ev.status || "pending",
          created_at: ev.created_at || Date.now() / 1000,
        };
        setPendingApprovals((prev) =>
          prev.some((x) => x.approval_id === item.approval_id) ? prev : [...prev, item]
        );
      } else if (ev.type === "approval_resolved" && ev.approval_id) {
        setPendingApprovals((prev) => prev.filter((x) => x.approval_id !== ev.approval_id));
      } else if (ev.type === "error") {
        setIsStreaming(false);
        setStreamingText("");
        Alert.alert(t("Ошибка модели"), ev.content || t("Неизвестная ошибка"));
      } else if (ev.type === "final") {
        setIsStreaming(false);
        setPendingApprovals([]);
        const finalContent = ev.content || "";
        setStreamingText("");
        if (sid) {
          loadSessionMessages(sid);
        }
        if (autoSpeakRef.current && finalContent) {
          speakText(finalContent, `auto_${Date.now()}`, selectedVoice);
        }
      }
    },
    [activeBrain, loadSessionMessages, selectedVoice, speakText, dictationLanguage]
  );

  const handleResolveApproval = async (approvalId: string, decision: "approve" | "deny") => {
    setResolvingApprovalId(approvalId);
    try {
      await client.resolveApproval(approvalId, decision);
      setPendingApprovals((prev) => prev.filter((x) => x.approval_id !== approvalId));
    } catch (e) {
      Alert.alert(t("Ошибка подтверждения"), e instanceof Error ? e.message : String(e));
    } finally {
      setResolvingApprovalId(null);
    }
  };

  const { connected, sendMessage, stopTurn } = useChatSocket(client, handleWsEvent);

  const handleNewChat = async () => {
    try {
      const created = await client.createSession({ brain: activeBrain, title: t("Новый чат") });
      setSessions((prev) => [created, ...prev]);
      setSessionId(created.id);
      onActiveSessionChange(created.id);
      await saveLastSessionId(created.id);
      setMessages([]);
      setStreamingText("");
      setIsStreaming(false);
      setPendingApprovals([]);
      setSessionsModal(false);
    } catch (e) {
      Alert.alert(t("Ошибка"), e instanceof Error ? e.message : String(e));
    }
  };

  const handleSelectSession = async (s: SessionItem) => {
    setSessionId(s.id);
    onActiveSessionChange(s.id);
    await saveLastSessionId(s.id);
    setSessionsModal(false);
    setStreamingText("");
    setIsStreaming(false);
    setPendingApprovals([]);
    await loadSessionMessages(s.id);
  };

  const uploadLocalFile = async (uri: string, filename: string, contentType: string) => {
    setUploading(true);
    try {
      const file = new File(uri);
      const b64 = await file.base64();
      const uploaded = await client.uploadBase64({
        filename,
        content_base64: b64,
        content_type: contentType,
        brain: activeBrain,
      });
      setAttachments((prev) => [...prev, uploaded]);
    } catch (e) {
      Alert.alert(t("Ошибка загрузки файла"), e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  };

  const handlePickAttachment = () => {
    if (orchestratorMode) return;
    Alert.alert(t("Прикрепить файл"), t("Выберите источник"), [
      {
        text: t("Фото из галереи"),
        onPress: async () => {
          const perm = await ImagePicker.requestMediaLibraryPermissionsAsync();
          if (!perm.granted) return;
          const res = await ImagePicker.launchImageLibraryAsync({ quality: 0.85 });
          if (!res.canceled && res.assets[0]) {
            const a = res.assets[0];
            await uploadLocalFile(a.uri, a.fileName || "photo.jpg", a.mimeType || "image/jpeg");
          }
        },
      },
      {
        text: t("Снять на камеру"),
        onPress: async () => {
          const perm = await ImagePicker.requestCameraPermissionsAsync();
          if (!perm.granted) return;
          const res = await ImagePicker.launchCameraAsync({ quality: 0.85 });
          if (!res.canceled && res.assets[0]) {
            const a = res.assets[0];
            await uploadLocalFile(a.uri, a.fileName || "camera.jpg", a.mimeType || "image/jpeg");
          }
        },
      },
      {
        text: t("Документ"),
        onPress: async () => {
          const res = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true });
          if (!res.canceled && res.assets[0]) {
            const d = res.assets[0];
            await uploadLocalFile(d.uri, d.name, d.mimeType || "application/octet-stream");
          }
        },
      },
      { text: t("Отмена"), style: "cancel" },
    ]);
  };

  const handleSend = async (quickPrompt?: string) => {
    if (quickSendingRef.current && !quickPrompt) return;
    if (isStreaming) {
      if (quickPrompt) return;
      if (sessionId) await stopTurn(sessionId);
      setIsStreaming(false);
      return;
    }

    const rawText = (quickPrompt ?? inputText).trim();
    const outgoingAttachments = quickPrompt ? [] : attachments;
    if (orchestratorMode && (quickPrompt || outgoingAttachments.length || uploading)) return;
    if (!rawText && outgoingAttachments.length === 0) return;
    const restricted = isPublicTextProvider(provider);
    if (restricted && (outgoingAttachments.length || quickPrompt)) {
      Alert.alert(t("Ошибка отправки"), t("Только текущий текст. История, вложения и интеграции недоступны. Не вставляйте личные данные."));
      return;
    }

    if (!orchestratorMode && !quickPrompt && !outgoingAttachments.length && isLikelyMediaCommand(rawText)) {
      if (mediaCommandBusy.current) return;
      mediaCommandBusy.current = true;
      try {
        const result = await dispatchMediaCommand(client, rawText, dictationLanguage);
        if (result) {
          setInputText((current) => current.trim() === rawText ? "" : current);
          const reply = formatMediaResult(result);
          const stamp = Date.now();
          const meta = { session_id: sessionId, provider, model, meta: {}, created_at: stamp / 1000 };
          setMessages((prev) => [...prev,
            { ...meta, id: `media_user_${stamp}`, role: "user", content: rawText },
            { ...meta, id: `media_result_${stamp}`, role: "assistant", content: [reply, safeSpotifySearchLink(result.open_url)].filter(Boolean).join("\n") },
          ]);
          if (autoSpeakRef.current && reply) void speakText(reply, `media_result_${stamp}`, selectedVoice);
          return;
        }
      } finally { mediaCommandBusy.current = false; }
    }
    let finalPrompt = rawText;
    if (outgoingAttachments.length > 0) {
      const attLines = outgoingAttachments.map((att) => {
        if (att.is_text && att.text_content) {
          return `[Файл ${att.filename} (${att.path})]:\n\`\`\`\n${att.text_content.slice(0, 8000)}\n\`\`\``;
        }
        return `[Вложение ${att.filename}: ${att.path}]`;
      });
      finalPrompt = `${attLines.join("\n\n")}${rawText ? `\n\n${rawText}` : ""}`;
    }

    let sid = sessionId;
    if (!sid) {
      const created = await client.createSession({ brain: activeBrain, title: rawText.slice(0, 40) || "Mobile" });
      sid = created.id;
      setSessionId(sid);
      onActiveSessionChange(sid);
      await saveLastSessionId(sid);
    }

    const optimisticMsg: MessageItem = {
      id: `local_${Date.now()}`,
      session_id: sid,
      role: "user",
      content: finalPrompt,
      provider,
      model,
      meta: {},
      created_at: Date.now() / 1000,
    };

    setMessages((prev) => [...prev, optimisticMsg]);
    if (!quickPrompt) {
      setInputText("");
      setAttachments([]);
    }
    setIsStreaming(true);
    setStreamingText("");
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});

    try {
      await sendMessage({
        session_id: sid,
        content: finalPrompt,
        provider,
        model,
        mode: quickPrompt ? "suggest" : runMode,
        ...(restricted && !orchestratorMode ? { public_text_only: true } : {}),
      });
    } catch (e) {
      setIsStreaming(false);
      if (quickPrompt) setMessages((previous) => previous.filter((item) => item.id !== optimisticMsg.id));
      Alert.alert(t("Ошибка отправки"), e instanceof Error ? e.message : String(e));
    }
  };

  const handleQuickCard = async (prompt: string) => {
    if (quickSendingRef.current || isStreaming) return;
    quickSendingRef.current = true;
    setQuickSending(true);
    try {
      await handleSend(prompt);
    } catch (error) {
      Alert.alert(t("Ошибка отправки"), error instanceof Error ? error.message : String(error));
    } finally {
      quickSendingRef.current = false;
      setQuickSending(false);
    }
  };

  const recordingLanguage = useRef<AppLanguage>(dictationLanguage);

  const toggleDictation = () => dictationPress.current(async () => {
    if (transcribing) return;
    if (!recording) {
      recordingLanguage.current = dictationLanguage;
      setPreparingDictation(true);
      try {
        const result = await startVoiceRecorder({
          requestPermission: requestRecordingPermissionsAsync,
          waitForForeground: () => Platform.OS !== "android" ? Promise.resolve(true) : waitForVoiceForeground(AppState, 1600),
          setRecordingMode: (allowsRecording) => setAudioModeAsync({ allowsRecording, playsInSilentMode: true }),
          recorder,
        });
        if (result !== "started") {
          Alert.alert(t("Микрофон"), t(result === "permission_denied"
            ? "Разрешите доступ к микрофону для голосового ввода."
            : "Откройте Jarvis на экране и попробуйте снова."));
          return;
        }
        setRecording(true);
        void Promise.resolve().then(() => Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium)).catch(() => {});
      } catch {
        setRecording(false);
        Alert.alert(t("Ошибка микрофона"), t("Не удалось начать запись. Попробуйте ещё раз."));
      } finally {
        setPreparingDictation(false);
      }
      return;
    }

    setRecording(false);
    setTranscribing(true);
    try {
      await recorder.stop();
      const uri = recorder.uri;
      if (!uri) {
        Alert.alert(t("Голосовой ввод"), t("Не удалось сохранить аудиозапись с микрофона."));
        return;
      }
      const text = await client.transcribeAudioFile(uri, "dictation.m4a", "audio/mp4", recordingLanguage.current);
      if (text.trim()) {
        setInputText((prev) => (prev ? `${prev} ${text.trim()}` : text.trim()));
      } else {
        Alert.alert(t("Голосовой ввод"), t("Речь не распознана. Проверьте микрофон или ключ STT/Gemini на сервере."));
      }
    } catch (e) {
      Alert.alert(t("Ошибка диктовки"), e instanceof Error ? e.message : String(e));
    } finally {
      setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true }).catch(() => {});
      setTranscribing(false);
    }
  });

  useEffect(() => {
    if (Platform.OS !== "android") return;
    let checkTimer: ReturnType<typeof setTimeout> | null = null;
    const showSub = Keyboard.addListener("keyboardDidShow", (e) => {
      const kbH = e.endCoordinates?.height || 0;
      if (checkTimer) clearTimeout(checkTimer);
      checkTimer = setTimeout(() => {
        const resizedByOs = baseHeightRef.current - curHeightRef.current > kbH * 0.4;
        setAndroidKbPad(resizedByOs ? 0 : Math.max(0, kbH - 54));
        listRef.current?.scrollToEnd({ animated: true });
      }, 60);
    });
    const hideSub = Keyboard.addListener("keyboardDidHide", () => {
      if (checkTimer) clearTimeout(checkTimer);
      setAndroidKbPad(0);
    });
    return () => {
      if (checkTimer) clearTimeout(checkTimer);
      showSub.remove();
      hideSub.remove();
    };
  }, []);

  const RUN_MODE_OPTIONS: ReadonlyArray<{
    id: RunMode;
    label: string;
    short: string;
    desc: string;
    color: string;
    icon: keyof typeof Ionicons.glyphMap;
  }> = [
    {
      id: "full",
      label: t("Full (MCP)"),
      short: t("FULL"),
      desc: t("Полный доступ к инструментам (опасные действия просят подтверждение)"),
      color: COLORS.amber,
      icon: "flash-outline",
    },
    {
      id: "auto",
      label: t("Auto (Safe)"),
      short: t("AUTO"),
      desc: t("Безопасный рабочий режим: почта, заметки и задачи без full-команд"),
      color: COLORS.sky,
      icon: "shield-checkmark-outline",
    },
    {
      id: "suggest",
      label: t("Suggest"),
      short: t("SUGGEST"),
      desc: t("Только чтение и советы без изменений и отправки данных"),
      color: COLORS.textSecondary,
      icon: "eye-outline",
    },
    {
      id: "consensus",
      label: t("Consensus (Multi-AI)"),
      short: t("CONSENSUS"),
      desc: t("Несколько моделей отвечают параллельно и собирают единый консенсус"),
      color: COLORS.emerald,
      icon: "people-outline",
    },
    {
      id: "debate",
      label: t("Debate (Multi-AI)"),
      short: t("DEBATE"),
      desc: t("Модели проверяют и оспаривают аргументы друг друга до вывода"),
      color: "#c084fc",
      icon: "git-compare-outline",
    },
    {
      id: "orchestrator",
      label: t("Оркестратор"),
      short: t("Оркестратор"),
      desc: t("Разбивает задачу на шаги и делегирует их моделям."),
      color: COLORS.sky,
      icon: "git-network-outline",
    },
  ];
  const currentModeMeta = RUN_MODE_OPTIONS.find((m) => m.id === runMode) || RUN_MODE_OPTIONS[0];

  const activeSessionObj = sessions.find((s) => s.id === sessionId);

  const displayedMessages: MessageItem[] = streamingText
    ? [
        ...messages,
        {
          id: "streaming_now",
          session_id: sessionId,
          role: "assistant",
          content: streamingText,
          provider,
          model,
          meta: {},
          created_at: messages[messages.length - 1]?.created_at ?? 0,
        },
      ]
    : messages;

  return (
    <KeyboardAvoidingView
      style={[styles.container, Platform.OS === "android" && androidKbPad > 0 && { paddingBottom: androidKbPad }]}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      keyboardVerticalOffset={Platform.OS === "ios" ? 10 : 0}
      onLayout={(ev) => {
        const h = ev.nativeEvent.layout.height;
        curHeightRef.current = h;
        if (androidKbPad === 0 && h > baseHeightRef.current) {
          baseHeightRef.current = h;
        } else if (baseHeightRef.current === 0) {
          baseHeightRef.current = h;
        }
      }}
    >
      {/* Header Bar */}
      <View style={styles.header}>
        <Pressable onPress={() => setBrainModal(true)} style={styles.brainPill}>
          <View style={[styles.dot, { backgroundColor: connected ? COLORS.emerald : COLORS.amber }]} />
          <Text numberOfLines={1} style={styles.brainPillText}>
            {activeBrain}
          </Text>
          <Ionicons name="chevron-down" size={14} color={COLORS.textMuted} />
        </Pressable>

        <Text numberOfLines={1} style={styles.sessionTitle}>
          {activeSessionObj?.title || t("Чат")}
        </Text>

        <Pressable onPress={onOpenServerSettings} style={styles.headerIcon}>
          <Ionicons name="server-outline" size={20} color={COLORS.textSecondary} />
        </Pressable>
      </View>

      {/* Top Controls: Prominent +Новый чат above Mode/Sound/Chats + Full-Width Model Selector */}
      <View style={styles.controlsWrap}>
        <Pressable onPress={handleNewChat} style={styles.newChatHeroBtn}>
          <Ionicons name="add-circle" size={20} color="#09090b" />
          <Text style={styles.newChatHeroText}>{t("Новый чат")}</Text>
        </Pressable>

        <View style={styles.uniformRow}>
          <Pressable
            onPress={() => setModeModal(true)}
            style={[styles.uniformBtn, { borderColor: `${currentModeMeta.color}66` }]}
          >
            <Ionicons name={currentModeMeta.icon} size={14} color={currentModeMeta.color} />
            <Text numberOfLines={1} style={[styles.uniformBtnText, { color: currentModeMeta.color }]}>
              {t(currentModeMeta.short)}
            </Text>
            <Ionicons name="chevron-down" size={12} color={COLORS.textMuted} />
          </Pressable>

          <Pressable
            onPress={() => {
              if (autoSpeak) stopTts();
              setAutoSpeak((v) => !v);
            }}
            style={[styles.uniformBtn, autoSpeak && styles.uniformBtnActive]}
          >
            <Ionicons
              name={autoSpeak ? "volume-high" : "volume-mute-outline"}
              size={14}
              color={autoSpeak ? COLORS.amber : COLORS.textSecondary}
            />
            <Text style={[styles.uniformBtnText, autoSpeak && { color: COLORS.amber }]}>{t("Звук")}</Text>
          </Pressable>

          <Pressable onPress={() => setSessionsModal(true)} style={styles.uniformBtn}>
            <Ionicons name="chatbubbles-outline" size={14} color={COLORS.textSecondary} />
            <Text style={styles.uniformBtnText}>{t("Чаты")}</Text>
          </Pressable>
        </View>

        <Pressable disabled={orchestratorMode} onPress={() => setModelModal(true)} style={styles.modelFullBtn}>
          <Ionicons name="hardware-chip-outline" size={15} color={COLORS.amber} />
          <Text numberOfLines={1} style={styles.modelFullText}>
            {orchestratorMode ? t("Gemini Flash‑Lite + DeepSeek V4 Pro") : `${shortProviderLabel(provider)}: ${model}`}
          </Text>
          {!orchestratorMode && <Ionicons name="chevron-down" size={15} color={COLORS.textMuted} />}
        </Pressable>
      </View>

      {/* Messages Stream */}
      <FlatList
        ref={listRef}
        data={displayedMessages}
        keyExtractor={(item, idx) => `${item.id}_${idx}`}
        style={styles.msgList}
        contentContainerStyle={styles.msgContent}
        onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
        ListEmptyComponent={
          <View style={styles.emptyBox}>
            <Ionicons name="sparkles" size={32} color={COLORS.amber} />
            <Text style={styles.emptyTitle}>{t("Jarvis OS готов к работе")}</Text>
            <Text style={styles.emptySub}>{t("Спросите что угодно, продиктуйте голосом или прикрепите фото/файл.")}</Text>
            <View style={styles.quickCards}>
              {QUICK_CHAT_CARDS.map((card) => (
                <Pressable
                  key={card.id}
                  accessibilityRole="button"
                  accessibilityLabel={t(card.title)}
                  accessibilityHint={t(card.description)}
                  disabled={quickSending || isStreaming || orchestratorMode}
                  onPress={() => { void handleQuickCard(t(card.prompt)); }}
                  style={({ pressed }) => [styles.quickCard, pressed && styles.quickCardPressed]}
                >
                  <View style={[styles.quickCardIcon, { borderColor: card.color }]}>
                    <Ionicons name={card.icon} color={card.color} size={19} />
                  </View>
                  <View style={styles.quickCardBody}>
                    <Text style={styles.quickCardTitle}>{t(card.title)}</Text>
                    <Text style={styles.quickCardDescription}>{t(card.description)}</Text>
                  </View>
                  <Ionicons name="chevron-forward" size={16} color={COLORS.textMuted} />
                </Pressable>
              ))}
            </View>
          </View>
        }
        renderItem={({ item }) => {
          const isUser = item.role === "user";
          const msgId = String(item.id);
          return (
            <View style={[styles.bubbleWrap, isUser ? styles.bubbleWrapUser : styles.bubbleWrapBot]}>
              <View style={[styles.bubble, isUser ? styles.bubbleUser : styles.bubbleBot]}>
                {isUser ? (
                  <Text selectable style={styles.textUser}>{item.content}</Text>
                ) : (
                  <ReplyText
                    content={item.content}
                    baseUrl={client.getBaseUrl()}
                    language={dictationLanguage}
                    style={styles.textBot}
                    complete={item.id !== "streaming_now"}
                  />
                )}
              </View>
              {!isUser && item.id !== "streaming_now" && (
                <View style={styles.msgFooter}>
                  <Pressable
                    onPress={() => speakText(item.content, msgId, selectedVoice)}
                    style={styles.msgAction}
                  >
                    <Ionicons
                      name={speakingId === msgId ? "stop-circle-outline" : "volume-medium-outline"}
                      size={16}
                      color={speakingId === msgId ? COLORS.amber : COLORS.textMuted}
                    />
                    <Text style={styles.msgActionText}>
                      {speakingId === msgId ? t("Стоп") : t("Озвучить")}
                    </Text>
                  </Pressable>
                </View>
              )}
            </View>
          );
        }}
      />

      {isStreaming && !streamingText && pendingApprovals.length === 0 && (
        <View style={styles.thinkingBar}>
          <ActivityIndicator size="small" color={COLORS.amber} />
          <Text style={styles.thinkingText}>{t("Jarvis думает...")}</Text>
        </View>
      )}

      {/* Pending Human-in-the-Loop Approvals */}
      {pendingApprovals.map((apr) => {
        const busy = resolvingApprovalId === apr.approval_id;
        return (
          <View key={apr.approval_id} style={styles.approvalBanner}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
              <Ionicons name="shield-checkmark-outline" size={16} color={COLORS.amber} />
              <Text style={styles.approvalTitle} numberOfLines={1}>
                {t("Подтверждение:")} {apr.tool_name}
              </Text>
            </View>
            <Text style={styles.approvalReason} numberOfLines={3}>
              {apr.reason}
            </Text>
            <View style={{ flexDirection: "row", gap: 8, marginTop: 4 }}>
              <Pressable
                disabled={busy}
                onPress={() => handleResolveApproval(apr.approval_id, "approve")}
                style={[styles.approvalBtn, styles.approvalBtnAllow]}
              >
                <Text style={styles.approvalBtnAllowText}>{busy ? "..." : t("Разрешить")}</Text>
              </Pressable>
              <Pressable
                disabled={busy}
                onPress={() => handleResolveApproval(apr.approval_id, "deny")}
                style={[styles.approvalBtn, styles.approvalBtnDeny]}
              >
                <Text style={styles.approvalBtnDenyText}>{t("Отклонить")}</Text>
              </Pressable>
            </View>
          </View>
        );
      })}

      {/* Attachments Strip */}
      {orchestratorMode && (
        <Text style={[styles.modelItemText, { color: COLORS.sky, paddingHorizontal: 12, paddingVertical: 4 }]}>
          {t("Разбивает задачу на шаги и делегирует их моделям. Текущий запрос и результаты шагов отправляются облачным моделям Gemini Flash‑Lite и DeepSeek V4 Pro. Без истории, вложений и интеграций. Режим предлагает решения, но не меняет файлы и не запускает команды.")}
        </Text>
      )}
      {!orchestratorMode && isPublicTextProvider(provider) && (
        <Text style={[styles.modelItemText, { color: COLORS.amber, paddingHorizontal: 12, paddingVertical: 4 }]}>
          {t("Только текущий текст. История, вложения и интеграции недоступны. Не вставляйте личные данные.")}
        </Text>
      )}
      {attachments.length > 0 && (
        <ScrollView horizontal contentContainerStyle={styles.attStrip}>
          {attachments.map((att) => (
            <View key={att.path} style={styles.attChip}>
              <Ionicons name={att.is_image ? "image-outline" : "document-outline"} size={14} color={COLORS.amber} />
              <Text numberOfLines={1} style={styles.attName}>
                {att.filename}
              </Text>
              <Pressable onPress={() => setAttachments((p) => p.filter((x) => x.path !== att.path))}>
                <Ionicons name="close" size={14} color={COLORS.textMuted} />
              </Pressable>
            </View>
          ))}
        </ScrollView>
      )}

      {/* Composer: Uniform Button Row ABOVE Full-Width Input */}
      <View style={styles.composerWrap}>
        <View style={styles.composerTopActions}>
          <Pressable onPress={handlePickAttachment} disabled={uploading || orchestratorMode} style={styles.composerToolBtn}>
            {uploading ? (
              <ActivityIndicator size="small" color={COLORS.amber} />
            ) : (
              <Ionicons name="attach" size={18} color={COLORS.textSecondary} />
            )}
            <Text style={styles.composerToolText}>{t("Файл")}</Text>
          </Pressable>

          <Pressable
            onPress={toggleDictation}
            disabled={transcribing || preparingDictation}
            style={[styles.composerToolBtn, recording && styles.composerToolRecording]}
          >
            {transcribing || preparingDictation ? (
              <ActivityIndicator size="small" color={COLORS.amber} />
            ) : (
              <Ionicons
                name={recording ? "stop-circle" : "mic-outline"}
                size={18}
                color={recording ? COLORS.rose : COLORS.textSecondary}
              />
            )}
            <Text style={[styles.composerToolText, recording && { color: COLORS.rose }]}>
              {recording ? t("Стоп") : t("Голос")}
            </Text>
          </Pressable>

          <Pressable
            onPress={() => { void handleSend(); }}
            style={[
              styles.composerSendBtn,
              isStreaming && { backgroundColor: COLORS.rose },
            ]}
          >
            <Ionicons name={isStreaming ? "stop" : "send"} size={16} color="#09090b" />
            <Text style={styles.composerSendText}>{isStreaming ? t("Стоп") : t("Отправить")}</Text>
          </Pressable>
        </View>

        <TextInput
          value={inputText}
          onChangeText={setInputText}
          placeholder={t("Сообщение для Jarvis...")}
          placeholderTextColor={COLORS.textMuted}
          multiline
          maxLength={12000}
          style={styles.fullWidthInput}
        />
      </View>

      {/* Model Picker Modal */}
      <Modal visible={modelModal} transparent animationType="slide" onRequestClose={() => setModelModal(false)}>
        <View style={styles.modalOverlay}>
          <View style={styles.modalSheet}>
            <View style={styles.modalHead}>
              <Text style={styles.modalTitle}>{t("Выбор модели ИИ")}</Text>
              <Pressable onPress={() => setModelModal(false)}>
                <Ionicons name="close" size={22} color={COLORS.text} />
              </Pressable>
            </View>
            <ScrollView contentContainerStyle={{ padding: 14, gap: 14 }}>
              {selectableProviders.map((p) => {
                const models = getVisibleModelsForProvider(p);
                return (
                  <View key={p.id} style={styles.provGroup}>
                    <View style={styles.provHead}>
                      <Text style={styles.provLabel}>{shortProviderLabel(p.id)}</Text>
                      <Text style={[styles.provStatus, p.ready ? { color: COLORS.emerald } : { color: COLORS.textMuted }]}>
                        {p.ready ? t("● Готов") : t("○ Не настроен")}
                      </Text>
                    </View>
                    {models.map((m) => {
                      const active = provider === p.id && model === m;
                      return (
                        <Pressable
                          key={`${p.id}::${m}`}
                          onPress={() => {
                            setProvider(p.id);
                            setModel(m);
                            setModelModal(false);
                          }}
                          style={[styles.modelItem, active && styles.modelItemActive]}
                        >
                          <Text style={[styles.modelItemText, active && { color: COLORS.amber }]}>
                            {p.id === "openrouter" && m === OPENROUTER_QWEN_FLASH
                              ? `Qwen3.8-Flash · ${t("Платная")}` : m}
                          </Text>
                          {active && <Ionicons name="checkmark" size={18} color={COLORS.amber} />}
                        </Pressable>
                      );
                    })}
                  </View>
                );
              })}

              <View style={styles.customBox}>
                <Text style={styles.provLabel}>{t("Своя модель")} ({shortProviderLabel(provider)})</Text>
                <View style={{ flexDirection: "row", gap: 8 }}>
                  <TextInput
                    value={customModelInput}
                    onChangeText={setCustomModelInput}
                    placeholder={t("Введите ID модели...")}
                    placeholderTextColor={COLORS.textMuted}
                    autoCapitalize="none"
                    style={styles.customInput}
                  />
                  <Pressable
                    onPress={() => {
                      if (!customModelInput.trim()) return;
                      setModel(customModelInput.trim());
                      setCustomModelInput("");
                      setModelModal(false);
                    }}
                    style={styles.customSaveBtn}
                  >
                    <Text style={{ color: "#09090b", fontWeight: "700" }}>OK</Text>
                  </Pressable>
                </View>
              </View>

              <Pressable
                onPress={async () => {
                  await client.patchSettings({ model: { main_provider: provider, main_model: model } });
                  Alert.alert(t("Сохранено"), `${t("Модель по умолчанию")}: ${shortProviderLabel(provider)} / ${model}`);
                }}
                style={styles.setDefaultBtn}
              >
                <Text style={styles.setDefaultText}>{t("Сделать текущей моделью по умолчанию")}</Text>
              </Pressable>
            </ScrollView>
          </View>
        </View>
      </Modal>

      {/* Sessions Drawer Modal */}
      <Modal visible={sessionsModal} transparent animationType="slide" onRequestClose={() => setSessionsModal(false)}>
        <View style={styles.modalOverlay}>
          <View style={styles.modalSheet}>
            <View style={styles.modalHead}>
              <Text style={styles.modalTitle}>{t("Чаты")} ({activeBrain})</Text>
              <View style={{ flexDirection: "row", gap: 14, alignItems: "center" }}>
                <Pressable onPress={handleNewChat}>
                  <Ionicons name="add-circle" size={24} color={COLORS.amber} />
                </Pressable>
                <Pressable onPress={() => setSessionsModal(false)}>
                  <Ionicons name="close" size={22} color={COLORS.text} />
                </Pressable>
              </View>
            </View>
            <TextInput
              value={sessionSearch}
              onChangeText={setSessionSearch}
              placeholder={t("Фильтр по названию чата...")}
              placeholderTextColor={COLORS.textMuted}
              style={styles.sessSearchInput}
            />
            <ScrollView contentContainerStyle={{ padding: 12, gap: 8 }}>
              {sessions
                .filter((s) => !sessionSearch.trim() || s.title.toLowerCase().includes(sessionSearch.toLowerCase()))
                .map((s) => {
                  const active = s.id === sessionId;
                  return (
                    <View key={s.id} style={[styles.sessRow, active && styles.sessRowActive]}>
                      <Pressable onPress={() => handleSelectSession(s)} style={{ flex: 1 }}>
                        <Text numberOfLines={1} style={[styles.sessTitle, active && { color: COLORS.amber }]}>
                          {s.title}
                        </Text>
                        <Text style={styles.sessMeta}>
                          {s.message_count} {t("сообщ.")} · {formatRelativeTime(s.updated_at, dictationLanguage)}
                        </Text>
                      </Pressable>
                      <Pressable
                        onPress={async () => {
                          await client.deleteSession(s.id);
                          setSessions((p) => p.filter((x) => x.id !== s.id));
                        }}
                        style={{ padding: 6 }}
                      >
                        <Ionicons name="trash-outline" size={16} color={COLORS.textMuted} />
                      </Pressable>
                    </View>
                  );
                })}
            </ScrollView>
          </View>
        </View>
      </Modal>

      {/* Mode Selector Modal (Full, Auto, Suggest, Consensus, Debate) */}
      <Modal visible={modeModal} transparent animationType="fade" onRequestClose={() => setModeModal(false)}>
        <View style={styles.centerOverlay}>
          <View style={[styles.centerDialog, { maxHeight: "92%" }]}>
            <Text style={styles.modalTitle}>{t("Режим работы моделей")}</Text>
            <ScrollView contentContainerStyle={{ gap: 8 }}>
            {RUN_MODE_OPTIONS.map((m) => {
              const selected = m.id === runMode;
              return (
                <Pressable
                  key={m.id}
                  onPress={() => {
                    setRunMode(m.id);
                    setModeModal(false);
                  }}
                  style={[
                    styles.modeOptionCard,
                    selected && { borderColor: m.color, backgroundColor: `${m.color}18` },
                  ]}
                >
                  <Ionicons name={m.icon} size={18} color={m.color} style={{ marginTop: 2 }} />
                  <View style={{ flex: 1, gap: 2 }}>
                    <Text style={[styles.modeOptionTitle, selected && { color: m.color }]}>{t(m.label)}</Text>
                    <Text style={styles.modeOptionDesc}>{m.desc}</Text>
                  </View>
                  {selected && <Ionicons name="checkmark" size={18} color={m.color} />}
                </Pressable>
              );
            })}
            </ScrollView>
            <Pressable onPress={() => setModeModal(false)} style={{ alignItems: "center", paddingTop: 6 }}>
              <Text style={{ color: COLORS.textSecondary }}>{t("Закрыть")}</Text>
            </Pressable>
          </View>
        </View>
      </Modal>

      {/* Brain Switcher Modal */}
      <Modal visible={brainModal} transparent animationType="fade" onRequestClose={() => setBrainModal(false)}>
        <View style={styles.centerOverlay}>
          <View style={styles.centerDialog}>
            <Text style={styles.modalTitle}>{t("Выбрать Brain Vault")}</Text>
            {brains.map((b) => (
              <Pressable
                key={b.name}
                onPress={async () => {
                  await onChangeBrain(b.name);
                  setBrainModal(false);
                }}
                style={[styles.modelItem, b.name === activeBrain && styles.modelItemActive]}
              >
                <Text style={styles.modelItemText}>
                  {b.name} ({b.note_count} {t("заметок")})
                </Text>
                {b.name === activeBrain && <Ionicons name="checkmark" size={18} color={COLORS.amber} />}
              </Pressable>
            ))}
            <Pressable onPress={() => setBrainModal(false)} style={{ alignItems: "center", paddingTop: 6 }}>
              <Text style={{ color: COLORS.textSecondary }}>{t("Закрыть")}</Text>
            </Pressable>
          </View>
        </View>
      </Modal>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.bg },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingHorizontal: 12,
    paddingVertical: 8,
    backgroundColor: COLORS.surface,
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
  },
  brainPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
    maxWidth: 140,
  },
  dot: { width: 7, height: 7, borderRadius: 4 },
  brainPillText: { color: COLORS.text, fontSize: 12, fontWeight: "600" },
  sessionTitle: { flex: 1, color: COLORS.textSecondary, fontSize: 13, fontWeight: "500" },
  headerIcon: { padding: 6 },
  controlsWrap: {
    paddingHorizontal: 10,
    paddingVertical: 8,
    gap: 6,
    backgroundColor: COLORS.surface,
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
  },
  newChatHeroBtn: {
    width: "100%",
    height: 44,
    borderRadius: 11,
    backgroundColor: COLORS.amber,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 7,
  },
  newChatHeroText: { color: "#09090b", fontSize: 15, fontWeight: "800" },
  modeOptionCard: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 10,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 12,
    backgroundColor: COLORS.bg,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  modeOptionTitle: { color: COLORS.text, fontSize: 14, fontWeight: "700" },
  modeOptionDesc: { color: COLORS.textSecondary, fontSize: 12, lineHeight: 16 },
  uniformRow: { flexDirection: "row", gap: 6 },
  uniformBtn: {
    flex: 1,
    height: 34,
    borderRadius: 9,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
  },
  uniformBtnActive: {
    backgroundColor: COLORS.amberSoft,
    borderColor: COLORS.amberBorder,
  },
  uniformBtnText: { color: COLORS.textSecondary, fontSize: 11, fontWeight: "700" },
  modelFullBtn: {
    width: "100%",
    height: 36,
    borderRadius: 9,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: 10,
    gap: 6,
  },
  modelFullText: { flex: 1, color: COLORS.text, fontSize: 12, fontFamily: Platform.OS === "ios" ? "Menlo" : "monospace" },
  msgList: { flex: 1 },
  msgContent: { padding: 12, gap: 12, paddingBottom: 20 },
  emptyBox: { alignItems: "center", marginTop: 60, paddingHorizontal: 28, gap: 8 },
  emptyTitle: { color: COLORS.text, fontSize: 17, fontWeight: "700" },
  emptySub: { color: COLORS.textSecondary, fontSize: 13, textAlign: "center", lineHeight: 19 },
  quickCards: { width: "100%", maxWidth: 520, gap: 8, marginTop: 12 },
  quickCard: { minHeight: 56, borderRadius: 12, borderWidth: 1, borderColor: "#27272a", backgroundColor: "#18181b", flexDirection: "row", alignItems: "center", gap: 10, padding: 10 },
  quickCardPressed: { borderColor: COLORS.amber },
  quickCardIcon: { width: 34, height: 34, borderWidth: 1, borderRadius: 8, alignItems: "center", justifyContent: "center" },
  quickCardBody: { flex: 1 },
  quickCardTitle: { color: COLORS.text, fontSize: 13, fontWeight: "700" },
  quickCardDescription: { color: COLORS.textSecondary, fontSize: 12, lineHeight: 17, marginTop: 2 },
  bubbleWrap: { gap: 4 },
  bubbleWrapUser: { alignItems: "flex-end" },
  bubbleWrapBot: { alignItems: "flex-start" },
  bubble: { maxWidth: "88%", borderRadius: 16, paddingHorizontal: 14, paddingVertical: 10 },
  bubbleUser: {
    backgroundColor: COLORS.amber,
    borderBottomRightRadius: 4,
  },
  bubbleBot: {
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
    borderBottomLeftRadius: 4,
  },
  textUser: { color: "#09090b", fontSize: 15, lineHeight: 21, fontWeight: "500" },
  textBot: { color: COLORS.text, fontSize: 15, lineHeight: 22 },
  msgFooter: { flexDirection: "row", gap: 10, paddingHorizontal: 4 },
  msgAction: { flexDirection: "row", alignItems: "center", gap: 4, paddingVertical: 2 },
  msgActionText: { color: COLORS.textMuted, fontSize: 11 },
  thinkingBar: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: 14,
    paddingVertical: 6,
  },
  thinkingText: { color: COLORS.textSecondary, fontSize: 12 },
  approvalBanner: {
    marginHorizontal: 10,
    marginBottom: 6,
    padding: 12,
    borderRadius: 12,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    gap: 4,
  },
  approvalTitle: { color: COLORS.amber, fontSize: 13, fontWeight: "700", flex: 1 },
  approvalReason: { color: COLORS.textSecondary, fontSize: 12, lineHeight: 16 },
  approvalBtn: {
    flex: 1,
    height: 34,
    borderRadius: 8,
    alignItems: "center",
    justifyContent: "center",
  },
  approvalBtnAllow: { backgroundColor: COLORS.emerald },
  approvalBtnAllowText: { color: "#09090b", fontSize: 13, fontWeight: "700" },
  approvalBtnDeny: {
    backgroundColor: COLORS.roseSoft,
    borderWidth: 1,
    borderColor: "rgba(244, 63, 94, 0.5)",
  },
  approvalBtnDenyText: { color: COLORS.rose, fontSize: 13, fontWeight: "700" },
  attStrip: { paddingHorizontal: 10, paddingVertical: 6, gap: 8 },
  attChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 5,
    maxWidth: 180,
  },
  attName: { color: COLORS.text, fontSize: 12 },
  composerWrap: {
    borderTopWidth: 1,
    borderTopColor: COLORS.border,
    backgroundColor: COLORS.surface,
    padding: 10,
    gap: 8,
  },
  composerTopActions: { flexDirection: "row", gap: 5 },
  composerToolBtn: {
    flex: 1,
    height: 36,
    borderRadius: 10,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 5,
  },
  composerToolRecording: {
    borderColor: "rgba(244, 63, 94, 0.5)",
    backgroundColor: COLORS.roseSoft,
  },
  composerToolText: { color: COLORS.textSecondary, fontSize: 12, fontWeight: "600" },
  composerSendBtn: {
    flex: 1.3,
    height: 36,
    borderRadius: 10,
    backgroundColor: COLORS.amber,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
  },
  composerSendText: { color: "#09090b", fontSize: 13, fontWeight: "700" },
  fullWidthInput: {
    width: "100%",
    minHeight: 46,
    maxHeight: 130,
    backgroundColor: COLORS.bg,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: COLORS.border,
    paddingHorizontal: 14,
    paddingVertical: 10,
    color: COLORS.text,
    fontSize: 15,
  },
  modalOverlay: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.68)" },
  modalSheet: {
    maxHeight: "82%",
    backgroundColor: COLORS.card,
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    paddingBottom: 24,
  },
  modalHead: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    padding: 16,
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
  },
  modalTitle: { color: COLORS.text, fontSize: 16, fontWeight: "700" },
  provGroup: { gap: 6 },
  provHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  provLabel: { color: COLORS.textSecondary, fontSize: 12, fontWeight: "700" },
  provStatus: { fontSize: 11, fontWeight: "600" },
  modelItem: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 10,
    backgroundColor: COLORS.bg,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  modelItemActive: { borderColor: COLORS.amberBorder, backgroundColor: COLORS.amberSoft },
  modelItemText: { color: COLORS.text, fontSize: 13 },
  customBox: { gap: 8, marginTop: 4 },
  customInput: {
    flex: 1,
    height: 40,
    backgroundColor: COLORS.bg,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    paddingHorizontal: 12,
    color: COLORS.text,
    fontSize: 13,
  },
  customSaveBtn: {
    paddingHorizontal: 16,
    borderRadius: 10,
    backgroundColor: COLORS.amber,
    justifyContent: "center",
  },
  setDefaultBtn: {
    paddingVertical: 12,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    backgroundColor: COLORS.amberSoft,
    alignItems: "center",
  },
  setDefaultText: { color: COLORS.amber, fontSize: 13, fontWeight: "700" },
  sessSearchInput: {
    marginHorizontal: 12,
    marginTop: 10,
    height: 40,
    backgroundColor: COLORS.bg,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: COLORS.border,
    paddingHorizontal: 12,
    color: COLORS.text,
    fontSize: 14,
  },
  sessRow: {
    flexDirection: "row",
    alignItems: "center",
    padding: 12,
    borderRadius: 12,
    backgroundColor: COLORS.bg,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  sessRowActive: { borderColor: COLORS.amberBorder, backgroundColor: COLORS.amberSoft },
  sessTitle: { color: COLORS.text, fontSize: 14, fontWeight: "600" },
  sessMeta: { color: COLORS.textMuted, fontSize: 11, marginTop: 2 },
  centerOverlay: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.7)",
    justifyContent: "center",
    padding: 20,
  },
  centerDialog: {
    backgroundColor: COLORS.card,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
    padding: 16,
    gap: 10,
  },
});
