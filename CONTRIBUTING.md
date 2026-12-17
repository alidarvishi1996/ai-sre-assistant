# Contributing

Start with the [architecture](docs/architecture.md) and [security model](docs/security.md).
Use Python 3.13 and uv. All commands below run from the project root.
The offline tests work without personal Codex or Telegram credentials.

```bash
bash scripts/check.sh
```

This checks the lockfile, synchronizes the development environment, validates
dependencies and runs Ruff, mypy and the offline tests. Initial installation
requires access to the package index. See [testing](docs/testing.md) for
individual commands and opt-in integrations.

## Changes

- Keep provider-specific imports inside adapters. The bot communicates with
  the gateway over HTTP and must also run with only the bot dependency group.
- Keep prompts in the prompt directory. Document user-visible settings and
  contract changes in the relevant guide and examples.
- Add a small regression test for each fix. Use synthetic data, numeric test
  IDs and generated keys. Keep real network calls opt-in.
- Update `uv.lock` with dependency changes. Avoid unrelated upgrades.
- Use English for project documentation, code and comments. Keep user-facing
  Telegram messages understandable in English and Persian.

## Review checklist

Describe the behavior before and after the change, how it was verified and
any access or migration implications. Include the commands used and clearly
separate live results from offline results. Check the staged file list and
diff privately. Keep personal configuration, screenshots, recordings and
provider payloads out of issues, pull requests and commits.

For security concerns, follow [SECURITY.md](SECURITY.md).
