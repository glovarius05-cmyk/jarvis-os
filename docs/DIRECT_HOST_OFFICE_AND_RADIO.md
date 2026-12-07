# Direct-host Office and radio connectors

These connectors do not require Compose. No credentials or running service state
belong in Git.

## LibreOffice uploads and Writer MCP

- Install LibreOffice Writer, Calc, Impress, Draw and poppler-utils on the Linux
  worker host. Install the reviewed scripts from deploy/connectors/libreoffice
  root-owned under /opt/jarvis-libreoffice. The worker must be readable by the
  dedicated system account jarvis-office. Keep its profile and conversion files
  temporary; do not mount the vault into the upload extraction worker.
- The upload worker runs without external network access. It does not edit the
  original. It extracts text, not formatting; image-only PDFs need separate OCR.
  Both upload endpoints use it. Plain text still works on developer hosts that
  have not installed the optional worker.
- For document creation, configure the MCP connection id libreoffice, stdio
  command /opt/jarvis-libreoffice/launch, no args or env. The supplied launcher is
  an example from the direct-host deployment. Set its single output bind mount
  to the intended private vault's Brain Default/attachments/office-exports,
  owned and writable by jarvis-office. The built-in voice download link assumes
  that brain and directory. Preserve the narrow filesystem, resource and network
  limits and the existing Jarvis authentication on the download endpoint.
- The reference launchers use systemd-run with a dedicated unprivileged worker.
  The hardened default Jarvis systemd unit does not grant permission to launch
  arbitrary transient units. On such installations, supply a separately
  reviewed, narrowly authorised operator-managed launcher/service before
  enabling Office. Do not run a new Jarvis deployment as root, or relax the
  default service security just to enable these tools.

## Music Assistant

Keep the Music Assistant API bound to loopback; do not expose the service or
player ports to the Internet. For the existing loopback deployment, install
deploy/connectors/music-assistant/mcp.py as a root-owned file in
/opt/jarvis-music-assistant. Configure MCP id music_assistant, stdio command
/usr/bin/python3 with the script path as its sole argument and no extra env.
Provide the Music Assistant token in /etc/jarvis/music-assistant.token, readable
only by the runtime account that needs it. Pair the browser player before
issuing commands such as “Play radio KEXP on Mac” and “Pause radio on Mac.”
“Play radio” alone lists up to 30 saved stations without playing anything;
a named request can also look up stations that are not saved.
Jarvis looks up the station by name, first in the Music Assistant library and
then in its search results from Radio Browser, when that provider is enabled.
An ambiguous name asks for clarification. Playback requires an explicit
device and never switches to an unrelated player if that device is offline.
When updating an existing installation, update the installed stdio script
and the Jarvis backend together; the play command now takes a station name.

For Spotify OAuth, set JARVIS_SPOTIFY_REDIRECT_URI to the exact registered
callback URL ending in /api/integrations/oauth/callback/spotify. A client-supplied
URL must match; the application does not infer a production callback from a
request header.
