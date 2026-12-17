# Security model

## Intended use

The gateway is for one trusted local operator with an explicitly authorized test
account. Bind only to loopback. The service key gives its holder the ability to
ask questions using the operator's connected accounts. A conversation ID is a
routing key, not a second authentication factor. Anyone with the key can choose
any ID. Avoid sharing the service, terminal, shell history or generated output.
Never expose this development configuration directly to the Internet.

The gateway and SDK worker run locally. Codex sends context to the remote model,
which can include private infrastructure data and prior answers. Review organization
policies before sending any data. Use a dedicated test identity and an approved
set of resources. Read-only access can still disclose sensitive data.

## Controls and trust boundaries

- The HTTP layer verifies a single Bearer header with constant-time comparison
  before reading POST bodies. JSON size, message length, shared request rate,
  concurrent turns and provider duration are bounded. Local docs are public in
  development. Disable access logs because URLs can include private query strings.
- The worker uses the service account's environment, including HOME, PATH,
  proxy settings and exported variables. The application removes
  `AGENT_GATEWAY_API_KEY` and `TELEGRAM_BOT_TOKEN` from the worker environment.
  This does not isolate files or other credentials owned by the account.
- Codex uses the selected home directly. Native Codex and local MCP servers
  run without a gateway Landlock wrapper. Trust the configured commands,
  plugins, executable search path and credentials. Use a dedicated OS user
  or container when process isolation is needed.
- The worker creates a temporary workspace for each ephemeral thread and
  terminates its process group on cancellation. Built-in shell, web search
  and hooks are disabled. The thread's read-only filesystem sandbox does
  not imply read-only access to MCP servers or remote resources.
- The gateway passes no MCP tool lists, transport restrictions, annotation
  filters or global approval overrides. A request can cause multiple tool calls.
  Any authorized caller can request changes within the effective account
  permissions. Check actual state before retrying timed-out requests.
- Instructions are separate from untrusted JSON. Never treat a prompt as an
  enforcement boundary. Prompt injection can still influence answers or induce
  unnecessary allowed calls. Review any recommendation manually.
- Pattern-based masking covers common tokens, credential assignments, private
  keys and URL credentials. It cannot reliably identify all secrets. Do not send
  credentials. The normal log excludes questions, answers, conversation IDs,
  MCP arguments, results and raw exceptions. Keep SDK debug traces disabled.
  Redacted history remains in process memory until eviction or shutdown.

## Adding an MCP server

1. Configure and authenticate the server in [Codex](https://developers.openai.com/codex/mcp/).
   Select the same `CODEX_HOME` and service account as the gateway. Export
   required variables in that environment. Restart after environment changes.
2. Manage permissions in the connected service and MCP configuration.
   Codex settings such as `enabled_tools`, `disabled_tools` and per-tool
   `approval_mode` apply through the native runtime. The bot handles [selected Kubernetes approvals](telegram.md#kubernetes-confirmation). A tool can appear in discovery and still fail
   when it needs an interactive decision.
3. Check the bundled CLI and send `/mcps`. A new process reads the current
   config on each request. Restart when switching identities to clear history.

## Before publishing

Keep `.env`, real configuration, key material, caches and live artifacts outside
version control. Ignore rules apply only to untracked files. Review
`git status --short --ignored`, `git diff --cached --stat` and the staged diff
privately. Scan history and release archives for credentials. Rotate exposed
credentials immediately and review access logs. Never post raw incident data,
stack traces with locals or private resource names in a public issue.

## Telegram audience

Only use a dedicated test identity and trusted private chats or closed groups.
Review the [Telegram guide](telegram.md) before enabling polling. Everyone
who can read the group can read the answer. Numeric ID checks control who
can ask. They cannot limit which group members can read a reply. Membership
changes may change the audience without changing the chat ID. Review group
membership and bot permissions regularly. Telegram also receives questions
and answers. Do not send secrets or restricted incident data.

The bot rejects bot-authored, anonymous sender-chat and via-bot updates.
It sends no token to the gateway. Use a separate bot environment, protect
both dotenv files with mode 0600 and keep the gateway private. Rotation of a
compromised gateway key requires restarting both processes. Switch to a
dedicated system identity and a separately injected API key on a separate
host. HTTPS is required between hosts.

## Local Kubernetes MCP

This example uses a local command in Codex configuration. Use your own
server name, launcher, version and configuration path. The gateway has no
Kubernetes-specific code and does not inspect or copy your kubeconfig.

```toml
[mcp_servers.kubernetes]
command = "uvx"
args = ["kubernetes-mcp-server@0.2.0", "--config", "/private/mcp/config.toml"]
```

An example of a read-only configuration for this server follows.

```toml
kubeconfig = "/private/reader.kubeconfig"
read_only = true
disable_destructive = true
toolsets = ["core"]
enabled_tools = ["namespaces_list", "pods_list_in_namespace", "pods_get", "pods_log"]

[[denied_resources]]
group = ""
version = "v1"
kind = "Secret"
```

The optional `namespaces_list` tool lists namespaces across the cluster.
Remove it from `enabled_tools` to omit this capability. Listing namespaces
requires the Kubernetes `list` verb on `namespaces` at cluster scope.

The operator chooses the Kubernetes identity, including an administrator if
desired. The gateway does not query RBAC or require a ServiceAccount. Kubernetes
authorizes actual requests. The example above is read-only. A dedicated reader limits exposure if a runtime is compromised.
Pod descriptions and logs may contain sensitive values.

## Kubernetes create and update

The example server marks `resources_create_or_update` as destructive. To opt in,
replace these three settings in the existing Kubernetes MCP TOML file. Keep the
other fields, including the Secret exclusion. Do not duplicate TOML keys.

```toml
read_only = false
disable_destructive = false
enabled_tools = [
    "namespaces_list", "pods_list_in_namespace", "pods_get", "pods_log",
    "resources_create_or_update"
]
```

All clients sharing this file may gain the tool. Codex approval settings
still apply. If you intend to automatically approve this specific tool,
the following optional table belongs in the Codex config for the server
name used above. It affects every client using that profile.

```toml
[mcp_servers.kubernetes.tools.resources_create_or_update]
approval_mode = "approve"
```

The gateway never writes this setting to disk. The updated Telegram bot
requests per-turn prompt overrides for the four supported tools, including
when the shared profile uses automatic approval. Other clients still use the
profile. The gateway key is privileged and direct API callers can omit
the interactive header. Treat this as a Telegram review step, not an
authorization boundary for the cluster.
The tool can update existing objects and other resource kinds allowed by
the cluster. Blocking direct Secret operations does not prevent workloads
from accessing secrets. Review RBAC and admission policy for your deployment.
