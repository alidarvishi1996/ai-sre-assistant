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
- The worker receives only required environment settings and communicates over
  private pipes. It receives no gateway key, inherited API tokens or proxy
  variables. The Python worker is trusted application code and runs as the
  operator. Its child, the native Codex process, runs under Linux Landlock.
- A temporary runtime home contains links to the operator's regular
  `config.toml` and `auth.json`. Landlock allows reading those files, selected
  system paths for DNS, TLS and randomness, and the bundled runtime binaries.
  The writable area is temporary with access to /dev/null. The only executables
  allowed are the bundled Codex executable and its code-mode host. The
  application never invokes a shell to run user input. Missing isolation support
  causes the turn to fail. The SDK worker is terminated as a process group on
  cancellation. Local temporary files may survive a host crash.
- Keep secrets out of Codex configuration and other MCP definitions. The
  runtime can read the entire source configuration. Only the login file and
  configuration file are linked. The desktop keyring is reached via session
  IPC. Credential refresh may require re-authenticating with the normal CLI.
  Use a minimal dedicated home when possible.
- Landlock limits filesystem access and execution. It does not isolate network
  traffic, all IPC, existing file descriptors or desktop keyring access.
  Never expose a Docker socket or mount an operator home into a deployment.
  Use a dedicated OS identity, scoped credentials, network egress controls and
  a reviewed container policy before shared use.
- Codex receives an ephemeral read-only thread with interactive escalation
  denied. Configuration disables shell tools, unified execution, hooks, apps,
  plugins, web search, additional agents and unsupported MCP transports.
  The adapter rejects unexpected completed tools. Detection after execution
  cannot undo an operation. Server permissions remain essential.
- The worker reads the native inventory before sending the question and
  restricts the execution runtime to tools with `readOnlyHint=true` and no
  positive destructive hint. Missing or malformed read-only annotations are
  excluded. Tool annotations are claims made by a server. A dishonest or
  misconfigured server can still change resources. Enforce least privilege
  independently on the service and its credentials.
- Instructions are separate from untrusted JSON. Never treat a prompt as an
  enforcement boundary. Prompt injection can still influence answers or induce
  unnecessary allowed calls. Review any recommendation manually.
- Pattern-based masking covers common tokens, credential assignments, private
  keys and URL credentials. It cannot reliably identify all secrets. Do not send
  credentials. The normal log excludes questions, answers, conversation IDs,
  MCP arguments, results and raw exceptions. Keep SDK debug traces disabled.
  Redacted history remains in process memory until eviction or shutdown.

## Adding an MCP server

1. Choose a trusted server and a read-only identity. All eligible servers in
   the chosen Codex home can receive tool calls. Use a dedicated home when
   your personal profile contains connections outside the intended scope.
2. Configure and authenticate the connection only in [Codex](https://developers.openai.com/codex/mcp/).
   Prefer a narrow `enabled_tools` set and service-enforced restrictions.
   Never store secrets in URLs or inline headers. The worker does not forward
   environment-based MCP credentials.
3. Check the connection with the bundled CLI. Use enabled HTTPS endpoints
   without URL credentials, queries or fragments. Server names may contain
   letters, digits, hyphens and underscores. Command-based stdio servers
   remain disabled to prevent arbitrary local execution.
4. Send a new request and check actual tool events. Review the server's
   annotations if tools are missing. The adapter considers only names in
   the native inventory and never expands a server's existing tool restrictions.
   Restart the gateway when switching Codex homes or identities to clear
   prior conversation history.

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
