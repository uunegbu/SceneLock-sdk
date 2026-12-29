# Security Policy

## Scope

This policy covers the public SceneLock SDK source code, published packages, schemas, examples, and documentation in this repository.

The private hosted platform has its own security boundary and may require a separate reporting process.

## Reporting a vulnerability

Please do not publish exploitable vulnerability details in a public issue.

Use GitHub's private vulnerability reporting feature for this repository when available. If it is unavailable, contact the repository owner privately through GitHub and request a secure channel.

Include:

- A clear description of the affected component.
- The impact and realistic attack scenario.
- Steps to reproduce, proof of concept, or relevant logs where safe.
- Any suggested mitigation.

Do not include real credentials, private user media, or personal data in a report.

## Response

Maintainers will acknowledge reports as soon as reasonably practical, investigate the issue, coordinate a fix, and communicate remediation and disclosure timing with the reporter.

Please allow maintainers a reasonable opportunity to investigate and release a fix before public disclosure.

## Secret handling

Never commit provider API keys, access tokens, private keys, passwords, or production credentials. Built-in provider adapters do not save their credential values to project records. Portable bundles do preserve user-authored project fields, including free-form metadata and prompt text, so applications must never place secrets in those fields. If a secret is exposed, revoke or rotate it immediately and report the incident. Removing a secret from a later commit does not make an exposed credential safe.
