import { translate } from "../utils/uiLanguage";
import { Ionicons } from "@expo/vector-icons";
import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioStream,
} from "expo-audio";
import * as Haptics from "expo-haptics";
import { requireOptionalNativeModule } from "expo";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  AppState,
  Alert,
  FlatList,
  Image,
  Linking,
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
import appConfig from "../../app.json";
import { PhoneActionSheet } from "../components/PhoneActionSheet";
import type { AppLanguage } from "../utils/appLanguage";
import { COLORS } from "../constants/theme";
import { ReplyText } from "../components/ReplyText";
import { VOICE_CATALOG } from "../constants/voices";
import { useVoicePlayer } from "../hooks/useVoicePlayer";
import type { VoiceLiveWsEvent } from "../types/api";
import { waitForVoiceForeground } from "../utils/voiceStartup";
import { openAndroidSquare } from "../utils/androidPhoneLauncher";
import type { PhoneCommandResult } from "../utils/androidPhoneCommand";
import { pushLiveTranscript, type TranscriptLine } from "../utils/liveTranscriptRows";
import { createLiveUserTurn } from "../utils/liveUserTurn";
import { dispatchMediaCommand, explicitlyNamesMediaService, formatMediaResult, isLikelyMediaCommand, safeSpotifySearchLink } from "../utils/mediaCommands";
import { classifyLocalVoiceCommand, MEDIA_HOME, openLocalMediaHome, type LocalVoiceCommand, type MediaService } from "../utils/localVoiceCommand";
import { musicProviderSearchUrl, type MusicProvider } from "../utils/musicProviders";
import { spotifyTrackUrl } from "../utils/spotifySearch";
import { searchYoutube, youtubeSearchUrl, youtubeWatchUrl } from "../utils/youtubeSearch";
import { base64ToBytes, bytesToBase64, pcm16ChunksToWavBase64, resampleInt16To16k } from "../utils/pcmWav";

type LivePcm = {
  enqueue(data: string, sampleRate: number): boolean;
  finish(): void;
  cancel(): void;
  status(): number;
};
const livePcm = requireOptionalNativeModule<LivePcm>("JarvisLivePcm");
const MAX_FALLBACK_BASE64 = 6 * 1024 * 1024;

type MediaCard = { id: string; title: string; subtitle: string };
const usesLegacyLocalPreference = (provider: MusicProvider, command: string) =>
  (provider === "deezer" || provider === "yandex_music") && !explicitlyNamesMediaService(command);

interface Props {
  client: JarvisApiClient;
  activeBrain: string;
  sessionId: string;
  selectedVoice: string;
  dictationLanguage: AppLanguage;
  musicProvider: MusicProvider;
  onSelectVoice: (voiceId: string) => void;
}

export function VoiceScreen({ client, activeBrain, sessionId, selectedVoice, onSelectVoice, dictationLanguage, musicProvider }: Props) {
  const t = (label: string) => translate(dictationLanguage, label);
  const [mode, setMode] = useState<"live" | "turn" | "luna">("live");
  const lunaSessionRef = useRef("");
  const [liveConfigured, setLiveConfigured] = useState<boolean | null>(null);
  const [liveLaunchMessage, setLiveLaunchMessage] = useState<string | null>(null);
  const [liveOpeningLabel, setLiveOpeningLabel] = useState(t("Подготовка микрофона…"));
  const [liveStatus, setLiveStatus] = useState<"idle" | "connecting" | "connected">("idle");
  const [muted, setMuted] = useState(false);
  const [liveSpeaking, setLiveSpeaking] = useState(false);
  const [voicePickerOpen, setVoicePickerOpen] = useState(false);
  const [phoneDraft, setPhoneDraft] = useState<PhoneCommandResult>(null);
  const [mediaSheet, setMediaSheet] = useState<
    { state: "open"; query: ""; service: MediaService } |
    { state: "external"; query: string; service: MediaService } |
    { state: "loading"; query: string; service: MediaService } |
    { state: "ready"; query: string; service: MediaService; items: MediaCard[] } |
    { state: "error"; query: string; service: MediaService; message: string } | null
  >(null);
  const musicProviderRef = useRef(musicProvider);
  useEffect(() => { musicProviderRef.current = musicProvider; }, [musicProvider]);
  const mediaGeneration = useRef(0);
  const activeMediaQuery = useRef<string | null>(null);
  const [lines, setLines] = useState<TranscriptLine[]>([]);
  const [textInput, setTextInput] = useState("");
  const [turnBusy, setTurnBusy] = useState(false);
  const [turnRecording, setTurnRecording] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const userTurn = useRef(createLiveUserTurn());
  const transcriptTurn = useRef(0);
  const [activeTranscriptTurn, setActiveTranscriptTurn] = useState(0);
  const localActionOpen = useRef(false);
  const mediaCommandBusy = useRef(false);

  useEffect(() => {
    localActionOpen.current = phoneDraft !== null || mediaSheet !== null || voicePickerOpen;
  }, [phoneDraft, mediaSheet, voicePickerOpen]);

  const mutedRef = useRef(false);

  useEffect(() => {
    mutedRef.current = muted;
  }, [muted]);
  const pcmBufferRef = useRef<{ chunks: string[]; rate: number; encodedBytes: number }>({ chunks: [], rate: 24000, encodedBytes: 0 });
  const playbackChainRef = useRef<Promise<void>>(Promise.resolve());
  const isPlayingLiveRef = useRef(false);
  const playbackGeneration = useRef(0);
  const connectingRef = useRef(false);
  const permissionInFlight = useRef(false);
  const connectAttempt = useRef(0);
  const skipCurrentReply = useRef(false);
  const lastTurnComplete = useRef(false);
  const connectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const audioWatch = useRef<ReturnType<typeof setInterval> | null>(null);
  const echoGuardUntilRef = useRef(0);

  const { speakingId, speakText, playAudioBytes, stop: stopPlayback } = useVoicePlayer(client, dictationLanguage);
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

  const appendLine = useCallback((role: TranscriptLine["role"], text: string) => {
    const clean = text.trim();
    if (!clean) return;
    setLines(prev => [...prev.slice(-40), { id: String(Date.now()) + "_" + Math.random(), role, text: clean }]);
  }, []);

  const cancelLiveAudio = useCallback(() => {
    playbackGeneration.current += 1;
    pcmBufferRef.current = { chunks: [], rate: 24000, encodedBytes: 0 };
    playbackChainRef.current = Promise.resolve();
    isPlayingLiveRef.current = false;
    setLiveSpeaking(false);
    echoGuardUntilRef.current = 0;
    livePcm?.cancel();
    stopPlayback();
  }, [stopPlayback]);

  const flushLiveAudio = useCallback(() => {
    if (livePcm) {
      livePcm.finish();
      return;
    }
    const { chunks, rate } = pcmBufferRef.current;
    if (chunks.length === 0) return;
    pcmBufferRef.current = { chunks: [], rate: 24000, encodedBytes: 0 };
    const generation = playbackGeneration.current;
    playbackChainRef.current = playbackChainRef.current.then(async () => {
      if (playbackGeneration.current !== generation) return;
      isPlayingLiveRef.current = true;
      try {
        const wavBytes = base64ToBytes(pcm16ChunksToWavBase64(chunks, rate));
        await playAudioBytes(wavBytes, `live_${Date.now()}.wav`, "gemini-live", { keepAudioMode: true });
      } catch {
        if (playbackGeneration.current === generation) appendLine("system", t("Не удалось воспроизвести ответ Gemini Live."));
      } finally {
        if (playbackGeneration.current === generation) {
          isPlayingLiveRef.current = false;
          echoGuardUntilRef.current = Date.now() + 350;
        }
      }
    });
  }, [appendLine, playAudioBytes]);

  const { stream: micStream } = useAudioStream({
    sampleRate: 16000,
    channels: 1,
    encoding: "int16",
    onBuffer: (buf) => {
      const ws = wsRef.current;
      if (
        !ws ||
        ws.readyState !== WebSocket.OPEN ||
        mutedRef.current ||
        localActionOpen.current ||
        isPlayingLiveRef.current ||
        Date.now() < echoGuardUntilRef.current
      ) {
        return;
      }
      const raw = new Int16Array(buf.data);
      const pcm16 = resampleInt16To16k(raw, buf.sampleRate || 16000);
      const b64 = bytesToBase64(new Uint8Array(pcm16.buffer, pcm16.byteOffset, pcm16.byteLength));
      ws.send(JSON.stringify({ type: "audio", data: b64 }));
    },
  });

  useEffect(() => {
    let active = true;
    client.getVoiceLiveStatus()
      .then((status) => { if (active) setLiveConfigured(Boolean(status.configured)); })
      .catch(() => { if (active) setLiveConfigured(null); });
    return () => { active = false; };
  }, [client]);

  const disconnectLive = useCallback(() => {
    connectingRef.current = false;
    permissionInFlight.current = false;
    connectAttempt.current += 1;
    skipCurrentReply.current = false;
    if (connectTimer.current) clearTimeout(connectTimer.current);
    if (audioWatch.current) clearInterval(audioWatch.current);
    connectTimer.current = null;
    audioWatch.current = null;
    const ws = wsRef.current;
    wsRef.current = null;
    userTurn.current.reset();
    transcriptTurn.current += 1;
    setActiveTranscriptTurn(transcriptTurn.current);
    try { micStream.stop(); } catch {}
    try {
      if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "stop" }));
      ws?.close();
    } catch {}
    cancelLiveAudio();
    setLiveStatus("idle");
  }, [micStream, cancelLiveAudio]);

  useEffect(() => {
    const appState = AppState.addEventListener("change", (state) => {
      // Android can briefly report background while showing its microphone permission Activity.
      if (state === "background" && !permissionInFlight.current) disconnectLive();
    });
    return () => {
      appState.remove();
      disconnectLive();
    };
  }, [disconnectLive, dictationLanguage]);

  const reportLiveStartFailure = (message: string) => {
    setLiveLaunchMessage(message);
    appendLine("system", message);
    disconnectLive();
  };

  const startLive = async () => {
    if (liveStatus !== "idle" || connectingRef.current) {
      disconnectLive();
      return;
    }
    connectingRef.current = true;
    const attempt = ++connectAttempt.current;
    setLiveLaunchMessage(null);
    setLiveOpeningLabel(t("Подготовка микрофона…"));
    setLiveStatus("connecting");
    let ws: WebSocket;
    try {
      permissionInFlight.current = true;
      const perm = await requestRecordingPermissionsAsync();
      if (connectAttempt.current !== attempt) return;
      if (!perm.granted) {
        reportLiveStartFailure(t("Gemini Live нужен доступ к микрофону. Разрешите его в настройках Android."));
        return;
      }
      const foreground = await waitForVoiceForeground(AppState, 1600);
      if (connectAttempt.current !== attempt) return;
      permissionInFlight.current = false;
      if (!foreground) {
        reportLiveStartFailure(t("Откройте Jarvis на экране и повторите запуск Gemini Live."));
        return;
      }
      setLiveOpeningLabel(t("Настраиваю звук…"));
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      if (connectAttempt.current !== attempt) return;
      setLiveOpeningLabel(t("Подключаюсь к Gemini Live…"));
      void Promise.resolve().then(() => Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium)).catch(() => {});
      ws = client.openSocket("/ws/voice/live", {
        voice: selectedVoice,
        language: dictationLanguage,
        session_id: sessionId,
        ...(livePcm ? { audio_delivery: "stream" } : {}),
      });
      wsRef.current = ws;
    } catch {
      if (connectAttempt.current !== attempt) return;
      reportLiveStartFailure(t("Не удалось запустить звук или соединение Gemini Live. Повторите попытку."));
      return;
    }
    connectTimer.current = setTimeout(() => {
      if (wsRef.current !== ws) return;
      reportLiveStartFailure(t("Gemini Live не ответил вовремя. Повторите попытку или выберите STT + TTS."));
    }, 15000);
    if (livePcm) audioWatch.current = setInterval(() => {
      const state = livePcm.status();
      if (state < 0) {
        appendLine("system", t("Android не смог воспроизвести звук Gemini Live. Повторите или выберите STT + TTS."));
        disconnectLive();
      } else if (state === 0 && isPlayingLiveRef.current) {
        isPlayingLiveRef.current = false;
        setLiveSpeaking(false);
        echoGuardUntilRef.current = Date.now() + 350;
      }
    }, 70);

    ws.onmessage = async (evt) => {
      if (wsRef.current !== ws) return;
      try {
        const msg = JSON.parse(String(evt.data || "{}")) as VoiceLiveWsEvent;
        // Do not accept mic fragments while a local action is being confirmed.
        if (localActionOpen.current) userTurn.current.reset();
        const finalUserInput = userTurn.current.accept(msg);
        if (msg.type === "ready") {
          if (!connectingRef.current) return;
          setLiveOpeningLabel(t("Запускаю микрофон…"));
          try {
            await micStream.start();
          } catch {
            if (wsRef.current === ws) reportLiveStartFailure(t("Соединение открыто, но Android не запустил микрофон."));
            return;
          }
          if (wsRef.current !== ws) {
            if (!wsRef.current) { try { micStream.stop(); } catch {} }
            return;
          }
          if (connectTimer.current) clearTimeout(connectTimer.current);
          connectTimer.current = null;
          connectingRef.current = false;
          setLiveStatus("connected");
          appendLine("system", t("Gemini Live подключён. Говорите..."));
        } else if (msg.type === "transcript" && typeof msg.text === "string") {
          if (msg.role === "user" || msg.role === "assistant") {
            const role = msg.role, sequence = transcriptTurn.current, delta = msg.text;
            setLines(prev => pushLiveTranscript(prev, sequence, role, delta));
          }
        } else if (msg.type === "tool" && msg.name) {
          if (msg.status === "running") {
            appendLine("tool", `${t("Инструмент:")} ${msg.name}...`);
          }
        } else if (msg.type === "audio" && msg.data) {
          if (skipCurrentReply.current) return;
          lastTurnComplete.current = false;
          const rate = msg.rate || 24000;
          if (livePcm) {
            livePcm.enqueue(msg.data, rate);
            if (!isPlayingLiveRef.current) setLiveSpeaking(true);
            isPlayingLiveRef.current = true;
          } else {
            const pending = pcmBufferRef.current;
            if (pending.encodedBytes + msg.data.length > MAX_FALLBACK_BASE64 ||
                (pending.chunks.length > 0 && rate !== pending.rate)) {
              throw new Error("Invalid PCM stream");
            }
            pending.rate = rate;
            pending.encodedBytes += msg.data.length;
            pending.chunks.push(msg.data);
          }
        } else if (msg.type === "turn_complete") {
          transcriptTurn.current += 1;
          setActiveTranscriptTurn(transcriptTurn.current);
          lastTurnComplete.current = true;
          skipCurrentReply.current = false;
          const local = !localActionOpen.current && Platform.OS === "android" && finalUserInput &&
            classifyLocalVoiceCommand(finalUserInput, true, dictationLanguage, musicProviderRef.current);
          if ((local || (finalUserInput && isLikelyMediaCommand(finalUserInput))) &&
              !localActionOpen.current && !mediaCommandBusy.current && finalUserInput) {
            mediaCommandBusy.current = true;
            void (async () => {
              const result = (local && (local.kind === "phone" || local.kind === "square")) || usesLegacyLocalPreference(musicProviderRef.current, finalUserInput)
                ? null : await dispatchMediaCommand(client, finalUserInput, dictationLanguage);
              if (wsRef.current !== ws) return;
              if (result) {
                cancelLiveAudio();
                appendLine("assistant", [formatMediaResult(result), safeSpotifySearchLink(result.open_url)].filter(Boolean).join("\n"));
              } else if (local) {
                localActionOpen.current = true;
                cancelLiveAudio();
                await applyLocalVoiceCommand(local, finalUserInput, "live");
              } else {
                flushLiveAudio();
              }
            })().catch(() => {
              if (wsRef.current !== ws) return;
              localActionOpen.current = false;
              appendLine("system", t("Не удалось открыть действие. Повтори команду."));
            }).finally(() => { mediaCommandBusy.current = false; });
          } else {
            flushLiveAudio();
          }
        } else if (msg.type === "interrupted") {
          transcriptTurn.current += 1;
          setActiveTranscriptTurn(transcriptTurn.current);
          skipCurrentReply.current = false;
          cancelLiveAudio();
        } else if (msg.type === "end_conversation") {
          flushLiveAudio();
          if (livePcm) {
            const deadline = Date.now() + 4000;
            while (wsRef.current === ws && livePcm.status() === 1 && Date.now() < deadline) {
              await new Promise<void>((r) => setTimeout(r, 75));
            }
          } else {
            await Promise.race([playbackChainRef.current, new Promise<void>((r) => setTimeout(r, 4000))]);
          }
          if (wsRef.current === ws) disconnectLive();
        } else if (msg.type === "error") {
          reportLiveStartFailure(t("Gemini Live вернул ошибку сервера. Повторите попытку или выберите STT + TTS."));
        }
      } catch {
        if (wsRef.current !== ws) return;
        appendLine("system", t("Ошибка звука Gemini Live. Повторите или выберите STT + TTS."));
        disconnectLive();
      }
    };

    ws.onerror = () => {
      if (wsRef.current !== ws) return;
      reportLiveStartFailure(t("Не удалось открыть соединение Gemini Live. Проверьте сеть и повторите попытку."));
    };

    ws.onclose = () => {
      if (wsRef.current !== ws) return;
      reportLiveStartFailure(t("Соединение с Gemini Live закрыто. Нажмите «Начать разговор», чтобы подключиться снова."));
    };
  };

  const closeMediaSearch = useCallback(() => {
    mediaGeneration.current += 1;
    activeMediaQuery.current = null;
    setMediaSheet(null);
  }, []);

  useEffect(() => {
    closeMediaSearch();
    setPhoneDraft(null);
    return () => { mediaGeneration.current += 1; activeMediaQuery.current = null; };
  }, [client, sessionId, activeBrain, mode, closeMediaSearch]);

  const runMediaSearch = async (service: MediaService, query: string, userText?: string) => {
    const requestKey = service + ":" + query;
    if (activeMediaQuery.current === requestKey) return;
    if (service !== "YouTube") {
      mediaGeneration.current += 1;
      activeMediaQuery.current = null;
      if (userText) appendLine("user", userText);
      setMediaSheet({ state: "external", service, query });
      return;
    }
    const generation = ++mediaGeneration.current;
    activeMediaQuery.current = requestKey;
    if (userText) appendLine("user", userText);
    setMediaSheet({ state: "loading", query, service });
    try {
      const items = (await searchYoutube(client, query, activeBrain, sessionId)).map(
        ({ id, title, channel }) => ({ id, title: t(title), subtitle: channel }),
      );
      if (mediaGeneration.current === generation) setMediaSheet({ state: "ready", query, service, items });
    } catch (error) {
      if (mediaGeneration.current === generation) {
        setMediaSheet({
          state: "error", query, service,
          message: error instanceof Error ? t(error.message) : t("Поиск не удался."),
        });
      }
    } finally {
      if (mediaGeneration.current === generation) activeMediaQuery.current = null;
    }
  };

  const mediaSearchLink = mediaSheet && mediaSheet.state !== "open" ? (mediaSheet.service === "YouTube"
    ? youtubeSearchUrl(mediaSheet.query) : musicProviderSearchUrl(mediaSheet.service, mediaSheet.query)) : null;

  const openMediaUrl = async (url: string | null, service: MediaService) => {
    if (!url) return;
    try {
      await Linking.openURL(url);
    } catch {
      Alert.alert(service, t("Не удалось открыть ссылку. Проверь, что на телефоне есть браузер."));
    }
  };

  const applyLocalVoiceCommand = async (command: LocalVoiceCommand, text: string, source: "local" | "live") => {
    if (command.kind === "square") {
      if (source === "local") appendLine("user", text);
      const opened = await openAndroidSquare();
      if (source === "live") localActionOpen.current = false;
      if (!opened) {
        appendLine("system", t("Не удалось открыть Square. Проверьте, что приложение установлено, и повторите."));
      }
    } else if (command.kind === "phone") {
      if (source === "local") appendLine("user", text);
      closeMediaSearch();
      appendLine("system", t("Распознана команда телефона. Действие откроется после выбора."));
      setPhoneDraft(command.command);
    } else if (command.kind === "open") {
      if (source === "local") appendLine("user", text);
      const result = await openLocalMediaHome(command.service, source, (url) => Linking.openURL(url));
      if (result === "show_button") {
        setMediaSheet({ state: "open", query: "", service: command.service });
      } else {
        if (source === "live") localActionOpen.current = false;
        if (result === "failed") {
          Alert.alert(command.service, t("Не удалось открыть ссылку. Проверь, что на телефоне есть браузер."));
        }
      }
    } else {
      await runMediaSearch(command.service, command.query, source === "local" ? text : undefined);
    }
  };

  const dispatchLocalVoiceInput = async (text: string, language = dictationLanguage): Promise<boolean> => {
    const command = classifyLocalVoiceCommand(text, Platform.OS === "android", language, musicProviderRef.current);
    if ((!command || (command.kind !== "phone" && command.kind !== "square")) && isLikelyMediaCommand(text) &&
        !usesLegacyLocalPreference(musicProviderRef.current, text)) {
      if (mediaCommandBusy.current) return true;
      mediaCommandBusy.current = true;
      try {
        const result = await dispatchMediaCommand(client, text, language);
        if (result) {
          appendLine("user", text);
          const message = formatMediaResult(result);
          appendLine("assistant", [message, safeSpotifySearchLink(result.open_url)].filter(Boolean).join("\n"));
          if (mode === "turn" && message) await speakText(message, `media_${Date.now()}`, selectedVoice, language);
          return true;
        }
      } finally { mediaCommandBusy.current = false; }
    }
    if (!command) return false;
    await applyLocalVoiceCommand(command, text, "local");
    return true;
  };

  const handleSendTextToLive = async () => {
    const clean = textInput.trim();
    if (!clean || turnBusy) return;
    if (mode !== "live") {
      setTextInput("");
      await runVoiceTurnText(clean);
    } else if (await dispatchLocalVoiceInput(clean)) {
      setTextInput("");
    } else if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "text", text: clean }));
      appendLine("user", clean);
      setTextInput("");
    }
  };

  const runVoiceTurnText = async (transcript: string, language = dictationLanguage) => {
    setTurnBusy(true);
    try {
      if (mode !== "luna" && await dispatchLocalVoiceInput(transcript, language)) return;
      appendLine("user", transcript);
      const res = await client.voiceTurn({
        transcript,
        language,
        brain: activeBrain,
        session_id: mode === "luna" ? lunaSessionRef.current : sessionId || undefined,
        voice_model: mode === "luna" ? "luna" : undefined,
      });
      if (mode === "luna" && (res.provider !== "codex-cli" || res.model !== "gpt-6-luna")) {
        throw new Error("ChatGPT Luna");
      }
      if (!res.reply.trim()) return;
      appendLine("assistant", res.reply);
      await speakText(res.reply, `turn_${Date.now()}`, selectedVoice, language);
    } catch (e) {
      appendLine("system", `${t("Ошибка")}: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setTurnBusy(false);
    }
  };

  const recordingLanguage = useRef<AppLanguage>(dictationLanguage);

  const toggleTurnRecord = async () => {
    if (turnBusy) return;
    if (!turnRecording) {
      recordingLanguage.current = dictationLanguage;
      const perm = await requestRecordingPermissionsAsync();
      if (!perm.granted) {
        Alert.alert(t("Микрофон"), t("Разрешите доступ к микрофону в настройках."));
        return;
      }
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
      setTurnRecording(true);
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
      return;
    }

    setTurnRecording(false);
    setTurnBusy(true);
    try {
      await recorder.stop();
      await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true }).catch(() => {});
      const uri = recorder.uri;
      if (!uri) throw new Error(t("Аудио не записано"));
      const language = recordingLanguage.current;
      const transcript = await client.transcribeAudioFile(uri, "voice.m4a", "audio/mp4", language);
      const cleanTranscript = typeof transcript === "string" ? transcript.trim() : "";
      if (!cleanTranscript) {
        appendLine("system", t("Речь не распознана, попробуйте ещё раз"));
        setTurnBusy(false);
        return;
      }
      await runVoiceTurnText(cleanTranscript, language);
    } catch (e) {
      appendLine("system", `${t("Ошибка STT")}: ${e instanceof Error ? e.message : String(e)}`);
      setTurnBusy(false);
    }
  };

  const currentVoice = VOICE_CATALOG.find((v) => v.id === selectedVoice) || VOICE_CATALOG[0];

  return (
    <View style={styles.container}>
      {/* Mode & Voice Header */}
      <View style={styles.topPanel}>
        <View style={styles.modeTabs}>
          <Pressable
            disabled={turnBusy || turnRecording}
            onPress={() => {
              disconnectLive();
              setMode("live");
            }}
            style={[styles.modeTab, mode === "live" && styles.modeTabActive]}
          >
            <Text style={[styles.modeTabText, mode === "live" && styles.modeTabTextActive]}>
              Gemini Live
            </Text>
          </Pressable>
          <Pressable
            disabled={turnBusy || turnRecording}
            onPress={() => {
              disconnectLive();
              setMode("turn");
            }}
            style={[styles.modeTab, mode === "turn" && styles.modeTabActive]}
          >
            <Text style={[styles.modeTabText, mode === "turn" && styles.modeTabTextActive]}>
              STT + Edge TTS
            </Text>
          </Pressable>
          <Pressable
            disabled={turnBusy || turnRecording}
            onPress={() => {
              if (mode === "luna") return;
              disconnectLive();
              lunaSessionRef.current = "luna-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
              setMode("luna");
            }}
            style={[styles.modeTab, mode === "luna" && styles.modeTabActive]}
          >
            <Text style={[styles.modeTabText, mode === "luna" && styles.modeTabTextActive]}>
              ChatGPT Luna
            </Text>
          </Pressable>
        </View>

        <Pressable onPress={() => setVoicePickerOpen(true)} style={styles.voiceBtn}>
          <Ionicons name="volume-high-outline" size={16} color={COLORS.amber} />
          <Text numberOfLines={1} style={styles.voiceBtnText}>
            {t("Голос:")} {t(currentVoice.label)}
          </Text>
          <Ionicons name="chevron-down" size={16} color={COLORS.textMuted} />
        </Pressable>
      </View>

      {mode === "live" && liveConfigured === false && (
        <View style={styles.warnBox}>
          <Ionicons name="information-circle-outline" size={18} color={COLORS.amber} />
          <Text style={styles.warnText}>{t("Gemini API ключ не настроен на сервере - переключитесь на вкладку «STT + Edge TTS» выше.")}</Text>
        </View>
      )}

      {mode === "live" && liveLaunchMessage && (
        <View style={styles.warnBox}>
          <Text accessibilityLiveRegion="polite" style={styles.warnText}>{liveLaunchMessage}</Text>
        </View>
      )}

      {/* Orb Control */}
      <View style={styles.orbSection}>
        {mode === "live" ? (
          <>
            <Pressable
              onPress={() => { void startLive(); }}
              accessibilityRole="button"
              accessibilityLabel={liveStatus === "idle" ? t("Начать Gemini Live") : t("Остановить Gemini Live")}
              style={[
                styles.orbButton,
                liveStatus === "connected" && styles.orbLiveActive,
                liveStatus === "connecting" && styles.orbConnecting,
              ]}
            >
              {liveStatus === "connecting" ? (
                <ActivityIndicator size="large" color={COLORS.amber} />
              ) : (
                <Ionicons
                  name={liveStatus === "connected" ? "stop" : "mic"}
                  size={38}
                  color={liveStatus === "connected" ? "#09090b" : COLORS.amber}
                />
              )}
            </Pressable>
            <Pressable accessibilityRole="button" onPress={() => { void startLive(); }} style={styles.liveAction}>
              <Text style={styles.liveActionText}>{liveStatus === "idle" ? t("Начать разговор") : t("Остановить")}</Text>
            </Pressable>
            <Text accessibilityLiveRegion="polite" style={styles.orbLabel}>
              {liveStatus === "idle"
                ? t("Голосовой режим Gemini Live")
                : liveStatus === "connecting"
                ? liveOpeningLabel
                : liveSpeaking || speakingId === "gemini-live"
                ? t("Jarvis отвечает...")
                : muted
                ? t("Микрофон на паузе")
                : t("Слушаю вас в реальном времени...")}
            </Text>
            {liveStatus === "connected" && (liveSpeaking || speakingId === "gemini-live") && (
              <Pressable onPress={() => {
                // Once a turn is already complete, no further PCM from it can arrive.
                if (!lastTurnComplete.current) skipCurrentReply.current = true;
                cancelLiveAudio();
              }} style={styles.muteBtn}>
                <Ionicons name="pause" size={16} color={COLORS.text} />
                <Text style={styles.muteText}>{t("Перебить ответ")}</Text>
              </Pressable>
            )}
            {liveStatus === "connected" && (
              <Pressable onPress={() => setMuted((m) => !m)} style={styles.muteBtn}>
                <Ionicons name={muted ? "mic-off" : "mic"} size={16} color={COLORS.text} />
                <Text style={styles.muteText}>{muted ? t("Включить микрофон") : t("Пауза микрофона")}</Text>
              </Pressable>
            )}
          </>
        ) : (
          <>
            <Pressable
              onPress={toggleTurnRecord}
              disabled={turnBusy}
              style={[
                styles.orbButton,
                turnRecording && styles.orbLiveActive,
              ]}
            >
              {turnBusy ? (
                <ActivityIndicator size="large" color={COLORS.amber} />
              ) : (
                <Ionicons
                  name={turnRecording ? "stop" : "mic"}
                  size={38}
                  color={turnRecording ? "#09090b" : COLORS.amber}
                />
              )}
            </Pressable>
            <Text style={styles.orbLabel}>
              {turnRecording
                ? t("Идёт запись... Нажмите снова для отправки")
                : turnBusy
                ? t("Распознаю и готовлю ответ...")
                : speakingId
                ? t("Озвучиваю ответ... (нажмите микрофон чтобы задать новый)")
                : dictationLanguage === "pl"
                ? "Mów po polsku"
                : dictationLanguage === "en"
                ? "Speak in English"
                : t("Скажи «Позвони Александру» или «Открой YouTube»")}
            </Text>
          </>
        )}
      </View>

      {/* Live Transcripts */}
      <FlatList
        data={lines}
        keyExtractor={(item) => item.id}
        style={styles.transcriptList}
        contentContainerStyle={styles.transcriptContent}
        ListEmptyComponent={
          <Text style={styles.emptyTranscript}>{t("Здесь будет отображаться стенограмма вашего голосового диалога.")}</Text>
        }
        renderItem={({ item }) => (
          <View
            style={[
              styles.lineCard,
              item.role === "user" && styles.lineUser,
              item.role === "tool" && styles.lineTool,
              item.role === "system" && styles.lineSystem,
            ]}
          >
            <Text style={styles.lineRole}>
              {item.role === "user"
                ? t("Вы")
                : item.role === "assistant"
                ? "Jarvis"
                : item.role === "tool"
                ? "MCP"
                : t("Система")}
            </Text>
            {item.role === "assistant" ? (
              <ReplyText
                content={item.text.trim()}
                baseUrl={client.getBaseUrl()}
                language={dictationLanguage}
                style={styles.lineText}
                complete={liveStatus === "idle" || item.id !== `live:${activeTranscriptTurn}:assistant`}
              />
            ) : (
              <Text selectable style={styles.lineText}>{item.text.trim()}</Text>
            )}
          </View>
        )}
      />

      {Platform.OS === "android" && (
        <Text style={styles.buildLabel} accessibilityLabel={t("Версия Jarvis OS") + " " + appConfig.expo.version}>
          Jarvis OS {appConfig.expo.version} · {t("Скажи «Позвони Александру» или «Открой YouTube»")}
        </Text>
      )}

      {/* Quick Text Input inside Voice Session */}
      <View style={styles.textRow}>
        <TextInput
          value={textInput}
          onChangeText={setTextInput}
          onSubmitEditing={handleSendTextToLive}
          placeholder={
            mode === "live"
              ? t("Написать в живую сессию...")
              : t("Спросить голосовой движок текстом...")
          }
          placeholderTextColor={COLORS.textMuted}
          style={styles.textInput}
        />
        <Pressable onPress={handleSendTextToLive} style={styles.sendBtn}>
          <Ionicons name="send" size={18} color="#09090b" />
        </Pressable>
      </View>

      {phoneDraft && <PhoneActionSheet language={dictationLanguage} command={phoneDraft} onClose={() => setPhoneDraft(null)} />}

      <Modal visible={mediaSheet !== null} transparent animationType="slide" onRequestClose={closeMediaSearch}>
        <View style={styles.modalOverlay} accessibilityViewIsModal>
          <View style={styles.modalSheet}>
            <View style={styles.modalHead}>
              {mediaSheet?.service === "Spotify"
                ? <Image source={require("../../assets/spotify-wordmark.png")} style={{ width: 104, height: 38, marginVertical: 5 }}
                    resizeMode="contain" accessibilityLabel="Spotify" />
                : <Text accessibilityRole="header" style={styles.modalTitle}>{mediaSheet?.service}</Text>}
              <Pressable accessibilityRole="button" accessibilityLabel={t("Закрыть результаты")} onPress={closeMediaSearch}>
                <Ionicons name="close" size={22} color={COLORS.text} />
              </Pressable>
            </View>
            <ScrollView contentContainerStyle={styles.voiceList}>
              {mediaSheet?.state === "open" && (
                <Pressable accessibilityRole="button"
                  onPress={() => { const service = mediaSheet.service; closeMediaSearch(); void openMediaUrl(MEDIA_HOME[service], service); }}
                  style={styles.voiceRow}>
                  <Text style={styles.voiceName}>{t("Открыть")} {mediaSheet.service}</Text>
                </Pressable>
              )}
              {mediaSheet?.state === "external" && (
                <>
                  <Text style={styles.voiceHint}>{t("Запрос:")} {mediaSheet.query}</Text>
                  <Text style={styles.voiceHint}>{t("Результаты откроются в выбранном сервисе. Воспроизведение не запускается автоматически.")}</Text>
                </>
              )}
              {mediaSheet?.state === "loading" && <Text style={styles.voiceHint}>{t("Ищу…")}</Text>}
              {mediaSheet?.state === "error" && <Text style={styles.voiceHint}>{mediaSheet.message}</Text>}
              {mediaSheet?.state === "ready" && (
                <>
                  <Text style={styles.voiceHint}>{t("Запрос:")} {mediaSheet.query}</Text>
                  {mediaSheet.items.length === 0 && <Text style={styles.voiceHint}>{t("Ничего не найдено.")}</Text>}
                  {mediaSheet.items.map((item) => (
                    <Pressable key={item.id} accessibilityRole="button"
                      accessibilityLabel={t("Открыть в") + " " + mediaSheet.service + ": " + item.title}
                      onPress={() => {
                        const url = mediaSheet.service === "Spotify" ? spotifyTrackUrl(item.id) : youtubeWatchUrl(item.id);
                        void openMediaUrl(url, mediaSheet.service);
                      }}
                      style={styles.voiceRow}
                    >
                      <View style={{ flex: 1 }}>
                        <Text style={styles.voiceName}>{item.title}</Text>
                        {!!item.subtitle && <Text style={styles.voiceHint}>{item.subtitle}</Text>}
                        <Text style={styles.voiceHint}>{t("Открыть в")} {mediaSheet.service}</Text>
                      </View>
                      <Ionicons name="open-outline" size={18} color={COLORS.text} />
                    </Pressable>
                  ))}
                </>
              )}
              {mediaSheet && mediaSheet.state !== "loading" && mediaSearchLink && (
                <Pressable accessibilityRole="button"
                  onPress={() => { void openMediaUrl(mediaSearchLink, mediaSheet.service); }}
                  style={styles.voiceRow}>
                  <Text style={styles.voiceName}>{t("Открыть поиск в")} {mediaSheet.service}</Text>
                </Pressable>
              )}
            </ScrollView>
          </View>
        </View>
      </Modal>

      {/* 12 Voices Picker Modal */}
      <Modal
        visible={voicePickerOpen}
        transparent
        animationType="slide"
        onRequestClose={() => setVoicePickerOpen(false)}
      >
        <View style={styles.modalOverlay}>
          <View style={styles.modalSheet}>
            <View style={styles.modalHead}>
              <Text style={styles.modalTitle}>{t("Выбор голоса Jarvis (12 голосов)")}</Text>
              <Pressable onPress={() => setVoicePickerOpen(false)}>
                <Ionicons name="close" size={22} color={COLORS.text} />
              </Pressable>
            </View>
            <ScrollView contentContainerStyle={styles.voiceList}>
              {VOICE_CATALOG.map((v) => {
                const active = v.id === selectedVoice;
                return (
                  <Pressable
                    key={v.id}
                    onPress={() => {
                      onSelectVoice(v.id);
                      setVoicePickerOpen(false);
                    }}
                    style={[styles.voiceRow, active && styles.voiceRowActive]}
                  >
                    <View style={{ flex: 1 }}>
                      <Text style={[styles.voiceName, active && { color: COLORS.amber }]}>
                        {t(v.label)}
                      </Text>
                      <Text style={styles.voiceHint}>{t(v.styleHint)}</Text>
                    </View>
                    {active && <Ionicons name="checkmark-circle" size={20} color={COLORS.amber} />}
                  </Pressable>
                );
              })}
            </ScrollView>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: COLORS.bg },
  topPanel: {
    padding: 12,
    gap: 10,
    backgroundColor: COLORS.surface,
    borderBottomWidth: 1,
    borderBottomColor: COLORS.border,
  },
  modeTabs: {
    flexDirection: "row",
    backgroundColor: COLORS.bg,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: COLORS.border,
    padding: 3,
  },
  modeTab: { flex: 1, paddingVertical: 8, alignItems: "center", borderRadius: 8 },
  modeTabActive: { backgroundColor: COLORS.cardAlt },
  modeTabText: { color: COLORS.textSecondary, fontSize: 13, fontWeight: "600" },
  modeTabTextActive: { color: COLORS.text },
  voiceBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 10,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  voiceBtnText: { flex: 1, color: COLORS.text, fontSize: 13, fontWeight: "500" },
  warnBox: {
    margin: 12,
    marginBottom: 0,
    padding: 10,
    borderRadius: 10,
    backgroundColor: COLORS.amberSoft,
    borderWidth: 1,
    borderColor: COLORS.amberBorder,
    flexDirection: "row",
    gap: 8,
    alignItems: "center",
  },
  warnText: { flex: 1, color: COLORS.amber, fontSize: 12 },
  orbSection: { alignItems: "center", paddingVertical: 20, gap: 12 },
  orbButton: {
    width: 96,
    height: 96,
    borderRadius: 48,
    backgroundColor: COLORS.amberSoft,
    borderWidth: 2,
    borderColor: COLORS.amber,
    alignItems: "center",
    justifyContent: "center",
  },
  orbLiveActive: {
    backgroundColor: COLORS.amber,
    borderColor: "#fef3c7",
  },
  orbConnecting: { opacity: 0.7 },
  liveAction: { minHeight: 44, paddingHorizontal: 22, justifyContent: "center", borderRadius: 10, backgroundColor: COLORS.amberSoft, borderWidth: 1, borderColor: COLORS.amber },
  liveActionText: { color: COLORS.amber, fontSize: 15, fontWeight: "700" },
  orbLabel: {
    color: COLORS.textSecondary,
    fontSize: 13,
    textAlign: "center",
    paddingHorizontal: 24,
  },
  muteBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: COLORS.cardAlt,
    borderWidth: 1,
    borderColor: COLORS.borderLight,
  },
  muteText: { color: COLORS.text, fontSize: 12, fontWeight: "600" },
  buildLabel: { color: COLORS.textMuted, textAlign: "center", fontSize: 11, marginHorizontal: 10, marginBottom: 6 },
  transcriptList: { flex: 1 },
  transcriptContent: { padding: 12, gap: 8, paddingBottom: 16 },
  emptyTranscript: {
    color: COLORS.textMuted,
    textAlign: "center",
    marginTop: 20,
    fontSize: 13,
  },
  lineCard: {
    padding: 10,
    borderRadius: 12,
    backgroundColor: COLORS.card,
    borderWidth: 1,
    borderColor: COLORS.border,
    gap: 3,
  },
  lineUser: {
    backgroundColor: COLORS.amberSoft,
    borderColor: COLORS.amberBorder,
  },
  lineTool: {
    backgroundColor: COLORS.skySoft,
    borderColor: "rgba(56, 189, 248, 0.3)",
  },
  lineSystem: {
    backgroundColor: COLORS.surface,
  },
  lineRole: { color: COLORS.textMuted, fontSize: 11, fontWeight: "700" },
  lineText: { color: COLORS.text, fontSize: 14, lineHeight: 19 },
  textRow: {
    flexDirection: "row",
    gap: 8,
    padding: 10,
    borderTopWidth: 1,
    borderTopColor: COLORS.border,
    backgroundColor: COLORS.surface,
  },
  textInput: {
    flex: 1,
    height: 42,
    backgroundColor: COLORS.bg,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: COLORS.border,
    paddingHorizontal: 12,
    color: COLORS.text,
    fontSize: 14,
  },
  sendBtn: {
    width: 42,
    height: 42,
    borderRadius: 12,
    backgroundColor: COLORS.amber,
    alignItems: "center",
    justifyContent: "center",
  },
  modalOverlay: {
    flex: 1,
    justifyContent: "flex-end",
    backgroundColor: "rgba(0,0,0,0.65)",
  },
  modalSheet: {
    maxHeight: "75%",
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
  voiceList: { padding: 12, gap: 8 },
  voiceRow: {
    flexDirection: "row",
    alignItems: "center",
    padding: 12,
    borderRadius: 12,
    backgroundColor: COLORS.bg,
    borderWidth: 1,
    borderColor: COLORS.border,
  },
  voiceRowActive: {
    borderColor: COLORS.amberBorder,
    backgroundColor: COLORS.amberSoft,
  },
  voiceName: { color: COLORS.text, fontSize: 14, fontWeight: "600" },
  voiceHint: { color: COLORS.textSecondary, fontSize: 12, marginTop: 2 },
});
