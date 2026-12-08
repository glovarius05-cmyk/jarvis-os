# Media in Jarvis OS (direct host)

* Open **Integrations → Media**. Defaults are saved on the Jarvis server and are shared by clients using that server. A default points to a concrete provider device; a changed device ID requires selection again.
* Spotify: configure the app's Client ID and the exact redirect shown in the card. The trusted redirect comes from `JARVIS_SPOTIFY_REDIRECT_URI`, not request headers. Connect or reconnect for the new `user-read-playback-state` permission; existing OAuth tokens are not erased by the upgrade. Pick a listed non-restricted Connect device. Play, pause, skip, transfer, and volume are manual controls. A compatible Android client or Spotifast with Soloist on Mac is usable only if Spotify exposes it as a controllable Connect device. Jarvis does not install a second player server or assume devices are visible. Audio still plays in the selected Spotify client.
* Spotify voice: Spotify's developer policy prohibits third-party voice controllers. Spoken search offers an official Spotify link, not autoplay, and does not send Spotify catalog data to an AI model. The manual controls and track search remain inside Media.
* Music Assistant: use the existing private MCP connector and its existing HTTPS/SSH access, not another server or a new public port. Add, authorize, or remove YouTube Music and Apple Music from Music Assistant itself. Jarvis does not collect another copy of those providers' credentials. A card is connected only when the actual provider reports it. Search is scoped to the selected real provider, not the YouTube Data API.
* MA voice examples: “Включи Get Lucky через Apple Music на Mac”, “Play Get Lucky via YouTube Music on Android”, “Odtwórz Get Lucky w Apple Music na Macu”. The named player must be visible and unique. Add the artist when there is more than one matching track. Set an exact default player when discovery cannot map the platform name. Only actual provider responses are reported; a command being accepted is not proof of audible playback.
* Radio remains on the existing Music Assistant route. A list can be browsed and a station chosen without exposing public ports.

### Open and play radio from Jarvis on Mac

Say “Открой плеер Music Assistant и включи радио” in web dictation, STT + TTS,
or Gemini Live. Jarvis opens the local Music Assistant tab, waits for an
unambiguous Mac player, and requests KEXP once. “Открой радио” only opens
the player; “Включи радио” still lists saved stations.
If the browser blocks opening a tab from dictation, the chat offers a
clickable action that opens the tab and continues the original command.
Enable pop-ups only for your trusted Jarvis dashboard if you want hands-free
opening. The existing private SSH tunnel must still be active.

### Search in the installed Spotifast app on Mac

Say “Найди Get Lucky группы Daft Punk в Спотифасте”. Jarvis passes a
Spotify search URI to the Mac. If the browser asks, choose **Open Spotifast.app**.
If it blocks opening from voice, **Open in Spotifast** is available as a clickable
fallback. The app executes its own search; Jarvis does not start playback.
Requests naming Spotify rather than Spotifast still use web search.
No Music Assistant or new OAuth connection is needed.
