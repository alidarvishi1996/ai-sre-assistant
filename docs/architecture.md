# Gateway architecture

The gateway exposes authenticated `POST /api/v1/ask` and `POST /api/v1/ask/image` routes.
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
    P->>W: Private pipe with runtime policy
    W->>G: Discover tool inventory through Codex
    W->>W: Restrict tool list and start ephemeral thread
    opt Agent chooses an available tool
        W->>G: Native MCP call via Codex
        G-->>W: Tool evidence
    end
    W-->>P: Final answer and completed item metadata
    P-->>S: AgentResult
    S->>M: Save bounded redacted exchange
    S-->>A: AskResponse
    A-->>C: JSON and trace identifiers
```

## Native tool discovery

The worker opens a discovery thread without user content when eligible servers
exist. It pages through Codex's `mcpServerStatus/list` via the pinned SDK's
internal typed RPC client. The execution runtime starts separately with a
per-request tool list derived from the returned annotations and intersected
with each server’s enabled and disabled tools. Servers with no
eligible tools are disabled for the turn. No discovery model turn is sent.
This extra startup adds latency and counts toward the provider deadline.
Recheck the SDK RPC interface and live discovery before upgrading the SDK.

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
| providers/codex.py | Native config inspection, child environment and process lifetime |
| providers/codex_worker.py | SDK inventory, read-only tool selection policy and event translation |
| providers/isolation.py | Native executable filesystem policy |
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
   behind the adapter boundary. Fail closed if read-only execution is unavailable.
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
