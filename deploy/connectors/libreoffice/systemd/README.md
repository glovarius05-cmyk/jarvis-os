# LibreOffice sockets: staging candidate

Do not install over the current Jarvis service. These templates are for direct-host
systemd, not Compose. They need a hosts-only acceptance run before production.

- Keep the existing tar/code/web and service rollback evidence. Verify a restore to
  a **separate** location. Never restore over the running service as a test.
- Install code as root-owned, non-writable to both service users. Pre-create
  distinct service accounts `jarvis` and `jarvis-office`; do not add them to
  each other's groups or grant sudo. Ensure the staging Jarvis can traverse its
  copy of the Brain directory. Set the new (empty, staging) export directory to
  owner `jarvis-office`, group `jarvis`, mode `2750`. This allows the Office
  worker to create files and Jarvis to read them via the group without world
  access. Check the actual group and mode of a newly generated file (0640).
- For staging, use different unit names, socket paths and Brain path from production;
  adjust both `.socket` and corresponding `@.service` names together. Keep Jarvis
  on loopback, non-production port, clean state and test-only integration settings,
  no cron/fan-out and no production credentials. Edit the fixed source of
  `BindPaths` to the staging export directory. The only writable persistent path
  exposed to the export worker is the bind-mounted export folder.
- Set `JARVIS_OFFICE_EXTRACT_SOCKET=<staging socket absolute path>` in the
  **staging** Jarvis service environment. In the staging MCP registry launch
  `/usr/bin/python3 -I /opt/jarvis-libreoffice/mcp_socket_bridge.py <staging export socket>`
  instead of the old root launcher. Socket and worker startup must happen before
  starting staging Jarvis. The bridge is only for local stdio-to-socket; do not
  route it through HTTP or proxy the socket.
- Test worker UID, a different user denied on the Unix socket, filesystem opacity
  (no access to Jarvis state, credentials or root home), and no external network.
  Use synthetic DOCX and PDF both ways, authenticated download, both web and Android
  upload endpoints, MCP/voice, Music Assistant and scheduled backup. Verify protected
  routes still return 401 without authentication. Exercise worker-unavailable and
  timeout cases; no configured socket means a non-root Jarvis does not attempt the
  legacy root launcher. Do not repoint production until checks and rollback are green.

Local synthetic smoke, as an unprivileged Linux user with LibreOffice installed:

```sh
JARVIS_OFFICE_SOFFICE=/usr/bin/soffice python3 tests/office_rootless_smoke.py
```

This exercises the Python worker and actual conversion over temporary sockets; it
does not validate systemd isolation, ownership across users or the deployed app.

If AF_UNIX is restricted in your local sandbox, add `--pipes` to run real
DOCX/PDF/ODT conversions and input validation without the socket layer.

VPS staging used two distinct non-root accounts, no production credentials,
PrivateNetwork and socket access limited to the staging caller. DOCX, PDF and
ODT passed authenticated download and web/Android upload API tests. Quote the
source path with spaces separately from the colon and destination on systemd
versions that parse them separately. Keep the export worker in its private
network namespace.
