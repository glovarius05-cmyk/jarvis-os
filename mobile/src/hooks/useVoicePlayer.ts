import { createAudioPlayer, setAudioModeAsync, type AudioPlayer } from "expo-audio";
import { File, Paths } from "expo-file-system";
import * as Speech from "expo-speech";
import { useCallback, useEffect, useRef, useState } from "react";
import type { JarvisApiClient } from "../api/client";
import { SPEECH_LOCALES, type AppLanguage } from "../utils/appLanguage";
import { isFemaleVoice } from "../utils/voiceHelpers";

export function useVoicePlayer(client: JarvisApiClient | null, language: AppLanguage = "ru") {
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const playerRef = useRef<AudioPlayer | null>(null);
  const tempFileRef = useRef<File | null>(null);
  const activeResolveRef = useRef<(() => void) | null>(null);
  const watchdogRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const stop = useCallback(() => {
    if (watchdogRef.current) {
      clearTimeout(watchdogRef.current);
      watchdogRef.current = null;
    }
    try {
      Speech.stop();
    } catch {}
    if (playerRef.current) {
      try {
        playerRef.current.pause();
        playerRef.current.remove();
      } catch {}
      playerRef.current = null;
    }
    if (tempFileRef.current) {
      try {
        if (tempFileRef.current.exists) tempFileRef.current.delete();
      } catch {}
      tempFileRef.current = null;
    }
    if (activeResolveRef.current) {
      const res = activeResolveRef.current;
      activeResolveRef.current = null;
      res();
    }
    setSpeakingId(null);
  }, []);

  useEffect(() => stop, [stop]);

  const playAudioBytes = useCallback(
    async (
      bytes: Uint8Array,
      filename: string,
      itemId: string,
      opts?: { keepAudioMode?: boolean; timeoutMs?: number }
    ): Promise<void> => {
      stop();
      setSpeakingId(itemId);
      if (!opts?.keepAudioMode) {
        try {
          await setAudioModeAsync({
            playsInSilentMode: true,
            allowsRecording: false,
          });
        } catch {}
      }

      const file = new File(Paths.cache, filename);
      if (file.exists) file.delete();
      file.create();
      await file.write(bytes);
      tempFileRef.current = file;

      const player = createAudioPlayer(file.uri);
      playerRef.current = player;

      await new Promise<void>((resolve) => {
        let settled = false;
        let sub: { remove: () => void } | null = null;
        const finish = () => {
          if (settled) return;
          settled = true;
          if (watchdogRef.current) {
            clearTimeout(watchdogRef.current);
            watchdogRef.current = null;
          }
          try {
            sub?.remove();
          } catch {}
          if (activeResolveRef.current === finish) {
            activeResolveRef.current = null;
          }
          if (playerRef.current === player) {
            try {
              player.pause();
              player.remove();
            } catch {}
            playerRef.current = null;
            if (tempFileRef.current) {
              try {
                if (tempFileRef.current.exists) tempFileRef.current.delete();
              } catch {}
              tempFileRef.current = null;
            }
            setSpeakingId(null);
          }
          resolve();
        };

        activeResolveRef.current = finish;
        const maxWait = opts?.timeoutMs ?? Math.max(15000, Math.min(180000, Math.round(bytes.length / 4) + 5000));
        watchdogRef.current = setTimeout(finish, maxWait);

        sub = player.addListener("playbackStatusUpdate", (st) => {
          if (st.didJustFinish || st.error) {
            finish();
          }
        });
        player.play();
      });
    },
    [stop]
  );

  const speakText = useCallback(
    async (text: string, itemId: string, voiceId?: string, replyLanguage = language): Promise<void> => {
      if (!client || !text.trim()) return;
      if (speakingId === itemId) {
        stop();
        return;
      }

      setSpeakingId(itemId);
      try {
        const res = await client.synthesizeTtsBytes(text, voiceId, replyLanguage);
        if (res.bytes && res.bytes.length > 0) {
          await playAudioBytes(res.bytes, `tts_${Date.now()}.mp3`, itemId);
          return;
        }
        const spoken = res.spoken_text || text;
        const female = isFemaleVoice(voiceId || "");
        await new Promise<void>((resolve) => {
          Speech.speak(spoken, {
            language: SPEECH_LOCALES[replyLanguage],
            pitch: female ? 1.1 : 0.94,
            rate: 1.0,
            onDone: () => {
              setSpeakingId(null);
              resolve();
            },
            onStopped: () => {
              setSpeakingId(null);
              resolve();
            },
            onError: () => {
              setSpeakingId(null);
              resolve();
            },
          });
        });
      } catch {
        setSpeakingId(null);
      }
    },
    [client, playAudioBytes, speakingId, stop, language]
  );

  return { speakingId, speakText, playAudioBytes, stop };
}
