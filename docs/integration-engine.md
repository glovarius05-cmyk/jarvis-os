# Jarvis Integration Engine (Self-Hosted Composio Alternative)

## 1. Overview

**Jarvis Integration Engine** is a first-party, self-hosted integration subsystem built directly into Jarvis OS. It provides an independent, secure bridge between AI agents and external cloud services (Google Workspace, Slack, and upcoming productivity tools) without relying on external SaaS intermediaries or third-party cloud routing.

### Key Benefits

- **Self-Hosted Privacy:** OAuth credentials, client secrets, and access/refresh tokens never leave your local environment.
- **Hardware-Grade Encryption:** Tokens are encrypted at rest using AES-128-CBC via Fernet (`SecretStore`) with a cryptographically secure key in `STATE_DIR/secret.key`.
- **RFC 7636 PKCE & CSRF Defense:** Authorization Code flow enforces SHA-256 Code Challenge/Verifier and one-time state tokens stored in SQLite with expiration limits.
- **Multi-Account Routing:** Connect multiple accounts for the same service (e.g. "Work Gmail" and "Personal Gmail") with explicit account labels and targeted execution.
- **Centralized Risk Level Policy:** Actions are categorized into `READ`, `DRAFT`, `WRITE`, and `SENSITIVE`. Sensitive or write actions strictly require Human-in-the-Loop confirmation via `ApprovalManager`.
- **Untrusted Content Sanitization:** Responses from external APIs (emails, messages, documents) are automatically wrapped in boundary markers to defend against prompt injection.
- **Dynamic Tool Discovery:** Agents can search and discover integration actions on demand (`integration_search_tools`) and execute them dynamically (`integration_execute_tool`).

---

## 2. Architecture & Data Flow

```text
[User / Agent]
       │
       ▼
[MCPHubGateway]
       │
       ├── integration_search_tools (dynamic discovery)
       ├── integration_execute_tool
       └── direct tool exports (gmail_*, calendar_*, slack_*, drive_*)
       │
       ▼
[IntegrationService]
       │
  ┌────┴───────────────────────────────┐
  │                                    │
  ▼                                    ▼
[IntegrationPolicy]              [IntegrationExecutor]
  - Risk classification            - Multi-account routing
  - Dynamic risk escalation        - Token freshness check & auto-refresh
  - ApprovalManager Gate           - Safe argument sanitization
  - Prompt injection defense       - Audit logging (executions table)
                                       │
                                       ▼
                             [Provider Implementation]
                             (Gmail, Calendar, Drive, Slack)
                                       │
                                       ▼
                               [External Service API]
```

---

## 3. Supported Providers & Capabilities

| Provider | ID | Auth Type | Implemented Actions | Risk Levels |
| :--- | :--- | :--- | :--- | :--- |
| **Gmail** | `gmail` | OAuth 2.0 PKCE | `gmail_search_messages`, `gmail_get_message`, `gmail_list_threads`, `gmail_create_draft`, `gmail_send_draft` | READ, DRAFT, WRITE, SENSITIVE |
| **Google Calendar** | `google_calendar` | OAuth 2.0 PKCE | `calendar_list_events`, `calendar_get_event`, `calendar_check_availability`, `calendar_create_event`, `calendar_update_event` | READ, WRITE |
| **Google Drive** | `google_drive` | OAuth 2.0 PKCE | `drive_list_files`, `drive_search_files`, `drive_get_file_metadata`, `drive_read_document`, `drive_create_folder` | READ, WRITE |
| **Google Sheets** | `google_sheets` | OAuth 2.0 PKCE | `sheets_get_spreadsheet`, `sheets_get_values`, `sheets_append_values`, `sheets_update_values` | READ, WRITE |
| **Slack** | `slack` | OAuth 2.0 PKCE | `slack_list_channels`, `slack_get_channel_history`, `slack_get_thread_replies`, `slack_post_message` | READ, WRITE |
| **Zoom** | `zoom` | OAuth 2.0 PKCE | `zoom_create_meeting`, `zoom_list_meetings`, `zoom_get_meeting`, `zoom_delete_meeting` | READ, WRITE, SENSITIVE |
| **Notion** | `notion` | OAuth 2.0 | `notion_search`, `notion_get_page`, `notion_query_database`, `notion_create_page`, `notion_append_block_children` | READ, WRITE |
| **Telegram** | `telegram` | API Key (Bot) | `telegram_send_message`, `telegram_send_document`, `telegram_send_photo`, `telegram_get_chat` | READ, WRITE |
| **WhatsApp Business** | `whatsapp` | API Key | `whatsapp_send_message`, `whatsapp_send_template`, `whatsapp_send_document`, `whatsapp_get_business_profile` | READ, WRITE |
| **Viber** | `viber` | API Key (Bot) | `viber_send_message`, `viber_send_picture`, `viber_send_file`, `viber_get_account_info` | READ, WRITE |
| **Signal** | `signal` | API Key / REST bridge | `signal_send_message`, `signal_send_attachment`, `signal_list_groups`, `signal_get_version` | READ, WRITE |
| **Discord** | `discord` | OAuth 2.0 / Bot | `discord_send_message`, `discord_get_channel_messages`, `discord_list_channels` | READ, WRITE |
| **Twitter / X** | `twitter` | OAuth 2.0 PKCE | `twitter_post_tweet`, `twitter_get_user_tweets`, `twitter_search_tweets` | READ, WRITE |
| **LinkedIn** | `linkedin` | OAuth 2.0 | `linkedin_create_post`, `linkedin_get_profile`, `linkedin_get_user_posts` | READ, WRITE |
| **Facebook** | `facebook` | OAuth 2.0 | `facebook_publish_post`, `facebook_get_page_posts`, `facebook_get_page_info` | READ, WRITE |
| **Reddit** | `reddit` | OAuth 2.0 | `reddit_submit_post`, `reddit_get_subreddit_posts`, `reddit_search` | READ, WRITE |
| **YouTube** | `youtube` | OAuth 2.0 PKCE | `youtube_search_videos`, `youtube_get_channel_info`, `youtube_list_my_videos` | READ |
| **Instagram** | `instagram` | OAuth 2.0 | `instagram_get_user_profile`, `instagram_get_media`, `instagram_publish_photo` | READ, WRITE |
| **Threads** | `threads` | OAuth 2.0 | `threads_get_user_profile`, `threads_post_thread` | READ, WRITE |
| **1C:Enterprise** | `1c` | API Key / Basic Auth | `1c_get_counterparties`, `1c_get_invoices`, `1c_get_bank_balance`, `1c_create_invoice` | READ, WRITE |
| **ClickUp** | `clickup` | API Key / OAuth 2.0 | `clickup_list_tasks`, `clickup_get_task`, `clickup_create_task`, `clickup_update_task` | READ, WRITE |
| **HubSpot** | `hubspot` | API Key / OAuth 2.0 | `hubspot_search_contacts`, `hubspot_list_deals`, `hubspot_create_deal`, `hubspot_create_contact` | READ, WRITE |
| **Airtable** | `airtable` | API Key (PAT) | `airtable_list_records`, `airtable_get_record`, `airtable_create_record`, `airtable_update_record` | READ, WRITE |
| **Stripe** | `stripe` | API Key | `stripe_get_balance`, `stripe_list_invoices`, `stripe_list_customers`, `stripe_create_payment_link` | READ, WRITE |

### Roadmap Providers

- **Битрикс24** (`bitrix24`): CRM, лиды, сделки, задачи и корпоративный портал.
- **МойСклад** (`moysklad`): Складской учет, остатки товаров, заказы и продажи через JSON API.
- **Jira** (`jira`): Управление спринтами, баг-трекинг и agile-доски.
- **QuickBooks** (`quickbooks`): Международный бухгалтерский учет и выставление инвойсов.

---

## 4. Setup & OAuth Configuration

### Google Workspace (Gmail, Google Calendar, Google Drive)

1. Open [Google Cloud Console](https://console.cloud.google.com/).
2. Create or select a Google Cloud Project.
3. Enable the required APIs in **APIs & Services > Library**:
   - `Gmail API`
   - `Google Calendar API`
   - `Google Drive API`
4. Configure **OAuth consent screen**:
   - User Type: External (or Internal if using Google Workspace organization).
   - Add test users (your Google accounts) while in Testing mode.
5. Create OAuth 2.0 Credentials:
   - Go to **APIs & Services > Credentials > Create Credentials > OAuth client ID**.
   - Application type: **Web application**.
   - Authorized redirect URIs:
     - `http://127.0.0.1:7777/api/integrations/oauth/callback/gmail`
     - `http://127.0.0.1:7777/api/integrations/oauth/callback/google_calendar`
     - `http://127.0.0.1:7777/api/integrations/oauth/callback/google_drive`
6. Copy the **Client ID** and **Client Secret** into your `.env` file or Dashboard Settings:
   ```bash
   GOOGLE_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-your-google-client-secret
   ```

### Slack

1. Open [Slack API Apps](https://api.slack.com/apps).
2. Click **Create New App** > **From scratch**.
3. Under **OAuth & Permissions**:
   - Add Redirect URL: `http://127.0.0.1:7777/api/integrations/oauth/callback/slack`
   - Add Bot Token Scopes: `channels:read`, `channels:history`, `groups:read`, `chat:write`.
4. Copy the **Client ID** and **Client Secret** into your `.env` file:
   ```bash
   SLACK_CLIENT_ID=your-slack-client-id
   SLACK_CLIENT_SECRET=your-slack-client-secret
   ```

---

## 5. Storage & Database Schema

All integration state is stored in `STATE_DIR/integrations.sqlite3` with automated schema migrations.

### Tables

1. `connected_accounts`: Stores account ID, provider ID, identifier (email/username), friendly name, status (`connected`, `expired`, `reauth_required`, `error`), scopes, and test timestamps.
2. `credentials`: Stores Fernet-encrypted access tokens, refresh tokens, token expiry timestamps, and encrypted payload metadata.
3. `oauth_sessions`: Stores ephemeral PKCE verifiers, state tokens, redirect URIs, and expiry timestamps (10-minute lifetime, one-time use).
4. `executions`: Comprehensive audit log recording action ID, provider ID, account ID, session ID, brain name, risk level, sanitized arguments summary, result summary, duration in milliseconds, error message, and completion status (`success`, `error`, `denied`, `timeout`).

---

## 6. Coexistence with Composio

Jarvis OS supports both systems concurrently without conflict:

- **Self-Hosted Engine:** Uses first-party tools prefixed by provider name (`gmail_*`, `calendar_*`, `slack_*`, `drive_*`) and unified discovery (`integration_*`). Zero external SaaS fees or rate limits.
- **Composio Social Suite:** Uses tools prefixed with `composio_*` for social media workflows (Twitter/X, LinkedIn, Threads, Instagram).
- If Composio API key is not configured, the self-hosted engine operates with 100% independence.
