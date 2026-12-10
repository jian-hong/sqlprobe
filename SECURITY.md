# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |

## Reporting a Vulnerability

Please report security issues privately (do not open a public GitHub issue for undisclosed vulnerabilities):

1. Use [GitHub Private Vulnerability Reporting](https://github.com/jian-hong/sqlprobe/security/advisories/new) for this repository.
2. Include steps to reproduce, affected versions, and impact (data exposure, RCE, SQL injection bypass, etc.).

We aim to acknowledge reports within 5 business days and provide a remediation timeline when possible.

## Security Model Notes

- sqlprobe defaults to read-only SQL execution with sqlglot AST checks and SQLite authorizer hooks.
- Offline mode (`--offline`) performs no outbound LLM calls.
- Never commit API keys; use environment variables (`SQLPROBE_API_KEY`, `OPENAI_API_KEY`).
- Evaluation datasets are downloaded at runtime into `.sqlprobe_cache/` and are not executed as code.

## Scope

In-scope examples:

- Bypassing the read-only safety gate to execute DDL/DML or read arbitrary files via DuckDB table functions.
- Path traversal via database URI handling.
- Secret leakage in logs or reports.

Out of scope:

- Vulnerabilities in upstream SQLite, DuckDB, sqlglot, or third-party LLM providers.
- Issues requiring a user to disable safety checks (`allow_unsafe`) intentionally.