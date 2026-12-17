# Security policy

This project is a development preview for a trusted operator. It has no
production support or guaranteed patch schedule. See the [security model](docs/security.md)
before granting access to any connected service.

## Reporting a vulnerability

Use the repository's private vulnerability reporting option under Security if
the maintainer has enabled it. Otherwise ask the maintainer for a private
contact channel without publishing technical details. Do not post credentials,
private screenshots, raw requests, tool output or reproduction details that
expose real systems in a public issue.

Include the affected revision, platform, expected behavior, observed impact
and a minimal reproduction with synthetic data. Report only on systems you
own or have permission to test.

## Credential exposure

Stop the affected service. Revoke exposed provider or Telegram credentials at
their issuer. Replace any exposed gateway key on both services and restart
them to clear in-memory conversations. Review available access records.
Removing a file from Git or adding it to ignore rules does not revoke a key.
