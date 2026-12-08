type ConnectionState = { connected: boolean; configured: boolean };

export function connectionBadge(status: ConnectionState | undefined, loading: boolean) {
  if (!status) return loading ? "loading" : "unknown";
  if (status.connected) return "connected";
  return status.configured ? "notConnected" : "needsSetup";
}

export function musicAssistantUrl(value: unknown, origin: string): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    if (url.username || url.password || url.hash) return null;
    if (url.origin === origin || url.origin === "http://127.0.0.1:8095") return url.href;
  } catch { /* Keep the MCP settings path available. */ }
  return null;
}

export function playbackTrack(service: string, id: string): string {
  return service === "spotify" && /^[A-Za-z0-9]{22}$/.test(id) ? `spotify:track:${id}` : id;
}
