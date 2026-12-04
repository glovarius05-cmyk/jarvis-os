# Marketplace search in the MCP Hub

Jarvis exposes `onliner_search` (Onlíner Catalog), `kufar_search`,
`avito_search`, and `allegro_search` as **native read-only tools**. They are available through the
existing Hub (`tools/list`, `tools/call`) and in Suggest mode. They do not
appear as separate external MCP connections. No API keys, accounts, new
processes, Composio, or Docker Compose are required.

Example: ask Jarvis “Найди iPhone 15 на Onlíner, Куфаре и Авито, дай ссылки
и не додумывай цены” or call `kufar_search` with
`{"query":"iPhone 15","max_results":5}`.

The search query goes to DuckDuckGo's public web index. Jarvis does not
request marketplace pages, log in, message sellers, or place orders from
these tools. Results are titles and links on the named marketplace, not a
live price or stock feed. Do not include sensitive details in the query.
If the index is unavailable or blocks the VPS, open the returned
`site_url` to search on the marketplace directly. No retries or attempts
to bypass the block are made.

Statuses: `ok`, `no_indexed_matches` (not proof of no listings), and
`search_unavailable`. Use the marketplace pages to verify current price,
availability, and terms.

## Dashboard

Open **Подключения → Маркетплейсы · MCP Hub** to see the built-in tools.
**Проверить поиск** runs a fixed read-only search from this server. No external
MCP server or marketplace account is added automatically.
