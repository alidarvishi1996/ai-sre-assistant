# Testing guide

Run all commands from the repository root with Python 3.13. Install dependencies
using `uv sync --locked`. The offline suite needs Git, Linux Landlock and
util-linux setpriv with Landlock support. It needs no Telegram token, API key,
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
| Configuration and provider | tests/unit/test_gateway.py | Settings precedence, secrets, native server discovery, paginated tool inventory, read-only filtering, worker environment, unknown provider and SDK-shaped events |
| Context and safety | tests/unit/test_gateway.py | Prompt separation, language, redaction, expiry, capacity, identity isolation and sliding window |
| Kernel isolation | tests/unit/test_isolation.py | Real setpriv with synthetic files, denied private read, denied shell execution and missing credentials |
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
