# Private local text chat

The web chat's **VPS only** dialog is a single isolated text request. Jarvis
does not save it to chat history, run integrations, use voice or attachments,
or switch to a cloud model. Keep private text out of the ordinary chat.
Closing the dialog clears its draft and result. There is no ongoing private
conversation or Android implementation yet.

The authenticated `POST /api/chat/private` endpoint ships off by default.
Before setting `JARVIS_PRIVATE_CHAT_ENABLED=1` for the Jarvis service:

1. Confirm Ollama binds to VPS loopback `127.0.0.1:11434`, serves the installed
   `deepseek-r1:1.5b`, and is not backed by a proxy or remote service.
2. Set `OLLAMA_NO_CLOUD=1` for the Ollama service, restart it in a maintenance
   window, and check the startup log for `Ollama cloud disabled: true`.
   Deny external egress for the Ollama service as an additional safeguard.
   See [Ollama's local FAQ](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).
3. Use owner-controlled HTTPS ingress. Do not relay private requests through
   third-party TLS terminators or log request/response bodies. Use a trusted
   device, keyboard, and clipboard; Jarvis does not control those.
4. Enable the feature and check synthetic text only. Verify unauthenticated
   requests fail, the response does not appear in chat history, and a failed
   local inference does not trigger a cloud request.

To turn it off, remove the flag (or set it to `0`) and reload Jarvis using the
normal service process. The endpoint returns 503. No data migration is needed.
