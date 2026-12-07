const MAX_TURN_CHARS = 600;

type LiveEvent = { type: string; role?: string; text?: string };

/** Only completed microphone transcripts can supply a local voice command. */
export function createLiveUserTurn() {
  let buffer = "";
  let overflow = false;
  function reset() { buffer = ""; overflow = false; }
  function accept(event: LiveEvent): string | null {
    switch (event.type) {
      case "interrupted":
      case "end_conversation":
      case "error":
        reset();
        return null;
      case "turn_complete": {
        const text = overflow ? "" : buffer.trim();
        reset();
        return text || null;
      }
      case "transcript":
        if (event.role !== "user" || typeof event.text !== "string" || overflow) return null;
        if (buffer.length + event.text.length > MAX_TURN_CHARS) {
          buffer = "";
          overflow = true;
        } else {
          // The server passes exact Gemini transcription fragments, including spaces.
          buffer += event.text;
        }
        return null;
      default:
        return null;
    }
  }
  return { accept, reset };
}
