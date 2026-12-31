# Revival progress

Baseline master: 9164d91a5e40e0adf75914cd40fcadf2718ac810. Local branch: revival/production-v2.
Baseline: 71 passed, 3 failed, 2 strict xfailed. Failures involved updated Groq defaults and FastAPI route introspection.

## Implemented

- Fail-closed SQL AST admission and final executor enforcement, SQLite and PostgreSQL read-only controls, query deadlines, row cap, mutation/batch refusal.
- PostgreSQL target hostname/address validation, DNS pinning, TLS verify-full, read-only connection defaults, bounded engine pool; SQLite opt-in directory restrictions.
- Real health endpoint, generic connection/execution errors, hardened legacy page escaping, log rotation, network-isolated regression suite.
- Connection-scoped manual query, schema, plan, query history and saved-query/version endpoints.
- React/CodeMirror workspace: sign in, connect, explore schema, run/explain SQL, result grid, CSV, history and saved versions; existing AI endpoint integration.
- Reproducible dependency snapshots, Docker build recipe, cross-platform CI configuration.

## Remaining / release blockers

- HttpOnly server sessions, OAuth (verified identity and state/PKCE where applicable), RBAC and authorization, rate limiting and CSRF.
- Secure mutation workflow with exact single-use server-bound approval, DB roles and transactions, audit, migrations, live PostgreSQL integration tests.
- Query/AI result size in bytes, resource budgets, egress firewall beyond app-level controls, credential rotation, threat model and security scanning.
- Multi-provider LLM gateway with user consent, provider health/budgets/circuit breaking; tenant/connection-scoped cache invalidation and consistent authorization.
- Multi-engine adapters with verified semantics (MySQL, MariaDB, DuckDB and others), schema pagination, richer ER diagram, performance and data quality advisor.
- Dashboards/analytics, imports/exports, semantic layer, scheduled jobs, team collaboration, API keys, CLI, PWA, local LLM, migration/conversion, observability/distributed cache/queues, load balancer and production deployment.

The branch is a staging candidate, not a production release. Do not use actual customer data until the outstanding security and operational controls have been reviewed. The current tests exercise local SQLite; PostgreSQL, OAuth, cloud infrastructure and live LLM calls have not been validated.
