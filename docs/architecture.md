# Gateway architecture

The gateway exposes authenticated ask, image and decision routes.
It runs as one Python process with a bounded number of short-lived child processes.
The only implemented agent adapter is Codex. The fake provider lives under tests.

## Execution

```mermaid
sequenceDiagram
    participant C as Trusted local client
    participant A as FastAPI
    participant S as Application service
    participant M as In-memory store
    participant P as Codex provider
    participant W as SDK worker
    participant G as Native MCP servers
    C->>A: Bearer key and JSON
    A->>A: Authenticate, bound and validate input
    A->>S: AskRequest
    S->>S: Check rate, capacity and conversation lock
    S->>M: Load recent turns
    S->>P: Instructions, JSON question and optional image
    P->>W: Private pipe with request data
    W->>G: Discover tool inventory through Codex
    W->>W: Attach inventory to the current request
    opt Agent chooses an available tool
        opt Supported Telegram Kubernetes change
            W->>A: Pending tool call via private pipe
            A-->>C: HTTP 202 with one-time approval ID and targets
            C->>A: POST /api/v1/approvals
            A->>W: Accept or decline the pending call
        end
        W->>G: Native MCP call if permitted
        G-->>W: Tool evidence
    end
    W-->>P: Final answer and completed item metadata
    P-->>S: AgentResult
    S->>M: Save bounded redacted exchange
    S-->>A: AskResponse
    A-->>C: JSON and trace identifiers
```

## Native tool discovery

One ephemeral thread handles both discovery and execution. The worker uses
the pinned SDK's typed `thread/start` RPC because the higher-level helper
supplies an approval mode even when the caller omits it. The adapter leaves
both approval fields unset. It pages through `mcpServerStatus/list` on that
thread and includes the resulting names in the input JSON. There is no
second launch or tool allowlist. If discovery fails, ordinary turns can
continue with an empty inventory and a classified discovery error. Check both RPCs when upgrading the SDK.

## Boundaries

| Module under services/agent_gateway | Responsibility |
| --- | --- |
| main.py | Application factory, routes, exception handlers and OpenAPI |
| api/http.py | Bearer verification, request byte limit, trace IDs and JSON completion logs |
| config.py | Typed settings and defaults |
| core/ | Provider-neutral data, prompts, admission and session orchestration |
| prompts/ | Reviewed instructions deployed with the application |
| providers/base.py | Async AgentProvider protocol |
| providers/factory.py | Explicit provider registration |
| providers/codex.py | Child environment and process lifetime |
| providers/codex_worker.py | SDK inventory, thread execution and event translation |
| providers/inventory.py | Localized SDK inventory display |
| sessions/ | Storage contract and bounded memory implementation |
| security/ | Sliding window and best-effort redaction |

The API awaits the answer. There is no background job queue. A concurrent turn for
the same conversation receives 503. Distinct conversations share a concurrency
ceiling. A rate slot is consumed before checking capacity. Retry busy responses
with backoff. Request IDs are for tracing and do not provide idempotency.

Session keys combine the single service identity, provider and caller-supplied
conversation ID. The last four successful exchanges are retained with up to
2,000 question and 4,000 answer characters per exchange. A new ephemeral SDK
thread receives this context as JSON. Earlier turns, original tool payloads and
provider thread IDs are omitted. Expiry is measured from the last successful
save. Expired entries are pruned on access. Capacity evicts the oldest save.
A restart discards all state. One process is required for these local limits.

## Extending the gateway

1. Implement `async execute(self, request: AgentRequest) -> AgentResult` in a new
   provider module. Translate SDK events there. Keep provider-specific imports
   behind the adapter boundary.
2. Register the name in `providers/factory.py` and add typed configuration.
   Unknown names currently stop startup. Add a separate dependency group for
   optional SDKs and update the lockfile.
3. Test success, missing evidence, tool failures, cancellation, session isolation
   and telemetry with synthetic data before enabling any network tests.
4. Set `AGENT_PROVIDER` to the registered name. The HTTP contract stays unchanged.

For remote session storage, adapt the store protocol to asynchronous I/O
and coordinate per-conversation locking, expiry and rate limits across workers.
Do this before scaling replicas. No external datastore is required today.

The HTTP completion record and provider result are useful instrumentation points
for future metrics and tracing. Avoid using conversation IDs, resource names or
request IDs as metric labels. No metrics exporter is installed.

## Telegram service

```mermaid
flowchart LR
    T["Telegram Bot API"] -->|Long polling| D["aiogram dispatcher"]
    D --> R["Message router"]
    R --> A["Allowlist, deduplication and rate limit"]
    A --> C["Conversation and reply context"]
    C -->|POST /api/v1/ask| G["Gateway"]
    G --> S["Redact and split"]
    S -->|Edit waiting reply and send remaining chunks| T
```

The router accepts aiogram updates independently of the polling entry point.
A future webhook can reuse it. The HTTP client is the only link to the
gateway. The bot uses shared masking and rate-limit utilities, and does not
import any agent SDK or provider. The gateway still sees one service key.
Message IDs, topic IDs and numeric sender IDs enter the conversation key
inside the bot. Reply text is untrusted data passed through the general
question route. The user-facing language follows the gateway heuristic.

## MCP inventory

A text-only `/mcps` message uses the authenticated ask pipeline, limits and
history. The Codex worker returns a deterministic report after discovery and
before starting any model turn. No MCP business tool is called. Discovery
may contact servers. The report includes all servers returned by the SDK,
including plugin servers when available. It distinguishes empty tool lists
from discovery errors without printing raw errors or connection settings.
Telegram treats `/apply` and `/ask` alike. Neither the message prefix nor
the inventory changes the execution policy.

## Interactive continuation

The bot opts in on either ask route with `X-Telegram-Approvals: 1`.
Codex receives transient per-tool prompt settings for the configured
`kubernetes` server. The pinned SDK reader thread handles native
`mcpServer/elicitation/request` events of kind `mcp_tool_call`. It waits
on the private worker pipe while the ASGI service retains the original
task, conversation lock, deadline and concurrency slot. The original
arguments remain in Codex. The gateway never recreates a call from chat text.

HTTP 202 contains `request_id`, `approval_id`, `tool`, `targets` and
`seconds`. Send an authenticated JSON POST to `/api/v1/approvals` with
the two IDs and a boolean `approve`. HTTP 200 returns the normal result.
Another 202 is a distinct operation. Expired, mismatched and replayed
decisions return 409. The bot uses a separate opaque token tied to the
sender, chat and message. A polling slot is reserved for callbacks.

The target summary parses at most five manifest documents per call.
Unrecognizable targets are declined. Keep the SDK integration test current
when upgrading the private approval handler or changing MCP schemas.
