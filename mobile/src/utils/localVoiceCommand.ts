import { parsePhoneCommand, type PhoneCommandResult } from "./androidPhoneCommand";
import { mobileVoiceInput } from "./mobileVoiceInput";
import { parseSpotifyCommand } from "./spotifySearch";
import { isOpenYoutubeCommand, parseYoutubeCommand } from "./youtubeSearch";

export type MediaService = "YouTube" | "Spotify";
export const MEDIA_HOME: Record<MediaService, string> = {
  YouTube: "https://www.youtube.com/",
  Spotify: "https://open.spotify.com/",
};
export type LocalVoiceCommand =
  | { kind: "phone"; command: NonNullable<PhoneCommandResult> }
  | { kind: "open"; service: MediaService }
  | { kind: "search"; service: MediaService; query: string };

export function classifyLocalVoiceCommand(text: string, isAndroid: boolean): LocalVoiceCommand | null {
  const input = mobileVoiceInput(text);
  if (!input || /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(input)) return null;
  const phone = isAndroid ? parsePhoneCommand(input) : null;
  if (phone) return { kind: "phone", command: phone };
  if (isOpenYoutubeCommand(input)) return { kind: "open", service: "YouTube" };
  if (/^(?:открой|запусти|покажи)\s+(?:приложение\s+)?(?:spotify|спотифай|спотифи)$/iu.test(input)) {
    return { kind: "open", service: "Spotify" };
  }
  const spotify = parseSpotifyCommand(input);
  if (spotify !== null) return { kind: "search", service: "Spotify", query: spotify };
  const youtube = parseYoutubeCommand(input);
  return youtube !== null ? { kind: "search", service: "YouTube", query: youtube } : null;
}
