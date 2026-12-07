# WhatsApp address book

Open **MCP Hub → Jarvis Integration Engine → Адресная книга WhatsApp** and enter
contacts by hand after signing in as the Jarvis owner. Contacts are encrypted in the integration database. No WhatsApp
contact sync. Search uses an exact saved name after case and whitespace normalization.

Ask Jarvis to write to a saved name. If two entries match, Jarvis must ask
which contact to use; otherwise the selected number is fixed before the existing
approval dialog. Text sending requires explicit approval, including for numbers
entered directly. A working WhatsApp Business token and an eligible recipient
are still required. The feature does not issue tokens or send on its own.
