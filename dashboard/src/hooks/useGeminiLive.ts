import { useCallback, useEffect, useRef, useState } from "react";
import { createLiveUserTurn } from "../liveUserTurn";
import { safeSpotifySearchLink } from "./mediaCommands";
import { getSavedVoice } from "../voiceCatalog";

export type GeminiLiveState = "off" | "connecting" | "listening" | "speaking";

interface UseGeminiLiveOptions {
  onTranscript?: () => void;
  onUserTurn?: (text: string) => boolean;
}

function downsampleTo16kPcm16(input: Float32Array, inputRate: number): ArrayBuffer {
  const targetRate = 16000;
  if (inputRate === targetRate) {
    const out = new Int16Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const s = Math.max(-1, Math.min(1, input[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out.buffer;
  }
  const ratio = inputRate / targetRate;
  const newLength = Math.max(1, Math.round(input.length / ratio));
  const out = new Int16Array(newLength);
  for (let i = 0; i < newLength; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j++) {
      sum += input[j];
      count++;
    }
    const sample = count > 0 ? sum / count : input[start] ?? 0;
    const clamped = Math.max(-1, Math.min(1, sample));
    out[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
  }
  return out.buffer;
}

function arrayBufferToBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) {
    bin += String.fromCharCode(bytes[i]);
  }
  return btoa(bin);
}

function base64ToInt16(b64: string): Int16Array {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new Int16Array(bytes.buffer);
}

export function useGeminiLive({ onTranscript, onUserTurn }: UseGeminiLiveOptions = {}) {
  const onUserTurnRef = useRef(onUserTurn);
  onUserTurnRef.current = onUserTurn;
  const [configured, setConfigured] = useState<boolean>(false);
  const [liveState, setLiveState] = useState<GeminiLiveState>("off");
  const [liveError, setLiveError] = useState<string>("");
  const [toolsEnabled, setToolsEnabled] = useState<boolean>(true);
  const [officeDownload, setOfficeDownload] = useState("");
  const [spotifySearch, setSpotifySearch] = useState<string | null>(null);
  const [radioCatalog, setRadioCatalog] = useState<{stations: string[]; total: number} | null>(null);
  const [lastToolAction, setLastToolAction] = useState<string>("");

  const wsRef = useRef<WebSocket | null>(null);
  const attemptRef = useRef(0);
  const captureCtxRef = useRef<AudioContext | null>(null);
  const playCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const procRef = useRef<ScriptProcessorNode | null>(null);
  const sourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const nextPlayTimeRef = useRef<number>(0);

  useEffect(() => {
    let active = true;
    fetch("/api/voice/live/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (active && data && typeof data.configured === "boolean") {
          setConfigured(data.configured);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const clearAudioQueue = useCallback(() => {
    for (const src of sourcesRef.current) {
      try {
        src.stop();
      } catch {}
    }
    sourcesRef.current.clear();
    if (playCtxRef.current) {
      nextPlayTimeRef.current = playCtxRef.current.currentTime;
    } else {
      nextPlayTimeRef.current = 0;
    }
  }, []);

  const stopLive = useCallback(() => {
    attemptRef.current += 1;
    clearAudioQueue();
    if (procRef.current) {
      try {
        procRef.current.disconnect();
      } catch {}
      procRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (captureCtxRef.current) {
      void captureCtxRef.current.close().catch(() => {});
      captureCtxRef.current = null;
    }
    if (playCtxRef.current) {
      void playCtxRef.current.close().catch(() => {});
      playCtxRef.current = null;
    }
    if (wsRef.current) {
      try {
        if (wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({ type: "stop" }));
        }
        wsRef.current.close();
      } catch {}
      wsRef.current = null;
    }
    setLiveState("off");
  }, [clearAudioQueue]);

  useEffect(() => {
    return () => {
      stopLive();
    };
  }, [stopLive]);

  const schedulePcmPlayback = useCallback((b64: string, sampleRate: number) => {
    const ctx = playCtxRef.current;
    if (!ctx) return;
    if (ctx.state === "suspended") {
      void ctx.resume();
    }
    const pcm = base64ToInt16(b64);
    const floats = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) {
      floats[i] = pcm[i] / 32768;
    }
    const buffer = ctx.createBuffer(1, floats.length, sampleRate);
    buffer.copyToChannel(floats, 0);

    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);

    const now = ctx.currentTime;
    const startAt = Math.max(now + 0.02, nextPlayTimeRef.current);
    nextPlayTimeRef.current = startAt + buffer.duration;

    sourcesRef.current.add(src);
    setLiveState("speaking");
    src.onended = () => {
      sourcesRef.current.delete(src);
      if (sourcesRef.current.size === 0 && wsRef.current?.readyState === WebSocket.OPEN) {
        setLiveState("listening");
      }
    };
    src.start(startAt);
  }, []);

  const startLive = useCallback(
    async (sessionId?: string | Promise<string>, voice?: string, mode?: string, language?: "ru" | "en" | "pl") => {
      // Observe early session failures even if microphone permission is still pending.
      if (sessionId instanceof Promise) void sessionId.catch(() => {});
      stopLive();
      const attempt = attemptRef.current;
      setLiveError("");
      setLiveState("connecting");

      try {
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        const captureCtx = new AudioCtx();
        captureCtxRef.current = captureCtx;
        const playCtx = new AudioCtx();
        playCtxRef.current = playCtx;
        // Request audio activation while the Start button's gesture is still active.
        // Avoid waiting for network/mic permissions before resuming Safari audio.
        void captureCtx.resume().catch(() => {});
        void playCtx.resume().catch(() => {});
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
            channelCount: 1,
          },
        });
        if (attempt !== attemptRef.current) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        streamRef.current = stream;
        const sid = await sessionId;
        if (attempt !== attemptRef.current) return;
        nextPlayTimeRef.current = playCtx.currentTime;

        const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
        const params = new URLSearchParams();
        if (sid) params.set("session_id", sid);
        if (language) params.set("language", language);
        const chosenVoice = (voice || getSavedVoice()).trim();
        if (chosenVoice) params.set("voice", chosenVoice);
        if (mode) params.set("mode", mode);
        const qs = params.toString() ? `?${params.toString()}` : "";
        const ws = new WebSocket(`${proto}//${window.location.host}/ws/voice/live${qs}`);
        wsRef.current = ws;
        const userTurn = createLiveUserTurn();
        let pendingSpotifySearch: string | null = null;

        ws.onmessage = (ev) => {
          if (wsRef.current !== ws) return;
          try {
            const msg = JSON.parse(ev.data as string);
            const finalSpeech = userTurn.accept(msg);
            if (msg.type === "ready") {
              setToolsEnabled(msg.tools_enabled !== false);
              setLastToolAction("");
              setOfficeDownload("");
              setSpotifySearch(null);
              setRadioCatalog(null);
              setLiveState("listening");
              // Start microphone streaming once Gemini setup is complete
              const source = captureCtx.createMediaStreamSource(stream);
              const proc = captureCtx.createScriptProcessor(4096, 1, 1);
              procRef.current = proc;
              proc.onaudioprocess = (audioEv) => {
                if (ws.readyState !== WebSocket.OPEN) return;
                const input = audioEv.inputBuffer.getChannelData(0);
                const pcm16 = downsampleTo16kPcm16(input, captureCtx.sampleRate);
                ws.send(
                  JSON.stringify({
                    type: "audio",
                    data: arrayBufferToBase64(pcm16),
                  })
                );
              };
              source.connect(proc);
              proc.connect(captureCtx.destination);
            } else if (msg.type === "spotify_search_link") {
              const link = safeSpotifySearchLink(msg.open_url);
              if (link) pendingSpotifySearch = link;
            } else if (msg.type === "tool") {
              if (msg.status === "running") {
                setLastToolAction(`Выполняю ${msg.name}...`);
              } else if (msg.status === "done") {
                if (msg.name === "mcp__libreoffice__write_text_document" && typeof msg.download_url === "string" && msg.download_url.startsWith("/api/brain/raw?path=attachments%2Foffice-exports%2F")) {
                  setOfficeDownload(msg.download_url);
                }
                if (msg.name === "mcp__music_assistant__radio_list") {
                  const catalog = msg.radio_catalog;
                  setRadioCatalog(catalog && Array.isArray(catalog.stations)
                    ? {stations: catalog.stations.filter((name: unknown): name is string => typeof name === "string"), total: Number(catalog.total) || 0}
                    : null);
                }
                setLastToolAction(`${msg.name}: ${msg.result || "готово"}`);
              }
            } else if (msg.type === "audio" && msg.data) {
              schedulePcmPlayback(msg.data, Number(msg.rate) || 24000);
            } else if (msg.type === "interrupted") {
              pendingSpotifySearch = null;
              clearAudioQueue();
              setLiveState("listening");
            } else if (msg.type === "turn_complete") {
              const handledOnMac = finalSpeech ? onUserTurnRef.current?.(finalSpeech) : false;
              // Gemini can emit a web-search tool result before finishing the user's
              // transcript. A verified local route wins over that speculative link.
              setSpotifySearch(handledOnMac ? null : pendingSpotifySearch);
              pendingSpotifySearch = null;
              onTranscript?.();
            } else if (msg.type === "end_conversation") {
              onTranscript?.();
              stopLive();
            } else if (msg.type === "error") {
              setLiveError(String(msg.message || "Gemini Live error"));
              stopLive();
            }
          } catch {}
        };

        ws.onerror = () => {
          if (wsRef.current !== ws) return;
          setLiveError("Ошибка WebSocket-соединения с Gemini Live.");
          stopLive();
        };

        ws.onclose = () => {
          if (wsRef.current === ws) {
            stopLive();
          }
        };
      } catch (err) {
        if (attempt !== attemptRef.current) return;
        setLiveError(err instanceof Error ? err.message : "Нет доступа к микрофону");
        stopLive();
      }
    },
    [clearAudioQueue, onTranscript, schedulePcmPlayback, stopLive]
  );

  return {
    configured,
    liveState,
    liveError,
    clearLiveError: () => setLiveError(""),
    toolsEnabled,
    lastToolAction,
    officeDownload,
    spotifySearch,
    radioCatalog,
    startLive,
    stopLive,
  };
}
