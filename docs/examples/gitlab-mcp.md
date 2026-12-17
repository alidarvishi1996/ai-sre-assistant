# Example: list projects using GitLab MCP

This optional example exercises discovery, tool selection and pagination with
one concrete service. The gateway also runs without GitLab.

## Connect in Codex

Follow the [Codex setup](../../README.md#install-and-authenticate) and use a
dedicated test identity authorized to view at least one project. Check your
[GitLab MCP prerequisites and read-only settings](https://docs.gitlab.com/user/model_context_protocol/mcp_server/).
For this test use a Codex home with only this remote server enabled. Add the
following section once in its Codex configuration, preserving unrelated settings.

```toml
[mcp_servers.gitlab]
url = "https://gitlab.com/api/v4/mcp"
enabled_tools = ["list_projects"]
http_headers = { "X-Gitlab-Mcp-Server-Read-Only" = "true" }
```

Complete OAuth if needed. The commands use the bundled CLI variable from the README.

```bash
"$CODEX_BIN" mcp login gitlab
"$CODEX_BIN" mcp list
```

The header restricts the server's tool set. The Codex tool list narrows it
further. The gateway has no GitLab-specific policy. Use limited credentials.

## Ask a question

Start the [local gateway](../../README.md#run-locally). Run this from another terminal in the same project directory.

```bash
uv run --locked python -c 'from services.agent_gateway.config import Settings; print("Authorization: Bearer", Settings().agent_gateway_api_key.get_secret_value())' | \
curl --fail-with-body --max-time 195 http://127.0.0.1:8000/api/v1/ask \
  -H 'Content-Type: application/json' \
  --header @- \
  -d '{
    "message": "List all my GitLab projects, including archived projects and every full path.",
    "conversation_id": "project-demo",
    "language": "fa"
  }'
```

Check for `gitlab.list_projects` in `metadata.tools_used`, at least one call
and zero failures. Keep the answer private.

## Optional end-to-end verification


**This test makes two model requests and can incur usage charges.** It sends
private metadata to the model. Use an authorized test account with at least one
visible GitLab project. Configure the Codex home and keyring as described in
the [README](../../README.md). Use the dedicated test configuration and allow at
least two requests in the rate window. Use a private terminal.

```bash
RUN_LIVE_TESTS=true uv run --locked pytest tests/live -q --tb=short
```

1. The test generates a temporary API key and starts Uvicorn on an unused
   loopback port. It does not require an already running gateway.
2. It asks for every GitLab project in Persian. A test-only worker wraps the
   actual SDK result collector in memory. It reads completed MCP items, checks
   pagination cursors, requires a nonempty result and checks that every returned
   full path occurs in the answer. Missing evidence fails the request.
3. The HTTP client requires status 200, at least one observed call, only
   `gitlab.list_projects` and zero failed calls.
4. A second request uses the normal worker and the same conversation ID. The
   model must recover a random label from the earlier question without being
   given that label again. The server shuts down even on assertion failure.

The test checks coverage of the pages returned by GitLab. It cannot prove
visibility of projects outside the authenticated scope or exclude every extra
claim in prose. An empty account, an upstream schema change, omitted paths,
unexpected pagination or a model refusal can fail this strict test.
Do not weaken the assertions to accept unverified answers. Inspect the
sanitized HTTP metadata and authentication state first.

Avoid pytest options that dump locals, request bodies or raw SDK event streams.
Do not enable the live switch in pull requests, forks or untrusted environments.
Keep generated credentials and output out of source control.

## Discovery troubleshooting

An HTTP 429 during OAuth metadata discovery can prevent tool listing even
when Codex has a saved connection. Pause requests through that profile,
including repeated inventory checks. Each new gateway turn starts Codex
and can trigger discovery. After the server's retry window, check `/mcps`
once. If `list_projects` appears, retry the original request. A rate limit
alone does not indicate that credentials have expired.
