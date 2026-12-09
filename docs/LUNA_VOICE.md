# ChatGPT Luna voice in Jarvis

On the web, press **ChatGPT Luna** next to the voice controls. On Android, open **Voice** and choose **ChatGPT Luna**. Gemini Live and ordinary STT + TTS remain separate. Luna takes turns, rather than streaming audio like Gemini Live.

This mode reuses the server's speech recognition and the client's existing speech playback. The server sends only the transcript and a bounded history of this voice conversation to the signed-in Codex CLI (`gpt-6-luna`). It does not use the current text chat history, attachments, Second Brain, MCP, or automatic actions. If Codex is unavailable, this mode reports an error rather than switching models. The existing default and auxiliary models are unchanged.

The backend requires an existing working ChatGPT login for the Jarvis service's Codex CLI. Test with a short ordinary spoken greeting. Verify that the interface shows **ChatGPT Luna**, the spoken answer follows the selected language, and the regular modes still work.
