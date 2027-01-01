# SQL Agent 2.0 release

The assistant-first workspace serves non-SQL users. The editor is optional; an AI
draft never authorizes a database change by itself. This document describes the
implemented release scope, not a claim that every possible vendor SQL statement,
integration, workload, or production configuration is supported.

## Product capabilities

| Area | Delivered scope |
|---|---|
| Identity & settings | Google/GitHub OAuth, local Argon2id accounts, display names, preferences, server-encrypted personal AI credentials, curated integration settings |
| AI assistant | Per-connection conversation; explicit external-provider consent; Groq/Gemini failover or optional balancing; local OpenAI-compatible model; configured server defaults or personal key |
| Database connections | PostgreSQL; opt-in TLS MySQL/MariaDB; authorized local SQLite/DuckDB; encrypted credentials; target policy and pinned connections |
| SQL operation support | Read-only SELECT/CTE/joins/windows/aggregates/EXPLAIN; separate approved INSERT, filtered UPDATE, restricted admin DDL/DELETE and supported short atomic transactions. Unsupported vendor syntax, unrestricted administrative SQL and arbitrary scripts are refused. |
| Workspace | Schema explorer (paginated and searchable default schema), bounded interactive ER graph; CodeMirror; versioned saved queries and history; query-plan advisor; chart suggestions; database and AI metrics |
| Analytics | Natural-language queries, named semantic metrics, up to four editable dashboard tiles, bounded quality profiles, AI reports with explicit consent, CSV/XLSX analysis and export; matching-column import draft goes through approval |
| Shared playgrounds | Invite/link-based rooms, owner/editor/viewer access, shared notes, assistant conversation and published draft versions; read-only member execution; optimistic concurrency rather than character-by-character coediting |
| Integrations | Authenticated API, scoped expiring service keys, CLI, versioned SQL-file export to Git; integration settings expose supported connectors rather than arbitrary plugin code execution |
| Migration/conversion | Review-only schema DDL generator and SQL dialect translation; no automatic cross-database data transfer |
| Cross-platform | Web workspace, installable PWA manifest and safe offline fallback, Python CLI; Windows/Linux CI |
| Production foundation | Container build, two API replicas and nginx, shared PostgreSQL/Redis, durable read-only scheduled jobs, schema caching, throttling, Brotli, logging, OpenTelemetry opt-in, Prometheus and latency recording, daily metadata backups, release rollback utility |
| Safety and verification | Secure cookie sessions, CSRF, RBAC, credential isolation, AST and database read-only controls, write approvals, limits and timeouts; dependency/security scans, backend tests and browser/Compose CI |

## Operator acceptance checklist

1. Start with a private local configuration using README instructions and a
   disposable target. Do not commit .env, tokens, target connections or backups.
2. For public staging, configure HTTPS, secure cookies, exact allowed origins,
   persistent metadata storage, independently backed-up encryption and signing
   keys, trusted database certificates and infrastructure-level egress policy.
   Keep private targets disabled on a public instance.
3. Configure Google/GitHub OAuth client IDs, secrets and exact callback URLs.
   Rotate any credentials previously disclosed in chats or logs. Verify real
   provider sign-in, logout and account separation with test accounts.
4. Configure one or more trusted AI providers/model IDs or a local LLM. Test a
   multi-turn conversation, error and quota behavior, and consent. Provider
   availability, cost and free-tier limits are external to SQL Agent.
5. Verify the actual target engine, least-privilege read account, separate write
   account, schema, latency and transaction semantics using disposable data.
   The read-only default is intentional; enable operator-approved changes only
   when the target and database permissions have been reviewed.
6. Run the GitHub CI checks at the exact release commit. The CI fixtures cover
   disposable databases and infrastructure; they do not sign into real OAuth
   providers or call real LLMs. Test your public deployment independently.
7. Validate metrics/alerts, actual workload p95, offsite backup and restore, and
   health-gated rollout using immutable images. Do not roll back data by merely
   rolling back code. Future non-additive schema revisions need explicit
   migrations. See [deployment guide](../deploy/README.md).

In-app version history and SQL-file exports are portable to Git, not a service
that automatically pushes to third-party repositories. Room synchronization is
version-based. The app does not execute arbitrary plugins, unrestricted SQL,
or imply that all external services or production environments have been tested.
