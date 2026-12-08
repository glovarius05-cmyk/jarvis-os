type ForegroundSource = {
  currentState?: string | null;
  addEventListener(type: "change", listener: (state: string) => void): { remove(): void };
};

/** A granted Android permission can resolve just before its Activity returns focus. */
export async function waitForVoiceForeground(source: ForegroundSource, timeoutMs: number): Promise<boolean> {
  if (source.currentState === "active" || source.currentState == null) return true;
  return new Promise((resolve) => {
    let finished = false;
    let subscription: { remove(): void } | undefined;
    const finish = (ok: boolean) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      subscription?.remove();
      resolve(ok);
    };
    const timer = setTimeout(() => finish(source.currentState === "active"), timeoutMs);
    subscription = source.addEventListener("change", (state) => { if (state === "active") finish(true); });
    if (finished) subscription.remove();
    if (source.currentState === "active") finish(true);
  });
}

type VoiceRecorder = {
  prepareToRecordAsync(): Promise<void>;
  record(): void;
  stop(): Promise<void>;
};

type VoiceRecorderStartup = {
  requestPermission(): Promise<{ granted: boolean }>;
  waitForForeground(): Promise<boolean>;
  setRecordingMode(enabled: boolean): Promise<void>;
  recorder: VoiceRecorder;
};

/** Starts the chat microphone only after the app is ready to record. */
export async function startVoiceRecorder({
  requestPermission, waitForForeground, setRecordingMode, recorder,
}: VoiceRecorderStartup): Promise<"started" | "permission_denied" | "not_foreground"> {
  if (!(await requestPermission()).granted) return "permission_denied";
  if (!(await waitForForeground())) return "not_foreground";
  let prepared = false;
  try {
    await setRecordingMode(true);
    await recorder.prepareToRecordAsync();
    prepared = true;
    recorder.record();
    return "started";
  } catch (error) {
    // Android leaves the native recorder prepared if MediaRecorder.start() throws.
    // Release it before the next tap so that a transient failure is recoverable.
    if (prepared) await Promise.resolve().then(() => recorder.stop()).catch(() => {});
    await Promise.resolve().then(() => setRecordingMode(false)).catch(() => {});
    throw error;
  }
}

export function createVoicePressGate() {
  let busy = false;
  return async (action: () => Promise<void>): Promise<void> => {
    if (busy) return;
    busy = true;
    try {
      await action();
    } finally {
      busy = false;
    }
  };
}
