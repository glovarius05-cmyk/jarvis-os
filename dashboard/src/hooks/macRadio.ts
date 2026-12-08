export const MAC_RADIO_URL = "http://127.0.0.1:8095/";
export const MAC_RADIO_DEFAULT = "KEXP";

const openRadio = /^(?:открой(?: мне)? радио(?: на маке)?|open (?:the )?radio|otwórz radio)$/iu;
const compoundRadio = /^(?:открой(?: мне)? (?:плеер )?(?:music assistant|мьюзик ассистент|музик ассистент|музыкальный ассистент),? и (?:включи|запусти)(?: мне)? радио|open (?:the )?music assistant(?: player)?,? and play (?:the )?radio|otwórz (?:odtwarzacz )?music assistant i włącz radio)$/iu;

export function parseMacRadio(input: string): "open" | "play" | null {
  if (!input || input.length > 170 || /[\r\n;\p{Cc}]/u.test(input)) return null;
  const phrase = input.trim().replace(/^(?:джарвис|jarvis)[,\s]+/iu, "")
    .replace(/[.!?]+$/u, "").replace(/\s+/gu, " ").trim();
  if (compoundRadio.test(phrase)) return "play";
  return openRadio.test(phrase) ? "open" : null;
}

export function isMacRadioClient(platform: string, touchPoints: number): boolean {
  // iPadOS can identify itself as MacIntel; do not send commands to someone's Mac from iPad.
  return /^mac/i.test(platform) && touchPoints < 2;
}

export function openMacRadio(browser: Pick<Window, "open">, current: Window | null): Window | null {
  if (current && !current.closed) {
    current.focus();
    return current;
  }
  const tab = browser.open("about:blank", "_blank");
  if (!tab) return null;
  try {
    tab.opener = null;
    tab.location.replace(MAC_RADIO_URL);
    return tab;
  } catch {
    tab.close();
    return null;
  }
}

type RadioDevice = { id?: unknown; platform?: unknown };
export async function playMacRadio(
  devices: (signal: AbortSignal) => Promise<RadioDevice[]>,
  play: (id: string, signal: AbortSignal) => Promise<boolean>,
  signal: AbortSignal,
  pause: (ms: number) => Promise<void>,
): Promise<"accepted" | "offline" | "ambiguous" | "unconfirmed"> {
  for (let attempt = 0; attempt < 12 && !signal.aborted; attempt++) {
    const eligible = (await devices(signal)).filter((d) => d?.platform === "mac" && typeof d.id === "string" && d.id.length > 0);
    if (signal.aborted) return "offline";
    if (eligible.length > 1) return "ambiguous";
    if (eligible.length === 1) {
      // Never retry a write if the server might have accepted it.
      return await play(eligible[0].id as string, signal) ? "accepted" : "unconfirmed";
    }
    if (attempt < 11) await pause(900);
  }
  return "offline";
}
