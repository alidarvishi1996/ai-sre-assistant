# Public release checklist

Use this list in a private workspace before the first public release.

1. Choose a license with the rights holder, add its text and update the
   README and package metadata together. Confirm rights to publish the code.
2. Rotate credentials previously shared in terminal screenshots or logs.
   Keep the replacement values in private files or a secret manager.
3. Run `bash scripts/check.sh` from a clean checkout. Use the optional live
   tests only with a dedicated account. Never expose real secrets to fork builds.
4. Review the [security model](security.md), [testing instructions](testing.md)
   and [Telegram operator guide](telegram.md). Check that limitations remain
   accurate. Enable private security reporting on the hosting service.
5. In a Git working tree use the following read-only checks. The first
   command should list only the ignored local files. The second should
   produce no output. Review every staged file and its contents privately.
   Ignore rules do not remove previously tracked data.

```bash
git check-ignore -v .env .env.telegram config.toml
git ls-files -- .env .env.telegram config.toml
git status --short --ignored
git diff --cached --check
git diff --cached --stat
git diff --cached
```

6. Scan the candidate tree and any existing history with a trusted local
   secret scanner. Review binary files and screenshots manually. Exclude
   local credentials, infrastructure identifiers, real model responses and
   raw integration logs. Build source archives from reviewed tracked files
   only. Never upload the entire working directory.

These checks do not initialize a repository, create a commit or publish files.
