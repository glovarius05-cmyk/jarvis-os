import { useUiLabels } from "../i18n/ui";
import { AlertCircle, CheckCircle2, Mic, MicOff, Square } from "lucide-react";

export type VoiceCoreState =
  | "idle"
  | "listening"
  | "thinking"
  | "speaking"
  | "completed"
  | "error";

export interface JarvisCoreProps {
  state: VoiceCoreState;
  amplitude?: number;
  errorMessage?: string;
  micActive?: boolean;
  onToggleMic?: () => void;
  onStop?: () => void;
  size?: number;
}

const STATE_LABEL: Record<VoiceCoreState, string> = {
  idle: "Ready",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  completed: "Completed",
  error: "Error",
};

export function JarvisCore({
  state,
  amplitude = 0,
  errorMessage,
  micActive = false,
  onToggleMic,
  onStop,
  size = 128,
}: JarvisCoreProps) {
  const ui = useUiLabels();
  const clampedAmp = Math.max(0, Math.min(1, amplitude));
  const speakingScale = state === "speaking" ? 1 + clampedAmp * 0.16 : 1;

  const ringColor =
    state === "error"
      ? "border-j-danger"
      : state === "completed"
        ? "border-j-success"
        : "border-j-brand";

  const animClass =
    state === "listening"
      ? "animate-pulse motion-reduce:animate-none"
      : state === "thinking"
        ? "animate-spin [animation-duration:3s] motion-reduce:animate-none"
        : "";

  return (
    <div className="flex flex-col items-center gap-4" role="status" aria-live="polite">
      <div
        className="relative flex items-center justify-center"
        style={{ width: size, height: size }}
      >
        <div
          className={`absolute inset-0 rounded-full border-2 ${ringColor} ${animClass} transition-transform duration-[var(--j-fast)]`}
          style={{ transform: `scale(${speakingScale})` }}
          aria-hidden="true"
        />
        <div
          className={`flex items-center justify-center rounded-full bg-j-surface border border-j-border`}
          style={{ width: size * 0.68, height: size * 0.68 }}
        >
          {state === "error" ? (
            <AlertCircle className="w-7 h-7 text-j-danger" aria-hidden="true" />
          ) : state === "completed" ? (
            <CheckCircle2 className="w-7 h-7 text-j-success" aria-hidden="true" />
          ) : (
            <span
              className={`h-3.5 w-3.5 rounded-full ${
                state === "idle" ? "bg-j-brand/60" : "bg-j-accent"
              }`}
              aria-hidden="true"
            />
          )}
        </div>
      </div>

      <div className="text-center">
        <p className="text-sm font-medium text-j-text">{ui(STATE_LABEL[state])}</p>
        {state === "error" && errorMessage && (
          <p className="mt-1 text-xs text-j-danger max-w-xs">{errorMessage}</p>
        )}
      </div>

      {(onToggleMic || onStop) && (
        <div className="flex items-center gap-2">
          {onToggleMic && (
            <button
              type="button"
              onClick={onToggleMic}
              aria-label={micActive ? "Mute microphone" : "Enable microphone"}
              className={`inline-flex items-center gap-1.5 min-h-[40px] px-4 rounded-[var(--j-radius-md)] border text-sm font-medium cursor-pointer focus-visible:outline-2 focus-visible:outline-j-focus ${
                micActive
                  ? "bg-j-brand text-j-on-brand border-transparent"
                  : "bg-j-elevated text-j-text border-j-border hover:bg-j-card"
              }`}
            >
              {micActive ? <Mic className="w-4 h-4" aria-hidden="true" /> : <MicOff className="w-4 h-4" aria-hidden="true" />}
              <span>{micActive ? "Mic On" : "Mic Off"}</span>
            </button>
          )}
          {onStop && (
            <button
              type="button"
              onClick={onStop}
              aria-label={ui("Stop voice session")}
              className="inline-flex items-center gap-1.5 min-h-[40px] px-4 rounded-[var(--j-radius-md)] border border-j-danger/40 bg-j-danger/15 text-j-danger text-sm font-medium cursor-pointer focus-visible:outline-2 focus-visible:outline-j-focus"
            >
              <Square className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{ui("Stop")}</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
