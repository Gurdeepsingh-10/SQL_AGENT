# SQL Agent 2.0 — historical revival checkpoint

> This is a historical engineering record. For the current supported scope and operator release checks, see [RELEASE.md](RELEASE.md).

- Original remote master: 9164d91a5e40e0adf75914cd40fcadf2718ac810.
- Working branch: revival/production-v2. Do not merge, deploy or modify the live database without review.
- GitHub write access restored. The branch is synced by verified GitHub tree/commit operations; draft PR #4 is open.
- Initial offline baseline: 71 passed, 3 failed, 2 strict xfailed. Final offline suite before the assistant-first review: 154 passing tests. React production build: passed; npm audit reported zero known vulnerabilities. The first Python dependency audit found issues in python-jose and ecdsa; replacing them with PyJWT and removing the unused vulnerable dependencies produced a clean second pip-audit scan. These scans are not a complete security assessment.
- No live production credentials, external LLM requests, OAuth sessions or user databases were used.

## Completed or partially delivered

| Feature | Status |
|---|---|
| Google and GitHub OAuth | Implemented; state, PKCE, nonce/Google signature and verified email tests with mocked providers. Real credentials/callbacks untested. |
| Role-based access control | Admin/user roles enforced for system metrics and cache stats; operator-only assignment. Write privileges enforced: regular users filtered UPDATE/INSERT; administrators restricted DDL/DELETE. Scoped owner/editor/viewer teams on shared SQL libraries implemented. |
| Security hardening | AST gate, read-only DB controls, row/byte/timeout caps, safe server-side sessions and CSRF, Argon2, encrypted connections, restricted destinations, pinned DNS, verified PostgreSQL TLS, escaped legacy UI and bounded auth throttling. Independent assessment, network enforcement and live integration tests pending. |
| React frontend redesign | Buildable, same-origin CodeMirror editor and workspace. Prior GitHub Actions compose smoke included a successful browser run; current assistant-first version awaits its new CI result. |
| Multi-LLM gateway and load balancing | Groq/Gemini priority fallback and optional round-robin, bounded requests, circuit cooldowns. Mocked tests and full agent graph with local SQLite pass. Live provider and quota tests pending. |
| SQL operation support | Read-only SELECT/CTE/joins/set operations/aggregations/windows and EXPLAIN through AST and database guard; Separate opt-in write path supports INSERT, filtered UPDATE, admin DELETE and limited transactional DDL (CREATE/DROP TABLE/INDEX, ADD/RENAME and PostgreSQL TRUNCATE). Exact server-bound approval, separate write credentials and capped DML; batch, unsupported and administrative SQL refused. SQLite runtime-tested; PostgreSQL write integration pending. |
| Multi-database adapters | PostgreSQL, opt-in MySQL/MariaDB with pinned TCP and verified TLS, local read-only SQLite and DuckDB. SQLite/DuckDB runtime-verified; remote engine integration pending. |
| Professional SQL editor | React CodeMirror with dialect-aware completion, run, explain and result table. |
| Database explorer | Default-schema first 100 tables, columns, PK/FK, connection selection. Schema pagination and multi-schema browsing pending. |
| Interactive ER diagrams | Interactive focusable foreign-key graph; bounded table overview, focus and editor navigation. Browser smoke test pending. |
| Saved queries and history | Owner + connection scoped. Version snapshots and optimistic concurrency. |
| Query performance advisor | Safe EXPLAIN (no ANALYZE) with scan/sort/join suggestions; estimates only. |
| AI SQL Copilot | Existing natural-language agent now uses gateway and requires explicit external-provider consent; mocked end-to-end test passes. |
| Database health analysis | Read-only connectivity latency probe, readiness and telemetry; capacity analysis pending. |
| Data quality analysis | Sample-bounded null, distinct, duplicate, empty and numeric statistics. Full-table profiling pending. |
| Natural language business analytics | Natural-language query execution and saved metric definitions; owner-scoped metric definitions included in explicitly consented Copilot context. |
| Automatic visualizations | Automatic bar/scatter suggestions for suitable result sets; rendered in React editor Chart tab and analytics. |
| Saved dashboards | Connection-owned query tiles (up to four via API), saved and rerunnable; React single-tile creation. |
| CSV and Excel analysis | In-memory, size-bounded CSV and first-sheet XLSX profiling; formula values are not evaluated. |
| Import and export | CSV export with spreadsheet formula escaping; XLSX export and file analysis import. Matching-column file import drafts can flow through approved writes; no automatic import. |
| Semantic business layer | Named read-only metric definitions and execution; owner-scoped metric definitions included in explicitly consented Copilot context. |
| AI-generated reports | Explicitly consented aggregate-statistics reporting, no raw rows sent. External provider test pending. |
| Progressive Web App | Manifest, installation icons, safe offline fallback. Installation/browser testing pending. |
| CLI tool | Python CLI for connection/schema/query/explain/history/saved. Live remote CLI tests pending. |
| Local LLM integration | Operator-configured OpenAI-compatible endpoint; isolated local-only routing, mock tested. Live server pending. |
| Bring Your Own API Key | Encrypted per-user Groq/Gemini keys, explicit personal mode and isolated circuit breakers; mocked test. |
| Team collaboration | Owner/editor/viewer shared SQL libraries with version history and concurrency checks. No shared connection credentials or real-time co-editing. |
| Scheduled database tasks | Interval schedules (5 minutes to 7 days), pause/cancel and persistent read-only execution summaries; worker tested on disposable SQLite. |
| API access | Authenticated FastAPI routes, legacy bearer JWT and expiring/revocable read-only service API keys, hashed at rest. |
| Database migration assistant | Review-only schema DDL drafts with type conversion, primary keys and FK review notes. No automatic data movement or production changes. |
| Cross-database SQL conversion | Strict single-statement SQLGlot translation among PostgreSQL, SQLite, MySQL and DuckDB. Review semantics before execution. |
| Version-controlled SQL queries | Saved query versions and conflict checks implemented. Git integration pending. |
| Docker | Multi-stage non-root Dockerfile, readiness healthcheck, Compose staging topology, automated disposable smoke job. Docker runtime unavailable locally. |
| CI/CD | Windows/Linux test and frontend build workflow. Prior GitHub CI run #6: Linux, frontend and security passed; Windows failed because the network test guard blocked asyncio socketpair. Guard corrected with a regression test; GitHub runs #8 and #10 passed all four jobs (Windows, Linux, frontend and security). Compose smoke initially exposed a missing PostgreSQL driver; normalized explicit psycopg2 driver and added staging-only metadata TLS. Enhanced CI captures container logs and browser smoke, verification pending. No deployment configured. |
| Prometheus monitoring | Protected admin/dedicated-token scrape endpoint, bounded labels and HTTP/SQL/provider metrics; Compose Prometheus scrapes both APIs. Runtime smoke pending. |
| Distributed caching | Optional Redis TTL schema metadata, ownership/credential-fingerprint scope, invalidation, shared auth rate limits. No result cache; mock tested. |
| Background task queues | Persistent metadata DB queue with atomic claims, row/time bounds, cancellation, stale-running lease policy and separate worker. SQLite worker tested. |
| Horizontal load balancing | Compose defines two APIs, shared Postgres metadata, Redis coordination, nginx least-connections proxy and worker. YAML validated; Docker smoke CI added, runtime verification pending. |
| Automated security scanning | pip-audit and npm audit CI job configured; both run locally with zero known findings after the JWT dependency replacement. Bandit high-severity/high-confidence gate added: three non-security MD5 fingerprints replaced with SHA-256; no remaining high-severity findings in local scan. Medium/low findings and independent assessment remain. |
| Comprehensive test suite | 154 tests passed before the assistant-first changes; real PostgreSQL, provider OAuth, frontend browser and distributed infrastructure tests remain. |

## Release gates and next implementation order

1. GitHub draft PR is synced. Add explicit versioned migration/rollback tooling for future ALTERs and verify additive metadata upgrades against a disposable clone. Current startup creates new tables under a PostgreSQL advisory lock. Use staging, not production.
2. Test PostgreSQL integration (verified TLS/read-only transactions), OAuth real redirects, browser/UI/PWA and dependency security scan. Add distributed request limits, response/resource budgets, egress/network policy and operational monitoring.
3. Stage-test the implemented server-bound mutation approvals and separate write credentials on disposable PostgreSQL. Review least privilege, audit retention and uncertain commit handling before enabling writes; never enable on the live database without review.
4. Stage-test MySQL/MariaDB verified TLS and timeout controls against disposable servers; DuckDB read-only integration is tested. Add migration assistance.
5. Stage-test analytics and ER graph in a browser; deepen data quality and performance diagnostics, dashboard layout/editing, file data import, semantic/reporting evaluations.
6. Stage-test scoped API keys/BYOK, local model integration, team roles, job scheduling and distributed infrastructure. Verify Compose smoke, operational limits, backup/restore and deploy only after review.

This checkpoint is a functional pre-release workspace, not a complete production-ready product.

## Assistant-first review

See [PLAYGROUND_REVIEW.md](PLAYGROUND_REVIEW.md) for the new scoped conversation, legacy-theme workspace, metrics, key onboarding, safe transaction flow, and known limits.

## Checkpoint: account settings, shared playgrounds and operational polish

- Settings: editable display name and username, provider-specific models and encrypted keys, workspace theme/default AI mode/rows per page, read-only application access keys and curated integrations. OAuth identities remain tied to provider subject, not the editable username. Existing OAuth users can rename themselves without signing up again. OpenAI is optional; provider billing and quotas apply independently of ChatGPT subscriptions.
- Shared playgrounds supersede the old Teams screen (legacy team API remains available for compatibility). The owner explicitly shares a connection; each invitation is single-use and expires in 30 minutes. Owner/editor/viewer roles are checked server-side; owners can revoke unused invitations, change roles, remove members and close rooms. Shared drafts use optimistic version checks and history refreshes every 3.5 seconds. Result rows are returned only to the requesting editor; shared prompts, SQL and summaries are persisted, so do not put secrets in prompts. AI in a room requires both owner enablement and each caller's consent; no member receives the connection URL. The owner may transfer proposed mutations into their private approval workflow. No arbitrary code-loading plugins or unrestricted database writes in rooms.
- Local SQLite writes: set `ENABLE_SQL_MUTATIONS=true` and `WRITE_SQLITE_DIRECTORY` to the dedicated allowable demo data folder (also set `LOCAL_SQLITE_DIRECTORY` for read access). Restart, select the connection, open Database change permissions and choose Enable approved changes. This reuses the local SQLite file only after server-side validation. Remote PostgreSQL still requires distinct least-privilege credentials; approved DML/DDL is role-gated, tokens are single-use and transactions roll back on failure. Read-only remains the default. Do not enable on arbitrary or sensitive files.
- Performance: UI renders 10/25/50/100 rows per page from the existing bounded result response (not unlimited server-side data paging). Schema search debounces 200 ms; PostgreSQL schema reflection uses batch column/PK/FK APIs, other engines may still need per-table lookups. Metadata-only Redis cache has 30-second expiry; local standalone fallback is bounded. Query results, secrets and prompts are not cached. Public JS/CSS bundles build Brotli and gzip representations; sensitive API replies are deliberately uncompressed. New screens preserve legacy theme and responsive layout, include skeletons and empty states, and account for reduced motion.
- Operational features: explicit Argon2id for new passwords (legacy bcrypt rehashed on login), existing secure HttpOnly sessions and CSRF enforcement, encrypted provider credentials, SQLAlchemy parameters for metadata, distributed request budgets, API replica load balancing, database-backed background jobs and provider circuit cooldown. Room create uses idempotency keys; mutation approvals consume a one-time token, and failed/ambiguous target commits are not automatically retried.
- JSON application/request logs use bounded request area and request IDs; optional OTLP HTTP tracing exports request area, method and status only. Operator configures `OTEL_EXPORTER_OTLP_ENDPOINT` to a trusted collector base URL. Prometheus p95 recording rule `sql_agent:http_p95_latency_seconds:5m` aggregates across replicas by request area. This is measurement infrastructure, not a measured production SLO.
- Compose backup service creates a metadata-only PostgreSQL custom dump at startup and daily, checks archive listing, retries failures after five minutes, and holds about 14 days in `metadata_backups`. Backups contain sensitive metadata; keep the volume access-controlled, export encrypted offsite copies, and perform a restore drill before real production. SQLite metadata can be backed up with `python -m app.backup path/to/new-backup.db`; schedule it with Windows Task Scheduler or cron if desired. Connected user databases are never backed up by this service.
- Deployment rollback: no production deployment was authorized. Existing database transaction rollback is enforced; automated deployment rollback requires a real release platform, migration/restore plan and health-gated previous image. CI checks the disposable two-replica topology rather than making live changes.
