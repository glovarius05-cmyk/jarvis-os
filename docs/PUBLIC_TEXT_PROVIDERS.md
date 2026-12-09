# Public-text-only model providers

OpenRouter and Alibaba DashScope are treated as public-text-only providers. This
covers the Qwen3.8-Flash and Nemotron choices in the current OpenRouter catalog
as well as routing aliases and custom model IDs on these two providers.

- An authenticated interactive chat client can send `public_text_only: true`
  with a plain current message. Only that message and a static system prompt
  go to the provider; no brain, stored messages, notes, uploads, connector
  schemas, or tool data are sent. The model cannot execute connector tools.
- The web composer and updated Android client show a warning and do not mark
  attachment or quick-action requests as public. Older clients that do not
  send the field fail closed. Manual copy/paste of sensitive text is not
  automatically detectable. Keep it out of public-text-only conversations.
- These providers are never automatic fallback targets. They cannot
  participate in Consensus or Debate, even through background tools.
- Scheduled jobs, Telegram, the generic OpenAI-compatible endpoint and other
  paths that do not opt into this interactive chat mode cannot use these
  providers. Existing approved integrations and other providers retain their
  existing behavior; this is not a data-loss-prevention policy for them.
- The Gmail-to-Telegram watcher does not use a language model and is unaffected.

Run `pytest -q tests/test_private_model_boundary.py` for wire-level mocks and
chat checks. Tests do not contact the actual model providers.
