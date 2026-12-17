# ai-sre-assistant

Ask infrastructure questions, investigate a screenshot or follow up on a
service alert from Telegram or a local REST client. The gateway runs on your
machine. Codex selects the tools available through your MCP connections.
You can ask questions in English or Persian.

**Development preview for a trusted operator.** Keep the gateway on loopback.
The model runs remotely. Questions, screenshots, tool results and recent
conversation context can reach OpenAI. Telegram receives messages sent through
the bot. All authorized callers share the configured MCP access. Review the
[security model](docs/security.md) before connecting infrastructure.

| I want to… | Start here |
| --- | --- |
| Run the HTTP gateway | [Prerequisites](#gateway-prerequisites) and [local setup](#run-locally) |
| Use Telegram | [Create a bot, authorize IDs and start polling](docs/telegram.md) |
| Add a tool | [Configure MCP once in Codex](#using-existing-mcp-connections) |
| Verify actual MCP calls | [Optional GitLab example](docs/examples/gitlab-mcp.md) |
| Work on the code without credentials | [Contributing](CONTRIBUTING.md) and [offline tests](docs/testing.md) |

## What works today

- Authenticated text and screenshot requests, bounded session history and
  per-request tool and token metadata when available.
- Private chats, addressed group messages, replies, captions and forum topics.
- Native Markdown formatting for Telegram, long replies and optional image
  delivery from compatible tools.
- A provider interface with one working adapter, Codex. Adding a supported
  MCP server does not require gateway code or duplicate server settings.

## Architecture

```mermaid
flowchart LR
    Telegram["Telegram long polling · aiogram 3"] --> Bot["Telegram bot service"]
    Bot -->|Bearer-authenticated REST| API
    Client["Trusted HTTP client"] --> API["FastAPI gateway"]
    API --> Core["Application service"]
    Core --> Memory["Bounded session history"]
    Core --> Port["AgentProvider protocol"]
    Port --> Adapter["Codex adapter"]
    Adapter --> Worker["Python SDK worker"]
    Worker --> Runtime["Codex runtime"]
    Runtime --> Model["OpenAI"]
    Runtime --> MCP["MCP tools configured in Codex"]
```

Codex selects tools using its native configuration. The gateway reports the
SDK inventory. Telegram requests confirmation for supported Kubernetes
changes. Ordinary API calls use the native Codex approval settings. See [architecture](docs/architecture.md),
[security](docs/security.md) and [testing](docs/testing.md).

## Gateway prerequisites

- Linux x86-64 with the executables required by your configured MCP servers.
- [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.13.
  The project pins the Python minor version. uv can install it during sync.
- A working [Codex login](https://developers.openai.com/codex/auth/)
  in the selected Codex home. For servers using OAuth, use
  the desktop session with the corresponding keyring.
- Network access to the model provider and selected servers for live use.

## Install and authenticate

From the repository root, synchronize the exact versions in `uv.lock`.

```bash
uv sync --locked
uv run --locked python --version
```

The [Codex Python SDK](https://pypi.org/project/openai-codex/) installs its
matching executable. Use this binary for diagnostics to avoid a different
system CLI version.

```bash
CODEX_BIN="$(uv run --locked python -c 'from codex_cli_bin import bundled_codex_path; print(bundled_codex_path())')"
"$CODEX_BIN" --version
"$CODEX_BIN" login status
"$CODEX_BIN" mcp list
```

If your Codex login and configuration already work, leave them in place.
For a new isolated setup, choose a dedicated home **before** logging in and
keep the same environment for subsequent commands.

```bash
export CODEX_HOME="$HOME/.codex-sre"
mkdir -p -m 700 "$CODEX_HOME"
"$CODEX_BIN" login
```

## Using existing MCP connections

Codex reads its own `$CODEX_HOME/config.toml` (default `~/.codex/config.toml`).
Configure local commands, remote endpoints, authentication, enabled tools
and approvals in Codex and your MCP servers. The gateway uses the same home
and PATH as the service account unless you select another `CODEX_HOME`.
Check `"$CODEX_BIN" mcp list` in that environment, then send `/mcps` to see
the current SDK inventory. Restart the gateway after changing its environment.

**Access change for existing deployments.** The gateway no longer filters
tools or transports or pins a Kubernetes launcher. Any authorized request can cause a write if your configuration
allows it. This includes screenshots, group messages and follow-up questions.
Telegram confirmation covers only the specific tools listed below. Review
[access and approval settings](docs/security.md#adding-an-mcp-server)
before restarting. Use a dedicated Codex home for a smaller set of connections.

**Migrating from the original preview:** remove the obsolete `[codex_servers.*]`
tables from the gateway's local `config.toml` and any `CODEX_SERVERS` setting
from its environment or `.env`. Leave your Codex MCP definitions in place.
Review all enabled connections before upgrading. Each enabled server in that
Codex home is now in scope.

## Run locally

Run commands from the repository root. Start the gateway first. The optional
Telegram bot needs a second process. For HTTP-only use, skip the bot steps.

### 1. Prepare private settings

```bash
uv run --locked python scripts/init_env.py
```

This creates missing `.env` and `.env.telegram` files with owner-only
permissions and generates a random gateway key when creating `.env`.
Existing files are preserved. If an existing key is blank or exposed, replace
it privately with a fresh random key before starting either process.
Both services read the key from the same local `.env`. Do not put Telegram
settings in the gateway file. Remove stale exported keys in **each** terminal
with `unset AGENT_GATEWAY_API_KEY` when using file-based configuration.

### 2. Start the gateway in terminal one

```bash
uv run --locked uvicorn services.agent_gateway.main:create_app \
  --factory --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Leave this running. Stop with Ctrl+C. A single worker owns the in-memory
session store, pending approvals and rate limits. Readiness checks local initialization only.

### 3. Verify in terminal two

```bash
curl --fail http://127.0.0.1:8000/health/ready
```

The following request uses a real model turn and can incur usage charges.
The helper reads the configured key and passes the header to curl over
standard input. Only run it in a private terminal.

```bash
uv run --locked python -c 'from services.agent_gateway.config import Settings; print("Authorization: Bearer", Settings().agent_gateway_api_key.get_secret_value())' | \
curl --fail-with-body --max-time 195 http://127.0.0.1:8000/api/v1/ask \
  --header @- --header 'Content-Type: application/json' \
  --data '{
    "message": "What evidence would you check first for intermittent HTTP 500 errors?",
    "conversation_id": "local-test-01",
    "language": "en"
  }'
```

Reuse the conversation ID for a follow-up. Use a new ID for unrelated work.
Restart the gateway after changing accounts or revoking permissions to clear
old context. To exercise a specific tool, use the [worked example](docs/examples/gitlab-mcp.md).

## Telegram bot

The optional [Telegram service](docs/telegram.md) runs independently using
long polling. Create a bot with [BotFather](https://t.me/BotFather), copy
[.env.telegram.example](.env.telegram.example) to private `.env.telegram`
and configure numeric user **and** chat allowlists. Start with private chat.
Every group member can see replies, even if they cannot invoke the bot.

With the gateway running, use `uv run --locked python -m services.telegram_bot.main --check`
and then `uv run --locked python -m services.telegram_bot.main`.
See [ID discovery](docs/telegram.md#3-discover-ids-and-authorize) and
[Privacy Mode and bot-to-bot delivery](docs/telegram.md#telegram-delivery-rules).
For alerts posted by bots, use a human reply with an addressed command.
Telegram may omit the source. Direct bot messages never trigger analysis.

### Screenshots and image replies

Send one PNG or JPEG as a photo or file in a private chat, with an optional
caption. To ask about a previous screenshot, reply to the original image.
In a group use `/ask@your_bot What failed here?` in the caption or reply.

Use `/photo` with a question to request image output from a capable tool.
Only share sanitized screenshots. [Image limits and privacy](docs/telegram.md#screenshots-and-image-replies).

### MCP requests

Send `/mcps` to list the servers and tools reported by the active Codex
thread. This performs discovery without a model turn. The same command
works as the text `message` in an authenticated `POST /api/v1/ask` request.
Discovery alone cannot verify authorization for a specific operation.

Ask in plain language. For example, "Which namespaces are in this cluster?"
uses the [Kubernetes MCP](docs/security.md#local-kubernetes-mcp) when available.
"Create namespace demo" can change the cluster when the tool is enabled and
approved. Telegram accepts `/apply` as an alias for `/ask`. Neither command
changes permissions. See [Kubernetes configuration](docs/security.md#kubernetes-create-and-update).

### Telegram confirmation

Restart the updated gateway **before** restarting the bot. For the Codex
server named `kubernetes`, the bot asks the sender to confirm or cancel
`resources_create_or_update`, `resources_delete`, `pods_run` and `pods_delete`
when enabled. No personal config edits are needed. The card shows the operation
and resource names. A delete button is red. Only the original sender can
respond, once, within 60 seconds or the remaining request deadline.
[See examples and limitations](docs/telegram.md#kubernetes-confirmation).

## HTTP contract

| Route | Access | Meaning |
| --- | --- | --- |
| GET /health/live | Public | Process can answer requests |
| GET /health/ready | Public | Application initialized, no billable upstream check |
| POST /api/v1/ask/image | Bearer key | Same fields plus required `image_base64` containing raw PNG or JPEG base64 |
| POST /api/v1/ask | Bearer key | Run a turn with optional interactive approvals |
| POST /api/v1/approvals | Bearer key | Resume a pending tool call with a single decision |
| GET /docs, /redoc, /openapi.json | Development | [Swagger UI](http://127.0.0.1:8000/docs), ReDoc and schema |

The two POST routes require a nonempty `message` and a `conversation_id`.
The ID accepts 1–160 ASCII letters, digits, colons, underscores, periods or
hyphens. Optional fields are
`language` (`fa` or `en`) and `request_id` (UUID). Both endpoints accept `return_image` (default false). When requested and
available, the response includes one re-encoded image in `image_base64`.
Only the image endpoint accepts the larger base64 request body. It accepts
up to 5 MiB of decoded image data plus the regular JSON envelope. Send raw
base64 without a data URL prefix. Local paths and remote URLs are rejected.
Extra fields are rejected.
Omit language for a script-based heuristic with a configurable fallback.
Responses include `X-Request-ID`, `X-Correlation-ID` and `Cache-Control: no-store`.

Illustrative response with synthetic values:

```json
{
  "request_id": "1931d96b-33b9-4115-abb2-9e49f3ac4150",
  "status": "success",
  "provider": "codex",
  "answer": "The service has two healthy replicas.",
  "duration_seconds": 12.5,
  "image_base64": null,
  "metadata": {
    "tool_calls_count": 1,
    "tools_used": ["monitoring.service_status"],
    "failed_tool_calls": 0,
    "input_tokens": null,
    "output_tokens": null
  }
}
```

A successful HTTP response indicates a completed model turn. Check the
metadata and answer for unavailable evidence. A plain answer can have zero
tool calls. The [live test](docs/testing.md) enforces stronger evidence checks.

## Gateway settings

Precedence is explicit application arguments, process environment, local
`.env`, local `config.toml`, then defaults. Run from the repository root.
Both files are optional and ignored by Git. See [.env.example](.env.example)
and [config.example.toml](config.example.toml). Gateway configuration and
Codex configuration are separate files. Restart after changing settings.

| Variable | Default | Purpose |
| --- | --- | --- |
| AGENT_GATEWAY_API_KEY | required | 32–512 visible ASCII characters without spaces |
| APP_ENV | development | production hides API documentation |
| LOG_LEVEL | INFO | INFO, WARNING or ERROR |
| AGENT_PROVIDER | codex | Only registered provider |
| AGENT_TIMEOUT_SECONDS | 180 | Provider deadline including startup, maximum 900 |
| AGENT_MAX_CONCURRENT_REQUESTS | 3 | Active turns per process, maximum 16 |
| AGENT_MAX_INPUT_CHARS | 8000 | Message limit, maximum 16000, text-only body capped at 128 KiB |
| RATE_LIMIT_REQUESTS | 10 | Shared sliding-window allowance |
| RATE_LIMIT_WINDOW_SECONDS | 60 | Window length |
| SESSION_TTL_SECONDS | 1800 | Idle lifetime after last successful turn |
| SESSION_MAX_COUNT | 500 | Maximum in-memory conversations |
| DEFAULT_LANGUAGE | fa | Fallback when no script is detected |
| CODEX_HOME | ~/.codex | Trusted source for Codex login and MCP configuration |
| RUN_LIVE_TESTS | unset | Explicitly enable the optional project-list evidence test |
| RUN_BOT_LIVE_TEST | unset | Explicitly enable real Codex tests with simulated Telegram |

## Development

```bash
bash scripts/check.sh
```

Read [the test guide](docs/testing.md) before enabling real network tests.
See [provider registration](docs/architecture.md#extending-the-gateway)
and [connecting MCP servers](docs/security.md#adding-an-mcp-server).

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Startup validation failure | Check key length, lowercase TOML keys and provider name |
| 401 UNAUTHORIZED | Check both processes for stale environment overrides, then restart with the same key |
| 413 or 422 | Shorten the request, check JSON fields, UUID and conversation ID |
| 429 RATE_LIMITED | Wait for the shared window to advance |
| `/mcps` reports a rate-limited server | Upstream discovery failed. Pause requests before retrying. Changing the gateway rate limit will not resolve an upstream HTTP 429. |
| 503 BUSY | Finish the current turn or retry later with backoff |
| 502 AGENT_FAILURE | Check the bundled CLI, login, PATH, MCP authentication and Codex configuration |
| 504 AGENT_TIMEOUT | Verify network access and provider availability before increasing the deadline |
| 200 with missing evidence | Inspect tool counts and scope, check account permissions and run the live evidence test |
| Context lost | Check the ID, expiry, history limits, restarts and worker count |

Error bodies contain `status: "error"`, a request ID and a stable
`error.code`. Correlate with the JSON log. Do not share raw SDK errors,
config files, OAuth data or project lists in public issues.

## Limitations and roadmap

Sessions, reply references and throttling are in memory. Polling is best effort.
A group answer is visible to the entire audience. No access checks are performed
against each member's individual infrastructure account. Image delivery requires
an actual tool result and an explicit `/photo` request. No dashboard service,
database or monitoring provider is bundled.

Planned work includes dedicated incident analysis, other agent adapters,
container packaging, CI, metrics and tracing. No production deployment
manifests are included.

## Project information

- [Contribution guide](CONTRIBUTING.md)
- [Reporting security concerns](SECURITY.md)
- [Public release checklist](docs/release.md)

An open-source license has not yet been selected. No open-source license is
currently granted.
