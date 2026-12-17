# Telegram bot operator guide

The bot is an independent aiogram 3 process. It receives messages and button
callbacks over long polling and calls the existing gateway over REST. Only
the gateway knows which agent and tools are available. No Telegram user
account, API ID, API hash, MCP server, webhook or public inbound port is needed.

## 1. Create a test bot

1. Open the verified [@BotFather](https://t.me/BotFather) in Telegram, send
   `/newbot` and choose a display name and unique bot username.
2. Keep the token in a secret manager or the ignored file below. Never post
   it in chat, paste it into a URL or commit it. Revoke an exposed token
   through BotFather. Rotate any exposed gateway key on both services too.
3. Start with a private chat. A group answer is visible to the entire group,
   including members outside the request allowlist. Only approve a test group
   where every reader is authorized to see the gateway's data.
4. Optionally register these commands with BotFather using `/setcommands`.

```text
mcps - Show MCP servers and tool access
apply - Alias for ask with the same permissions
ask - Ask the SRE assistant a question
photo - Request an image result if available
help - Show usage
start - Show usage
```

## 2. Install and configure

Run commands from the repository root with Python 3.13 and uv. A normal
`uv sync --locked` includes the bot and developer tools. To install only the
bot, use a separate virtual environment so the gateway stays intact.

```bash
UV_PROJECT_ENVIRONMENT=.venv-bot uv sync --locked --only-group bot
.venv-bot/bin/python -m services.telegram_bot.main --help
```

The remaining examples use the regular development environment. For a bot-only
installation substitute `.venv-bot/bin/python` for `uv run --locked python`.

```bash
(umask 077; cp -n .env.telegram.example .env.telegram)
chmod 600 .env.telegram
nano .env.telegram
```

Set `TELEGRAM_BOT_TOKEN` locally. In the default setup the bot reads the
gateway key from the existing `.env`. Leave Telegram settings out of that file
because the gateway validates its own settings strictly. On another host inject
the key separately. Process environment overrides `.env.telegram`, which
overrides `.env`. Keep both files private. No shell sourcing is necessary.

| Variable | Default | Purpose |
| --- | --- | --- |
| TELEGRAM_BOT_TOKEN | required | BotFather credential |
| TELEGRAM_ALLOWED_USER_IDS | [] | JSON array of numeric user IDs |
| TELEGRAM_ALLOWED_CHAT_IDS | [] | JSON array of numeric chat IDs, including private chats |
| AGENT_GATEWAY_API_KEY | required | Same Bearer key as the running gateway |
| AGENT_GATEWAY_URL | http://127.0.0.1:8000 | Base URL, HTTPS required off loopback |
| TELEGRAM_TIMEOUT_SECONDS | 200 | Total HTTP deadline, allow time beyond the gateway timeout |
| TELEGRAM_MAX_CONCURRENT_REQUESTS | 3 | Concurrent update handlers per polling process |
| TELEGRAM_RATE_LIMIT | 6 | Accepted messages per user per rolling minute across chats |
| TELEGRAM_MAX_INPUT_CHARS | 8000 | Combined request and quoted content limit |

## 3. Discover IDs and authorize

With the token and gateway key configured, run this temporary mode:

```bash
uv run --locked python -m services.telegram_bot.main --ids
```

Send `/id` privately or `/id@your_bot` in the intended test group. Read
the numeric user and chat IDs in the **local terminal** and stop with Ctrl+C.
This mode consumes incoming updates and prints IDs only for human /id requests.
It sends no replies and makes no gateway calls. Verify who sent each request.
Use one poller per token. Stop discovery before starting normal polling.

Edit `.env.telegram` using real numeric values in place of these synthetic IDs:

```dotenv
TELEGRAM_ALLOWED_USER_IDS=[123456789]
TELEGRAM_ALLOWED_CHAT_IDS=[123456789,-1001234567890]
```

Both lists must match. Every allowed user can ask in every allowed chat.
For a private test use just the private chat ID. Usernames never grant access.
Normal startup refuses empty lists. Restart after changing settings.

## 4. Check and start

Start the [gateway](../README.md#run-locally) first. In another terminal:

```bash
uv run --locked python -m services.telegram_bot.main --check
uv run --locked python -m services.telegram_bot.main
```

The check calls Telegram getMe and gateway readiness. It submits an empty
authenticated body and expects validation status 422 to confirm authentication
without a model turn. It sends no Telegram messages. Start regular polling
only after reviewing the chat audience and the bot's pending updates. Polling
does not clear pending messages or automatically remove an existing webhook.

## 5. Exercise the flow

- Send `/start` privately to check delivery without invoking the agent.
- Ask directly in plain language. The bot shares the configured MCP access
  across authorized callers. Messages, replies and screenshots can all lead
  to changes. The legacy `/apply` command works like `/ask`. Neither grants
  additional access. See [approval configuration](security.md#adding-an-mcp-server).
- Use `/mcps` or `/mcps@your_bot` without arguments. The command ignores
  quoted content and attachments. It uses the same user, chat and rate limits
  as questions. Only run it where everyone may see infrastructure names.
  See [Kubernetes example](security.md#local-kubernetes-mcp) for one possible setup.
- Send `/ask What can you help me investigate?` or a plain private message.
- In a test group use `/ask@your_bot Check service health`, an explicit
  `@your_bot` mention or a reply to the assistant. Unrelated chat is ignored.
- Reply to a test alert with a question. If provided by Telegram, original
  text or caption is passed as quoted data. Supported images are downloaded in memory after authorization.
- The bot replies with a waiting message, edits it with the first answer and
  sends additional replies for long answers. Link previews are
  disabled. Questions in Persian and English are supported.
- Reply to an answer to continue its conversation. A fresh group request
  starts a separate conversation. Private questions share a conversation per
  user and topic. Replies to external messages use the source message ID.
  User, bot, chat and topic IDs also participate in each session key.
- Test an unauthorized sender and an unauthorized chat. Neither should get
  a reply. Rate-limited messages are also dropped silently.

## Screenshots and image replies

- Send one screenshot in a private chat. A missing caption triggers a general
  analysis. Add a caption for a specific question. Send as a PNG file to avoid
  Telegram photo compression when small log text matters.
- In groups use an addressed caption or reply to a photo with
  `/ask@your_bot Which error is visible?`. Each album entry is a separate
  update. A new attachment takes priority over a quoted one.
- Use `/photo Show the latency chart for the last hour` to request an image.
  With an image-capable tool, the bot can deliver one returned image to the
  same chat and topic. If Telegram rejects the photo, it tries a document.
  Only completed inline SDK image results are supported. A link, local path
  or image ID alone is insufficient. A tool that only lists projects cannot
  supply a chart. The bot reports when there is no image.
- Static PNG and JPEG only, at most 5 MiB, 12 million pixels and 8192 pixels
  on either side. Files are decoded and re-encoded to strip metadata.
  The gateway passes the image separately to the model. The conversation
  store retains text only. Reply to the original screenshot to inspect it again.
- **Mask secrets before uploading.** Text redaction does not hide credentials
  or private data in pixels. Telegram and the model provider receive the image.
  The bot does not fetch arbitrary URLs or open model-provided local paths.
  Returned visuals are visible to every reader in the destination chat.

## Telegram delivery rules

[Privacy Mode](https://core.telegram.org/bots/features#privacy-mode) affects
what Telegram delivers before any application code runs. Keep it enabled
for normal use. In groups prefer a command explicitly addressed to the bot.
A bare command, plain mention or reply to a different bot may not arrive.
Changing group privacy may require removing and re-adding the bot. Granting
administrator privileges can broaden visibility and is unnecessary for ordinary
requests.

[Bot-to-Bot Communication](https://core.telegram.org/bots/features#bot-to-bot-communication)
has separate delivery rules. In groups, explicit bot mentions and replies
can be delivered when at least one participating bot enables that mode.
Receiving all other bots' group messages requires the receiving bot to
enable it and also have privacy disabled or administrator status. This assistant
ignores bot-authored updates even if Telegram delivers them. A human can reply
to an alert with `/ask@your_bot What does this mean?`. Check that the alert
is actually quoted. If Telegram omits the original, paste a sanitized excerpt
in the question. No history scraping or direct monitoring integration occurs.

## Limits and troubleshooting

- [Long polling](https://docs.aiogram.dev/en/latest/dispatcher/long_polling.html)
  needs outbound HTTPS access. If startup fails, check the token, network,
  gateway URL, file permissions, both allowlists and webhook status.
  A second poller can cause update conflicts. Use Ctrl+C to stop the bot.
- The [Bot API](https://core.telegram.org/bots/api#sendmessage) limits message
  lengths. Chunks use at most 4,000 UTF-16 units. The bot converts Markdown
  headings, emphasis, lists and code to native Telegram formatting. Table rows
  become compact labeled sections. Persian paragraphs receive a direction
  marker. Raw HTML is treated as text and HTTP links show the destination.
  Formatted output is capped at 100,000 characters to bound table expansion.
  Telegram flood limits or deleted messages can interrupt delivery.
- Deduplication retains 4,096 accepted update IDs. Reply mapping retains
  4,096 bot message references. Both are local and reset on restart.
  Delivery is best effort. There is no durable queue or automatic retry of
  model requests. Topics rely on Telegram's topic flag and thread ID.
- The gateway key is a single shared identity. Keep the gateway private.
  Before changing credentials or revoking a user's access, stop polling and
  clear gateway memory by restarting the gateway. Content protection cannot
  prevent readers from copying sensitive data.
- Incident-specific analysis, /investigate and webhooks are future work.

## Kubernetes confirmation

Update both services together. Stop the old bot, start the updated gateway
with one worker, then start the updated bot. An older gateway ignores the
approval header and may run a write immediately. No BotFather command or
webhook registration is needed.

1. Send `/mcps` to check which tools are enabled on the server named
   `kubernetes`. Discovery cannot grant access to disabled tools.
2. Ask for the change in Persian or English. There is no required prefix.
   When Codex requests a supported tool, the waiting message becomes a card.
   A request to delete a namespace includes a warning about its contents.
3. Review the operation, kind, name and namespace when supplied. The summary
   omits manifest details and credentials. A create/update call can replace
   an existing object. Cancel if the intended scope is unclear.
4. Only the sender can press the button on the original message. Confirmation
   resumes that same suspended call. Wait for the final outcome. Each subsequent
   call requires a new decision. Cancellation does not roll back earlier calls.

The window is at most 60 seconds and counts against both service deadlines.
A timeout, restart or undeliverable card cannot grant approval. Check state
before retrying a request with an uncertain result. Pending decisions are
held in memory. Keep the bot and gateway running while deciding.

The four covered tools are `resources_create_or_update`, `resources_delete`,
`pods_run` and `pods_delete`. Other server names, tools, direct CLI sessions
and ordinary API calls retain their configured behavior. A card cannot enable
a tool missing from your MCP configuration.
