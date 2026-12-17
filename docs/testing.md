# Testing guide

Run all commands from the repository root with Python 3.13. Install dependencies
using `uv sync --locked`. The offline suite needs Git and permission to bind
a loopback port. It needs no Telegram token, API key,
Codex login, network service or sample private repository.

## Offline checks

```bash
uv lock --check
uv pip check
uv run --locked pytest -q -m 'not live'
uv run --locked ruff check services scripts tests
uv run --locked ruff format --check services scripts tests
uv run --locked mypy services scripts
```

With both live switches unset, plain `uv run --locked pytest -q` reports the
network tests as skipped. For a strict offline run after installation use
`uv run --offline --locked pytest -m 'not live'`.

| Area | Tests | What is exercised |
| --- | --- | --- |
| Configuration and provider | tests/unit/test_gateway.py | Settings precedence, secrets, native server discovery, paginated tool inventory, unfiltered annotations, worker environment, unknown provider and SDK-shaped events |
| Context and safety | tests/unit/test_gateway.py | Prompt separation, language, redaction, expiry, capacity, identity isolation and sliding window |
| Native MCP configuration | tests/integration/test_mcp_approval.py | Codex dispatch and approval decisions using a local fixture |
| Evidence checker | tests/unit/test_evidence.py | Synthetic pages, missing events, missing paths, wrong cursor and incomplete pagination |
| Public repository hygiene | tests/unit/test_repository.py | Git ignore rules using a disposable bare Git directory and the actual project work tree |
| HTTP integration | tests/integration/test_api.py | Real FastAPI via ASGI transport, fake provider, authentication, health, schema, validation, overload, recovery, logging and concurrent conversations |

The offline HTTP tests inject a synthetic provider directly into the application
factory. No fake mode is selectable from the deployed configuration. The
kernel tests use a dynamically linked test utility with an extra shared-library
rule. The native Codex binary uses the stricter application policy.

## Live acceptance test

The [optional GitLab example](examples/gitlab-mcp.md#optional-end-to-end-verification)
includes a two-turn HTTP test with real SDK events and evidence verification.
It requires credentials and can incur usage charges. Other servers can have
different response formats. Keep their evidence checks in separate opt-in
tests. Never depend on any particular server in the offline suite.

## Telegram tests

```bash
uv run --locked pytest tests/integration/test_telegram.py -q
```

Synthetic updates run through aiogram and the FastAPI ASGI transport.
Outgoing Telegram calls are mocked. The tests cover numeric allowlists,
commands, private and group handling, duplicate suppression, topic and reply
isolation, caption masking, long Unicode answers, throttling, image validation, captionless photos, image replies, file uploads, output gating and failures.

For two real Codex turns behind simulated Telegram updates, explicitly run:

```bash
RUN_BOT_LIVE_TEST=true uv run --locked pytest tests/live/test_telegram_gateway.py -q
```

This uses the real local Codex configuration and can incur model usage.
One update carries a random reference label. The other embeds six random digits solely in a synthetic screenshot and verifies the model reads them. The HTTP client runs against
the in-process gateway. Telegram traffic is mocked. No Telegram token is
required for these tests. To test real delivery, follow the private chat
steps in the [operator guide](telegram.md#5-exercise-the-flow).

## Inventory smoke test

Run `uv run --locked pytest tests/unit/test_inventory.py tests/integration/test_telegram.py`
for offline policy and routing tests. With both services running, send
`/mcps` from an authorized private chat. Compare names with the same Codex
home's CLI listing. Plugin servers and empty inventories may also appear.
Check that raw configuration, paths and credentials are absent. Discovery
does not verify backend authorization.

The offline approval test runs the bundled Codex executable against a
loopback Responses API and a synthetic stdio MCP. The same ordinary question
is tested with native defaults, prompt and automatic approval. The interactive
tests start a real worker and check that even an auto-approved fixture waits
for a decision. A marker file records dispatch. Cancellation must leave it
absent, and replay must return 409. No Kubernetes credentials
or production connections are used.

The Telegram tests feed synthetic callbacks through aiogram and ASGI.
They cover owner and message checks, a saturated bot, button colors,
cancellation and replay. The approval unit tests exercise multiple calls,
target parsing, malformed requests and expiry. To check a deployed bot,
use an isolated test cluster and cancel the displayed request. Verify the
resource is unchanged before attempting an approved change.

Inventory tests verify that an upstream rate limit, authentication failure,
access denial or timeout is summarized without copying SDK error text into
Telegram or model input. A failing server must leave other tool lists intact.
